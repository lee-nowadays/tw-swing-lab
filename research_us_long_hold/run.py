"""主回測（個股）。照 SPEC.md。用法：python -u run.py <data> <out.json>。只輸出彙總數字和選股名單。"""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, "research_us_long_hold"); from lh import *
D, OUT = sys.argv[1], sys.argv[2]; X = Data(D); cal = X.cal; T_ = len(cal); od = os.path.dirname(OUT)
NR = int(os.environ.get("NRAND", 1000)); N = 20
START, SPLITD, ENDD = "2011-06", "2019-05-31", cal[-1]
me = pd.Series(cal).groupby(pd.Series(cal).str[:7]).max()
COST = {"main": dict(st=.00105, etf=.00085, fx=.0015), "stress": dict(st=.0035, etf=.0026, fx=.0015)}
spy = X.R["SPY"].fillna(0).to_numpy()
i0 = cal.searchsorted("2011-05-01")

# ---- 選股表（6、9、12、3 月起點；5、8、11、2 月底選）----
DAYS = {m: [me[f"{y}-{mm}"] for y in range(2011, 2028) if f"{y}-{mm}" in me.index and (f"{y}-{mm}" >= "2011-05") and me[f"{y}-{mm}"] < cal[-20]] for m, mm in ((6, "05"), (9, "08"), (12, "11"), (3, "02"))}
TAB = {d: X.table(d) for m in DAYS for d in DAYS[m]}
RK = {d: X.ranks(t) for d, t in TAB.items()}; RULES = list(next(iter(RK.values())))
print("tables", len(TAB))

# ---- 報酬矩陣 ----
ents = X.ents; col = {e: i for i, e in enumerate(ents)}; n = len(ents)
RA = np.full((T_, n), np.nan)
for e, y in X.sym.items(): RA[:, col[e]] = X.R[y].to_numpy()
MEM = np.zeros((T_, n), bool)
for e, g in X.eM.items():
    for a, b in zip(g["from"], g["to"]): MEM[cal.searchsorted(a):cal.searchsorted(b, side="right"), col[e]] = True
u = np.where(MEM & np.isfinite(RA) & (np.abs(np.nan_to_num(RA)) < 1), RA, np.nan); ok = np.isfinite(u).any(1); POOL = np.zeros(T_); POOL[ok] = np.nanmean(u[ok], 1)   # 股票池當天平均（補洞用）

def build(mode, after):
    """mode a/b/c；after：公司結束後放 SPY 還是現金。回傳日報酬矩陣和『有沒有真實股價』。"""
    R = np.full((T_, n), np.nan); aft = spy if after == "spy" else np.zeros(T_)
    for e in ents:
        k = col[e]
        if e in X.sym:
            c = X.C[X.sym[e]].to_numpy(); fin = np.flatnonzero(np.isfinite(c)); a, b = fin[0], fin[-1]; r = np.nan_to_num(RA[:, k]).copy(); r[:a + 1] = np.nan
            if b < T_ - 5: r[b + 1:] = aft[b + 1:]
            R[:, k] = r; continue
        if mode == "a": continue
        r = POOL.copy(); fl = X.FL.get(e); div = .014 / 252
        if fl is not None and len(fl) >= 2:
            v, s, dd = fl["float"].to_numpy(), fl["sh"].to_numpy(), [cal.searchsorted(x) for x in fl["d"]]
            for j in range(1, len(v)):
                if dd[j] - dd[j - 1] < 100 or dd[j - 1] >= T_: continue
                g = np.log(v[j] / v[j - 1]); h = np.log(s[j] / s[j - 1]); q = g - h if abs(g - h) <= abs(g) else g
                r[dd[j - 1] + 1:dd[j] + 1] = np.exp(q / (dd[j] - dd[j - 1])) - 1 + div
        f = X.F.get(e); lf = f.filed.max() if f is not None else X.last[e]; lm = X.last[e]
        end = lm if lf <= (pd.Timestamp(lm) + pd.Timedelta(days=200)).strftime("%Y-%m-%d") else (pd.Timestamp(lf) + pd.Timedelta(days=60)).strftime("%Y-%m-%d")
        bk = next((BROKE[t] for t in X.eM[e].ticker if t in BROKE), None) if X.fate[e] == "B" else None
        if bk:
            end = bk
            if fl is not None: z = fl[(fl["d"] <= bk) & (fl["sd"] <= bk)]["d"]; r = np.where(np.arange(T_) > cal.searchsorted(z.iloc[-1] if len(z) else bk), 0.0, r)
        b = min(cal.searchsorted(end), T_ - 1)
        if mode == "c": r = r - .10 / 252
        if b < T_ - 5:
            fate = X.fate[e]; term = -.95 if fate == "B" else (.20 if mode == "b" and fate == "A" else 0.0)
            r[b] = (1 + r[b]) * (1 + term) - 1; r[b + 1:] = aft[b + 1:]
        R[:, k] = r
    return R
BROKE = {"ANR": "2015-08-03", "BBBY": "2023-04-23", "BIG": "2024-09-09", "BTU": "2016-04-13", "CHK": "2020-06-29", "DF": "2019-11-12", "DNR": "2020-07-31", "DO": "2020-04-27", "ENDP": "2022-08-17", "ESV": "2020-08-20",
         "FTR": "2020-04-15", "JCP": "2020-05-18", "MNK": "2020-10-13", "NE": "2020-08-03", "RSH": "2015-02-05", "SHLD": "2018-10-15", "SIVB": "2023-03-10", "SBNY": "2023-03-10", "FRC": "2023-05-01", "WFR": "2016-04-21", "WIN": "2019-02-25"}      # 破產日（檢查後加）：之後新公司的市值不算給舊股東
CUM = {}
for mode in "abc":
    for after in ("spy", "cash"):
        R = build(mode, after); L = np.log1p(np.clip(np.nan_to_num(R), -.9999, None)); CUM[mode, after] = (np.cumsum(L, 0), np.isfinite(R))
SPYL = np.cumsum(np.log1p(spy))

def ix(day): return cal.get_loc(day)
def cands(day, rule, mode):
    L = RK[day][rule]; t = ix(day) + 1; F = CUM[mode, "spy"][1]
    return [e for e in L if F[t, col[e]] and (mode != "a" or e in X.sym)] if mode != "a" else [e for e in L if e in X.sym and np.isfinite(X.C[X.sym[e]].iloc[t])]
def pool(day, mode):
    T = TAB[day]; t = ix(day) + 1; F = CUM[mode, "spy"][1]
    return np.array([col[e] for e in T.index if F[t, col[e]] and (mode != "a" or (e in X.sym and np.isfinite(X.C[X.sym[e]].iloc[t])))])
def seg(C, t0, t1, ks): return np.exp(C[t0:t1 + 1][:, ks] - C[t0, ks])       # t0 收盤買 → 每天的倍數
def h1(ks, day, mode, end=None, cost="main"):
    t0 = ix(day) + 1; t1 = T_ - 1 if end is None else end; c = COST[cost]
    v = seg(CUM[mode, "spy"][0], t0, t1, ks).mean(1) * (1 - c["st"]) * (1 - c["fx"]); v = v.copy(); v[-1] *= (1 - c["st"]) * (1 - c["fx"]); return t0, v
def h2(sets, days, mode, cost="main", trace=False):
    c = COST[cost]; C = CUM[mode, "cash"][0]; out = []; V = 1 - c["fx"]; w = {}; turn = 0
    for q, (d, ks) in enumerate(zip(days, sets)):
        t0 = ix(d) + 1; t1 = ix(days[q + 1]) + 1 if q + 1 < len(days) else T_ - 1
        tgt = {k: 1 / len(ks) for k in ks}; dv = sum(abs(tgt.get(k, 0) - w.get(k, 0)) for k in set(tgt) | set(w)); turn += dv / 2; V *= 1 - dv * c["st"]
        S = seg(C, t0, t1, ks); v = V * S.mean(1); out.append(v if q == 0 else v[1:]); tot = S[-1].sum(); w = {k: S[-1, i] / tot for i, k in enumerate(ks)}; V = v[-1]
        if q > 0: out[-2][-1] = out[-2][-1]
    v = np.concatenate(out); v[-1] *= (1 - c["st"]) * (1 - c["fx"]); return ix(days[0]) + 1, v, turn / (len(v) / 252)
def h2sets(rule, days, mode, nn=N):
    held, S, rep = [], [], []
    for d in days:
        L = cands(d, rule, mode); top = set(L[:2 * nn]); keep = [e for e in held if e in top][:nn]; new = [e for e in L if e not in keep][:nn - len(keep)]
        rep.append(len(new)); held = keep + new; S.append([col[e] for e in held])
    return S, rep
def etf(sym, t0, t1, cost="main"):
    c = COST[cost]; r = X.R[sym].fillna(0).to_numpy(); v = np.exp(np.cumsum(np.log1p(r))[t0:t1 + 1] - np.cumsum(np.log1p(r))[t0]) * (1 - c["etf"]) * (1 - c["fx"]); v = v.copy(); v[-1] *= (1 - c["etf"]) * (1 - c["fx"]); return v
def cagr(v, w0=1.0): return (v[-1] / w0) ** (252 / (len(v) - 1)) - 1
def stats(t0, v):
    w = np.r_[1.0, v[1:]]; pk = np.maximum.accumulate(w); dd = w / pk - 1; under = np.flatnonzero(w >= pk); gaps = np.diff(np.r_[under, len(w) - 1]); sp = ix(SPLITD); o = {"cagr": cagr(v), "mdd": dd.min(), "under_yrs": gaps.max() / 252, "mult": v[-1]}
    if t0 < sp < t0 + len(v) - 1: j = sp - t0; o["front"] = w[j] ** (252 / j) - 1; o["back"] = (w[-1] / w[j]) ** (252 / (len(w) - 1 - j)) - 1
    yy = pd.Series(w, index=cal[t0:t0 + len(w)]); g = yy.groupby(yy.index.str[:4]).last(); o["years"] = {k: round(float(x), 4) for k, x in (g / g.shift(1).fillna(1.0) - 1).items()}
    return {k: (x if isinstance(x, dict) else round(float(x), 4)) for k, x in o.items()}
rng = np.random.default_rng(0)
def boot(v, b):
    m = pd.Series(np.log(np.maximum(v, 1e-12) / np.maximum(b, 1e-12))[::21]).diff().dropna().to_numpy(); L = len(m); nb = int(np.ceil(L / 12)); s = rng.integers(0, L, (2000, nb)); idx = (s[:, :, None] + np.arange(12)) % L
    a = m[idx].reshape(2000, -1)[:, :L].mean(1) * 12; return [round(float(x), 4) for x in np.quantile(np.expm1(a), [.025, .5, .975])]

RES = {"days": {m: [DAYS[m][0], DAYS[m][-1], len(DAYS[m])] for m in DAYS}, "end": ENDD, "bench": {}, "combo": {}}
D6 = DAYS[6]; t6 = ix(D6[0]) + 1
for s in ("SPY", "QQQ", "RSP"): RES["bench"][s] = {"main": stats(t6, etf(s, t6, T_ - 1)), "stress": stats(t6, etf(s, t6, T_ - 1, "stress"))}
for m in DAYS: t = ix(DAYS[m][0]) + 1; RES["bench"]["SPY"][f"start{m}"] = round(float(cagr(etf("SPY", t, T_ - 1))), 4)
SP6 = etf("SPY", t6, T_ - 1)
# 全部一起買
for mode in "abc":
    S = [list(pool(d, mode)) for d in D6]; _, v, tn = h2(S, D6, mode); RES["bench"][f"等權重全部（{mode}）"] = stats(t6, v) | {"turn": round(tn, 3)}
# 給 RSP 比偏差：全部成分股（不要求財報）等權重
def allmem(d): t = ix(d) + 1; return [col[e] for e in X.members(d) if e in X.sym and np.isfinite(X.C[X.sym[e]].iloc[t])]
_, v, _ = h2([allmem(d) for d in D6], D6, "a"); RES["bench"]["全部成分股等權重（a，對 RSP）"] = stats(t6, v)
STARTS = [d for d in D6 if d < "2021-07"]
def fwd(ks, d, yrs, mode="b"):
    t0 = ix(d) + 1; tgt = (pd.Timestamp(cal[t0]) + pd.DateOffset(years=yrs)).strftime("%Y-%m-%d")
    if tgt > ENDD: return None
    t1 = cal.searchsorted(tgt); _, v = h1(ks, d, mode, t1); return float(cagr(v)), float(cagr(etf("SPY", t0, t1)))
# 隨便挑
def rand_h1(d, mode, end=None, nn=N, nr=NR, drop=None):
    P = pool(d, mode); P = P[P != drop]; t0 = ix(d) + 1; t1 = T_ - 1 if end is None else end; g = np.exp(CUM[mode, "spy"][0][t1, P] - CUM[mode, "spy"][0][t0, P]); c = COST["main"]
    pick = np.argsort(rng.random((nr, len(P))), axis=1)[:, :nn]; f = g[pick].mean(1) * ((1 - c["st"]) * (1 - c["fx"])) ** 2; return f ** (252 / (t1 - t0)) - 1
RH1 = rand_h1(D6[0], "b")
RH1N = rand_h1(D6[0], "b", drop=next(col[e] for e in ents if "NVDA" in set(X.eM[e].ticker)))
RES["random_H1"] = {q: round(float(np.quantile(RH1, p)), 4) for q, p in (("p5", .05), ("p50", .5), ("p95", .95))} | {"beat_spy": round(float((RH1 > cagr(SP6)).mean()), 3)}
def rand_h2(rep, days, mode, nr=NR):
    out = np.empty(nr); Ps = [pool(d, mode) for d in days]
    for z in range(nr):
        held, S = [], []
        for P, k in zip(Ps, rep):
            ps = set(P.tolist()); held = [h for h in held if h in ps]; drop = max(0, len(held) - (N - k))
            if drop: held = list(rng.permutation(held)[drop:])
            c = P[~np.isin(P, held)]; held = [int(x) for x in held] + [int(x) for x in rng.choice(c, N - len(held), replace=False)]; S.append(held)
        c = COST["main"]; V = 1 - c["fx"]; w = {}; C = CUM[mode, "cash"][0]
        for q, ks in enumerate(S):
            t0 = ix(days[q]) + 1; t1 = ix(days[q + 1]) + 1 if q + 1 < len(days) else T_ - 1; g = np.exp(C[t1, ks] - C[t0, ks]); s0 = set(ks) | set(w)
            V *= 1 - sum(abs((1 / N if k in ks else 0) - w.get(k, 0)) for k in s0) * c["st"]; V *= g.mean(); w = {k: x / g.sum() for k, x in zip(ks, g)}
        out[z] = (V * (1 - c["st"]) * (1 - c["fx"])) ** (252 / (T_ - 1 - (ix(days[0]) + 1))) - 1
    return out
names = lambda e: "/".join(sorted(set(X.eM[e].ticker)))  # noqa: E731
picks = []
for r in RULES:
    o = {}
    for mode in "abc":
        ks = [col[e] for e in cands(D6[0], r, mode)[:N]]; t0, v = h1(ks, D6[0], mode); o.setdefault("H1", {})[mode] = stats(t0, v)
        S, rep = h2sets(r, D6, mode); t0, v2, tn = h2(S, D6, mode); o.setdefault("H2", {})[mode] = stats(t0, v2) | {"turn": round(tn, 3)}
        if mode == "b": KS, SS, RP, VB1, VB2 = ks, S, rep, v, v2
    o["H1"]["stress"] = stats(*h1(KS, D6[0], "b", cost="stress")); t0, v, _ = h2(SS, D6, "b", "stress"); o["H2"]["stress"] = stats(t0, v)
    o["H1"]["missing_picks"] = sum(ents[k] not in X.sym for k in KS); o["H2"]["missing_picks"] = [sum(ents[k] not in X.sym for k in s) for s in SS]; o["H2"]["new"] = RP
    o["H1"]["ci_vs_spy"], o["H2"]["ci_vs_spy"] = boot(VB1, SP6), boot(VB2, SP6)
    # 起點
    for yrs in (5, 10):
        z = {d[:4]: fwd([col[e] for e in cands(d, r, "b")[:N]], d, yrs) for d in STARTS}; z = {k: [round(a, 4) for a in x] for k, x in z.items() if x}
        o["H1"][f"starts{yrs}"] = z; o["H1"][f"win{yrs}"] = [sum(a > b for a, b in z.values()), len(z)]
    st = {}
    for m in DAYS: S, _ = h2sets(r, DAYS[m], "b"); _, v, _ = h2(S, DAYS[m], "b"); st[m] = [round(float(cagr(v)), 4), RES["bench"]["SPY"][f"start{m}"]]
    o["H2"]["months"] = st
    # 隨便挑
    o["H1"]["p"] = round(float((1 + (RH1 >= o["H1"]["b"]["cagr"]).sum()) / (NR + 1)), 4); q = rand_h2(RP, D6, "b"); o["H2"]["p"] = round(float((1 + (q >= o["H2"]["b"]["cagr"]).sum()) / (NR + 1)), 4)
    o["H2"]["random"] = {a: round(float(np.quantile(q, p)), 4) for a, p in (("p5", .05), ("p50", .5), ("p95", .95))}
    ys, yb = RES["bench"]["SPY"]["main"]["years"], None
    for h in ("H1", "H2"): yb = o[h]["b"]["years"]; o[h]["years_beat_spy"] = [sum(yb[y] > ys[y] for y in ys), len(ys)]
    q1 = RH1N if "NVDA" not in [t for k in KS for t in X.eM[ents[k]].ticker] else RH1; o["H1"]["p_without_nvda"] = round(float((1 + (q1 >= o["H1"]["b"]["cagr"]).sum()) / (NR + 1)), 4)      # 看完結果才加，不判定
    # 單一公司
    t0 = ix(D6[0]) + 1; g = np.exp(CUM["b", "spy"][0][-1, KS] - CUM["b", "spy"][0][t0, KS]); j = np.sort(g); o["H1"]["single"] = {"best_mult": round(float(j[-1]), 2), "worst_mult": round(float(j[0]), 3), "share_of_final_best": round(float(j[-1] / j.sum()), 3), "cagr_wo_best": round(float(j[:-1].mean() ** (252 / (T_ - 1 - t0)) - 1), 4), "lose_to_spy": int((g < np.exp(SPYL[-1] - SPYL[t0])).sum()), "below_cost": int((g < 1).sum())}
    for nn in (10, 30):
        ks = [col[e] for e in cands(D6[0], r, "b")[:nn]]; S, _ = h2sets(r, D6, "b", nn); o["H1"][f"n{nn}"] = round(float(cagr(h1(ks, D6[0], "b")[1])), 4); o["H2"][f"n{nn}"] = round(float(cagr(h2(S, D6, "b")[1])), 4)
    for h, V in (("H1", VB1), ("H2", VB2)):    # 附加：八成 SPY、兩成自己挑（一開始配好，之後不調）
        mix = .8 * SP6 + .2 * V; o[h]["mix80"] = {k: stats(t6, mix)[k] for k in ("cagr", "mdd")}
    for d, s in zip(D6, SS): picks += [(d, r, "H2", names(ents[k]), int(ents[k] in X.sym)) for k in s]
    picks += [(D6[0], r, "H1", names(ents[k]), int(ents[k] in X.sym), round(float(x), 3)) for k, x in zip(KS, g)]
    RES["combo"][r] = o; print(r, {h: [o[h]["b"]["cagr"], o[h]["b"]["mdd"], o[h]["p"]] for h in ("H1", "H2")})
# 單一股票抱 5 年
z = []
for d in STARTS:
    t0 = ix(d) + 1; tgt = (pd.Timestamp(cal[t0]) + pd.DateOffset(years=5)).strftime("%Y-%m-%d")
    if tgt > ENDD: continue
    t1 = cal.searchsorted(tgt); P = pool(d, "b"); C = CUM["b", "spy"][0]; g = np.exp(C[t1, P] - C[t0, P]); s = np.exp(SPYL[t1] - SPYL[t0]); z.append((d[:4], len(P), round(float((g < s).mean()), 3), round(float((g < .5).mean()), 3), round(float((g < 1).mean()), 3), round(float(np.median(g)), 3), round(float(g.mean()), 3), round(float(s), 3)))
RES["single5"] = {"cols": "start n lose_spy half loss median mean spy".split(), "rows": z}
# 判定
ps = sorted(((o[h]["p"], r, h) for r, o in RES["combo"].items() for h in ("H1", "H2"))); adj, cur = {}, 0
for i, (p, r, h) in enumerate(ps): cur = max(cur, min(1, p * (len(ps) - i))); adj[r, h] = round(cur, 4)
B = RES["bench"]["SPY"]["main"]
for r, o in RES["combo"].items():
    for h in ("H1", "H2"):
        x = o[h]; b = x["b"]; c = [b["cagr"] > B["cagr"], b["front"] > B["front"] and b["back"] > B["back"], (sum(a > s for a, s in x["months"].values()) >= 3) if h == "H2" else (x["win5"][0] >= 8), adj[r, h] < .05, x["c"]["cagr"] > B["cagr"], b["mdd"] > B["mdd"] - .10]
        x["p_holm"], x["checks"] = adj[r, h], [bool(q) for q in c]; x["verdict"] = "值得拿小部分錢試" if all(c) else "有跡象，但證據不夠" if c[0] and c[2] and x["p"] < .05 else "沒有證據"
pd.DataFrame(picks, columns="day rule hold ticker price mult_to_end".split()).to_csv(f"{od}/picks_used.csv", index=False)
json.dump(RES, open(OUT, "w"), ensure_ascii=False, indent=1)
for r, o in RES["combo"].items():
    for h in ("H1", "H2"): print(r, h, {m: [o[h][m][k] for k in ("cagr", "mdd", "front", "back")] for m in "abc"}, o[h]["p"], o[h]["p_holm"], o[h]["checks"], o[h]["verdict"])
print({k: (v.get("cagr") or v["main"]) for k, v in RES["bench"].items()})
