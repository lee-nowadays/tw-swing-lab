"""個股策略：最多持有 N 檔，大盤燈號決定可以用幾格。

- 進場：當天收盤出現型態訊號，隔天開盤買；同時有多檔時，半年相對強度高的優先
- 每格金額 = 當天總資產 ÷ N；黃燈只用一半的格子，紅燈不開新倉
- 出場：跌破停損價（盤中或收盤，看 Engine 的 stop_mode）、收盤跌破移動均線（隔天開盤賣）
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from twswing.analysis.patterns import Features, PatternParams, signals
from twswing.sim.engine import Book, Order, State


class StockStrategy:
    def __init__(
        self,
        book: Book,
        features: Features,
        params: list[PatternParams],
        exposure: pd.Series,
        max_positions: int = 5,
    ):
        cols = list(book.panel.close.columns)
        self.max_positions = max_positions
        self.exposure = exposure.reindex(book.panel.dates).fillna(0).to_numpy()
        self.cols = cols
        shape = (len(book.dates), len(cols))
        self.entry = np.zeros(shape, dtype=bool)
        self.stop = np.full(shape, np.nan)
        self.tag = np.full(shape, -1, dtype=np.int16)
        self.params = params
        self.reasons = []
        for k, p in enumerate(params):
            s = signals(features, p)
            e = s.entry.reindex(index=book.panel.dates, columns=cols).astype(float).fillna(0).to_numpy() > 0
            st = s.stop.reindex(index=book.panel.dates, columns=cols).to_numpy()
            new = e & ~self.entry
            self.tag[new] = k
            self.stop[new] = st[new]
            self.entry |= e
            self.reasons.append(s.reason)
        self.rs = features.rs.reindex(index=book.panel.dates, columns=cols).fillna(0).to_numpy()
        # 每種型態自己的出場均線
        self.trail = {}
        for p in params:
            if p.trail_ma not in self.trail:
                ma = features.ma(p.trail_ma).reindex(index=book.panel.dates, columns=cols)
                self.trail[p.trail_ma] = (features.c.reindex(index=book.panel.dates, columns=cols) < ma).to_numpy()
        self.tag_of = {p_i: p for p_i, p in enumerate(params)}

    def _tag_index(self, tag: str) -> int:
        try:
            return int(tag.split(":")[1])
        except (IndexError, ValueError):
            return 0

    def candidates(self, i: int) -> list[tuple[str, float, str]]:
        """當天的進場候選：(股票, 停損價, 理由)，相對強度高的在前。"""
        idx = np.flatnonzero(self.entry[i])
        idx = idx[np.argsort(-self.rs[i, idx])]
        return [(self.cols[j], float(self.stop[i, j]), self.reasons[self.tag[i, j]]) for j in idx]

    def decide(self, i: int, book: Book, state: State) -> list[Order]:
        orders: list[Order] = []
        holding = dict(state.positions)
        # 已經排好要賣的（收盤跌破停損價、停牌或鎖跌停沒賣掉的），不重複下單，也不佔格子
        selling = {o.sid for o in state.pending if o.side == "sell"} & set(holding)
        for sid, pos in holding.items():
            if sid in selling:
                continue
            j = book.col.get(sid)
            p = self.params[self._tag_index(pos.tag)] if self.params else None
            if j is None or p is None:
                continue
            if self.trail[p.trail_ma][i, j]:
                orders.append(Order(sid, "sell", reason=f"收盤跌破 {p.trail_ma} 日線"))
        remaining = len(holding) - len(orders) - len(selling)
        slots = math.floor(self.max_positions * self.exposure[i] + 1e-9) - remaining
        if slots <= 0:
            return orders
        value = state.equity / self.max_positions
        for j in np.flatnonzero(self.entry[i])[np.argsort(-self.rs[i, np.flatnonzero(self.entry[i])])]:
            sid = self.cols[j]
            if sid in holding:
                continue
            k = int(self.tag[i, j])
            orders.append(Order(sid, "buy", value=value, stop=float(self.stop[i, j]),
                                tag=f"{self.params[k].pattern}:{k}", reason=self.reasons[k]))
            slots -= 1
            if slots <= 0:
                break
        return orders
