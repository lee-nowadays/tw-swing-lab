"""第七批：T3（跌深收復提早進）＋T8（正二移動停損）合併；美股同概念（QQQ 200MA＋移動停損、U6＋停損）。
用法：python -I research_new/bt_batch7.py <repo_root> <etf.csv.gz> <out.json>"""
import json
import sys

import numpy as np
import pandas as pd

_src = open(__file__.replace("bt_batch7.py", "bt.py"), encoding="utf-8").read()
exec(_src.split("R = {}")[0])
_b4 = open(__file__.replace("bt_batch7.py", "bt_batch4.py"), encoding="utf-8").read()
exec(_b4[_b4.index("def hyst200"):_b4.index("nxt = lambda")])
nxt = lambda s: s.shift(1).fillna(False).astype(bool)
OUTF = sys.argv[3]
fmt = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}" if x else "-"


def trail(on, px, x):
    """on 期間內，px 從這段最高點跌超過 x 就停，直到 on 重新開始。"""
    st, peak, stopped, prev = [], np.nan, False, False
    for s_, c in zip(on, px):
        if s_ and not prev:
            peak, stopped = c, False
        if s_ and not stopped:
            peak = max(peak, c)
            if c < peak * (1 - x):
                stopped = True
        st.append(bool(s_ and not stopped))
        prev = s_
    return pd.Series(st, index=on.index)


R = {}
tw, us = tw_prices(), us_prices()
idx = tw["0050"].index.intersection(tw["00631L"].index)
TWS = {k: tw[k] for k in ("0050", "00631L")}
tx = tw["TAIEX"].close.reindex(idx)
lc = tw["00631L"].close.reindex(idx)
site = hyst200(tx, 0.02)
t3 = site | early(tx, site, 0.15, 50)
tw_w = lambda f: pd.DataFrame({"0050": (~f).astype(float), "00631L": f.astype(float)}, index=idx)
R["TW 0050 一直抱"] = run(tw_w(pd.Series(False, index=idx)), TWS, TW_BUY, TW_SELL), "2016"
R["TW 現行"] = run(tw_w(nxt(site)), TWS, TW_BUY, TW_SELL), "2016"
R["TW T3"] = run(tw_w(nxt(t3)), TWS, TW_BUY, TW_SELL), "2016"
for x in (0.15, 0.20, 0.25):
    R[f"TW T3＋停損{int(x*100)}%"] = run(tw_w(nxt(trail(t3, lc, x))), TWS, TW_BUY, TW_SELL), "2016"

for sym in ("QQQ", "SPY"):
    ui = us[sym].index[us[sym].index >= "1999-03-10"]
    pc = us[sym].close.reindex(ui)
    base = pc > ma(pc, 200)
    u6 = base | early(pc, base, 0.15, 50)
    P = {sym: us[sym]}
    w = lambda f: pd.DataFrame({sym: f.astype(float)}, index=ui)
    R[f"US {sym}200MA"] = run(w(nxt(base)), P, US_SIDE, US_SIDE), "2001"
    R[f"US {sym} U6"] = run(w(nxt(u6)), P, US_SIDE, US_SIDE), "2001"
    for x in (0.08, 0.10, 0.15):
        R[f"US {sym}200MA＋停損{int(x*100)}%"] = run(w(nxt(trail(base, pc, x))), P, US_SIDE, US_SIDE), "2001"
        R[f"US {sym} U6＋停損{int(x*100)}%"] = run(w(nxt(trail(u6, pc, x))), P, US_SIDE, US_SIDE), "2001"

out = {k: {"trades": int(n), **split(r, start=f"{st}-01-01")} for k, ((r, n), st) in R.items()}
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    print(f"{k:<24} n={v['trades']:>4} ALL {fmt(v['all'])} IS {fmt(v['is'])} OOS {fmt(v['oos'])}")
