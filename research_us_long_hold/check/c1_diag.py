"""獨立檢查 1：成分股真正的進出區間、French 32 組家數、股價缺口、分拆日。用法：c1_diag.py <data> <out.json>。只輸出彙總。"""
import io, json, os, sys
import numpy as np, pandas as pd
D, OUT = sys.argv[1], sys.argv[2]; od = os.path.dirname(OUT); B = "research_us_long_hold"; R = {}
# 1. 真正區間：每一列是「那天起」的名單
h = pd.read_csv(f"{D}/members.csv"); h = h.sort_values("date").drop_duplicates("date", keep="last"); dates = list(h.date); sets = [set(x.strip() for x in s.split(",")) for s in h.tickers]
R["rows"] = len(h); R["first"] = dates[0]; R["last"] = dates[-1]; R["rows_after_2010"] = sum(d >= "2010-01-01" for d in dates)
rows = []; op = {}
for i, (d, s) in enumerate(zip(dates, sets)):
    for t in s:
        if t not in op: op[t] = d
    for t in [t for t in op if t not in s]: rows.append((t, op.pop(t), (pd.Timestamp(d) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")))
for t, a in op.items(): rows.append((t, a, dates[-1]))
iv = pd.DataFrame(rows, columns=["ticker", "from", "to"]); iv = iv[iv.to >= "2009-12-01"].sort_values(["ticker", "from"]); iv.to_csv(f"{od}/members_iv.csv", index=False)
g = iv[iv.to >= "2010-01-01"].groupby("ticker").size(); R["multi_interval"] = sorted(g[g > 1].index)
# 2. French 家數
t = open(f"{D}/french/32_Portfolios_ME_BEME_OP_2x4x4.csv").read().splitlines(); R["french_heads"] = [(i, l.strip()) for i, l in enumerate(t) if l.strip() and not l[:1].isdigit() and "," not in l[:1] and not l.strip()[:4].isdigit()][:40]
i = next(k for k, l in enumerate(t) if "Number of Firms" in l); j = next(k for k in range(i, len(t)) if t[k].startswith(",")); L = [t[j]]
for l in t[j + 1:]:
    a = l.split(",")[0].strip()
    if len(a) == 6 and a.isdigit(): L.append(l)
    else: break
n = pd.read_csv(io.StringIO("\n".join(L)), index_col=0); n.columns = [c.strip() for c in n.columns]; n.index = n.index.astype(str); R["french_cols"] = list(n.columns)
c = [x for x in n.columns if x.startswith("BIG") and "HiBM" in x and "HiOP" in x][0]; s = n[c]
R["french_n"] = {"col": c, "min": int(s.min()), "median": float(s.median()), "share_lt5": round(float((s < 5).mean()), 3), "share_eq0": round(float((s <= 0).mean()), 3), "by_year": {y: int(v) for y, v in s.groupby(s.index.str[:4]).median().items()}}
def vw(name, head="Average Value Weight"):
    t = open(f"{D}/french/{name}.csv").read().splitlines(); i = next(k for k, l in enumerate(t) if head in l and "Monthly" in l); j = next(k for k in range(i, len(t)) if t[k].startswith(",")); L = [t[j]]
    for l in t[j + 1:]:
        a = l.split(",")[0].strip()
        if len(a) == 6 and a.isdigit(): L.append(l)
        else: break
    x = pd.read_csv(io.StringIO("\n".join(L)), index_col=0); x.columns = [c.strip() for c in x.columns]; x.index = x.index.astype(str); return x
v = vw("32_Portfolios_ME_BEME_OP_2x4x4"); r = v[c]; r = r[r.index >= "196307"]; R["french_missing_months"] = int((r <= -99).sum()); R["french_worst_months"] = [(a, float(b), int(s.get(a, -1))) for a, b in r[r > -99].nsmallest(15).items()]
R["french_best_months"] = [(a, float(b), int(s.get(a, -1))) for a, b in r.nlargest(8).items()]
# 替代：把 BM3/BM4 × OP3/OP4 四格用（家數）和（等權）合併，看比較分散的「又便宜又賺錢」
R["french_all_big_n_median"] = {x: float(n[x].median()) for x in n.columns if "BIG" in x or x.startswith("ME2")}
# 3. 股價：中間缺口、最後一天、分拆
P = pd.read_parquet(f"{D}/px.parquet").drop_duplicates(["sym", "date"], keep="last"); cal = np.array(sorted(P[P.sym == "SPY"].date.unique())); M = pd.read_csv(f"{B}/out/match.csv"); syms = sorted(set(M[M.ok].sym))
gap = []
for y, g in P[P.sym.isin(syms) & (P.date >= "2011-05-01")].groupby("sym"):
    k = np.searchsorted(cal, sorted(g.date)); q = np.diff(k); 
    if (q > 1).any(): gap.append((y, int((q > 1).sum()), int(q.max()), cal[k[int(np.argmax(q))]]))
R["price_gaps"] = sorted(gap, key=lambda x: -x[2])[:40]; R["dup_or_offcal"] = int((~P[P.sym.isin(syms)].date.isin(cal)).sum())
SP = [("ABT", "2013-01-02"), ("KRFT", ""), ("MDLZ", "2012-10-02"), ("COP", "2012-05-01"), ("BAX", "2015-07-01"), ("EBAY", "2015-07-20"), ("DHR", "2016-07-05"), ("HPQ", "2015-11-02"), ("DHR", "2023-10-02"), ("GE", "2023-01-04"), ("GE", "2024-04-02"), ("GE", "2019-02-26"), ("MMM", "2024-04-01"), ("RTX", "2020-04-03"), ("IBM", "2021-11-04"), ("PFE", "2020-11-17"), ("MRK", "2021-06-03"), ("T", "2022-04-11"), ("JCI", "2016-10-31"), ("HON", "2018-10-01"), ("HON", "2018-10-29"), ("LLY", "2019-03-12"), ("CTSH", "2011-06-01"), ("EXC", "2022-02-02"), ("BDX", "2022-04-01"), ("ADP", "2014-10-01"), ("VFC", "2019-05-23"), ("BWA", "2023-07-05"), ("FTV", "2020-10-09"), ("MSI", "2011-01-04"), ("MPC", "2011-07-01"), ("NOC", "2011-03-31"), ("ITT", "2011-10-31"), ("COP", "2012-05-01"), ("WDC", "2025-02-24"), ("HLT", "2017-01-04"), ("LH", "2023-07-03"), ("AA", "2016-11-01"), ("HWM", "2016-11-01"), ("HWM", "2020-04-01"), ("CMCSA", "2026-01-02"), ("DD", "2025-11-03"), ("DD", "2019-06-03"), ("DD", "2019-04-02"), ("HON", "2025-10-30"), ("HON", "2026-06-29"), ("BIIB", "2017-02-02"), ("TXT", ""), ("GAP", ""), ("CAG", "2016-11-10"), ("SPGI", ""), ("TPR", ""), ("NTAP", ""), ("MAR", "2011-11-22"), ("EXPE", "2011-12-21"), ("ADT", ""), ("PNR", "2018-04-30"), ("NWL", ""), ("WY", ""), ("XRX", "2017-01-03"), ("OXY", "2014-12-01"), ("OXY", ""), ("HES", ""), ("LEN", "2025-02-10"), ("VTR", "2015-08-18"), ("HCP", ""), ("DOC", "2016-11-01"), ("FDX", "2026-06-01"), ("COR", ""), ("GEN", ""), ("AIV", "2020-12-15"), ("VNO", "2015-01-20"), ("VNO", "2017-07-18"), ("SPG", "2014-05-29"), ("DTE", "2021-07-01"), ("OKE", "2014-02-03"), ("NEM", ""), ("DOV", "2014-03-03"), ("DOV", "2018-05-09"), ("ETN", ""), ("SLM", "2014-05-01"), ("TMUS", "2013-05-01")]
out = []
W = {y: g.set_index("date").reindex(cal) for y, g in P[P.sym.isin({a for a, b in SP if b})].groupby("sym")}
for y, d in SP:
    if not d or y not in W: continue
    i = int(np.searchsorted(cal, d)); g = W[y].iloc[max(i - 3, 0):i + 4]; rr = W[y].close.pct_change().iloc[max(i - 3, 0):i + 4]
    out.append((y, d, [round(float(z), 3) if np.isfinite(z) else None for z in rr], [(a, round(float(b), 4)) for a, b in g.split[g.split.fillna(0) > 0].items()], [(a, round(float(b / p), 4)) for a, b, p in zip(g.index, g["div"], g.close) if b > 0]))
R["spins"] = out
big = []
for y, g in P[P.sym.isin(syms) & (P.date >= "2011-05-01")].groupby("sym"):
    g = g.sort_values("date"); q = g.close.pct_change(); z = q[(q < -.35) | (q > .5)]
    big += [(y, g.date[k], round(float(a), 2)) for k, a in z.items()]
R["big_moves"] = big
sp = P[P.sym.isin(syms) & (P.split > 0) & (P.date >= "2011-05-01")]; sp = sp[(sp.split * 100 % 50 > 1e-6)]; R["odd_splits"] = [(a, b, round(float(c), 4)) for a, b, c in zip(sp.sym, sp.date, sp.split)]
bd = P[P.sym.isin(syms) & (P["div"] > .08 * P.close) & (P.date >= "2011-05-01")]; R["big_div"] = [(a, b, round(float(c / d), 3)) for a, b, c, d in zip(bd.sym, bd.date, bd["div"], bd.close)]
json.dump(R, open(OUT, "w"), ensure_ascii=False, indent=0); print({k: v for k, v in R.items() if k not in ("spins", "big_moves", "odd_splits")})
