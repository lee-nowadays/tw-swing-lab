"""技術指標，輸入輸出皆為「日期 × 股票」寬表。"""

from __future__ import annotations

import pandas as pd

# 資料偶有單日缺漏（停牌或來源缺資料）。若要求視窗內每天都有值，
# 缺一天就讓 60 日均線停擺 59 天，所以只要求八成的天數有資料。
MIN_OBS_RATIO = 0.8
# 指標恰好相等時，還原價的浮點誤差不應決定比較結果
TOLERANCE = 1e-9


def min_obs(n: int) -> int:
    return max(1, int(n * MIN_OBS_RATIO))


def sma(df: pd.DataFrame, n: int) -> pd.DataFrame:
    return df.rolling(n, min_periods=min_obs(n)).mean()


def rolling_max(df: pd.DataFrame, n: int) -> pd.DataFrame:
    return df.rolling(n, min_periods=min_obs(n)).max()


def above(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """a 明確大於 b（容許浮點誤差）。"""
    return a > b * (1 + TOLERANCE)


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
