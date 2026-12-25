"""美股的市場頁、選股表、個股頁：每天美股收盤後跑一次（GitHub Actions，接在 us_daily 後面）。

抓標普 500、那斯達克 100 成分股和常用 ETF 兩年多的日K，算好整包存進資料庫；網頁只讀算好的。
和 QQQ 規則（us_daily）分開：這裡失敗，規則、持倉和台股都不受影響，網站留著上一次的數字並寫出是哪一天的。

    python -m twswing.web.us_market

資料：價格 yfinance（非官方、免費，偶爾會被擋）；殖利率 美國財政部（官方、免費）；成分股名單 維基百科。
只用一個來源：五百多檔沒有另一個免費又夠快的備援，抓不齊就不更新，不拿舊的當新的。
"""

from __future__ import annotations

import contextlib
import csv
import io
import logging
import sys
import time
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from twswing.analysis import us_board
from twswing.data import us_universe as uni

HISTORY_DAYS = 800    # 日曆天：一年高點要 250 個交易日，再往回畫一年
BATCH = 60
MAX_SECONDS = 720     # 抓價格最多花這麼久，Yahoo 很慢時留時間把結果存下來
MIN_COVER = 0.95      # 標普成分股當天有收盤的不到 95% 就不更新
TREASURY = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{y}/all"
            "?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
RATE_COLS = {"3 Mo": "m3", "2 Yr": "y2", "10 Yr": "y10", "30 Yr": "y30"}
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; daily-market-page)"}


# ---------- 抓 ----------

def get_text(url: str) -> str:
    import requests
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


def download(tickers: list[str], start: str) -> pd.DataFrame:
    """yfinance 一次抓一批 → 長表（stock_id, date, close, adj_close, volume）。"""
    import yfinance as yf
    raw = yf.download(tickers, start=start, auto_adjust=False, actions=True, progress=False, group_by="ticker", threads=4)
    out = []
    if not isinstance(raw.columns, pd.MultiIndex):  # 只抓一檔時，有的版本欄位沒有代號那一層
        raw = pd.concat({tickers[0]: raw}, axis=1) if len(tickers) == 1 and "Close" in raw else raw.iloc[:, :0]
    have = set(raw.columns.get_level_values(0)) if len(raw.columns) else set()
    for t in tickers:
        if t not in have:
            continue
        df = raw[t].dropna(subset=["Close", "Adj Close"])
        df = df[df["Close"] > 0]
        df = df[~df.index.duplicated(keep="last")]
        if df.empty:
            continue
        out.append(pd.DataFrame({"stock_id": t, "date": [d.strftime("%Y-%m-%d") for d in df.index],
                                 "close": df["Close"].to_numpy(float), "adj_close": df["Adj Close"].to_numpy(float),
                                 "volume": df["Volume"].fillna(0).to_numpy(float),
                                 "split": (df["Stock Splits"].fillna(0) if "Stock Splits" in df else df["Close"] * 0).to_numpy(float),
                                 "div": (df["Dividends"].fillna(0) if "Dividends" in df else df["Close"] * 0).to_numpy(float)}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["stock_id", "date", "close", "adj_close", "volume"])


def fetch_bars(tickers: list[str], start: str, session: str, fetch=download, pause=time.sleep,
               counts: dict[str, int] | None = None) -> pd.DataFrame:
    """分批抓；沒有當天收盤、或天數比上次少很多的那幾檔最多再補兩次。一批失敗不影響其他批。
    counts：上次每一檔有幾天。補完還是短一大截的當成沒抓到，不拿殘缺的一段算均線、也不蓋掉存著的。"""
    got: dict[str, pd.DataFrame] = {}
    counts, t0 = counts or {}, time.monotonic()

    def short(t):
        return len(got[t]) < 0.9 * counts.get(t, 0)

    def take(ids):
        for i in range(0, len(ids), BATCH):
            if time.monotonic() - t0 > MAX_SECONDS:
                return
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):  # yfinance 會把失敗的代號印出來
                    df = fetch(ids[i:i + BATCH], start)
            except Exception:  # noqa: BLE001 訊息裡可能有代號，不印
                continue
            for t, g in df.groupby("stock_id"):
                if t not in got or (g["date"].max(), len(g)) >= (got[t]["date"].max(), len(got[t])):
                    got[t] = g

    def lacking():
        return [t for t in tickers if t not in got or not (got[t]["date"] == session).any() or short(t)]

    take(tickers)
    for wait in (20, 60):
        left = lacking()
        if not left or time.monotonic() - t0 > MAX_SECONDS:
            break
        pause(wait)
        take(left)
    got = {t: g for t, g in got.items() if not short(t)}
    if not got:
        return pd.DataFrame(columns=["stock_id", "date", "close", "adj_close", "volume"])
    df = pd.concat(got.values(), ignore_index=True)
    return df[df["date"] <= session]


def parse_rates(text: str) -> dict[str, dict]:
    """財政部的 CSV → { 日期: { m3, y2, y10, y30 } }（%）。"""
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        try:
            day = datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        vals = {}
        for col, k in RATE_COLS.items():
            try:
                vals[k] = float(row.get(col) or "")
            except ValueError:
                vals[k] = None
        out[day] = vals
    return out


def fetch_rates(session: str, get=get_text, before: dict | None = None) -> dict | None:
    """before：上次存的。抓回來的比它舊、或離 session 超過一週（例如今年那份回了維護頁，只剩去年的），就當沒抓到。"""
    y = int(session[:4])
    days: dict[str, dict] = {}
    for year in (y - 1, y):
        days.update(parse_rates(get(TREASURY.format(y=year))))
    days = {d: v for d, v in sorted(days.items()) if d <= session}
    newest = max(days, default="")
    limit = (date.fromisoformat(session) - timedelta(days=7)).isoformat()
    if newest < max(limit, ((before or {}).get("dates") or [""])[-1]):
        raise ValueError("殖利率停在比較早的日子")
    keep = list(days)[-us_board.SERIES_DAYS:]
    return {"dates": keep, **{k: [days[d][k] for d in keep] for k in RATE_COLS.values()}}


def index_series(bars: pd.DataFrame, sid: str) -> dict | None:
    g = bars[bars["stock_id"] == sid].sort_values("date")
    if g.empty:
        return None
    c, n = g["close"].to_numpy(), us_board.SERIES_DAYS
    pct = lambda k: us_board.r((c[-1] / c[-1 - k] - 1) * 100, 2) if len(c) > k else None  # noqa: E731
    hi = c[-n:].max()
    return {"name": uni.INDEXES.get(sid, sid), "date": g["date"].iloc[-1], "close": us_board.r(c[-1], 3),
            "chg": us_board.r(c[-1] - c[-2], 3) if len(c) > 1 else None, "ret1": pct(1), "ret5": pct(5), "ret20": pct(20), "ret60": pct(60),
            "from_high": us_board.r((c[-1] / hi - 1) * 100, 1), "dates": list(g["date"].iloc[-n:]), "v": [us_board.r(x, 3) for x in c[-n:]]}


# ---------- 讀寫資料庫 ----------

def own_tickers(engine) -> list[str]:
    """你登記的、加進自選的美股：不在名單裡也要抓，個股頁才看得到。執行紀錄是公開的，只印檔數、不印代號。"""
    from sqlalchemy import select

    from twswing.web import db
    held = list(db.read_df(engine, select(db.holdings.c.stock_id).distinct())["stock_id"])
    saved = db.get_kv(engine, "watchlists", None) or {}
    watched = [x for g in saved.get("lists") or [] for x in g.get("ids") or []] or db.get_kv(engine, "watchlist", []) or []
    return sorted({str(s).upper().replace(".", "-") for s in [*held, *watched] if db.is_us(str(s))})  # BRK.B 在 Yahoo 是 BRK-B


def tw_closes(engine, day: str) -> dict[str, tuple[str, float]]:
    """ADR 對照用：台股當天（或之前最近一天）的收盤。"""
    from sqlalchemy import select

    from twswing.web import db
    ids = [code for _, code, _ in uni.ADRS.values()]
    p = db.prices.c
    since = (date.fromisoformat(day) - timedelta(days=14)).isoformat()
    df = db.read_df(engine, select(p.stock_id, p.date, p.close).where(p.stock_id.in_(ids)).where(p.date <= day).where(p.date >= since))
    return {t: (g["date"].iloc[-1], float(g["close"].iloc[-1])) for t, g in df.sort_values("date").groupby("stock_id")}


def names_for(universe: list[dict]) -> dict[str, str]:
    out = {x["id"]: uni.display_name(x["id"], x["en"]) for x in universe}
    return out | {i: uni.display_name(i) for i in (*uni.ETFS, *uni.ADRS)}


def save(engine, bars: pd.DataFrame, res: dict, universe: list[dict], names: dict[str, str], own: list[str], notes: list[str],
         rates: dict | None, session: str) -> None:
    from sqlalchemy import delete, select

    from twswing.web import db
    keep = {*res["used"], *own}
    counts = bars[bars["stock_id"].isin(keep)].groupby("stock_id").size()
    # 這次沒抓好的留著上次的天數（慢慢減），明天才認得出又是殘缺的一段
    was = {t: int(n * 0.97) for t, n in (db.get_kv(engine, "us_market_bars", None) or {}).items() if n > 20}
    db.set_kv(engine, "us_market_bars", was | {t: int(n) for t, n in counts.items()})
    rows = []
    for t, g in bars[bars["stock_id"].isin(keep)].sort_values("date").groupby("stock_id"):
        g = g.iloc[-us_board.KEEP_BARS:]
        rows.append({"stock_id": t, "date": g["date"].iloc[-1], "close": float(g["close"].iloc[-1]),
                     "data": {"d": list(g["date"]), "c": [round(float(x), 4) for x in g["close"]], "v": [int(x) for x in g["volume"]]}})
    db.upsert(engine, db.us_series, rows, chunk=50)
    old = (date.fromisoformat(session) - timedelta(days=60)).isoformat()
    with engine.begin() as conn:
        conn.execute(delete(db.us_series).where(db.us_series.c.date < old))
    have = {r.stock_id: (r.name, r.en) for r in db.read_df(engine, select(db.us_symbols)).itertuples(index=False)}
    en = {x["id"]: x["en"] for x in universe}
    changed = [{"stock_id": t, "name": n, "en": en.get(t)} for t, n in names.items() if have.get(t) != (n, en.get(t))]
    db.upsert(engine, db.us_symbols, changed)

    dash = res["dashboard"]
    dash["indexes"] = {k: v for k in uni.INDEXES if (v := index_series(bars, k))}
    fx = dash["indexes"].get("TWD=X")
    dash["adr"] = us_board.adr_view(bars[bars["date"] == session].set_index("stock_id")["close"], fx and fx["close"],
                                    tw_closes(engine, session))
    dash["rates"] = rates
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    dash["computed_at"] = now
    dash["missing"], dash["suspect"] = res["missing"], res["suspect"]
    db.set_kv(engine, "us_screener", db_clean(res["screener"]))
    db.set_kv(engine, "us_dashboard", db_clean(dash))
    db.set_kv(engine, "us_universe", universe)
    db.set_kv(engine, "us_market_run", {"date": session, "at": now, "notes": notes, "n": len(res["used"]),
                                        "missing": len(res["missing"]), "suspect": res["suspect"]})


def save_events(engine, bars: pd.DataFrame) -> None:
    """本益比要看財報之後有沒有分割；模擬帳戶要 QQQ 的配息。只留抓得到的這兩年多。"""
    from twswing.web import db
    if "split" in bars:
        s = bars[(bars["split"] > 0) & (bars["split"] != 1)]
        db.set_kv(engine, "us_splits", {t: [[r.date, float(r.split)] for r in g.itertuples()] for t, g in s.groupby("stock_id")})
    if "div" in bars:
        q = bars[(bars["stock_id"] == "QQQ") & (bars["div"] > 0)]
        db.set_kv(engine, "us_dividends", {"QQQ": {r.date: round(float(r.div), 6) for r in q.itertuples()}})


def db_clean(x):
    from twswing.web.dashboard import clean
    return clean(x)


# ---------- 主流程 ----------

def run(engine=None, now: datetime | None = None, fetch=download, get=get_text, pause=time.sleep) -> int:
    from twswing.web import db
    from twswing.web.us_daily import last_session, mask_private, tickers_to_track

    engine = engine or db.get_engine()
    db.init_db(engine)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # 失敗時會把代號印到公開的執行紀錄
    session = last_session(now)
    notes = []
    before = db.get_kv(engine, "us_universe", None) or uni.read_csv()
    universe, note = uni.fetch(get, before)
    if note:
        notes.append(note)
    if not universe:
        print("沒有成分股名單，這次不更新")
        return 1
    known = [*dict.fromkeys([*uni.INDEXES, *(x["id"] for x in universe), *uni.ETFS, *uni.ADRS])]
    own = [t for t in own_tickers(engine) if t not in known]
    start = (date.fromisoformat(session) - timedelta(days=HISTORY_DAYS)).isoformat()
    t0 = time.monotonic()
    bars = fetch_bars([*known, *own], start, session, fetch, pause, db.get_kv(engine, "us_market_bars", None))
    print(f"抓價格花了 {time.monotonic() - t0:.0f} 秒", flush=True)

    sp = [x["id"] for x in universe if x["sp"]]
    got = set(bars.loc[bars["date"] == session, "stock_id"])
    # 有當天收盤、而且長到算得出 200 日線的才算（標普裡本來就有幾檔剛上市，95% 留得下）
    size = bars.groupby("stock_id").size()
    cover = sum(t in got and size[t] >= 200 for t in sp) / max(1, len(sp))
    if "SPY" not in got or "QQQ" not in got or cover < MIN_COVER:
        print(f"美股市場頁沒更新：{session} 只抓到標普 500 裡的 {cover:.0%}，網站留著上一次的")
        db.set_kv(engine, "us_market_error", {"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                                              "date": session, "cover": round(cover, 3)})
        return 1
    rates = old_rates = (db.get_kv(engine, "us_dashboard", None) or {}).get("rates")
    try:
        rates = fetch_rates(session, get, old_rates)
    except Exception as exc:  # noqa: BLE001 留上次的，圖上寫得出是哪一天
        notes.append(f"美國公債殖利率沒抓到（{type(exc).__name__}）")
    late = [uni.INDEXES[t] for t in uni.INDEXES if t not in got]
    if late:
        notes.append(f"{'、'.join(late)} 還沒有 {session} 的數字，畫面上寫的是前一次的日期")
    names = names_for(universe)
    res = us_board.compute(bars, universe, session, names)
    if res["missing"]:
        notes.append(f"{len(res['missing'])} 檔沒有 {session} 的收盤，先不列")
    if res["suspect"]:
        notes.append(f"{'、'.join(res['suspect'])} 一天漲跌太大，確認是不是分割之前先不列")
    mine = bars[bars["stock_id"].isin(own)]
    days = us_board.trading_days(bars, session)
    odd = us_board.suspicious(*(us_board.wide(mine, k, days) for k in ("close", "adj_close", "split") if k in mine)) if len(mine) else []
    lost = [t for t in own if t not in got or t in odd]
    if lost:
        notes.append(f"你登記或自選的有 {len(lost)} 檔沒抓到")
    notes = mask_private(notes, [*tickers_to_track(engine), *own])
    save(engine, bars, res, universe, names, [t for t in own if t not in odd], notes, rates, session)
    save_events(engine, bars)
    b = res["dashboard"]["breadth"]
    print(f"美股市場頁 {session}：{len(res['used'])} 檔，標普 500 有 {b['above200'][-1]}% 站上 200 日線")
    for n in notes:
        print(n)
    return 0


def main() -> int:
    from twswing.web import db
    from twswing.web.us_daily import print_error
    try:
        return run()
    except Exception as exc:  # noqa: BLE001
        print_error(exc)
        try:
            db.set_kv(db.get_engine(), "us_market_error", {"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds")})
        except Exception:  # noqa: BLE001
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
