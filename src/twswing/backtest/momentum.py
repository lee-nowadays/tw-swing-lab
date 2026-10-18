"""跟著趨勢的題材股：M1／M2 強勢股動能、M3 剛起漲強勢股、S1 產業輪動。規則見 docs/SPEC.md「題目 4」。

每月第一個交易日開盤換股，用前一個交易日的收盤計算過去 lookback 個交易日的漲幅（還原價），只在當月標的池內挑選。
"""

from __future__ import annotations

import pandas as pd

from twswing.backtest.panel import Panel
from twswing.indicators import sma

MIN_INDUSTRY_MEMBERS = 3
HIGH_WINDOW, HIGH_MIN_DAYS, NEAR_HIGH = 245, 120, 0.05  # M3：近一年高點（至少半年資料）的 5% 以內


def month_first_days(dates: pd.Index) -> list[str]:
    s = pd.Series(dates, index=dates)
    return s.groupby(s.str[:7]).first().tolist()


def past_returns(p: Panel, day: str, lookback: int) -> pd.Series:
    """day 開盤前看得到的漲幅：前一個交易日收盤相對再往前 lookback 個交易日，由大到小。"""
    i = p.dates.get_loc(day)
    if i - 1 - lookback < 0:
        return pd.Series(dtype=float)
    r = p.close.iloc[i - 1] / p.close.iloc[i - 1 - lookback] - 1
    pool = p.in_universe.iloc[i]
    return r[pool & r.notna()].sort_values(ascending=False)


def rebalance_window(p: Panel, start: str, end: str) -> list[str]:
    return month_first_days(p.dates[(p.dates >= start) & (p.dates <= end)])


def momentum_targets(p: Panel, top_n: int, lookback: int, start: str, end: str) -> dict[str, list[str]]:
    return {day: past_returns(p, day, lookback).index[:top_n].tolist() for day in rebalance_window(p, start, end)}


def breakout_targets(
    p: Panel, top_n: int, max_gain: float, lookback: int, start: str, end: str,
) -> dict[str, list[str]]:
    """M3：接近一年新高、但過去 lookback 日漲幅在 0～max_gain 之間的股票，取漲幅最大的 top_n 檔。"""
    high = p.close.rolling(HIGH_WINDOW, min_periods=HIGH_MIN_DAYS).max()
    targets = {}
    for day in rebalance_window(p, start, end):
        i = p.dates.get_loc(day)
        r = past_returns(p, day, lookback)
        near = p.close.iloc[i - 1] >= high.iloc[i - 1] * (1 - NEAR_HIGH)
        ok = r[(r >= 0) & (r <= max_gain) & near.reindex(r.index).fillna(False)]
        targets[day] = ok.index[:top_n].tolist()
    return targets


def industry_targets(
    p: Panel, industries: dict[str, str], n_industries: int, per_industry: int, lookback: int, start: str, end: str,
) -> dict[str, list[str]]:
    """以產業內漲幅中位數排名，取最強的 n_industries 個產業，各買產業內最強的 per_industry 檔。"""
    targets = {}
    for day in rebalance_window(p, start, end):
        r = past_returns(p, day, lookback)
        group = r.index.map(industries.get)
        frame = pd.DataFrame({"r": r.to_numpy(), "industry": group}, index=r.index).dropna(subset=["industry"])
        stats = frame.groupby("industry")["r"].agg(["median", "size"])
        best = stats[stats["size"] >= MIN_INDUSTRY_MEMBERS].sort_values("median", ascending=False).index[:n_industries]
        targets[day] = [sid for ind in best for sid in frame[frame["industry"] == ind]["r"].index[:per_industry]]
    return targets


def market_risk_off(p: Panel, ma_days: int = 60) -> pd.Series:
    """加權指數收盤跌破均線的日子（M2：隔日開盤全部賣出）。"""
    idx = p.index_close
    return (idx < sma(idx.to_frame(), ma_days).iloc[:, 0]).fillna(False)
