"""自我驗證（另一種寫法、不用 famC_sim）和登記外的「事前固定比例」對照。寫 scratch/famC/verify.json。"""
import json, math
import numpy as np
import famC_c3 as K
import famC_sim as F
import stresslib as S

p = K.pool(); H = 2438; res = {}


def scalar(L, target, npath, seed):
    """純 Python 逐日：現金/股數記帳。區塊用幾何長度一段一段接（跟 famC_c3.blocks 不同寫法）、不同種子。"""
    rng = np.random.default_rng(seed); n = len(p["rt"]); d = K.solve_d(p["r0"], target, p["ppy"])
    f1 = f4 = dd50 = 0; R = []; B = []
    for _ in range(npath):
        ix = []
        while len(ix) < 200 + H:
            s = int(rng.integers(n)); ix += [(s + j) % n for j in range(int(rng.geometric(1 / L)))]
        ix = ix[:200 + H]
        px = [100.0]
        for j in ix[1:]: px.append(px[-1] * (1 + p["rt"][j] + d))
        s200 = sum(px[:200]); st = False
        if px[199] > s200 / 200 * 1.02: st = True
        P0 = P2 = 1.0; sh = 0.0; cash = 1.0; have = None; pk = 1.0; mdd = 0; days2 = 0; b_sh = 0.0; b_cash = 1.0; rr = []
        for t in range(200, 200 + H):
            j = ix[t]; o0, o2 = P0 * (1 + p["g0"][j]), P2 * (1 + p["g2"][j])
            tgt = "2" if st else "0"
            if p["ok"][j]:
                if have != tgt:
                    if have: cash = sh * (o2 if have == "2" else o0) * (1 - K.SELL)
                    sh = cash / ((o2 if tgt == "2" else o0) * (1 + K.BUY)); cash = 0; have = tgt
                if b_cash: b_sh = b_cash / (o0 * (1 + K.BUY)); b_cash = 0
            P0 *= 1 + p["r0"][j] + d; P2 *= 1 + p["r2"][j] + 2 * d
            v = cash + sh * (P2 if have == "2" else P0); pk = max(pk, v); mdd = min(mdd, v / pk - 1); days2 += have == "2"
            rr.append((p["r0"][j] + d, p["r2"][j] + 2 * d))
            s200 += px[t] - px[t - 200]; m = s200 / 200
            if px[t] > m * 1.02: st = True
            elif px[t] < m * .98: st = False
        w = days2 / H; a, b = w, 1 - w
        for t, (x0, x2) in enumerate(rr, 1):
            a *= 1 + x2; b *= 1 + x0
            if t % 20 == 0 and t < H:
                T = a + b; T -= abs(a - w * T) * (K.BUY + K.SELL); a, b = w * T, (1 - w) * T
        R.append(v ** .1 - 1); B.append((b_sh * P0) ** .1 - 1); f1 += v <= b_sh * P0; f4 += v <= a + b; dd50 += mdd < -.5
    return {"n": npath, "P_F1": f1 / npath, "P_F4": f4 / npath, "P_dd50": dd50 / npath, "med_rule": float(np.median(R)), "med_0050": float(np.median(B)), "se_p_max": .5 / math.sqrt(npath)}


res["scalar_L60_+5%"] = scalar(60, .05, 2000, 991)
res["scalar_L120_原樣"] = scalar(120, None, 2000, 992)
print(res)
# C1：2024-07-11→2025-04-09，直接用原始檔手算（不用曲線函式）
A = S.tw_assets(); a, b = A["00631L"], A["0050"]
SC = S.switch_curve(S.on_signal(S.LIVE, A["TAIEX"]["close"]).to_numpy(), a, b)
for s, e in (("2024-07-11", "2025-04-09"), ("2026-10-06", "2026-11-20")):
    td = [t for t in SC.index[SC.trade] if s < t <= e]; v = 1.0
    cur = a if SC.held[s] == 1 else b; last = cur.close[s]
    for t in td:
        new = b if cur is a else a; v *= cur.open[t] / last * (1 - K.SELL) / (1 + K.BUY); cur = new; last = new.open[t]
    v *= cur.close[e] / last; res[f"C1 {s}"] = {"rule": v - 1, "0050": b.close[e] / b.close[s] - 1, "trades": td}
print(res)
# 登記外：同曝險比例改成「事前固定」（用該格平均曝險，不用每條路徑自己的）
out = {}
for L in (20, 60, 120):
    for nm, t in K.DR.items():
        d = K.solve_d(p["r0"], t, p["ppy"]); w = float(np.load(f"{K.OUT}c3_run_{L}_{nm}_200.npz")["w"].mean()); x = []; HH = round(10 * p["ppy"])
        for k in range(5):
            ix = K.blocks(np.random.default_rng([20261225, L, k]), len(p["rt"]), 200 + HH, K.CH, L)
            o = F.simulate(*K.inputs(p, ix, d), K.BUY, K.SELL, 10.0, w_fix=w); x.append(o["rule"]["cagr"] - o["mix"]["cagr"])
        x = np.concatenate(x); out[f"{L} {nm}"] = {"w": round(w, 3), "P_le": round(float((x <= 0).mean()), 4), "median": round(float(np.median(x)), 4), "mean": round(float(x.mean()), 4)}
        print(L, nm, out[f"{L} {nm}"], flush=True)
res["fixed_w_mix"] = out
json.dump(res, open(K.OUT + "verify.json", "w"), ensure_ascii=False, indent=1, default=float)
