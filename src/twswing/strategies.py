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
    use_time_stop: bool = True        # False：不套用持有天數上限，只靠停損與策略出場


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


# ---------- 低頻改版（每個策略唯一一次，見 SPEC「樣本內改版」） ----------

def breakout_ma_exit(p: Panel, exit_ma: int = 20) -> Signals:
    """A2：進場同 A；收盤跌破 exit_ma 日均線才出場，取消時間停損，讓大波段抱得住。"""
    base = breakout(p)
    return Signals(entry=base.entry, score=base.score, exit=above(sma(p.close, exit_ma), p.close), use_time_stop=False)


def trust_until_selling(p: Panel, sell_days: int = 2) -> Signals:
    """B2：進場同 B；投信連續 sell_days 天賣超才出場，取消時間停損。"""
    base = trust_buying(p)
    trust = p.trust_net.reindex_like(p.close)
    return Signals(entry=base.entry, score=base.score, exit=consecutive_positive(-trust, sell_days), use_time_stop=False)


def pullback_hold(p: Panel) -> Signals:
    """C2：進場同 C；取消站回 5MA 就出場，只靠停損與時間停損，讓反彈走完。"""
    base = pullback(p)
    return Signals(entry=base.entry, score=base.score)


STRATEGIES: dict[str, tuple[str, Callable[[Panel], Signals]]] = {
    "A": ("趨勢突破", breakout),
    "B": ("投信籌碼", trust_buying),
    "C": ("多頭拉回", pullback),
    "A2": ("趨勢突破・均線出場", breakout_ma_exit),
    "B2": ("投信籌碼・賣超出場", trust_until_selling),
    "C2": ("多頭拉回・持有滿期", pullback_hold),
}
