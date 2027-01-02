"""資產頁：各家銀行現金、信貸、薪水和每月花費（12/29）、風險線（使用者 12/26 要的）。金額你自己填，或用講的記（voice.py）。

存在 kv "money"，只有登入後的網站讀得到。金額是你的私人資料：
- 連同每天的總數（money_log）都不放進每天的備份（backup.PRIVATE_KV）：repo 是公開的，備份雖然加密，還是誰都能下載。
- 連接器只有登入時勾了「現金和信貸」才讀寫（voice.py）；推播、每日更新不讀這一份。
每一段都是 None＝還沒填；空的清單＝你說沒有。
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update

from twswing.data import us_universe as uni
from twswing.web import db, us_pages
from twswing.web.trading_calendar import TAIPEI, next_tw_day, saved_holidays, settle_only

KEY = "money"
BUY_KEY = "money_last_buy"  # 最近一次「買了」沒登記過的股票是哪一天；buys＝沒寫進明細的買賣，只有日期和代號
LOG_KEY = "money_log"  # 每天一筆總數，畫淨資產的變化用；你打開網站時記，每日更新不碰
LOG_MAX = 1500
ASK_KEY = "money_settled"  # 你說「現金改好了」是什麼時候：之後才記進網站的買賣還要再問
MAX = 1e12
# 選股表沒收、但你可能登記的美股槓桿、反向 ETF：一天漲跌是指數的幾倍（名目倍數）
MORE_LEV = {"SPXL": 3, "TNA": 3, "TECL": 3, "FAS": 3, "LABU": 3, "NVDL": 2, "TSLL": 2, "QID": -2, "SDS": -2, "PSQ": -1, "SH": -1,
            "SPXU": -3, "SPXS": -3, "TZA": -3, "SOXS": -3, "TECS": -3, "FAZ": -3, "LABD": -3}


def _name(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("要寫哪一家銀行")
    if sum(c.isdigit() for c in v) >= 6:
        raise ValueError("看起來像帳號：這裡只要銀行名字，不要填帳號")
    return v


class CashIn(BaseModel):
    bank: str = Field(max_length=20)
    ccy: str = Field(default="TWD", pattern="^(TWD|USD)$")
    amount: float = Field(ge=0, le=MAX, allow_inf_nan=False)
    on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")  # 哪一天填的

    _bank = field_validator("bank")(_name)


class LoanIn(BaseModel):
    bank: str = Field(max_length=20)
    left: float = Field(ge=0, le=MAX, allow_inf_nan=False)  # 還剩多少本金
    rate: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)  # 年利率 %
    monthly: float | None = Field(default=None, ge=0, le=MAX, allow_inf_nan=False)  # 每月還多少
    end: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")  # 還到哪個月
    on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

    _bank = field_validator("bank")(_name)


class CostIn(BaseModel):
    """每月固定花費的一項：房租、吃飯、訂閱。信貸的月付不放這裡（資產頁自己會加）。"""
    name: str = Field(max_length=20)
    ccy: str = Field(default="TWD", pattern="^(TWD|USD)$")
    amount: float = Field(ge=0, le=MAX, allow_inf_nan=False)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not (v := v.strip()):
            raise ValueError("要寫是什麼花費")
        return v


class BudgetIn(BaseModel):
    """薪水（實拿，台幣）和每月花費。沒填的是 None。"""
    pay: float | None = Field(default=None, ge=0, le=MAX, allow_inf_nan=False)
    costs: list[CostIn] | None = Field(default=None, max_length=40)


class LinesIn(BaseModel):
    """風險線：標準的數字在前端 wealth.js；這裡只存你自己改過的，None＝用網站的標準。"""
    exposure_max: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)  # 實際曝險最多是淨資產的幾 %
    cash_min: float | None = Field(default=None, gt=0, le=100, allow_inf_nan=False)  # 現金最少占總資產幾 %
    months_min: float | None = Field(default=None, gt=0, le=600, allow_inf_nan=False)  # 現金最少撐幾個月


class MoneyIn(BaseModel):
    cash: list[CashIn] | None = Field(default=None, max_length=40)
    loans: list[LoanIn] | None = Field(default=None, max_length=40)
    budget: BudgetIn | None = None  # 沒送這一欄（還沒更新的舊網頁）就留著原本的，不會洗掉
    lines: LinesIn = Field(default_factory=LinesIn)
    settled: datetime | None = None  # 這次連現金一起對過了：到哪個時間為止記的買賣不用再問（unsettled 的 upto）
    rev: int = Field(default=0, ge=0)  # 你改的是哪一版：跟網站上的不一樣就不存，免得蓋掉別台裝置剛改的


class DayIn(BaseModel):
    """那天打開網站時的總數（台幣）。前端算好才送：跟資產頁同一套算法，缺資料時不送。"""
    tw: float = Field(ge=0, le=MAX, allow_inf_nan=False)
    us: float = Field(ge=0, le=MAX, allow_inf_nan=False)
    cash: float = Field(ge=0, le=MAX, allow_inf_nan=False)
    debt: float = Field(ge=0, le=MAX, allow_inf_nan=False)
    rev: int = Field(ge=0)  # 用哪一版的現金和信貸算的
    exposure: float = Field(ge=-MAX * 3, le=MAX * 3, allow_inf_nan=False)


class Stale(Exception):
    """別台裝置剛改過。"""


def _tidy(x) -> dict:
    x = x if isinstance(x, dict) else {}
    return {"cash": x.get("cash"), "loans": x.get("loans"), "budget": x.get("budget"), "lines": {**LinesIn().model_dump(), **(x.get("lines") or {})},
            "rev": x.get("rev") or 0}


def saved(e) -> dict:
    return _tidy(db.get_kv(e, KEY, None))


@contextmanager
def _held(e, key: str):
    """鎖住這一份再讀，寫完才放開：網站存檔和用講的同時來，後面那個會看到前面寫好的。
    先放一列空的，不然第一次存的時候沒有東西可以鎖。e 可以是資料庫引擎，也可以是 voice.Tx（同一個交易）。"""
    kv = db.kv
    now = datetime.now(timezone.utc)
    with e.begin() as conn:
        conn.execute(db._insert(e, kv).values(key=key, value={}, updated_at=now).on_conflict_do_nothing(index_elements=["key"]))
        x = conn.execute(select(kv.c.value).where(kv.c.key == key).with_for_update()).scalar()
        yield (json.loads(x) if isinstance(x, str) else x), lambda v: conn.execute(
            update(kv).where(kv.c.key == key).values(value=v, updated_at=now))


def read(e, held: list[str]) -> dict:
    """填的內容，加上算總額要用的：美元匯率、登記的美股裡有哪幾檔是槓桿 ETF。"""
    lev = {s: n for s in held if (n := uni.ETFS[s][2] if s in uni.ETFS else MORE_LEV.get(s)) not in (None, 1)}
    return {**saved(e), "fx": us_pages.fx(e), "lev": lev, "last_trade": last_trade(e), "unsettled": unsettled(e)}


def last_trade(e) -> str | None:
    """最近一次記買賣是哪一天：現金填的日子比它早，就要提醒現金可能不對了。"""
    h, t = db.holding_entries.c, db.trades.c
    with e.connect() as conn:
        days = [conn.execute(select(func.max(h.date)).where(h.kind.in_(("buy", "sell")))).scalar(), conn.execute(select(func.max(t.sold_on))).scalar()]
    days.append(last_buy(e))
    return max((str(d)[:10] for d in days if d), default=None)


def note_trade(e, stock: str, hid: int, day: str | None = None) -> None:
    """有些買賣沒有寫進明細（新的一檔、照券商改股數）：另外記著，才問得到現金。hid 是那一列持倉的編號，後來刪掉、復原了就不用再問。"""
    x = db.get_kv(e, BUY_KEY, None) or {}
    buys = [*(x.get("buys") or []), {"day": str(day or _today())[:10], "at": _now(), "stock": stock, "hid": hid}][-20:]
    db.set_kv(e, BUY_KEY, {"day": "", **x, "buys": buys})  # 包成物件：kv 直接存一個字串，讀回來會壞


def note_buy(e, day: str, stock: str, hid: int) -> None:
    note_trade(e, stock, hid, day)
    set_last_buy(e, max(str(day)[:10], last_buy(e)))


def last_buy(e) -> str:
    return (db.get_kv(e, BUY_KEY, None) or {}).get("day") or ""


def set_last_buy(e, day: str) -> None:
    """復原用：只放回最近買進日，其他還沒問完的買進留著。"""
    db.set_kv(e, BUY_KEY, {**(db.get_kv(e, BUY_KEY, None) or {}), "day": day})


def _iso(t) -> str:
    """都換成同一種寫法才能比先後（SQLite 讀回來沒有時區）。"""
    t = datetime.fromisoformat(t) if isinstance(t, str) else t
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat(timespec="microseconds")


def _now() -> str:
    return _iso(datetime.now(timezone.utc))


def _today() -> str:
    return datetime.now(TAIPEI).date().isoformat()


def _pays(day: str, stock: str, closed: set[str]) -> str:
    """買賣的錢哪一天才扣款、入帳：台股是兩個交易日後，美股也抓兩個上班日。春節前不交易但照樣交割的兩天也要數。"""
    try:
        closed = closed - settle_only(closed)
        for _ in range(2):
            day = next_tw_day(day, set() if db.is_us(stock) else closed)
    except ValueError:  # 日期寫法怪的
        pass
    return day


def unsettled(e) -> dict | None:
    """記過買賣、現金可能還沒跟著改：最近哪一天、哪幾檔。due＝錢最晚哪天才扣或入帳（過了就是 None）。

    扣款日早於填現金那天的不問：填的時候銀行餘額已經是扣完的。其他的兩種情況要問：
    - 上次說「現金改好了」之後才記進網站的買賣。改了某一家不算數，可能是別家的錢。
    - 說過之後又改了現金，但錢還沒扣：這時照銀行餘額填，會把還沒扣的錢多算一次。
    upto 按「改好了」時帶回來，中間又記的那筆才不會一起算問過。"""
    x = db.get_kv(e, KEY, None) or {}
    cash = x.get("cash")
    if cash is None:
        return None
    ok = db.get_kv(e, ASK_KEY, None) or {}
    first, mark, edited = min((c["on"] for c in cash), default=""), ok.get("at") or "", x.get("cash_at") or ""
    again = datetime.fromisoformat(edited).astimezone(TAIPEI).date().isoformat() if edited > (ok.get("cash") or "") else "9999"
    h, n, t = db.holdings.c, db.holding_entries.c, db.trades.c
    with e.connect() as conn:
        have = set(conn.execute(select(h.id)).scalars())
        rows = [*conn.execute(select(t.sold_on, t.created_at, t.stock_id)),
                *conn.execute(select(n.date, n.created_at, h.stock_id).where(n.kind == "buy", n.holding_id == h.id))]
    rows += [(b["day"], b["at"], b["stock"]) for b in (db.get_kv(e, BUY_KEY, None) or {}).get("buys") or [] if b["hid"] in have]
    closed, new = saved_holidays(db.get_kv(e, "tw_holidays", {})), []
    for day, at, sid in rows:
        if day and at:
            day, at = str(day)[:10], _iso(at)
            pay = _pays(day, sid, closed)
            if (at > mark and pay >= first) or pay >= again:
                new.append((day, at, sid, pay))
    if not new:
        return None
    due = max(x[3] for x in new)
    return {"day": max(x[0] for x in new), "stocks": sorted({x[2] for x in new}), "upto": max(x[1] for x in new), "due": due if due >= _today() else None}


def settle(e, upto=None) -> None:
    """現金跟著買賣改好了。沒給時間就是到現在為止。"""
    was, now = (db.get_kv(e, ASK_KEY, None) or {}).get("at") or "", _now()
    db.set_kv(e, ASK_KEY, {"at": max(was, min(_iso(upto), now) if upto else now), "cash": now})


def write(e, body: MoneyIn) -> dict:
    """讀版本和寫入在同一個交易裡；版本不對丟 Stale。"""
    with _held(e, KEY) as (x, put):
        now, new = _tidy(x), body.model_dump(exclude={"settled"})
        if body.rev != now["rev"]:
            raise Stale
        if "budget" not in body.model_fields_set:
            new["budget"] = now["budget"]
        put({**new, "cash_at": (x or {}).get("cash_at") if new["cash"] == now["cash"] else _now(), "rev": now["rev"] + 1,
             "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    if body.settled:
        settle(e, body.settled)
    return {**saved(e), "unsettled": unsettled(e)}


def log(e) -> list[dict]:
    return (db.get_kv(e, LOG_KEY, None) or {}).get("days") or []


def note_day(e, day: str, body: DayIn) -> list[dict]:
    """同一天再打開就換成最新的，一天只留一筆。送來的是舊的那一版（別的地方剛改過）就不記，那一頁重讀之後會再送。"""
    row = {"day": day, **{k: round(v) for k, v in body.model_dump(exclude={"rev"}).items()}}
    with _held(e, LOG_KEY) as (x, put):
        days = (x or {}).get("days") or []
        if body.rev == saved(e)["rev"] and row not in days:
            days = sorted([d for d in days if d["day"] != day] + [row], key=lambda d: d["day"])[-LOG_MAX:]
            put({"days": days})
    return days


def drop_day(e, day: str) -> list[dict]:
    """那天填錯了（例如多打一個 0）：刪掉那一筆。"""
    with _held(e, LOG_KEY) as (x, put):
        days = [d for d in (x or {}).get("days") or [] if d["day"] != day]
        put({"days": days})
    return days


def forget_since(e, day: str) -> None:
    """用講的記錯又復原：那天起記的總數是用錯的金額算的，拿掉。下次打開網站會重記今天這筆。"""
    with _held(e, LOG_KEY) as (x, put):
        put({"days": [d for d in (x or {}).get("days") or [] if d["day"] < day]})
