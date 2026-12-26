"""用講的記一筆（使用者 12/26）：Claude 連接器把你講的話變成一份「準備好的紀錄」，你確認了才寫進持倉或資產頁。

- 分兩步：prepare 只試算，回「原本多少、會變成多少」和確認碼；confirm 帶確認碼才寫。確認碼 15 分鐘有效，同一個碼叫幾次都只寫一次。
- 不另外寫算法：試算和寫入都是叫網站原本的函式（api.py 的買進、賣出、照券商改，money.py 的存檔），
  整份放在同一個交易裡（Tx）。試算做完就倒回，所以唸給你聽的數字就是真的會寫進去的數字。
- 確認時重算一次，和你聽到的不一樣（例如你剛在網站上改過）就不寫，要重新準備。
- 復原：寫之前先存下那幾檔（或那家銀行）原本的樣子，照樣放回去。之後又改過的不能復原，免得把後來改的蓋掉。
- 紀錄表裡有持倉和金額，跟資產頁一樣不進每天的備份（backup.py 只匯出 USER_TABLES 和 kv）；放 90 天就刪。
"""

from __future__ import annotations

import json
import secrets
import time
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import JSON, Column, Float, Integer, Table, Text, delete, func, select, update

from twswing.web import db, ledger, money, push, us_pages
from twswing.web.trading_calendar import TAIPEI, tw_open

CODE_MINUTES = 15
KEEP_DAYS = 90
MAX_A_DAY = 60  # 一天最多準備幾次：正常用不到，擋的是有東西一直亂叫

voice_changes = Table(
    "voice_changes", db.metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("code", Text, nullable=False, unique=True),
    Column("at", Float, nullable=False),  # 準備的時間（epoch 秒）
    Column("done_at", Float),
    Column("status", Text, nullable=False),  # pending、done、undone
    Column("job", JSON, nullable=False),  # 要做什麼
    Column("shown", JSON, nullable=False),  # 唸給你聽的那份
    Column("snap", JSON(none_as_null=True)),  # 寫之前、寫之後的樣子，復原用
)

router = APIRouter(prefix="/api/voice")


# ---------- 同一個交易裡叫網站原本的函式 ----------

class Tx:
    """長得像資料庫引擎，但 begin、connect 都給同一條連線：存不存由最外面決定。"""

    def __init__(self, conn):
        self.conn, self.dialect = conn, conn.dialect

    @contextmanager
    def begin(self):
        yield self.conn

    connect = begin


IN_TX: ContextVar[Tx | None] = ContextVar("voice_tx", default=None)  # api.engine() 看到有值就用它


def site():
    from twswing.web import api  # noqa: PLC0415 api 會載入這個檔，放最上面會互相等
    return api


# ---------- 收到的內容 ----------

STOCK_KINDS = ("buy", "sell", "match", "cash_dividend", "stock_dividend", "have")
MONEY_KINDS = ("cash", "loan")
TOTALS = ("shares", "amount", "left")  # before、after 裡面會影響總資產的
# 每一種：一定要有的、可以有的
FIELDS = {
    "buy": ({"stock", "shares", "price"}, {"date"}),
    "sell": ({"stock", "shares", "price"}, {"date"}),
    "match": ({"stock"}, {"shares", "price"}),
    "cash_dividend": ({"stock", "amount"}, {"date"}),
    "stock_dividend": ({"stock", "shares"}, {"date"}),
    "have": ({"stock", "shares"}, {"price", "date"}),
    "cash": ({"bank"}, {"amount", "delta", "ccy", "new", "remove"}),
    "loan": ({"bank"}, {"amount", "rate", "monthly", "end", "new", "remove"}),
}
ZH = {"stock": "哪一檔", "shares": "股數", "price": "價格", "amount": "金額", "date": "日期", "bank": "哪一家銀行", "delta": "增減多少",
      "ccy": "幣別", "new": "新的一家", "remove": "拿掉", "rate": "利率", "monthly": "每月還多少", "end": "還到哪個月"}


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal[STOCK_KINDS + MONEY_KINDS]
    stock: str | None = Field(default=None, min_length=1, max_length=40)
    shares: int | None = Field(default=None, gt=0, le=1_000_000_000)
    price: float | None = Field(default=None, gt=0, le=10_000_000, allow_inf_nan=False)
    amount: float | None = Field(default=None, ge=0, le=money.MAX, allow_inf_nan=False)
    delta: float | None = Field(default=None, ge=-money.MAX, le=money.MAX, allow_inf_nan=False)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    bank: str | None = Field(default=None, min_length=1, max_length=20)
    ccy: Literal["TWD", "USD"] | None = None
    rate: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    monthly: float | None = Field(default=None, ge=0, le=money.MAX, allow_inf_nan=False)
    end: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    new: bool | None = None  # 網站上還沒有的銀行
    remove: bool | None = None
    again: bool = False  # 看起來記過了，但真的又有一筆一樣的


Area = Literal["holdings", "money"]


class PrepareIn(BaseModel):
    changes: list[Change] = Field(min_length=1, max_length=10)
    areas: list[Area]  # 這條連線開放了哪些


class UndoIn(BaseModel):
    id: int
    areas: list[Area]


class ConfirmIn(BaseModel):
    code: str = Field(min_length=4, max_length=20)
    areas: list[Area]


def bad(text: str, status: int = 422) -> HTTPException:
    return HTTPException(status, text)


def check_fields(c: Change) -> None:
    must, may = FIELDS[c.kind]
    got = {k for k in ZH if getattr(c, k) is not None and getattr(c, k) is not False}
    if missing := must - got:
        raise bad(f"還缺：{'、'.join(ZH[k] for k in ZH if k in missing)}")
    if extra := got - must - may:
        raise bad(f"這一種用不到：{'、'.join(ZH[k] for k in ZH if k in extra)}")
    if c.kind == "match" and c.shares is None and c.price is None:
        raise bad("照券商改要有股數或均價")
    if c.kind == "cash" and len(got & {"amount", "delta", "remove"}) != 1:
        raise bad("現金要說改成多少、增減多少，或拿掉，三種選一種")
    if c.kind == "loan":
        rest = got & {"amount", "rate", "monthly", "end"}
        if bool(rest) == ("remove" in got):
            raise bad("信貸要說改哪一個數字，或拿掉")


def num(x: float) -> str:
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def flat(s: str) -> str:
    """全形轉半形、去空白、大寫、臺寫成台：網站存的和說的寫法不同也認得。"""
    return "".join(unicodedata.normalize("NFKC", s).split()).upper().replace("臺", "台")


def today() -> str:
    return datetime.now(TAIPEI).date().isoformat()


def far(a: float | None, b: float | None, times: float) -> bool:
    return bool(a and b) and max(a, b) >= times * min(a, b)


# ---------- 哪一檔 ----------

def held(conn) -> list[dict]:
    """登記的每一列，鎖住：試算到寫完之間別人不能改。"""
    h = db.holdings
    return [dict(r) for r in conn.execute(select(h).order_by(h.c.id).with_for_update()).mappings()]


def name_of(conn, sid: str) -> str:
    if db.is_us(sid):
        u = db.us_symbols.c
        r = conn.execute(select(u.name, u.en).where(u.stock_id == sid)).first()
        return (r and (r.name or r.en)) or ""
    return conn.execute(select(db.stocks.c.name).where(db.stocks.c.stock_id == sid)).scalar() or ""


def known(conn, sid: str) -> bool:
    return any(conn.execute(select(t.c.stock_id).where(t.c.stock_id == sid).limit(1)).first()
               for t in (db.stocks, db.us_symbols, db.us_series))


def find_stock(conn, said: str, rows: list[dict]) -> tuple[str, str | None]:
    """代號或名字 →（代號, 要說的提醒）。名字完全一樣的優先：手上有南亞科、說的是南亞，不能記到南亞科。
    只有一部分像的，手上剛好只有一檔才用，而且一定要說出來；不只一檔就問，不猜。"""
    q = flat(said)
    mine = {r["stock_id"]: name_of(conn, r["stock_id"]) for r in rows}
    if q in mine:
        return q, None
    if known(conn, q):  # GIS 是美股，也可能是手上的 GIS-業成
        also = [f"{k} {n}" for k, n in mine.items() if q in flat(n)]
        return q, f"你手上的 {'、'.join(also)} 名字裡也有「{said.strip()}」" if also else None
    found = site().search_stocks(q) or site().search_stocks(said)  # 存的名字有空白、寫「臺」的
    same = list(dict.fromkeys([k for k, n in mine.items() if flat(n) == q] + [x["stock_id"] for x in found if flat(x["name"] or "") == q]))
    if len(same) == 1:
        return same[0], None
    like = [k for k, n in mine.items() if q in flat(n)]
    if not same and len(like) == 1:
        return like[0], f"你說的是「{said.strip()}」，對到的是 {like[0]} {mine[like[0]]}"
    if not found:
        raise bad(f"網站找不到「{said}」。請說代號；真的沒有的話，先到網站登記")
    raise bad(f"「{said}」不確定是哪一檔，請說代號：" + "、".join(f"{x['stock_id']} {x['name'] or ''}".strip() for x in found[:6]))


def the_row(rows: list[dict], sid: str) -> dict | None:
    mine = [r for r in rows if r["stock_id"] == sid]
    if len(mine) > 1:
        raise bad(f"{sid} 在網站上登記了 {len(mine)} 列，不知道要記在哪一列，請到網站上記")
    return mine[0] if mine else None


# ---------- 看起來怪怪的，唸的時候要一起說 ----------

def bar_on(conn, sid: str, day: str) -> tuple | None:
    """那天或之前最近一天的（日期, 最低, 最高, 收盤）。美股市場頁那張表只有收盤，和規則那張比，用日期新的。"""
    p = (db.us_prices if db.is_us(sid) else db.prices).c
    r = conn.execute(select(p.date, p.low, p.high, p.close).where(p.stock_id == sid, p.date <= day, p.close.is_not(None))
                     .order_by(p.date.desc()).limit(1)).first()
    best = tuple(r) if r else None
    if db.is_us(sid):
        d = us_pages.series(Tx(conn), [sid]).get(sid) or {"d": [], "c": []}
        for on, close in zip(reversed(d["d"]), reversed(d["c"])):
            if on <= day and close:
                return best if best and best[0] >= on else (on, None, None, close)
    return best


def price_note(conn, sid: str, day: str, px: float) -> str | None:
    bar = bar_on(conn, sid, day)
    if bar is None or bar[0] < (date.fromisoformat(day) - timedelta(days=14)).isoformat():
        return f"網站沒有 {day} 前後的收盤價，成交價沒辦法幫你核對"
    on, low, high, close = bar
    if on == day and low and high:
        return None if low * 0.995 <= px <= high * 1.005 else f"{day} 的成交範圍是 {num(low)} 到 {num(high)}，{num(px)} 不在裡面"
    if abs(px / close - 1) > 0.15:
        return f"{on} 收盤是 {num(close)}，和 {num(px)} 差很多"
    return None


def day_note(sid: str, day: str) -> str | None:
    d = date.fromisoformat(day)
    if d.weekday() >= 5 or (not db.is_us(sid) and not tw_open(d, site().tw_holidays(site().engine()))):
        return f"{day} 沒有開盤"
    return f"{day} 是一年多以前" if day < (date.fromisoformat(today()) - timedelta(days=366)).isoformat() else None


# ---------- 記過了嗎 ----------

def buys(conn, row: dict) -> list[tuple]:
    """這一檔已經記過的買進（日期, 股數, 價格）。還沒有明細的那檔，登記的那一列就是一筆；賣掉過的把股數加回去。"""
    lines = site().entry_rows(conn, row["id"])
    if lines:
        return [(x["date"], x["shares"], x["price"]) for x in lines if x["kind"] in ("open", "buy")]
    t = db.trades.c
    sold = conn.execute(select(func.sum(t.shares)).where(t.stock_id == row["stock_id"], t.bought_on == row["bought_on"])).scalar() or 0
    return [(row["bought_on"], row["shares"] + sold, row["cost"])]


def recorded(conn, c: Change, sid: str, row: dict | None) -> bool:
    """同一天、一模一樣的已經有了。"""
    if c.kind == "sell":
        t = db.trades.c
        return conn.execute(select(t.id).where(t.stock_id == sid, t.shares == c.shares, t.price == c.price, t.sold_on == c.date).limit(1)).first() is not None
    if row is None:
        return False
    if c.kind == "buy":
        return any((str(d)[:10], n, px) == (c.date, c.shares, c.price) for d, n, px in buys(conn, row))
    key = "amount" if c.kind == "cash_dividend" else "shares"
    return any(x["kind"] == c.kind and str(x["date"])[:10] == c.date and x[key] == c.model_dump()[key] for x in site().entry_rows(conn, row["id"]))


def alike(conn, c: Change, row: dict) -> str | None:
    """很像但不完全一樣的：網站上先記過（均價含手續費、日期沒填或差幾天），又講一次。只提醒，不擋。"""
    t = db.trades.c
    if c.kind == "buy":
        had = buys(conn, row)
    elif c.kind == "sell":
        had = conn.execute(select(t.sold_on, t.shares, t.price).where(t.stock_id == row["stock_id"])).all()
    else:
        had = [(x["date"], x["shares"], None) for x in site().entry_rows(conn, row["id"]) if x["kind"] == c.kind]
    day = date.fromisoformat(c.date)
    week = {(day + timedelta(days=k)).isoformat() for k in range(-7, 8)}
    for d, n, px in had:
        near = not d or str(d)[:10] in week
        if near and n == c.shares and (px is None or abs(px / c.price - 1) <= 0.01):
            return f"已經有一筆很像的（{str(d)[:10] if d else '沒填日期'}，{n:,} 股{f'，每股 {num(px)}' if px else ''}），看一下是不是同一筆"
    return None


# ---------- 持倉的一項 ----------

def view(conn, hid: int | None) -> dict:
    r = conn.execute(select(db.holdings).where(db.holdings.c.id == hid)).mappings().first() if hid else None
    if r is None:
        return {"shares": 0, "avg_cost": None}
    return {"shares": r["shares"], "avg_cost": site().known_cost(site().entry_rows(conn, hid), r["cost"])}


def dividends(conn, hid: int) -> float:
    return ledger.derive(site().entry_rows(conn, hid))["dividends"]


def do_stock(conn, c: Change, guess: str | None = None) -> dict:
    api = site()
    rows, sid = held(conn), c.stock
    row = the_row(rows, sid)
    if c.kind not in ("match", "have"):
        c.date = c.date or today()
    if c.date and c.date > today():
        raise bad(f"{c.date} 還沒到，日期再看一下")
    if c.date:
        try:
            date.fromisoformat(c.date)
        except ValueError:
            raise bad(f"沒有 {c.date} 這一天") from None
    label = f"{sid} {name_of(conn, sid)}".strip()
    if c.kind == "have" and row:
        raise bad(f"{label} 已經登記了 {row['shares']:,} 股。加買用「買進」，數字不對用「照券商改」")
    if c.kind not in ("buy", "have") and row is None:
        mine = "、".join(dict.fromkeys(r["stock_id"] for r in rows)) or "沒有"
        raise bad(f"持倉裡沒有 {label}。現在登記的有：{mine}")
    if not c.again and recorded(conn, c, sid, row):
        raise bad(f"{label} 在 {c.date} 已經有一筆一模一樣的，可能記過了。真的又有一筆才帶 again", 409)

    unit = "美元" if db.is_us(sid) else "元"
    hid, notes, extra = row["id"] if row else None, [guess], {}
    before = view(conn, hid)
    if row and hid in api.split_due(api.engine()) and c.kind != "match":
        notes.append("這一檔有分割或減資還沒登記，股數可能是舊的")
    if row and not c.again and c.kind in ("buy", "sell", "stock_dividend"):
        notes.append(alike(conn, c, row))
    lots = f"（{c.shares // 1000:,} 張）" if c.shares and not db.is_us(sid) and c.shares % 1000 == 0 else ""

    if c.kind in ("buy", "sell"):
        verb = "買進" if c.kind == "buy" else "賣出"
        what = f"{verb} {label} {c.shares:,} 股{lots}，每股 {num(c.price)} {unit}，共 {num(round(c.shares * c.price, 2))} {unit}，日期 {c.date}"
        notes += [price_note(conn, sid, c.date, c.price), day_note(sid, c.date)]
        if c.kind == "buy" and row and c.shares >= 10 * row["shares"]:
            notes.append(f"這次買的是原本 {row['shares']:,} 股的 10 倍以上，看一下是張還是股")
    if c.kind == "buy" and row:
        api.add_entry(hid, api.EntryIn(kind="buy", date=c.date, shares=c.shares, price=c.price))
    elif c.kind in ("buy", "have"):  # 新的一檔：和網站「記一筆」一樣直接登記
        if c.kind == "have":
            what = f"登記 {label} {c.shares:,} 股{lots}，均價{f' {num(c.price)} {unit}' if c.price else '先不填'}，買進日期{f' {c.date}' if c.date else '先不填'}"
        hid = api.add_holding(api.NewHoldingIn(stock_id=sid, shares=c.shares, cost=c.price, bought_on=c.date, note="", bought=c.kind == "buy"))["id"]
    elif c.kind == "sell":
        r = api.sell_holding(hid, api.SellIn(shares=c.shares, price=c.price, sold_on=c.date))
        extra = {"realized": {"pnl": r["pnl"], "fees": r["fees"]}}
        if r["pnl"] is None:
            notes.append("均價沒填，賺賠算不出來")
    elif c.kind == "match":
        shares, cost = c.shares or before["shares"], before["avg_cost"] if c.price is None else c.price
        what = f"照券商改 {label}：{shares:,} 股，均價{f' {num(cost)} {unit}' if cost is not None else '沒填'}"
        api.match_holding(hid, api.MatchIn(shares=shares, cost=cost))
        if shares < before["shares"]:
            notes.append("股數變少了：如果是賣掉的，要改記「賣出」，才會有賺賠")
        if far(shares, before["shares"], 3) or far(cost, before["avg_cost"], 3):
            notes.append("和原本差三倍以上")
    elif c.kind == "stock_dividend":
        what = f"{label} 配股 {c.shares:,} 股，日期 {c.date}"
        api.add_entry(hid, api.EntryIn(kind="stock_dividend", date=c.date, shares=c.shares))
        if c.shares > before["shares"]:
            notes.append("配到的股數比原本的還多")
    elif c.kind == "cash_dividend":
        what = f"{label} 領到配息 {num(c.amount)} {unit}，日期 {c.date}"
        was = dividends(conn, hid)
        api.add_entry(hid, api.EntryIn(kind="cash_dividend", date=c.date, amount=c.amount))
        return item(c, what, what, {"dividends": was}, {"dividends": dividends(conn, hid)}, notes)
    after = view(conn, hid)
    if c.kind != "match" and after == before:
        notes.append("後來照券商改過，現在的股數和均價不會變")
    return {**item(c, what, what, before, after, notes), **extra}


def item(c: Change, what: str, brief: str, before, after, notes: list) -> dict:
    """brief：紀錄清單和通知用的，現金和信貸不寫金額。"""
    return {"kind": c.kind, "what": what, "brief": brief, "before": before, "after": after, "warnings": [n for n in notes if n]}


# ---------- 現金、信貸的一項 ----------

def bank_key(s: str) -> str:
    whole = short = flat(s)
    for w in ("商業銀行", "銀行", "信貸", "貸款", "現金", "帳戶"):
        short = short.replace(w, "")
    return short or whole  # 就叫「現金」的那一列


def lock_money(conn) -> dict:
    conn.execute(select(db.kv.c.key).where(db.kv.c.key == money.KEY).with_for_update()).first()
    return money.saved(Tx(conn))


def save_money(conn, now: dict, field: str, rows: list[dict] | None) -> None:
    # 整份原樣帶回去、只換這一段：資產頁以後多存別的欄位也不會被洗掉
    money.write(Tx(conn), money.MoneyIn(**{**now, field: rows}))


def find_bank(rows: list[dict], c: Change) -> int | None:
    """說的名字 → 第幾列；新的一家回 None。只認「說得比較短」的（國泰 → 國泰世華）；反過來（台灣企銀 → 台灣）是另一家。"""
    q, what = bank_key(c.bank), "現金" if c.kind == "cash" else "信貸"
    rows = [(i, r) for i, r in enumerate(rows) if c.kind == "loan" or c.ccy is None or r["ccy"] == c.ccy]
    same = [(i, r) for i, r in rows if bank_key(r["bank"]) == q]
    like = [(i, r) for i, r in rows if q in bank_key(r["bank"])]
    show = lambda xs: "、".join(dict.fromkeys(r["bank"] + ("（美元）" if r.get("ccy") == "USD" else "") for _, r in xs))  # noqa: E731
    if c.new:
        if same:
            raise bad(f"「{show(same)}」的{what}已經有了，不用新增，直接說改成多少")
        return None
    hit = same or like
    if len(hit) == 1:
        return hit[0][0]
    if hit:
        raise bad(f"「{c.bank}」有好幾筆{what}：{show(hit)}。請說清楚哪一筆，名字都一樣的話到網站上改")
    raise bad(f"網站上沒有「{c.bank}」的{what}。{f'現在有：{show(rows)}。' if rows else '現在一家都沒有。'}真的是新的一家才帶 new")


def do_money(conn, c: Change) -> tuple[dict, dict]:
    now = lock_money(conn)
    field = "cash" if c.kind == "cash" else "loans"
    rows = list(now[field] or [])
    if c.kind == "cash" and c.new:
        c.ccy = c.ccy or "TWD"
    i = find_bank(rows, c)
    old = rows[i] if i is not None else None
    notes: list[str] = []
    if old and old.get("ccy") == "USD" and c.ccy is None:
        notes.append(f"沒說是台幣還是美元，對到的是 {old['bank']} 的美元現金")
    if old and bank_key(old["bank"]) != bank_key(c.bank):
        notes.append(f"你說的是「{c.bank.strip()}」，對到的是「{old['bank']}」")
    if old is None and c.remove:
        raise bad("新的一家不能拿掉")
    if c.kind == "cash":
        ccy = old["ccy"] if old else c.ccy or "TWD"
        unit, c.ccy = "美元" if ccy == "USD" else "台幣", ccy
        amount = None if c.remove else round(c.amount if c.delta is None else (old["amount"] if old else 0) + c.delta, 2)
        if amount is not None and amount < 0:
            raise bad("扣完會變成負的，金額再看一下")
        new = None if c.remove else {"bank": old["bank"] if old else c.bank.strip(), "ccy": ccy, "amount": amount, "on": today()}
        bank = (old or new)["bank"]
        what = (f"拿掉 {bank} 的{unit}現金" if c.remove else f"{bank} 的{unit}現金改成 {num(amount)}" if c.delta is None
                else f"{bank} 的{unit}現金{'增加' if c.delta >= 0 else '減少'} {num(abs(c.delta))}，變成 {num(amount)}")
        brief = f"{'拿掉' if c.remove else '改'} {bank} 的{unit}現金"
        before, after = ({"amount": x["amount"]} if x else None for x in (old, new))
        if old and new and far(old["amount"], amount, 10):
            notes.append("和原本差 10 倍以上，看一下位數")
    else:
        got = {k: v for k, v in (("left", c.amount), ("rate", c.rate), ("monthly", c.monthly), ("end", c.end)) if v is not None}
        if old is None and "left" not in got:
            raise bad("新的信貸要說還剩多少")
        new = None if c.remove else {**(old or {"bank": c.bank.strip(), "rate": None, "monthly": None, "end": None}), **got}
        if new and "left" in got:
            new["on"] = today()
        bank = (old or new)["bank"]
        said = {"left": "還剩 {}", "rate": "年利率 {}%", "monthly": "每月還 {}", "end": "還到 {}"}
        what = f"拿掉 {bank} 的信貸" if c.remove else f"{bank} 的信貸：" + "、".join(said[k].format(v if k == "end" else num(v)) for k, v in got.items())
        brief = f"{'拿掉' if c.remove else '改'} {bank} 的信貸"
        keys = ["left"] if c.remove else list(got)
        before, after = ({k: x[k] for k in keys} if x else None for x in (old, new))
        if old and new and (far(old["left"], new["left"], 10) or far(old["monthly"], new["monthly"], 10)):
            notes.append("和原本差 10 倍以上，看一下位數")
        if old and new and far(old["rate"], new["rate"], 3):
            notes.append("利率和原本差三倍以上，看一下小數點")
        if new and new["monthly"] and new["monthly"] > new["left"] > 0:
            notes.append("每月還的比剩下的還多，看一下有沒有說反")
    if old is None:
        notes.append(f"這是新的一家：{bank}")
    c.bank = bank
    if c.delta is not None and not c.again and any(same_delta(x, c) for x in done_today(conn)):
        raise bad(f"{bank} 剛剛已經{'增加' if c.delta >= 0 else '減少'}過一樣的金額，可能記過了。真的又有一筆才帶 again", 409)
    if new is None:
        rows.pop(i)
    elif i is None:
        rows.append(new)
    else:
        rows[i] = new
    save_money(conn, now, field, rows)
    # 存進去的樣子以網站讀回來的為準（名字會去空白、數字會轉型）
    kept = money.saved(Tx(conn))[field]
    stored = None if new is None else kept[-1 if i is None else i]
    c.new = c.new if old is None else None
    return item(c, what, brief, before, after, notes), {"field": field, "before": old, "after": stored, "at": len(rows) - 1 if i is None else i,
                                                       "none": now[field] == []}


def done_today(conn) -> list[dict]:
    v = voice_changes.c
    return [c for job in conn.execute(select(v.job).where(v.status == "done", v.done_at > time.time() - 86400)).scalars()
            for c in job.get("changes") or []]


def same_delta(x: dict, c: Change) -> bool:
    return x["kind"] == "cash" and all(x.get(k) == getattr(c, k) for k in ("bank", "ccy", "delta"))


# ---------- 原本的樣子：復原用 ----------

def plain(rows) -> list[dict]:
    return [{k: v.isoformat() if isinstance(v, datetime) else v for k, v in dict(r).items()} for r in rows]


def stock_state(conn, sids: list[str]) -> dict:
    h, en = db.holdings, db.holding_entries
    rows = conn.execute(select(h).where(h.c.stock_id.in_(sids)).order_by(h.c.id).with_for_update()).mappings().all()
    lines = conn.execute(select(en).where(en.c.holding_id.in_([r["id"] for r in rows])).order_by(en.c.id)).mappings().all()
    return {"holdings": plain(rows), "entries": plain(lines)}


def sales(conn, ids: list[int]) -> list[dict]:
    t = db.trades
    return plain(conn.execute(select(t).where(t.c.id.in_(ids)).order_by(t.c.id).with_for_update()).mappings().all())


def same_rows(a: list[dict], b: list[dict]) -> bool:
    """登記時間不比：SQLite 讀回來少了時區。"""
    clean = lambda rows: [{k: v for k, v in r.items() if k not in ("created_at", "snapshot")} for r in rows]  # noqa: E731
    return clean(a) == clean(b)


def put_back(conn, table, rows: list[dict]) -> None:
    if rows:
        when = lambda v: datetime.fromisoformat(v) if v else None  # noqa: E731
        conn.execute(table.insert(), [{**r, "created_at": when(r["created_at"])} for r in rows])


CHANGED = "之後又在別的地方改過，直接復原會把後來改的蓋掉。請到網站上改"


def undo_stocks(conn, s: dict) -> None:
    sold = sales(conn, [t["id"] for t in s["sales"]])  # 先鎖賣出紀錄再鎖持倉，和網站刪賣出紀錄同一個順序
    now = stock_state(conn, s["ids"])
    if not (same_rows(now["holdings"], s["after"]["holdings"]) and same_rows(now["entries"], s["after"]["entries"])
            and same_rows(sold, s["sales"])):
        raise bad(f"{'、'.join(s['ids'])} {CHANGED}", 409)
    hids = [r["id"] for r in now["holdings"]]
    conn.execute(delete(db.holding_entries).where(db.holding_entries.c.holding_id.in_(hids)))
    conn.execute(delete(db.holdings).where(db.holdings.c.id.in_(hids)))
    conn.execute(delete(db.trades).where(db.trades.c.id.in_([t["id"] for t in s["sales"]])))
    put_back(conn, db.holdings, s["before"]["holdings"])
    put_back(conn, db.holding_entries, s["before"]["entries"])


def undo_money(conn, m: dict) -> None:
    now = lock_money(conn)
    rows = list(now[m["field"]] or [])
    if m["after"] is None:  # 拿掉的放回去；那一家後來又自己加了就不動
        if any(r["bank"] == m["before"]["bank"] and r.get("ccy") == m["before"].get("ccy") for r in rows):
            raise bad(f"{m['before']['bank']} {CHANGED}", 409)
        rows.insert(m["at"], m["before"])
    else:
        hit = [i for i, r in enumerate(rows) if r == m["after"]]
        if not hit:
            raise bad(f"{m['after']['bank']} {CHANGED}", 409)
        rows[hit[0]:hit[0] + 1] = [m["before"]] if m["before"] else []
    save_money(conn, now, m["field"], rows or ([] if m["none"] else None))  # 一家都不剩：本來就說「沒有」的才是「沒有」，不然回到「還沒填」


def undo_last_buy(conn, was: str, then: str) -> None:
    """買新的一檔時記的「最近買進日」（資產頁提醒現金沒改用的）：後來沒有別的買進才放回去。
    還有別檔是同一天買的就留著：分不出那檔是買的還是本來就有的，寧可多提醒一次。"""
    e = Tx(conn)
    other = conn.execute(select(db.holdings.c.id).where(db.holdings.c.bought_on == then).limit(1)).first()
    if was != then and money.last_buy(e) == then and not other:
        db.set_kv(e, money.BUY_KEY, {"day": was})


# ---------- 整份做一遍 ----------

def run_changes(conn, changes: list[dict]) -> tuple[dict, list[dict], dict]:
    """照順序做完整份。回傳（補齊的內容、唸給你聽的、復原要用的）。任何一項不行就整份不做。"""
    todo, shown, moneys, guess = [Change(**c) for c in changes], [], [], {}

    def each(do) -> None:
        for n, c in enumerate(todo, 1):
            try:
                do(c)
            except HTTPException as err:
                raise bad(f"第 {n} 項：{err.detail}" if len(todo) > 1 else str(err.detail), err.status_code) from err
            except ValidationError as err:
                raise bad("；".join(str(x["msg"]).removeprefix("Value error, ") for x in err.errors())) from err
            except ValueError as err:  # 明細本來就對不起來（ledger.derive）
                raise bad(f"{site().UNEVEN}（{err}）") from err

    def look(c: Change) -> None:
        check_fields(c)
        if c.stock:
            c.stock, guess[id(c)] = find_stock(conn, c.stock, rows)

    def do(c: Change) -> None:
        if c.stock:
            shown.append(do_stock(conn, c, guess[id(c)]))
        else:
            x, m = do_money(conn, c)
            shown.append(x)
            moneys.append(m)

    rows = held(conn)
    each(look)
    sids = sorted({c.stock for c in todo if c.stock})
    before, bought = stock_state(conn, sids), money.last_buy(Tx(conn))
    top = conn.execute(select(func.max(db.trades.c.id))).scalar() or 0
    each(do)
    new = conn.execute(select(db.trades.c.id).where(db.trades.c.id > top, db.trades.c.stock_id.in_(sids))).scalars().all()
    snap = {"stocks": {"ids": sids, "before": before, "after": stock_state(conn, sids), "sales": sales(conn, new)} if sids else None,
            "money": moneys, "last_buy": [bought, money.last_buy(Tx(conn))],
            "chart": next((d for d in money.log(Tx(conn)) if d["day"] == today()), None)}  # 今天那筆總數：還是用寫之前的數字算的
    return {"changes": [c.model_dump(exclude_none=True) for c in todo]}, shown, snap


def run_undo(conn, target: int) -> tuple[dict, list[dict], None]:
    r = conn.execute(select(voice_changes).where(voice_changes.c.id == target).with_for_update()).mappings().first()
    if r is None or r["status"] == "pending":
        raise bad("沒有這一筆紀錄", 404)
    if r["status"] == "undone":
        raise bad("這一筆已經復原過了", 409)
    if not r["snap"]:
        raise bad("復原的那一筆不能再復原，要改回去就重新說一次", 409)
    if r["snap"]["stocks"]:
        undo_stocks(conn, r["snap"]["stocks"])
    for m in reversed(r["snap"]["money"]):
        undo_money(conn, m)
    undo_last_buy(conn, *r["snap"]["last_buy"])
    conn.execute(update(voice_changes).where(voice_changes.c.id == target).values(status="undone"))
    shown = [{"kind": x["kind"], "what": f"復原：{x['what']}", "brief": f"復原：{x['brief']}", "before": x["after"], "after": x["before"], "warnings": []}
             for x in reversed(r["shown"])]
    # 淨資產的變化圖：寫錯到復原之間記的總數是用錯的數字算的，一起拿掉（配息這種不影響總數的不用）
    since = datetime.fromtimestamp(r["done_at"], TAIPEI).date().isoformat()
    wrong = [d["day"] for d in money.log(Tx(conn)) if d["day"] >= since]
    if wrong and any(x["before"] is None or x["after"] is None or {k: v for k, v in x["before"].items() if k in TOTALS} != {k: v for k, v in x["after"].items() if k in TOTALS}
                     for x in shown):
        money.forget_since(Tx(conn), since)
        if good := r["snap"]["chart"]:  # 寫之前就記好的那筆是對的，放回去
            money.note_day(Tx(conn), good["day"], money.DayIn(**good, rev=money.saved(Tx(conn))["rev"]))
        if gone := [d for d in wrong if d != today() and not (good and d == good["day"])]:  # 今天的下次打開網站就會重記，不用說
            shown[0]["warnings"].append(f"淨資產變化圖從 {gone[0]} 起的 {len(gone)} 筆，是用這筆還沒復原的數字算的，會一起拿掉，拿掉就找不回來")
    return {"undo": target}, shown, None


def run(conn, job: dict):
    token = IN_TX.set(Tx(conn))
    try:
        job, shown, snap = run_undo(conn, job["undo"]) if "undo" in job else run_changes(conn, job["changes"])
    except money.Stale:  # 第一次填、兩邊同時存：那一列剛剛才有，鎖不到
        raise bad("剛剛有別的地方也在改現金或信貸，這次沒有寫。請重新準備一次", 409) from None
    finally:
        IN_TX.reset(token)
    return job, json.loads(json.dumps(shown)), snap


def areas_of(shown: list[dict]) -> set[str]:
    return {"money" if x["kind"] in MONEY_KINDS else "holdings" for x in shown}


def allow(shown: list[dict], areas: list[str]) -> None:
    if areas_of(shown) - set(areas):
        raise bad("這條連線沒有開放這一種。要用的話，在 Claude 重新連接這個連接器，登入時勾選", 403)


def out(shown: list[dict]) -> list[dict]:
    return [{k: v for k, v in x.items() if k not in ("kind", "brief") and (k != "warnings" or v)} for x in shown]


def prepare(job: dict, areas: list[str]) -> dict:
    e, now = site().engine(), time.time()
    v = voice_changes.c
    with e.begin() as conn:
        conn.execute(delete(voice_changes).where(((v.status == "pending") & (v.at < now - 86400)) | (v.at < now - KEEP_DAYS * 86400)))
        # 復原不算次數：被亂改到用完次數時，還是要救得回來
        if "undo" not in job and conn.execute(select(func.count()).select_from(voice_changes).where(v.at > now - 86400)).scalar() >= MAX_A_DAY:
            raise bad("一天之內準備太多次了，先到網站上記", 429)
    with e.connect() as conn:
        tx = conn.begin()
        try:
            job, shown, _ = run(conn, job)
        finally:
            tx.rollback()  # 只是試算，什麼都不留
    allow(shown, areas)
    code = secrets.token_hex(3)
    with e.begin() as conn:
        conn.execute(voice_changes.insert().values(code=code, at=now, status="pending", job=job, shown=shown))
    return {"code": code, "minutes": CODE_MINUTES, "saved": False, "changes": out(shown)}


# ---------- 給連接器叫的 ----------

@router.post("/prepare")
def prepare_changes(body: PrepareIn):
    kinds = [{"kind": c.kind} for c in body.changes]
    allow(kinds, body.areas)  # 沒開放的先擋：錯誤訊息裡會有持倉代號或銀行名字
    return prepare({"changes": [c.model_dump(exclude_none=True) for c in body.changes]}, body.areas)


@router.post("/prepare-undo")
def prepare_undo(body: UndoIn):
    with site().engine().connect() as conn:
        shown = conn.execute(select(voice_changes.c.shown).where(voice_changes.c.id == body.id)).scalar()
    allow(shown or [], body.areas)
    return prepare({"undo": body.id}, body.areas)


@router.post("/confirm")
def confirm(body: ConfirmIn, later: BackgroundTasks):
    e, v = site().engine(), voice_changes.c
    with e.begin() as conn:
        r = conn.execute(select(voice_changes).where(v.code == body.code.strip().lower()).with_for_update()).mappings().first()
        if r is None:
            raise bad("沒有這個確認碼，請重新準備一次", 404)
        allow(r["shown"], body.areas)
        if r["status"] != "pending":
            if r["status"] == "undone":
                raise bad(f"這一份（第 {r['id']} 筆）寫過又復原了，沒有再寫。要記就重新準備一次", 409)
            return {"saved": True, "already": True, "id": r["id"], "changes": out(r["shown"])}
        if time.time() - r["at"] > CODE_MINUTES * 60:
            raise bad(f"超過 {CODE_MINUTES} 分鐘了，沒有寫。請重新準備一次", 409)
        _, shown, snap = run(conn, r["job"])
        heard = lambda rows: [{k: x.get(k) for k in ("what", "before", "after", "realized")} for x in rows]  # noqa: E731
        if heard(shown) != heard(r["shown"]):
            raise bad("準備好之後，網站上的數字又變了，這次沒有寫。請重新準備一次，再唸一遍", 409)
        conn.execute(update(voice_changes).where(v.id == r["id"]).values(status="done", done_at=time.time(), snap=snap))
    later.add_task(tell, e, r["id"], shown, r["job"].get("undo"))
    return {"saved": True, "id": r["id"], "changes": out(r["shown"])}


def tell(e, rid: int, shown: list[dict], undone: int | None = None) -> None:
    """寫進去就推一則到開過通知的手機：不是你講的，馬上看得到。鎖定畫面會顯示，所以不寫股數和金額。"""
    where = "、".join(n for k, n in (("holdings", "持倉"), ("money", "資產頁")) if k in areas_of(shown))
    title, body = (("復原了一筆", f"第 {undone} 筆復原了，{where}變回原本的數字。不是你講的，就到網站上看一下。") if undone else
                   ("用講的記了一筆", f"剛改了{where}（第 {rid} 筆）。不是你講的，就跟 Claude 說「復原第 {rid} 筆」。"))
    try:
        if push.subs(e):
            push.send(e, title, body, url="/")
    except Exception:  # noqa: BLE001 通知沒送到不影響已經寫好的
        pass


@router.get("/log")
def log(areas: str = "", limit: int = 10):
    """最近寫進去的。現金、信貸只寫改了哪一家，不列金額。"""
    ok, v = set(areas.split(",")), voice_changes.c
    with site().engine().connect() as conn:
        rows = conn.execute(select(v.id, v.done_at, v.status, v.shown, v.job).where(v.status != "pending").order_by(v.id.desc()).limit(60)).mappings().all()
    when = lambda t: datetime.fromtimestamp(t, timezone.utc).astimezone(TAIPEI).strftime("%Y-%m-%d %H:%M")  # noqa: E731
    return [{"id": r["id"], "at": when(r["done_at"]), "what": [x["brief"] for x in r["shown"]],
             "undone": r["status"] == "undone", "can_undo": r["status"] == "done" and "undo" not in r["job"]}
            for r in rows if areas_of(r["shown"]) <= ok][:max(1, min(limit, 30))]
