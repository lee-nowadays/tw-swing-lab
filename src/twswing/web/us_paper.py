"""美股模擬帳戶的存取：每天把價格、燈號和配息留一份，網站打開時從開始日重算。

    python -m twswing.web.us_paper      # 接在 us_market 後面跑；失敗不影響規則、持倉和其他頁

兩份資料：
- us_paper_bars：QQQ 的開盤、收盤和網站當天存的 200 日線燈號（照規則那個帳戶用）。
- us_mix_bars：VT、SPY、QQQ、SHY 從 2008 年 7 月（VT 剛上市）起的開盤、收盤、配息，每次整段重抓（分割、補到的配息自動就對了）。
設定：本金、開始日在 us_paper，自己填的比例在 us_paper_mix。和台股模擬帳戶、真的持倉都分開。
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import sys
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import select

from twswing.data.us import nyse_open
from twswing.sim import us_mix, us_paper as sim
from twswing.web import db
from twswing.web.trading_calendar import expected_us_day

CONFIG, BARS, DIVIDENDS, MIX, MIX_BARS = "us_paper", "us_paper_bars", "us_dividends", "us_paper_mix", "us_mix_bars"
CAPITAL, MIN_CAPITAL, MAX_CAPITAL = 30_000, 5_000, 10_000_000
START = "2026-01-02"      # 沒選過開始日時，和台股模擬帳戶同一天
SIDS = ("VT", "SPY", "QQQ", "SHY")
SINCE = "2007-06-01"      # VT 2008-06 上市；多抓一年，那時候 QQQ 才算得出 200 日線
FIRST = "2008-07-01"      # VT 剛上市那兩天的開盤價比前一天收盤高 4%，SPY 沒動，不能當買進價
# Yahoo 漏掉的配息（另外兩個網站都有）。Yahoo 補上就用 Yahoo 的
LOST = {"VT": {"2026-12-18": 1.1642}, "QQQ": {"2020-09-21": 0.3882}}
POINTS = 400              # 走勢圖最多幾個點
# 每一種回答一個問題：全球還是只押美國、同樣三成換成科技或短債差多少、全押科技、看 200 日線進出有沒有用
FIXED = (
    ("vt", "全買 VT（全球）", {"VT": 100}),
    ("spy", "全買 SPY（美國）", {"SPY": 100}),
    ("vt_qqq", "VT 七成＋QQQ 三成", {"VT": 70, "QQQ": 30}),
    ("vt_shy", "VT 七成＋短債三成", {"VT": 70, "SHY": 30}),
    ("own", "自己配", None),
    ("qqq", "全買 QQQ（科技）", {"QQQ": 100}),
)
RULE_NAME = "QQQ 照規則進出"


def next_session(day: str) -> str:
    d = date.fromisoformat(day) + timedelta(days=1)
    while not nyse_open(d.isoformat()):
        d += timedelta(days=1)
    return d.isoformat()


# ---------- 每天留一份 ----------

def bars(engine) -> list[dict]:
    p, s = db.us_prices.c, db.us_daily.c
    px = db.read_df(engine, select(p.date, p.open, p.close).where(p.stock_id == "QQQ").order_by(p.date))
    sig = {r.date: (bool(r.on), (json.loads(r.detail) if isinstance(r.detail, str) else r.detail or {}).get("dist"))
           for r in db.read_df(engine, select(s.date, s.on, s.detail)).itertuples(index=False)}
    # 只留有燈號的日子（資料庫最前面 200 天還算不出 200 日線）
    return [{"d": r.date, "o": round(float(r.open), 4) if r.open and r.open > 0 else None, "c": round(float(r.close), 4),
             "on": sig[r.date][0], "x": sig[r.date][1]} for r in px.itertuples(index=False) if r.date in sig and r.close]


def fetch_yahoo() -> pd.DataFrame:
    """長表（stock_id, date, open, close, div）。價格照分割調整過、沒照配息調整。"""
    import yfinance as yf
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        raw = yf.download(list(SIDS), start=SINCE, auto_adjust=False, actions=True, progress=False, group_by="ticker", threads=False)
    out = []
    for t in SIDS:
        g = raw[t].dropna(subset=["Close"])
        out.append(pd.DataFrame({"stock_id": t, "date": [d.strftime("%Y-%m-%d") for d in g.index], "open": g["Open"].to_numpy(float),
                                 "close": g["Close"].to_numpy(float), "div": g["Dividends"].fillna(0).to_numpy(float)}))
    return pd.concat(out, ignore_index=True)


def fetch_backup(since: str) -> pd.DataFrame:
    """備援只補最近幾天（沒有配息；Yahoo 回來後整段重抓就補上）。"""
    from twswing.web.us_daily import fetch_finmind
    return fetch_finmind(list(SIDS), since)[["stock_id", "date", "open", "close"]].assign(div=0.0)


def to_book(df: pd.DataFrame, session: str) -> dict:
    """長表 → us_mix_bars。四檔都有收盤的日子才留；200 日線的燈號用 us_daily 同一個算法。"""
    from twswing.web.us_daily import band_trend
    df = df[(df["close"] > 0) & (df["date"] <= session)].drop_duplicates(["stock_id", "date"], keep="last")
    c = df.pivot(index="date", columns="stock_id", values="close").sort_index()
    o = df.pivot(index="date", columns="stock_id", values="open").sort_index()
    if set(SIDS) - set(c.columns):
        raise ValueError("有一檔整段沒抓到")
    qqq = c["QQQ"].dropna()
    on, away = band_trend(qqq), qqq / qqq.rolling(200).mean() - 1
    days = [d for d in c.dropna(subset=list(SIDS)).index if d >= FIRST and nyse_open(d) and pd.notna(away[d])]
    num = lambda x: round(float(x), 4) if pd.notna(x) and x > 0 else None  # noqa: E731
    paid = df[df["div"] > 0]
    divs = {t: {r.date: round(float(r.div), 6) for r in paid[paid["stock_id"] == t].itertuples()} for t in SIDS}
    for t, more in LOST.items():
        divs[t] |= {d: v for d, v in more.items() if d <= session and not near(divs[t], d, 7)}
    return {"days": days, "px": {t: {"o": [num(x) for x in o.loc[days, t]], "c": [num(x) for x in c.loc[days, t]]} for t in SIDS},
            "divs": divs,
            "on": [int(x) for x in on[days]], "x": [round(float(x), 4) for x in away[days]]}


def near(divs: dict[str, float], day: str, gap: int) -> bool:
    d = date.fromisoformat(day)
    return any(abs((date.fromisoformat(x) - d).days) <= gap for x in divs)


def no_dividend(book: dict) -> list[str]:
    """去年這時候有配息、今年過了二十天還沒有的：只寫進執行紀錄，提醒去查是不是來源漏了。"""
    last, out = date.fromisoformat(book["days"][-1]), []
    for t, divs in book["divs"].items():
        for x in divs:
            due = date.fromisoformat(x) + timedelta(days=364)
            if timedelta(days=20) < last - due < timedelta(days=385) and not near(divs, due.isoformat(), 20):
                out.append(f"{t} {due.isoformat()[:7]}")
    return out


def check(book: dict, old: dict | None) -> None:
    """抓回來的有問題就不換掉存著的（一樣長、但內容壞掉的也擋）。"""
    if any(v.count(None) > len(v) / 100 for p in book["px"].values() for v in p.values()):
        raise ValueError("缺太多價格")
    if not old:
        return
    at = {d: i for i, d in enumerate(book["days"])}
    if any(d not in at for d in old["days"]):
        raise ValueError("少了以前有的日子")
    for t in SIDS:
        k = pd.Series([book["px"][t]["c"][at[d]] / c for d, c in zip(old["days"], old["px"][t]["c"])])
        if ((k / k.iloc[-1] - 1).abs() > sim.RESCALED).sum() > 5:  # 整段一起換比例是分割，只有一段不一樣就是壞的
            raise ValueError(f"{t} 以前的價格對不起來")
        if sum(not near(book["divs"][t], d, 7) for d in old["divs"][t]) > 2:
            raise ValueError(f"{t} 以前的配息不見了")


def extend(old: dict, df: pd.DataFrame, session: str) -> dict:
    """備援：只接在舊的後面。以前的價格對不起來（多半是分割）就不接。"""
    last = old["days"][-1]
    df = df[(df["close"] > 0) & (df["date"] >= last) & (df["date"] <= session)]
    c = df.pivot_table(index="date", columns="stock_id", values="close").reindex(columns=SIDS).dropna()
    o = df.pivot_table(index="date", columns="stock_id", values="open").reindex(columns=SIDS)
    if last not in c.index or any(abs(c.loc[last, t] / old["px"][t]["c"][-1] - 1) > sim.RESCALED for t in SIDS):
        return old
    new = [d for d in c.index if d > last and nyse_open(d)]
    return {**old, "days": old["days"] + new,
            "px": {t: {"o": old["px"][t]["o"] + [float(o.loc[d, t]) if o.loc[d, t] > 0 else None for d in new],
                       "c": old["px"][t]["c"] + [float(c.loc[d, t]) for d in new]} for t in SIDS},
            "on": old["on"] + [None] * len(new), "x": old["x"] + [None] * len(new)}  # 最近這幾天照規則的燈號在 us_paper_bars


def step_mix(engine, fetch=fetch_yahoo, backup=fetch_backup, session: str | None = None) -> str:
    """回傳一句寫進執行紀錄的話。"""
    from twswing.web.us_daily import last_session
    session, old, note = session or last_session(), db.get_kv(engine, MIX_BARS, None), ""
    try:
        book = to_book(fetch(), session)
        check(book, old)
    except Exception as exc:  # noqa: BLE001
        book, note = old, f"（Yahoo：{exc if type(exc) is ValueError else type(exc).__name__}）"
    if book and book["days"][-1] < session:
        try:
            book = extend(book, backup((date.fromisoformat(book["days"][-1]) - timedelta(days=5)).isoformat()), session)
        except Exception as exc:  # noqa: BLE001
            note += f"（備援：{type(exc).__name__}）"
    if not book:
        return f"大盤配法：抓不到價格，這次先沒有{note}"
    if book != old:
        db.set_kv(engine, MIX_BARS, book)
    lost = no_dividend(book)
    return f"大盤配法：{len(book['days'])} 天，{book['days'][0]} 到 {book['days'][-1]}{note}" + (f"（配息可能漏了：{'、'.join(lost)}）" if lost else "")


def step(engine) -> dict:
    """留一份最新的 QQQ 資料；第一次跑時設定從最新那天開始。"""
    divs = (db.get_kv(engine, DIVIDENDS, None) or {}).get("QQQ") or {}
    book = sim.merge(db.get_kv(engine, BARS, None), bars(engine), divs)
    db.set_kv(engine, BARS, book)
    if book["rows"] and not db.get_kv(engine, CONFIG, None):
        db.set_kv(engine, CONFIG, {"capital": CAPITAL, "start_on": book["rows"][-1]["d"]})
    return book


# ---------- 網站讀的 ----------

def rule_rows(rows: list[dict], divs: dict, mix: dict) -> tuple[list[dict], dict]:
    """照規則那個帳戶的每一天：網站存過的照存的，更早的用長的那份補（先換成同一個比例）。"""
    if not rows:
        return [], divs
    at, first = {d: i for i, d in enumerate(mix["days"])}, rows[0]["d"]
    if first not in at:
        return rows, divs
    px = mix["px"]["QQQ"]
    k = rows[0]["c"] / px["c"][at[first]]
    k = 1.0 if abs(k - 1) <= sim.RESCALED else k
    old = [{"d": d, "o": px["o"][i] and px["o"][i] * k, "c": px["c"][i] * k, "on": bool(mix["on"][i]), "x": mix["x"][i]} for d, i in at.items() if d < first]
    return old + rows, {**{d: v * k for d, v in mix["divs"]["QQQ"].items() if d < first}, **divs}


def same_days(rows: list[dict], mix: dict) -> tuple[list[dict], dict]:
    have = {r["d"] for r in rows}
    keep = [i for i, d in enumerate(mix["days"]) if d in have]
    days = [mix["days"][i] for i in keep]
    both = set(days)
    return [r for r in rows if r["d"] in both], {
        "days": days, "divs": mix["divs"], "px": {t: {k: [v[i] for i in keep] for k, v in p.items()} for t, p in mix["px"].items()}}


def settings(engine, mix: dict, last: str) -> dict:
    """選過開始日就照他選的；沒選過從 START 開始。"""
    cfg = {"capital": CAPITAL, "start_on": last, **(db.get_kv(engine, CONFIG, None) or {})}
    if mix and not cfg.get("requested_at"):
        cfg["start_on"] = min(max(START, mix["days"][0]), last)
    return cfg


def thin(n: int) -> list[int]:
    """圖上最多 POINTS 點，頭尾都在。賺賠和最多跌多少都是用每一天算的，和這裡無關。"""
    gap = max(1, -(-n // POINTS))
    return sorted({*range(0, n, gap), n - 1})


def view(engine) -> dict | None:
    book, mix = db.get_kv(engine, BARS, None), db.get_kv(engine, MIX_BARS, None)
    if not book or not book["rows"]:
        return None
    rows, divs = book["rows"], book["divs"]
    if mix:
        rows, divs = rule_rows(rows, divs, mix)
        rows, mix = same_days(rows, mix)  # 兩份停在不同天、中間少一天時，只比兩邊都有的日子
    last = rows[-1]["d"]
    cfg, following, want = settings(engine, mix, last), next_session(last), expected_us_day()
    own = db.get_kv(engine, MIX, None)
    runs = []
    for key, name, weights in FIXED if mix else ():
        weights = own if key == "own" else weights
        r = weights and us_mix.replay(mix, {s: w / 100 for s, w in weights.items()}, cfg["start_on"], cfg["capital"], following)
        runs.append((key, name, weights, r))
    if not mix:  # 價格還沒抓到（剛上線、來源壞了）：先照舊只有 QQQ
        runs.append(("qqq", "全買 QQQ（科技）", {"QQQ": 100}, one(sim.replay(rows, divs, cfg["start_on"], cfg["capital"], False))))
    runs.append(("rule", RULE_NAME, None, one(sim.replay(rows, divs, cfg["start_on"], cfg["capital"], True))))
    base = next((r for key, _, _, r in runs if key == "spy"), None)
    ran = next((r for *_, r in runs if r), None)
    days = [r["d"] for r in rows if ran and r["d"] >= ran["started_on"]]
    pick = thin(len(days)) if days else []
    accounts = [{"id": key, "name": name, "weights": weights, **({} if not r else {
        **{k: v for k, v in r.items() if k != "curve"}, "vs": base and r["return"] - base["return"],
        "curve": [round(r["curve"][i] / r["capital"] - 1, 5) for i in pick]})} for key, name, weights, r in runs]
    return {"config": {**cfg, "earliest_start": rows[0]["d"]}, "data_date": last, "next_session": following, "stale": last < want, "expected": want,
            "dates": [days[i] for i in pick], "accounts": accounts, "choices": list(SIDS),
            "costs": {"fee_rate": sim.FEE_RATE, "fee_min": sim.FEE_MIN, "slippage": sim.SLIPPAGE, "dividend_tax": sim.DIVIDEND_TAX, "drift": us_mix.DRIFT}}


def one(r: dict | None) -> dict | None:
    """us_paper 只有 QQQ 一檔：換成和配法一樣的樣子。"""
    if not r:
        return None
    p, o = r["position"], r["order"]
    out = {k: v for k, v in r.items() if k not in ("position", "order", "skipped")}
    return {**out, "curve": [x["equity"] for x in r["curve"]], "trades": [{**t, "sid": "QQQ"} for t in r["trades"]],
            "positions": [{**p, "sid": "QQQ"}] if p else [], "orders": [{**o, "sid": "QQQ"}] if o else [], "short": ["QQQ"] if r["skipped"] else []}


# ---------- 設定 ----------

def set_config(engine, capital: float, start_on: str | None) -> dict:
    """start_on 空白＝下一個美股交易日收盤開始。"""
    v = view(engine)
    if not v:
        raise ValueError("美股資料還沒準備好，等下一次更新")
    capital, following, earliest = round(float(capital)), v["next_session"], v["config"]["earliest_start"]
    if not MIN_CAPITAL <= capital <= MAX_CAPITAL:
        raise ValueError(f"本金要在 {MIN_CAPITAL:,} 到 {MAX_CAPITAL:,} 美元之間")
    if start_on:
        try:
            date.fromisoformat(start_on)
        except ValueError as err:
            raise ValueError("開始日期要像 2026-01-05 這樣寫") from err
        if not earliest <= start_on <= following:
            raise ValueError(f"開始日期要在 {earliest} 到 {following} 之間")
    cfg = {"capital": capital, "start_on": start_on or following,
           "requested_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    db.set_kv(engine, CONFIG, cfg)
    return cfg


def set_mix(engine, weights: dict[str, int]) -> dict:
    """自己填的比例（%）。0 的不存。"""
    weights = {s: int(weights[s]) for s in SIDS if weights.get(s)} if set(weights) <= set(SIDS) else {}
    if not weights or min(weights.values()) < 0:
        raise ValueError(f"只能填 {'、'.join(SIDS)}，每一檔 0 到 10 成")
    if sum(weights.values()) != 100:
        raise ValueError(f"加起來要剛好 10 成，現在是 {sum(weights.values()) / 10:g} 成")
    db.set_kv(engine, MIX, weights)
    return weights


def main() -> int:
    from twswing.web.us_daily import print_error
    try:
        engine = db.get_engine()
        db.init_db(engine)
        book = step(engine)
        print(f"美股模擬帳戶：資料 {len(book['rows'])} 天，到 {book['rows'][-1]['d'] if book['rows'] else '（沒有）'}")
        print(step_mix(engine))
        return 0
    except Exception as exc:  # noqa: BLE001
        print_error(exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
