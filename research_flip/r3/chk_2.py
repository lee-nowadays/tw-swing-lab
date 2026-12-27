"""獨立檢查 B2：在 recalc_1.py 的特徵上比 單一模型／8 個平均／EXCL（規則見 RULES_chk.md）。輸出檔名結尾＝base、alt、lean，可用 - 串起來。"""
import json, os, sys, time
import numpy as np, pandas as pd
db, root, out = sys.argv[1:4]
assert os.environ.get("LOCKBOX", "0") != "1"
Q = bool(os.environ.get("QUICK"))
src = open(root + "/research_flip/r2/recalc_1.py", encoding="utf-8").read()


def rep(s, a, b):
    assert s.count(a) == 1, (a, s.count(a))
    return s.replace(a, b)


src = src[:src.index('res = {"variant"')]
src = rep(src, "    M = dict(gap=gap,", "    M = dict(up6=ac / np.r_[np.full(min(6, n), np.nan), ac[:-6]][:n] - 1, up30=ac / np.r_[np.full(min(30, n), np.nan), ac[:-30]][:n] - 1, gap=gap,")
if Q:
    src = src.replace("max_iter=300, learning_rate=.03", "max_iter=15, learning_rate=.3").replace("min_samples_leaf=2000", "min_samples_leaf=200")
BS, SS = .000857 + .0, .000857 + .003                # 6 折手續費；賣方加證交稅
res = {}


def account(g, d, ND, slip):
    r = np.zeros(ND)
    r[d] = (1 + g) * (1 - SS - slip) / (1 + BS + slip) - 1
    return r


def sharpe(x):
    return x.mean(-1) / x.std(-1) * np.sqrt(245)


def boot(a, b, L=10, B=5000):
    n = len(a); s = np.random.default_rng(11).integers(0, n, (B, n // L + 1))
    ix = np.concatenate([(s + j) % n for j in range(L)], 1)[:, :n]
    return round(float((sharpe(a[ix]) <= sharpe(b[ix])).mean()), 4)


for var in os.path.basename(out)[:-5].split("_")[-1].split("-"):
    argv, sys.argv = sys.argv, [sys.argv[0], db, root, f"x_{var}.json"]
    G = {"__name__": "recalc_front"}
    exec(compile(src, "recalc_front", "exec"), G)
    sys.argv = argv
    X, names, D = G["build"]("B")
    gr, trd, ud, yr, ND, CAL = (G[k] for k in ("gr", "tradable", "ud", "yr", "ND", "CAL"))
    UT, HGB, Ridge = G["UT"], G["HistGradientBoostingRegressor"], G["Ridge"]
    hp = dict(max_iter=15, learning_rate=.3, min_samples_leaf=200) if Q else dict(max_iter=300, learning_rate=.03, min_samples_leaf=2000)
    TH = .0002 if Q else .007
    hot = np.nan_to_num(G["M"]["up6"][G["u"]]) > .25
    hot |= np.nan_to_num(G["M"]["up30"][G["u"]]) > 1

    def fit(rs, sample):
        pred = np.full(len(ud), np.nan)
        for y in range(2018, 2025):
            te = yr[ud] == y; cut = np.flatnonzero(yr == y)[0] - 5
            day = np.random.default_rng([9000 + rs, y]).random(ND) < .8 if sample else np.ones(ND, bool)
            tr = trd & (ud < cut) & day[ud]
            t = gr[tr] - UT[ud[tr]]; t = np.clip(t, *np.quantile(t, [.005, .995]))
            m = HGB(max_leaf_nodes=15, l2_regularization=10, early_stopping=False, random_state=rs, **hp).fit(X[tr], t)
            q = np.flatnonzero(np.isfinite(UT) & (np.arange(ND) < cut) & (CAL >= "2015-07-01") & day)
            mu, sd = np.nanmean(D[q], 0), np.nanstd(D[q], 0); sd = np.where(sd > 0, sd, 1)
            z = lambda v: np.nan_to_num(np.clip((v - mu) / sd, -4, 4))
            dd = np.flatnonzero(yr == y); mk = np.full(ND, np.nan)
            mk[dd] = Ridge(alpha=100).fit(z(D[q]), np.clip(UT[q], *np.quantile(UT[q], [.005, .995]))).predict(z(D[dd]))
            pred[te] = m.predict(X[te]) + mk[ud[te]]
        print(var, rs, sample, f"{time.time()-G['T0']:.0f}s", flush=True)
        return pred

    P = {f"全部日子 rs{i}": fit(i, False) for i in ((0, 1) if Q else (0, 1, 2))}
    nb = 3 if Q else 8
    for i in range(1, nb + 1):
        P[f"抽日子{i}"] = fit(i, True)
    P["BAG"] = np.mean([P[f"抽日子{i}"] for i in range(1, nb + 1)], 0)
    seg = {"dev": (yr >= 2018) & (yr <= 2021), "val": (yr >= 2022) & (yr <= 2024), "all": yr >= 2018}
    R, tab = {}, {}
    for n, p in P.items():
        for e in ("", "+EXCL"):
            z = np.flatnonzero(trd & (np.nan_to_num(p, nan=-9) > TH) & (~hot if e else True))
            o = z[np.lexsort((z, -p[z], ud[z]))]; o = o[np.r_[True, np.diff(ud[o]) > 0]] if len(o) else o
            a, a2 = account(gr[o], ud[o], ND, .001), account(gr[o], ud[o], ND, .002)
            R[n + e] = a; tab[n + e] = {}
            for q, s in seg.items():
                x, c = a[s], np.cumprod(1 + a[s]); tr = a[ud[o]][s[ud[o]]]
                tab[n + e][q] = [len(tr), round(100 * float(tr.mean()), 3), round(100 * float(c[-1] ** (245 / len(x)) - 1), 1), round(100 * float((c / np.maximum.accumulate(np.r_[1, c])[1:] - 1).min()), 1), round(float(sharpe(x)), 3), round(100 * float(a2[s].mean()), 4)]
            print(var, n + e, tab[n + e], flush=True)
    one = [f"抽日子{i}" for i in range(1, nb + 1)]
    cmp_ = {}
    for q, s in seg.items():
        S = lambda n: float(sharpe(R[n][s]))
        b0 = "全部日子 rs0"
        cmp_[q] = {"BAG−單一rs0": [round(S("BAG") - S(b0), 3), boot(R["BAG"][s], R[b0][s])], "BAG−8個單一平均": round(S("BAG") - float(np.mean([S(n) for n in one])), 3), "BAG贏幾個單一": int(sum(S("BAG") > S(n) for n in one)),
                   "單一EXCL−單一": [round(S(b0 + "+EXCL") - S(b0), 3), boot(R[b0 + "+EXCL"][s], R[b0][s])], "BAG+EXCL−BAG": [round(S("BAG+EXCL") - S("BAG"), 3), boot(R["BAG+EXCL"][s], R["BAG"][s])],
                   "EXCL有改善的單一": int(sum(S(n + "+EXCL") > S(n) for n in P if n != "BAG")), "單一總數": len(P) - 1}
    res[var] = {"features": len(names), "table": tab, "compare": cmp_}
    G.clear(); del X, D
os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
json.dump({"what": "chk B2", "cols": ["n", "per_trade", "cagr", "mdd", "sharpe", "slip2_day_mean"], **res}, open(out, "w"), ensure_ascii=False, indent=1)
