"""隔日沖紙上記錄：一天要記什麼。跟 features、book、model 一起鎖住（config/overnight_lock.json），第一筆之後不改。"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from twswing.data.us import nyse_open
from twswing.overnight import book, features
from twswing.web.trading_calendar import TAIPEI, next_tw_day, session_day, tw_open

VARIANTS = ("main", "at1324", "close_info")
MIN_USABLE = 0.90  # 有合格分 K 的股票不到這個比例就先不記
MAX_SAME = 0.60  # 13:24 的價等於收盤的比例：平常 15%～40%，超過就是來源把收盤混進來了，不能用
MAX_ASK = 8  # 預告表抓不到時，最多問 FinMind 幾檔


def deadline(day: str, holidays: set[str]) -> datetime:
    """day 那天最晚什麼時候要存進去：下一個交易日 09:00（台北）。"""
    return datetime.fromisoformat(next_tw_day(day, holidays)).replace(hour=9, tzinfo=TAIPEI)


def first_day(now: datetime, holidays: set[str]) -> str:
    """開始日：第一次執行時的那個交易日（還沒過它的期限），不然就是下一個交易日。"""
    d = session_day(now)
    if not tw_open(date.fromisoformat(d), holidays) or now >= deadline(d, holidays):
        d = next_tw_day(d, holidays)
    return d


def us_session_before(day: str) -> str:
    """台股 day 開盤前，最後一個美股交易日。"""
    d = date.fromisoformat(day) - timedelta(days=1)
    while not nyse_open(d.isoformat()):
        d -= timedelta(days=1)
    return d.isoformat()


def still_held(df: pd.DataFrame, variant: str, day: str) -> bool:
    """前一檔在 day 開盤還沒賣掉（開盤跌停，或還沒有成交）。"""
    x = df[(df["variant"] == variant) & (df["status"] == "bought") & (df["date"] < day)]
    return bool((x["sell_date"].isna() | (x["sell_date"] > day) | ((x["sell_date"] == day) & x["sell_at"].isin(["close", "forced"]))).any())


def choose(ids: list[str], next_day: str, market: dict, lists: dict, ask) -> tuple[str | None, int, bool]:
    """照名次往下，跳過下一個交易日除權息的。回傳（代號、跳過幾檔、這檔有沒有查到預告）。
    ask(代號)：預告表抓不到的市場才問，True／False／None（問不到）。"""
    for i, sid in enumerate(ids):
        known = lists.get(market.get(sid))
        ex = (next_day, sid) in known if known is not None else ask(sid)
        if ex:
            continue
        return sid, i, ex is not None
    return None, len(ids), True


def make_rows(day: str, next_day: str, F: features.DayFeatures, model, reg: dict, market: dict, lists: dict, ask,
              held: dict[str, bool]) -> list[dict]:
    """day 這天三種做法各一列。"""
    cache: dict[str, bool | None] = {}

    def asked(sid):
        if sid not in cache:
            cache[sid] = ask(sid) if len(cache) < MAX_ASK else None
        return cache[sid]
    at = {s: i for i, s in enumerate(F.stock_id)}
    out = {}
    for v, side in (("main", F.cut), ("close_info", F.close)):
        r = {"variant": v, "date": day}
        if held.get(v):
            out[v] = {**r, "status": "held", "reason": "前一檔還沒賣掉"}
            continue
        pred = model.predict(side)
        ids = [str(F.stock_id[k]) for k in book.rank(pred, side.can, reg["rule"]["min_pred"])]
        sid, skipped, checked = choose(ids, next_day, market, lists, asked)
        notes = [f"前面 {skipped} 檔隔天除權息"] if skipped else []
        r["n_over"] = len(ids) - skipped
        if sid is None:
            out[v] = {**r, "status": "none", "reason": "、".join(notes) or None}
            continue
        k = at[sid]
        if not checked:
            notes.append("沒查到除權息預告")
        r.update(stock_id=sid, pred=float(pred[k]), price_1324=float(F.price[k]) if F.has[k] else None)
        if F.limit_up[k]:
            out[v] = {**r, "status": "not_filled", "reason": "、".join(["收盤鎖漲停", *notes])}
        else:
            out[v] = {**r, "status": "bought", "buy": float(F.close_px[k]), "reason": "、".join(notes) or None}
    m = out["main"]
    a = {**m, "variant": "at1324"}  # 同一檔，13:24 就買
    if held.get("at1324") and m["status"] != "held":
        a = {"variant": "at1324", "date": day, "status": "held", "reason": "前一檔還沒賣掉"}
    elif m["status"] in ("bought", "not_filled"):
        a.update(status="bought", buy=m["price_1324"], reason=m["reason"] if m["status"] == "bought" else None)
    return [m, a, out["close_info"]]
