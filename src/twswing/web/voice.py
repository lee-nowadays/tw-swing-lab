"""用講的記一筆（使用者 12/26）：把你講的話變成一份「準備好的紀錄」，你在網站上按了才寫進持倉或資產頁。
講的地方有兩個：Claude（連接器，/prepare）和網站自己的輸入框（12/28，/say，用 hear.py 的固定規則聽懂，不用 AI）。之後的試算、按、復原都是同一套。

- 分兩步：prepare 只試算，回「原本多少、會變成多少」；寫進去要你自己在網站上按「寫進去」（App.vue 的 VoiceWaiting）。
  連接器沒有「確認」這個工具：Claude 被網頁、新聞裡的字騙到時，最多只能多準備一份，寫不進去（獨立檢查 12/26）。
- 一次只有一份在等：又準備了新的，前一份就作廢，免得改過一次的兩份都被按到。15 分鐘沒按也作廢；同一份按幾次都只寫一次。
- 不另外寫算法：試算和寫入都是叫網站原本的函式（api.py 的買進、賣出、照券商改，money.py 的存檔），
  整份放在同一個交易裡（Tx）。試算做完就倒回，所以你看到的數字就是真的會寫進去的數字。
- 按的時候重算一次，和你看到的不一樣（例如你剛在網站上改過）就不寫，要重新準備。
- 復原：寫之前先存下那幾檔（或那家銀行）原本的樣子，照樣放回去。之後又改過的不能復原，免得把後來改的蓋掉。
- 紀錄表裡有持倉和金額（拿掉的銀行也在），跟資產頁一樣不進每天的備份（backup.py 只匯出 USER_TABLES 和 kv）；放 90 天就刪。
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import JSON, Column, Float, Integer, Table, Text, delete, func, select, update

from twswing.web import db, hear, ledger, money, push, us_pages
from twswing.web.trading_calendar import TAIPEI, tw_open

CODE_MINUTES = 15
KEEP_DAYS = 90
LOCK = 0x766F6963  # Postgres 的鎖號（voic）
MAX_A_DAY = 40  # Claude 一天最多準備幾次（復原另外算，在網站上自己講的不算）：正常用不到，擋的是有東西一直亂叫、手機一直響

voice_changes = Table(
    "voice_changes", db.metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("at", Float, nullable=False),  # 準備的時間（epoch 秒）
    Column("done_at", Float),
    Column("status", Text, nullable=False),  # pending、done、undone；no＝你按了不要、old＝後來又準備了新的
    Column("job", JSON, nullable=False),  # 要做什麼
    Column("shown", JSON, nullable=False),  # 給你看的那份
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

STOCK_KINDS = ("buy", "sell", "match", "cash_dividend", "stock_dividend", "have", "split", "transfer_in", "stop", "watch")
MONEY_KINDS = ("cash", "loan", "budget")
TOTALS = ("shares", "amount", "left")  # before、after 裡面會影響總資產的
# 每一種：一定要有的、可以有的
FIELDS = {
    "buy": ({"stock", "shares", "price"}, {"date"}),
    "sell": ({"stock", "shares", "price"}, {"date"}),
    "match": ({"stock"}, {"shares", "price"}),
    "cash_dividend": ({"stock", "amount"}, {"date"}),
    "stock_dividend": ({"stock", "shares"}, {"date"}),
    "have": ({"stock", "shares"}, {"price", "date"}),
    "split": ({"stock"}, {"shares", "ratio", "date"}),
    "transfer_in": ({"stock", "shares"}, {"price", "date"}),
    "stop": ({"stock"}, {"price", "remove"}),
    "watch": ({"stock"}, {"list", "remove"}),
    "cash": ({"bank"}, {"amount", "delta", "ccy", "new", "remove", "paid"}),
    "loan": ({"bank"}, {"amount", "rate", "monthly", "end", "new", "remove"}),
    "budget": (set(), {"pay", "costs"}),
}
ZH = {"stock": "股票", "shares": "股數", "price": "價格", "amount": "金額", "date": "日期", "bank": "銀行", "delta": "增減金額",
      "ccy": "幣別", "new": "新增銀行", "ratio": "分割比例", "list": "自選股群組", "remove": "刪除", "paid": "是否已計入買賣金額", "rate": "利率", "monthly": "月付金", "end": "到期日", "pay": "薪資收入", "costs": "每月支出"}


list_of = list  # Change 裡有一個欄位就叫 list


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal[STOCK_KINDS + MONEY_KINDS]
    stock: str | None = Field(default=None, min_length=1, max_length=40)
    shares: int | None = Field(default=None, gt=0, le=1_000_000_000)
    price: float | None = Field(default=None, gt=0, le=10_000_000, allow_inf_nan=False)
    ratio: float | None = Field(default=None, gt=1, le=100, allow_inf_nan=False)  # 分割：一股變幾股
    list: str | None = Field(default=None, min_length=1, max_length=20)  # 自選股的哪一組
    amount: float | None = Field(default=None, ge=0, le=money.MAX, allow_inf_nan=False)
    delta: float | None = Field(default=None, ge=-money.MAX, le=money.MAX, allow_inf_nan=False)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    bank: str | None = Field(default=None, min_length=1, max_length=20)
    ccy: Literal["TWD", "USD"] | None = None
    rate: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    monthly: float | None = Field(default=None, ge=0, le=money.MAX, allow_inf_nan=False)
    end: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    pay: float | None = Field(default=None, ge=0, le=money.MAX, allow_inf_nan=False)  # 薪水實拿多少
    costs: list_of[money.CostIn] | None = Field(default=None, min_length=1, max_length=20)  # 每月花費：同名的換成新的金額，0 是拿掉
    new: bool | None = None  # 網站上還沒有的銀行
    remove: bool | None = None
    paid: bool | None = None  # 網站還在問的那幾筆買賣，錢已經算在這次的現金裡
    again: bool = False  # 看起來記過了，但真的又有一筆一樣的


Area = Literal["holdings", "money"]


class PrepareIn(BaseModel):
    changes: list[Change] = Field(min_length=1, max_length=10)
    areas: list[Area]  # 這條連線開放了哪些


class UndoIn(BaseModel):
    id: int
    areas: list[Area]


class PressIn(BaseModel):
    id: int


def bad(text: str, status: int = 422) -> HTTPException:
    return HTTPException(status, text)


def check_fields(c: Change) -> None:
    must, may = FIELDS[c.kind]
    got = {k for k in ZH if getattr(c, k) is not None and getattr(c, k) is not False}
    if missing := must - got:
        raise bad(f"缺少：{'、'.join(ZH[k] for k in ZH if k in missing)}")
    if extra := got - must - may:
        raise bad(f"這種紀錄不用說：{'、'.join(ZH[k] for k in ZH if k in extra)}")
    if c.kind == "match" and c.shares is None and c.price is None:
        raise bad("調整股數、均價，至少要說一項")
    if c.kind == "split" and len(got & {"shares", "ratio"}) != 1:
        raise bad("股票分割請說「1 股變幾股」或「分割後總股數」，說一個就好")
    if c.kind == "stop" and len(got & {"price", "remove"}) != 1:
        raise bad("請說停損價多少，或說刪除")
    if c.kind == "cash" and len(got & {"amount", "delta", "remove"}) != 1:
        raise bad("現金請說改成多少、增減多少，或刪除，一次說一種")
    if c.kind == "budget" and not got:
        raise bad("薪資收入和每月支出，至少要說一項")
    if c.kind == "loan":
        rest = got & {"amount", "rate", "monthly", "end"}
        if bool(rest) == ("remove" in got):
            raise bad("請說信貸要改哪一項，或說刪除")


def num(x: float) -> str:
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def flat(s: str) -> str:
    """全形轉半形、去空白、大寫、臺寫成台：網站存的和說的寫法不同也認得。"""
    return "".join(unicodedata.normalize("NFKC", s).split()).upper().replace("臺", "台")


def today() -> str:
    return datetime.now(TAIPEI).date().isoformat()


def jump(old: float | None, new: float | None) -> str | None:
    """金額一下子差很多：少聽一個字最常變成這樣。0 沒有倍數可以比，另外說。"""
    if old is None or new is None or old == new:
        return None
    if new == 0:
        return f"從 {num(old)} 變成 0，請確認是不是漏了數字"
    if old == 0:
        return "原本是 0，請確認位數"
    return "與原本相差 10 倍以上，請確認位數" if far(old, new, 10) else None


def far(a: float | None, b: float | None, times: float) -> bool:
    return bool(a and b) and max(a, b) >= times * min(a, b)


# ---------- 哪一檔 ----------

def held(conn, lock: bool = True) -> list[dict]:
    """登記的每一列，鎖住：試算到寫完之間別人不能改。只是查的（look.py）不用鎖。"""
    q = select(db.holdings).order_by(db.holdings.c.id)
    return [dict(r) for r in conn.execute(q.with_for_update() if lock else q).mappings()]


def name_of(conn, sid: str) -> str:
    if db.is_us(sid):
        u = db.us_symbols.c
        r = conn.execute(select(u.name, u.en).where(u.stock_id == sid)).first()
        return (r and (r.name or r.en)) or ""
    return conn.execute(select(db.stocks.c.name).where(db.stocks.c.stock_id == sid)).scalar() or ""


def known(conn, sid: str) -> bool:
    return any(conn.execute(select(t.c.stock_id).where(t.c.stock_id == sid).limit(1)).first()
               for t in (db.stocks, db.us_symbols, db.us_series))


NUMERALS = str.maketrans("零〇一二三四五六七八九", "00123456789")
NICK = {"50": "0050", "台灣50": "0050", "正2": "00631L", "50正2": "00631L", "0050正2": "00631L", "台灣50正2": "00631L"}


def spoken(q: str) -> str:
    """口語的寫法：零零五零 → 0050、五零 → 50、正二 → 正2。整串都是數字的才把國字換掉，名字裡的不動。"""
    q = q.replace("正二", "正2").replace("反一", "反1").replace("五十", "50")  # 正詞表：可以（使用者講的名字換成登記的）
    n = q.translate(NUMERALS)
    return n if re.fullmatch(r"\d{2,6}[A-Z]{0,2}(正2|反1)?", n) else q


def find_stock(conn, said: str, rows: list[dict]) -> tuple[str, str | None]:
    """代號或名字 →（代號, 要說的提醒）。名字完全一樣的優先：手上有南亞科、說的是南亞，不能記到南亞科。
    只有一部分像的，手上剛好只有一檔才用，而且一定要說出來；不只一檔就問，不猜。"""
    q, say = flat(said), spoken(flat(said))
    mine = {r["stock_id"]: name_of(conn, r["stock_id"]) for r in rows}
    note = lambda k: f"「{said.strip()}」辨識為 {k} {mine.get(k) or name_of(conn, k)}".strip()  # noqa: E731
    if q in mine:
        return q, None
    if known(conn, q):  # GIS 是美股，也可能是手上的 GIS-業成
        also = [f"{k} {n}" for k, n in mine.items() if q in flat(n)]
        return q, f"持股中的 {'、'.join(also)} 名稱也包含「{said.strip()}」" if also else None
    found = site().search_stocks(q) or site().search_stocks(said)  # 存的名字有空白、寫「臺」的
    same = list(dict.fromkeys([k for k, n in mine.items() if flat(n) == q] + [x["stock_id"] for x in found if flat(x["name"] or "") == q]))
    if len(same) == 1:
        return same[0], None
    if not same and say != q and (say in mine or known(conn, say)):
        return say, None
    like = [k for k, n in mine.items() if q in flat(n) or say in flat(n)]
    nick = NICK.get(say)
    if not same and nick and (nick in mine or known(conn, nick)) and not (say == "正2" and like):  # 說「正二」、手上有正二的，先看手上的
        return nick, note(nick)
    if not same and len(like) == 1:
        return like[0], note(like[0])
    found = [{"stock_id": k, "name": mine[k]} for k in like] if say == "正2" and like else found or site().search_stocks(say)
    if not found:
        raise bad(f"查無「{said}」，請改說股票代號；還是找不到的話，請到持股頁新增")
    raise bad(f"「{said}」有好幾檔，請改說代號：" + "、".join(f"{x['stock_id']} {x['name'] or ''}".strip() for x in found[:6]))


def the_row(rows: list[dict], sid: str) -> dict | None:
    mine = [r for r in rows if r["stock_id"] == sid]
    if len(mine) > 1:
        raise bad(f"{sid} 在持股頁有 {len(mine)} 筆，不知道要記在哪一筆，請到持股頁新增")
    return mine[0] if mine else None


# ---------- 看起來怪怪的，要一起說 ----------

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
        return f"沒有 {day} 前後的收盤價，無法核對成交價"
    on, low, high, close = bar
    if on == day and low and high:
        return None if low * 0.995 <= px <= high * 1.005 else f"{day} 最低 {num(low)}、最高 {num(high)}，成交價 {num(px)} 不在此範圍"
    if abs(px / close - 1) > 0.15:
        return f"{on} 收盤價為 {num(close)}，和 {num(px)} 差很多，請確認"
    return None


def day_note(sid: str, day: str) -> str | None:
    d = date.fromisoformat(day)
    if d.weekday() >= 5 or (not db.is_us(sid) and not tw_open(d, site().tw_holidays(site().engine()))):
        return f"{day} 休市"
    return f"{day} 距今已超過一年" if day < (date.fromisoformat(today()) - timedelta(days=366)).isoformat() else None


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
        cost = site().bought_cost(sid, c.shares, c.price, site().get_settings(site().engine())["fee_discount"])  # 新買的那檔，登記的均價已經加了手續費
        return any((str(d)[:10], n) == (c.date, c.shares) and px in (c.price, cost) for d, n, px in buys(conn, row))
    if c.kind == "split":  # 說的是分割後一共幾股，明細存的是多出來的：同一天有一次就算記過了
        return any(x["kind"] == "split" and str(x["date"])[:10] == c.date for x in site().entry_rows(conn, row["id"]))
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
            return f"已有相似紀錄（{str(d)[:10] if d else '未填日期'}，{n:,} 股{f'，每股 {num(px)}' if px else ''}），請確認是否重複"
    return None


# ---------- 持倉的一項 ----------

def view(conn, hid: int | None) -> dict:
    r = conn.execute(select(db.holdings).where(db.holdings.c.id == hid)).mappings().first() if hid else None
    if r is None:
        return {"shares": 0, "avg_cost": None}
    return {"shares": r["shares"], "avg_cost": site().known_cost(site().entry_rows(conn, hid), r["cost"])}


def split_base(conn, row: dict, day: str, label: str) -> tuple[int, int]:
    """(分割前有幾股, 那天收盤時有幾股)。開盤就是分割後的價位，那天買的、轉入的都是新股數，不能再乘；和 splits.py 同一個算法。
    已經處理過的、寫進去均價或賺賠會錯的都擋下來，說清楚要怎麼記。"""
    rows, bought, t = site().entry_rows(conn, row["id"]), str(row["bought_on"] or "")[:10], db.trades.c
    on = lambda x: str(x["date"] or "")[:10]  # noqa: E731
    fix = "如果目前股數不對，請說「券商顯示幾股，均價多少」"
    if any(x["kind"] == "match" and on(x) >= day or x["kind"] == "cost_adjust" and on(x) == day for x in rows):
        raise bad(f"{label} 在 {day} 股票分割當天或之後已經調整過股數、均價，不用再新增股票分割。{fix}")
    if any(x["kind"] == "split" and on(x) >= day for x in rows):
        raise bad(f"{label} 在 {day} 或之後已有股票分割紀錄。{fix}")
    listed = {x["trade_id"] for x in rows}
    sold = conn.execute(select(t.id, t.bought_on).where(t.stock_id == row["stock_id"]).where(t.sold_on >= day)).all()
    if any(i in listed for i, _ in sold):
        raise bad(f"{label} 在 {day} 股票分割當天或之後已有賣出紀錄，那筆損益是用分割前的均價算的。請先復原或刪除那筆賣出，新增股票分割後，再重新新增賣出")
    if any(str(b or "")[:10] == bought for _, b in sold):  # 賣的時候還沒有明細
        raise bad(f"{label} 在 {day} 股票分割當天或之後賣出過，那筆損益是用分割前的均價算的。請先復原或刪除那筆賣出，新增股票分割後，再重新新增賣出")
    new = bool(bought) and bought >= day  # 登記的買進日期就在分割那天或之後：原本那些也是新股數
    if not rows:
        return (0 if new else row["shares"]), row["shares"]
    try:
        was = ledger.derive([x for x in rows if (not new if x["kind"] == "open" else on(x) < day)])["shares"]
        return was, ledger.derive([x for x in rows if x["kind"] == "open" or on(x) <= day])["shares"]
    except ValueError:
        raise bad(f"{label} 的交易紀錄股數不符，算不出分割前的股數。{fix}") from None


def dividends(conn, hid: int) -> float:
    return ledger.derive(site().entry_rows(conn, hid))["dividends"]


def do_stock(conn, c: Change, guess: str | None = None) -> dict:
    api = site()
    rows, sid = held(conn), c.stock
    row = the_row(rows, sid)
    if c.kind == "split" and row and not c.date:
        c.date = (site().split_due(api.engine()).get(row["id"]) or {}).get("date")  # 網站看到的那一次
        if not c.date:
            raise bad("查無這檔最近的股票分割，請說分割日期")
    if c.kind not in ("match", "have", "split"):
        c.date = c.date or today()
    if c.date and c.date > today():
        raise bad(f"{c.date} 晚於今天，請確認日期")
    if c.date:
        try:
            date.fromisoformat(c.date)
        except ValueError:
            raise bad(f"日期 {c.date} 不存在") from None
    label = f"{sid} {name_of(conn, sid)}".strip()
    if c.kind == "have" and row:
        raise bad(f"{label} 目前持有 {row['shares']:,} 股。再買請說「買進」，修正數字請說「調整股數、均價」")
    if c.kind not in ("buy", "have", "transfer_in") and row is None:
        mine = "、".join(dict.fromkeys(r["stock_id"] for r in rows)) or "無"
        raise bad(f"持股中沒有 {label}。目前持股：{mine}")
    if not c.again and recorded(conn, c, sid, row):
        raise bad(f"{label} 在 {c.date} 已有相同紀錄，可能重複。如果是另一筆，請確認後再新增", 409)

    unit = "美元" if db.is_us(sid) else "元"
    hid, notes, extra = row["id"] if row else None, [guess], {}
    before = view(conn, hid)
    if row and hid in api.split_due(api.engine()) and c.kind not in ("match", "split"):
        notes.append("這檔有股票分割或減資尚未新增，目前股數可能不正確")
    if row and c.kind in ("buy", "sell", "transfer_in", "stock_dividend") and (
            cut := next((str(x["date"])[:10] for x in api.entry_rows(conn, hid) if x["kind"] == "split" and str(x["date"])[:10] > c.date), None)):
        notes.append(f"這筆早於 {cut} 的股票分割，分割增加的股數會一起重算")
    if row and not c.again and c.kind in ("buy", "sell", "stock_dividend"):
        notes.append(alike(conn, c, row))
    lots = f"（{c.shares // 1000:,} 張）" if c.shares and not db.is_us(sid) and c.shares % 1000 == 0 else ""

    if c.kind in ("buy", "sell"):
        verb = "買進" if c.kind == "buy" else "賣出"
        what = f"{verb} {label} {c.shares:,} 股{lots}，每股 {num(c.price)} {unit}，共 {num(round(c.shares * c.price, 2))} {unit}，日期 {c.date}"
        notes += [price_note(conn, sid, c.date, c.price), day_note(sid, c.date)]
        if c.kind == "buy" and row and c.shares >= 10 * row["shares"]:
            notes.append(f"這次買進的股數是原有 {row['shares']:,} 股的 10 倍以上，請確認單位是張還是股")
    if c.kind == "buy" and row:
        api.add_entry(hid, api.EntryIn(kind="buy", date=c.date, shares=c.shares, price=c.price))
    elif c.kind == "transfer_in" and row:
        what = f"匯入 {label} {c.shares:,} 股{lots}，{f'均價 {num(c.price)} {unit}' if c.price else '未填均價'}，日期 {c.date}"
        api.add_entry(hid, api.EntryIn(kind="transfer_in", date=c.date, shares=c.shares, price=c.price))
        if c.price is None:
            notes.append("沒說均價，這檔的均價和損益暫時算不出來，之後可用「調整股數、均價」補上")
    elif c.kind in ("buy", "have", "transfer_in"):  # 新的一檔：和網站「記一筆」一樣直接登記
        if c.kind != "buy":
            what = f"{'匯入' if c.kind == 'transfer_in' else '新增原有持股'} {label} {c.shares:,} 股{lots}，均價{f' {num(c.price)} {unit}' if c.price else '未填'}，買進日期{f' {c.date}' if c.date else '未填'}"
        hid = api.add_holding(api.NewHoldingIn(stock_id=sid, shares=c.shares, cost=c.price, bought_on=c.date, note="", bought=c.kind == "buy"))["id"]
    elif c.kind == "sell":
        r = api.sell_holding(hid, api.SellIn(shares=c.shares, price=c.price, sold_on=c.date))
        extra = {"realized": {"pnl": r["pnl"], "fees": r["fees"]}}
        if r["pnl"] is None:
            notes.append("未填均價，無法計算損益")
    elif c.kind == "match":
        shares, cost = c.shares or before["shares"], before["avg_cost"] if c.price is None else c.price
        extra = {"split": True} if hid in api.split_due(api.engine()) else {}  # 分割、減資改的股數沒有錢進出
        what = f"調整 {label}：{shares:,} 股，均價{f' {num(cost)} {unit}' if cost is not None else '未填'}"
        api.match_holding(hid, api.MatchIn(shares=shares, cost=cost))
        if shares < before["shares"]:
            notes.append("股數變少：如果是賣出，請改說「賣出」，才會計算已實現損益")
        if before["shares"] < shares:
            notes.append("股數變多：如果是買進，建議改說「買進」，才能計算扣款金額")
        if far(shares, before["shares"], 3) or far(cost, before["avg_cost"], 3):
            notes.append("與原本相差 3 倍以上，請確認")
    elif c.kind == "split":
        what, more = split(conn, c, row, label)
        notes += more
    elif c.kind == "stock_dividend":
        what = f"{label} 股票股利 {c.shares:,} 股，日期 {c.date}"
        api.add_entry(hid, api.EntryIn(kind="stock_dividend", date=c.date, shares=c.shares))
        if c.shares > before["shares"]:
            notes.append("配發股數多於原有股數，請確認")
    elif c.kind == "cash_dividend":
        what = f"{label} 現金股利 {num(c.amount)} {unit}，日期 {c.date}"
        was = dividends(conn, hid)
        api.add_entry(hid, api.EntryIn(kind="cash_dividend", date=c.date, amount=c.amount))
        return item(c, what, what, {"dividends": was}, {"dividends": dividends(conn, hid)}, notes)
    after = view(conn, hid)
    if c.kind != "match" and after == before:
        notes.append("之後已經調整過，目前股數和均價不變")
    return {**item(c, what, what, before, after, notes), **extra}


def split(conn, c: Change, row: dict, label: str) -> tuple[str, list]:
    """分割：明細存的是多出來的股數，和網站一樣。併股、減資網站也不記成分割，用照券商改。
    說的「一共幾股」是分割那天收盤時的，那天買的也算在裡面，和網站「記一筆」那格同一個意思。"""
    api, notes = site(), []
    was, then = split_base(conn, row, c.date, label)
    if was <= 0:
        raise bad(f"{label} 是 {c.date} 當天或之後買進的，已經是分割後的股數，不用新增股票分割。如果買進日期不對，請先到持股頁修改")
    same = then - was  # 那天買的、轉入的、配到的
    to = c.shares - same if c.shares else int(round(was * c.ratio, 6))
    if to <= was:
        more = f"，當天增加 {same:,} 股" if same else ""
        raise bad(f"{c.date} 分割前為 {was:,} 股{more}，分割後的股數應該變多。反分割或減資請說「調整股數、均價」")
    due = api.split_due(api.engine()).get(row["id"])
    if c.ratio and abs(was * c.ratio - to) > 1e-6:
        notes.append(f"依 1 股變 {num(c.ratio)} 股計算為 {num(was * c.ratio)} 股，不足 1 股的沒算，請和券商核對")
    if c.shares and same and to % was:
        notes.append(f"扣除當天增加的 {same:,} 股後，分割比例不是整數，請確認 {c.shares:,} 股有沒有包含當天增加的")
    if due and due["date"] == c.date and due.get("shares") and due["shares"] != to + same:
        notes.append(f"依行情資料計算，分割後為 {due['shares']:,} 股，請和券商核對")
    elif not due:
        notes.append("美股分割這裡查不到，請和券商核對" if db.is_us(row["stock_id"]) else "查無這檔尚未新增的股票分割，請確認日期和股數")
    elif due["date"] != c.date:
        notes.append(f"行情資料的分割日為 {due['date']}，請確認日期")
    if row["shares"] > then:
        notes.append(f"{c.date} 之後增加的 {row['shares'] - then:,} 股已是分割後股數，不再換算")
    if row["stop"]:
        notes.append(f"停損價 {num(row['stop'])} 還是分割前的價位，請一起修改")
    api.add_entry(row["id"], api.EntryIn(kind="split", date=c.date, shares=to - was))
    times = f"（1 股變 {num(to / was)} 股）" if to % was == 0 else ""
    extra = f"，加上當天增加的 {same:,} 股，合計 {to + same:,} 股" if same else ""
    return f"{label} 股票分割：{was:,} 股變為 {to:,} 股{times}{extra}，日期 {c.date}", notes


# ---------- 停損價、自選股 ----------

def do_stop(conn, c: Change, guess: str | None = None) -> dict:
    """停損價只是提醒，網站不會自動賣。其他欄位照原樣帶回去。"""
    api, rows, sid = site(), held(conn), c.stock
    row, label = the_row(rows, sid), f"{sid} {name_of(conn, sid)}".strip()
    if row is None:
        raise bad(f"持股中沒有 {label}，請先新增持股再設定停損價")
    if c.remove and row["stop"] is None:
        raise bad(f"{label} 未設定停損價")
    if c.price is not None and c.price == row["stop"]:
        raise bad(f"{label} 的停損價已是 {num(c.price)}")
    unit, notes = "美元" if db.is_us(sid) else "元", [guess]
    if c.price is not None and (bar := bar_on(conn, sid, today())):
        if c.price >= bar[3]:
            notes.append(f"不低於最新收盤價 {num(bar[3])}（{bar[0]}），儲存後會馬上顯示已達停損價")
        elif c.price < bar[3] * 0.5:
            notes.append(f"低於最新收盤價 {num(bar[3])}（{bar[0]}）的一半，請確認位數")
    if row["id"] in api.split_due(api.engine()):
        notes.append("這檔有股票分割或減資尚未新增，價位可能不正確")
    api.edit_holding(row["id"], api.HoldingIn(**{k: row[k] for k in ("stock_id", "shares", "cost", "bought_on", "note")}, stop=c.price))
    what = f"刪除 {label} 的停損價" if c.remove else f"{label} 的停損價設為 {num(c.price)} {unit}（只是提醒，不會自動賣出）"
    return item(c, what, what, {"stop": row["stop"]}, {"stop": c.price}, notes)


def do_watch(conn, c: Change, guess: str | None = None) -> tuple[dict, dict]:
    api, e, sid = site(), Tx(conn), c.stock
    conn.execute(select(db.kv.c.key).where(db.kv.c.key == "watchlists").with_for_update()).first()
    lists, label = api.read_lists(e), f"{sid} {name_of(conn, sid)}".strip()
    every = "、".join(f"「{x['name']}」" for x in lists)
    if c.list:
        found = [x for x in lists if flat(x["name"]) == flat(c.list)] or [x for x in lists if flat(c.list) in flat(x["name"])]
        if len(found) != 1:
            raise bad(f"{'有好幾個群組符合' if found else '查無自選股群組'}「{c.list}」。目前群組：{every}。要新群組的話，請先到網站新增")
    else:
        found = [x for x in lists if sid in x["ids"]] if c.remove else lists
        if c.remove and not found:
            raise bad(f"自選股中沒有 {label}")
        if len(found) != 1:
            raise bad(f"{'這檔在好幾個群組裡' if c.remove else '自選股有好幾個群組'}，請說是哪一個：{'、'.join('「' + x['name'] + '」' for x in found)}")
    group = found[0]
    c.list, has = group["name"], sid in group["ids"]
    if has != bool(c.remove):
        raise bad(f"「{c.list}」{'已有' if has else '沒有'} {label}")
    at = group["ids"].index(sid) if has else len(group["ids"])
    if not has and at >= 200:
        raise bad(f"「{c.list}」已達上限 200 檔")
    group["ids"] = [x for x in group["ids"] if x != sid] + ([] if has else [sid])
    api.write_watchlists(api.WatchlistsIn(lists=lists))
    what = f"將 {label} 從自選股「{c.list}」移除" if has else f"將 {label} 加入自選股「{c.list}」"
    return item(c, what, what, {"watch": "已加入" if has else "未加入"}, {"watch": "未加入" if has else "已加入"}, [guess]), {"list": c.list, "id": sid, "at": at, "had": has}


def undo_watch(conn, w: dict) -> None:
    api, e = site(), Tx(conn)
    conn.execute(select(db.kv.c.key).where(db.kv.c.key == "watchlists").with_for_update()).first()
    lists = api.read_lists(e)
    group = next((x for x in lists if x["name"] == w["list"]), None)
    if group is None or (w["id"] in group["ids"]) == w["had"]:
        raise bad(f"自選股「{w['list']}」裡的 {w['id']} {CHANGED}", 409)
    if w["had"]:
        group["ids"].insert(w["at"], w["id"])
    else:
        group["ids"].remove(w["id"])
    api.write_watchlists(api.WatchlistsIn(lists=lists))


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


def save_money(conn, now: dict, field: str, rows: list[dict] | dict | None) -> None:
    # 整份原樣帶回去、只換這一段：資產頁以後多存別的欄位也不會被洗掉
    money.write(Tx(conn), money.MoneyIn(**{**now, field: rows}))


def find_bank(rows: list[dict], c: Change) -> int | None:
    """說的名字 → 第幾列；新的一家回 None。只認「說得比較短」的（國泰 → 國泰世華）；反過來（台灣企銀 → 台灣）是另一家。"""
    q, what = bank_key(c.bank), "現金" if c.kind == "cash" else "信貸"
    rows = [(i, r) for i, r in enumerate(rows) if c.kind == "loan" or c.ccy is None or r["ccy"] == c.ccy]
    same = [(i, r) for i, r in rows if bank_key(r["bank"]) == q]
    like = [(i, r) for i, r in rows if q in bank_key(r["bank"])]
    exact = [(i, r) for i, r in same if flat(r["bank"]) == flat(c.bank)]  # 「甲」和「甲銀行」是兩家：一字不差的先
    show = lambda xs: "、".join(dict.fromkeys(r["bank"] + ("（美元）" if r.get("ccy") == "USD" else "") for _, r in xs))  # noqa: E731
    if c.new:
        if same:
            raise bad(f"已有「{show(same)}」的{what}，不用新增，請直接說「改成」多少")
        return None
    hit = exact if len(exact) == 1 else same or like
    if len(hit) == 1:
        return hit[0][0]
    if hit:
        raise bad(f"「{c.bank}」有好幾筆{what}：{show(hit)}。請說是哪一筆；名稱一樣的請到資產頁修改")
    raise bad(f"查無「{c.bank}」的{what}。{f'目前有：{show(rows)}。' if rows else '目前沒有任何銀行。'}要新增請說「新的銀行」")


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
        notes.append(f"沒有說幣別，先算在 {old['bank']} 的美元現金")
    if old and bank_key(old["bank"]) != bank_key(c.bank):
        notes.append(f"「{c.bank.strip()}」辨識為「{old['bank']}」")
    if old is None and c.remove:
        raise bad("新增的銀行不能同時刪除")
    if c.kind == "cash":
        ccy = old["ccy"] if old else c.ccy or "TWD"
        unit, c.ccy = "美元" if ccy == "USD" else "台幣", ccy
        amount = None if c.remove else round(c.amount if c.delta is None else (old["amount"] if old else 0) + c.delta, 2)
        if amount is not None and amount < 0:
            raise bad("扣完餘額會變成負的，請確認金額")
        new = None if c.remove else {"bank": old["bank"] if old else c.bank.strip(), "ccy": ccy, "amount": amount, "on": today()}
        bank = (old or new)["bank"]
        what = (f"刪除 {bank} 的{unit}現金" if c.remove else f"{bank} 的{unit}現金改為 {num(amount)}" if c.delta is None
                else f"{bank} 的{unit}現金{'增加' if c.delta >= 0 else '減少'} {num(abs(c.delta))}，餘額 {num(amount)}")
        brief = f"{'刪除' if c.remove else '修改'} {bank} 的{unit}現金"
        before, after = ({"amount": x["amount"]} if x else None for x in (old, new))
        if old and new:
            notes.append(jump(old["amount"], amount))
    else:
        got = {k: v for k, v in (("left", c.amount), ("rate", c.rate), ("monthly", c.monthly), ("end", c.end)) if v is not None}
        if old is None and "left" not in got:
            raise bad("新增信貸請說貸款餘額")
        new = None if c.remove else {**(old or {"bank": c.bank.strip(), "rate": None, "monthly": None, "end": None}), **got}
        if new and "left" in got:
            new["on"] = today()
        bank = (old or new)["bank"]
        said = {"left": "貸款餘額 {}", "rate": "利率 {}%", "monthly": "月付金 {}", "end": "到期日 {}"}
        what = f"刪除 {bank} 的信貸" if c.remove else f"{bank} 的信貸：" + "、".join(said[k].format(v if k == "end" else num(v)) for k, v in got.items())
        brief = f"{'刪除' if c.remove else '修改'} {bank} 的信貸"
        keys = ["left"] if c.remove else list(got)
        before, after = ({k: x[k] for k in keys} if x else None for x in (old, new))
        if old and new:
            notes += [n and f"{t}{n}" for t, n in (("貸款餘額", jump(old["left"], new["left"])), ("月付金", jump(old["monthly"], new["monthly"])))]
        if old and new and far(old["rate"], new["rate"], 3):
            notes.append("利率與原本相差 3 倍以上，請確認小數點")
        if new and new["monthly"] and new["monthly"] > new["left"] > 0:
            notes.append("月付金高於貸款餘額，請確認是否填反")
    if old is None:
        notes.append(f"新增銀行：{bank}")
    c.bank = bank
    if c.delta is not None and not c.again and any(same_delta(x, c) for x in done_today(conn)):
        raise bad(f"{bank} 剛剛已經{'增加' if c.delta >= 0 else '減少'}過相同金額，可能重複。如果是另一筆，請確認後再新增", 409)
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


def do_budget(conn, c: Change) -> tuple[dict, dict]:
    """薪水、每月花費。說到的才改；花費照名字對，沒有的就加一項。"""
    now = lock_money(conn)
    old = now["budget"]
    pay, costs = (old or {}).get("pay"), list((old or {}).get("costs") or [])
    said, notes = [], []
    show = lambda x: f"{num(x['amount'])}{' 美元' if x['ccy'] == 'USD' else ''}"  # noqa: E731
    if c.pay is not None:
        said.append(f"薪資收入 {num(c.pay)}{f'（原本 {num(pay)}）' if pay is not None and pay != c.pay else ''}")
        notes.append((n := jump(pay, c.pay)) and f"薪資收入{n}")
        pay = c.pay
    names = [flat(x.name) for x in c.costs or []]
    if len(set(names)) < len(names):
        raise bad("支出名稱重複，請使用不同名稱或合併金額")
    for x in c.costs or []:
        x = x.model_dump()
        i = next((i for i, r in enumerate(costs) if flat(r["name"]) == flat(x["name"])), None)
        was = costs[i] if i is not None else None
        if x["amount"] == 0:
            if was is None:
                continue  # 說「保險 0」：本來就沒有，不用記
            said.append(f"刪除 {was['name']}（原本 {show(was)}）")
            costs.pop(i)
            continue
        said.append(f"{x['name']} {show(x)}{f'（原本 {show(was)}）' if was and was != x else ''}")
        if was:
            notes.append(was["ccy"] == x["ccy"] and (n := jump(was["amount"], x["amount"])) and f"{x['name']}{n}")
            costs[i] = {**x, "name": was["name"]}
        else:
            costs.append(x)
    if not said:
        raise bad("金額都是 0，也沒有這一項，不用記")
    save_money(conn, now, "budget", {"pay": pay, "costs": costs or None})
    return (item(c, "每月收支：" + "、".join(said), "修改薪資收入和每月支出", {}, {}, notes),
            {"field": "budget", "before": old, "after": money.saved(Tx(conn))["budget"]})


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


CHANGED = "之後又改過，復原會蓋掉後來的修改，請到網站上修改"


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
    if m["field"] == "budget":  # 整份一起放回去
        if now["budget"] != m["after"]:
            raise bad(f"薪資收入和每月支出{CHANGED}", 409)
        return save_money(conn, now, "budget", m["before"])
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
        money.set_last_buy(e, was)


# ---------- 整份做一遍 ----------

def run_changes(conn, changes: list[dict]) -> tuple[dict, list[dict], dict]:
    """照順序做完整份。回傳（補齊的內容、給你看的、復原要用的）。任何一項不行就整份不做。"""
    todo, shown, moneys, watched, guess = [Change(**c) for c in changes], [], [], [], {}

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
        if c.kind == "watch":
            x, w = do_watch(conn, c, guess[id(c)])
            shown.append(x)
            watched.append(w)
        elif c.stock:
            shown.append((do_stop if c.kind == "stop" else do_stock)(conn, c, guess[id(c)]))
        else:
            x, m = (do_budget if c.kind == "budget" else do_money)(conn, c)
            shown.append(x)
            moneys.append(m)

    rows = held(conn)
    each(look)
    sids = sorted({c.stock for c in todo if c.stock and c.kind != "watch"})  # 自選股不動持倉，復原時也不用比
    tx = Tx(conn)
    before, bought, mark, asking = stock_state(conn, sids), money.last_buy(tx), marks(tx), money.unsettled(tx)
    top = conn.execute(select(func.max(db.trades.c.id))).scalar() or 0
    each(do)
    left = cash_done(tx, todo, shown, asking)
    new = conn.execute(select(db.trades.c.id).where(db.trades.c.id > top, db.trades.c.stock_id.in_(sids))).scalars().all()
    snap = {"stocks": {"ids": sids, "before": before, "after": stock_state(conn, sids), "sales": sales(conn, new)} if sids else None,
            "money": moneys, "watch": watched, "last_buy": [bought, money.last_buy(tx)], "marks": [mark, marks(tx)], "left": left,
            "chart": next((d for d in money.log(Tx(conn)) if d["day"] == today()), None)}  # 今天那筆總數：還是用寫之前的數字算的
    return {"changes": [c.model_dump(exclude_none=True) for c in todo]}, shown, snap


def marks(e) -> dict:
    """資產頁靠這三樣決定要不要問：說過「改好了」的時間、現金什麼時候改的、沒寫進明細的買賣。復原時要一起放回去。"""
    get = lambda k: db.get_kv(e, k, None) or {}  # noqa: E731
    return {"settled": get(money.ASK_KEY), "cash_at": get(money.KEY).get("cash_at"), "buys": get(money.BUY_KEY).get("buys") or []}


def undo_marks(e, now: dict, was: dict, then: dict) -> None:
    """now＝復原之前的樣子。跟這一份寫完的時候一樣才放回去；後來又說改好了、又改過現金的不動。"""
    if now["settled"] == then["settled"] != was["settled"]:
        db.set_kv(e, money.ASK_KEY, was["settled"])
    if now["cash_at"] == then["cash_at"] != was["cash_at"]:
        db.set_kv(e, money.KEY, {**db.get_kv(e, money.KEY, {}), "cash_at": was["cash_at"]})
    mine = [b for b in then["buys"] if b not in was["buys"]]
    if mine:
        x = db.get_kv(e, money.BUY_KEY, None) or {}
        db.set_kv(e, money.BUY_KEY, {**x, "buys": [b for b in x.get("buys") or [] if b not in mine]})


def names(asking: dict) -> str:
    return "、".join(asking["stocks"][:3]) + (f" 等 {len(asking['stocks'])} 檔" if len(asking["stocks"]) > 3 else "")


def traded(shown: list[dict]) -> bool:
    """有買賣：買進、賣出，或照券商改而且股數變了（多半是忘了記的買賣）。只改均價、分割不算。"""
    return any(x["kind"] in ("buy", "sell") or x["kind"] == "match" and not x.get("split") and x["before"]["shares"] != x["after"]["shares"] for x in shown)


def cash_done(e, todo: list[Change], shown: list[dict], was: dict | None) -> list[str]:
    """買賣的錢有沒有跟著改（資產頁記過買賣就會問，money.unsettled）。was＝這一份寫之前還在問的。回傳寫完還會問的那幾檔。

    - 買賣和現金一起講的不用再問；但之前就有別筆還沒問完的，不能跟著一起算問過，要他說那筆也算在裡面（paid）。
    - 只講增減：本來沒在問，加加減減之後還是對的，不用因為改過現金又問一次。
    - 講「改成多少」：錢還沒扣完的那兩天，他說的可能是銀行現在的餘額，要提醒。"""
    cash, note = [c for c in todo if c.kind == "cash"], shown[-1]["warnings"].append
    if money.saved(e)["cash"] is None:
        return []
    if not cash:
        if traded(shown):
            note("本次未更新現金，淨資產暫時不正確。儲存後，資產頁會一直提醒你更新現金")
        return []
    left, balance = money.unsettled(e), any(c.amount is not None for c in cash)
    if was:
        shown[-1]["asking"] = was["upto"]  # 按的時候還在問的要是同一批：中間又在網站上記了別的買賣，就不寫
    if any(c.paid for c in cash):
        if was:
            note(f"儲存後，資產頁不會再問 {names(was)} 的買賣款項")
        money.settle(e)
        return []
    if left and left["due"] and balance:
        note(f"{names(left)} 的交割款可能要到 {left['due']} 才扣款或入帳。如果你說的是銀行目前餘額，請先扣掉買進金額或加上賣出金額")
    if not was and (traded(shown) or not balance):
        money.settle(e)
        return []
    if left:
        note(f"這次的金額沒有算到 {names(was or left)} 的買賣款項，資產頁還是會提醒你更新現金")
    return (was or left)["stocks"] if left else []


def run_undo(conn, target: int) -> tuple[dict, list[dict], None]:
    r = conn.execute(select(voice_changes).where(voice_changes.c.id == target).with_for_update()).mappings().first()
    if r is None or r["status"] not in ("done", "undone"):
        raise bad("查無這筆紀錄", 404)
    if r["status"] == "undone":
        raise bad("這筆已復原", 409)
    if not r["snap"]:
        raise bad("復原的紀錄不能再復原，要改回來請重新說一次", 409)
    tx, sids = Tx(conn), (r["snap"]["stocks"] or {}).get("ids") or []
    asking, now = money.unsettled(tx), marks(tx)
    if r["snap"]["stocks"]:
        undo_stocks(conn, r["snap"]["stocks"])
    for w in reversed(r["snap"].get("watch") or []):
        undo_watch(conn, w)
    for m in reversed(r["snap"]["money"]):
        undo_money(conn, m)
    undo_last_buy(conn, *r["snap"]["last_buy"])
    undo_marks(tx, now, *r["snap"]["marks"])
    conn.execute(update(voice_changes).where(voice_changes.c.id == target).values(status="undone"))
    shown = [{"kind": x["kind"], "what": f"復原：{x['what']}", "brief": f"復原：{x['brief']}", "before": x["after"], "after": x["before"], "warnings": []}
             for x in reversed(r["shown"])]
    if traded(r["shown"]) and all(x["kind"] != "cash" for x in r["shown"]) and money.saved(tx)["cash"] and not set(sids) <= set((asking or {}).get("stocks") or []):
        shown[0]["warnings"].append("現金不會一起復原。之前因為這筆改過現金的話，請自己改回來")
    # 淨資產的變化圖：寫錯到復原之間記的總數是用錯的數字算的，一起拿掉（配息這種不影響總數的不用）
    since = datetime.fromtimestamp(r["done_at"], TAIPEI).date().isoformat()
    wrong = [d["day"] for d in money.log(Tx(conn)) if d["day"] >= since]
    if wrong and any(x["before"] is None or x["after"] is None or {k: v for k, v in x["before"].items() if k in TOTALS} != {k: v for k, v in x["after"].items() if k in TOTALS}
                     for x in shown):
        money.forget_since(Tx(conn), since)
        if good := r["snap"]["chart"]:  # 寫之前就記好的那筆是對的，放回去
            money.note_day(Tx(conn), good["day"], money.DayIn(**good, rev=money.saved(Tx(conn))["rev"]))
        if gone := [d for d in wrong if d != today() and not (good and d == good["day"])]:  # 今天的下次打開網站就會重記，不用說
            shown[0]["warnings"].append(f"淨資產走勢自 {gone[0]} 起的 {len(gone)} 筆是用復原前的數字算的，會一起刪除，不能還原")
    return {"undo": target}, shown, None


def run(conn, job: dict):
    token = IN_TX.set(Tx(conn))
    try:
        job, shown, snap = run_undo(conn, job["undo"]) if "undo" in job else run_changes(conn, job["changes"])
    except money.Stale:  # 第一次填、兩邊同時存：那一列剛剛才有，鎖不到
        raise bad("其他裝置正在修改現金或信貸，這次沒有儲存，請再說一次", 409) from None
    finally:
        IN_TX.reset(token)
    return job, json.loads(json.dumps(shown)), snap


def areas_of(shown: list[dict]) -> set[str]:
    return {"money" if x["kind"] in MONEY_KINDS else "holdings" for x in shown}


def allow(shown: list[dict], areas: list[str]) -> None:
    if areas_of(shown) - set(areas):
        raise bad("這個連線沒有開放這項功能。要用的話，請在 Claude 重新連接，登入時勾選", 403)


def out(shown: list[dict]) -> list[dict]:
    return [{k: v for k, v in x.items() if k not in ("kind", "brief", "asking", "split") and (k != "warnings" or v)} for x in shown]


def ask_cash(conn, changes: list[dict], shown: list[dict], left: list[str], areas: list[str]) -> dict | None:
    """錢有進出、沒講現金時，給 Claude 順便問的：哪一家、大概多少。還沒填過現金的不用問。
    配息資產頁不會問，但錢一樣會進銀行，也順便問；配股、只改均價沒有錢進出，不問。"""
    rows, kinds = money.saved(Tx(conn))["cash"], {c["kind"] for c in changes}
    if left:
        return {"ask": f"資產頁會問 {'、'.join(left)} 先前買賣的現金是否已更新。問他：這次的金額是否已包含那幾筆的交割款？是的話，現金那一項帶 paid 重新準備；不是或不確定就照這份"}
    if not rows or "cash" in kinds or not (traded(shown) or "cash_dividend" in kinds):
        return None
    if "money" not in areas:
        return {"ask": "本次未更新現金，這個連線也沒有開放現金。跟他說：請到資產頁更新該銀行的現金"}
    about: dict[str, float] = {}
    for c in changes:
        if c["kind"] in ("buy", "sell", "cash_dividend"):
            ccy = "USD" if db.is_us(c["stock"]) else "TWD"
            cash = c["amount"] if c["kind"] == "cash_dividend" else c["shares"] * c["price"] * (-1 if c["kind"] == "buy" else 1)
            about[ccy] = round(about.get(ccy, 0) + cash, 2)
    return {"ask": "本次未更新現金。順便問他：扣款或入帳銀行是哪一家？他說了，就把原本這幾項和現金放在同一份重新準備；他說不用改，就照這份",
            "banks": list(dict.fromkeys(r["bank"] + ("（美元）" if r["ccy"] == "USD" else "") for r in rows)),
            "about": about, "about_note": "照成交價算的，負的是要扣的，不含手續費和稅金；他說實際多少就用他說的。調整股數、均價的沒有算在裡面。"
                          "用增減（delta）記。台股買賣完兩個交易日後銀行才扣款、入帳，現在就先記，淨資產才對；這兩天會跟銀行的餘額不一樣，跟他說一聲"}


def prepare(job: dict, areas: list[str], later: BackgroundTasks | None, notes: list[tuple[int, str]] = (), instead: int | None = None) -> dict:
    """later＝None：在網站上自己講的，人就在畫面前，不推播、不算次數。notes：聽的時候就要一起說的（第幾項, 要說的話）。
    instead：這一份就是接著改那一份的（選了銀行），不用說那份作廢了。"""
    e, now, here = site().engine(), time.time(), later is None
    v = voice_changes.c
    with e.begin() as conn:
        conn.execute(delete(voice_changes).where(too_old()))
        # 復原另外算：記到用完次數時，還是要能復原
        if not here and sum("site" not in x and ("undo" in x) == ("undo" in job) for x in conn.execute(select(v.job).where(v.at > now - 86400)).scalars()) >= MAX_A_DAY:
            raise bad("今日新增次數已達上限，請到網站上新增", 429)
    with e.connect() as conn:
        tx = conn.begin()
        try:
            job, shown, snap = run(conn, job)
        finally:
            tx.rollback()  # 只是試算，什麼都不留
        cash = ask_cash(conn, job["changes"], shown, snap["left"], areas) if snap else None
    allow(shown, areas)
    for n, text in notes:
        if text not in shown[n]["warnings"]:
            shown[n]["warnings"].append(text)
    if here:
        job = {**job, "site": True}
    with e.begin() as conn:
        if e.dialect.name == "postgresql":  # 兩份同時準備：排隊，後到的把先到的作廢，不會兩份都在等
            conn.execute(select(func.pg_advisory_xact_lock(LOCK)))
        was = conn.execute(select(v.id, v.at, v.shown).where(v.status == "pending").with_for_update()).all()
        if here and (lost := [x["brief"] for w in was if fresh(w.at) and w.id != instead for x in w.shown]):  # 他可能以為兩份都會寫
            shown[0]["warnings"].append(f"前一筆沒有按確認，不會儲存：{'；'.join(lost)}")
        conn.execute(update(voice_changes).where(v.id.in_([x.id for x in was])).values(status="old"))
        rid = conn.execute(voice_changes.insert().values(at=now, status="pending", job=job, shown=shown)).inserted_primary_key[0]
    try:
        phone = not here and bool(push.subs(e))
    except Exception:  # noqa: BLE001 讀不到通知設定，不影響準備好的這份
        phone = False
    if phone:
        later.add_task(tell, e, shown)
    return {"id": rid, "minutes": CODE_MINUTES, "saved": False, "changes": out(shown), "phone": phone,
            **({"replaced": True} if any(fresh(x.at) for x in was) else {}), **({"cash": cash} if cash else {})}


def too_old():
    """沒寫的放一天，寫了的放 90 天（復原要用）。"""
    v, now = voice_changes.c, time.time()
    return (v.status.not_in(("done", "undone")) & (v.at < now - 86400)) | (v.at < now - KEEP_DAYS * 86400)


def fresh(at: float) -> bool:
    return time.time() - at <= CODE_MINUTES * 60


def tell(e, shown: list[dict]) -> None:
    """準備好就推一則到開過通知的手機，點了打開網站。鎖定畫面會顯示，所以不寫哪一檔、股數和金額。"""
    where = "、".join(n for k, n in (("holdings", "持股"), ("money", "資產")) if k in areas_of(shown))
    key = "復原" if shown[0]["brief"].startswith("復原：") else "確認"  # 卡片上的按鈕
    try:
        push.send(e, "有一筆紀錄待確認", f"語音記帳將變更{where}資料。請開啟網站確認內容後按「{key}」，{CODE_MINUTES} 分鐘內有效。如果不是你本人操作，請按「取消」。", url="/")
    except Exception:  # noqa: BLE001 通知沒送到，自己打開網站也看得到
        pass


# ---------- 給連接器叫的：都不會寫 ----------

@router.post("/prepare")
def prepare_changes(body: PrepareIn, later: BackgroundTasks):
    kinds = [{"kind": c.kind} for c in body.changes]
    allow(kinds, body.areas)  # 沒開放的先擋：錯誤訊息裡會有持倉代號或銀行名字
    return prepare({"changes": [c.model_dump(exclude_none=True) for c in body.changes]}, body.areas, later)


@router.post("/prepare-undo")
def prepare_undo(body: UndoIn, later: BackgroundTasks):
    with site().engine().connect() as conn:
        shown = conn.execute(select(voice_changes.c.shown).where(voice_changes.c.id == body.id)).scalar()
    allow(shown or [], body.areas)
    return prepare({"undo": body.id}, body.areas, later)


STATE = {"done": "已儲存", "undone": "儲存後已復原", "no": "已在網站按「取消」，未儲存", "old": "已被新的一筆取代，未儲存"}


@router.get("/log")
def log(areas: str = "", limit: int = 10):
    """最近準備的那份寫了沒，和最近寫進去的。現金、信貸只寫改了哪一家，不列金額。"""
    ok, v = set(areas.split(",")), voice_changes.c
    with site().engine().connect() as conn:
        rows = conn.execute(select(v.id, v.at, v.done_at, v.status, v.shown, v.job).order_by(v.id.desc()).limit(200)).mappings().all()
    rows = [r for r in rows if areas_of(r["shown"]) <= ok]
    when = lambda t: datetime.fromtimestamp(t, timezone.utc).astimezone(TAIPEI).strftime("%Y-%m-%d %H:%M")  # noqa: E731
    state = lambda r: STATE.get(r["status"]) or ("等使用者在網站確認" if fresh(r["at"]) else f"超過 {CODE_MINUTES} 分鐘未確認，已失效，未儲存")  # noqa: E731
    return {"latest": {"id": rows[0]["id"], "what": [x["brief"] for x in rows[0]["shown"]], "state": state(rows[0])} if rows else None,
            "records": [{"id": r["id"], "at": when(r["done_at"]), "what": [x["brief"] for x in r["shown"]],
                         "undone": r["status"] == "undone", "can_undo": r["status"] == "done" and "undo" not in r["job"]}
                        for r in rows if r["status"] in ("done", "undone")][:max(1, min(limit, 30))]}


# ---------- 只給網站叫的：連接器沒有接這三個（mcp/test/record.test.mjs 有檢查） ----------

@router.get("/waiting")
def waiting():
    """現在等你按的那一份，沒有就是 null。"""
    v = voice_changes.c
    with site().engine().begin() as conn:
        if conn.execute(select(v.id).where(too_old()).limit(1)).first():  # 之後都沒再用講的記，到期的也要刪掉
            conn.execute(delete(voice_changes).where(too_old()))
        r = conn.execute(select(voice_changes).where(v.status == "pending").order_by(v.id.desc()).limit(1)).mappings().first()
    if r is None or not fresh(r["at"]):
        return {"waiting": None}
    return {"waiting": {"id": r["id"], "seconds": round(CODE_MINUTES * 60 - (time.time() - r["at"])), "undo": "undo" in r["job"], "changes": out(r["shown"]), **ask_bank(r["job"])}}


@router.post("/confirm")
def confirm(body: PressIn):
    e, v = site().engine(), voice_changes.c
    with e.begin() as conn:
        r = conn.execute(select(voice_changes).where(v.id == body.id).with_for_update()).mappings().first()
        if r is None or r["status"] in ("no", "old"):
            raise bad("這筆已失效，沒有儲存。請再說一次", 409)
        if r["status"] == "undone":
            raise bad(f"第 {r['id']} 筆已復原，沒有再儲存。要新增請再說一次", 409)
        if r["status"] == "done":
            return {"saved": True, "already": True, "id": r["id"], "changes": out(r["shown"])}
        if not fresh(r["at"]):
            raise bad(f"已超過 {CODE_MINUTES} 分鐘，沒有儲存。請再說一次", 409)
        _, shown, snap = run(conn, r["job"])
        seen = lambda rows: [{k: x.get(k) for k in ("what", "before", "after", "realized", "asking")} for x in rows]  # noqa: E731
        if seen(shown) != seen(r["shown"]):
            raise bad("資料已經變動，這次沒有儲存，請再說一次", 409)
        conn.execute(update(voice_changes).where(v.id == r["id"]).values(status="done", done_at=time.time(), snap=snap))
    return {"saved": True, "id": r["id"], "changes": out(r["shown"])}


@router.post("/drop")
def drop(body: PressIn):
    """按「不要」。已經寫進去的不受影響，saved 說清楚（剛才按了「寫進去」、回應斷在半路，再按「不要」的時候）。"""
    v = voice_changes.c
    with site().engine().begin() as conn:
        n = conn.execute(update(voice_changes).where(v.id == body.id, v.status == "pending").values(status="no")).rowcount
        now = conn.execute(select(v.status).where(v.id == body.id)).scalar()
    return {"dropped": bool(n), "saved": now == "done"}


# ---------- 在網站上自己講（使用者 12/28） ----------

class SayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=300)
    again: list[int] = Field(default=[], max_length=10)  # 說可能記過了，他按「真的又有一筆」的是第幾項（0 起算）


class BankIn(BaseModel):
    id: int
    bank: str = Field(min_length=1, max_length=20)
    again: list[int] = Field(default=[], max_length=11)


def world(conn) -> hear.World:
    """現在認得的名字：全部的股票、手上的、資產頁的銀行、自選股的組。"""
    names: dict[str, str] = {}
    codes = set(conn.execute(select(db.us_series.c.stock_id)).scalars())
    for t in (db.stocks, db.us_symbols):
        for sid, name in conn.execute(select(t.c.stock_id, t.c.name)):
            codes.add(sid)
            if name and (k := hear.flat(name)) != sid:
                names[k] = "" if k in names else sid  # 台股、美股同名的：認得是股票，哪一檔由 find_stock 問
    saved = money.saved(Tx(conn))
    return hear.World(today=date.fromisoformat(today()), names=names, codes=codes, held={r["stock_id"]: r["shares"] for r in held(conn, lock=False)},
                      banks=list(dict.fromkeys(r["bank"] for f in ("cash", "loans") for r in saved[f] or [])),
                      lists=[x["name"] for x in site().read_lists(Tx(conn))])


def last_done(conn) -> int:
    """「復原剛剛那筆」：最近寫進去、還沒復原的那一筆。"""
    v = voice_changes.c
    for rid, job in conn.execute(select(v.id, v.job).where(v.status == "done").order_by(v.done_at.desc(), v.id.desc()).limit(50)):
        if "undo" not in job:
            return rid
    raise bad("沒有可復原的語音紀錄。用「新增交易」新增的，請到「交易紀錄」點那一筆修改")


def check_price(conn, changes: list[dict]) -> None:
    """把總價說成一股的價錢（買了 0050 一張八萬九）：除以股數（或 1,000）剛好是那時的行情，就不收，不只是提醒。"""
    rows = held(conn, lock=False)
    for c in changes:
        if c["kind"] not in ("buy", "sell", "have", "transfer_in", "match") or not c.get("price") or c.get("shares") == 1:
            continue
        sid, day = find_stock(conn, c["stock"], rows)[0], c.get("date") or today()
        bar = bar_on(conn, sid, day)
        if bar is None or bar[0] < (date.fromisoformat(day) - timedelta(days=14)).isoformat():
            continue
        if any(abs(c["price"] / n / bar[3] - 1) <= 0.15 for n in (c.get("shares") or 1000, 1000)):
            raise bad(f"{sid} {name_of(conn, sid)} 每股 {num(c['price'])}，但 {bar[0]} 收盤價為 {num(bar[3])}。如果說的是總金額，請改說每股成交價")


def flows(changes: list[dict]) -> dict[str, float]:
    """買賣、配息的錢，各幣別一共進出多少（負的是要扣的）。"""
    sums: dict[str, float] = {}
    for c in changes:
        if c["kind"] in ("buy", "sell", "cash_dividend"):
            ccy = "USD" if db.is_us(c["stock"]) else "TWD"
            sums[ccy] = round(sums.get(ccy, 0) + (c["amount"] if c["kind"] == "cash_dividend" else c["shares"] * c["price"] * (-1 if c["kind"] == "buy" else 1)), 2)
    return sums


def ask_bank(job: dict) -> dict:
    """在網站上講的買賣、配息沒說錢從哪一家扣（進哪一家）：卡片上列出來讓他選。"""
    changes = job.get("changes") or []
    if "site" not in job or any(c["kind"] == "cash" for c in changes) or len(sums := flows(changes)) != 1:
        return {}
    (ccy, total), = sums.items()
    banks = list(dict.fromkeys(r["bank"] for r in money.saved(site().engine())["cash"] or [] if r["ccy"] == ccy)) if total else []
    return {"banks": banks, "way": "out" if total < 0 else "in"} if banks else {}


@router.post("/say")
def say(body: SayIn):
    """聽懂一句話 → 試算。還沒寫，之後一樣要按「寫進去」。聽不懂就說哪裡不懂，不猜。"""
    with site().engine().connect() as conn:
        try:
            heard = hear.hear(body.text, world(conn))
        except hear.Unclear as err:
            raise bad(str(err)) from None
        if "undo" in heard:
            heard["undo"] = heard["undo"] or last_done(conn)
        else:
            check_price(conn, heard["changes"])
    if "undo" in heard:
        return {"id": prepare({"undo": heard["undo"]}, ["holdings", "money"], None)["id"]}
    try:
        changes = [Change(**c, **({"again": True} if n in body.again and "again" not in c else {})).model_dump(exclude_none=True) for n, c in enumerate(heard["changes"])]
    except ValidationError:
        raise bad("數字太大，請確認後再說一次") from None
    return try_it(changes, heard["notes"])


def try_it(changes: list[dict], notes: list[tuple[int, str]], instead: int | None = None) -> dict:
    """試算。看起來記過了的不算錯：問他是不是真的又有一筆（n＝第幾項，0 起算）。"""
    try:
        return {"id": prepare({"changes": changes}, ["holdings", "money"], None, notes, instead)["id"]}
    except HTTPException as err:
        if err.status_code != 409 or "請確認後再新增" not in str(err.detail):
            raise
        n = re.match(r"第 (\d+) 項：", str(err.detail))
        return {"id": None, "again": err.detail, "n": int(n[1]) - 1 if n else 0}


@router.post("/bank")
def pick_bank(body: BankIn):
    """卡片上選了錢從哪一家扣：同一份加上那家的現金，重新試算一次。用的是那一份存的內容，日期、股數都不會因為重講而變。"""
    v = voice_changes.c
    with site().engine().connect() as conn:
        r = conn.execute(select(voice_changes).where(v.id == body.id)).mappings().first()
    if r and r["status"] in ("done", "undone"):
        raise bad(f"先前已儲存（第 {r['id']} 筆），沒有重複儲存" if r["status"] == "done" else f"第 {r['id']} 筆已復原，沒有再儲存", 409)
    if r is None or r["status"] != "pending" or not fresh(r["at"]):
        raise bad("這筆已失效，沒有儲存。請再說一次", 409)
    if body.bank not in ask_bank(r["job"]).get("banks", []):
        raise bad("這筆不用選這家銀行")
    (ccy, total), = flows(r["job"]["changes"]).items()
    changes = [{**c, "again": c.get("again", False) or n in body.again} for n, c in enumerate([*r["job"]["changes"], {"kind": "cash", "bank": body.bank, "ccy": ccy, "delta": total}])]
    # 聽的時候說過的（五零對到 0050、日期跟前面一樣）要留著；「沒有改現金」「現金沒有動」現在不對了
    notes = [(n, w) for n, x in enumerate(r["shown"]) for w in x["warnings"] if "本次未更新現金" not in w and "的現金未修改。" not in w]
    if any(c["kind"] != "cash_dividend" for c in r["job"]["changes"] if c["kind"] in ("buy", "sell", "cash_dividend")):
        notes.append((len(changes) - 1, "依成交價計算，未含手續費和稅金"))
    return try_it(changes, notes, instead=body.id)
