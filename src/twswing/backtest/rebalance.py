"""每月換股的選股組合（R1、M1、M2、S1 共用）。

換股日開盤：先賣掉跌出名單的股票，再用現金買進新進名單的，每檔「總資產 ÷ 持股數」，留下的不調整權重。
跌停鎖死賣不掉的順延到下一個交易日；漲停鎖死或停牌買不到的名額留現金到下次換股；下市依下市日以最後收盤價結算。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from twswing.backtest.engine import (
    OPEN_POSITION_COLUMNS, TRADE_COLUMNS, BacktestResult, Position, commission, limit_locked,
)
from twswing.backtest.panel import Panel
from twswing.config import Config


def run_rebalance(
    p: Panel, targets: dict[str, list[str]], top_n: int, cfg: Config, start: str, end: str, strategy: str = "",
    risk_off: pd.Series | None = None,
) -> BacktestResult:
    """targets：換股日 → 要持有的股票。risk_off：收盤後為 True 的日子，隔日開盤全部賣出且不買進（M2 的大盤濾網）。"""
    cost = cfg.cost
    dates, stocks = p.dates, p.stocks
    col_of = {s: k for k, s in enumerate(stocks)}
    i0, i1 = dates.searchsorted(start), dates.searchsorted(end, side="right") - 1
    O, C = p.open.to_numpy(), p.close.to_numpy()
    C_last = p.close.ffill().to_numpy()
    tradable = (p.volume.to_numpy() > 0) & ~np.isnan(O)
    up_locked, down_locked = (x.to_numpy() for x in limit_locked(p))
    has_price = ~np.isnan(C)
    delisted_on = [p.delisted_on.get(s) for s in stocks]
    off = (risk_off.reindex(dates).fillna(False).to_numpy(dtype=bool) if risk_off is not None
           else np.zeros(len(dates), dtype=bool))

    cash = cfg.account.initial_capital
    positions: dict[int, Position] = {}
    pending_sells: dict[int, str] = {}  # 股票 → 賣出原因
    trades: list[dict] = []
    equity_curve, position_counts = [], []

    def close_position(col: int, price: float, date: str, reason: str) -> None:
        nonlocal cash
        pos = positions.pop(col)
        proceeds = pos.shares * price
        net = proceeds - commission(proceeds, cfg) - proceeds * cost.sell_tax_rate
        cash += net
        trades.append({
            "strategy": strategy, "stock_id": stocks[col], "name": p.names.get(stocks[col], ""),
            "entry_date": pos.entry_date, "exit_date": date, "entry_price": pos.entry_price, "exit_price": price,
            "shares": pos.shares, "pnl": net - pos.cost, "return": net / pos.cost - 1,
            "holding_days": pos.held_days, "exit_reason": reason,
        })

    for i in range(i0, i1 + 1):
        date = dates[i]
        # 已下市：以最後收盤價結算
        for col in [c for c in positions if not has_price[i, c] and delisted_on[c] and date >= delisted_on[c]]:
            close_position(col, C_last[i, col], date, "下市")
            pending_sells.pop(col, None)

        market_off = i > 0 and off[i - 1]
        target = [col_of[s] for s in targets.get(date, []) if s in col_of]
        if market_off:
            pending_sells = {c: "大盤濾網" for c in positions}
        elif date in targets:
            # 重新決定要賣的：上次賣不掉、這次又回到名單的就不賣了
            pending_sells = {c: "換股" for c in positions if c not in target}
        for col, reason in sorted(pending_sells.items()):
            if tradable[i, col] and not down_locked[i, col]:
                close_position(col, O[i, col] * (1 - cost.slippage), date, reason)
                del pending_sells[col]

        if date in targets and not market_off:
            # 每檔的目標金額以開盤前的總資產估算（前一天收盤價）
            prev = i - 1 if i > 0 else i
            equity_est = cash + sum(pos.shares * C_last[prev, c] for c, pos in positions.items()
                                    if not np.isnan(C_last[prev, c]))
            budget = equity_est / top_n
            for col in target:
                if col in positions or not tradable[i, col] or up_locked[i, col]:
                    continue  # 已持有、停牌或漲停鎖死：留現金到下次換股
                price = O[i, col] * (1 + cost.slippage)
                n = math.floor(min(budget, cash) / (price * (1 + cost.commission_rate * cost.commission_discount)))
                if n <= 0:
                    continue
                amount = n * price + commission(n * price, cfg)
                if amount > cash:
                    continue
                cash -= amount
                positions[col] = Position(shares=n, entry_price=price, entry_date=date, cost=amount)

        for pos in positions.values():
            pos.held_days += 1
        equity = cash + sum(pos.shares * C_last[i, c] for c, pos in positions.items() if not np.isnan(C_last[i, c]))
        equity_curve.append(equity)
        position_counts.append(len(positions))

    index = dates[i0 : i1 + 1]
    open_positions = pd.DataFrame([
        {"stock_id": stocks[c], "name": p.names.get(stocks[c], ""), "entry_date": pos.entry_date,
         "entry_price": pos.entry_price, "shares": pos.shares, "last_close": C_last[i1, c],
         "unrealized_return": pos.shares * C_last[i1, c] / pos.cost - 1, "holding_days": pos.held_days,
         "pending_exit": pending_sells.get(c, "")}
        for c, pos in positions.items()
    ], columns=OPEN_POSITION_COLUMNS)
    return BacktestResult(
        equity=pd.Series(equity_curve, index=index, name=strategy),
        trades=pd.DataFrame(trades, columns=TRADE_COLUMNS),
        positions=pd.Series(position_counts, index=index),
        open_positions=open_positions,
    )
