"""minute_1 的事後拆解（規則見 RULES_minute.md「追加描述」）。不加新設定。"""
import contextlib
import io
import json
import os
import sys

OUT = sys.argv[3]
sys.argv[3] = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "m1_tmp.json")
with contextlib.redirect_stdout(io.StringIO()):
    exec(compile(open(sys.argv[2] + "/research_flip/r2/minute_1.py").read(), "minute_1.py", "exec"))
W = {"limit_queue": {}, "concentration": {}}
px = np.where(np.isfinite(BC), BC, 0)
for h in HS[1:]:
    j = h - 9
    k = np.where(okr & (P[h] >= LU - EPS))[0]
    cert = (np.fmin.reduce(BL[k][:, j:], axis=1) < LU[k] - EPS) | ~lockd[k]
    aft = (BV[k][:, j:] * px[k][:, j:]).sum(1)
    x, g = aft / D["adv20"][k], ret_lu[k]
    nv = np.where(~cert)[0]
    if len(nv) < 4:
        continue
    qs = np.quantile(x[nv], [.25, .5, .75])
    b = np.searchsorted(qs, x[nv], side="right")
    o = {"n_never_opened": int(len(nv)), "after_order_turnover_NTD_median": round(float(np.median(aft[nv]))), "after_lt_1M_NTD_pct": round(100 * float((aft[nv] < 1e6).mean()), 1)}
    for v in range(4):
        s = nv[b == v]
        o[f"Q{v+1}"] = {"n": int(len(s)), "after/adv20_median": round(float(np.median(x[s])), 4), "after_NTD_median": round(float(np.median(aft[s]))), "gross": _p(g[s].mean()), "t": tcl(g[s], di[k][s]), "c2_win": round(100 * float((net(g[s], "c2") > 0).mean()), 1)}
    for nme, lim in (("sure+Q4", 3), ("sure+Q3Q4", 2)):
        s = np.r_[np.where(cert)[0], nv[b >= lim]]
        c = net(g[s], "c2")
        o[nme] = {"n": int(len(s)), "days": int(len(np.unique(di[k][s]))), "gross": _p(g[s].mean()), "c2": _p(c.mean()), "c2_t": tcl(c, di[k][s]), "c3": _p(net(g[s], "c3").mean()), "c2_win": round(100 * float((c > 0).mean()), 1), "H1_c2": _p(c[~half[k][s]].mean()), "H2_c2": _p(c[half[k][s]].mean())}
    W["limit_queue"][lab[h]] = o
aug = (D["date"] >= np.datetime64("2024-08-01")) & (D["date"] < np.datetime64("2024-09-01"))
sets = {"誠實S1 買收盤": (hon["S1"], "C", "O"), "誠實S2 買收盤": (hon["S2"], "C", "O"), "誠實S2 買13:24": (hon["S2"], "24", "O"), "誠實S4 買收盤": (hon["S4"], "C", "O"), "S5 買收盤": (top, "C", "O"), "全部股票 買收盤": (al, "C", "O"),
        "當時強勢 買12:00": (grp(12)["當時強勢"], 12, "O"), "當時突破 買13:00": (grp(13)["當時突破"], 13, "O"), "當時拉回 買10:00": (grp(10)["當時拉回"], 10, "O"), "Z2": (Z["Z2 漲5%近高 不看量"], "C", "O")}
for a, (s, en, ex) in sets.items():
    k, g = pick(s, en, ex)
    d = di[k]
    c, cf = net(g, "c2"), net(g, "cf")
    tot = pd.Series(g).groupby(d).sum().sort_values(ascending=False)
    m5, na = ~np.isin(d, tot.index[:5]), ~aug[k]
    W["concentration"][a] = {"n": int(len(k)), "gross": _p(g.mean()), "cf": _p(cf.mean()), "cf_t": tcl(cf, d), "c1_t": tcl(net(g, "c1"), d), "ex_Aug": [int(na.sum()), _p(g[na].mean()), _p(c[na].mean())], "ex_top5days": [int(m5.sum()), _p(g[m5].mean()), _p(c[m5].mean())],
                             "max_trades_one_day": int(pd.Series(d).value_counts().iloc[0])}
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump({"tag": "minute_3", "locked": True, "note": "事後拆解，不加設定", "results": W}, open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps(W, ensure_ascii=False, indent=1))
