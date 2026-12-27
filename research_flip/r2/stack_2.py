"""stack 追加：先整支重跑 stack_1，再補 3 個相鄰設定和拆解。規則見 RULES_stack.md「追加」。"""
import os
import runpy
import sys

out = sys.argv[3]
os.makedirs(os.path.dirname(out), exist_ok=True)
sys.argv[3] = "/tmp/stack_1_again.json"
g_ = runpy.run_path(sys.argv[2] + "/research_flip/r2/stack_1.py")
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from lib import *  # noqa: E402,F403
from lib import _p  # noqa: E402

D, M, X, H, O, LU, ref, F, V, AC, e7, ib, hit7, vr, nh60, cb, LOT, ALL = (g_[k] for k in ("D", "M", "X", "H", "O", "LU", "ref", "F", "V", "AC", "e7", "ib", "hit7", "vr", "nh60", "cb", "LOT", "ALL"))
L1 = g_["L"]
L = Log(D, M, X, "stack2")
calm = (D["maxr20"] < .05)
for z in (.12, .20):
    L.ev(f"S1stop 起漲第1根 盤整≤{1+z}", ib & (D["rng20"] <= z) & calm & (e7 > D["hc60"]), entry=e7, univ=ALL, keep=True, note="做得到")
t6 = ceil_tick(np.nan_to_num(ref * 1.06))
e6 = t6 * F
h6 = (H >= t6 - EPS) & (O < t6 - EPS) & (t6 < LU + EPS) & (t6 > 0) & (D["v20"] >= 1000 * LOT)
L.ev("S1stop 起漲第1根 +6%觸發", h6 & (D["rng20"] <= .15) & calm & (e6 > D["hc60"]), entry=e6, univ=ALL, keep=True, note="做得到")

seg = np.where(D["date"] < np.datetime64("2022-01-01"), "dev", "val")
u_next = np.r_[M["u_on"][1:], np.nan]


def st(k, g, di):
    if len(k) == 0:
        return None
    x = {c: net(g, c) for c in ("c2", "cf")}
    return {"n": len(k), "days": int(len(np.unique(di))), "gross": _p(g.mean()), **{c: _p(v.mean()) for c, v in x.items()}, **{c + "_day": _p(pd.Series(v).groupby(di).mean().mean()) for c, v in x.items()},
            "cf_t": nw_t(pd.Series(x["cf"]).groupby(di).mean().values)}


names = ["S1stop b+起漲第1根(無量)", "S1h b+起漲第1根", "二階堂B", "二階堂B+指數5日線向上", "張文赫五式", "黃冠凱 平台第一根", "S6 盤整突破前5", "S6+指數、費半5日線"]
liq = {}
for n in names:
    k, g, di = L1.TR[n]
    a = D["adv20"][k]
    o = {}
    for s in ("dev", "val"):
        m = seg[k] == s
        o[s] = {t: st(k[m & q], g[m & q], di[m & q]) for t, q in (("<1億", a < 1e8), ("1~5億", (a >= 1e8) & (a < 5e8)), (">=5億", a >= 5e8))}
        ex = g[m] - u_next[di[m]]
        dm = pd.Series(ex).groupby(di[m]).mean().values
        o[s]["扣同一晚全部股票平均(毛)"] = {"mean": _p(np.nanmean(ex)), "day_mean": _p(np.nanmean(dm))}
        o[s]["一檔占價格"] = _p((tick(D["C"][k][m]) / D["C"][k][m]).mean())
    liq[n] = o
cells = {}
k, g, di = L1.TR["S1claim b"]
for s in ("dev", "val"):
    for t, q in (("創高 vr<2", nh60 & (vr < 2)), ("創高 vr>=2", nh60 & (vr >= 2)), ("沒創高 vr<2", ~nh60 & (vr < 2)), ("沒創高 vr>=2", ~nh60 & (vr >= 2))):
        m = (seg[k] == s) & q[k]
        cells[f"{s} {t}"] = {"n": int(m.sum()), "gross": _p(g[m].mean()), "觸發到收盤": _p((AC[k[m]] / e7[k[m]] - 1).mean()), "鎖住占比": _p((~D["notlu"][k[m]]).mean()), "沒鎖住的收盤到隔天開盤": _p((D["so1"][k] / AC[k] - 1)[m & D["notlu"][k]].mean())}
og = {}
for n in ("橘子 10日跌15", "橘子 10日跌20", "橘子 10日跌25"):
    k, g, di = L1.TR[n]
    for s in ("dev", "val"):
        m = seg[k] == s
        if not m.any():
            continue
        gb = pd.DataFrame({"d": di[m], "x": net(g[m], "c2")}).groupby("d").x.agg(["size", "mean"]).sort_values("size", ascending=False)
        og[f"{s} {n}"] = {"最多的3天": [[str(X["cal"][d])[:10], int(a), _p(b)] for d, (a, b) in zip(gb.index[:3], gb.values[:3])], "扣掉這3天每筆c2": _p(np.average(gb["mean"][3:], weights=gb["size"][3:])) if len(gb) > 3 else None}
comb = {n: {c: nw_t(pd.Series(net(g, c)).groupby(d).mean().values) for c in ("c2", "cf")} for n, (k, g, d) in L.TR.items()}
L.save(out, liquidity=liq, claim_cells=cells, orange=og, combined_t=comb)
