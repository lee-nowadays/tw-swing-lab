"""月營收選股 R1：每月換股一次，持有營收成長最快的幾檔。規則見 docs/SPEC.md「題目 2」。

時序：月營收法定在次月 10 日前公布，FinMind 以「公布月份的 1 日」記錄。每月 10 日之後的第一個交易日開盤換股，
只用公布月份 ≤ 當月的資料。換股時先賣掉跌出名單的股票，再用現金買進新進的，留下的不調整權重。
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

PUBLISH_DEADLINE_DAY = 10


def rebalance_days(dates: pd.Index) -> list[str]:
    """每月 10 日之後的第一個交易日。"""
    s = pd.Series(dates, index=dates)
    after = s[s.str[8:10].astype(int) > PUBLISH_DEADLINE_DAY]
    return after.groupby(after.str[:7]).first().tolist()


def growth_scores(revenue: pd.DataFrame, day: str, months: int) -> pd.Series:
    """day 當天已公布的資料中，最近 months 個月營收合計相對去年同期的成長率。

    最新一筆必須是當月公布的（還沒公布的公司不列入），而且最近 months 個月與去年同期都要有資料、去年同期為正。
    """
    publish = pd.Period(day[:7], "M")
    recent = [(publish - k).strftime("%Y-%m-01") for k in range(months)]
    last_year = [(publish - 12 - k).strftime("%Y-%m-01") for k in range(months)]
    wide = revenue[revenue["date"].isin(recent + last_year)].pivot_table(
        index="stock_id", columns="date", values="revenue", aggfunc="last")
    if wide.empty or not set(recent + last_year) <= set(wide.columns):
        return pd.Series(dtype=float)
    complete = wide[recent + last_year].notna().all(axis=1)
    now, before = wide.loc[complete, recent].sum(axis=1), wide.loc[complete, last_year].sum(axis=1)
    return (now[before > 0] / before[before > 0] - 1).sort_values(ascending=False)


def revenue_targets(p: Panel, revenue: pd.DataFrame, top_n: int, months: int, start: str, end: str) -> dict[str, list[str]]:
    """每個換股日要持有的股票：當天在標的池、有價格可交易，依營收成長率取前 top_n 名。"""
    targets = {}
    for day in rebalance_days(p.dates[(p.dates >= start) & (p.dates <= end)]):
        pool = p.in_universe.loc[day]
        scores = growth_scores(revenue, day, months)
        scores = scores[scores.index.isin(pool[pool].index)]
        targets[day] = scores.index[:top_n].tolist()
    return targets


def run_rebalance(
    p: Panel, targets: dict[str, list[str]], top_n: int, cfg: Config, start: str, end: str, strategy: str = "",
) -> BacktestResult:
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

    cash = cfg.account.initial_capital
    positions: dict[int, Position] = {}
    pending_sells: set[int] = set()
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
            pending_sells.discard(col)

        target = [col_of[s] for s in targets.get(date, []) if s in col_of]
        if date in targets:
            # 重新決定要賣的：上次賣不掉、這次又回到名單的就不賣了
            pending_sells = {c for c in positions if c not in target}
        for col in sorted(pending_sells):
            if tradable[i, col] and not down_locked[i, col]:
                close_position(col, O[i, col] * (1 - cost.slippage), date, "換股")
                pending_sells.discard(col)

        if date in targets:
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
         "pending_exit": "換股" if c in pending_sells else ""}
        for c, pos in positions.items()
    ], columns=OPEN_POSITION_COLUMNS)
    return BacktestResult(
        equity=pd.Series(equity_curve, index=index, name=strategy),
        trades=pd.DataFrame(trades, columns=TRADE_COLUMNS),
        positions=pd.Series(position_counts, index=index),
        open_positions=open_positions,
    )
