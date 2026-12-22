"""第八批：加碼型定期定額（每月固定存一筆，跌破 200MA 多買、站上少買，剩的放現金不計息），和固定 1.5 倍對照。
用法：python -I research_new/bt_batch8.py <repo_root> <etf.csv.gz> <out.json>"""
import json
import sys

import numpy as np
import pandas as pd

_src = open(__file__.replace("bt_batch8.py", "bt.py"), encoding="utf-8").read()
exec(_src.split("R = {}")[0])
OUTF = sys.argv[3]
tw, us = tw_prices(), us_prices()


def irr(flows, final):
    """flows: 每月投入（正數），final: 期末價值。月 IRR 轉年化。"""
    n = len(flows)
    def npv(r):
        return sum(-f / (1 + r) ** i for i, f in enumerate(flows)) + final / (1 + r) ** n
    lo, hi = -0.99, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(mid) > 0: lo = mid
        else: hi = mid
    return (1 + mid) ** 12 - 1


def dca(px, sig_px, start, mode, buy_cost):
    o = px.open[px.index >= start]
    c = px.close[px.index >= start]
    s = sig_px.reindex(px.index)
    m200 = ma(s, 200)
    hi = s.rolling(250, min_periods=120).max()
    first = tom_flag(o.index, 0, 1)
    units, cash, flows = 0.0, 0.0, []
    for d in o.index[first.values]:
        flows.append(1.0)
        cash += 1.0
        p = s.shift(1).get(d, np.nan); m = m200.shift(1).get(d, np.nan); h = hi.shift(1).get(d, np.nan)  # 前一天收盤已知
        if mode == "plain" or np.isnan(m):
            amt = cash
        elif mode == "ma":      # 200MA 下：把現金全投；上：只投 0.5
            amt = cash if p < m else min(cash, 0.5)
        elif mode == "dd20":    # 平常投 0.5；跌離一年高點 20% 以上就全投
            amt = cash if p < h * 0.8 else min(cash, 0.5)
        units += amt * (1 - buy_cost) / o[d]
        cash -= amt
    final = units * c.iloc[-1] + cash
    return {"irr": round(irr(flows, final) * 100, 1), "x_contrib": round(final / len(flows), 2),
            "cash_left_pct": round(cash / final * 100, 1)}


out = {}
for name, px, sig, starts, cost in (
        ("0050", tw["0050"], tw["TAIEX"].close, ["2016-01-01", "2019-01-01", "2022-01-01"], TW_BUY),
        ("QQQ", us["QQQ"], us["QQQ"].close, ["2000-01-01", "2005-01-01", "2010-01-01", "2016-01-01", "2022-01-01"], US_SIDE)):
    for st in starts:
        for mode in ("plain", "ma", "dd20"):
            out[f"{name} {st[:4]} 起 {mode}"] = dca(px, sig, st, mode, cost)

# 固定 1.5 倍（0050、00631L 各半，每天回到各半，近似每月再平衡）vs 現行規則
idx = tw["0050"].index.intersection(tw["00631L"].index)
TWS = {k: tw[k] for k in ("0050", "00631L")}
fixed = run(pd.DataFrame({"0050": 0.5, "00631L": 0.5}, index=idx), TWS, TW_BUY, TW_SELL)[0]
out["固定1.5倍 0050+00631L 各半"] = split(fixed, start="2016-01-01")
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    print(k, v if "irr" in v else {p: (x["cagr"], x["mdd"], x["sharpe"]) for p, x in v.items()})
