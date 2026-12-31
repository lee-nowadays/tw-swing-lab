"""獨立檢查 2：自己重寫的選股、模擬，跟 out/ 的結果比；再算修正後（真正成分股區間、破產真的歸零、拿掉錯公司）的樣子。"""
import json, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, "research_us_long_hold/check"); from mine import *
D, OUT = sys.argv[1], sys.argv[2]; R = {}; t00 = time.time(); RULE = {"P1": "P1 賺錢穩", "P2": "P2 便宜", "P3": "P3 好又便宜", "P4": "P4 成長", "P5": "P5 最大20家"}
J = pd.read_csv(f"{B}/out/picks_june.csv"); U = pd.read_csv(f"{B}/out/picks_used.csv"); O = json.load(open(f"{B}/out/run.json")); NR = int(os.environ.get("NR", 2000))
def rnd(w, RR, tabs, days, new, rng, nr):
    ents = [e for e in w.ents if e in RR]; ix = {e: i for i, e in enumerate(ents)}; seg = [(int(np.searchsorted(w.cal, d)) + 1, int(np.searchsorted(w.cal, days[q + 1])) + 1 if q + 1 < len(days) else w.n - 1) for q, d in enumerate(days)]
    LR = np.array([np.log1p(np.nan_to_num(np.where(np.arange(w.n) > w.end[e], 0, RR[e]) if w.end[e] is not None else RR[e])) for e in ents]).cumsum(axis=1)
    pools = [np.array([ix[e] for e in tabs[d].index if w.can(RR, e, a, d, "b")]) for d, (a, b) in zip(days, seg)]; out = np.empty(nr)
    for z in range(nr):
        V, hold, wt = 1 - .0015, np.array([], int), {}
        for P, k, (a, b) in zip(pools, new, seg):
            hold = hold[np.isin(hold, P)]; hold = rng.permutation(hold)[:20 - k]; c = np.setdiff1d(P, hold); hold = np.r_[hold, rng.choice(c, 20 - len(hold), replace=False)].astype(int)
            V *= 1 - .00105 * sum(abs((.05 if h in hs else 0) - wt.get(h, 0)) for hs in [set(hold.tolist())] for h in hs | set(wt)); g = np.exp(LR[hold, b] - LR[hold, a]); V *= g.mean(); wt = dict(zip(hold.tolist(), g / g.sum()))
        out[z] = (V * (1 - .00105) * (1 - .0015)) ** (252 / (w.n - 1 - seg[0][0])) - 1
    return out
def rnd1(w, RR, tab, d, rng, nr, t1=None):
    t0 = int(np.searchsorted(w.cal, d)) + 1; t1 = w.n - 1 if t1 is None else t1; g = np.array([w.nav(RR, e, t0, t1, "spy")[-1] for e in tab.index if w.can(RR, e, t0, d, "b")]); f = np.array([g[rng.permutation(len(g))[:20]].mean() for _ in range(nr)]); return (f * ((1 - .00105) * (1 - .0015)) ** 2) ** (252 / (t1 - t0)) - 1
def holm(p):
    o = sorted(p, key=p.get); c = 0; z = {}
    for i, k in enumerate(o): c = max(c, min(1, p[k] * (len(o) - i))); z[k] = round(c, 4)
    return z
def boot(v, b, rng):
    x = np.diff(np.log(v / b)[::21]); n = len(x); k = -(-n // 12); s = rng.integers(0, n, (2000, k)); a = np.array([np.concatenate([x[(i + np.arange(12)) % n] for i in q])[:n].mean() * 12 for q in s]); return [round(float(z), 4) for z in np.expm1(np.quantile(a, [.025, .5, .975]))]
for name, kw, pk in (("照原樣", dict(true_mem=False, fix_co=False), dict(path="min", broke="theirs")), ("修正後", dict(true_mem=True, fix_co=True), dict(path="ps", broke="real"))):
    if os.environ.get("ONLY", name) != name: continue
    w = W(D, **kw); nm = lambda e: "/".join(sorted(set(w.E[e].ticker)))  # noqa: E731,B023
    d6 = w.days("05"); tabs = {d: w.table(d) for d in d6}; RK = {d: w.rank(t) for d, t in tabs.items()}; q = R[name] = {"n_table": {d[:4]: len(t) for d, t in tabs.items()}, "sym": len(w.sym)}; print(name, "tables", round(time.time() - t00))
    if name == "照原樣":
        mt = pd.read_csv(f"{B}/out/match.csv"); th = {}
        for e, g in mt[mt.ok].groupby("ent"): th[e] = g.sort_values("inside", ascending=False, kind="stable").sym.iloc[0]
        q["sym_diff"] = [(nm(e), th.get(e), w.sym.get(e)) for e in w.E if th.get(e) != w.sym.get(e)]
        q["ratio_odd"] = [(nm(e), y, z) for (e, y), z in w.ratio.items() if w.sym.get(e) == y and len(z) >= 2 and (max(z) > 1.6 * np.median(z) or min(z) < np.median(z) / 1.6)]
        df = {}
        for d in d6:
            for r in RULE:
                a = [nm(e) for e in RK[d][r][:20]]; b = list(J[(J.day == d) & (J.rule == RULE[r])].sort_values("rank").ticker); hu = U[(U.day == d) & (U.rule == RULE[r]) & (U.hold == "H1")].ticker.tolist()
                x = {"same": len(set(a) & set(b)), "mine_only": [(z, a.index(z) + 1) for z in a if z not in b], "theirs_only": [z for z in b if z not in a]}
                if hu: x["vs_used_H1"] = [sorted(set(a) - set(hu)), sorted(set(hu) - set(a))]
                df[f"{d} {r}"] = x
        q["picks"] = df
        inv = {nm(e): e for e in w.E}; det = {}
        for d in d6[:3] + d6[7:9] + d6[-2:]:
            for r in RULE:
                x = df[f"{d} {r}"]
                for z in [i[0] for i in x["mine_only"]] + x["theirs_only"]:
                    e = inv[z]
                    if e in tabs[d].index: v = tabs[d].loc[e]; det[f"{d} {z}"] = {k: (float(f"{v[k]:.4g}") if not isinstance(v[k], str) else v[k]) for k in ("fy", "ni0", "ep", "eps", "flt", "sh", "px")}
        q["detail"] = det
    q["bench"] = {y: w.st(int(np.searchsorted(w.cal, d6[0])) + 1, w.etf(y, int(np.searchsorted(w.cal, d6[0])) + 1)) for y in ("SPY", "QQQ", "RSP")}; t6 = int(np.searchsorted(w.cal, d6[0])) + 1; sp = w.etf("SPY", t6); q["combo"] = {}; rng = np.random.default_rng(7); PS = {}
    MM = {m: w.days(m) for m in ("08", "11", "02")}; MT = {d: w.rank(w.table(d)) for m in MM for d in MM[m]}; print("months", round(time.time() - t00))
    for mode in "abc":
        RR = w.paths(mode, **pk)
        all_ = {d: {"X": list(tabs[d].index)} for d in d6}; mem_ = {d: {"X": w.members(d)} for d in d6}
        def eq(rk):
            V = 1 - .0015; hold = {}; vs = []
            for i, d in enumerate(d6):
                t0 = int(np.searchsorted(w.cal, d)) + 1; t1 = int(np.searchsorted(w.cal, d6[i + 1])) + 1 if i + 1 < len(d6) else w.n - 1; ks = [e for e in rk[d]["X"] if w.can(RR, e, t0, d, mode)]; P = np.array([w.nav(RR, e, t0, t1, "cash") for e in ks]); tg = dict.fromkeys(ks, 1 / len(ks)); V *= 1 - .00105 * sum(abs(tg.get(e, 0) - hold.get(e, 0)) for e in set(tg) | set(hold)); v = V * P.mean(axis=0); hold = dict(zip(ks, P[:, -1] / P[:, -1].sum())); V = v[-1]; vs.append(v if i == 0 else v[1:])
            return w.st(t6, np.concatenate(vs))
        q["bench"][f"等權重有財報（{mode}）"] = eq(all_); q["bench"][f"等權重全部成分股（{mode}）"] = eq(mem_)
        for r in RULE:
            c = q["combo"].setdefault(r, {"H1": {}, "H2": {}}); t0, v, k = w.h1(RR, RK[d6[0]][r], d6[0], mode); c["H1"][mode] = w.st(t0, v); t0, v2, S, new = w.h2(RR, RK, d6, r, mode); c["H2"][mode] = w.st(t0, v2)
            if mode != "b": continue
            c["H1"]["picks"] = {nm(e): [int(e in w.sym), round(float(w.nav(RR, e, t0, w.n - 1, "spy")[-1]), 3)] for e in k}; c["H1"]["ci"], c["H2"]["ci"] = boot(v, sp, rng), boot(v2, sp, rng); win = []
            for d in [x for x in d6 if x < "2021-07"]:
                a = int(np.searchsorted(w.cal, d)) + 1; b = int(np.searchsorted(w.cal, (pd.Timestamp(w.cal[a]) + pd.DateOffset(years=5)).strftime("%Y-%m-%d"))); _, x, _ = w.h1(RR, RK[d][r], d, "b", b); y = w.etf("SPY", a, b); win.append([d[:4], round(float(x[-1] ** (252 / (b - a)) - 1), 4), round(float(y[-1] ** (252 / (b - a)) - 1), 4)])
            c["H1"]["win5"] = [sum(a > b for _, a, b in win), win]; c["H2"]["months"] = {}
            for m, ds in MM.items(): t0m, vm, _, _ = w.h2(RR, MT, ds, r, "b"); y = w.etf("SPY", t0m); c["H2"]["months"][m] = [round(float(z[-1] ** (252 / (len(z) - 1)) - 1), 4) for z in (vm, y)]
            f = rnd(w, RR, tabs, d6, new, rng, NR); PS[r, "H2"] = (1 + (f >= c["H2"]["b"]["cagr"]).sum()) / (NR + 1); c["H2"]["rand"] = [round(float(z), 4) for z in np.quantile(f, [.05, .5, .95])]
        if mode == "b":
            f = rnd1(w, RR, tabs[d6[0]], d6[0], rng, 5000); q["random_H1_p995"] = round(float(np.quantile(f, .995)), 4); q["random_H1"] = [round(float(z), 4) for z in np.quantile(f, [.05, .5, .95])] + [round(float((f > q["bench"]["SPY"]["cagr"]).mean()), 3)]
            tx = tabs[d6[0]].drop(index=[e for e in tabs[d6[0]].index if nm(e) == "NVDA"]); fx = rnd1(w, RR, tx, d6[0], rng, 5000); q["random_H1_noNVDA"] = [round(float(z), 4) for z in np.quantile(fx, [.05, .5, .95, .995])] + [round(float((fx > q["bench"]["SPY"]["cagr"]).mean()), 3)]; q["p_H1_noNVDA"] = {r: round(float((1 + (fx >= q["combo"][r]["H1"]["b"]["cagr"]).sum()) / 5001), 4) for r in RULE}; q["top_mult"] = sorted(((nm(e), round(float(w.nav(RR, e, t6, w.n - 1, "spy")[-1]), 1)) for e in tabs[d6[0]].index if w.can(RR, e, t6, d6[0], "b")), key=lambda x: -x[1])[:12]
            for r in RULE: PS[r, "H1"] = (1 + (f >= q["combo"][r]["H1"]["b"]["cagr"]).sum()) / 5001
            q["missing_path"] = {}
            for d in d6:
                a = int(np.searchsorted(w.cal, d)) + 1
                for r in RULE:
                    for e in RK[d][r][:20]:
                        if e in w.sym or f"{nm(e)}" in q["missing_path"]: continue
                        en = w.end[e]; z = w.nav(RR, e, a, en if en else w.n - 1, "cash")[-1]; q["missing_path"][nm(e)] = [d, w.cal[en] if en else None, w.fate[e], round(float(z), 3), round(float(np.prod(1 + w.px["SPY"][1][a + 1:(en or w.n - 1) + 1])), 3), [[x[0], round(x[1] / x[3], 2)] for x in w.ps.get(e, [])]]
        print(mode, round(time.time() - t00))
    H = holm({f"{a} {b}": float(p) for (a, b), p in PS.items()})
    for (a, b), p in PS.items(): q["combo"][a][b]["p"], q["combo"][a][b]["p_holm"] = round(float(p), 4), H[f"{a} {b}"]
    # 推價法準不準：拿有真股價的公司來試
    q["est_check"] = {}
    for path in ("min", "ps"):
        z = []; tot = []
        for e, y in w.sym.items():
            r = w.px[y][1]; acc = [0, 0, 0]
            for (d0, f0, _, s0), (d1, f1, _, s1) in zip(w.ps.get(e, []), w.ps.get(e, [])[1:]):
                i, j = np.searchsorted(w.cal, d0), np.searchsorted(w.cal, d1)
                if j - i < 100 or d0 < "2011-05-01" or j >= w.n or not np.isfinite(r[i + 1:j + 1]).all() or not any(a <= d0 <= b for a, b in w.mem[e]): continue
                g, h = np.log(f1 / f0), np.log(s1 / s0); x = (g - h if abs(g - h) <= abs(g) else g) if path == "min" else (g if abs(h) > .3 and abs(g) < abs(g - h) else g - h); x += .014 * (j - i) / 252; y_ = np.log1p(r[i + 1:j + 1]).sum(); z.append((x, y_, j - i)); acc = [acc[0] + x, acc[1] + y_, acc[2] + j - i]
            if acc[2] > 1000: tot.append((acc[0] - acc[1]) * 252 / acc[2])
        z = np.array(z); q["est_check"][path] = {"n": len(z), "每年推估": round(float(z[:, 0].sum() / z[:, 2].sum() * 252), 4), "每年實際": round(float(z[:, 1].sum() / z[:, 2].sum() * 252), 4), "算術平均差": round(float((np.exp(z[:, 0]) - np.exp(z[:, 1])).mean()), 4), "相關": round(float(np.corrcoef(z[:, 0], z[:, 1])[0, 1]), 3), "每家每年差_中位": round(float(np.median(tot)), 4), "p10p90": [round(float(x), 4) for x in np.quantile(tot, [.1, .9])]}
json.dump(R, open(OUT, "w"), ensure_ascii=False, separators=(",", ":")); print(round(time.time() - t00))
for k, v in R.items(): print(k, v["bench"], {r: {h: [c[h][m]["cagr"] for m in "abc"] + [c[h]["p"], c[h]["p_holm"]] for h in c} for r, c in v["combo"].items()}, v["est_check"])
