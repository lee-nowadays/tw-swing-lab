"""第四輪 R4-U1：美股多資產 ETF 每月輪動（雙動能、分格持有），照 config/r4_u1_registration.json（事前登記）。

    python -m twswing.research.r4_u1 --prices-csv data/research/r4_u1_prices.csv \
        --fx-csv data/research/r4_u1_fx.csv --rf-csv data/research/r4_u1_rf.csv     # 結果寫到 results/r4_u1.json

規格：review/r4/adv2-spec-v5.md（定案 v5）。三個 CSV 沒給就呼叫 r4_u1_data 下載（只在 CI，有 yfinance、連得到 Yahoo）。
凍結：登記檔 sha256 ≠ REG_SHA256 → 拒絕；results/r4_u1.json 已存在 → 拒絕（不覆寫、沒有 --force）。
判定函式 evaluate 只吃 MainMetrics（主版本：基本成本、交割等待、限價成交）；敏感度、理想版、網站成本版、
EFA 版、長歷史代理版都放在 ReportOnly，型別上傳不進判定函式。門檻數字全部從登記讀，這個模組不寫門檻常數。
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from twswing.research import r4_u1_data as rd

ROOT = Path(__file__).resolve().parents[3]
REG_PATH = ROOT / "config" / "r4_u1_registration.json"
RESULTS_PATH = ROOT / "results" / "r4_u1.json"
ANSWER_PATH = ROOT / "config" / "r4_h1_q3_answer.json"
# 事前登記 d6914a9，登記修訂 1（D10，d3ef298）、修訂 2（forward.e10 跌幅那條＋D10 最深加全期段，4e22a4a），
# 都在還沒有任何結果時修訂：登記檔位元組的 sha256。跑的時候核對，不一致就不跑。
REG_SHA256 = "227a43c22996f954ad1c5f8a9c1d7276f9f8d671a4a494a17a469592596d59b5"
# 答案檔（r4-risk 1ae2cb5 帶進來）第一筆的 sha256（answer_sha256）：登記修訂後它只是使用者原話紀錄、不再當 D10 輸入，
# 但第一筆仍不得改（不符 → 中止）。
# 不用 git 歷史核對，因為 CI checkout 是 fetch-depth 1。
ANSWER0_SHA256 = "72a85434972eca31c86c1ebd3a27f78de8ee8103f912149d9dac2425c134ca33"


class Refuse(RuntimeError):
    """凍結規則：拒絕執行。"""


class ZeroDenominator(RuntimeError):
    """比值型門檻的分母為 0（標準差 0、最大跌幅 0）：中止並列出。"""


# ================================================================ 登記

def load_registration(path: str | Path = REG_PATH) -> tuple[dict, str]:
    raw = Path(path).read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def check_frozen(reg_sha: str, out: str | Path = RESULTS_PATH, want_sha: str = REG_SHA256) -> None:
    problems = []
    if reg_sha != want_sha:
        problems.append(f"登記檔 sha256 {reg_sha[:12]}… 跟程式寫死的 {want_sha[:12]}… 不同")
    if Path(out).exists():
        problems.append(f"{out} 已經存在（結果只跑一次，不覆寫）")
    if problems:
        raise Refuse("；".join(problems))


# ================================================================ 小零件（規格第 8 節的函式名）

def month_ends(cal: list[str]) -> list[str]:
    """月底 M＝某月最後一個交易日，而且 M 之後存在一個日期在下個月的交易日（尾端不完整月份不算）。"""
    return [cal[i] for i in range(len(cal) - 1) if cal[i + 1][:7] != cal[i][:7]]


def total_return(close: pd.Series, div: pd.Series) -> pd.Series:
    return rd.total_return(close, div)


def shift_month(ym: str, k: int) -> str:
    n = int(ym[:4]) * 12 + int(ym[5:7]) - 1 + k
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


def momentum(tr: pd.Series, M: str, L: int, me: dict[str, str] | None = None) -> float:
    """R_L(x, M)＝TR(M)÷TR(M_L)−1，M_L＝往前 L 個月那個月的月底交易日。me＝{年-月: 月底日}。"""
    if me is None:
        me = {d[:7]: d for d in month_ends(list(tr.index))}
    ml = me.get(shift_month(M[:7], -L))
    if ml is None or ml not in tr.index or M not in tr.index:
        return float("nan")
    a, b = float(tr.loc[ml]), float(tr.loc[M])
    if not (np.isfinite(a) and np.isfinite(b)) or a <= 0:
        return float("nan")
    return b / a - 1


def select(R: dict[str, float], rf_asset: float, N: int, order: list[str], parking: str = "SHY",
           eps: float = 1e-12) -> list[str]:
    """依 R 由大到小（差 < eps 算同分，照 order）取前 N；R(x) > R(SHY) 才拿 x，否則那格拿 SHY（同分拿 SHY）。"""
    def cmp(a: str, b: str) -> int:
        if abs(R[a] - R[b]) < eps:
            return order.index(a) - order.index(b)
        return -1 if R[a] > R[b] else 1

    ranked = sorted(order, key=functools.cmp_to_key(cmp))
    picks = [x if R[x] - rf_asset >= eps else parking for x in ranked[:N]]
    return [x for x in picks if x != parking] + [x for x in picks if x == parking]


def assign_slots(held: list[str | None], targets: list[str]) -> list[str]:
    """回傳每格的新標的。持有目標標的的格子依編號由小到大保留到格數用完；其餘要換，
    還沒滿足的目標依 targets 的順序（排名，SHY 最後）分給要換的格子，編號小的先。"""
    need = Counter(targets)
    new: list[str | None] = [None] * len(held)
    for i, h in enumerate(held):
        if h is not None and need[h] > 0:
            new[i] = h
            need[h] -= 1
    rest = []
    for t in targets:  # 依 targets 的順序展開還沒滿足的
        if need[t] > 0:
            rest.append(t)
            need[t] -= 1
    k = 0
    for i in range(len(held)):
        if new[i] is None:
            new[i] = rest[k]
            k += 1
    return new  # type: ignore[return-value]


def fill_limit(side: str, prev_close: float, o: float, h: float, l: float, mult: float) -> float | None:  # noqa: E741
    """限價單滑價前成交價；沒成交回傳 None。賣：限價＝前收×mult（0.99）；買：前收×mult（1.01）。"""
    lim = prev_close * mult
    if side == "sell":
        if o >= lim:
            return o
        return lim if h >= lim else None
    if o <= lim:
        return o
    return lim if l <= lim else None


def settle_days(d: str, schedule: list[dict]) -> int:
    for s in schedule:
        if s["before"] is None or d < s["before"]:
            return int(s["days"])
    raise ValueError("交割表沒有最後一段")


def settle_date(cal: list[str], d: str, schedule: list[dict]) -> str | None:
    """d 賣出成交的交割日（第 k 個美股交易日之後）；超出資料 → None。"""
    i = cal.index(d) + settle_days(d, schedule)
    return cal[i] if i < len(cal) else None


def dividend_owner(cal: list[str], ex_date: str) -> str:
    """股利歸「除息日前一個交易日收盤時」的持股：回傳那一天。"""
    return cal[cal.index(ex_date) - 1]


def needs_rebalance(dev: dict, band: float) -> bool:
    """多資產基準年度再平衡：任一檔偏離 ≥ band 才動（偏離 < 1 個百分點不動）；1e-12 吸收浮點誤差。"""
    return max(abs(x) for x in dev.values()) >= band - 1e-12


def idle_topup(cash: float, price: float, costs: "Costs", exe: "Exec") -> bool:
    """閒置現金（4.4）：現金 ≥ max(idle_min, 一股價格＋手續費) → 每月 T1 加買。"""
    return cash >= max(exe.idle_min, price + costs.commission(price))


def shares_for(budget: float, price: float, slip: float, commission, fx: float = 0.0) -> int:
    """整股：從 floor(budget÷(price×(1＋slip)×(1＋fx))) 往下減到 成交金額＋手續費＋換匯 ≤ budget。"""
    unit = price * (1 + slip)
    if unit <= 0 or budget <= 0:
        return 0
    n = int(math.floor(budget / (unit * (1 + fx))))
    while n > 0 and n * unit + commission(n * unit) + n * unit * fx > budget + 1e-9:
        n -= 1
    return max(n, 0)


# ================================================================ 市場資料

class Market:
    """所有標的對齊到交易日曆（預設 SPY 的日子）。"""

    def __init__(self, px: dict[str, pd.DataFrame], cal: list[str] | None = None):
        self.cal = list(cal) if cal is not None else list(px["SPY"].index)
        self.idx = {d: i for i, d in enumerate(self.cal)}
        self.o, self.h, self.l, self.c, self.div, self.tr = {}, {}, {}, {}, {}, {}
        for t, df in px.items():
            r = df.reindex(self.cal)
            self.o[t] = r["open"].to_numpy(float)
            self.h[t] = r["high"].to_numpy(float)
            self.l[t] = r["low"].to_numpy(float)
            self.c[t] = r["close"].to_numpy(float)
            self.div[t] = r["dividend"].fillna(0).to_numpy(float)
            listed = df.index[df["close"].notna()]
            tr = rd.total_return(df.loc[listed, "close"], df.loc[listed, "dividend"])
            self.tr[t] = tr.reindex(self.cal)
        self.me = month_ends(self.cal)
        self.me_set = set(self.me)
        self.me_map = {d[:7]: d for d in self.me}

    def first_on_or_after(self, d: str) -> int:
        i = int(np.searchsorted(np.array(self.cal), d, side="left"))
        if i >= len(self.cal):
            raise ValueError(f"{d} 之後沒有交易日")
        return i

    def last_on_or_before(self, d: str) -> int:
        i = int(np.searchsorted(np.array(self.cal), d, side="right")) - 1
        if i < 0:
            raise ValueError(f"{d} 之前沒有交易日")
        return i

    def last_full_month_end(self) -> str:
        return self.me[-1]


# ================================================================ 成本、執行

@dataclass(frozen=True)
class Costs:
    commission_rate: float
    min_commission: float
    slippage: float
    per_trade_fx: float = 0.0
    div_tax: float = 0.30

    def commission(self, value: float) -> float:
        return max(self.min_commission, value * self.commission_rate) if value > 0 else 0.0


@dataclass(frozen=True)
class Exec:
    buy_mult: float = 1.01
    sell_mult: float = 0.99
    wait_settlement: bool = True
    fill: str = "limit"  # limit／open（理想版）／close（收盤成交）
    schedule: tuple = ()
    min_order: float = 500.0
    idle_min: float = 1500.0


def costs_from(reg: dict, level: str, per_trade_fx: bool = False) -> Costs:
    c = reg["costs"][level]
    fx = 0.0
    if per_trade_fx:
        p = reg["costs"]["per_trade_fx_variant"]
        fx = p["stress_rate"] if level == "stress" else p["rate"]
    return Costs(c["commission_rate"], c["min_commission_usd"], c["slippage"], fx, reg["costs"]["dividend_withholding"])


def exec_from(reg: dict, **kw) -> Exec:
    e = reg["execution"]
    base = dict(buy_mult=e["buy_limit_mult"], sell_mult=e["sell_limit_mult"], wait_settlement=True, fill="limit",
                schedule=tuple((s["before"], s["days"]) for s in e["settlement"]["schedule"]),
                min_order=reg["capital"]["min_order_usd"], idle_min=reg["idle_cash"]["min_usd"])
    base.update(kw)
    return Exec(**base)


def _schedule(exe: Exec) -> list[dict]:
    return [{"before": b, "days": d} for b, d in exe.schedule]


# ================================================================ 模擬

@dataclass
class Trade:
    book: int
    ticker: str
    events: list = field(default_factory=list)  # (i, 現金流, 股數變動, 種類)
    closed_i: int | None = None


@dataclass
class Order:
    book: int
    ticker: str
    side: str
    shares: int = 0  # 賣單的股數
    budget: float | None = None  # 買單：None＝用該格全部可用現金
    kind: str = "switch"
    placed_i: int = 0
    delay: int = 0


@dataclass
class Book:
    cash: float
    shares: dict = field(default_factory=dict)
    pending: list = field(default_factory=list)  # [可用日 index, 金額]
    deferred: dict | None = None  # 多資產基準再平衡：交割後才下的買單（標的 → 偏低金額）
    open_trades: dict = field(default_factory=dict)

    def held(self) -> list[str]:
        return [t for t, s in self.shares.items() if s > 0]

    def settle(self, i: int) -> None:
        keep = []
        for a, amt in self.pending:
            if a is not None and a <= i:
                self.cash += amt
            else:
                keep.append([a, amt])
        self.pending = keep


@dataclass
class RotationSpec:
    L: int
    N: int
    risk: list[str]
    order: list[str]
    parking: str = "SHY"


@dataclass
class WeightsSpec:
    weights: dict
    band: float = 0.01
    rebalance: bool = True


@dataclass
class SimResult:
    curve: pd.Series
    trades: list
    log: dict
    holdings: dict  # 日期 → 持有標的（排序後的 tuple）
    signals: list
    month_end_nav: pd.Series


def simulate(mkt: Market, spec, costs: Costs, exe: Exec, capital: float, first_signal: str,
             last_day: str | None = None) -> SimResult:
    """一路跑：first_signal（月底，帳戶還是現金）收盤出第一個訊號，之後每天；last_day 收盤結束。"""
    cal = mkt.cal
    i0 = mkt.idx[first_signal]
    if first_signal not in mkt.me_set:
        raise ValueError(f"{first_signal} 不是月底")
    i_end = mkt.idx[last_day] if last_day else len(cal) - 1
    rotation = isinstance(spec, RotationSpec)
    nb = spec.N if rotation else 1
    books = [Book(cash=capital / nb) for _ in range(nb)]
    trades: list[Trade] = []
    orders: list[Order] = []
    sched = _schedule(exe)
    log = {"fees": 0.0, "fx_cost": 0.0, "div_withheld": 0.0, "div_net": 0.0, "limit_delay_days": 0,
           "cancelled": 0, "settle_wait_days": 0, "fills": 0, "skipped_small": 0, "odd_cash_pct": [],
           "unfilled_at_end": 0}
    curve = {cal[i0]: capital}
    holdings: dict[str, tuple] = {}
    signals: list[dict] = []
    me_nav = {cal[i0]: capital}

    def prev_close(t: str, i: int) -> float:
        return float(mkt.c[t][i - 1])

    def equity(i: int) -> float:
        v = 0.0
        for b in books:
            v += b.cash + sum(a for _, a in b.pending)
            for t, s in b.shares.items():
                if s:
                    v += s * float(mkt.c[t][i])
        return v

    def trade_of(k: int, t: str) -> Trade:
        tr = books[k].open_trades.get(t)
        if tr is None:
            tr = Trade(k, t)
            books[k].open_trades[t] = tr
            trades.append(tr)
        return tr

    def gross_price(o: Order, i: int) -> float | None:
        t = o.ticker
        if exe.fill == "open":
            return float(mkt.o[t][i])
        if exe.fill == "close":
            return float(mkt.c[t][i])
        mult = exe.sell_mult if o.side == "sell" else exe.buy_mult
        return fill_limit(o.side, prev_close(t, i), float(mkt.o[t][i]), float(mkt.h[t][i]), float(mkt.l[t][i]), mult)

    def sizing_price(o: Order, i: int) -> float:
        if exe.fill == "open":
            return float(mkt.o[o.ticker][i])
        if exe.fill == "close":
            return float(mkt.c[o.ticker][i])
        return prev_close(o.ticker, i) * exe.buy_mult

    def place_signal(i: int) -> None:
        M = cal[i]
        log["cancelled"] += len(orders)  # 到月底還沒成交 → 撤單、照新訊號重算（延誤天數每天已累加）
        orders.clear()
        for b in books:
            b.deferred = None
        if rotation:
            R = {x: momentum(mkt.tr[x], M, spec.L, mkt.me_map) for x in spec.risk}
            r_shy = momentum(mkt.tr[spec.parking], M, spec.L, mkt.me_map)
            if any(not np.isfinite(v) for v in list(R.values()) + [r_shy]):
                raise rd.DataAbort(f"{M} 動能算不出來（資料不夠 {spec.L} 個月）：{R}，SHY {r_shy}")
            targets = select(R, r_shy, spec.N, spec.order, spec.parking)
            held = [(b.held() or [None])[0] for b in books]
            new = assign_slots(held, targets)
            signals.append({"date": M, "R": R, "R_shy": r_shy, "targets": targets, "slots": new})
            for k, b in enumerate(books):
                if new[k] == held[k]:
                    t = held[k]
                    if t is not None:
                        if idle_topup(b.cash, float(mkt.c[t][i]), costs, exe):
                            orders.append(Order(k, t, "buy", kind="topup", placed_i=i))
                else:
                    if held[k] is not None:
                        orders.append(Order(k, held[k], "sell", shares=b.shares[held[k]], placed_i=i))
                    orders.append(Order(k, new[k], "buy", placed_i=i))
            return
        b = books[0]
        w = spec.weights
        if i == i0:
            for t, wt in w.items():
                orders.append(Order(0, t, "buy", budget=capital * wt, kind="build", placed_i=i))
            return
        vals = {t: b.shares.get(t, 0) * float(mkt.c[t][i]) for t in w}
        tot = sum(vals.values()) + b.cash + sum(a for _, a in b.pending)
        dev = {t: vals[t] / tot - w[t] for t in w}
        january = i + 1 < len(cal) and cal[i + 1][5:7] == "01"
        if spec.rebalance and january and needs_rebalance(dev, spec.band):
            for t in w:
                if dev[t] > 0:
                    n = int(math.floor((vals[t] - tot * w[t]) / float(mkt.c[t][i])))
                    if n > 0:
                        orders.append(Order(0, t, "sell", shares=n, kind="rebalance", placed_i=i))
            b.deferred = {t: tot * w[t] - vals[t] for t in w if dev[t] < 0}
            signals.append({"date": M, "rebalance": True, "dev": dev})
            return
        under = min(w, key=lambda t: dev[t])
        if idle_topup(b.cash, float(mkt.c[under][i]), costs, exe):
            orders.append(Order(0, under, "buy", kind="topup", placed_i=i))

    place_signal(i0)
    for i in range(i0 + 1, i_end + 1):
        d = cal[i]
        for b in books:
            b.settle(i)
        # 股利：除息日前一交易日收盤的持股
        for k, b in enumerate(books):
            for t, s in list(b.shares.items()):
                dv = float(mkt.div[t][i])
                if s > 0 and dv > 0:
                    gross = s * dv
                    net = gross * (1 - costs.div_tax)
                    b.cash += net
                    log["div_withheld"] += gross - net
                    log["div_net"] += net
                    if t in b.open_trades:
                        b.open_trades[t].events.append((i, net, 0, "div"))
        # 賣單
        for o in [o for o in orders if o.side == "sell"]:
            p = gross_price(o, i)
            if p is None:
                o.delay += 1
                log["limit_delay_days"] += 1
                continue
            b = books[o.book]
            px = p * (1 - costs.slippage)
            value = o.shares * px
            fee = costs.commission(value)
            fx = value * costs.per_trade_fx
            net = value - fee - fx
            b.shares[o.ticker] -= o.shares
            log["fees"] += fee
            log["fx_cost"] += fx
            log["fills"] += 1
            if exe.wait_settlement:
                sd = settle_date(cal, d, sched)
                a = mkt.idx[sd] if sd is not None else None
                log["settle_wait_days"] += (a - i) if a is not None else (len(cal) - 1 - i)
            else:
                a = i
            b.pending.append([a, net])
            tr = trade_of(o.book, o.ticker)
            tr.events.append((i, net, -o.shares, "sell"))
            if b.shares[o.ticker] == 0:
                tr.closed_i = i
                del b.open_trades[o.ticker]
                del b.shares[o.ticker]
            orders.remove(o)
        for b in books:
            b.settle(i)
        # 多資產基準：交割完才下再平衡的買單
        for k, b in enumerate(books):
            if b.deferred is not None and not b.pending and not any(o.book == k and o.side == "sell" for o in orders):
                tot = sum(b.deferred.values())
                for t, amt in b.deferred.items():
                    if tot > 0:
                        orders.append(Order(k, t, "buy", budget=b.cash * amt / tot, kind="rebalance", placed_i=i))
                b.deferred = None
        # 買單：該格沒有還沒成交的賣單、賣出款都交割了才下
        for o in [o for o in orders if o.side == "buy"]:
            b = books[o.book]
            if b.pending or any(x.book == o.book and x.side == "sell" for x in orders):
                continue
            budget = b.cash if o.budget is None else min(o.budget, b.cash)
            n = shares_for(budget, sizing_price(o, i), costs.slippage, costs.commission, costs.per_trade_fx)
            if n * sizing_price(o, i) * (1 + costs.slippage) < exe.min_order:
                log["skipped_small"] += 1
                orders.remove(o)
                continue
            p = gross_price(o, i)
            if p is None:
                o.delay += 1
                log["limit_delay_days"] += 1
                continue
            px = p * (1 + costs.slippage)
            value = n * px
            fee = costs.commission(value)
            fx = value * costs.per_trade_fx
            b.cash -= value + fee + fx
            if b.cash < -1e-6:
                raise AssertionError(f"{d} 買進後現金為負 {b.cash}")
            b.shares[o.ticker] = b.shares.get(o.ticker, 0) + n
            log["fees"] += fee
            log["fx_cost"] += fx
            log["fills"] += 1
            trade_of(o.book, o.ticker).events.append((i, -(value + fee + fx), n, "buy"))
            orders.remove(o)
            eq = equity(i)
            if eq > 0:
                log["odd_cash_pct"].append(b.cash / eq)
        curve[d] = equity(i)
        holdings[d] = tuple(sorted(t for b in books for t in b.held()))
        if d in mkt.me_set:
            me_nav[d] = curve[d]
            if i < i_end:
                place_signal(i)
    log["unfilled_at_end"] = len(orders)
    log["avg_odd_cash_pct"] = float(np.mean(log.pop("odd_cash_pct"))) if log["fills"] else 0.0
    return SimResult(pd.Series(curve, dtype=float), trades, log, holdings, signals, pd.Series(me_nav, dtype=float))


# ================================================================ QQQ 200 日線、QLD 波動度版（照 us_backtest 原定義重算）

def band_trend(p: pd.Series, n: int = 200, band: float = 0.01) -> pd.Series:
    ma = p.rolling(n).mean()
    s = pd.Series(np.nan, index=p.index)
    s[p > ma * (1 + band)] = 1.0
    s[p < ma * (1 - band)] = 0.0
    return s.ffill().fillna(0.0).where(ma.notna(), 0.0)


def vol_target(qqq: pd.Series, lev: int = 2, target: float = 0.30) -> pd.Series:
    trend = band_trend(qqq, 200, 0.0)
    vol = qqq.pct_change().rolling(20).std() * np.sqrt(252)
    raw = ((trend * (target / (lev * vol)).clip(upper=1.0)).fillna(0) * 4).round() / 4
    out, cur = [], 0.0
    for x in raw.to_numpy():
        if x == 0 or abs(x - cur) >= 0.25:
            cur = float(x)
        out.append(cur)
    return pd.Series(out, index=qqq.index)


def exposure_sim(mkt: Market, asset: str, exposure: pd.Series, rf_y: pd.Series, start: str, end: str | None,
                 capital: float, cost: float, div_tax: float, cash_share: float, pf_end: str | None = None) -> dict:
    """t 收盤決定的部位比例，t+1 開盤調整（只在比例改變時）；空手現金以 rf×cash_share 計息；可分割單位、不套限價。
    交易＝部位從 0 變正到回 0；pnls 是 pf_end（含）以前賣完的筆加上 pf_end 收盤還沒賣的那筆照收盤估值。"""
    cal = mkt.cal
    i0 = mkt.idx[start]
    i_end = mkt.idx[end] if end else len(cal) - 1
    i_pf = mkt.last_on_or_before(pf_end) if pf_end else i_end
    ex = exposure.reindex(cal).fillna(0.0).to_numpy()
    u, cash, level = 0.0, capital, 0.0
    curve = {cal[i0]: capital}
    trades, cur, pf_open = [], None, None
    for i in range(i0 + 1, i_end + 1):
        o, c, dv = float(mkt.o[asset][i]), float(mkt.c[asset][i]), float(mkt.div[asset][i])
        y = _rf_before(rf_y, cal[i])
        days = (date.fromisoformat(cal[i]) - date.fromisoformat(cal[i - 1])).days
        if u > 0 and dv > 0:
            net = u * dv * (1 - div_tax)
            cash += net
            cur["flows"] += net
        want = float(ex[i - 1])
        val = u * o + cash
        if np.isfinite(o) and val > 0 and want != level:  # 只在部位比例改變時調整（不追漂移）
            level = want
            new_u = want * val / o
            dlt = new_u - u
            fee = abs(dlt) * o * cost
            cash -= dlt * o + fee
            if u == 0 and new_u > 0:
                cur = {"buy": cal[i], "flows": 0.0}
            cur["flows"] += -(dlt * o + fee)
            u = new_u
            if want == 0:
                u = 0.0
                cur["sell"] = cal[i]
                trades.append(cur)
                cur = None
        if np.isfinite(y):
            cash *= (1 + cash_share * y / 100) ** (days / 365)
        curve[cal[i]] = u * c + cash
        if i == i_pf and cur is not None:
            pf_open = cur["flows"] + u * c
    pnls = [t["flows"] for t in trades if t["sell"] <= cal[i_pf]] + ([pf_open] if pf_open is not None else [])
    return {"curve": pd.Series(curve, dtype=float), "trades": trades, "pnls": pnls}


# ================================================================ 指標

def _rf_before(rf_y: pd.Series, d: str) -> float:
    """日期 < d 的最新殖利率（%）。"""
    i = int(np.searchsorted(rf_y.index.to_numpy(), d, side="left")) - 1
    return float(rf_y.iloc[i]) if i >= 0 else float("nan")


def rf_daily(dates: list[str], rf_y: pd.Series) -> np.ndarray:
    """dates[1:] 每天的 rf_t＝(1＋y/100)^(Δ/365)−1，y＝日期 < t 的最新殖利率、Δ＝上一個交易日到 t 的日曆天數。"""
    idx = rf_y.index.to_numpy()
    vals = rf_y.to_numpy(float)
    out = np.empty(len(dates) - 1)
    for k in range(1, len(dates)):
        j = int(np.searchsorted(idx, dates[k], side="left")) - 1
        if j < 0:
            raise rd.DataAbort(f"{dates[k]} 之前沒有無風險利率")
        days = (date.fromisoformat(dates[k]) - date.fromisoformat(dates[k - 1])).days
        out[k - 1] = (1 + vals[j] / 100) ** (days / 365) - 1
    return out


def excess_sharpe(r: np.ndarray, rf: np.ndarray, days: int = 250) -> tuple[float, float]:
    """回傳（超額 Sharpe, 分子＝超額年化 mean(r−rf)×days）；標準差 0 → ZeroDenominator。"""
    x = np.asarray(r, float) - np.asarray(rf, float)
    sd = float(np.std(x, ddof=1)) if len(x) > 1 else 0.0
    if not sd > 0:
        raise ZeroDenominator("超額報酬標準差為 0")
    return float(np.mean(x) / sd * np.sqrt(days)), float(np.mean(x) * days)


def pf_value(pnls: list[float]) -> float | None:
    """PF＝獲利筆總額÷|虧損筆總額|；沒有虧損筆（且有獲利）→ +∞；0 筆或全部 0 → None（無值）。"""
    win = sum(p for p in pnls if p > 0)
    loss = -sum(p for p in pnls if p < 0)
    if loss > 0:
        return win / loss
    return math.inf if win > 0 else None


def segment_trades(res: SimResult, mkt: Market, costs: Costs, s: int, e: int,
                   exclude: tuple[str, ...] = ("SHY",)) -> tuple[list[float], int]:
    """每段 PF 的損益和已平倉筆數（規格 7.1 段初已持有、期末未平倉）。s、e 是段的第一天、最後一天 index。"""
    pnls, closed = [], 0
    for tr in res.trades:
        if tr.ticker in exclude:
            continue
        before = sum(sd for i, _, sd, _ in tr.events if i < s)
        inside = [(i, cf, sd, k) for i, cf, sd, k in tr.events if s <= i <= e]
        if before <= 0 and not inside:
            continue
        pnl = 0.0
        if before > 0:
            pnl -= before * float(mkt.c[tr.ticker][s - 1])  # 段開始前最後一個收盤當成本，不扣買進成本
        pnl += sum(cf for _, cf, _, _ in inside)
        after = before + sum(sd for _, _, sd, _ in inside)
        if after > 0:
            value = after * float(mkt.c[tr.ticker][e]) * (1 - costs.slippage)
            pnl += value - costs.commission(value) - value * costs.per_trade_fx
        if tr.closed_i is not None and s <= tr.closed_i <= e:
            closed += 1
        pnls.append(pnl)
    return pnls, closed


def curve_metrics(curve: pd.Series, rf_y: pd.Series) -> dict:
    """curve 的第一點是段開始前的淨值（基準點）。不四捨五入。"""
    s = curve.dropna()
    dates = list(s.index)
    v = s.to_numpy(float)
    years = (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days / 365.25
    cagr = (v[-1] / v[0]) ** (1 / years) - 1 if years > 0 and v[-1] > 0 else -1.0
    mdd = float(np.min(v / np.maximum.accumulate(v) - 1))
    r = v[1:] / v[:-1] - 1
    sh, num = excess_sharpe(r, rf_daily(dates, rf_y))
    raw = float(np.mean(r) / np.std(r, ddof=1) * np.sqrt(250)) if np.std(r, ddof=1) > 0 else 0.0
    ratio = cagr / abs(mdd) if mdd < 0 else float("nan")
    return {"start": dates[0], "end": dates[-1], "cagr": float(cagr), "mdd": mdd, "excess_sharpe": sh,
            "excess_num": num, "ratio": ratio, "raw_sharpe": raw, "total_return": float(v[-1] / v[0] - 1)}


def seg_curve(curve: pd.Series, mkt: Market, start: str, end: str) -> tuple[pd.Series, int, int]:
    s = mkt.first_on_or_after(start)
    e = mkt.last_on_or_before(end)
    base = max(s - 1, mkt.idx[curve.index[0]])
    c = curve.loc[mkt.cal[base]:mkt.cal[e]]
    return c, s, e


def full_mdd(curve: pd.Series, end: str) -> float:
    """一路跑全期（第一個訊號日的期初本金～end）的最大跌幅（負數）；登記 D10.s_u1.mdd_deepest 的第四段（修訂 2）。"""
    v = curve.loc[:end].dropna().to_numpy(float)
    return float(np.min(v / np.maximum.accumulate(v) - 1))


def metrics(res: SimResult, mkt: Market, rf_y: pd.Series, costs: Costs, start: str, end: str,
            with_trades: bool = True) -> dict:
    c, s, e = seg_curve(res.curve, mkt, start, end)
    m = curve_metrics(c, rf_y)
    if with_trades:
        pnls, closed = segment_trades(res, mkt, costs, s, e)
        m.update(pf=pf_value(pnls), closed_trades=closed, n_pnls=len(pnls))
    return m


# ================================================================ 比值型門檻（規格 7.1 通用規則）

def _need(x: float, what: str) -> float:
    if x is None or not np.isfinite(x):
        raise ZeroDenominator(f"{what} 的比值算不出來（分母為 0）")
    return x


def ratio_pass(s_ratio: float, s_num: float, b_ratio: float, b_num: float, mult: float, strict: bool = False) -> bool:
    """基準比值 > 0：策略比值 ≥ 基準比值×mult；基準比值 ≤ 0：策略分子 ≥ 基準分子（不打折）。strict＝較高。"""
    _need(s_ratio, "策略")
    _need(b_ratio, "基準")
    if b_ratio > 0:
        return s_ratio > b_ratio * mult if strict else s_ratio >= b_ratio * mult
    return s_num > b_num if strict else s_num >= b_num


def ratio_pass_max(s_ratio: float, s_num: float, b1: tuple[float, float], b2: tuple[float, float], mult: float) -> bool:
    """基準＝max(60/40, EW4)：較大比值 > 0 → 照原條件比它；兩個都 ≤ 0 → 策略分子 ≥ 兩者分子較大的。"""
    _need(s_ratio, "策略")
    _need(b1[0], "60/40")
    _need(b2[0], "EW4")
    hi = b1 if b1[0] >= b2[0] else b2
    if hi[0] > 0:
        return s_ratio >= hi[0] * mult
    return s_num >= max(b1[1], b2[1])


# ================================================================ 判定（只吃主版本）

@dataclass(frozen=True)
class MainMetrics:
    """主版本（基本成本、交割等待、限價成交）的指標。敏感度版放 ReportOnly，傳不進 evaluate。"""
    is_: dict  # {"strategy", "6040", "ew4", "shy"}
    halves: list  # 兩半，各 {"strategy", "6040", "ew4", "shy"}
    stress_is: dict  # {"strategy", "6040", "ew4"}
    oos: dict  # {"fresh": {...}, "cut": {...}}，各 {"strategy", "6040"}
    grid: dict  # "L,N" → {"is": 策略指標, "halves": [策略, 策略]}
    d9a: dict  # {"corr", "qqq200_is", "qqq200_halves"}
    account: dict  # {"after", "current", "is_assumption"}
    d10_s_u1: dict | None = None  # D10 的 S_U1 和輸入（登記修訂 1；只報告，見 d10_s_u1_report）


@dataclass(frozen=True)
class ReportOnly:
    data: dict


def _d1_to_d5(st: dict, st_h: list, is_b: dict, halves_b: list, thr: dict) -> dict:
    out = {}
    out["D1"] = ratio_pass_max(st["excess_sharpe"], st["excess_num"],
                               (is_b["6040"]["excess_sharpe"], is_b["6040"]["excess_num"]),
                               (is_b["ew4"]["excess_sharpe"], is_b["ew4"]["excess_num"]), thr["D1"]["mult"])
    out["D2"] = ratio_pass_max(st["ratio"], st["cagr"], (is_b["6040"]["ratio"], is_b["6040"]["cagr"]),
                               (is_b["ew4"]["ratio"], is_b["ew4"]["cagr"]), thr["D2"]["mult"])
    out["D3"] = st["mdd"] >= is_b["6040"]["mdd"]
    d4 = []
    for h, hb in zip(st_h, halves_b):
        a = h["cagr"] > hb["shy"]["cagr"] + thr["D4"]["a_margin"]
        b = ratio_pass(h["ratio"], h["cagr"], hb["ew4"]["ratio"], hb["ew4"]["cagr"], 1.0)
        c = ratio_pass(h["excess_sharpe"], h["excess_num"], hb["6040"]["excess_sharpe"], hb["6040"]["excess_num"], 1.0)
        d4.append({"a": a, "b": b, "c": c})
    out["D4"] = all(x["a"] and x["b"] and x["c"] for x in d4)
    out["D4_detail"] = d4
    t5 = thr["D5"]
    pf = st.get("pf")
    out["D5"] = (st.get("closed_trades", 0) >= t5["min_trades"]
                 and all(h.get("closed_trades", 0) >= t5["min_trades_half"] for h in st_h)
                 and pf is not None and pf >= t5["min_pf"])
    return out


def evaluate(main: MainMetrics, thr: dict) -> dict:
    """D1～D10。回傳 {"D1": {...}, ..., "gating_pass": bool, "status": "模擬實驗"|"移除"}。"""
    if not isinstance(main, MainMetrics):
        raise TypeError("判定只吃主版本（MainMetrics）")
    res: dict = {}
    base = _d1_to_d5(main.is_["strategy"], [h["strategy"] for h in main.halves], main.is_, main.halves, thr)
    for k in ("D1", "D2", "D3", "D4", "D5"):
        res[k] = {"pass": bool(base[k]), "gating": True}
    res["D4"]["detail"] = base["D4_detail"]
    # D6：中位數組（樣本內超額 Sharpe 原值排序第 3 名）和鄰居
    order = sorted(main.grid, key=lambda k: -main.grid[k]["is"]["excess_sharpe"])
    med = order[thr_rank(thr) - 1]

    def passes(k: str) -> bool:
        g = main.grid[k]
        r = _d1_to_d5(g["is"], g["halves"], main.is_, main.halves, thr)
        return all(r[x] for x in ("D1", "D2", "D3", "D4", "D5"))

    neigh = [f"{a},{b}" for a, b in thr_neighbors(thr)]
    n_ok = sum(passes(k) for k in neigh)
    res["D6"] = {"pass": passes(med) and n_ok >= thr["D6"]["neighbors_min_pass"], "gating": True,
                 "median": med, "rank": order, "neighbors_passed": n_ok}
    # D7：壓力成本
    s = main.stress_is
    d7 = (ratio_pass_max(s["strategy"]["excess_sharpe"], s["strategy"]["excess_num"],
                         (s["6040"]["excess_sharpe"], s["6040"]["excess_num"]),
                         (s["ew4"]["excess_sharpe"], s["ew4"]["excess_num"]), thr["D1"]["mult"])
          and ratio_pass_max(s["strategy"]["ratio"], s["strategy"]["cagr"], (s["6040"]["ratio"], s["6040"]["cagr"]),
                             (s["ew4"]["ratio"], s["ew4"]["cagr"]), thr["D2"]["mult"])
          and s["strategy"].get("pf") is not None and s["strategy"]["pf"] >= thr["D7"]["min_pf"])
    res["D7"] = {"pass": bool(d7), "gating": True}
    # D8：兩種樣本外各自
    t8 = thr["D8"]
    d8 = {}
    for kind, seg in main.oos.items():
        st, b = seg["strategy"], seg["6040"]
        pf = st.get("pf")
        a = pf is not None and pf >= t8["min_pf"]
        bb = st["cagr"] >= b["cagr"] * t8["mult"] if b["cagr"] > 0 else st["cagr"] >= b["cagr"]
        c = ratio_pass(st["excess_sharpe"], st["excess_num"], b["excess_sharpe"], b["excess_num"], t8["mult"])
        d = ratio_pass(st["ratio"], st["cagr"], b["ratio"], b["cagr"], t8["mult"])
        e = st["mdd"] >= b["mdd"] - t8["dd_margin"]
        d8[kind] = {"a": a, "b": bb, "c": c, "d": d, "e": e, "pf": pf}
    res["D8"] = {"pass": all(all(v[x] for x in "abcde") for v in d8.values()), "gating": True, "detail": d8}
    # D9(a)
    t9 = thr["D9a"]
    corr = main.d9a.get("corr")
    if corr is not None and np.isfinite(corr) and corr >= t9["corr_min"]:
        q, qh = main.d9a["qqq200_is"], main.d9a["qqq200_halves"]
        st, sth = main.is_["strategy"], [h["strategy"] for h in main.halves]
        wins = {"D1": st["excess_sharpe"] > q["excess_sharpe"], "D2": st["ratio"] > q["ratio"],
                "D3": st["mdd"] > q["mdd"],
                "D4": all(a["cagr"] > b["cagr"] and a["ratio"] > b["ratio"] and a["excess_sharpe"] > b["excess_sharpe"]
                          for a, b in zip(sth, qh)),
                "D5": st.get("pf") is not None and q.get("pf") is not None and st["pf"] > q["pf"]}
        res["D9a"] = {"pass": all(wins.values()), "gating": True, "corr": corr, "wins": wins}
    else:
        res["D9a"] = {"pass": True, "gating": True, "corr": corr, "wins": None, "note": "相關 < 門檻，不用比"}
    # D9(b)
    acc = main.account
    if acc:
        a, c = acc["after"], acc["current"]
        sh = ratio_pass(a["excess_sharpe"], a["excess_num"], c["excess_sharpe"], c["excess_num"], 1.0, strict=True)
        dd = a["mdd"] >= c["mdd"] - thr["D9b"]["dd_margin"]
        res["D9b"] = {"pass": bool(sh and dd), "gating": not acc["is_assumption"], "sharpe": sh, "dd": dd,
                      "note": "配置是評估假設：進模擬時只報告，談真錢前用實際配置代入一次" if acc["is_assumption"] else ""}
    else:
        res["D9b"] = {"pass": None, "gating": False, "note": "帳戶層級沒算"}
    # D10（登記修訂 1）：進模擬（含這次）一律只報告；只在談真錢（E9）時判 U1 的投入 × S_U1 ≤ 分到的 B_i
    res["D10"] = {"pass": None, "gating": False, "note": D10_NOTE, "s_u1": main.d10_s_u1}
    gating = [v["pass"] for v in res.values() if isinstance(v, dict) and v.get("gating")]
    res["gating_pass"] = all(bool(x) for x in gating)
    res["status"] = "模擬實驗" if res["gating_pass"] else "移除"
    return res


def thr_rank(thr: dict) -> int:
    return int(thr["_median_rank"])


def thr_neighbors(thr: dict) -> list:
    return thr["_neighbors"]


def thresholds_from(reg: dict) -> dict:
    """門檻從登記讀；D6 的中位數名次、鄰居也從登記讀（grid）。"""
    t = json.loads(json.dumps(reg["thresholds"]))
    t["_median_rank"] = reg["grid"]["median_rank"]
    t["_neighbors"] = reg["grid"]["neighbors"]
    return t


# ================================================================ D10 上限（跟第 1 題共用的答案檔）

def answer_sha256(answer: dict) -> str:
    """一筆答案的 sha256（鍵排序、不轉義、緊湊分隔），用來核對答案檔第一筆沒被改過。"""
    raw = json.dumps(answer, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _limit_number(x) -> float | None:
    """max_loss_wan 要是 0＜X≤100 的數字（X 萬／每 100 萬）；null、字串（例如 "30%"）、布林、其他 → None，不解析。"""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    x = float(x)
    return x if math.isfinite(x) and 0 < x <= 100 else None


D10_NO_NUMBER_NOTE = ("使用者有回答但沒給上限數字（回答的是實際已賠的幅度，不是上限）。"
                      "登記修訂 1 之後這個答案檔只是原話紀錄，不再當 D10 輸入")
D10_NOTE = ("登記修訂 1：D10 進模擬（含這次）一律只報告；只在談真錢（E9）時判「使用者已選定方案，且 U1 的投入 × S_U1 ≤ "
            "U1 分到的 B_i」。S_U1 和輸入見 s_u1（美元淨值，不含匯率）")


def d10_limit(path: str | Path = ANSWER_PATH, want_first_sha: str | None = ANSWER0_SHA256) -> tuple[float | None, dict]:
    """config/r4_h1_q3_answer.json 的第一筆答案：X 萬／每 100 萬＝X%。
    - 不存在或沒有答案 → None（當作沒答）；
    - 第一筆的 sha256 ≠ want_first_sha → 中止（第一筆不得改；None＝不核對，測試用）；
    - 第一筆沒有上限數字（null、非數字、不是 0＜X≤100）→ None，標 reply_without_number（照沒答處理，不從原話推數字）；
      後面追加的數字只列在 later_numeric_answers，不自動挑（規格只說用第一筆）。
    輸出只帶 max_loss_wan、time，不抄答案檔的自由文字欄（原話、附註另在答案檔，輸出不轉載）。"""
    p = Path(path)
    if not p.exists():
        return None, {"answered": False, "file": str(path), "note": "答案檔不存在"}
    d = json.loads(p.read_text(encoding="utf-8"))
    ans = d.get("answers") or []
    if not ans:
        return None, {"answered": False, "file": str(path), "note": "答案檔沒有答案"}
    first = ans[0]
    sha = answer_sha256(first)
    if want_first_sha is not None and sha != want_first_sha:
        raise rd.DataAbort(f"答案檔第一筆 sha256 {sha[:12]}… 跟程式寫死的 {want_first_sha[:12]}… 不同（第一筆不得改）")
    info = {"file": str(path), "first": {k: first.get(k) for k in ("max_loss_wan", "time")}, "first_sha256": sha,
            "n_answers": len(ans), "changed": len(ans) > 1}
    x = _limit_number(first.get("max_loss_wan"))
    if x is None:
        info.update(answered=False, reply_without_number=True, note=D10_NO_NUMBER_NOTE)
        later = [{"index": k, "max_loss_wan": a.get("max_loss_wan"), "time": a.get("time")}
                 for k, a in enumerate(ans[1:], start=1) if _limit_number(a.get("max_loss_wan")) is not None]
        if later:
            info["later_numeric_answers"] = later
            info["later_note"] = "第一筆沒數字、後來有數字，用哪筆要規格決定（程式不自動挑，D10 仍只報告）"
        return None, info
    info.update(answered=True, reply_without_number=False)
    return x / 100.0, info


# ================================================================ 前瞻（7.3）、E10

def rolling_windows(nav: pd.Series, start_first: str, start_last: str, months: int = 12) -> list[float]:
    """nav＝月底訊號日的帳戶淨值（第一點是期初本金）。每個起點 M（start_first～start_last 的月底）一窗：
    終點＝第 months 個月後的月底；報酬＝終點÷起點−1。"""
    idx = {d[:7]: d for d in nav.index}
    out = []
    for d in nav.index:
        if start_first <= d <= start_last:
            e = idx.get(shift_month(d[:7], months))
            if e is None:
                raise ValueError(f"{d} 之後 {months} 個月沒有月底淨值")
            out.append(float(nav[e] / nav[d] - 1))
    return out


def forward_check(fwd: float, windows: list[float], q: float, method: str) -> dict:
    p = float(np.percentile(np.asarray(windows, float), q, method=method))
    return {"value": fwd, "percentile": p, "pass": bool(fwd >= p), "n_windows": len(windows)}


def e10(fwd_daily_nav: pd.Series, fwd_me_nav: pd.Series, fwd_6040_me_nav: pd.Series, backtest_mdd: float,
        rolling_pnls: list[float], rolling_closed: int, cfg: dict) -> dict:
    """前瞻期間的降級／移除（登記 forward.e10；跌幅那條照修訂 2 的 backtest_mdd、dd_rule）。
    fwd_daily_nav：前瞻開始（現金）以來 U1 美元淨值，每個交易日收盤一點（跌幅那條用）；
    fwd_me_nav、fwd_6040_me_nav：同一起點的月底淨值（落後 60/40 那條用）；fwd_me_nav 必須是 fwd_daily_nav 在月底的值。
    backtest_mdd：登記 forward.e10.backtest_mdd＝凍結的 evaluation.D10.s_u1.u1.mdd_deepest（負數、未四捨五入），
    用 backtest_mdd_from(results) 取。跌幅 < dd_mult × backtest_mdd（嚴格更深）才觸發，相等不觸發。"""
    if not (backtest_mdd < 0):
        raise ValueError(f"backtest_mdd 必須是負數（最大跌幅），拿到 {backtest_mdd}")
    if len(fwd_daily_nav) < len(fwd_me_nav) or fwd_daily_nav.index[0] != fwd_me_nav.index[0]:
        raise ValueError("跌幅要用前瞻開始以來每個交易日收盤的淨值（日淨值點數不夠或起點跟月底淨值不同）")
    miss = [d for d in fwd_me_nav.index if d not in fwd_daily_nav.index]
    if miss or not np.allclose(fwd_daily_nav.loc[list(fwd_me_nav.index)].to_numpy(float),
                               fwd_me_nav.to_numpy(float), rtol=1e-12, atol=0):
        raise ValueError("月底淨值跟日淨值在月底那天對不上")
    v = fwd_daily_nav.to_numpy(float)
    dd = float(np.min(v / np.maximum.accumulate(v) - 1))
    lim = cfg["dd_mult"] * backtest_mdd
    out = {"dd": dd, "dd_freq": "daily_close", "backtest_mdd": float(backtest_mdd), "dd_limit": lim,
           "dd_trigger": bool(dd < lim)}
    if rolling_closed < cfg["rolling_pf_min_trades"]:
        out["pf"] = {"judged": False, "closed": rolling_closed, "pf": pf_value(rolling_pnls)}
        out["pf_trigger"] = False
    else:
        pf = pf_value(rolling_pnls)
        out["pf"] = {"judged": True, "closed": rolling_closed, "pf": pf}
        out["pf_trigger"] = pf is not None and pf < cfg["rolling_pf_min"]
    gap = (fwd_me_nav / fwd_me_nav.iloc[0]) - (fwd_6040_me_nav / fwd_6040_me_nav.iloc[0])
    run = best = 0
    for g in gap.iloc[1:]:
        run = run + 1 if g < -cfg["lag_pp"] else 0
        best = max(best, run)
    out["lag_months"] = best
    out["lag_trigger"] = best >= cfg["lag_months"]
    out["remove"] = out["dd_trigger"] or out["pf_trigger"] or out["lag_trigger"]
    return out


def backtest_mdd_from(results: dict) -> float:
    """登記 forward.e10.backtest_mdd（修訂 2）：取凍結的 results 裡 evaluation.D10.s_u1.u1.mdd_deepest（和 S_U1 同一個數）。"""
    x = results["evaluation"]["D10"]["s_u1"]["u1"]["mdd_deepest"]
    return float(x)


# ================================================================ 證據量（只報告）

EULER = 0.5772156649015329


def deflated_sharpe(sr: float, n_obs: int, skew: float, kurt: float, n_trials: int, sr_var: float) -> dict:
    """Bailey & López de Prado (2014)。sr、sr_var 都是每期（非年化）；kurt 是一般峰態（常態＝3）。"""
    nd = NormalDist()
    sr0 = math.sqrt(sr_var) * ((1 - EULER) * nd.inv_cdf(1 - 1 / n_trials)
                               + EULER * nd.inv_cdf(1 - 1 / (n_trials * math.e)))
    den = math.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr ** 2)
    z = (sr - sr0) * math.sqrt(n_obs - 1) / den
    return {"sr0": sr0, "z": z, "dsr": nd.cdf(z), "n_trials": n_trials}


def block_bootstrap_ci(x: np.ndarray, block: int, n: int, seed: int, level: float = 0.90) -> dict:
    """月超額報酬平均的循環區塊拔靴信賴區間（只報告）。"""
    x = np.asarray(x, float)
    m = len(x)
    rng = np.random.default_rng(seed)
    k = int(math.ceil(m / block))
    stats = np.empty(n)
    for j in range(n):
        starts = rng.integers(0, m, size=k)
        ix = (starts[:, None] + np.arange(block)[None, :]).ravel()[:m] % m
        stats[j] = x[ix].mean()
    lo, hi = np.percentile(stats, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return {"mean": float(x.mean()), "lo": float(lo), "hi": float(hi), "n": n, "block": block, "seed": seed}


# ================================================================ D10 的 S_U1（登記修訂 1，只報告）

def block_indices(n: int, L: int, rng: np.random.Generator) -> np.ndarray:
    """循環式移動區塊拔靴（照 r4_risk）：起點均勻抽 0…n−1，每塊 L 天，超過尾端接回頭，接到 n 天為止。"""
    nb = -(-n // L)
    starts = rng.integers(0, n, size=nb)
    return ((starts[:, None] + np.arange(L)[None, :]) % n).ravel()[:n]


def bootstrap_paths(n: int, L: int, paths: int, seed_base: int) -> list[np.ndarray]:
    """照 r4_risk：rng＝default_rng(seed_base + L)，每條路徑依序抽一組起點；同一組給所有序列共用。"""
    rng = np.random.default_rng(seed_base + L)
    return [block_indices(n, L, rng) for _ in range(paths)]


def order_stat(sorted_vals: np.ndarray, q: float) -> float:
    """第 round(n·q) 名（1 起算），照 r4_risk。"""
    n = len(sorted_vals)
    r = min(max(round(n * q), 1), n)
    return float(sorted_vals[r - 1])


def path_drop(r: np.ndarray) -> float:
    """日報酬 r 接成淨值（起點 1 也算），回傳最大跌幅（正數，0.3＝少 30%）。"""
    v = np.concatenate(([1.0], np.cumprod(1.0 + np.asarray(r, float))))
    return float(-np.min(v / np.maximum.accumulate(v) - 1))


def bootstrap_drop(r: np.ndarray, idxs: list[np.ndarray], q: float) -> dict:
    """每條路徑照 idxs 重排日報酬算最大跌幅；回傳 P50、Pq（第 round(n·q) 名）和路徑數。"""
    r = np.asarray(r, float)
    if any(len(ix) != len(r) for ix in idxs):
        raise ValueError("拔靴起點序列的天數跟日報酬天數不同")
    a = np.sort(np.array([path_drop(r[ix]) for ix in idxs]))
    return {"n_paths": len(a), "n_days": len(r), "P50": order_stat(a, 0.5), "Pq": order_stat(a, q), "q": q}


# 登記 thresholds.D10.s_u1.mdd_deepest（修訂 2 起四段）：樣本內、樣本外·一路跑切、樣本外·新資金、一路跑全期
MDD_SEGMENTS = ("is", "oos_cut", "oos_fresh", "full")


def deepest_mdd(mdds: dict) -> float:
    """四段（MDD_SEGMENTS）最大跌幅（負數）取最深的。"""
    return float(min(mdds.values()))


def stress_drop(deepest: float, p_boot: float, mult: float) -> float:
    """壓力跌幅（正數）＝max(mult × |最深最大跌幅|, 拔靴 P95)。"""
    return float(max(mult * abs(deepest), p_boot))


def _boot_cfg(reg: dict) -> dict:
    """登記 thresholds.D10.s_u1.bootstrap：L、paths 是數字；種子是 r4_risk 的寫法 default_rng(基數 + L)。"""
    b = reg["thresholds"]["D10"]["s_u1"]["bootstrap"]
    mt = re.search(r"default_rng\((\d+) \+ (\d+)\)", b["seed"])
    if not mt or int(mt.group(2)) != int(b["L"]):
        raise rd.DataAbort(f"登記的拔靴種子寫法看不懂：{b['seed']}")
    return {"L": int(b["L"]), "paths": int(b["paths"]), "seed_base": int(mt.group(1)), "q": 0.95}


def d10_s_u1_report(reg: dict, curves: dict, mdds: dict, end: str) -> dict:
    """D10 的 S_U1（只報告）。curves：{"u1", "spy", "qqq"} 各自從第一個訊號日一路跑的美元日淨值（同一組日期）；
    mdds：同樣三個鍵，各 {"is", "oos_cut", "oos_fresh", "full"}（MDD_SEGMENTS）的最大跌幅（負數）。"""
    for k, d in mdds.items():
        if set(d) != set(MDD_SEGMENTS):
            raise ValueError(f"{k} 的最大跌幅段落是 {sorted(d)}，登記是 {list(MDD_SEGMENTS)}")
    cfg = _boot_cfg(reg)
    mult = float(reg["thresholds"]["D10"]["s_u1"]["stress_mult"])
    idx0 = curves["u1"].index
    for k, c in curves.items():
        if not c.index.equals(idx0):
            raise ValueError(f"{k} 的日淨值日期跟 U1 不同，拔靴不能共用起點")
    n = len(idx0) - 1
    idxs = bootstrap_paths(n, cfg["L"], cfg["paths"], cfg["seed_base"])
    out: dict = {"data_through": end, "stress_mult": mult, "currency": "USD",
                 "bootstrap": {"L": cfg["L"], "paths": cfg["paths"],
                               "seed": f"default_rng({cfg['seed_base']} + {cfg['L']})", "n_days": n,
                               "shared_starts": True}}
    for k, c in curves.items():
        v = c.to_numpy(float)
        b = bootstrap_drop(v[1:] / v[:-1] - 1, idxs, cfg["q"])
        dp = deepest_mdd(mdds[k])
        out[k] = {"mdd": dict(mdds[k]), "mdd_deepest": dp, "boot_p50_drop": b["P50"], "boot_p95_drop": b["Pq"],
                  "stress_drop": stress_drop(dp, b["Pq"], mult)}
    floor_from = "spy" if out["spy"]["stress_drop"] >= out["qqq"]["stress_drop"] else "qqq"
    floor = out[floor_from]["stress_drop"]
    parts = {"mdd": mult * abs(out["u1"]["mdd_deepest"]), "bootstrap": out["u1"]["boot_p95_drop"], "floor": floor}
    s = max(parts.values())
    out.update(floor_drop=floor, floor_from=floor_from.upper(), S_U1=s,
               binding=[k for k, x in parts.items() if x == s],
               note="只報告：D10 只在談真錢（E9）時判；數字照 adv3 2.1 凍結（未四捨五入＋資料截止日＋價格檔 sha256）")
    return out


# ================================================================ 帳戶層級（1.3）

def _asof(s: pd.Series, d: str, strict: bool) -> float:
    idx = s.index.to_numpy()
    i = int(np.searchsorted(idx, d, side="left" if strict else "right")) - 1
    return float(s.iloc[i]) if i >= 0 else float("nan")


def account_level(tw_days: list[str], parts: dict, weights: dict, fx: pd.Series, start: str, end: str,
                  fx_cost: float, tw_buy: float, tw_sell: float, capital: float = 1_000_000,
                  log: list | None = None) -> pd.Series:
    """帳戶台幣日淨值。parts：名稱 → (幣別 "TWD"/"USD", 淨值 Series)。
    台股份用台股 t 收盤；美元份用 US 日期 < t 的最新收盤；匯率用日期 < t 的最新 DEXTAUS（不用 t 當天）。
    每年 1 月第一個台股交易日 t 再平衡：決策只用 t−1 台股收盤、US < t、FX < t（就是 t 那天的帳戶價），
    調回配置；跨幣別轉移扣 fx_cost；台股腿買賣各扣 tw_buy／tw_sell。期初換匯、期末換回各扣 fx_cost。"""
    days = [d for d in tw_days if start <= d <= end]

    def price(name: str, d: str, strict_us: bool = True) -> float:
        cur, s = parts[name]
        if cur == "TWD":
            return _asof(s, d, strict=False)
        return _asof(s, d, strict=True) * _asof(fx, d, strict=True)

    names = [k for k, w in weights.items() if w > 0]
    units = {}
    d0 = days[0]
    for k in names:
        amt = capital * weights[k]
        if parts[k][0] == "USD":
            amt *= 1 - fx_cost
        units[k] = amt / price(k, d0)
    out = {}
    last_year = d0[:4]
    for d in days:
        if d[:4] != last_year and d != d0:
            last_year = d[:4]
            vals = {k: units[k] * _prev_value(parts[k], fx, d, tw_days) for k in names}
            tot = sum(vals.values())
            for k in names:
                tgt = tot * weights[k]
                dlt = tgt - vals[k]
                cur = parts[k][0]
                if dlt > 0:
                    cost = dlt * (fx_cost if cur == "USD" else tw_buy)
                else:
                    cost = -dlt * (fx_cost if cur == "USD" else tw_sell)
                vals[k] = tgt - cost
            for k in names:
                units[k] = vals[k] / _prev_value(parts[k], fx, d, tw_days)
            if log is not None:
                log.append({"date": d, "units": dict(units), "decision_total": tot})
        out[d] = sum(units[k] * price(k, d) for k in names)
    s = pd.Series(out, dtype=float)
    usd_share = sum(units[k] * price(k, days[-1]) for k in names if parts[k][0] == "USD")
    s.iloc[-1] -= usd_share * fx_cost  # 期末美元換回台幣
    return s


def _prev_value(part: tuple, fx: pd.Series, d: str, tw_days: list[str]) -> float:
    """再平衡決策用的價：台股 t−1 收盤；美元 US 日期 < t、FX 日期 < t。"""
    cur, s = part
    if cur == "TWD":
        i = tw_days.index(d)
        return _asof(s, tw_days[i - 1], strict=False)
    return _asof(s, d, strict=True) * _asof(fx, d, strict=True)


# ================================================================ 輸出字樣

def check_words(obj, forbidden: list[str]) -> list[str]:
    """遞迴找輸出裡所有字串（含鍵）有沒有禁用字。回傳找到的路徑。"""
    hits = []

    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(k, path + "/<key>")
                walk(v, f"{path}/{k}")
        elif isinstance(x, (list, tuple)):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")
        elif isinstance(x, str):
            for w in forbidden:
                if w in x:
                    hits.append(f"{path}: {w}")
    walk(obj, "")
    return hits


def json_safe(x):
    if isinstance(x, dict):
        return {str(k): json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    if isinstance(x, (np.floating, float)):
        f = float(x)
        if math.isinf(f):
            return "+inf" if f > 0 else "-inf"
        return None if math.isnan(f) else f
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    return x


# ================================================================ 整體流程

def decisive_per_trade_fx(reg: dict) -> bool:
    """判定用哪一版（1.1、v5）：使用者答「台幣扣款」→「每筆換匯」版；其他（美元交割、不確定、還沒開、沒答）→ 外幣交割。"""
    return reg["user_answers"]["account_type"].get("answer") == "twd_debit"


def capital_usd(reg: dict, fx: pd.Series, signal_date: str, twd: float | None = None, level: str = "base") -> float:
    twd = reg["capital"]["twd"] if twd is None else twd
    rate = _asof(fx, signal_date, strict=False)
    return twd / rate * (1 - reg["costs"][level]["fx"])


def run_all(reg: dict, px: dict[str, pd.DataFrame], fx: pd.Series, rf_y: pd.Series,
            tw_parts: dict | None = None, tw_days: list[str] | None = None, answer_path: str | Path = ANSWER_PATH,
            light: bool = False) -> dict:
    """主版本＋只報告的版本，回傳 {"main": MainMetrics, "report": ReportOnly, "evaluation": ...}。
    light＝True 只算判定要的（測試用）。"""
    u = reg["universe"]
    mkt = Market(px)
    per = reg["periods"]
    end = mkt.last_full_month_end()
    sig0 = reg["rule"]["first_signal_date"]
    cap = capital_usd(reg, fx, sig0)
    ptfx = decisive_per_trade_fx(reg)
    base_c, stress_c = costs_from(reg, "base", ptfx), costs_from(reg, "stress", ptfx)
    exe = exec_from(reg)
    order = u["rank_tie_order"]

    def rot(L, N, risk=None, ordr=None):
        return RotationSpec(L, N, risk or u["risk_assets"], ordr or order, u["parking_asset"])

    b = reg["benchmarks"]
    bench_specs = {"6040": WeightsSpec(b["sixty_forty"]["weights"], b["sixty_forty"]["band_pp"]),
                   "ew4": WeightsSpec(b["ew4"]["weights"], b["ew4"]["band_pp"]),
                   "shy": WeightsSpec({"SHY": 1.0}, rebalance=False), "spy": WeightsSpec({"SPY": 1.0}, rebalance=False)}

    def run_set(costs, ex=exe, signal=sig0, capital=cap, specs=None):
        return {k: simulate(mkt, s, costs, ex, capital, signal, end) for k, s in (specs or bench_specs).items()}

    L_main, N_main = reg["grid"]["main"]
    grid_runs = {f"{L},{N}": simulate(mkt, rot(L, N), base_c, exe, cap, sig0, end)
                 for L in reg["grid"]["L_months"] for N in reg["grid"]["N"]}
    main_key = f"{L_main},{N_main}"
    main_run = grid_runs[main_key]
    bench = run_set(base_c)
    is0, is1 = per["in_sample"]
    halves = per["halves"]

    def mset(runs: dict, costs, start, stop, trades_for=("strategy",)):
        return {k: metrics(r, mkt, rf_y, costs, start, stop, with_trades=k in trades_for) for k, r in runs.items()}

    is_ = mset({"strategy": main_run, **bench}, base_c, is0, is1)
    hv = [mset({"strategy": main_run, **bench}, base_c, a, z) for a, z in halves]
    stress_runs = run_set(stress_c, specs={k: bench_specs[k] for k in ("6040", "ew4")})
    stress_main = simulate(mkt, rot(L_main, N_main), stress_c, exe, cap, sig0, end)
    stress_is = mset({"strategy": stress_main, **stress_runs}, stress_c, is0, is1)
    oos_start = per["oos_cut"]["start"]
    sig_f = per["oos_fresh"]["signal"]
    cap_f = capital_usd(reg, fx, sig_f)
    fresh_main = simulate(mkt, rot(L_main, N_main), base_c, exe, cap_f, sig_f, end)
    fresh_6040 = simulate(mkt, bench_specs["6040"], base_c, exe, cap_f, sig_f, end)
    oos = {"fresh": mset({"strategy": fresh_main, "6040": fresh_6040}, base_c, oos_start, end),
           "cut": mset({"strategy": main_run, "6040": bench["6040"]}, base_c, oos_start, end)}
    grid = {k: {"is": metrics(r, mkt, rf_y, base_c, is0, is1),
                "halves": [metrics(r, mkt, rf_y, base_c, a, z) for a, z in halves]} for k, r in grid_runs.items()}
    # D9(a)：QQQ 200（照 us_backtest 原定義）
    q = b["qqq_200"]
    qqq_close = pd.Series(mkt.c["QQQ"], index=mkt.cal)
    q_exp = band_trend(qqq_close.dropna(), 200, 0.01)
    cash_share = 0.7
    qsim = exposure_sim(mkt, "QQQ", q_exp, rf_y, sig0, end, cap, q["cost_per_side"], q["dividend_withholding"],
                        cash_share, pf_end=is1)
    q_is = curve_metrics(seg_curve(qsim["curve"], mkt, is0, is1)[0], rf_y)
    q_is["pf"] = pf_value(qsim["pnls"])
    q_h = [curve_metrics(seg_curve(qsim["curve"], mkt, a, z)[0], rf_y) for a, z in halves]
    corr = monthly_excess_corr(main_run.curve, qsim["curve"], bench["spy"].curve, mkt, is0, is1)
    # 帳戶層級
    account = {}
    if tw_parts is not None and tw_days is not None:
        account = account_set(reg, main_run, qsim, tw_parts, tw_days, fx, rf_y)
    # 答案檔：登記修訂 1 之後只是原話紀錄，不再當 D10 輸入；第一筆雜湊檢查保留（被改 → 中止）
    _, d10_info = d10_limit(answer_path)
    d10_info["role"] = "使用者原話紀錄，登記修訂 1 之後不再當 D10 輸入"
    # D10 的 S_U1（只報告）：U1、SPY、QQQ 各自一路跑（樣本內、樣本外切段、全期）＋樣本外新資金
    hold = {t: WeightsSpec({t: 1.0}, rebalance=False) for t in ("SPY", "QQQ")}
    one = {"u1": main_run, "spy": bench["spy"], "qqq": simulate(mkt, hold["QQQ"], base_c, exe, cap, sig0, end)}
    fresh = {"u1": fresh_main, **{t.lower(): simulate(mkt, sp, base_c, exe, cap_f, sig_f, end) for t, sp in hold.items()}}
    mdds = {k: {"is": metrics(r, mkt, rf_y, base_c, is0, is1, with_trades=False)["mdd"],
                "oos_cut": metrics(r, mkt, rf_y, base_c, oos_start, end, with_trades=False)["mdd"],
                "oos_fresh": metrics(fresh[k], mkt, rf_y, base_c, oos_start, end, with_trades=False)["mdd"],
                "full": full_mdd(r.curve, end)}
            for k, r in one.items()}
    s_u1 = d10_s_u1_report(reg, {k: r.curve for k, r in one.items()}, mdds, end)
    main = MainMetrics(is_=is_, halves=hv, stress_is=stress_is, oos=oos, grid=grid,
                       d9a={"corr": corr, "qqq200_is": q_is, "qqq200_halves": q_h},
                       account=account.get("gate", {}), d10_s_u1=s_u1)
    ev = evaluate(main, thresholds_from(reg))
    fw = reg["forward"]
    wcfg = fw["windows"]
    w_main = rolling_windows(main_run.month_end_nav, wcfg["start_first"], wcfg["start_last"], fw["experiment_months"])
    w_6040 = rolling_windows(bench["6040"].month_end_nav, wcfg["start_first"], wcfg["start_last"],
                             fw["experiment_months"])
    w_diff = [a_ - b_ for a_, b_ in zip(w_main, w_6040)]
    pc = fw["percentile"]
    forward_ref = {"n_windows": len(w_main), "expected": wcfg["count"],
                   "p_main": float(np.percentile(w_main, pc["q"], method=pc["method"])),
                   "p_diff": float(np.percentile(w_diff, pc["q"], method=pc["method"])),
                   "backtest_mdd": backtest_mdd_from({"evaluation": ev}),
                   "backtest_mdd_source": "evaluation.D10.s_u1.u1.mdd_deepest（登記 forward.e10.backtest_mdd，修訂 2）",
                   "dd_mult": fw["e10"]["dd_mult"], "dd_freq": "daily_close"}
    if len(w_main) != wcfg["count"]:
        raise rd.DataAbort(f"樣本內滾動窗 {len(w_main)} 個，登記是 {wcfg['count']} 個")
    out = {"main": main, "evaluation": ev, "d10": d10_info, "main_run": main_run, "market": mkt,
           "bench": bench, "qqq200": qsim, "forward_reference": forward_ref}
    if light:
        return out
    out["report"] = ReportOnly(report_only(reg, mkt, px, fx, rf_y, main_run, bench, grid_runs, cap, end, account,
                                           qsim, base_c, exe))
    if account:
        out["report"].data["account_mdd_report_only"] = account_mdd_report(account)
    return out


def account_mdd_report(account: dict) -> dict:
    """帳戶層級（加入 U1 後、評估假設配置）樣本內、樣本外（2022–）最大跌幅和較深者。只報告，不進 D10（登記修訂 1）。"""
    is_mdd = account["gate"]["after"]["mdd"]
    oos_mdd = account["oos"]["after"]["mdd"]
    return {"is_mdd": is_mdd, "oos_mdd": oos_mdd, "worst_mdd": min(is_mdd, oos_mdd),
            "note": "帳戶層級跌幅只報告；登記修訂 1 之後 D10 用 U1 單獨的跌幅（見 evaluation.D10.s_u1）"}


def monthly_excess_corr(a: pd.Series, b: pd.Series, spy: pd.Series, mkt: Market, start: str, end: str) -> float:
    me = [d for d in mkt.me if d in a.index and d in b.index and d in spy.index]
    ra = pd.Series(a.loc[me]).pct_change() - pd.Series(spy.loc[me]).pct_change()
    rb = pd.Series(b.loc[me]).pct_change() - pd.Series(spy.loc[me]).pct_change()
    m = (ra.index > start) & (ra.index <= end)
    x, y = ra[m].dropna(), rb[m].dropna()
    if len(x) < 3 or x.std() == 0 or y.std() == 0:
        return float("nan")
    return float(np.corrcoef(x, y.reindex(x.index))[0, 1])


def account_set(reg: dict, main_run: SimResult, qsim: dict, tw_parts: dict, tw_days: list[str], fx: pd.Series,
                rf_y: pd.Series) -> dict:
    al = reg["account_level"]
    a = al["assumed_allocation"]
    us_live = al["assumed_us_live_share"]
    parts = {"etf_rule": ("TWD", tw_parts["etf_rule"]), "hold_0050": ("TWD", tw_parts["hold_0050"]),
             "u1": ("USD", main_run.curve), "qqq200": ("USD", qsim["curve"])}
    after = {"etf_rule": a["etf_rule"], "hold_0050": a["hold_0050"], "u1": a["u1"], "qqq200": us_live}
    rest = sum(v for k, v in after.items() if k != "u1")
    current = {k: (0.0 if k == "u1" else v / rest) for k, v in after.items()}
    s, e = reg["periods"]["account_level"]["in_sample"]
    fxc = reg["costs"]["base"]["fx"]
    curves = {name: account_level(tw_days, parts, w, fx, s, e, fxc, al["tw_leg_buy"], al["tw_leg_sell"])
              for name, w in (("after", after), ("current", current))}
    oos = {name: account_level(tw_days, parts, w, fx, reg["periods"]["account_level"]["oos_start"],
                               "9999-12-31", fxc, al["tw_leg_buy"], al["tw_leg_sell"])
           for name, w in (("after", after), ("current", current))}
    gate = {"after": curve_metrics(curves["after"], rf_y), "current": curve_metrics(curves["current"], rf_y),
            "is_assumption": bool(al["allocation_is_assumption"])}
    return {"curves": curves, "oos_curves": oos, "weights": {"after": after, "current": current}, "gate": gate,
            "tw_parts_monthly": {"etf_rule": tw_parts["etf_rule"], "hold_0050": tw_parts["hold_0050"]},
            "oos": {k: curve_metrics(v, rf_y) for k, v in oos.items()}}


def report_only(reg, mkt, px, fx, rf_y, main_run, bench, grid_runs, cap, end, account, qsim, base_c, exe) -> dict:
    """只報告的項目（不進判定）。"""
    u = reg["universe"]
    per = reg["periods"]
    is0, is1 = per["in_sample"]
    sig0 = reg["rule"]["first_signal_date"]
    L, N = reg["grid"]["main"]
    rot = RotationSpec(L, N, u["risk_assets"], u["rank_tie_order"], u["parking_asset"])
    out: dict = {}
    sens = {
        "same_day_cash": simulate(mkt, rot, base_c, exec_from(reg, wait_settlement=False), cap, sig0, end),
        "ideal": simulate(mkt, rot, base_c, exec_from(reg, wait_settlement=False, fill="open"), cap, sig0, end),
        "site_costs": simulate(mkt, rot, costs_from(reg, "site"), exe, cap, sig0, end),
        ("fx_settled" if decisive_per_trade_fx(reg) else "per_trade_fx"):
            simulate(mkt, rot, costs_from(reg, "base", per_trade_fx=not decisive_per_trade_fx(reg)), exe, cap, sig0, end),
        "small_account": simulate(mkt, rot, base_c, exe, capital_usd(reg, fx, sig0, reg["capital"]["small_account_twd"]),
                                  sig0, end),
    }
    ef = u["efa_variant"]
    sens["efa"] = simulate(mkt, RotationSpec(L, N, ef["risk_assets"], ef["rank_tie_order"], u["parking_asset"]),
                           base_c, exe, cap, sig0, end)
    out["sensitivities"] = {k: {"is": metrics(r, mkt, rf_y, base_c, is0, is1), "log": r.log} for k, r in sens.items()}
    out["grid_is"] = {k: metrics(r, mkt, rf_y, base_c, is0, is1) for k, r in grid_runs.items()}
    out["cost_log_main"] = main_run.log
    hold = list(main_run.holdings.values())
    out["spy_and_qqq_share"] = float(np.mean([("QQQ" in h and "SPY" in h) for h in hold])) if hold else 0.0
    # 證據量：區塊拔靴、打折 Sharpe
    bo = reg["report_only"]["bootstrap"]
    me = [d for d in mkt.me if is0 < d <= is1 or d == mkt.cal[mkt.first_on_or_after(is0) - 1]]
    rm = main_run.curve.reindex(me).pct_change().dropna()
    r6 = bench["6040"].curve.reindex(me).pct_change().dropna()
    out["bootstrap_monthly_excess_vs_6040"] = block_bootstrap_ci((rm - r6).to_numpy(), bo["block_months"], bo["n"],
                                                                 bo["seed"])
    trial_runs = dict(grid_runs, efa=sens["efa"])
    srs = {}
    for k, r in trial_runs.items():
        c, _, _ = seg_curve(r.curve, mkt, is0, is1)
        dates = list(c.index)
        x = c.to_numpy()[1:] / c.to_numpy()[:-1] - 1 - rf_daily(dates, rf_y)
        srs[k] = (float(x.mean() / x.std(ddof=1)), x)
    main_key = f"{L},{N}"
    sr, x = srs[main_key]
    sk = float(pd.Series(x).skew())
    ku = float(pd.Series(x).kurt()) + 3
    var = float(np.var([v[0] for v in srs.values()], ddof=1))
    out["deflated_sharpe"] = {str(n): deflated_sharpe(sr, len(x), sk, ku, n, var)
                              for n in reg["trials"]["deflated_sharpe_trials"]}
    # QQQ 200 對帳（只報告）、QLD 波動度版相關（只報告）
    out["qqq200_is"] = curve_metrics(seg_curve(qsim["curve"], mkt, is0, is1)[0], rf_y)
    out["qqq200_oos"] = curve_metrics(seg_curve(qsim["curve"], mkt, per["oos_cut"]["start"], end)[0], rf_y)
    out["qqq200_reconcile"] = reconcile_qqq200(qsim["curve"], mkt, rf_y, per["oos_cut"]["start"],
                                               reg["benchmarks"]["qqq_200"]["reconcile_pp"])
    if "QLD" in px:
        qqq_close = pd.Series(mkt.c["QQQ"], index=mkt.cal).dropna()
        first_qld = px["QLD"].index.min()
        qld_exp = vol_target(qqq_close, 2).where(qqq_close.index >= first_qld, 0.0)
        qb = reg["benchmarks"]["qqq_200"]
        qld = exposure_sim(mkt, "QLD", qld_exp, rf_y, sig0, end, cap, qb["cost_per_side"], qb["dividend_withholding"], 0.7)
        out["qld_vol_corr_is"] = monthly_excess_corr(main_run.curve, qld["curve"], bench["spy"].curve, mkt, is0, is1)
    else:
        out["qld_vol_corr_is"] = None
    # 分散角色（台幣）
    if account:
        out["diversification"] = diversification(main_run.curve, account, fx, reg)
    # 成交日資料品質
    tds = {}
    for r in [main_run] + list(bench.values()):
        for tr in r.trades:
            for i, _, _, k in tr.events:
                if k in ("buy", "sell"):
                    tds.setdefault(tr.ticker, set()).add(mkt.cal[i])
    oq = rd.open_quality(px, tds)
    out["open_quality"] = {t: {"n_days": len(v["days"]), "on_trade_dates": v["on_trade_dates"][:50],
                               "share": v["share_of_trade_dates"]} for t, v in oq.items()}
    thr_oq = reg["data"]["open_quality"]["threshold"]
    if any(v["share_of_trade_dates"] > thr_oq for v in oq.values()):
        cf = simulate(mkt, rot, base_c, exec_from(reg, fill="close"), cap, sig0, end)
        out["close_fill"] = metrics(cf, mkt, rf_y, base_c, is0, is1)
    else:
        out["close_fill"] = "沒觸發（成交日開盤價可疑比例都 ≤ 門檻）"
    vz = rd.volume_zero(px, tds)
    out["volume_zero"] = {t: {"n_days": len(v["days"]), "on_trade_dates": v["on_trade_dates"]} for t, v in vz.items()}
    out["proxy_long_history"] = "沒做：長歷史代理版（VUSTX、VFITX、GC=F）沒有實作，也沒有下載（規格 7.4 只報告、0 次試驗）"
    out["account_level_approximation"] = (
        "帳戶層級是近似：再平衡成交價用台股 t−1 收盤、美股 US 日期 < t 的收盤（決策價），不是規格 1.3 的台股 t 開盤、"
        "美股 3.3 限價；U1 份額用淨值縮放，不付美股手續費、不算整股。決策價都在 t 之前已知（不偷看）。"
        "D9(b) 現在不擋，變成門檻之前要補實作或改登記寫明；D10（登記修訂 1）不用帳戶層級跌幅")
    out["drawdown_events"] = {
        name: {f"{a}~{z}": _event(c.curve, a, z) for a, z in reg["report_only"]["drawdown_events"]}
        for name, c in (("main", main_run), ("6040", bench["6040"]), ("ew4", bench["ew4"]), ("spy", bench["spy"]))}
    return out


def reconcile_qqq200(curve: pd.Series, mkt: Market, rf_y: pd.Series, start: str, max_pp: float,
                     path: str | Path = ROOT / "results" / "us_backtest.json") -> dict:
    """跟網站 us_backtest.json 的 qqq_200ma 樣本外 CAGR 對帳（同期間：start～它的 data_through）。只報告，不擋。"""
    p = Path(path)
    if not p.exists():
        return {"done": False, "note": "沒有 results/us_backtest.json"}
    d = json.loads(p.read_text(encoding="utf-8"))
    s = next((x for x in d.get("strategies", []) if x.get("id") == "qqq_200ma"), None)
    if s is None or "cagr" not in s.get("out_of_sample", {}):
        return {"done": False, "note": "us_backtest.json 沒有 qqq_200ma 的樣本外 CAGR"}
    stop = min(d["data_through"], mkt.cal[-1])
    ours = curve_metrics(seg_curve(curve, mkt, start, stop)[0], rf_y)["cagr"]
    theirs = float(s["out_of_sample"]["cagr"])
    diff_pp = (ours - theirs) * 100
    return {"done": True, "period": [start, stop], "ours": ours, "site": theirs, "diff_pp": diff_pp,
            "flag": abs(diff_pp) > max_pp, "note": "只報告；差 > 門檻要列出原因（期間、成本、股利、現金利息口徑）"}


def to_twd(curve_usd: pd.Series, fx: pd.Series, tw_days: list[str]) -> pd.Series:
    """美元淨值換台幣，照帳戶層級時點：US 日期 < t 的收盤 × 日期 < t 的 DEXTAUS。"""
    return pd.Series({d: _asof(curve_usd, d, True) * _asof(fx, d, True) for d in tw_days}, dtype=float)


def diversification(u1_usd: pd.Series, account: dict, fx: pd.Series, reg: dict) -> dict:
    tw = account["curves"]["after"].index.tolist() + account["oos_curves"]["after"].index.tolist()
    tw = sorted(set(tw))
    u1 = to_twd(u1_usd, fx, tw)
    me = [tw[i] for i in range(len(tw) - 1) if tw[i + 1][:7] != tw[i][:7]]
    r_u1 = u1.reindex(me).pct_change().dropna()
    out = {}
    parts = account.get("tw_parts_monthly", {})
    for name, s in parts.items():
        r = s.reindex(me).pct_change().dropna()
        j = r_u1.index.intersection(r.index)
        out[f"corr_{name}"] = float(np.corrcoef(r_u1[j], r[j])[0, 1]) if len(j) > 2 else None
        if name == "hold_0050":
            worst = r[j].nsmallest(10)
            out["worst10_0050"] = [{"month": d[:7], "0050": float(v), "u1": float(r_u1[d])} for d, v in worst.items()]
    return out


def _event(curve: pd.Series, a: str, z: str) -> dict:
    s = curve[(curve.index >= a) & (curve.index <= z)]
    prev = curve[curve.index < a]
    if s.empty:
        return {"return": None, "mdd": None}
    base = float(prev.iloc[-1]) if len(prev) else float(s.iloc[0])
    full = curve[curve.index <= z]
    dd = float((s / full.cummax().loc[s.index] - 1).min())
    return {"return": float(s.iloc[-1] / base - 1), "mdd": dd}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="R4-U1 美股多資產 ETF 每月輪動（照事前登記）")
    ap.add_argument("--prices-csv")
    ap.add_argument("--fx-csv")
    ap.add_argument("--rf-csv")
    ap.add_argument("--out", default=str(RESULTS_PATH))
    ap.add_argument("--registration", default=str(REG_PATH))
    a = ap.parse_args(argv)
    reg, sha = load_registration(a.registration)
    try:
        check_frozen(sha, a.out)
    except Refuse as e:
        print(f"拒絕執行：{e}")
        return 3
    try:
        if not (a.prices_csv and a.fx_csv and a.rf_csv):
            meta = rd.download_all(reg, ROOT / "data" / "research")
            files = {k: v["path"] for k, v in meta["files"].items()}
        else:
            meta = None
            files = {"prices": a.prices_csv, "fx": a.fx_csv, "rf": a.rf_csv}
        result = run_from_files(reg, sha, files, meta)
    except (rd.DataAbort, ZeroDenominator) as e:
        print(f"中止：{e}")
        return 2
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(json_safe(result), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"寫好 {a.out}（判定只在輸出檔裡，不印在執行記錄）")
    return 0


def check_data(reg: dict, long_df: pd.DataFrame, px: dict[str, pd.DataFrame]) -> dict:
    """規格 2.2 的資料檢查。中止的直接 raise DataAbort；只報告的回傳。"""
    u = reg["universe"]
    core = list(dict.fromkeys(u["risk_assets"] + [u["parking_asset"]] + u["benchmark_only"]
                              + u["efa_variant"]["risk_assets"]))
    missing = [t for t in core if t not in px]
    if missing:
        raise rd.DataAbort(f"缺標的 {missing}")
    rd.check_duplicate_dividends(long_df)
    rd.check_calendar(px, core)
    report_only_cal = rd.check_calendar(px, [t for t in u["report_only"] if t in px], abort=False)
    core_px = {t: px[t] for t in core}
    rd.check_splits(core_px, reg["data"]["download_start"])
    rd.check_capital_gains(core_px)
    need = {t: "2004-11-30" for t in u["risk_assets"] + [u["parking_asset"]] + u["benchmark_only"]}
    need["EFA"] = "2005-01-31"
    late = {t: px[t].index.min() for t, d in need.items() if px[t].index.min() > d}
    if late:
        raise rd.DataAbort(f"資料起點太晚：{late}")
    dc = reg["data"]["dividend_checks"]
    tr_list = rd.check_tr_vs_adj(px, core, dc["tr_vs_adj_close_year_diff_pp"], dc["max_bad_years_per_ticker"])
    return {"tr_vs_adj_listed": tr_list, "report_only_calendar": report_only_cal,
            "first_dates": {t: df.index.min() for t, df in px.items()}}


def run_from_files(reg: dict, sha: str, files: dict, meta: dict | None) -> dict:
    long_df = pd.read_csv(files["prices"], dtype={"stock_id": str, "date": str})
    px = rd.prices_from_long(long_df)
    checks = check_data(reg, long_df, px)
    fx = rd.load_series(files["fx"], "usdtwd")
    rf_raw = pd.read_csv(files["rf"], dtype={"date": str}).set_index("date")
    cal = list(px["SPY"].index)
    d = reg["data"]["rf_fallback"]
    rf_y, rf_info = rd.build_rf(pd.to_numeric(rf_raw["dtb3"], errors="coerce"),
                                pd.to_numeric(rf_raw["irx"], errors="coerce"), cal,
                                d["unit_check_days"], d["unit_check_max_mean_abs_diff_pp"], d["max_gap_trading_days"])
    meta = meta if meta is not None else read_meta(files)
    yv = meta.get("yfinance_version")
    if yv != reg["data"]["yfinance_version"]:
        raise rd.DataAbort(f"下載紀錄的 yfinance 版本 {yv} 跟登記 {reg['data']['yfinance_version']} 不同")
    tw_parts, tw_days = tw_inputs()
    r = run_all(reg, px, fx, rf_y, tw_parts, tw_days)
    return assemble(reg, sha, r, files, meta, yv, rf_info, checks)


def assemble(reg: dict, sha: str, r: dict, files: dict, meta: dict | None, yv: str | None, rf_info: dict,
             checks: dict) -> dict:
    """結果 JSON（還沒 json_safe）；配置是評估假設時檢查禁用字。"""
    main: MainMetrics = r["main"]
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "registration": {"file": "config/r4_u1_registration.json", "sha256": sha},
        "data": {"files": {k: {"path": str(v), "sha256": rd.sha256_file(v)} for k, v in files.items()},
                 "meta": meta, "pandas_version": pd.__version__, "yfinance_version": yv, "forward_reference": r["forward_reference"],
                 "last_full_month_end": r["market"].last_full_month_end(), "rf": rf_info, **checks},
        "evaluation": r["evaluation"],
        "d10_answer": r["d10"],
        "d10_s_u1_freeze": {"data_through": r["evaluation"]["D10"]["s_u1"]["data_through"],
                            "prices_sha256": rd.sha256_file(files["prices"]), "registration_sha256": sha,
                            "e10_backtest_mdd": backtest_mdd_from(r)},
        "main_version": {"is": main.is_, "halves": main.halves, "stress_is": main.stress_is, "oos": main.oos,
                         "grid": main.grid, "d9a": main.d9a, "account": main.account},
        "report_only": r["report"].data,
        "allocation_label": "評估假設" if reg["account_level"]["allocation_is_assumption"] else "使用者回答",
        "decisive_version": "每筆換匯" if decisive_per_trade_fx(reg) else "外幣交割（主版本）",
    }
    if reg["account_level"]["allocation_is_assumption"]:
        hits = check_words(result, reg["account_level"]["forbidden_words_when_assumption"])
        if hits:
            raise rd.DataAbort(f"配置是評估假設，輸出不得出現禁用字：{hits[:10]}")
    return result


def read_meta(files: dict) -> dict:
    """下載時寫的 r4_u1_data_meta.json（跟價格檔同一個資料夾）：要有，而且三個檔的 sha256 要吻合。"""
    p = Path(files["prices"]).parent / "r4_u1_data_meta.json"
    if not p.exists():
        raise rd.DataAbort(f"找不到下載紀錄 {p}（要用 r4_u1_data 下載，記版本和 sha256）")
    meta = json.loads(p.read_text(encoding="utf-8"))
    bad = [k for k, v in files.items() if meta["files"].get(k, {}).get("sha256") != rd.sha256_file(v)]
    if bad:
        raise rd.DataAbort(f"資料檔 sha256 跟下載紀錄不同：{bad}")
    return meta


def tw_inputs() -> tuple[dict, list[str]]:
    """帳戶層級的台股兩份：ETF 規則（rule_id 要是登記的 43dd47e0）、0050，用 research/allocations.plan_curve。"""
    from twswing.analysis.etf import rule_id  # noqa: PLC0415
    from twswing.research import allocations  # noqa: PLC0415
    from twswing.research.backtest import load_market_only  # noqa: PLC0415
    from twswing.sim.portfolios import CONFIG_PATH  # noqa: PLC0415

    rid = rule_id(json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["etf_rule"])
    if rid != "43dd47e0":
        raise rd.DataAbort(f"ETF 規則 rule_id {rid} 不是登記的 43dd47e0")
    panel = load_market_only()
    rule = allocations.load_rule()
    parts = {}
    for name, key in (("etf_rule", "rule"), ("hold_0050", "0050")):
        c = allocations.plan_curve(panel, rule, [(1.0, key)], rebalance=False)
        c.index = [d.strftime("%Y-%m-%d") for d in c.index]
        parts[name] = c
    return parts, list(parts["etf_rule"].index)


if __name__ == "__main__":
    sys.exit(main())
