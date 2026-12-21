"""R4-U1 測試用的合成資料（不需網路）。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from twswing.research import r4_u1_calendar as ucal

DRIFT = {"SPY": 0.08, "QQQ": 0.11, "TLT": 0.03, "GLD": 0.06, "SHY": 0.015, "IEF": 0.03, "EFA": 0.05, "QLD": 0.15}
VOL = {"SPY": 0.18, "QQQ": 0.24, "TLT": 0.13, "GLD": 0.16, "SHY": 0.015, "IEF": 0.06, "EFA": 0.19, "QLD": 0.45}
MONTHLY_DIV = {"TLT": 0.0025, "SHY": 0.0012, "IEF": 0.002}
QUARTERLY_DIV = {"SPY": 0.004, "QQQ": 0.0015, "EFA": 0.006}


def make_px(start: str = "2004-01-02", end: str = "2023-03-31", seed: int = 7, tickers=None,
            first: dict | None = None) -> dict[str, pd.DataFrame]:
    tickers = tickers or ["SPY", "QQQ", "TLT", "GLD", "SHY", "IEF", "EFA", "QLD"]
    first = first or {"QLD": "2006-06-21"}
    cal = ucal.trading_days(start, end)
    rng = np.random.default_rng(seed)
    out = {}
    for t in tickers:
        dates = [d for d in cal if d >= first.get(t, start)]
        n = len(dates)
        mu, sd = DRIFT.get(t, 0.05) / 250, VOL.get(t, 0.15) / np.sqrt(250)
        r = rng.normal(mu, sd, n)
        close = 100 * np.cumprod(1 + r)
        gap = rng.normal(0, sd / 3, n)
        open_ = np.r_[close[0], close[:-1] * (1 + gap[1:])]
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, sd / 2, n)))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, sd / 2, n)))
        div = np.zeros(n)
        for k in range(1, n):
            new_month = dates[k][:7] != dates[k - 1][:7]
            if t in MONTHLY_DIV and new_month:
                div[k] = close[k - 1] * MONTHLY_DIV[t]
            if t in QUARTERLY_DIV and new_month and dates[k][5:7] in ("03", "06", "09", "12"):
                div[k] = close[k - 1] * QUARTERLY_DIV[t]
        # 除息日價格跌掉股利（收盤是除息後價）
        close = close - div
        open_ = np.minimum(open_, close * 1.02)
        high = np.maximum.reduce([high, open_, close])
        low = np.minimum.reduce([low, open_, close])
        g = np.ones(n)
        g[1:] = (close[1:] + div[1:]) / close[:-1]
        tr = np.cumprod(g)
        adj = close[-1] * tr / tr[-1]
        out[t] = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "adj_close": adj,
                               "volume": 1e6, "dividend": div, "split": 0.0, "capital_gain": 0.0},
                              index=pd.Index(dates, name="date"))
    return out


def to_long(px: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for t, df in px.items():
        d = df.reset_index()
        d.insert(0, "stock_id", t)
        rows.append(d)
    return pd.concat(rows, ignore_index=True)


def make_fx(cal: list[str], rate: float = 30.0) -> pd.Series:
    return pd.Series(rate, index=pd.Index(cal), dtype=float)


def make_rf(cal: list[str], y: float = 2.0) -> pd.Series:
    return pd.Series(y, index=pd.Index(cal), dtype=float)


def make_tw(start: str = "2015-01-05", end: str = "2023-03-31", seed: int = 11) -> dict[str, pd.Series]:
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, end)]
    rng = np.random.default_rng(seed)
    a = pd.Series(500_000 * np.cumprod(1 + rng.normal(0.0005, 0.012, len(days))), index=days)
    b = pd.Series(500_000 * np.cumprod(1 + rng.normal(0.0004, 0.010, len(days))), index=days)
    return {"etf_rule": a, "hold_0050": b}
