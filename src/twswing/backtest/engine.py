"""逐日回測引擎，規則見 docs/SPEC.md「模擬交易規則」與「風控底線」。

時序：第 t 天開盤先執行前一晚決定的賣出，再執行買進；收盤後更新持倉、
判斷出場與新的進場訊號，留到第 t+1 天開盤執行。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from twswing.backtest.panel import Panel
from twswing.config import Config
from twswing.indicators import sma
from twswing.strategies import Signals

REGIME_CHANGE_DATE = "2015-06-01"  # 漲跌幅限制由 7% 放寬為 10%
TRADE_COLUMNS = [
    "strategy", "stock_id", "name", "entry_date", "exit_date", "entry_price", "exit_price",
    "shares", "pnl", "return", "holding_days", "exit_reason",
]
OPEN_POSITION_COLUMNS = [
    "stock_id", "name", "entry_date", "entry_price", "shares", "last_close",
    "unrealized_return", "holding_days", "pending_exit",
]


@dataclass
class Position:
    shares: int
    entry_price: float
    entry_date: str
    cost: float  # 含手續費的總成本
    held_days: int = 0


@dataclass
class BacktestResult:
    equity: pd.Series
    trades: pd.DataFrame
    positions: pd.Series  # 每日收盤持股檔數
    open_positions: pd.DataFrame = field(default_factory=pd.DataFrame)
    pending: dict = field(default_factory=dict)  # 最後一天收盤後決定、隔天開盤要執行的動作
    events: dict = field(default_factory=dict)   # 特殊規則觸發的次數，例如美股規則改變結果的次數


def limit_locked(p: Panel) -> tuple[pd.DataFrame, pd.DataFrame]:
    """一字線且漲跌幅達門檻，視為漲停／跌停鎖死。停牌後復牌，以停牌前最後收盤價為基準。"""
    change = p.close / p.close.ffill().shift(1) - 1
    threshold = pd.Series(np.where(p.dates < REGIME_CHANGE_DATE, 0.065, 0.095), index=p.dates)
    one_line = p.high == p.low
    return one_line & change.ge(threshold, axis=0), one_line & change.le(-threshold, axis=0)


def market_filter(p: Panel, ma_days: int) -> pd.Series:
    idx = p.index_close
    return (idx > sma(idx.to_frame(), ma_days).iloc[:, 0]).fillna(False)


def commission(amount: float, cfg: Config) -> float:
    return max(cfg.cost.min_commission, amount * cfg.cost.commission_rate * cfg.cost.commission_discount)


def run_backtest(
    p: Panel,
    signals: Signals,
    cfg: Config,
    start: str,
    end: str,
    strategy: str = "",
) -> BacktestResult:
    acct, cost, risk = cfg.account, cfg.cost, cfg.risk
    dates = p.dates
    stocks = p.stocks
    i0, i1 = dates.searchsorted(start), dates.searchsorted(end, side="right") - 1

    O = p.open.to_numpy()
    C = p.close.to_numpy()
    C_last = p.close.ffill().to_numpy()
    tradable = (p.volume.to_numpy() > 0) & ~np.isnan(O)
    up_locked, down_locked = (x.to_numpy() for x in limit_locked(p))
    entry = (signals.entry.reindex_like(p.close).fillna(False) & p.in_universe).to_numpy(dtype=bool)
    score = signals.score.reindex_like(p.close).to_numpy(dtype=float)
    exit_sig = None if signals.exit is None else signals.exit.reindex_like(p.close).fillna(False).to_numpy(dtype=bool)
    market_ok = market_filter(p, risk.market_ma_days).to_numpy()
    has_price = ~np.isnan(C)
    # 只依已公告的下市日結算；單純停牌的股票繼續持有，不能用「之後還有沒有價格」判斷
    delisted_on = [p.delisted_on.get(s) for s in stocks]

    position_weight = min(acct.risk_per_trade / risk.stop_loss_pct, acct.max_position_weight)
    cash = acct.initial_capital
    equity_prev = cash
    positions: dict[int, Position] = {}
    pending_sells: dict[int, str] = {}
    pending_buys: list[int] = []
    trades: list[dict] = []
    equity_curve, position_counts = [], []

    def close_position(col: int, price: float, date: str, reason: str) -> None:
        nonlocal cash
        pos = positions.pop(col)
        proceeds = pos.shares * price
        net = proceeds - commission(proceeds, cfg) - proceeds * cost.sell_tax_rate
        cash += net
        trades.append(
            {
                "strategy": strategy,
                "stock_id": stocks[col],
                "name": p.names.get(stocks[col], ""),
                "entry_date": pos.entry_date,
                "exit_date": date,
                "entry_price": pos.entry_price,
                "exit_price": price,
                "shares": pos.shares,
                "pnl": net - pos.cost,
                "return": net / pos.cost - 1,
                "holding_days": pos.held_days,
                "exit_reason": reason,
            }
        )

    for i in range(i0, i1 + 1):
        date = dates[i]

        # --- 開盤：賣出 ---
        for col, reason in list(pending_sells.items()):
            if tradable[i, col] and not down_locked[i, col]:
                close_position(col, O[i, col] * (1 - cost.slippage), date, reason)
                del pending_sells[col]
        for col in [c for c in positions if not has_price[i, c] and delisted_on[c] and date >= delisted_on[c]]:
            # 已下市：以最後收盤價結算
            close_position(col, C_last[i, col], date, "下市")
            pending_sells.pop(col, None)

        # --- 開盤：買進 ---
        for col in pending_buys:
            if len(positions) >= acct.max_positions:
                break
            if col in positions or not tradable[i, col] or up_locked[i, col]:
                continue
            price = O[i, col] * (1 + cost.slippage)
            budget = min(position_weight * equity_prev, cash)
            shares = math.floor(budget / (price * (1 + cost.commission_rate * cost.commission_discount)))
            if shares <= 0:
                continue
            amount = shares * price
            total = amount + commission(amount, cfg)
            if total > cash:
                continue
            cash -= total
            positions[col] = Position(shares, price, date, total)
        pending_buys = []

        # --- 收盤：評價與出場判斷 ---
        for pos in positions.values():
            pos.held_days += 1
        equity = cash + sum(pos.shares * C_last[i, col] for col, pos in positions.items())

        for col, pos in positions.items():
            if col in pending_sells or not has_price[i, col]:
                continue
            if C[i, col] <= pos.entry_price * (1 - risk.stop_loss_pct):
                pending_sells[col] = "停損"
            elif exit_sig is not None and exit_sig[i, col]:
                pending_sells[col] = "策略出場"
            elif signals.use_time_stop and pos.held_days >= risk.max_holding_days:
                pending_sells[col] = "持有期滿"

        # --- 收盤：進場訊號 ---
        if market_ok[i] and i < i1:
            slots = acct.max_positions - (len(positions) - len(pending_sells))
            if slots > 0:
                cand = [c for c in np.flatnonzero(entry[i]) if c not in positions]
                cand.sort(key=lambda c: -score[i, c] if not np.isnan(score[i, c]) else math.inf)
                pending_buys = cand[:slots]

        equity_curve.append(equity)
        position_counts.append(len(positions))
        equity_prev = equity

    index = dates[i0 : i1 + 1]
    open_positions = pd.DataFrame(
        [
            {
                "stock_id": stocks[col],
                "name": p.names.get(stocks[col], ""),
                "entry_date": pos.entry_date,
                "entry_price": pos.entry_price,
                "shares": pos.shares,
                "last_close": C_last[i1, col],
                "unrealized_return": pos.shares * C_last[i1, col] / pos.cost - 1,
                "holding_days": pos.held_days,
                "pending_exit": pending_sells.get(col, ""),
            }
            for col, pos in positions.items()
        ],
        columns=OPEN_POSITION_COLUMNS,
    )
    return BacktestResult(
        equity=pd.Series(equity_curve, index=index, name=strategy),
        trades=pd.DataFrame(trades, columns=TRADE_COLUMNS),
        positions=pd.Series(position_counts, index=index),
        open_positions=open_positions,
    )
