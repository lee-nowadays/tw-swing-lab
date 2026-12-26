"""追加檢查（SPEC §8，看完第一輪才加）。用法同 flip.py；先整支跑一次 flip.py 拿它的變數。"""
import json
import runpy
import sys
from pathlib import Path

import numpy as np
import pandas as pd

DB, REPO, OUT = sys.argv[1:4]
sys.argv = ["flip.py", DB, REPO, str(Path(OUT).with_suffix(".tmp"))]
G = runpy.run_path(str(Path(REPO) / "research_flip/flip.py"))
Path(OUT).with_suffix(".tmp").unlink()
D, U, i0, iO, i1, YRS = (G[k] for k in ("D", "U", "i0", "iO", "i1", "YRS"))
topn, curve, nw_t, tick, okrow, notLU = (G[k] for k in ("topn", "curve", "nw_t", "tick", "okrow", "notLU"))
pc = G["pc"]
SEL = {"A2": G["P"]["A2"], "A7": G["P"]["A7"], "A8": G["P"]["A8"], "A10": G["P"]["A10"],
       "M1前10": topn(G["PRED"]["M1"], 10, okrow), "M2前10": topn(G["PRED"]["M2"], 10, okrow)}
liq = D["adv20"] >= 1e9
SEL["M1前10 均額≥10億"] = topn(G["PRED"]["M1"], 10, okrow & liq)
SEL["M2前10 均額≥10億"] = topn(G["PRED"]["M2"], 10, okrow & liq)
SEL["A7 均額≥10億"] = topn(D["on20"], 10, U & liq & notLU)
bad = ((D["H"] > D["LU"] + 1e-6) | (D["L"] < D["LD"] - 1e-6))
OUTD = {"cost": {}, "n_outside_limit_rows_in_U": int((bad & U).sum())}
yy = {"all": (i0, i1), "is": (i0, iO), "oos": (iO, i1)}


def stat(net_, di):
    cnt = np.bincount(di, minlength=i1)
    dr = np.bincount(di, weights=net_ * np.minimum(0.1, 1 / cnt[di]), minlength=i1)
    o = {}
    for q, (a, b) in yy.items():
        m = (di >= a) & (di < b)
        if q == "is" and di.min() > i0 + 200:      # ML 從 2018 才有預測：年數照實際
            y0 = (pd.Timestamp("2022-01-01") - G["calts"][di.min()]).days / 365.25
        elif q == "all" and di.min() > i0 + 200:
            y0 = (G["calts"][-1] - G["calts"][di.min()]).days / 365.25
        else:
            y0 = YRS[q]
        o[q] = [pc(net_[m].mean()), nw_t(pd.Series(net_[m]).groupby(di[m]).mean().values), curve(dr, max(a, di.min()), b, y0)]
    return o


for nm, s in SEL.items():
    s = s & U & (D["di"] >= i0) & ~D["ev1"]
    k = np.where(s & np.isfinite(D["s1"]) & ~bad)[0]
    e, x, di = D["AC"][k], D["s1"][k], D["di"][k]
    g = np.clip(x / e - 1, -0.1, 0.1)
    te = tick(D["C"][k]) / D["C"][k]
    r = {"n": len(k), "gross": stat(g, di), "avg_tick_pct": pc(te.mean())}
    for fn, f in (("6折", .001425 * .6), ("2.8折", .001425 * .28)):
        for sl in (0, .0005, .001):
            r[f"{fn} 滑價{sl*100:.2f}%"] = stat((1 + g) * (1 - f - sl - .003) / (1 + f + sl) - 1, di)
        r[f"{fn} 每邊吃1檔"] = stat((1 + g) * (1 - f - .003 - te) / (1 + f + te) - 1, di)
    r["期貨假設cf"] = stat((1 + g) * (1 - .00122) / 1.00122 - 1, di)
    r["期貨假設 每邊0.2%"] = stat((1 + g) * (1 - .00222) / 1.00222 - 1, di)
    yr = G["YEAR"][di]
    r["gross_by_year"] = {int(y): pc(g[yr == y].mean()) for y in np.unique(yr)}
    c = (1 + g) * (1 - .001425 * .6 - .003) / (1 + .001425 * .6) - 1
    r["c1_by_year"] = {int(y): pc(c[yr == y].mean()) for y in np.unique(yr)}
    OUTD["cost"][nm] = r
    print(nm, len(k), "毛", r["gross"], "\n   c1", r["6折 滑價0.00%"], "\n   2.8折0滑", r["2.8折 滑價0.00%"], "\n   吃1檔", r["6折 每邊吃1檔"], "\n   年c1", r["c1_by_year"], flush=True)

# 漲停排隊打平
t = U & (D["di"] >= i0) & ~D["ev1"] & (D["H"] >= D["LU"] - 1e-6) & (D["O"] < D["LU"] - 1e-6) & np.isfinite(D["s1"])
g = D["s1"] / (D["LU"] * D["F"]) - 1
lk = D["C"] >= D["LU"] - 1e-6
Q = {}
for q, (a, b) in yy.items():
    m = t & (D["di"] >= a) & (D["di"] < b)
    w, l = m & lk, m & ~lk
    r = {"locked_n": int(w.sum()), "locked_gross": pc(g[w].mean()), "opened_n": int(l.sum()), "opened_gross": pc(g[l].mean())}
    for c, (bb, ss) in G["COST"].items():
        nt = (1 + g) * (1 - ss) / (1 + bb) - 1
        r["need_fill_" + c] = round(100 * float(-nt[l].sum() / nt[w].sum()), 1)
    Q[q] = r
OUTD["limit_queue"] = Q
print(json.dumps(Q, ensure_ascii=False))

# 隔夜／日內
b = U & (D["di"] >= i0) & ~bad
yr = G["YEAR"][D["di"]]
dm = lambda x, m: float(pd.Series(x[m]).groupby(D["di"][m]).mean().mean())  # noqa: E731
OUTD["on_vs_day"] = {int(y): [pc(dm(D["on"], b & (yr == y))), pc(dm(D["dy"], b & (yr == y)))] for y in np.unique(yr[b])}
print("隔夜/日內", OUTD["on_vs_day"])
# 訊號隔天：開盤買 vs 收盤買
o2 = np.lexsort((D["di"], D["sid"]))
nx = np.full(len(o2), -1)
same = D["sid"][o2][1:] == D["sid"][o2][:-1]
nx[o2[:-1][same]] = o2[1:][same]
W = {}
for nm, s in {**{k: G["P"][k] for k in ("A1", "A2", "A5", "N1")}, "全部": U}.items():
    k = np.where(s & U & (D["di"] >= i0) & ~D["ev1"] & (nx >= 0) & ~D["open1_lu"])[0]
    j = nx[k]
    x = D["C"][j] / D["O"][j] - 1
    is_ = D["di"][k] < iO
    lu = D["C"][j] >= D["LU"][j] - 1e-6
    W[nm] = {"n": len(k), "open_to_close_is": pc(x[is_].mean()), "open_to_close_oos": pc(x[~is_].mean()),
             "t": nw_t(pd.Series(x).groupby(D["di"][k]).mean().values), "close_locked_pct": round(100 * float(lu.mean()), 2)}
OUTD["next_open_vs_close"] = W
print(json.dumps(W, ensure_ascii=False))
json.dump(OUTD, open(OUT, "w"), ensure_ascii=False, indent=1)
