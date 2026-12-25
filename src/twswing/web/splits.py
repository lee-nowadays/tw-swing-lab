"""手上的台股分割、減資了，但持倉還是之前的股數：找出來提醒使用者登記（使用者 12/25）。只看、不改任何資料。

corporate_actions 裡除權息以外的都看：split（分割、面額變更、反分割）、capital_reduction（減資）；
reference（用參考價推的）只看超過漲跌幅限制的。美股沒有這張表，不管。

登記的股數是不是分割前的，看這幾件事：
- 分割那天或之後才買的（bought_on），是新的股數；
- 分割那天或之後才登記的（created_at），股數照券商現在的庫存填，也是新的。除非均價就是買進那天的舊價位（補登以前的買進）；
- 分割之後照券商改過、明細已經有這次分割的，算處理過了。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from math import log

from sqlalchemy import select

from twswing.web import db, ledger
from twswing.web.trading_calendar import TAIPEI

JUMP_LIMIT = 0.105  # 和 sources.py 的一樣；那個檔會載入抓資料的套件，網站後端不用
NEAR = 0.006  # 參考價照跳動單位取整，換算出來的倍數差這麼多以內當成整數
MOST = 50  # 一股變超過 50 股就分不出是幾倍了
EARLY = 30  # 分割前會停止買賣幾天，明細記在那幾天的也算這一次


def whole(x: float) -> int | None:
    n = round(x)
    return n if 2 <= n <= MOST and abs(x / n - 1) <= NEAR else None


def events(acts: list[dict], closes: dict[str, float]) -> list[dict]:
    """一檔的分割、減資，照日期排。up＝一股變幾股、down＝幾股併一股；兩個都是 None＝算不準變成幾股。"""
    out = []
    for day in sorted({a["date"] for a in acts}):
        same = {a["kind"]: a for a in acts if a["date"] == day}
        # 同一天只看一筆，明列的優先；那天有除權息的，參考價變了就是因為除權息
        a = same.get("split") or same.get("capital_reduction") or (None if "dividend" in same else same.get("reference"))
        if a is None or not a["before_price"] or not a["after_price"]:
            continue
        r = a["after_price"] / a["before_price"]
        if abs(r - 1) <= (JUMP_LIMIT if a["kind"] == "reference" else 0.005):
            continue
        # 減資可能有退現金；沒有參考價的那天是拿收盤當參考價（sources.py actions_from_ref），倍數都不準
        rough = a["kind"] == "capital_reduction" or (a["kind"] == "reference" and closes.get(day) == a["after_price"])
        out.append({"date": day, "kind": a["kind"], "before": a["before_price"], "after": a["after_price"],
                    "up": None if rough else whole(1 / r), "down": whole(r) if a["kind"] == "split" else None})
    return out


def settles(x: dict, ev: dict, prev: str) -> bool:
    """這筆明細（derive 算過的）是不是已經處理了這次分割。prev：上一次分割的日期，那天到這次之間記的可能是上一次的。"""
    day = str(x["date"])[:10]
    if x["kind"] in ("match", "cost_adjust"):
        return day >= ev["date"]
    early = (date.fromisoformat(ev["date"]) - timedelta(days=EARLY)).isoformat()
    if x["kind"] not in ("split", "stock_dividend") or day < (ev["date"] if prev >= early else early):
        return False
    was = x["after_shares"] - x["shares"]
    # 記成配股的，多出來的股數要對得上
    return x["kind"] == "split" or bool(ev["up"] and was and abs(x["shares"] / was / (ev["up"] - 1) - 1) < 0.02)


def old_price(cost: float | None, bought: str, ev: dict, closes: dict[str, float]) -> bool:
    """均價就是買進那天、分割前的價位：股數也是分割前的。只有差很多倍的才這樣看，差一點點的分不出來。"""
    gap = abs(log(ev["after"] / ev["before"]))
    day = min((d for d in closes if bought <= d < ev["date"]), default=None)
    if not (cost and bought and day and gap > log(1.8) and abs(log(cost / closes[day])) < gap / 3):
        return False
    # 分批買了很久的，券商現在的均價也可能剛好接近第一次買的舊價位：換算成分割後，買進以來到過這個價的，分不出來
    now = [c * ev["after"] / ev["before"] if d < ev["date"] else c for d, c in closes.items() if d >= bought]
    return not min(now) <= cost <= max(now)


def check(h: dict, entries: list[dict], sales: list[dict], evs: list[dict], closes: dict[str, float]) -> dict | None:
    """一列持倉最早那次還沒登記的分割。shares＝那天分割完一共幾股，給人核對用；算不準就是 None。"""
    try:
        rows = ledger.derive(entries)["rows"]
    except ValueError:  # 明細本身對不起來，先處理那個
        return None
    bought = str(h["bought_on"] or "")[:10]
    at = h["created_at"]
    known = "" if at is None else (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(TAIPEI).date().isoformat()
    cost = rows[0]["price"] if rows else h["cost"]
    last = max(closes, default="")
    for prev, ev in zip(["", *(x["date"] for x in evs)], evs):
        day = ev["date"]
        # 還沒有分割後的收盤價：畫面上的數字還是對的
        if day > last or bought >= day or any(settles(x, ev, prev) for x in rows):
            continue
        if not (known and known < day) and not old_price(cost, bought, ev, closes):
            continue
        held = lambda keep: ledger.derive([x for x in entries if x["kind"] == "open" or keep(str(x["date"])[:10])])["shares"]  # noqa: E731
        before, then = (held(lambda d: d < day), held(lambda d: d <= day)) if entries else (h["shares"], h["shares"])
        if before <= 0:
            continue
        # 之後賣過、但明細裡沒有那筆：不知道分割前有幾股
        listed = {x["trade_id"] for x in entries}
        sold = any(t["id"] not in listed and str(t["bought_on"] or "")[:10] == bought and str(t["sold_on"] or "")[:10] >= day
                   for t in sales)
        return {**ev, "sold": sold, "shares": then + before * (ev["up"] - 1) if ev["up"] and not sold else None}
    return None


def due(conn) -> dict[int, dict]:
    """{持倉 id: 還沒登記的那次分割}"""
    h, a, p, en, t = db.holdings, db.corporate_actions, db.prices, db.holding_entries, db.trades
    get = lambda q: [dict(r) for r in conn.execute(q).mappings()]  # noqa: E731
    held = [r for r in get(select(h)) if not db.is_us(r["stock_id"])]
    acts = get(select(a).where(a.c.stock_id.in_({r["stock_id"] for r in held}))) if held else []
    ids = {x["stock_id"] for x in acts if x["kind"] != "dividend"}
    held = [r for r in held if r["stock_id"] in ids]
    if not held:
        return {}
    bars = get(select(p.c.stock_id, p.c.date, p.c.close).where(p.c.stock_id.in_(ids)).where(p.c.close > 0))
    entries = get(select(en).where(en.c.holding_id.in_([r["id"] for r in held])).order_by(en.c.date, en.c.id))
    sales = get(select(t.c.id, t.c.stock_id, t.c.bought_on, t.c.sold_on).where(t.c.stock_id.in_(ids)))
    out = {}
    for r in held:
        of = lambda rows: [x for x in rows if x["stock_id"] == r["stock_id"]]  # noqa: B023, E731
        closes = {x["date"]: x["close"] for x in of(bars)}
        found = check(r, [x for x in entries if x["holding_id"] == r["id"]], of(sales), events(of(acts), closes), closes)
        if found:
            out[r["id"]] = found
    return out
