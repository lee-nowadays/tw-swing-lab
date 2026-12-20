"""ETF 新買點：每天收盤後決定隔天要拿 00631L、0050 還是現金。

三種規則一起找參數，只看報酬（使用者決定不設跌幅上限）：
- ma：加權收盤站上 N 日均線（可加緩衝帶，避免來回洗）就拿正二
- cross：加權短均線 > 長均線就拿正二
- score：大盤分數 ≥ 門檻就拿正二
不拿正二時，off 決定拿 0050 或現金。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from twswing.analysis.panel import Panel
from twswing.sim.engine import Book, Order, State

LEVERED, CORE = "00631L", "0050"


@dataclass(frozen=True)
class EtfRule:
    kind: str = "ma"  # ma / cross / score / hold
    n: int = 40  # ma 的天數；cross 的長均線
    fast: int = 0  # cross 的短均線
    band: float = 0.0  # ma 的緩衝帶
    threshold: float = 60  # score 的門檻
    on: str = LEVERED
    off: str | None = None  # None = 現金

    def to_dict(self):
        return asdict(self)

    def describe(self) -> str:
        off = "成 0050" if self.off == CORE else "成現金"
        if self.kind == "hold":
            return f"一直持有 {self.on}"
        if self.kind == "ma":
            band = f"（上下 {self.band:.0%} 緩衝）" if self.band else ""
            return f"加權站上 {self.n} 日均線{band}拿 {self.on}，跌破換{off}"
        if self.kind == "cross":
            return f"加權 {self.fast} 日均線在 {self.n} 日均線之上拿 {self.on}，否則換{off}"
        return f"大盤分數 ≥ {self.threshold:.0f} 拿 {self.on}，否則換{off}"


def on_signal(rule: EtfRule, market: pd.Series, score: pd.Series | None = None) -> pd.Series:
    """每天收盤後是否該持有 rule.on（True/False）。資料不足的日子為 False。"""
    if rule.kind == "hold":
        return pd.Series(True, index=market.index)
    if rule.kind == "ma":
        ma = market.rolling(rule.n, min_periods=rule.n).mean()
        up = market > ma * (1 + rule.band)
        down = market < ma * (1 - rule.band)
        state = pd.Series(np.where(up, 1.0, np.where(down, 0.0, np.nan)), index=market.index)
        state[ma.isna()] = 0.0
        return state.ffill().fillna(0).astype(bool)
    if rule.kind == "cross":
        fast = market.rolling(rule.fast, min_periods=rule.fast).mean()
        slow = market.rolling(rule.n, min_periods=rule.n).mean()
        return (fast > slow).fillna(False)
    if rule.kind == "score":
        if score is None:
            raise ValueError("score 規則需要大盤分數")
        return (score >= rule.threshold).fillna(False)
    raise ValueError(rule.kind)


def target_assets(rule: EtfRule, market: pd.Series, score: pd.Series | None = None) -> pd.Series:
    on = on_signal(rule, market, score)
    return pd.Series(np.where(on, rule.on, rule.off if rule.off else ""), index=market.index)


class EtfStrategy:
    """持有目標資產，目標改變時隔天開盤全部換過去。"""

    def __init__(self, targets: pd.Series, tag: str = "ETF"):
        self.targets = [str(x) for x in targets.to_numpy()]
        self.tag = tag

    def decide(self, i: int, book: Book, state: State) -> list[Order]:
        target = self.targets[i] if i < len(self.targets) else ""
        held = set(state.positions)
        # 已經排好要賣的（停牌或鎖跌停沒賣掉、留到明天的）不再重複下單（第五輪 F8：不然停牌幾天就記幾次沒成交）
        selling = {o.sid for o in state.pending if o.side == "sell"}
        orders = [Order(sid, "sell", reason="換標的" if target else "出場") for sid in sorted(held)
                  if sid != target and sid not in selling]
        if target and target not in held:
            orders.append(Order(target, "buy", value=None, tag=self.tag, reason="進場"))
        return orders


def ETF_GRID() -> list[EtfRule]:
    rules = []
    for off in (None, CORE):
        for n in (10, 20, 30, 40, 50, 60, 80, 100, 120, 150, 200):
            for band in (0.0, 0.01, 0.02):
                rules.append(EtfRule("ma", n=n, band=band, off=off))
        for fast, slow in ((5, 20), (10, 40), (20, 60), (10, 60), (20, 120), (50, 200), (5, 60)):
            rules.append(EtfRule("cross", n=slow, fast=fast, off=off))
        for th in (40, 50, 60, 70):
            rules.append(EtfRule("score", threshold=th, off=off))
    return rules


def rule_id(rule: dict) -> str:
    """規則的指紋：網站每天用的規則和回測（results/allocations.json）是不是同一條。"""
    import hashlib  # noqa: PLC0415
    import json  # noqa: PLC0415
    return hashlib.sha1(json.dumps(rule, sort_keys=True).encode()).hexdigest()[:8]
