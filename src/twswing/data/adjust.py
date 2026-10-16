"""除權息、減資、分割的向前還原。

每個事件的還原比率 = 參考價 / 前一交易日收盤。事件生效日「之前」的價格
乘上該日之後所有事件比率的連乘積，最新價格維持不變。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PRICE_COLS = ["open", "high", "low", "close"]


def adjustment_factors(dates: pd.Series, actions: pd.DataFrame) -> np.ndarray:
    """回傳每個日期的還原係數。actions 需有 date、before_price、after_price 欄位。"""
    if actions.empty:
        return np.ones(len(dates))
    acts = actions.sort_values("date")
    ratios = (acts["after_price"] / acts["before_price"]).to_numpy()
    # suffix[i] = 第 i 個事件（含）之後所有比率的乘積；suffix[n] = 1
    suffix = np.append(np.cumprod(ratios[::-1])[::-1], 1.0)
    # 日期 d 適用所有生效日 > d 的事件，即從第一個 date > d 的事件開始
    idx = np.searchsorted(acts["date"].to_numpy(), dates.to_numpy(), side="right")
    return suffix[idx]


def adjust_prices(prices: pd.DataFrame, actions: pd.DataFrame) -> pd.DataFrame:
    """prices: 單一或多檔股票的日K；actions: 對應的公司事件。回傳加上還原價的副本。"""
    out = []
    acts_by_stock = dict(tuple(actions.groupby("stock_id"))) if not actions.empty else {}
    for sid, px in prices.groupby("stock_id", sort=False):
        px = px.sort_values("date").copy()
        factor = adjustment_factors(px["date"], acts_by_stock.get(sid, actions.iloc[0:0]))
        for col in PRICE_COLS:
            px[f"adj_{col}"] = px[col] * factor
        out.append(px)
    return pd.concat(out, ignore_index=True) if out else prices.assign(**{f"adj_{c}": [] for c in PRICE_COLS})
