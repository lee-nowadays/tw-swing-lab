"""標的池：每月第一個交易日，依「前一交易日為止」的 20 日平均成交值取前 N 名。"""

from __future__ import annotations

import re

import pandas as pd

COMMON_STOCK_ID = re.compile(r"[1-9]\d{3}")
EXCLUDED_INDUSTRIES = {"存託憑證", "創新板股票", "創新版股票", "ETF", "ETN", "Index", "受益證券"}


def is_common_stock(stock_id: str, industry: str | None, name: str | None = None) -> bool:
    # 創新板股票名稱帶「-創」，但 FinMind 的產業別不一定標成創新板
    innovation_board = isinstance(name, str) and name.endswith("-創")
    # 91 開頭是存託憑證。剛上市和已下市的股票產業別常常是空的，只看產業別擋不到
    receipt = stock_id.startswith("91")
    return (bool(COMMON_STOCK_ID.fullmatch(stock_id)) and industry not in EXCLUDED_INDUSTRIES
            and not innovation_board and not receipt)


def month_starts(trading_days: pd.Series) -> pd.Series:
    days = pd.Series(sorted(trading_days))
    months = days.str[:7]
    return days[months != months.shift()].reset_index(drop=True)


def monthly_universe(
    prices: pd.DataFrame,
    trading_days: pd.Series,
    top_n: int,
    lookback: int = 20,
    min_periods: int = 15,
) -> dict[str, list[str]]:
    """回傳 {每月第一個交易日: [stock_id, ...]}，依平均成交值由大到小排序。"""
    days = pd.Series(sorted(trading_days))
    turnover = (
        prices.pivot(index="date", columns="stock_id", values="turnover")
        .reindex(days)
        .astype(float)
    )
    avg = turnover.rolling(lookback, min_periods=min_periods).mean()
    # 只能用前一個交易日收盤後已知的資料
    avg_known = avg.shift(1)

    result: dict[str, list[str]] = {}
    for day in month_starts(days):
        if day not in avg_known.index:
            continue
        ranked = avg_known.loc[day].dropna().nlargest(top_n)
        if not ranked.empty:
            result[day] = ranked.index.tolist()
    return result
