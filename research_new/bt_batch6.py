"""第六批（2026-12-22 晚）：
- T8 正二移動停損：現行規則拿 00631L 時，00631L 從進場後最高點跌超過 x% 就改 0050，等現行規則重新翻多才回
- T9 加權創一年新高就提早拿正二（不等 200MA+2%）
- U7 QQQ 對 SPY 相對強弱：200MA 上時，QQQ/SPY 比值在自己 200MA 上拿 QQQ，否則 SPY
用法：python -I research_new/bt_batch6.py <repo_root> <etf.csv.gz> <out.json>"""
import json
import sys

import numpy as np
import pandas as pd

_src = open(__file__.replace("bt_batch6.py", "bt.py"), encoding="utf-8").read()
exec(_src.split("R = {}")[0])
_b4 = open(__file__.replace("bt_batch6.py", "bt_batch4.py"), encoding="utf-8").read()
exec(_b4[_b4.index("def hyst200"):_b4.index("nxt = lambda")])
nxt = lambda s: s.shift(1).fillna(False).astype(bool)
OUTF = sys.argv[3]
fmt = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}" if x else "-"
R = {}

tw, us = tw_prices(), us_prices()
idx = tw["0050"].index.intersection(tw["00631L"].index)
TWS = {k: tw[k] for k in ("0050", "00631L")}
tx = tw["TAIEX"].close.reindex(idx)
lc = tw["00631L"].close.reindex(idx)
site = hyst200(tx, 0.02)


def tw_w(flag):
    f = flag.reindex(idx).fillna(False).astype(bool)
    return pd.DataFrame({"0050": (~f).astype(float), "00631L": f.astype(float)}, index=idx)


R["TW 0050 一直抱"] = run(pd.DataFrame({"0050": 1.0, "00631L": 0.0}, index=idx), TWS, TW_BUY, TW_SELL), "2016"
R["TW 現行"] = run(tw_w(nxt(site)), TWS, TW_BUY, TW_SELL), "2016"

# T8 移動停損
for x in (0.10, 0.15, 0.20, 0.25):
    st, peak, stopped, prev = [], np.nan, False, False
    for s_, c in zip(site, lc):
        if s_ and not prev:
            peak, stopped = c, False
        if s_ and not stopped:
            peak = max(peak, c)
            if c < peak * (1 - x):
                stopped = True
        st.append(bool(s_ and not stopped))
        prev = s_
    R[f"T8 正二移動停損{int(x*100)}%"] = run(tw_w(nxt(pd.Series(st, index=idx))), TWS, TW_BUY, TW_SELL), "2016"

# T9 創新高提早進
hi250 = tx.rolling(250, min_periods=200).max()
for days in (250, 120):
    hi = tx.rolling(days, min_periods=int(days * 0.8)).max()
    st, on_ = [], False
    for s_, v, h in zip(site, tx, hi):
        if s_:
            on_ = False
        elif not on_ and v >= h:
            on_ = True
        st.append(on_)
    early_hi = pd.Series(st, index=idx)
    # 提早進場後，若跌回 50MA 下就退（和 T3 同樣的出場）
    m50 = ma(tx, 50)
    early_hi = early_hi & (tx > m50)
    R[f"T9 加權創{days}日新高提早正二"] = run(tw_w(nxt(site) | nxt(early_hi)), TWS, TW_BUY, TW_SELL), "2016"

# U7 QQQ/SPY 相對強弱
ui = us["QQQ"].index[us["QQQ"].index >= "1999-03-10"]
q, s = us["QQQ"].close.reindex(ui), us["SPY"].close.reindex(ui)
on = q > ma(q, 200)
ratio = q / s
rs = ratio > ma(ratio, 200)
P = {k: us[k] for k in ("QQQ", "SPY")}
W = lambda wq, ws: pd.DataFrame({"QQQ": wq.astype(float), "SPY": ws.astype(float)}, index=ui)
R["US QQQ 一直抱"] = run(W(pd.Series(True, index=ui), pd.Series(False, index=ui)), P, US_SIDE, US_SIDE), "2001"
R["US QQQ200MA"] = run(W(nxt(on), pd.Series(False, index=ui)), P, US_SIDE, US_SIDE), "2001"
R["U7 200MA上 QQQ強拿QQQ否則SPY"] = run(W(nxt(on & rs), nxt(on & ~rs)), P, US_SIDE, US_SIDE), "2001"
s_on = s > ma(s, 200)
R["U7b SPY200MA上 QQQ強拿QQQ否則SPY"] = run(W(nxt(s_on & rs), nxt(s_on & ~rs)), P, US_SIDE, US_SIDE), "2001"

out = {k: {"trades": int(n), **split(r, start=f"{st}-01-01")} for k, ((r, n), st) in R.items()}
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    print(f"{k:<28} n={v['trades']:>4} ALL {fmt(v['all'])} IS {fmt(v['is'])} OOS {fmt(v['oos'])}")
