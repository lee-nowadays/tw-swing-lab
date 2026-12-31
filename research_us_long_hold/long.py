"""第 7、8 節：French 長期無下市偏差對照、風格 ETF、產業 ETF。用法：python -u long.py <data> <out.json>"""
import io, itertools, json, os, sys
import numpy as np, pandas as pd
D, OUT = sys.argv[1], sys.argv[2]; RES = {}
def fr(n):
    t = open(f"{D}/french/{n}.csv").read().splitlines(); i = next((k for k, l in enumerate(t) if "Average Value Weight" in l and "Monthly" in l), None)
    i = next(k for k in range(i or 0, len(t)) if t[k].startswith(",")); rows = [t[i]]
    for l in t[i + 1:]:
        a = l.split(",")[0].strip()
        if len(a) == 6 and a.isdigit(): rows.append(l)
        else: break
    x = pd.read_csv(io.StringIO("\n".join(rows)), index_col=0); x.columns = [c.strip() for c in x.columns]; x.index = x.index.astype(str); return x.where(x > -99) / 100
F = fr("F-F_Research_Data_Factors"); MKT = F["Mkt-RF"] + F["RF"]
op, bm, tri = fr("6_Portfolios_ME_OP_2x3"), fr("6_Portfolios_2x3"), fr("32_Portfolios_ME_BEME_OP_2x4x4"); print(list(op.columns), list(bm.columns), list(tri.columns), sep="\n")
big = {"大公司裡最會賺錢的三成": op["BIG HiOP"], "大公司裡最便宜的三成": bm["BIG HiBM"], "大公司裡最不會賺錢的三成": op["BIG LoOP"], "全市場": MKT}
def part(n, head):
    t = open(f"{D}/french/{n}.csv").read().splitlines(); i = next(k for k, l in enumerate(t) if head in l); j = next(k for k in range(i, len(t)) if t[k].startswith(",")); L = [t[j]]
    for l in t[j + 1:]:
        a = l.split(",")[0].strip()
        if len(a) == 6 and a.isdigit(): L.append(l)
        else: break
    x = pd.read_csv(io.StringIO("\n".join(L)), index_col=0); x.columns = [c.strip() for c in x.columns]; x.index = x.index.astype(str); return x
# 原規格的單一格（最便宜×最賺錢）中位數只有 6 家公司，不能用；檢查後改成四格合併（便宜的一半×賺錢的一半，市值加權）
c4 = ["ME2 BM3 OP3", "ME2 BM3 OP4", "ME2 BM4 OP3", "BIG HiBM HiOP"]; n32 = "32_Portfolios_ME_BEME_OP_2x4x4"; W4 = (part(n32, "Number of Firms")[c4] * part(n32, "Average Market Cap")[c4]).where(tri[c4].notna()); big["大公司裡便宜又賺錢（四格合併）"] = (tri[c4] * W4).sum(axis=1) / W4.sum(axis=1)
def st(r):
    r = r.dropna(); w = np.r_[1, np.cumprod(1 + r)]; pk = np.maximum.accumulate(w); g = np.diff(np.r_[np.flatnonzero(w >= pk), len(w) - 1]).max() / 12
    return {"cagr": round(float(w[-1] ** (12 / len(r)) - 1), 4), "mdd": round(float((w / pk - 1).min()), 3), "under_yrs": round(float(g), 1), "n": len(r)}
SEG = {"全期 1963-07～": ("196307", "209912"), "1963～1999": ("196307", "199912"), "2000～2010": ("200001", "201012"), "2011-06～": ("201106", "209912")}
RES["french"] = {k: {s: st(v[(v.index >= a) & (v.index <= b)]) for s, (a, b) in SEG.items()} for k, v in big.items()}; RES["french_last"] = op.index[-1]
for k, v in big.items():
    if k == "全市場": continue
    d = pd.concat([v, MKT], axis=1).loc["196307":].dropna(); l = np.log1p(d).rolling(120).sum().dropna(); RES["french"][k]["滾動10年贏"] = round(float((l.iloc[:, 0] > l.iloc[:, 1]).mean()), 3)
    x = np.log1p(d.iloc[:, 0]) - np.log1p(d.iloc[:, 1]); RES["french"][k]["每年多_t"] = [round(float(x.mean() * 12), 4), round(float(x.mean() / x.std() * np.sqrt(len(x))), 2)]
# ---- ETF ----
P = pd.read_parquet(f"{D}/px.parquet"); P = P[P.sym.isin("SPY QQQ RSP MOAT QUAL SPHQ MTUM VLUE USMV SCHD VTV XLB XLE XLF XLI XLK XLP XLU XLV XLY TWD=X".split())].drop_duplicates(["sym", "date"], keep="last")
cal = sorted(P[P.sym == "SPY"].date.unique()); C, V = (P.pivot(index="date", columns="sym", values=k).reindex(cal) for k in ("close", "div")); fx = P[P.sym == "TWD=X"].set_index("date").close
R = (C + .7 * V.fillna(0)) / C.shift(1) - 1; RG = (C + V.fillna(0)) / C.shift(1) - 1
def ds(w):
    w = np.asarray(w, float); pk = np.maximum.accumulate(w); g = np.diff(np.r_[np.flatnonzero(w >= pk), len(w) - 1]).max() / 252; return {"cagr": round(float((w[-1] / w[0]) ** (252 / (len(w) - 1)) - 1), 4), "mdd": round(float((w / pk - 1).min()), 3), "under_yrs": round(float(g), 1)}
def path(s, a, b=None, q=R): r = q[s].loc[a:b].copy(); r.iloc[0] = 0; return (1 + r.fillna(0)).cumprod()
c1 = next(d for d in cal if d >= "2013-08-01"); mid = "2020-03-31"; E1 = {}
for s in "SPY QQQ MOAT QUAL SPHQ MTUM VLUE USMV SCHD VTV RSP".split():
    w = path(s, c1); k = w.index.searchsorted(mid, side="right") - 1; E1[s] = ds(w) | {"front": ds(w.iloc[:k + 1])["cagr"], "back": ds(w.iloc[k:])["cagr"], "gross_cagr": ds(path(s, c1, q=RG))["cagr"], "10y_gross_to_0930": ds(path(s, next(d for d in cal if d >= "2016-09-30"), "2026-09-30", RG))["cagr"]}
RES["E1"] = {"start": c1, "end": cal[-1], "mid": mid, "rows": E1}
SEC = "XLB XLE XLF XLI XLK XLP XLU XLV XLY".split(); me = pd.Series(cal).groupby(pd.Series(cal).str[:7]).max(); DS = [me[f"{y}-05"] for y in range(2004, 2027)]
LOG = np.log1p(R[SEC].fillna(0)).cumsum(); FEE = .00085
def rot(sel):
    V = 1.0; out = [1.0]; w = {}; idx = [cal.index(DS[0]) + 1]
    for q, (d, ks) in enumerate(zip(DS, sel)):
        t0 = cal.index(d) + 1; t1 = cal.index(DS[q + 1]) + 1 if q + 1 < len(DS) else len(cal) - 1; V *= 1 - FEE * sum(abs((1 / 3 if k in ks else 0) - w.get(k, 0)) for k in set(ks) | set(w)); g = np.exp(LOG[list(ks)].iloc[t0:t1 + 1] - LOG[list(ks)].iloc[t0]); out += list(V * g.mean(axis=1).to_numpy()[1:]); V = out[-1]; w = (g.iloc[-1] / g.iloc[-1].sum()).to_dict()
    return np.array(out)
past = {d: (LOG.loc[d] - LOG.iloc[cal.index(d) - 1260]).sort_values() for d in DS}
t0 = DS[0]; spy = path("SPY", cal[cal.index(t0) + 1]).to_numpy(); al = {c: rot([c] * len(DS)) for c in itertools.combinations(SEC, 3)}; cg = np.array([ds(v)["cagr"] for v in al.values()])
def part(w): k = [d for d in cal if d > t0].index(next(d for d in cal if d > "2015-05-31")); return {"front": ds(w[:k + 1])["cagr"], "back": ds(w[k:])["cagr"]}
for nm, f in (("E2 追最強3產業", lambda d: tuple(past[d].index[-3:])), ("E3 撿最弱3產業", lambda d: tuple(past[d].index[:3]))):
    w = rot([f(d) for d in DS]); RES[nm] = ds(w) | part(w) | {"beats_share_of_84": round(float((ds(w)["cagr"] > cg).mean()), 3), "picks": {d[:4]: " ".join(f(d)) for d in DS}}
RES["E_SPY"] = ds(spy) | part(spy); RES["E_84"] = {"p5": round(float(np.quantile(cg, .05)), 4), "p50": round(float(np.median(cg)), 4), "p95": round(float(np.quantile(cg, .95)), 4), "beat_spy": round(float((cg > ds(spy)["cagr"]).mean()), 3)}
# 大盤長抱會跌多深、多久回本（股利扣 30%）
for s in ("SPY", "QQQ"):
    w = path(s, C[s].first_valid_index()); RES[f"{s} 上市以來"] = ds(w) | {"start": w.index[0]}; l = np.log(w); RES[f"{s} 滾動"] = {f"{y}年": {"賠錢比例": round(float((l.diff(y * 252).dropna() < 0).mean()), 3), "最差年化": round(float(np.exp(l.diff(y * 252).min() / y) - 1), 4)} for y in (1, 3, 5, 10)}
if len(fx): f = fx.reindex(cal).ffill(); a = next(d for d in cal if d >= "2011-06-01"); RES["匯率"] = {"2011-06-01": round(float(f[a]), 2), "最後": round(float(f.iloc[-1]), 2), "每年影響": round(float((f.iloc[-1] / f[a]) ** (252 / (len(cal) - 1 - cal.index(a))) - 1), 4)}
json.dump(RES, open(OUT, "w"), ensure_ascii=False, indent=1); print(json.dumps(RES, ensure_ascii=False, indent=0)[:9000])
