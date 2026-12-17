"""測試用的假個股資料：真實加權指數 + 隨機走勢的個股。"""

from __future__ import annotations

import numpy as np
import pandas as pd

MARKET_CSV = "data/market/prices.csv"


def market_prices(start: str | None = None) -> pd.DataFrame:
    p = pd.read_csv(MARKET_CSV, dtype={"stock_id": str})
    return p if start is None else p[p["date"] >= start]


def fake_stocks(dates, n: int = 80, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    T = len(dates)
    for k in range(n):
        sid = str(1101 + k * 7)
        drift = rng.normal(0.0004, 0.0008)
        vol = rng.uniform(0.012, 0.03)
        r = rng.normal(drift, vol, T)
        # 偶爾來一段趨勢
        for _ in range(3):
            s = rng.integers(0, max(1, T - 120))
            r[s:s + 80] += rng.normal(0.002, 0.002)
        close = 50 * np.exp(np.cumsum(r))
        op = close * np.exp(rng.normal(0, vol / 3, T))
        hi = np.maximum(op, close) * (1 + np.abs(rng.normal(0, vol / 2, T)))
        lo = np.minimum(op, close) * (1 - np.abs(rng.normal(0, vol / 2, T)))
        volume = rng.lognormal(14.5, 0.5, T) * (1 + 2 * (r > 2 * vol))
        rows.append(pd.DataFrame({
            "stock_id": sid, "date": dates, "open": op.round(2), "high": hi.round(2), "low": lo.round(2),
            "close": close.round(2), "volume": volume.astype(int), "turnover": (volume * close).astype(int),
        }))
    return pd.concat(rows, ignore_index=True)


def fake_institutional(prices: pd.DataFrame, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = prices[["stock_id", "date"]].copy()
    df["foreign_net"] = rng.normal(0, 1e5, len(df)).astype(int)
    df["trust_net"] = rng.normal(2e3, 1e4, len(df)).astype(int)
    df["dealer_net"] = 0
    return df


def fake_revenue(stock_ids, start="2014-01-01", end="2026-12-01", seed: int = 2) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    months = pd.date_range(start, end, freq="MS")
    rows = []
    for sid in stock_ids:
        rev = 1e9 * np.exp(np.cumsum(rng.normal(0.01, 0.08, len(months))))
        for m, v in zip(months, rev):
            prev = m - pd.DateOffset(months=1)
            rows.append((sid, m.strftime("%Y-%m-%d"), prev.year, prev.month, float(v)))
    return pd.DataFrame(rows, columns=["stock_id", "date", "revenue_year", "revenue_month", "revenue"])


def fake_universe(n: int = 80, start: str | None = None):
    market = market_prices(start)
    dates = sorted(market.loc[market["stock_id"] == "TAIEX", "date"])
    stocks = fake_stocks(dates, n)
    prices = pd.concat([market, stocks], ignore_index=True)
    ids = sorted(stocks["stock_id"].unique())
    info = pd.DataFrame({"stock_id": ids, "name": [f"測試{s}" for s in ids], "is_common": True})
    return prices, fake_institutional(stocks), fake_revenue(ids), info
