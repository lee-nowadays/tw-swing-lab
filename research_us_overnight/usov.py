"""美股隔日沖回測。照 SPEC.md。用法：python -u usov.py <data_dir> <out.json>。只輸出彙總數字。"""
import json, os, sys
import numpy as np, pandas as pd
D, OUT = sys.argv[1], sys.argv[2]
ML = os.environ.get("NO_ML") != "1"
B = pd.read_csv(f"{D}/bars.csv.gz").drop_duplicates(["ticker", "date"], keep="last")
idx = pd.Index(sorted(B.loc[B.ticker == "SPY", "date"].unique()))
B = B[B.date.isin(idx)]
P = {k: B.pivot(index="date", columns="ticker", values=k).reindex(idx) for k in ("open", "high", "low", "close", "volume", "div", "split")}
O, H, L, C, V, DV = (P[k] for k in ("open", "high", "low", "close", "volume", "div"))
sp = P["split"].fillna(0.0); sp = sp.where(sp > 0, 1.0)
RAWC = C * sp.iloc[::-1].cumprod().iloc[::-1].shift(-1).fillna(1.0)   # 當時真正的股價：把之後的分割倒回去（5 美元門檻用）
DV = DV.fillna(0.0)
ETFS = ["SPY", "QQQ", "IWM", "SMH", "TQQQ"]
SEG = {"front": ("2005-01-01", "2015-12-31"), "back": ("2016-01-01", "2099-12-31"), "early": ("1993-01-01", "2004-12-31")}
ACC = {"A": 0.2, "E": 16.2, "F": 20.2, "G": 50.2}
SLIP = {"SPY": (1, 3), "QQQ": (1, 3), "IWM": (2, 5), "SMH": (2, 5), "TQQQ": (2, 5), "stock": (5, 10)}

# ---- 隔夜報酬 R(t)：t 收盤買、t+1 開盤賣 ----
badO = (O <= 0) | (O > H * 1.001) | (O < L * 0.999)
R0 = (O.where(~badO).shift(-1) + 0.7 * DV.shift(-1)) / C - 1
badR = (R0 < -0.6) | (R0 > 1.0)
R = R0.where(~badR); R0RAW = (O.where(O > 0).shift(-1) + 0.7 * DV.shift(-1)) / C - 1   # R0RAW：不刪任何極端值，另外報
HOLD = (C.shift(-1) + 0.7 * DV.shift(-1)) / C - 1   # t 收盤抱到 t+1 收盤

stk = [c for c in C.columns if c not in ETFS and not c.startswith("^")]
Cs, Os, Hs, Ls, Vs, Rs = C[stk], O[stk], H[stk], L[stk], V[stk], R[stk]
m = pd.read_csv(f"{D}/members.csv").drop_duplicates("date", keep="last").sort_values("date")
sets = {d: {t.strip().replace(".", "-") for t in s.split(",")} for d, s in zip(m["date"], m["tickers"])}
MM = pd.DataFrame({d: [c in s for c in stk] for d, s in sets.items() if d >= "2000-06-01"}, index=stk).T.sort_index()
nmem = pd.Series({d: len(s) for d, s in sets.items()}).sort_index()
MEM = MM.reindex(MM.index.union(idx)).ffill().reindex(idx).fillna(False).astype(bool)
NMEM = nmem.reindex(nmem.index.union(idx)).ffill().reindex(idx)
hist = Cs.notna().cumsum()
# 母體：前一天是成分股、前一天收盤 ≥5、前一天為止 ≥252 天歷史、今天有收盤（買得到）
ELIG = MEM.shift(1).fillna(False).astype(bool) & (RAWC[stk].shift(1) >= 5) & (hist.shift(1) >= 252) & Cs.notna()

# ---- 特徵（索引 t＝用到 t 收盤為止）----
ADJ = (1 + ((Cs + DV[stk]) / Cs.shift(1) - 1).fillna(0)).cumprod().where(Cs.notna())   # 含息還原，只用過去
r = lambda k: ADJ / ADJ.shift(k) - 1  # noqa: E731
r1, r3, r5, r20, r60, r252 = r(1), r(3), r(5), r(20), r(60), r(252)
OV = Rs.shift(1)                                   # t-1 收盤到 t 開盤，t 收盤時已知
ov20 = OV.rolling(20, min_periods=15).mean()
intra = Cs / Os.where(Os > 0) - 1
vol20, vol60 = r1.rolling(20, min_periods=15).std(), r1.rolling(60, min_periods=45).std()
rng = (Hs - Ls)
cloc = ((Cs - Ls) / rng.where(rng > 0)).clip(0, 1)
vr = Vs / Vs.shift(1).rolling(20, min_periods=15).mean()
hi60 = ADJ.shift(1).rolling(60, min_periods=60).max()
d60 = ADJ / hi60 - 1
ma200 = ADJ.rolling(200, min_periods=200).mean()
dvr = (Cs * Vs).where(ELIG).rank(axis=1, pct=True)

SCORES = {  # 分數越大越先選；NaN＝不合條件
    "S2 隔夜慣性": ov20,
    "S3 強勢收高": r1.where((r1 >= 0.04) & (vr >= 2) & (cloc >= 0.8)),
    "S4 60日新高爆量": r1.where((d60 > 0) & (vr >= 1.5)),
    "S5 急跌5%": (-r1).where(r1 <= -0.05),
    "S6 多頭股3日跌10%": (-r3).where((r3 <= -0.10) & (ADJ > ma200)),
    "S7 波動最大": vol60,
    "S8 20日最強": r20,
}

def nw_t(x, lag=5):
    x = np.asarray(x, float); n = len(x)
    if n < 30 or x.std() == 0: return None
    e = x - x.mean(); s = e @ e / n
    for l in range(1, lag + 1): s += 2 * (1 - l / (lag + 1)) * (e[l:] @ e[:-l]) / n
    return float(x.mean() / np.sqrt(s / n))

def perf(x):
    x = np.asarray(x, float); eq = np.cumprod(1 + x); yrs = len(x) / 252
    pk = np.maximum.accumulate(np.r_[1, eq])[1:]
    return {"cagr": round((eq[-1] ** (1 / yrs) - 1) * 100, 2) if eq[-1] > 0 else -100.0, "mdd": round(float((eq / pk - 1).min()) * 100, 1),
            "sharpe": round(float(x.mean() / x.std() * np.sqrt(252)), 2) if x.std() else 0.0, "mean_bps": round(float(x.mean()) * 1e4, 2), "t": None if nw_t(x) is None else round(nw_t(x), 2)}

def picks(score, n=10):
    a = score.to_numpy(float); a = np.where(np.isfinite(a), a, -np.inf)
    order = np.argsort(-a, axis=1, kind="stable")[:, :n]
    W = np.zeros_like(a); rows = np.arange(len(a))[:, None]
    W[rows, order] = 1.0 / n
    W[~np.isfinite(a)] = 0.0
    return W

NET, RES = {}, {}
seg_mask = {k: (idx >= a) & (idx <= b) for k, (a, b) in SEG.items()}
def evaluate(name, W, Rm, kind, segs=("front", "back")):
    """W：t 收盤要買的權重；Rm：對應的 R。買了但隔夜報酬無效 → 當天那份不算（當現金），報筆數。"""
    Rm_cols = list(Rm.columns); Rm = np.asarray(Rm, float); ok = np.isfinite(Rm)
    out = {"kind": kind}; W2 = np.where(ok, W, 0.0); X = np.where(ok, Rm, 0.0)
    gross = (W2 * X).sum(1); used = W2.sum(1); s0, s1 = SLIP[kind]
    NET[name] = {"A": gross - used * (ACC["A"] + s0) / 1e4}
    for sg in segs:
        k = seg_mask[sg].copy(); k[-1] = False
        if kind == "TQQQ" and sg == "front": k &= np.asarray(idx) >= "2010-06-01"
        if not k.any() or used[k].sum() == 0: continue
        tr = X[k][W2[k] > 0]; o = {"nights": int(k.sum()), "nights_traded": int((used[k] > 0).sum()), "trades": int(len(tr)), "invalid": int(((W > 0) & ~ok)[k].sum()),
            "gross_trade_bps": round(float(tr.mean()) * 1e4, 2), "gross_median_bps": round(float(np.median(tr)) * 1e4, 2), "win_gross": round(float((tr > 0).mean()) * 100, 1),
            "worst1pct": round(float(np.quantile(tr, .01)) * 100, 2), "worst_night_port": round(float(gross[k].min()) * 100, 2), "avg_invested": round(float(used[k].mean()), 3)}
        for ac, fee in ACC.items():
            for nm, sl in (("main", s0), ("stress", s1)):
                c = (fee + sl) / 1e4; o[f"{ac}_{nm}"] = perf(gross[k] - used[k] * c) | {"trade_net_bps": round(float(tr.mean() - c) * 1e4, 2), "win": round(float((tr - c > 0).mean()) * 100, 1)}
        z = np.asarray(R0RAW[Rm_cols], float); zz = z[k][(W[k] > 0) & np.isfinite(z[k])]; o["gross_trade_bps_keep_extreme"] = round(float(zz.mean()) * 1e4, 2)
        yy = pd.Series(np.asarray(idx)[k]).str[:4].to_numpy(); g = np.where(used[k] > 0, gross[k] / np.where(used[k] > 0, used[k], 1), np.nan)
        o["year_gross_bps"] = {y: round(float(np.nanmean(g[yy == y])) * 1e4, 1) for y in sorted(set(yy)) if np.isfinite(g[yy == y]).any()}
        out[sg] = o
    RES[name] = out

# ---- ETF ----
for i, t in enumerate(ETFS, 1):
    evaluate(f"E{i} {t} 每晚", np.ones((len(idx), 1)), R[[t]], t, ("front", "back", "early"))
q = C["QQQ"]; vix = C["^VIX"].ffill()
conds = {"E6 QQQ 站上200日線": q > q.rolling(200, min_periods=200).mean(), "E7 QQQ 跌的那天": q < q.shift(1), "E8 VIX>20 抱QQQ": vix > 20}
for n, c in conds.items():
    evaluate(n + "|a", c.shift(1).fillna(False).astype(float).to_numpy()[:, None], R[["QQQ"]], "QQQ")
    evaluate(n + "|b", c.astype(float).to_numpy()[:, None], R[["QQQ"]], "QQQ")

# ---- 個股 ----
e = ELIG.to_numpy(); n = e.sum(1, keepdims=True)
evaluate("S1 全部成分股", np.where(n > 0, e / np.where(n > 0, n, 1), 0.0), Rs, "stock")
for nme, s in SCORES.items():
    evaluate(nme + "|a", picks(s.shift(1).where(ELIG)), Rs, "stock")
    evaluate(nme + "|b", picks(s.where(ELIG)), Rs, "stock")

# ---- 機器學習 ----
if ML:
    from sklearn.ensemble import HistGradientBoostingRegressor
    F = [r1, r5, r20, r60, r252, OV, ov20, intra, vol20, vol60, cloc, vr, d60, dvr]
    yr = np.array([d[:4] for d in idx]); Rv = Rs.to_numpy(float); ev = ELIG.to_numpy()
    y = np.clip(Rv, -.05, .05); y = np.where(ev, y, np.nan)
    with np.errstate(all="ignore"):
        import warnings; warnings.simplefilter("ignore"); y = y - np.nanmean(y, 1, keepdims=True)
    for ver in ("a", "b"):
        X = np.stack([(f.shift(1) if ver == "a" else f).to_numpy(np.float32) for f in F], -1); X[~np.isfinite(X)] = np.nan
        S = np.full(Rv.shape, np.nan)
        for Y in range(2005, int(idx[-1][:4]) + 1):
            tr_rows = (yr >= "2001") & (yr < str(Y)); tr_rows[np.where(tr_rows)[0][-1]] = False   # 跨年那一晚不用
            mask = tr_rows[:, None] & ev & np.isfinite(y)
            mdl = HistGradientBoostingRegressor(max_iter=200, learning_rate=.05, max_leaf_nodes=31, min_samples_leaf=int(os.environ.get("MSL","500")), l2_regularization=1.0, random_state=0, early_stopping=False)
            mdl.fit(X[mask], y[mask]); te = (yr == str(Y))[:, None] & ev
            S[te] = mdl.predict(X[te]); print(ver, Y, int(mask.sum()), flush=True)
        evaluate(f"ML 機器學習|{ver}", picks(pd.DataFrame(S, index=idx, columns=stk)), Rs, "stock")

# ---- 一直抱、白天 ----
bench = {}
for t in ("SPY", "QQQ", "IWM", "SMH", "TQQQ"):
    for sg in ("front", "back", "early"):
        k = seg_mask[sg].copy(); k[-1] = False
        if t == "TQQQ" and sg == "front": k &= np.asarray(idx) >= "2010-06-01"
        x = HOLD[t].to_numpy()[k]; x = x[np.isfinite(x)]
        day = (C[t].shift(-1) / O[t].where(~badO[t]).shift(-1) - 1).to_numpy()[k]; day = day[np.isfinite(day)]
        if len(x) > 200: bench[f"{t}|{sg}"] = {"hold": perf(x), "daytime_only_gross": perf(day)}

# ---- 運氣：17 種 a 一起，後段、帳戶 A 主成本；stationary bootstrap 最大 t ----
names = [k for k in NET if not k.endswith("|b")]
k = seg_mask["back"].copy(); k[-1] = False
M = np.column_stack([NET[a]["A"][k] for a in names]); T = len(M); mu, sd = M.mean(0), M.std(0)
t0 = mu / sd * np.sqrt(T); g = np.random.default_rng(0); Z = M - mu; mx = []
for _ in range(2000):
    new = g.random(T) < 0.1; new[0] = True; st = g.integers(0, T, T); pos = np.arange(T); last = np.maximum.accumulate(np.where(new, pos, 0))
    z = Z[(st[last] + pos - last) % T]; mx.append((z.mean(0) / z.std(0) * np.sqrt(T)).max())
mx = np.array(mx); luck = {a: {"t": round(float(t0[i]), 2), "p_adj": round(float((mx >= t0[i]).mean()), 4)} for i, a in enumerate(names)}

cov = {}
for Y in sorted({d[:4] for d in idx if d >= "2001"}):
    kk = np.array([d[:4] == Y for d in idx]); cov[Y] = {"members": round(float(NMEM[kk].mean())), "with_price": round(float((MEM & Cs.notna())[kk].sum(1).mean())), "eligible": round(float(ELIG[kk].sum(1).mean()))}
qual = {"last_date": idx[-1], "badO_etf": {t: int(badO[t].sum()) for t in ETFS}, "badO_stock_eligible": int((badO[stk] & ELIG).sum().sum()), "badR_stock_eligible": int((badR[stk] & ELIG).sum().sum()),
        "eligible_rows": int(ELIG.sum().sum()), "open_eq_prevclose_pct": {t: round(float((O[t] == C[t].shift(1))[idx >= "2005"].mean()) * 100, 2) for t in ETFS}}
json.dump({"tested_a": len(names), "quality": qual, "coverage": cov, "bench": bench, "luck": luck, "res": RES}, open(OUT, "w"), ensure_ascii=False, indent=1)
print("tested a:", len(names))
for a, v in RES.items():
    print(a, *[f"{s}: 毛{v[s]['gross_trade_bps']} A{v[s]['A_main']['cagr']}%/{v[s]['A_main']['sharpe']}/t{v[s]['A_main']['t']} E{v[s]['E_main']['cagr']}%" for s in ("front", "back") if s in v], luck.get(a, {}).get("p_adj"))
