"""技術指標，輸入輸出皆為「日期 × 股票」寬表。"""

from __future__ import annotations

import pandas as pd


def sma(df: pd.DataFrame, n: int) -> pd.DataFrame:
    return df.rolling(n, min_periods=n).mean()


def rsi(close: pd.DataFrame, n: int) -> pd.DataFrame:
    """Wilder RSI。"""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    # 只漲不跌時 loss 為 0，RSI 應為 100
    return out.where(loss != 0, 100.0).where(gain.notna())


def consecutive_positive(df: pd.DataFrame, n: int) -> pd.DataFrame:
    """最近 n 天（含當天）皆 > 0。"""
    return (df > 0).astype(float).rolling(n, min_periods=n).sum() == n
