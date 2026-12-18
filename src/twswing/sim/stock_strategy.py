"""個股策略：最多持有 N 檔，大盤燈號決定可以用幾格。

- 進場：當天收盤出現型態訊號，隔天開盤買；同時有多檔時，半年相對強度高的優先
- 每格金額 = 當天總資產 ÷ N；黃燈只用一半的格子，紅燈不開新倉
- 出場：跌破停損價（盤中或收盤，看 Engine 的 stop_mode）、收盤跌破移動均線（隔天開盤賣）
- 同一檔同一天符合好幾種型態：理由全部列出；出場規則取清單裡第一個符合的型態
- 持倉記的是型態名稱和進場時的出場均線；之後設定改了（換順序、拿掉型態）也照進場時的規則出場
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from twswing.analysis.patterns import PATTERNS, Features, PatternParams, signals
from twswing.sim.engine import Book, Order, Position, State


# 改用型態名稱之前（tag 是 "pullback:0" 這種舊格式）買的持倉和掛單，沒有存出場均線。
# 這是當時 config/strategy.json（main addecee）裡各型態的出場均線，舊持倉照買進時的規則出場。
LEGACY_TRAIL_MA = {"vcp": 50, "pullback": 20, "breakout": 50, "momentum": 50, "revenue": 20, "institutional": 50}


class StockStrategy:
    def __init__(
        self,
        book: Book,
        features: Features,
        params: list[PatternParams],
        exposure: pd.Series,
        max_positions: int = 5,
        skip_capped: bool = False,
    ):
        cols = list(book.panel.close.columns)
        self.book = book
        self.features = features
        self.max_positions = max_positions
        self.exposure = exposure.reindex(book.panel.dates).fillna(0).to_numpy()
        self.cols = cols
        shape = (len(book.dates), len(cols))
        self.entry = np.zeros(shape, dtype=bool)
        self.stop = np.full(shape, np.nan)
        self.tag = np.full(shape, -1, dtype=np.int16)  # 第一個符合的型態（清單位置）
        self.match = np.zeros(shape, dtype=np.int32)  # 所有符合的型態（每個位元一種）
        self.capped = np.zeros(shape, dtype=bool)  # 型態算出的停損比上限還遠（被截到上限）
        self.params = params
        self.by_name = {}
        for p in params:
            self.by_name.setdefault(p.pattern, p)
        self.reasons = []
        for k, p in enumerate(params):
            s = signals(features, p)
            e = s.entry.reindex(index=book.panel.dates, columns=cols).astype(float).fillna(0).to_numpy() > 0
            st = s.stop.reindex(index=book.panel.dates, columns=cols).to_numpy()
            new = e & ~self.entry
            self.tag[new] = k
            self.stop[new] = st[new]
            if s.capped is not None:
                cp = s.capped.reindex(index=book.panel.dates, columns=cols).astype(float).fillna(0).to_numpy() > 0
                self.capped[new] = cp[new]
            self.match[e] |= 1 << k
            self.entry |= e
            self.reasons.append(s.reason)
        if skip_capped:
            # 停損比上限還遠的不當候選：選股時就跳過、格子讓給下一檔（不是排了單再丟掉、讓格子空著）
            self.entry &= ~self.capped
            self.match[~self.entry] = 0
        self.rs = features.rs.reindex(index=book.panel.dates, columns=cols).fillna(0).to_numpy()
        self._trail: dict[int, np.ndarray] = {}
        for p in params:
            self.below_trail(p.trail_ma)

    def below_trail(self, n: int) -> np.ndarray:
        """收盤在 n 日線之下（寬表 bool）。持倉存的均線不在現在的設定裡時，用到才算。"""
        if n not in self._trail:
            f, idx, cols = self.features, self.book.panel.dates, self.cols
            ma = f.ma(n).reindex(index=idx, columns=cols)
            self._trail[n] = (f.c.reindex(index=idx, columns=cols) < ma).to_numpy()
        return self._trail[n]

    def exit_params(self, pos: Position) -> tuple[int, str] | None:
        """這個持倉用哪條均線出場：(均線天數, 型態名稱)。

        先用持倉自己存的出場均線；舊持倉沒有存，就用型態名稱找現在的設定；
        舊格式 "pullback:0" 取冒號前的名稱，名稱找不到再照舊用清單位置。"""
        name, colon, idx = (pos.tag or "").partition(":")
        if pos.trail_ma:
            return int(pos.trail_ma), name
        if colon and name in LEGACY_TRAIL_MA:
            # 舊格式是改版前買的：用當時設定裡這個型態的出場均線，不跟著新設定或新的保留清單變
            return LEGACY_TRAIL_MA[name], name
        p = self.by_name.get(name)
        if p is None and self.params:
            try:
                k = int(idx) if idx else 0
            except ValueError:
                k = 0
            p = self.params[k] if 0 <= k < len(self.params) else self.params[0]
        return (p.trail_ma, p.pattern) if p is not None else None

    def matched(self, i: int, j: int) -> list[int]:
        m = int(self.match[i, j])
        return [k for k in range(len(self.params)) if m >> k & 1]

    def reason(self, i: int, j: int) -> str:
        """所有符合的型態：「中文名：理由」，用「；」接起來。"""
        parts = []
        for k in self.matched(i, j):
            label = PATTERNS[self.params[k].pattern][1] if self.params[k].pattern in PATTERNS else self.params[k].pattern
            parts.append(f"{label}：{self.reasons[k]}")
        return "；".join(parts)

    def candidates(self, i: int) -> list[tuple[str, float, str]]:
        """當天的進場候選：(股票, 停損價, 理由)，相對強度高的在前。"""
        idx = np.flatnonzero(self.entry[i])
        idx = idx[np.argsort(-self.rs[i, idx])]
        return [(self.cols[j], float(self.stop[i, j]), self.reason(i, j)) for j in idx]

    def candidate_details(self, i: int) -> list[dict]:
        """和 candidates 一樣的順序，多給型態名稱：pattern 是決定出場規則的那一個（清單第一個符合的），
        patterns 是所有符合的；stop_capped 表示型態算出的停損比上限還遠、被截到上限。"""
        idx = np.flatnonzero(self.entry[i])
        idx = idx[np.argsort(-self.rs[i, idx])]
        out = []
        for j in idx:
            p = self.params[int(self.tag[i, j])]
            out.append({"stock_id": self.cols[j], "stop": float(self.stop[i, j]), "reason": self.reason(i, j),
                        "pattern": p.pattern, "patterns": [self.params[k].pattern for k in self.matched(i, j)],
                        "trail_ma": p.trail_ma, "stop_capped": bool(self.capped[i, j])})
        return out

    def decide(self, i: int, book: Book, state: State) -> list[Order]:
        orders: list[Order] = []
        holding = dict(state.positions)
        # 已經排好要賣的（收盤跌破停損價、停牌或鎖跌停沒賣掉的），不重複下單，也不佔格子
        selling = {o.sid for o in state.pending if o.side == "sell"} & set(holding)
        for sid, pos in holding.items():
            if sid in selling:
                continue
            j = book.col.get(sid)
            ex = self.exit_params(pos)
            if j is None or ex is None:
                continue
            n, name = ex
            if self.below_trail(n)[i, j]:
                label = PATTERNS[name][1] if name in PATTERNS else ""
                orders.append(Order(sid, "sell", reason=f"收盤跌破 {n} 日線" + (f"（{label}的出場規則）" if label else "")))
        remaining = len(holding) - len(orders) - len(selling)
        slots = math.floor(self.max_positions * self.exposure[i] + 1e-9) - remaining
        if slots <= 0:
            return orders
        value = state.equity / self.max_positions
        day = book.dates[i]
        for j in np.flatnonzero(self.entry[i])[np.argsort(-self.rs[i, np.flatnonzero(self.entry[i])])]:
            sid = self.cols[j]
            if sid in holding:
                continue
            p = self.params[int(self.tag[i, j])]
            orders.append(Order(sid, "buy", value=value, stop=float(self.stop[i, j]), tag=p.pattern,
                                reason=f"{self.reason(i, j)}（訊號日 {day}）", trail_ma=p.trail_ma,
                                max_stop=p.max_stop, signal_date=day, stop_capped=bool(self.capped[i, j])))
            slots -= 1
            if slots <= 0:
                break
        return orders
