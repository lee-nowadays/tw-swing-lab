"""第五批（2026-12-22 晚）：台美兩套規則合在一起的配法。
每個「袖子」先各自算日報酬（含成本），再用每月初再平衡、月中漂移的方式合併（再平衡另扣成本）。
美股袖子用台股日曆（取台股當天之前最後一個美股收盤），不含匯率。
用法：python -I research_new/bt_batch5.py <repo_root> <etf.csv.gz> <out.json>"""
import json
import sys

import numpy as np
import pandas as pd

_src = open(__file__.replace("bt_batch5.py", "bt.py"), encoding="utf-8").read()
exec(_src.split("R = {}")[0])
exec(_src[_src.index("def us_known_before"):_src.index("START_TW =")])
_b4 = open(__file__.replace("bt_batch5.py", "bt_batch4.py"), encoding="utf-8").read()
exec(_b4[_b4.index("def hyst200"):_b4.index("nxt = lambda")])
nxt = lambda s: s.shift(1).fillna(False).astype(bool)
OUTF = sys.argv[3]
fmt = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}" if x else "-"

tw, us = tw_prices(), us_prices()
idx = tw["0050"].index.intersection(tw["00631L"].index)
TWS = {k: tw[k] for k in ("0050", "00631L")}
tx = tw["TAIEX"].close.reindex(idx)
site = hyst200(tx, 0.02)
t3 = early(tx, site, 0.15, 50)


def tw_w(flag):
    f = flag.reindex(idx).fillna(False).astype(bool)
    return pd.DataFrame({"0050": (~f).astype(float), "00631L": f.astype(float)}, index=idx)


# 台股袖子
S = {}
S["tw_hold"] = run(pd.DataFrame({"0050": 1.0, "00631L": 0.0}, index=idx), TWS, TW_BUY, TW_SELL)[0]
S["tw_site"] = run(tw_w(nxt(site)), TWS, TW_BUY, TW_SELL)[0]
S["tw_t3"] = run(tw_w(nxt(site) | nxt(t3)), TWS, TW_BUY, TW_SELL)[0]

# 美股袖子：先在美股日曆算，再把日報酬折到台股日曆（台股某天 = 前一台股日之後到當天之前的美股報酬累積）
def us_sleeve(w, px):
    r, _ = run(w, px, US_SIDE, US_SIDE)
    eq = (1 + r).cumprod()
    e = us_known_before(idx, eq)
    return (e / e.shift(1) - 1).fillna(0.0)


ui = us["QQQ"].index[us["QQQ"].index >= "2006-07-01"]
qc = us["QQQ"].close.reindex(ui)
qbase = qc > ma(qc, 200)
qe = early(qc, qbase, 0.15, 50)
U = {s: us[s] for s in ("QQQ", "QLD")}
uw = lambda q, l: pd.DataFrame({"QQQ": q.astype(float), "QLD": l.astype(float)}, index=ui)
F = pd.Series(False, index=ui)
S["us_hold"] = us_sleeve(uw(pd.Series(True, index=ui), F), U)
S["us_200"] = us_sleeve(uw(nxt(qbase), F), U)
S["us_u6"] = us_sleeve(uw(nxt(qbase) | nxt(qe), F), U)
S["us_qld200"] = us_sleeve(uw(F, nxt(qbase)), U)               # 站上 200MA 拿 QLD，否則現金
S["us_qld200_band"] = us_sleeve(uw(F, nxt(hyst200(qc, 0.02))), U)  # 同上加 ±2% 遲滯（照抄台股）


def combo(parts, cost=TW_BUY):
    """parts: {sleeve: weight}；每月第一個交易日再平衡。"""
    r = pd.DataFrame({k: S[k] for k in parts}).fillna(0.0)
    w0 = pd.Series(parts)
    first = tom_flag(r.index, 0, 1)
    val = w0.copy()
    out = []
    for d, row in r.iterrows():
        if first[d]:
            tot = val.sum()
            tgt = w0 * tot
            c = (tgt - val).abs().sum() / tot * cost
            val = tgt * (1 - c)
        prev = val.sum()
        val = val * (1 + row)
        out.append(val.sum() / prev - 1)
    return pd.Series(out, index=r.index)


R = {}
for k in S:
    R[f"單一 {k}"] = S[k]
R["0050/QQQ 各半一直抱"] = combo({"tw_hold": 0.5, "us_hold": 0.5})
for wt in (0.3, 0.5, 0.7):
    R[f"台現行{int(wt*100)}＋美200MA{int((1-wt)*100)}"] = combo({"tw_site": wt, "us_200": 1 - wt})
R["台T3 50＋美U6 50"] = combo({"tw_t3": 0.5, "us_u6": 0.5})
R["台現行50＋美QLD200 50"] = combo({"tw_site": 0.5, "us_qld200": 0.5})
R["台現行50＋美QLD200±2% 50"] = combo({"tw_site": 0.5, "us_qld200_band": 0.5})
R["台T3 50＋美QLD200±2% 50"] = combo({"tw_t3": 0.5, "us_qld200_band": 0.5})

out = {k: split(r, start="2016-01-01") for k, r in R.items()}
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    print(f"{k:<26} ALL {fmt(v['all'])} IS {fmt(v['is'])} OOS {fmt(v['oos'])}")
# 每年報酬（看哪幾年救了）
yr = pd.DataFrame({k: (1 + R[k]).groupby(R[k].index.year).prod() - 1 for k in
                   ["單一 tw_hold", "單一 tw_site", "台現行50＋美200MA50", "台T3 50＋美QLD200±2% 50"]})
print((yr[yr.index >= 2016] * 100).round(0).to_string())
