"""候選策略。每個策略只產生訊號，部位、風控、成交都交給回測引擎。

訊號都是「當天收盤後」判斷，隔一個交易日開盤成交。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import pandas as pd

from twswing.backtest.panel import Panel
from twswing.indicators import above, consecutive_positive, min_obs, rolling_max, rsi, sma


@dataclass
class Signals:
    entry: pd.DataFrame          # bool：收盤後出現進場訊號
    score: pd.DataFrame          # 同時有多個訊號時，分數高的優先
    exit: pd.DataFrame | None = None  # bool：策略自己的出場訊號（風控規則之外）


def breakout(p: Panel) -> Signals:
    """A 趨勢突破：收盤創 20 日新高、量 > 前 20 日均量 1.5 倍、收盤 > 60MA。"""
    high20 = rolling_max(p.close, 20)
    vol_avg = p.volume.rolling(20, min_periods=min_obs(20)).mean().shift(1)
    vol_ratio = p.volume / vol_avg
    entry = (p.close >= high20) & (vol_ratio > 1.5) & above(p.close, sma(p.close, 60))
    return Signals(entry=entry, score=vol_ratio)


def trust_buying(p: Panel) -> Signals:
    """B 投信籌碼：投信連續買超 ≥ 3 日、收盤 > 60MA。分數 = 3 日買超股數 ÷ 20 日均量。"""
    trust = p.trust_net.reindex_like(p.close)
    vol_avg = p.volume.rolling(20, min_periods=min_obs(20)).mean()
    entry = consecutive_positive(trust, 3) & above(p.close, sma(p.close, 60))
    score = trust.rolling(3, min_periods=3).sum() / vol_avg
    return Signals(entry=entry, score=score)


def pullback(p: Panel) -> Signals:
    """C 多頭拉回：收盤 > 60MA 且 RSI(2) < 10；收盤站回 5MA 即出場。分數 = RSI 越低越優先。"""
    r = rsi(p.close, 2)
    entry = above(p.close, sma(p.close, 60)) & (r < 10)
    return Signals(entry=entry, score=-r, exit=above(p.close, sma(p.close, 5)))


STRATEGIES: dict[str, tuple[str, Callable[[Panel], Signals]]] = {
    "A": ("趨勢突破", breakout),
    "B": ("投信籌碼", trust_buying),
    "C": ("多頭拉回", pullback),
}
