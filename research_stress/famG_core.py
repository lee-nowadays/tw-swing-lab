"""G 族共用：用 repo 自己的 Features/breakout、StockStrategy、Engine 跑美股 R1；另有一支完全獨立寫的小模擬器對帳。"""
import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stresslib as S  # noqa: E402
from famG_data import SCR, panel  # noqa: E402
from twswing.analysis.patterns import Features, PatternParams  # noqa: E402
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES, Book, Costs, Engine, State  # noqa: E402
from twswing.sim.metrics import summarize  # noqa: E402
from twswing.sim.stock_strategy import StockStrategy  # noqa: E402

START = "2000-01-03"
CAPITAL = 1_000_000.0      # 美元；整股
FLOOR = 1_600_000.0        # 20 日均成交值下限（美元）≈ 5,000 萬台幣；前 250 名門檻永遠比它高，所以不會咬到
PERIODS = {"全期": (None, None), "2000-09": (None, "2009-12-31"), "2010-19": ("2010-01-01", "2019-12-31"), "2020-26": ("2020-01-01", None)}
BASE = dict(n=60, vol=1.5, trail=50, stop=0.10)


class Lab:
    def __init__(self, fixes=R5_FIXES):
        self.p, self.info = panel()
        self.book = Book(self.p)
        self.fixes = fixes
        self.f = Features(self.p, min_turnover=FLOOR, universe_top_n=250, ma_traded_days=fixes.ma_traded_days)
        self.one = pd.Series(1.0, index=self.p.dates)
        self._st = {}

    def strat(self, n=60, vol=1.5, trail=50, stop=0.10, positions=5):
        key = (n, vol, trail, stop)
        if key not in self._st:
            self._st.clear()
            pp = PatternParams("breakout", trail_ma=trail, max_stop=stop, opts=(("n", n), ("vol", vol)))
            self._st[key] = StockStrategy(self.book, self.f, [pp], self.one, positions)
        s = self._st[key]
        s.max_positions = positions
        return s

    def run(self, cost=0.001, positions=5, start=START, end=None, entry=None, stop_mode="close", **kw):
        s = self.strat(positions=positions, **{**BASE, **kw})
        keep = s.entry
        if entry is not None:
            s.entry = entry
        try:
            # 成本：每邊 cost 全部放在滑價（買貴、賣便宜）；沒有手續費下限、沒有證交稅
            eng = Engine(self.book, s, Costs(commission_rate=0, commission_discount=1, min_commission=0, stock_tax=0, etf_tax=0, slippage=cost),
                         stop_mode=stop_mode, price_limits=False, fixes=self.fixes)
            c, tr = eng.run(State(cash=CAPITAL, equity=CAPITAL), start, end)
        finally:
            s.entry = keep
        self.last = eng
        return pd.Series(dict(c), dtype=float), tr


def rets(curve):
    return curve.pct_change().fillna(0.0)


def spy(idx):
    A = S.us_asset("SPY").reindex(idx)
    return S.switch_curve(np.ones(len(A), bool), A, None, buy=0.001)["ret"]


def tstats(tr):
    s = [t for t in tr if t.side == "sell"]
    w = sum(t.pnl for t in s if t.pnl > 0); l = -sum(t.pnl for t in s if t.pnl <= 0)
    return dict(trades=len(s), win=round(np.mean([t.pnl > 0 for t in s]), 3), pf=round(w / l, 3))


# ---------- 獨立模擬器（不用 twswing；自己從寬表重算訊號和部位） ----------
def independent(p, n=60, vol=1.5, trail=50, stop=0.10, positions=5, cost=0.001, start=START, end=None, topn=250):
    st = p.common
    O, H, L, C, V, T = (getattr(p, k)[st].to_numpy() for k in ("open", "high", "low", "close", "volume", "turnover"))
    days = [str(d) for d in p.dates]; ord_ = np.array([pd.Timestamp(d).toordinal() for d in days])
    N, M = C.shape
    def roll(x, w, mn, fn):
        r = getattr(pd.DataFrame(x).rolling(w, min_periods=mn), fn)(); return r.to_numpy()
    # 均線：只算有成交的日子（一檔一檔）
    def ma(w):
        out = np.full((N, M), np.nan)
        for j in range(M):
            k = np.flatnonzero(~np.isnan(C[:, j]))
            if len(k) < w: continue
            cs = np.r_[0, np.cumsum(C[k, j])]
            out[k[w - 1:], j] = (cs[w:] - cs[:-w]) / w
        return out
    ma200, mat = ma(200), ma(trail)
    prev = np.vstack([np.full(M, np.nan), C[:-1]])
    hi = roll(prev, n, int(n * .9), "max")
    v50 = roll(V, 50, 40, "mean")
    # 前 topn 名：近 41 個日曆天有成交日的平均成交值
    cT, cN = np.vstack([np.zeros(M), np.cumsum(np.where(V > 0, T, 0), 0)]), np.vstack([np.zeros(M), np.cumsum(V > 0, 0)])
    lo = np.searchsorted(ord_, ord_ - 40, "left")
    top = np.zeros((N, M), bool)
    for i in range(N):
        cnt = cN[i + 1] - cN[lo[i]]
        a = np.where(cnt > 0, (cT[i + 1] - cT[lo[i]]) / np.maximum(cnt, 1), -1)
        k = np.argsort(-a, kind="stable")[:topn]; top[i, k[a[k] > 0]] = True
    liq = roll(T, 20, 15, "mean") >= FLOOR
    ent = (C > hi) & (V > v50 * vol) & (C > ma200) & liq & top
    r126 = np.full((N, M), np.nan); r126[126:] = C[126:] / C[:-126] - 1
    low10 = roll(L, 10, 10, "min")
    raw = np.where(low10 < C * .995, low10, np.nan); fl = C * (1 - stop)
    stp = np.fmax(np.where(np.isnan(raw), fl, raw), fl)
    a, b = np.searchsorted(days, start), N if end is None else np.searchsorted(days, end, "right")
    cash, pos, sells, buys, E = CAPITAL, {}, [], [], []
    cl = pd.DataFrame(C).ffill().to_numpy(); ntr = 0
    for i in range(a, b):
        left = []
        for j in sells:
            if np.isnan(O[i, j]): left.append(j); continue
            cash += pos.pop(j)[0] * O[i, j] * (1 - cost); ntr += 1
        for j, val, sp in buys:
            o = O[i, j]
            if np.isnan(o) or o / cl[i - 1, j] - 1 > 0.04 + 1e-12 or o <= sp: continue
            px = o * (1 + cost); q = int(min(val, cash) / px)
            if q > 0: cash -= q * px; pos[j] = (q, sp)
        eq = cash + sum(q * cl[i, j] for j, (q, _) in pos.items())
        sells = left
        for j, (q, sp) in pos.items():
            if j not in sells and (C[i, j] < sp or C[i, j] < mat[i, j]): sells.append(j)
        free = positions - (len(pos) - len(sells)); buys = []
        if free > 0:
            cand = [j for j in np.flatnonzero(ent[i]) if j not in pos]
            cand.sort(key=lambda j: -(r126[i, j] if not np.isnan(r126[i, j]) else -9))
            buys = [(j, eq / positions, stp[i, j]) for j in cand[:free]]
        E.append(eq)
    return pd.Series(E, index=days[a:b]), ntr


if __name__ == "__main__":
    t = time.time(); L = Lab(); print("lab", time.time() - t)
    t = time.time(); L.strat(); print("strat", time.time() - t)
    t = time.time(); c, tr = L.run(end="2003-12-31"); print("run 4y", time.time() - t, len(c), tstats(tr), c.iloc[-1])
    t = time.time(); c2, k = independent(L.p, end="2003-12-31"); print("indep", time.time() - t, k, c2.iloc[-1], "max rel diff", float((c / c2 - 1).abs().max()))
