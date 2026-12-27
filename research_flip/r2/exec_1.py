"""exec 甲：B-S、A-S 用 13:24 看得到的資料挑，2024 年還剩多少。規則見 RULES_exec.md。用法：python exec_1.py <db> <root> <out>"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from exec_lib import *  # noqa: E402,F403
from exec_lib import _pc  # noqa: E402

g_ = front(sys.argv[2], (2024,), 20250101)
D, M, X, PR, ok, U, di, um, Q = (g_[k] for k in ("D", "M", "X", "PR", "ok", "U", "di", "um", "Q_"))
assert X["locked"] and pd.DatetimeIndex(X["cal"])[-1] < pd.Timestamp("2025-01-01")
L = Log(D, M, X, "exec")
Y24 = D["date"] >= np.datetime64("2024-01-01")
P, LU = Q.P, D["LU"]
can = U & ~D["ev1"] & Q.has & (P < LU - EPS) & Y24 & np.isfinite(D["so1"])      # 13:24 可以選的
same = ok & Q.has & Y24                                                       # 原做法，但只留有分 K 的
OUT, OV, base = {}, {}, {}


def run(name, sel, buy):
    L.ev(name, sel, entry=None if buy == "收盤" else P * D["F"], keep=True)
    o = full_stats(L, L.TR[name])
    k, g, d = L.TR[name]
    if len(k):
        o["excess_vs_U"] = _pc((g - um[d]).mean())
        o["H1_c2"], o["H2_c2"] = (_pc(net(g[m], "c2").mean()) if m.any() else None for m in (D["date"][k] < np.datetime64("2024-07-01"), D["date"][k] >= np.datetime64("2024-07-01")))
    OUT[name] = o


S = [("B-S", .007, 1), ("B-S", .010, 5), ("A-S", .010, 5)]
for a, th, n in S:
    t = f"{a} >{100*th:.1f}% 最多{n}"
    p = PR[a]
    s0, s1 = topn(D, p, n, ok & Y24 & (p > th)), topn(D, p, n, same & (p > th))
    run(f"{t}｜原本(收盤資訊) 全部", s0, "收盤")
    run(f"{t}｜原本(收盤資訊) 同一批", s1, "收盤")
    for v, q in ((("13:24", Q.p["24"]), ("13:24但量用真的×0.95[診斷]", Q.p["24v"])) if a == "B-S" else (("13:24", p),)):
        s2 = topn(D, q, n, can & (q > th))
        for b in ("收盤", "13:24"):
            run(f"{t}｜{v}資訊 買{b}", s2, b)
        both, k = s1 & s2, np.where(s2)[0]
        r_ = D["so1"] / D["AC"] - 1
        f = lambda m: [int((m & D["notlu"]).sum()), _pc(r_[m & D["notlu"]].mean()) if (m & D["notlu"]).any() else None]  # noqa: E731
        mv = D["C"][k] / P[k] - 1
        dd = pd.Series(mv).groupby(di[k]).mean().values
        d1, d2 = set(di[s1]), set(di[s2])
        OV[f"{t}｜{v}"] = {"原本挑到": int(s1.sum()), "13:24挑到": int(s2.sum()), "兩邊都有": int(both.sum()), "占原本%": round(100 * both.sum() / max(s1.sum(), 1), 1), "占13:24%": round(100 * both.sum() / max(s2.sum(), 1), 1),
                           "出手日 原本/13:24/共同": [len(d1), len(d2), len(d1 & d2)], "都有_[筆,收盤到隔天開盤毛%]": f(both), "只有原本": f(s1 & ~s2), "只有13:24": f(s2 & ~s1),
                           "收盤鎖漲停沒買到": int((s2 & ~D["notlu"]).sum()), "挑完後13:24→收盤": {"mean": _pc(mv.mean()) if len(k) else None, "t": nw_t(dd), "abs": _pc(np.abs(mv).mean()) if len(k) else None},
                           "13:24買比收盤買每筆差(毛%)": _pc(np.nanmean((D["so1"][k] / (P[k] * D["F"][k]) - D["so1"][k] / D["AC"][k])[D["notlu"][k]])) if len(k) else None}
        print(t, v, OV[f"{t}｜{v}"], flush=True)
z = np.isfinite(Q.p["24"]) & np.isfinite(PR["B-S"]) & Y24
dg = {"qc": Q.qc, "U_rows_2024": int((U & Y24).sum()), "usable_pct": round(100 * float((U & Y24 & Q.has).sum() / (U & Y24).sum()), 2), "pred_corr": round(float(np.corrcoef(Q.p["24"][z], PR["B-S"][z])[0, 1]), 3),
      "pred_corr_truevol": round(float(np.corrcoef(Q.p["24v"][z], PR["B-S"][z])[0, 1]), 3), "tx": Q.tx_diag, "feat_corr": Q.feat_diag}
L.R = OUT
L.save(sys.argv[3], period="2024 only", overlap=OV, diag=dg, new_trials=6, diagnostics_trials=4)
print(dg)
