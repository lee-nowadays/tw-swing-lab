"""台股第二批（2026-12-22）：季節（11-4 月）、農曆年前、跌深後收復 50MA 提早回正二。
用法：python -I research_new/bt_tw2.py <repo_root> <etf.csv.gz> <out.json>"""
import json
import sys

import numpy as np
import pandas as pd

src = open(__file__.replace("bt_tw2.py", "bt.py"), encoding="utf-8").read()
exec(src.split("R = {}")[0])
OUTF = sys.argv[3]
tw = tw_prices()
idx = tw["0050"].index.intersection(tw["00631L"].index)
TWS = {k: tw[k] for k in ("0050", "00631L")}
tx = tw["TAIEX"].close.reindex(idx)
m200, m50 = ma(tx, 200), ma(tx, 50)


def tw_w(flag):
    f = flag.reindex(idx).fillna(False).astype(bool)
    return pd.DataFrame({"0050": (~f).astype(float), "00631L": f.astype(float)}, index=idx)


def hyst(up_cond_fn):
    st, cur = [], False
    for v, m in zip(tx, m200):
        if np.isnan(m):
            st.append(False); continue
        if not cur and v > m * 1.02: cur = True
        elif cur and v < m * 0.98: cur = False
        st.append(cur)
    return pd.Series(st, index=idx)


site = hyst(None)
nxt = lambda s: s.shift(1).fillna(False).astype(bool)
R = {"TW 0050 一直抱": run(pd.DataFrame({"0050": 1.0, "00631L": 0.0}, index=idx), TWS, TW_BUY, TW_SELL),
     "TW 現行 加權200MA±2%": run(tw_w(nxt(site)), TWS, TW_BUY, TW_SELL)}

# S1 季節：11 月～4 月拿 00631L，5～10 月 0050
win = pd.Series(idx.month.isin([11, 12, 1, 2, 3, 4]), index=idx)
R["T1 11到4月正二 其餘0050"] = run(tw_w(win), TWS, TW_BUY, TW_SELL)
R["T1b 現行規則但5到10月不拿正二"] = run(tw_w(nxt(site) & win), TWS, TW_BUY, TW_SELL)

# T2 農曆年前：1/2 月裡最長休市前 5 個交易日拿 00631L
gap = pd.Series(idx[1:] - idx[:-1], index=idx[:-1]).dt.days
lny = []
for y in sorted(set(idx.year)):
    g = gap[(gap.index.year == y) & (gap.index.month <= 2)]
    if len(g) and g.max() >= 5:
        lny.append(g.idxmax())
flag = pd.Series(False, index=idx)
for d in lny:
    p = idx.get_loc(d)
    flag.iloc[max(0, p - 4):p + 1] = True
R["T2 農曆年前5天正二"] = run(tw_w(flag), TWS, TW_BUY, TW_SELL)
R["T2b 現行＋農曆年前5天正二"] = run(tw_w(nxt(site) | flag), TWS, TW_BUY, TW_SELL)

# T3 跌深收復：加權距一年高點跌超過 dd，之後收盤站回 50MA -> 提早拿正二，直到現行規則接手或跌破 50MA
hi = tx.rolling(250, min_periods=120).max()
for dd in (0.15, 0.20):
    st, armed, on_ = [], False, False
    for v, h, m5, s_ in zip(tx, hi, m50, site):
        if v <= h * (1 - dd):
            armed = True
        if s_:
            armed, on_ = False, False
        elif on_ and v < m5:
            on_ = False
        elif armed and v > m5:
            on_, armed = True, False
        st.append(on_)
    R[f"T3 跌{int(dd*100)}%後收復50MA提早正二"] = run(tw_w(nxt(site) | nxt(pd.Series(st, index=idx))), TWS, TW_BUY, TW_SELL)

out = {k: {"trades": int(n), **split(r, start="2016-01-01")} for k, (r, n) in R.items()}
json.dump({"lny_last_days": [str(d.date()) for d in lny], **out}, open(OUTF, "w"), ensure_ascii=False, indent=1)
f = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}"
for k, v in out.items():
    print(f"{k:<26} n={v['trades']:>4} ALL {f(v['all'])} IS {f(v['is'])} OOS {f(v['oos'])}")
print("農曆年前最後交易日", [str(d.date()) for d in lny])
