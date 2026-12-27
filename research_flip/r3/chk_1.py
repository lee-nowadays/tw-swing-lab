"""獨立檢查 B1：換種子（規則見 RULES_chk.md）。"""
from opt_lib import *  # noqa: F403
assert os.environ.get("LOCKBOX", "0") != "1"
g = front(sys.argv[1], "new")
assert g["X"]["locked"] and g["dt"][-1] < pd.Timestamp("2025-01-01")
Q = bool(os.environ.get("QUICK"))
TH = .0002 if Q else .007
YRS = range(2018, 2025)
bk = Book(g, {"dev": (2018, 2021), "val": (2022, 2024)})
f = Fit(g)
P = {"V0": f.run(YRS)[0]}
ns, nf = (4, 2) if Q else (16, 8)
for i in range(1, ns + 1):
    P[f"S{i}"] = f.run(YRS, seed=i)[0]




for i in range(1, nf + 1):
    old = HistGradientBoostingRegressor
    globals_ = sys.modules["opt_lib"].__dict__
    globals_["HistGradientBoostingRegressor"] = lambda i=i, **k: old(**{**k, "random_state": i})
    P[f"F{i}"] = f.run(YRS)[0]
    globals_["HistGradientBoostingRegressor"] = old
h = ns // 2
P["BAG1-8"] = np.mean([P[f"S{i}"] for i in range(1, h + 1)], 0)
P["BAG9-16"] = np.mean([P[f"S{i}"] for i in range(h + 1, ns + 1)], 0)
P["BAG1-16"] = np.mean([P[f"S{i}"] for i in range(1, ns + 1)], 0)
P["FBAG"] = np.mean([P[f"F{i}"] for i in range(1, nf + 1)], 0)
for n, p in P.items():
    bk.add(n, *choose(g, p, th=TH))
    bk.add(n + "+EXCL", *choose(g, p, th=TH, excl=True))
tab = {n: {q: [o[q]["trades"], o[q].get("per_trade"), o[q].get("t"), *(o[q].get("c2", {}).get(x) for x in ("cagr", "mdd", "sharpe")), o[q].get("slip2", {}).get("day_mean")] for q in bk.day} for n, o in bk.R.items()}
sh = lambda a: a.mean(-1) / a.std(-1) * 245 ** .5  # noqa: E731


def pv(a, b, d, L, B=5000):
    n, rng = len(d), np.random.default_rng(77)
    ix = ((rng.integers(0, n, (B, -(-n // L)))[:, :, None] + np.arange(L)) % n).reshape(B, -1)[:, :n]
    x, y = bk.S[a][d], bk.S[b][d]
    return [round(float(sh(x) - sh(y)), 3), round(float((sh(x[ix]) - sh(y[ix]) <= 0).mean()), 4), round(100 * float((x - y).mean()), 4), round(float(((x - y)[ix].mean(1) <= 0).mean()), 4)]


vs = {f"{a} 對 V0 L{L}": {q: pv(a, "V0", d, L) for q, d in bk.day.items()} for a in ("BAG1-8", "BAG9-16", "BAG1-16", "FBAG", "V0+EXCL", "BAG1-8+EXCL", "BAG9-16+EXCL") for L in (5, 10, 20)}
one = [f"S{i}" for i in range(1, ns + 1)] + [f"F{i}" for i in range(1, nf + 1)]
vs1 = {f"{b} 對 {a}": pv(b, a, bk.day["all"], 10) for b in ("BAG1-8", "BAG9-16") for a in one}
vse = {n: pv(n + "+EXCL", n, bk.day["all"], 10) for n in P}
rng, sub = np.random.default_rng(5), {q: [] for q in bk.day}
one_sh = {n: {q: float(sh(bk.S[n][d])) for q, d in bk.day.items()} for n in one}
for _ in range(10 if Q else 200):
    c = rng.choice(np.arange(1, ns + 1), h, replace=False)
    k, w = choose(g, np.mean([P[f"S{i}"] for i in c], 0), th=TH)
    r = np.bincount(g["di"][k], weights=w * net(g["raw"][k], "c2"), minlength=g["T"])
    for q, d in bk.day.items():
        sub[q].append((float(sh(r[d])), float(sh(r[d])) - np.mean([one_sh[f"S{i}"][q] for i in c])))
qs = {q: {"夏普 5/25/50/75/95": np.round(np.quantile([a for a, _ in v], [.05, .25, .5, .75, .95]), 3).tolist(), "減單一平均": np.round(np.quantile([b for _, b in v], [.05, .25, .5, .75, .95]), 3).tolist(),
          "比 V0 高的比例": round(float(np.mean([a > sh(bk.S["V0"][bk.day[q]]) for a, _ in v])), 3)} for q, v in sub.items()}
T, di = g["T"], g["di"]
pick = lambda p: np.bincount(di[(k := choose(g, p, th=TH)[0])], weights=k + 1, minlength=T)[bk.day["all"]]  # noqa: E731
same = {n: round(float((pick(P[n]) == pick(P["V0"])).mean()), 3) for n in P}
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump({"what": "chk B1", "cols": ["n", "per_trade", "t", "cagr", "mdd", "sharpe", "slip2_day_mean"], "table": tab, "vs_V0": vs, "vs_single": vs1, "excl_gain": vse, "subsets": qs, "same_pick_as_V0": same, "seconds": round(time.time() - T0)}, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
