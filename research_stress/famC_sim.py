"""C 族共用：跨路徑向量化的規則模擬器（規則、0050、正二、同曝險固定比例一次算完）。

輸入都是 [天, 路徑] 的二維陣列：
  Tc  加權收盤（水準）；g0/r0 = 0050 的「開盤/昨收−1」和「收盤/昨收−1」；g2/r2 = 00631L 同樣兩個；ok = 那天兩檔都有開盤價
前 pre 天是暖機（第 pre−1 天收盤第一次有 200 日線，那天的狀態決定第 pre 天開盤買什麼）；績效從第 pre−1 天收盤起算。
成交和成本照 stresslib.switch_curve：收盤看訊號、隔天開盤全部換；標的沒開盤價就等。
固定比例照 stresslib.mix_curve：起點不收進場成本、每 reb 個交易日收盤調回；比例＝同一條路徑上規則實際拿正二的天數比例。
"""
from __future__ import annotations

import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
import numpy as np

N, BAND, PRE, REB = 200, 0.02, 200, 20
SQ = np.sqrt(250)


def states(Tc, n=N, band=BAND):
    """MA±band 狀態機。均線不足 n 天為 False（跟 etf.on_signal 一樣）；中間帶沿用前一天。"""
    D, P = Tc.shape
    cs = np.vstack([np.zeros((1, P)), np.cumsum(Tc, 0)])
    on = np.zeros((D, P), bool)
    s = np.zeros(P, bool)
    for i in range(n - 1, D):
        ma = (cs[i + 1] - cs[i + 1 - n]) / n
        s = np.where(Tc[i] > ma * (1 + band), True, np.where(Tc[i] < ma * (1 - band), False, s))
        on[i] = s
    return on


class Acc:
    def __init__(self, P):
        self.e = np.ones(P); self.pk = np.ones(P); self.dd = np.zeros(P); self.s = np.zeros(P); self.q = np.zeros(P); self.n = 0

    def add(self, g):
        self.e *= g
        np.maximum(self.pk, self.e, out=self.pk)
        np.minimum(self.dd, self.e / self.pk - 1, out=self.dd)
        x = g - 1; self.s += x; self.q += x * x; self.n += 1

    def out(self, yrs):
        m = self.s / self.n
        sd = np.sqrt(np.maximum(self.q / self.n - m * m, 1e-30) * self.n / (self.n - 1))
        return {"total": self.e - 1, "cagr": self.e ** (1 / yrs) - 1, "mdd": self.dd, "sharpe": m / sd * SQ}


def simulate(Tc, g0, r0, g2, r2, ok, buy, sell, yrs, pre=PRE, reb=REB, curves=False, on=None, w_fix=None):
    D, P = Tc.shape
    if on is None:
        on = states(Tc)
    held = np.full(P, -1)
    A = {k: Acc(P) for k in ("rule", "h0", "h2", "mix")}
    ndays = np.zeros(P); ntr = np.zeros(P, int)
    e0in = np.zeros(P, bool); e2in = np.zeros(P, bool)
    C = {k: [np.ones(P)] for k in A} if curves else None
    H = []
    for i in range(pre, D):
        o0, c0, o2, c2 = 1 + g0[i], 1 + r0[i], 1 + g2[i], 1 + r2[i]
        want = on[i - 1].astype(int)
        t = (want != held) & ok[i]
        stay = np.where(held == 1, c2, np.where(held == 0, c0, 1.0))
        gout = np.where(held == 1, o2 * (1 - sell), np.where(held == 0, o0 * (1 - sell), 1.0))
        gin = np.where(want == 1, c2 / o2, c0 / o0) / (1 + buy)
        g = np.where(t, gout * gin, stay)
        held = np.where(t, want, held); ntr += t
        ndays += held == 1
        A["rule"].add(g)
        f0 = np.where(e0in, c0, np.where(ok[i], c0 / o0 / (1 + buy), 1.0)); e0in |= ok[i]
        f2 = np.where(e2in, c2, np.where(ok[i], c2 / o2 / (1 + buy), 1.0)); e2in |= ok[i]
        A["h0"].add(f0); A["h2"].add(f2)
        if curves:
            for k in ("rule", "h0", "h2"):
                C[k].append(A[k].e.copy())
            H.append(held.copy())
    w = ndays / (D - pre)
    if w_fix is not None:
        w = np.full(P, float(w_fix))
    va, vb = w.copy(), 1 - w; v = np.ones(P)
    for i in range(pre, D):
        va = va * (1 + r2[i]); vb = vb * (1 + r0[i]); tot = va + vb
        if (i - pre + 1) % reb == 0 and i + 1 < D:
            tot = tot - np.abs(va - w * tot) * (buy + sell)
            va, vb = w * tot, (1 - w) * tot
        A["mix"].add(tot / v); v = tot
        if curves:
            C["mix"].append(v.copy())
    out = {k: a.out(yrs) for k, a in A.items()}
    out["w"] = w; out["trades"] = ntr
    if curves:
        out["curves"] = {k: np.array(x) for k, x in C.items()}; out["on"] = on; out["held"] = np.array(H)
    return out


def fail_flags(o):
    """登記第 3 節四條，逐路徑。"""
    R, B, M = o["rule"], o["h0"], o["mix"]
    return {"F1": R["cagr"] <= B["cagr"], "F2": R["sharpe"] < B["sharpe"],
            "F3": (R["mdd"] < B["mdd"] - 0.10) | (R["mdd"] < -0.50), "F4": R["cagr"] <= M["cagr"]}
