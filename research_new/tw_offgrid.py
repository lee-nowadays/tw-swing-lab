"""第十二批：T3＋停損＋空手低波動 的參數網格（Actions 跑，只輸出彙總）。"""
"""第十一批：現行規則（或 T3、T3＋停損）空手時，不抱 0050，改抱低波動 30 檔（或低波動＋殖利率 30 檔）。
只在 Actions 跑，只輸出彙總數字。用法：python research_new/tw_offgrid.py <twswing.sqlite> <repo_root> <out.json>
近似：兩條腿各自算日報酬（含各自成本），每天依開關取其中一條；切換那天另扣一次個股買賣成本。"""
import json
import sys

import numpy as np
import pandas as pd

DB, REPO, OUTF = sys.argv[1], sys.argv[2], sys.argv[3]
sys.argv = [sys.argv[0], DB, "/dev/null"]
_src = open(__file__.replace("tw_offgrid.py", "tw_stocks.py"), encoding="utf-8").read()
exec(_src.split("\nR = {}")[0])

LOW = {n: run(weights(month_end, lambda d, n=n: vol.loc[d, universe(d)].dropna().nsmallest(n).index))[0] for n in (20, 30, 50)}
low = LOW[30]


def lv_dy(d):
    u = universe(d)
    v = vol.loc[d, u].dropna()
    y = Y.loc[d, v.index]
    return (v.rank() + (-y).rank()).nsmallest(30).index


lvdy = run(weights(month_end, lv_dy))[0]

# ETF（repo 的 data/market）
px = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"])
cae = pd.read_csv(f"{REPO}/data/market/corporate_actions.csv", parse_dates=["date"])
E = {}
for sid, d in px.groupby("stock_id"):
    d = d.set_index("date").sort_index()[["open", "close"]].astype(float)
    f = pd.Series(1.0, index=d.index)
    for _, r in cae[cae.stock_id == sid].iterrows():
        f[d.index < r.date] *= r.after_price / r.before_price
    E[sid] = d.mul(f, axis=0)
ix = E["0050"].index.intersection(E["00631L"].index).intersection(low.index)
EB, ES = 0.001425 * 0.6 + 0.001, 0.001425 * 0.6 + 0.002


def etf_ret(sym):
    o, c_ = E[sym].open.reindex(ix), E[sym].close.reindex(ix)
    return (c_ / c_.shift(1) - 1).fillna(0.0)


r50, rlev = etf_ret("0050"), etf_ret("00631L")
tx = E["TAIEX"].close.reindex(ix)
lc = E["00631L"].close.reindex(ix)
m200, m50 = tx.rolling(200).mean(), tx.rolling(50).mean()


def hyst(on_, off_):
    st, cur = [], False
    for a, b in zip(on_, off_):
        if not cur and a: cur = True
        elif cur and b: cur = False
        st.append(cur)
    return pd.Series(st, index=ix)


site = hyst((tx > m200 * 1.02).values, (tx < m200 * 0.98).values)
hi = tx.rolling(250, min_periods=120).max()
e3, armed, on_ = [], False, False
for v, h, m, s_ in zip(tx, hi, m50, site):
    if v <= h * 0.85: armed = True
    if s_: armed = on_ = False
    elif on_ and v < m: on_ = False
    elif armed and v > m: on_, armed = True, False
    e3.append(on_)
t3 = site | pd.Series(e3, index=ix)


def trail(flag, x=0.15):
    st, peak, stopped, prev = [], np.nan, False, False
    for s_, c_ in zip(flag, lc):
        if s_ and not prev: peak, stopped = c_, False
        if s_ and not stopped:
            peak = max(peak, c_)
            if c_ < peak * (1 - x): stopped = True
        st.append(bool(s_ and not stopped)); prev = s_
    return pd.Series(st, index=ix)


def mix(flag, off_ret, off_is_stock):
    f = flag.shift(2).fillna(False).astype(bool)  # 收盤決定、隔天開盤換 → 換後那天起的收盤對收盤報酬（保守多晚半天）
    r = np.where(f, rlev, off_ret.reindex(ix).fillna(0.0))
    sw = f.ne(f.shift(1)) & (f.index > f.index[0])
    cost = sw * ((EB + ES) + ((BUY + SELL) if off_is_stock else 0.0)) / 1.0
    return pd.Series(r, index=ix) - cost



"""網格：停損 10/15/20/25% × 空手資產（0050、低波動 20/30/50 檔），看是不是一片平原。"""
R = {}
for x in (0.10, 0.15, 0.20, 0.25):
    fl = trail(t3, x)
    R[f"T3＋停損{int(x*100)}% 空手0050"] = mix(fl, r50, False)
    for n, lr in LOW.items():
        R[f"T3＋停損{int(x*100)}% 空手低波動{n}"] = mix(fl, lr, True)
for n, lr in LOW.items():
    R[f"現行＋停損15% 空手低波動{n}"] = mix(trail(site, 0.15), lr, True)
out = {k: split(r) for k, r in R.items()}
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
fm = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}"
for k, v in out.items():
    print(f"{k:<26} ALL {fm(v['all'])} IS {fm(v['is'])} OOS {fm(v['oos'])}")
