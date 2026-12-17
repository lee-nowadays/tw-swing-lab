"""逐日模擬：收盤後決定，隔天開盤成交；盤中跌破停損價就停損。

回測與每天更新的模擬組合用同一套程式：State 可以存成 JSON，隔天接著跑。
成本：手續費 0.1425% 打 6 折（最低 20 元）、證交稅（個股 0.3%、ETF 0.1%）、滑價 0.1%。
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Protocol

import numpy as np

from twswing.analysis.panel import ETF_IDS, Panel


@dataclass(frozen=True)
class Costs:
    commission_rate: float = 0.001425
    commission_discount: float = 0.6
    min_commission: float = 20
    stock_tax: float = 0.003
    etf_tax: float = 0.001
    slippage: float = 0.001

    def commission(self, value: float) -> float:
        return max(self.min_commission, value * self.commission_rate * self.commission_discount)

    def tax(self, sid: str, value: float) -> float:
        return value * (self.etf_tax if sid in ETF_IDS or sid.startswith("00") else self.stock_tax)


@dataclass
class Position:
    sid: str
    shares: int
    entry_price: float
    entry_date: str
    stop: float | None = None
    tag: str = ""  # 進場的型態或規則
    days: int = 0


@dataclass
class Order:
    sid: str
    side: str  # buy / sell
    value: float | None = None  # 買進金額；None = 用掉所有現金
    stop: float | None = None
    tag: str = ""
    reason: str = ""


@dataclass
class Trade:
    date: str
    sid: str
    side: str
    shares: int
    price: float
    reason: str
    pnl: float | None = None


@dataclass
class State:
    cash: float
    positions: dict[str, Position] = field(default_factory=dict)
    pending: list[Order] = field(default_factory=list)
    last_date: str | None = None
    equity: float = 0.0

    def to_dict(self) -> dict:
        return {
            "cash": self.cash,
            "positions": {k: asdict(v) for k, v in self.positions.items()},
            "pending": [asdict(o) for o in self.pending],
            "last_date": self.last_date,
            "equity": self.equity,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "State":
        return cls(
            cash=d["cash"],
            positions={k: Position(**v) for k, v in d.get("positions", {}).items()},
            pending=[Order(**o) for o in d.get("pending", [])],
            last_date=d.get("last_date"),
            equity=d.get("equity", d["cash"]),
        )


class Book:
    """寬表轉 numpy，逐日查詢用。"""

    def __init__(self, panel: Panel):
        self.panel = panel
        self.dates = [str(d) for d in panel.dates]
        self.index = {d: i for i, d in enumerate(self.dates)}
        cols = list(panel.close.columns)
        self.col = {c: j for j, c in enumerate(cols)}
        self.open = panel.open.reindex(columns=cols).to_numpy()
        self.high = panel.high.reindex(columns=cols).to_numpy()
        self.low = panel.low.reindex(columns=cols).to_numpy()
        self.close = panel.close.to_numpy()
        # 收盤價往前補，用於停牌時估值
        self.close_ffill = panel.close.ffill().to_numpy()

    def px(self, arr, i: int, sid: str) -> float:
        j = self.col.get(sid)
        return float("nan") if j is None else float(arr[i, j])


class Strategy(Protocol):
    def decide(self, i: int, book: Book, state: State) -> list[Order]: ...


class Engine:
    def __init__(self, book: Book, strategy: Strategy, costs: Costs = Costs()):
        self.book = book
        self.strategy = strategy
        self.costs = costs

    # ---------- 成交 ----------
    def _sell(self, i: int, state: State, pos: Position, price: float, reason: str, trades: list[Trade]) -> None:
        value = pos.shares * price
        fee = self.costs.commission(value) + self.costs.tax(pos.sid, value)
        state.cash += value - fee
        cost_basis = pos.shares * pos.entry_price
        trades.append(Trade(self.book.dates[i], pos.sid, "sell", pos.shares, price, reason, value - fee - cost_basis))
        del state.positions[pos.sid]

    def _execute_open(self, i: int, state: State, trades: list[Trade]) -> None:
        slip = self.costs.slippage
        keep: list[Order] = []
        for o in [o for o in state.pending if o.side == "sell"]:
            pos = state.positions.get(o.sid)
            if pos is None:
                continue
            op = self.book.px(self.book.open, i, o.sid)
            if math.isnan(op):
                keep.append(o)  # 停牌，下一個交易日再賣
                continue
            self._sell(i, state, pos, op * (1 - slip), o.reason, trades)
        for o in [o for o in state.pending if o.side == "buy"]:
            if o.sid in state.positions:
                continue
            op = self.book.px(self.book.open, i, o.sid)
            if math.isnan(op) or op <= 0:
                continue
            price = op * (1 + slip)
            budget = state.cash if o.value is None else min(o.value, state.cash)
            # 預留手續費
            shares = int(budget / (price * (1 + self.costs.commission_rate * self.costs.commission_discount)))
            if o.value is None:
                shares = int((budget - self.costs.min_commission) / (price * 1.001))
            if shares <= 0:
                continue
            value = shares * price
            fee = self.costs.commission(value)
            if value + fee > state.cash:
                shares -= 1
                value = shares * price
                fee = self.costs.commission(value)
                if shares <= 0:
                    continue
            state.cash -= value + fee
            # 停損價是用訊號日的價格算的；開盤跳空到停損價之下就不設（隔天收盤規則會處理）
            stop = o.stop if o.stop is not None and o.stop < price else None
            state.positions[o.sid] = Position(o.sid, shares, (value + fee) / shares, self.book.dates[i], stop, o.tag)
            trades.append(Trade(self.book.dates[i], o.sid, "buy", shares, price, o.reason))
        state.pending = keep

    def _check_stops(self, i: int, state: State, trades: list[Trade]) -> None:
        for pos in list(state.positions.values()):
            if pos.stop is None:
                continue
            low = self.book.px(self.book.low, i, pos.sid)
            if math.isnan(low) or low > pos.stop:
                continue
            op = self.book.px(self.book.open, i, pos.sid)
            price = min(op, pos.stop) if not math.isnan(op) else pos.stop
            self._sell(i, state, pos, price * (1 - self.costs.slippage), "停損", trades)

    def equity(self, i: int, state: State) -> float:
        total = state.cash
        for pos in state.positions.values():
            px = self.book.px(self.book.close_ffill, i, pos.sid)
            total += pos.shares * (px if not math.isnan(px) else pos.entry_price)
        return total

    def step(self, i: int, state: State, trades: list[Trade]) -> float:
        self._execute_open(i, state, trades)
        self._check_stops(i, state, trades)
        for pos in state.positions.values():
            pos.days += 1
        state.equity = self.equity(i, state)
        state.pending = state.pending + self.strategy.decide(i, self.book, state)
        state.last_date = self.book.dates[i]
        return state.equity

    def run(self, state: State, start: str | None = None, end: str | None = None) -> tuple[list[tuple[str, float]], list[Trade]]:
        """從 start 跑到 end（含），回傳 (每日淨值, 成交紀錄)。state 會被更新。"""
        dates = self.book.dates
        lo = 0 if start is None else int(np.searchsorted(dates, start))
        hi = len(dates) if end is None else int(np.searchsorted(dates, end, side="right"))
        if state.last_date is not None:
            lo = max(lo, int(np.searchsorted(dates, state.last_date, side="right")))
        curve, trades = [], []
        for i in range(lo, hi):
            curve.append((dates[i], self.step(i, state, trades)))
        return curve, trades
