"""資產頁：各家銀行現金、信貸和風險線（使用者 12/26 要的）。金額你自己填，或用講的記（voice.py）。

存在 kv "money"，只有登入後的網站讀得到。金額是你的私人資料：
- 連同每天的總數（money_log）都不放進每天的備份（backup.PRIVATE_KV）：repo 是公開的，備份雖然加密，還是誰都能下載。
- 連接器只有登入時勾了「現金和信貸」才讀寫（voice.py）；推播、每日更新不讀這一份。
三段都是 None＝還沒填；空的清單＝你說沒有。
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update

from twswing.data import us_universe as uni
from twswing.web import db, us_pages

KEY = "money"
BUY_KEY = "money_last_buy"  # 最近一次「買了」沒登記過的股票是哪一天（只有日期；那條路不會寫買進明細）
LOG_KEY = "money_log"  # 每天一筆總數，畫淨資產的變化用；你打開網站時記，每日更新不碰
LOG_MAX = 1500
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


class LinesIn(BaseModel):
    """風險線：照策略訂的數字在前端 wealth.js planLine（跟著規則狀態變）；這裡只存你自己改過的，None＝照策略。"""
    exposure_max: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)  # 實際曝險最多是淨資產的幾 %
    cash_min: float | None = Field(default=None, gt=0, le=100, allow_inf_nan=False)  # 現金最少占總資產幾 %
    months_min: float | None = Field(default=None, gt=0, le=600, allow_inf_nan=False)  # 現金最少夠付幾個月信貸


class MoneyIn(BaseModel):
    cash: list[CashIn] | None = Field(default=None, max_length=40)
    loans: list[LoanIn] | None = Field(default=None, max_length=40)
    lines: LinesIn = Field(default_factory=LinesIn)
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
    return {"cash": x.get("cash"), "loans": x.get("loans"), "lines": {**LinesIn().model_dump(), **(x.get("lines") or {})},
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
    return {**saved(e), "fx": us_pages.fx(e), "lev": lev, "last_trade": last_trade(e)}


def last_trade(e) -> str | None:
    """最近一次記買賣是哪一天：現金填的日子比它早，就要提醒現金可能不對了。"""
    h, t = db.holding_entries.c, db.trades.c
    with e.connect() as conn:
        days = [conn.execute(select(func.max(h.date)).where(h.kind.in_(("buy", "sell")))).scalar(), conn.execute(select(func.max(t.sold_on))).scalar()]
    days.append(last_buy(e))
    return max((str(d)[:10] for d in days if d), default=None)


def note_buy(e, day: str) -> None:
    db.set_kv(e, BUY_KEY, {"day": max(str(day)[:10], last_buy(e))})  # 包成物件：kv 直接存一個字串，讀回來會壞


def last_buy(e) -> str:
    return (db.get_kv(e, BUY_KEY, None) or {}).get("day") or ""


def write(e, body: MoneyIn) -> dict:
    """讀版本和寫入在同一個交易裡；版本不對丟 Stale。"""
    with _held(e, KEY) as (x, put):
        rev = _tidy(x)["rev"]
        if body.rev != rev:
            raise Stale
        put({**body.model_dump(), "rev": rev + 1, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return saved(e)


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
