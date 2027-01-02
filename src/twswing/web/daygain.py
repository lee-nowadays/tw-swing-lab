"""持倉每一列「那一天」賺賠多少（1/2）：GET /api/holdings 的 day_pnl、day_base。只算數字，不讀資料庫、不改任何資料。

- 前一個交易日的收盤先還原成那天的價位（台股照 adjust.py 的除息、減資、分割，美股照還原價），除息、分割那天才不會變成假的大賠。
- 那天才買的從成交價算起（新的一檔沒有明細，用登記的均價，含買進手續費），那天賣掉的算到賣出價，不含手續費。轉入、配股、分割多出來的不是買的，照前一天就有的算。
- 股數是那一天收盤時的：資料還停在前一天、今天才記的買賣不算進去。
- 有一樣不知道就整列不給（None），不猜。"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pandas as pd

from twswing.data.adjust import adjustment_factors
from twswing.web.trading_calendar import TAIPEI

EARLY = 30  # 分割前會停止買賣幾天，明細記在那幾天的也算這一次（同 splits.py）
RECORDED = ("match", "cost_adjust")

ymd = lambda v: str(v or "")[:10]  # noqa: E731


def made_on(h: dict) -> str:
    at = h["created_at"]
    if at is None or pd.isna(at):
        return ""
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(TAIPEI).date().isoformat()


def lots(h: dict, entries: list[dict], sales: list[dict], changed: list[str], day: str, split: bool) -> tuple[int, list, list] | None:
    """day 那天：（那天之前就有的股數, [(買進股數, 價格)], [(賣出股數, 價格)]）。說不準就是 None。

    entries：這一列的明細；sales：那天起賣掉一部分、但不在明細裡的（登記的股數已經扣掉它們，要加回去）；
    changed：直接改過股數的日子（money.note_trade）；split：那天分割或減資。"""
    bought_on, made = ymd(h["bought_on"]), made_on(h)
    rows = sorted((x for x in entries if x["kind"] != "open"), key=lambda x: (ymd(x["date"]), x["id"]))
    recorded = max((ymd(x["date"]) for x in rows if x["kind"] in RECORDED), default="")
    if any(d >= day and d not in (bought_on, "") and d > recorded for d in changed):
        return None  # 沒有明細的改過股數：不知道是買是賣、多少錢
    first = [x for x in entries if x["kind"] == "open"] if entries else [{"shares": h["shares"], "price": h["cost"]}]
    n = sum(x["shares"] for x in first) + sum(t["shares"] for t in sales)
    kept, buys, sells = 0, [], [(t["shares"], t["price"]) for t in sales if ymd(t["sold_on"]) == day]
    if n and bought_on == day:
        buys.append((n, first[0]["price"]))
    elif n and (bought_on or made or day) < day:
        kept = n
    elif n and not bought_on:
        return None  # 沒填買進日期、那天或之後才登記的：不知道是不是那天買的
    if split and kept and made < day:  # 分割那天：要看得出股數已經是分割後的
        since = (date.fromisoformat(day) - timedelta(days=EARLY)).isoformat()
        if not any(since <= ymd(x["date"]) <= day and x["kind"] in ("split", "stock_dividend") or ymd(x["date"]) == day and x["kind"] == "match" for x in rows):
            return None
    for x in rows:
        d, k = ymd(x["date"]), x["kind"]
        if d > day:
            break
        if k == "buy" and d == day:
            buys.append((x["shares"], x["price"]))
        elif k in ("buy", "transfer_in", "stock_dividend", "split"):
            kept += x["shares"]
        elif k == "sell" and d == day:
            sells.append((x["shares"], x["price"]))
        elif k == "sell":
            kept -= x["shares"]
        elif k == "match" and (d < day or split and not buys and not sells):
            kept = x["shares"]
        elif k == "match" and x["shares"] != left(kept, buys, sells):
            return None  # 那天照券商改了股數：差的那些不知道是買是賣、多少錢
    if kept < 0 or left(kept, buys, sells) < 0 or any(p is None for _, p in buys + sells):
        return None
    return kept, buys, sells


def left(kept: int, buys: list, sells: list) -> int:
    return kept + sum(n for n, _ in buys) - sum(n for n, _ in sells)


def gain(got: tuple[int, list, list] | None, close: float, prev: float | None) -> tuple[float, float] | None:
    """（那天賺賠, 算 % 的分母）。分母＝那天之前就有的 × 還原後前收 ＋ 那天買的 × 成交價；那天還沒有這檔的兩個都是 0。"""
    if got is None or (got[0] and not prev):
        return None
    kept, buys, sells = got
    base = (kept * prev if kept else 0.0) + sum(n * p for n, p in buys)
    return round(left(kept, buys, sells) * close + sum(n * p for n, p in sells) - base, 2), round(base, 2)


def prev_close(bars: list[dict], acts: pd.DataFrame) -> tuple[str | None, float | None]:
    """前一天是哪天、收盤還原成最新那天的價位多少。bars：最近兩天有成交的，舊的在前；美股有 adj_close，台股照 acts 算。"""
    if len(bars) < 2:
        return None, None
    was, now = bars[-2], bars[-1]
    if "adj_close" in now:
        ok = was["adj_close"] and now["adj_close"] and not pd.isna(was["adj_close"]) and not pd.isna(now["adj_close"])
        return was["date"], float(was["adj_close"] * now["close"] / now["adj_close"]) if ok else None
    a = acts[(acts["stock_id"] == now["stock_id"]) & (acts["date"] <= now["date"]) & (acts["before_price"] > 0) & (acts["after_price"] > 0)]
    return was["date"], float(was["close"] * adjustment_factors(pd.Series([was["date"]]), a)[0])


def day_gains(held: list[dict], closes: dict, bars: dict, acts: pd.DataFrame, split_days: dict, entries: list[dict],
              trades: list[dict], changed: list[dict], newest: dict, unsure: bool) -> dict[int, tuple[float, float]]:
    """{持倉 id: (day_pnl, day_base)}，算不出來的不在裡面。

    closes：代號 →（收盤日, 收盤）；bars：代號 → 最近兩天有成交的日K；split_days：代號 → 分割、減資的日子；
    newest：{"tw"/"us": 那個市場最新的交易日}；unsure：台股最新那天的行情或除權息還沒收齊
    （沒有價格不代表沒成交、沒有除息紀錄不代表沒除息）：那天才買的照算，前一天就有的不猜。"""
    out, listed = {}, {x["trade_id"] for x in entries}
    for h in held:
        sid, m = h["stock_id"], h["market"]
        day, b = newest.get(m), bars.get(sid) or []
        if sid not in closes or not day:
            continue
        on, close = closes[sid]
        was = prev = None
        if b and b[-1]["date"] == day:
            was, prev = prev_close(b, acts)
            if m == "tw" and unsure:
                prev = None
        elif m == "tw" and not unsure:  # 大盤有開、這檔沒有成交（停牌、冷門股）：價格沒動
            prev = close
        elif on != day:
            continue
        split = was is not None and any(was < d <= day for d in split_days.get(sid, ()))
        same = lambda x: x["stock_id"] == sid and ymd(x["bought_on"]) == ymd(h["bought_on"])  # noqa: B023, E731
        sales = [t for t in trades if same(t) and t["id"] not in listed and not t["whole"] and ymd(t["sold_on"]) >= day]
        if sales and sum(same(x) for x in held) > 1:
            continue  # 同一檔同一天買的登記成兩列：不知道是從哪一列賣的
        got = gain(lots(h, [x for x in entries if x["holding_id"] == h["id"]], sales,
                        [ymd(x["day"]) for x in changed if x["hid"] == h["id"]], day, split), close, prev)
        if got:
            out[h["id"]] = got
    return out
