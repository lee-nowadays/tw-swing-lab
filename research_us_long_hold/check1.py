"""資料檢查：身分對照、每年可用家數、沒有股價的有哪些。不算任何報酬。"""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, "research_us_long_hold"); from lh import *
D, OUT = sys.argv[1], sys.argv[2]; X = Data(D); od = os.path.dirname(OUT)
pd.DataFrame(X.chk, columns="ent sym n ratio inside ok first last".split()).to_csv(f"{od}/match.csv", index=False)
res = {}; sel = []
me = pd.Series(X.cal).groupby(pd.Series(X.cal).str[:7]).max()
for y in range(2011, 2027):
    d = me[f"{y}-05"]; T = X.table(d); mem = X.members(d); has = [e for e in mem if e in X.sym and np.isfinite(X.C[X.sym[e]].get(d, np.nan))]
    rk = X.ranks(T); res[y] = {"day": d, "members": len(mem), "price": len(has), "fund": len(T), "ep_gt_50pct": int((T.ep > .5).sum()), "float": int(T.flt.notna().sum()),
        "elig": {k: len(v) for k, v in rk.items()}, "top20_no_price": {k: sum(not np.isfinite(T.px[e]) for e in v[:20]) for k, v in rk.items()}}
    nm = lambda e: "/".join(sorted(set(X.eM[e].ticker)))  # noqa: E731
    for k, v in rk.items():
        for i, e in enumerate(v[:20], 1): sel.append((d, k, i, nm(e), T.fy[e], round(T.ep[e], 4), int(np.isfinite(T.px[e]))))
    res[y]["no_price_names"] = " ".join(nm(e) for e in mem if e not in has); res[y]["no_fund_names"] = " ".join(nm(e) for e in mem if e not in T.index)
pd.DataFrame(sel, columns="day rule rank ticker fy ep price".split()).to_csv(f"{od}/picks_june.csv", index=False)
big = X.R.loc["2011-05-01":, sorted(set(X.sym.values()))]; bad = big.stack(); bad = bad[(bad > 1) | (bad < -.6)]; res["extreme_days"] = [(a, b, round(float(v), 2)) for (a, b), v in bad.items()][:60]
json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1); print(json.dumps({k: (v if isinstance(v, list) else {a: b for a, b in v.items() if "names" not in a}) for k, v in res.items()}, ensure_ascii=False))
