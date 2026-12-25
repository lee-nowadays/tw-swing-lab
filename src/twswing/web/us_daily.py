"""美股每天收盤後跑一次（GitHub Actions，台灣時間清晨）：抓 QQQ 等日K → 算燈號 → 寫進資料庫。

規則（研究見 research/us 分支）：QQQ 收盤站上 200 日線 ×1.01 就持有 QQQ，跌破 200 日線 ×0.99 就賣出放現金，
中間維持原狀。訊號用當天收盤算，下一個美股交易日照做。
另外一個模擬實驗：QLD 在 QQQ 站上 200 日線時，部位 = 30% ÷（2 × QQQ 近 20 日波動度），
取 0／25／50／75／100%，跨一格才調整。TQQQ 波動度版第三輪移除，每天不算（回測頁只留一行歷史數字當對照）；
TQQQ 的日K照樣抓，持倉有 TQQQ 時賣出提醒和搜尋要用。

    python -m twswing.web.us_daily                 # 抓最新資料並算到最後一天
    python -m twswing.web.us_daily --recompute     # 不抓資料，用資料庫裡的重算

需要環境變數 DATABASE_URL。資料先用 yfinance，失敗再用 FinMind（不帶金鑰，不佔台股那邊的額度）。
"""

from __future__ import annotations

import logging
import re

import argparse
import contextlib
import io
import json
import sys
import traceback
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from twswing.data.us import nyse_open
from twswing.web import db

NY = ZoneInfo("America/New_York")
KEEP_DAYS = 760
HISTORY_DAYS = 260  # 每次重算並存最近多少個交易日的燈號（給細節頁的走勢圖）
BAND = 0.01
RESCALED = 0.01  # 同一天的收盤和資料庫差超過 1%：股票分割後，來源把以前的價格都改過了
WAIT_SESSIONS = 5  # 等第一個來源最多幾個交易日；再久就照備援的存（真的大跌、或只有備援有的代號，不能一直沒有價格）
JUMP = (0.6, 1.7)  # 備援來源一天跌超過四成、漲超過七成：多半是分割但以前的價格沒跟著改
TARGET_VOL = 0.30
BASE = {
    "QQQ": "Invesco 那斯達克 100 ETF",
    "SPY": "SPDR 標普 500 ETF",
    "QLD": "ProShares 那斯達克 100 兩倍",
    "TQQQ": "ProShares 那斯達克 100 三倍",
}
QQQ_FAMILY = ("QQQ", "QLD", "TQQQ")


# ---------- 抓資料 ----------

def last_session(now: datetime | None = None) -> str:
    """美東時間 16:30 之後算今天，之前算前一個交易日。"""
    now = (now or datetime.now(timezone.utc)).astimezone(NY)
    d = now.date() if (now.hour, now.minute) >= (16, 30) else now.date() - timedelta(days=1)
    while not nyse_open(d.isoformat()):
        d -= timedelta(days=1)
    return d.isoformat()


def fetch_yfinance(tickers: list[str], start: str) -> pd.DataFrame:
    import yfinance as yf

    raw = yf.download(tickers, start=start, auto_adjust=False, actions=False, progress=False,
                      group_by="ticker", threads=False)
    out = []
    for t in tickers:
        if isinstance(raw.columns, pd.MultiIndex):
            if t not in raw.columns.get_level_values(0):
                continue
            df = raw[t]
        else:
            df = raw
        df = df.dropna(subset=["Close"])
        if df.empty:
            continue
        out.append(pd.DataFrame({
            "stock_id": t, "date": [d.strftime("%Y-%m-%d") for d in df.index],
            "open": df["Open"].to_numpy(), "high": df["High"].to_numpy(), "low": df["Low"].to_numpy(),
            "close": df["Close"].to_numpy(), "adj_close": df["Adj Close"].to_numpy(),
            "volume": df["Volume"].fillna(0).astype("int64").to_numpy(),
        }))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def fetch_finmind(tickers: list[str], start: str) -> pd.DataFrame:
    from twswing.data.finmind import BACKOFF_402_DAILY, FinMindClient
    from twswing.data.us import to_us_prices

    # 不帶金鑰：每小時 300 次，夠用。這個工作最多 20 分鐘，402 不能照預設等將近兩小時
    client = FinMindClient(None, max_per_hour=250, backoff_402=BACKOFF_402_DAILY,
                           log=lambda text: print(mask_private([text], tickers)[0], flush=True))
    out = []
    for t in tickers:
        df = client.fetch("USStockPrice", t, start_date=start)
        if df.empty:
            continue
        p = to_us_prices(df)
        if "Volume" in df:
            vol = df.drop_duplicates(["stock_id", "date"], keep="last").set_index(["stock_id", "date"])["Volume"]
            p["volume"] = pd.to_numeric(vol.reindex(list(zip(p["stock_id"], p["date"]))).to_numpy(),
                                        errors="coerce")
            p["volume"] = p["volume"].fillna(0).astype("int64")
        out.append(p)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def tickers_to_track(engine) -> list[str]:
    held = db.read_df(engine, select(db.holdings.c.stock_id).distinct())["stock_id"]
    return list(BASE) + sorted({s.upper() for s in held if db.is_us(s)} - set(BASE))


def full_start(session: str) -> str:
    return (date.fromisoformat(session) - timedelta(days=KEEP_DAYS)).isoformat()


def fetch_start(engine, tickers: list[str], session: str) -> str:
    """每檔從資料庫最後一天往前 10 天重抓（補修正過的資料）；沒有資料的從兩年前開始。"""
    p = db.us_prices
    have = db.read_df(engine, select(p.c.stock_id, func.max(p.c.date).label("d")).group_by(p.c.stock_id))
    last = dict(zip(have["stock_id"], have["d"]))
    full = full_start(session)
    starts = [(date.fromisoformat(last[t]) - timedelta(days=10)).isoformat() if t in last else full for t in tickers]
    return min(starts)


def fetch(engine, session: str, fetchers=None) -> tuple[pd.DataFrame, str, list[str]]:
    tickers = tickers_to_track(engine)
    start = fetch_start(engine, tickers, session)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # yfinance 失敗時會把代號印到公開的執行紀錄
    notes = []
    fetchers = fetchers or (("yfinance", fetch_yfinance), ("FinMind", fetch_finmind))
    best = (pd.DataFrame(), "")
    for i, (name, fn) in enumerate(fetchers):
        try:
            df = fn(tickers, start)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"{name} 失敗：{exc}")
            continue
        has_qqq = not df.empty and ((df["stock_id"] == "QQQ") & (df["date"] == session)).any()
        if has_qqq:
            got = set(df["stock_id"])
            df = refetch_rescaled(engine, df, fn, start, session, backup=i > 0)
            held = {t for t in got - set(df["stock_id"]) if not waited(engine, t, session)}  # 分割後整段沒抓到、這次先不存的：也不能拿別的來源的來接
            df = fill_missing(engine, df, fetchers[i + 1:], tickers, start, session, notes, held)
            return df, name, mask_private(notes, tickers)
        notes.append(f"{name} 還沒有 {session} 的 QQQ")
        if best[0].empty and not df.empty:
            best = (refetch_rescaled(engine, df, fn, start, session, backup=i > 0), name)
    return best[0], best[1], mask_private(notes, tickers)


def one_scale(df: pd.DataFrame, old: pd.DataFrame) -> pd.DataFrame:
    """備援來源不一定會跟著分割改以前的價格（第一個來源會）：不能讓資料庫裡一半新、一半舊。old＝資料庫同一段的收盤。
    - 以前的日子對不起來、而且跳那一下的是這個來源：資料庫的才對，只留跳完之後的日子
    - 新的日子比前一天跳一大段：先不存那一檔，等第一個來源回來"""
    keep = []
    for t, g in df.groupby("stock_id", sort=False):
        px = g.set_index("date")["close"].sort_index()
        was = old[old["stock_id"] == t].set_index("date")["was"]
        both = [d for d in px.index if d in was.index and px[d] > 0 and was[d] > 0]
        bad = [d for d in both if abs(px[d] / was[d] - 1) > RESCALED]
        after = [d for d in both if bad and d > bad[-1]]
        if after:
            jump = lambda s: abs(np.log(s[after[0]] / s[bad[-1]]))  # noqa: E731
            if jump(px) > jump(was):
                g = g[g["date"] > bad[-1]]
        if both:
            move = px[px.index >= both[-1]].pct_change().dropna() + 1
            jumped = move.index[(move < JUMP[0]) | (move > JUMP[1])]
            # QQQ、SPY 要算規則、一天也不會真的跌四成：一直等。其他的新價格已經連續幾天就不再等
            if len(jumped) and (t in ("QQQ", "SPY") or (px.index >= jumped[-1]).sum() < WAIT_SESSIONS):
                continue
        keep.append(g)
    return pd.concat(keep, ignore_index=True) if keep else df.iloc[0:0]


def waited(engine, t: str, session: str) -> bool:
    """這一檔已經 WAIT_SESSIONS 個交易日沒有新價格了（QQQ、SPY 不算，見 one_scale）。"""
    p = db.us_prices
    last = db.read_df(engine, select(func.max(p.c.date).label("d")).where(p.c.stock_id == t))["d"].iloc[0]
    days = pd.bdate_range(last, session)[1:] if last else []
    return t not in ("QQQ", "SPY") and sum(nyse_open(d.strftime("%Y-%m-%d")) for d in days) >= WAIT_SESSIONS


def refetch_rescaled(engine, df: pd.DataFrame, fn, start: str, session: str, backup: bool = False) -> pd.DataFrame:
    """股票分割後，來源會把以前的價格也改成新的比例，但平常只重抓最近 10 天：前面留著舊比例，均線就錯了。
    重疊的日子收盤對不起來的那幾檔，整段（兩年）重抓；抓不到就這次先不存那一檔，下次再試。平常不多抓。
    backup＝這是備援來源的資料，先過 one_scale。"""
    full = full_start(session)
    if df.empty or (start <= full and not backup):
        return df
    p = db.us_prices
    old = db.read_df(engine, select(p.c.stock_id, p.c.date, p.c.close.label("was")).where(p.c.date >= start))
    if backup:
        df = one_scale(df, old)
        if df.empty or start <= full:
            return df
    both = df.merge(old, on=["stock_id", "date"])
    both = both[(both["close"] > 0) & (both["was"] > 0)]
    moved = sorted(set(both.loc[(both["close"] / both["was"] - 1).abs() > RESCALED, "stock_id"]))
    if not moved:
        return df
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            whole = fn(moved, full)
    except Exception:  # noqa: BLE001
        whole = pd.DataFrame()
    first = db.read_df(engine, select(p.c.stock_id, func.min(p.c.date).label("d")).where(p.c.stock_id.in_(moved))
                       .group_by(p.c.stock_id))
    # 要從資料庫最早那天附近開始才算整段（差幾天是假日），不然還是一半新、一半舊
    need = {t: (max(date.fromisoformat(d), date.fromisoformat(full)) + timedelta(days=7)).isoformat()
            for t, d in zip(first["stock_id"], first["d"])}
    got = [] if whole.empty else [t for t, g in whole.groupby("stock_id") if t in need and g["date"].min() <= need[t]]
    parts = [df[~df["stock_id"].isin(moved)]] + ([whole[whole["stock_id"].isin(got)]] if got else [])
    return pd.concat(parts, ignore_index=True)


def fill_missing(engine, df: pd.DataFrame, others, tickers: list[str], start: str, session: str,
                 notes: list[str], held: set[str] = frozenset()) -> pd.DataFrame:
    """有 QQQ、但少了幾檔當天的資料：只拿缺的去問下一個來源。還是沒有就留一句話，持股只寫檔數；不影響其他檔。
    held：故意先不存的，不問別的來源（以前的價格還是舊比例，接上去就混在一起了）。"""
    def lacking(d):
        return [t for t in tickers if d.empty or not ((d["stock_id"] == t) & (d["date"] == session)).any()]

    missing = lacking(df)
    for _, fn in others:
        ask = [t for t in missing if t not in held]
        if not ask:
            break
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                more = fn(ask, start)
        except Exception:  # noqa: BLE001
            continue
        got = set(ask) - set(lacking(more))
        if got:
            more = refetch_rescaled(engine, more[more["stock_id"].isin(got)], fn, start, session, backup=True)
            held = set(held) | (got - set(more["stock_id"]))
            df = pd.concat([df[~df["stock_id"].isin(got)], more], ignore_index=True)
            missing = lacking(df)
    base = [t for t in missing if t in BASE]
    if base:
        notes.append(f"{'、'.join(base)} 沒抓到 {session} 的資料")
    if len(missing) > len(base):
        notes.append(f"持股有 {len(missing) - len(base)} 檔沒抓到 {session} 的資料")
    return df


def mask_private(notes: list[str], tickers: list[str]) -> list[str]:
    """執行紀錄是公開的（repo 公開）：錯誤訊息裡如果出現你持股的美股代號（基本追蹤的 QQQ、SPY 等以外），換成「你的持股」。"""
    private = [t for t in tickers if t not in BASE]
    out = []
    for n in notes:
        for t in sorted(private, key=len, reverse=True):
            edge = "A-Z" if len(t) > 2 else "A-Za-z0-9"  # 一兩個字母的代號要單獨出現才算，不然會把一般的字切開（F 和 FinMind）
            n = re.sub(rf"(?<![{edge}]){re.escape(t)}(?![{edge}])", "（你的持股）", n)
        out.append(n)
    return out


def print_error(exc: Exception) -> None:
    """出錯時印在哪裡、是什麼錯：只留看得懂的那一句，不印整段 SQL 和整列內容，持股寫「你的持股」。"""
    print("".join(traceback.format_tb(exc.__traceback__)), end="", file=sys.stderr)
    text = re.split(r"DETAIL:|\[SQL:", str(exc))[0].strip()
    try:
        text = mask_private([text], tickers_to_track(db.get_engine()))[0]
    except Exception:  # noqa: BLE001 讀不到持股清單：資料庫連不上的訊息照印，其他只印種類
        text = text if isinstance(exc, OperationalError) else "這時讀不到資料庫"
    print(f"{type(exc).__name__}：{text}", file=sys.stderr)


def store(engine, df: pd.DataFrame, session: str) -> None:
    if df.empty:
        return
    df = df[(df["close"] > 0) & (df["date"] <= session)]
    db.upsert(engine, db.us_prices, df)
    have = set(db.read_df(engine, select(db.us_symbols.c.stock_id))["stock_id"])
    db.upsert(engine, db.us_symbols, [{"stock_id": t, "name": BASE.get(t)} for t in set(df["stock_id"]) - have])


# ---------- 燈號 ----------

def band_trend(p: pd.Series, n: int = 200, band: float = BAND) -> pd.Series:
    """收盤 > 均線×(1+band) 進場，< 均線×(1−band) 出場，中間維持。均線不足 n 天為 0。"""
    ma = p.rolling(n).mean()
    s = pd.Series(np.nan, index=p.index)
    s[p > ma * (1 + band)] = 1.0
    s[p < ma * (1 - band)] = 0.0
    return s.ffill().fillna(0.0).where(ma.notna(), 0.0)


def vol_target(qqq: pd.Series, lev: int, target: float = TARGET_VOL) -> pd.Series:
    """研究裡的對照規則：QQQ 站上 200 日線時，部位 = 目標波動 ÷（槓桿 × QQQ 近 20 日年化波動），四段、跨一格才換。"""
    trend = band_trend(qqq, 200, 0.0)
    vol = qqq.pct_change().rolling(20).std() * np.sqrt(252)
    raw = ((trend * (target / (lev * vol)).clip(upper=1.0)).fillna(0) * 4).round() / 4
    out, cur = [], 0.0
    for x in raw.to_numpy():
        if x == 0 or abs(x - cur) >= 0.25:
            cur = float(x)
        out.append(cur)
    return pd.Series(out, index=qqq.index)


def closes(engine, tickers=("QQQ", "SPY")) -> pd.DataFrame:
    p = db.us_prices
    df = db.read_df(engine, select(p.c.stock_id, p.c.date, p.c.close).where(p.c.stock_id.in_(list(tickers))))
    return df.pivot(index="date", columns="stock_id", values="close").sort_index()


def compute(px: pd.DataFrame) -> list[dict]:
    qqq = px["QQQ"].dropna()
    if len(qqq) < 200:
        raise RuntimeError(f"QQQ 只有 {len(qqq)} 天資料，不夠算 200 日線")
    ma = qqq.rolling(200).mean()
    on = band_trend(qqq)
    alts = {"QLD": vol_target(qqq, 2)}  # TQQQ 版已移除，不算
    vol = qqq.pct_change().rolling(20).std() * np.sqrt(252)
    spy = px["SPY"].reindex(qqq.index) if "SPY" in px else pd.Series(np.nan, index=qqq.index)
    spy_ma = spy.rolling(200).mean()
    flips = on.diff().fillna(0) != 0
    # 資料只留兩年多：第一次看得出強弱的那天，不知道是那天轉的還是更早，起算日留空（網站就不寫「起」）
    known = qqq.index[(qqq > ma * (1 + BAND)) | (qqq < ma * (1 - BAND))]
    rows = []
    for i in range(max(200, len(qqq) - HISTORY_DAYS), len(qqq)):
        d = qqq.index[i]
        last_flip = flips.iloc[:i + 1][flips.iloc[:i + 1]].index
        is_on = bool(on.iloc[i])
        dist = float(qqq.iloc[i] / ma.iloc[i] - 1)
        detail = {
            "qqq": round(float(qqq.iloc[i]), 2), "ma200": round(float(ma.iloc[i]), 2), "dist": round(dist, 4),
            "band": BAND, "changed": bool(flips.iloc[i]),
            "since": last_flip[-1] if len(last_flip) and last_flip[-1] != known[0] else None,
            "vol20": None if pd.isna(vol.iloc[i]) else round(float(vol.iloc[i]), 4),
            "spy": None if pd.isna(spy.iloc[i]) else round(float(spy.iloc[i]), 2),
            "spy_ma200": None if pd.isna(spy_ma.iloc[i]) else round(float(spy_ma.iloc[i]), 2),
            "alternatives": {k: float(v.iloc[i]) for k, v in alts.items()},
        }
        detail["summary"] = summary_text(is_on, dist, detail["changed"])
        rows.append({"date": d, "on": is_on, "exposure": 1.0 if is_on else 0.0, "detail": detail})
    return rows


def summary_text(on: bool, dist: float, changed: bool) -> str:
    """存進 us_daily 的一句話：只寫 QQQ 200 日線規則的狀態，不寫「買進 QQQ」「賣掉放現金」
    （協調者裁定 12/21：網站不對你的真錢做任何買賣建議；文字在 siteinfo.us_rule_state，有測試）。"""
    from twswing.siteinfo import us_rule_state
    return us_rule_state(on, dist, BAND, changed)["line"]


def compute_and_store(engine) -> dict:
    rows = compute(closes(engine))
    db.upsert(engine, db.us_daily, rows)
    return rows[-1]


# ---------- 主流程 ----------

def adopt_told(engine) -> None:
    """推播要和「上次說過的」比；剛上這個做法、還沒有時，存新資料之前從資料庫最後一天接起來。
    最後那天自己就有變、又還沒推過，從變之前接。更早的變動不補。"""
    from twswing.web import push  # noqa: PLC0415
    if db.get_kv(engine, push.TOLD_US):
        return
    t = db.us_daily
    df = db.read_df(engine, select(t.c.date, t.c.on, t.c.detail).order_by(t.c.date.desc()).limit(1))
    if df.empty:
        return
    day, on, detail = df.iloc[0]
    detail = json.loads(detail) if isinstance(detail, str) else detail or {}
    untold = (bool(detail.get("changed")) and bool(push.subs(engine))
              and f"us:{day}" not in (db.get_kv(engine, push.SENT_KEY) or []))
    db.set_kv(engine, push.TOLD_US, {"date": day, "on": bool(on) != untold})


def night_missing(got: str | None, session: str) -> int:
    """run 的結束代碼。該有的那個交易日（session，休市日不算）QQQ 還沒進資料庫就回 1，GitHub 那次執行會變紅、寄信。
    抓到的已經存好，下一次會往前補；網站不當成更新失敗（us_last_error 只記程式出錯），只照日期說資料停在哪天。
    只看 QQQ：持股少一檔只寫檔數，不用變紅。"""
    if (got or "") >= session:
        return 0
    print(f"注意：最新只有 {got or '（沒有）'} 的資料，應該要有 {session}")
    return 1


def run(engine=None, fetchers=None, now: datetime | None = None) -> int:
    engine = engine or db.get_engine()
    db.init_db(engine)
    session = last_session(now)
    df, source, notes = fetch(engine, session, fetchers)
    for n in notes:
        print(n, flush=True)
    if df.empty:
        db.set_kv(engine, "us_last_check", {"date": session, "status": "no_data", "notes": notes})
        print(f"抓不到美股資料（{session}），資料庫維持原樣")
        p = db.us_prices  # 重跑時資料早就齊了、只是這次來源連不上：不用變紅
        return night_missing(db.read_df(engine, select(func.max(p.c.date).label("d"))
                                        .where(p.c.stock_id == "QQQ"))["d"].iloc[0], session)
    try:
        adopt_told(engine)
    except Exception as err:  # noqa: BLE001
        print(f"推播的狀態沒接上：{err}", flush=True)
    store(engine, df, session)
    last = compute_and_store(engine)
    db.prune_us(engine, (date.fromisoformat(session) - timedelta(days=KEEP_DAYS)).isoformat())
    db.set_kv(engine, "us_last_run", {"date": last["date"], "source": source, "notes": notes,
                                      "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    try:
        from twswing.web import push  # noqa: PLC0415

        # 和上次說過的比，不看那天有沒有變：資料晚一天才來、或上次沒送到，都還補得到。
        # 全新的資料庫（連一天都沒有）只記下狀態、不推
        told = db.get_kv(engine, push.TOLD_US) or {"on": last["on"]}
        lines = push.us_changes({"on": last["on"], "detail": {"changed": last["on"] != told["on"]}})
        r = push.tell(engine, push.TOLD_US, {"date": last["date"], "on": last["on"]}, lines, f"us:{last['date']}",
                      "美股規則有變動")
        if r:
            print(f"推播：成功 {r['sent']}、失敗 {r['failed']}、移除 {r['removed']}", flush=True)
    except Exception as err:  # noqa: BLE001
        print(f"推播沒送出：{err}", flush=True)
    state = "持有 QQQ" if last["on"] else "放現金"
    print(f"美股 {last['date']}：{state}。{last['detail']['summary']}（資料來源 {source}）")
    return night_missing(last["date"], session)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="美股收盤後更新網站資料")
    ap.add_argument("--recompute", action="store_true", help="不抓資料，只用資料庫裡的資料重算")
    args = ap.parse_args(argv)
    try:
        if args.recompute:
            engine = db.get_engine()
            db.init_db(engine)
            print(compute_and_store(engine))
            return 0
        return run()
    except Exception as exc:  # noqa: BLE001
        print_error(exc)
        from twswing.web.daily import record_error
        record_error("us_last_error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
