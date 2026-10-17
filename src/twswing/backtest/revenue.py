"""月營收選股 R1：每月換股一次，持有營收成長最快的幾檔。規則見 docs/SPEC.md「題目 2」。

時序：月營收法定在次月 10 日前公布，FinMind 以「公布月份的 1 日」記錄。每月 10 日之後的第一個交易日開盤換股，
只用公布月份 ≤ 當月的資料。換股時先賣掉跌出名單的股票，再用現金買進新進的，留下的不調整權重。
"""

from __future__ import annotations

import pandas as pd

from twswing.backtest.panel import Panel
from twswing.backtest.rebalance import run_rebalance  # noqa: F401（R1 的回測沿用共用引擎）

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
