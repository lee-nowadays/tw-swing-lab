"""第九批之一：把第五批的台美合併配法換成台幣計價（FRED DEXTAUS 美元兌台幣）。
用法：python -I research_new/bt_batch9_fx.py <repo_root> <etf.csv.gz> <out.json>"""
import json
import sys

import pandas as pd

_b5 = open(__file__.replace("bt_batch9_fx.py", "bt_batch5.py"), encoding="utf-8").read()
_b5 = _b5.replace('__file__.replace("bt_batch5.py"', '__file__.replace("bt_batch9_fx.py"')
exec(_b5.split("\nR = {}")[0])

fx = pd.read_csv(__file__.replace("bt_batch9_fx.py", "data/usdtwd.csv"))
fx.columns = ["date", "v"]
fx["date"] = pd.to_datetime(fx.date)
fx["v"] = pd.to_numeric(fx.v, errors="coerce")
fx = fx.dropna().set_index("date").v
f_tw = us_known_before(idx, fx)  # 台股當天之前最後一個匯率（和美股收盤對齊）
fxr = (f_tw / f_tw.shift(1) - 1).fillna(0.0)
for k in [k for k in S if k.startswith("us_")]:
    S[k + "_twd"] = (1 + S[k]) * (1 + fxr) - 1

R = {"美元兌台幣本身": fxr}
for k in ("us_hold", "us_200", "us_u6"):
    R[f"單一 {k}（美元）"] = S[k]
    R[f"單一 {k}（台幣）"] = S[k + "_twd"]
R["單一 tw_site"] = S["tw_site"]
R["單一 tw_t3"] = S["tw_t3"]
R["0050/QQQ 各半（台幣）"] = combo({"tw_hold": 0.5, "us_hold_twd": 0.5})
for wt in (0.3, 0.5, 0.7):
    R[f"台現行{int(wt*100)}＋美200MA{int((1-wt)*100)}（台幣）"] = combo({"tw_site": wt, "us_200_twd": 1 - wt})
R["台T3 50＋美U6 50（台幣）"] = combo({"tw_t3": 0.5, "us_u6_twd": 0.5})

out = {k: split(r, start="2016-01-01") for k, r in R.items()}
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    print(f"{k:<30} ALL {fmt(v['all'])} IS {fmt(v['is'])} OOS {fmt(v['oos'])}")
