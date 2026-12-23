"""第十四批：均線交叉的參數網格（QQQ、SPY 2001 起；^NDX、^GSPC 指數 1994 起當額外驗證），和單一 200MA ±帶寬比。
用法：python -I research_new/bt_cross.py <repo_root> <etf.csv.gz> <out.json>"""
import json
import sys

import numpy as np
import pandas as pd

exec(open(__file__.replace("bt_cross.py", "bt.py"), encoding="utf-8").read().split("R = {}")[0])
OUTF = sys.argv[3]
us = us_prices()
fmt = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}" if x else "-"


def sim(flag, px):
    w = pd.DataFrame({"X": flag.shift(1).fillna(False).astype(float)})
    return run(w, {"X": px}, US_SIDE, US_SIDE)


def band(c, n, b):
    m = ma(c, n)
    st, cur = [], False
    for v, mm in zip(c, m):
        if np.isnan(mm): st.append(False); continue
        if not cur and v > mm * (1 + b): cur = True
        elif cur and v < mm * (1 - b): cur = False
        st.append(cur)
    return pd.Series(st, index=c.index)


out = {}
for sym, start, eval_start in (("QQQ", "1999-03-10", "2001-01-01"), ("SPY", "1993-02-01", "2001-01-01"),
                               ("^NDX", "1993-01-04", "1994-06-01"), ("^GSPC", "1993-01-04", "1994-06-01")):
    raw = us[sym]
    ui = raw.index[raw.index >= start]
    px = raw.reindex(ui)
    c = px.close
    res = {}
    r, n = sim(pd.Series(True, index=ui), px); res["一直抱"] = (r, n)
    for b in (0.0, 0.01, 0.02, 0.03):
        res[f"200MA±{int(b*100)}%"] = sim(band(c, 200, b), px)
    for a in (20, 50, 100):
        for b in (150, 200, 250, 300):
            if a < b:
                res[f"交叉{a}/{b}"] = sim(ma(c, a) > ma(c, b), px)
    out[sym] = {k: {"trades": int(n), **split(r, start=eval_start)} for k, (r, n) in res.items()}
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
for sym, d in out.items():
    print("==", sym, "（指數不含股利）" if sym.startswith("^") else "")
    for k, v in d.items():
        print(f"{k:<12} n={v['trades']:>4} ALL {fmt(v['all'])} IS {fmt(v['is'])} OOS {fmt(v['oos'])}")
