"""B 族自我檢查：不用 famB.py 的函式，換寫法重算幾個數字。"""
import numpy as np, pandas as pd, pickle
import stresslib as S
A = S.tw_assets(); L, C, T = A["00631L"], A["0050"], A["TAIEX"]["close"]; D = pd.to_datetime(T.index)
# 1) 純迴圈股數帳本（自己寫的訊號和成交），全期 + 指定起訖
b, s = 0.001 + .001425 * .6, 0.001 + .001425 * .6 + .001
v = T.to_numpy(); st = []; cur = False
for i in range(len(v)):
    if i >= 199:
        m = v[i - 199:i + 1].mean(); cur = True if v[i] > m * 1.02 else False if v[i] < m * .98 else cur
    st.append(cur)
def ledger(i0, i1, st, wait=False):
    cash, sh, h, eq, sw = 1.0, 0.0, None, [1.0], 0
    P = {True: L, False: C}; o = {k: P[k]["open"].to_numpy() for k in P}; c = {k: P[k]["close"].to_numpy() for k in P}
    lock = wait and st[i0]
    for i in range(i0 + 1, i1 + 1):
        if lock and not st[i - 1]: lock = False
        want = False if lock else st[i - 1]
        if want != h and not (np.isnan(o[True][i]) or np.isnan(o[False][i])):
            if h is not None: cash = sh * o[h][i] * (1 - s)
            sh = cash / (o[want][i] * (1 + b)); cash = 0; h = want; sw += 1
        eq.append(cash if h is None else sh * c[h][i])
    eq = np.array(eq); y = (D[i1] - D[i0]).days / 365.25
    return eq[-1] ** (1 / y) - 1, (eq / np.maximum.accumulate(eq) - 1).min(), sw
N = len(v); ix = {d: i for i, d in enumerate(T.index)}
print("全期", ledger(0, N - 1, st))
print("2024-07-10~2025-07-10", ledger(ix["2024-07-10"], ix["2025-07-10"], st), "0050", ledger(ix["2024-07-10"], ix["2025-07-10"], [False] * N))
print("到2022-12-30", ledger(0, ix["2022-12-30"], st))
print("wait 2025-11-17~2026-11-17", ledger(ix["2025-11-17"], ix["2026-11-17"], st, True))
# 2) 全部 1/3/5 年窗的 F1、F3：全用帳本迴圈（每 5 個起點抽 1 個）對 famB 的格子
d = pd.read_pickle("/home/claude/scratch/famB/b2.pkl"); bad = 0; n = 0; mx = 0
for r in d[(d.t % 25 == 0)].itertuples():
    q = ledger(r.t, r.e, st, r.v == "wait"); z = ledger(r.t, r.e, [False] * N)
    mx = max(mx, abs(q[0] - r.r_cagr), abs(z[0] - r.c_cagr), abs(q[1] - r.r_mdd)); n += 1
    bad += (q[0] <= z[0] + 1e-9) != r.F1_return
print("窗抽查", n, "最大差", mx, "F1 不一致", bad)
# 3) 正式引擎從 2024-07-10 起
tg = S.target_assets(S.LIVE, T); e, tr = S.run_engine(tg, "2024-07-10", "2025-07-10"); print("引擎", e.iloc[-1] / 500000 - 1, len(tr), e.index[0])
# 4) 固定比例：帳本法 w=0.7291，全期
def mixledger(w, i0, i1):
    a = w / (L.open.iloc[i0 + 1] * (1 + b)); c = (1 - w) / (C.open.iloc[i0 + 1] * (1 + b))
    for i in range(i0 + 1, i1):
        if D[i].month != D[i + 1].month:
            va, vc = a * L.close.iloc[i], c * C.close.iloc[i]; t = va + vc; t -= abs(va - w * t) * (b + s)
            a, c = w * t / L.close.iloc[i], (1 - w) * t / C.close.iloc[i]
    t = a * L.close.iloc[i1] + c * C.close.iloc[i1]; return t ** (365.25 / (D[i1] - D[i0]).days) - 1
print("mix 全期", mixledger(0.7291, 0, N - 1), "stresslib", S.metrics(S.mix_curve(0.7291, L, C))["cagr"])
x = d[(d.h == "3y") & (d.v == "now") & (d.t % 100 == 0) & (d.t+1 < 2500)]
print("mix 3y 最大差", max(abs(mixledger(r.w, r.t, r.e) - r.x_cagr) for r in x.itertuples()))
# 5) 相對財富：用收盤比值直接看 2024-07-11~2024-08-05（期間都拿正二）
g = (L.close / C.close); print("相對 2024-07-11→08-05", g["2024-08-05"] / g["2024-07-11"] - 1, "2026-06-22→11-17 含換手見 JSON")
