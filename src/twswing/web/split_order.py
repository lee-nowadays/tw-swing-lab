"""記分割的先後順序（12/26）。ledger.py 照日期、同一天照輸入順序算；分割那筆存的是「多出來幾股」。
真正的順序是：分割那天開盤就是新的股數和價位。所以先記了別的、再補分割（或反過來），股數、均價或賺賠會錯。

- 分割前的買賣是後來才補記、改、刪的：分割多出來的股數照同一個倍數重算（能算對的就算對）。
- 倍數不是整數、或分割那天之後已經記過賣出、照券商改過的：擋下來，說要怎麼記。

只管這次要存的這一筆：以前就記成這樣的不會被改，也不會因此存不了別的。
前端 frontend/src/ledger.js 有同一套，兩邊跑同一份例子（tests/fixtures/split-order-cases.json）。"""
from __future__ import annotations

from twswing.web import ledger

day = lambda x: str(x.get("date") or "")[:10]  # noqa: E731
md = lambda d: d.replace("-", "/")  # noqa: E731
KNOWN = ("match", "cost_adjust")  # 照券商改：之後的數字以券商為準


class SplitOrder(ValueError):
    """順序不對、算不準：訊息直接給人看。"""


def before(rows: list[dict], s: dict) -> int | None:
    """分割那天之前有幾股；明細對不起來就是 None。"""
    try:
        return ledger.derive([x for x in rows if x["kind"] == "open" or day(x) < day(s)])["shares"]
    except ValueError:
        return None


def problems(rows: list[dict]) -> dict[tuple, str]:
    """現在這份明細裡，順序會讓數字錯的地方。比改之前多出來的才擋。"""
    out = {}
    at = lambda x: (day(x), x["id"])  # noqa: E731
    known = [x for x in rows if x["kind"] in KNOWN]
    for s in (x for x in rows if x["kind"] == "split"):
        d = day(s)
        for x in rows:
            if x["kind"] == "split" and x["id"] < s["id"] and day(x) == d:
                out["twice", x["id"], s["id"]] = f"{md(d)} 已經記過分割了"
            elif x["kind"] == "split" and x["id"] < s["id"] and day(x) > d and not any(at(s) < at(k) < at(x) for k in known):
                out["later", x["id"], s["id"]] = f"{md(day(x))} 已經記過另一次分割。先刪掉那筆，照日期先記 {md(d)} 的，再記 {md(day(x))} 的"
            elif x["kind"] in KNOWN and x["id"] < s["id"] and day(x) == d:
                out["known", x["id"], s["id"]] = f"{md(d)} 已經照券商改過，那就是分割後的數字，不用再記分割。股數或均價不對，再照券商改一次"
            elif x["kind"] == "sell" and x["id"] < s["id"] and day(x) >= d and not any(d <= day(k) and at(k) < at(x) for k in known):
                out["sold", x["id"], s["id"]] = sold_text(d, day(x))
    return out


def sold_text(split: str, sold: str) -> str:
    return f"{md(sold)} 的賣出比分割先記，賺賠是用分割前的均價算的。先到賣出紀錄刪掉那筆，記好 {md(split)} 的分割，再記賣出"


def rescale(old: list[dict], new: list[dict]) -> dict[int, int]:
    """這次動到分割前的股數：回傳 {分割那筆的 id: 重算後多出來幾股}。算不準就丟 SplitOrder。"""
    was, rows, out = {x["id"]: x for x in old if x["kind"] == "split"}, [dict(x) for x in new], {}
    for s in sorted((x for x in rows if x["kind"] == "split"), key=lambda x: (day(x), x["id"])):
        o = was.get(s["id"])
        if o is None or (day(o), o["shares"]) != (day(s), s["shares"]):  # 這次就是在改這筆分割：照填的
            continue
        a, b = before(old, o), before(rows, s)
        if a is None or b is None or a == b:
            continue
        if a > 0 and b > 0 and (a + o["shares"]) % a == 0:
            s["shares"] = out[s["id"]] = b * (o["shares"] // a)
        elif not any(x["kind"] == "match" and (day(x), x["id"]) > (day(s), s["id"]) for x in rows):
            raise SplitOrder(f"這筆在 {md(day(s))} 的分割之前，會變成幾股算不準。先刪掉那筆分割，記好這筆，再把分割記回來")
    return out


def check(old: list[dict], new: list[dict]) -> dict[int, int]:
    """存之前最後看一次。old、new：改之前、之後的明細（db 的 id）。回傳要重算的分割。"""
    had = problems(old)
    for key, text in problems(new).items():
        if key not in had:
            raise SplitOrder(text)
    return rescale(old, new)
