"""外資買賣超和匯率的關係＋外資濾網（A01、A02；規格見 SPEC.md）。只在 GitHub Actions 讀研究資料庫跑，只輸出彙總數字。
用法：python -I research_desk/fx/actions_fx.py <twswing.sqlite> <repo_root> <out.json>

外資買賣超金額＝Σ（各證券 foreign_net 股數 × 當日收盤）；當日收盤後公布，用在隔天開盤成交（台股 t 收盤決定）。
相關係數用「外資淨買金額 ÷ 全市場成交金額」（去掉市場規模成長的影響）。
"""
import json
import sqlite3
import sys

import numpy as np
import pandas as pd

DB, REPO, OUT = sys.argv[1:4]
sys.path.insert(0, f"{REPO}/research_traders")
sys.path.insert(0, f"{REPO}/research_desk/fx")
import engine  # noqa: E402
import fxlib as F  # noqa: E402

c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
inst = pd.read_sql("SELECT stock_id, date, foreign_net FROM institutional WHERE date >= '2014-06-01'", c)
px = pd.read_sql("SELECT stock_id, date, close, turnover FROM prices WHERE date >= '2014-06-01'", c)
m = inst.merge(px[["stock_id", "date", "close"]], on=["stock_id", "date"], how="inner")
m["val"] = m.foreign_net.astype(float) * m.close.astype(float)
flow = m.groupby("date").val.sum()
flow.index = pd.to_datetime(flow.index)
turn = px.groupby("date").turnover.sum().astype(float)
turn.index = pd.to_datetime(turn.index)
ratio = (flow / turn.reindex(flow.index)).replace([np.inf, -np.inf], np.nan)

tw = engine.load_tw(REPO)
mk = F.Market(tw)
idx = mk.idx
fl = flow.reindex(idx)  # 沒有資料的日子當 NaN
coverage = float(fl[idx >= F.START].notna().mean())
fl = fl.fillna(0.0)
site = F.hyst200(tw["TAIEX"].close.reindex(idx)).values


def dedupe(ts):
    out, prev = [], None
    for t in ts:
        out.append(None if t == prev else t)
        prev = t
    return out


def lev(flag):
    return dedupe([{"00631L": 1.0} if f else {"0050": 1.0} for f in flag])


R = {}


def run(name, raw, cell):
    res = {"cell": cell}
    for lab, lim in (("raw", False), ("limited", True)):
        a = F.simulate(mk, raw, lim, 1.0)
        b = F.simulate(mk, raw, lim, 2.0)
        res[lab] = F.metrics(a, b)
    R[name] = res


for n in (20, 10, 60):
    pos = (fl.rolling(n).sum() > 0).values
    cell = "主格" if n == 20 else f"加總{n}日"
    run(f"A01 外資買賣超濾網 [{n}日]", lev(pos), cell)
    run(f"A02 現行規則＋外資確認 [{n}日]", lev(site & pos), cell)
run("B1 0050 抱著", [{"0050": 1.0}] + [None] * (len(idx) - 1), "基準")
run("B2 網站台股規則", lev(site), "基準")

# 匯率關聯（DEXTAUS 日期 t 的紐約中午，約等於台北 t 日 16:00 收盤之後的價位）
fxd = pd.read_csv(f"{REPO}/research_new/data/usdtwd.csv")
fxd.columns = ["date", "v"]
fx = pd.Series(pd.to_numeric(fxd.v, errors="coerce").values, index=pd.to_datetime(fxd.date)).dropna()
dfx = np.log(fx).diff()
d = pd.DataFrame({"ratio": ratio}).join(dfx.rename("dfx_same"), how="left")
d["dfx_next"] = dfx.shift(-1).reindex(d.index)
d["dfx_prev"] = dfx.shift(1).reindex(d.index)
txr = np.log(tw["TAIEX"].close).diff()
d["taiex_same"] = txr.reindex(d.index)
d["taiex_next"] = txr.shift(-1).reindex(d.index)
d = d[d.index >= F.START].dropna()


def cc(a, b, sub):
    return round(float(sub[a].corr(sub[b])), 3)


link = {"days": int(len(d)), "flow_coverage_tw_days": round(coverage, 3)}
for lab, sub in (("all", d), ("is", d[d.index < F.OOS]), ("oos", d[d.index >= F.OOS])):
    link[lab] = {"flow_vs_fx_same_day": cc("ratio", "dfx_same", sub),
                 "flow_vs_fx_next_day": cc("ratio", "dfx_next", sub),
                 "fx_prev_day_vs_flow": cc("ratio", "dfx_prev", sub),
                 "flow_vs_taiex_same_day": cc("ratio", "taiex_same", sub),
                 "flow_vs_taiex_next_day": cc("ratio", "taiex_next", sub)}
mo = d.groupby(d.index.to_period("M")).agg({"ratio": "mean", "dfx_same": "sum", "taiex_same": "sum"})
mo["taiex_next"] = mo.taiex_same.shift(-1)
mo = mo.dropna()
link["monthly"] = {"months": int(len(mo)), "flow_vs_fx": cc("ratio", "dfx_same", mo),
                   "flow_vs_taiex": cc("ratio", "taiex_same", mo), "flow_vs_next_month_taiex": cc("ratio", "taiex_next", mo)}
json.dump({"meta": {"window": [F.START, str(idx[-1].date())], "note": "只含彙總數字"}, "link": link, "results": R},
          open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps(link, ensure_ascii=False))
for k, v in R.items():
    print(k, v["raw"]["all"], v["raw"]["is"], v["raw"]["oos"], "| lim", v["limited"]["all"])
