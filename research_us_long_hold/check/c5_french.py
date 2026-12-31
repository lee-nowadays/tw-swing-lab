"""獨立檢查 5：French「大又便宜又賺錢」只有幾家公司，改用四格合併（BM3／BM4 × OP3／OP4，市值加權）看看。"""
import io, json, sys
import numpy as np, pandas as pd
D, OUT = sys.argv[1], sys.argv[2]
def part(name, head):
    t = open(f"{D}/french/{name}.csv").read().splitlines(); i = next(k for k, l in enumerate(t) if head in l); j = next(k for k in range(i, len(t)) if t[k].startswith(",")); L = [t[j]]
    for l in t[j + 1:]:
        a = l.split(",")[0].strip()
        if len(a) == 6 and a.isdigit(): L.append(l)
        else: break
    x = pd.read_csv(io.StringIO("\n".join(L)), index_col=0); x.columns = [c.strip() for c in x.columns]; x.index = x.index.astype(str); return x
n32 = "32_Portfolios_ME_BEME_OP_2x4x4"; r, n, m = part(n32, "Average Value Weighted Returns -- Monthly") / 100, part(n32, "Number of Firms"), part(n32, "Average Market Cap"); f = part("F-F_Research_Data_Factors", "") / 100; mk = f["Mkt-RF"] + f["RF"]
def st(x): x = x.dropna(); w = np.r_[1, np.cumprod(1 + x)]; return [round(float(w[-1] ** (12 / len(x)) - 1), 4), round(float((w / np.maximum.accumulate(w) - 1).min()), 3)]
R = {}
for nm, c in (("原本那一格", ["BIG HiBM HiOP"]), ("四格合併", ["ME2 BM3 OP3", "ME2 BM3 OP4", "ME2 BM4 OP3", "BIG HiBM HiOP"])):
    w = (n[c] * m[c]).where(r[c] > -.99); x = (r[c] * w).sum(axis=1) / w.sum(axis=1); R[nm] = {"家數中位": float(n[c].sum(axis=1).median()), "最少": int(n[c].sum(axis=1).min())} | {s: {"it": st(x[(x.index >= a) & (x.index <= b)]), "全市場": st(mk[(mk.index >= a) & (mk.index <= b)])} for s, (a, b) in {"1963-07～": ("196307", "2099"), "1963～1999": ("196307", "199912"), "2000～2010": ("200001", "201012"), "2011-06～": ("201106", "2099")}.items()}
for y in ("BIG HiOP", ): z = part("6_Portfolios_ME_OP_2x3", "Number of Firms"); R["獲利最高三成家數"] = [float(z[y].median()), int(z[y].min())]
z = part("6_Portfolios_2x3", "Number of Firms"); R["最便宜三成家數"] = [float(z["BIG HiBM"].median()), int(z["BIG HiBM"].min())]
json.dump(R, open(OUT, "w"), ensure_ascii=False, indent=1); print(R)
