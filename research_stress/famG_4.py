"""自我驗算（另一種寫法）＋把 scratch 的彙總併成 out/famG.json。"""
import json
import numpy as np
import pandas as pd
import famG_core as G
import stresslib as S

rd = lambda f: json.load(open(f"{G.SCR}/{f}"))
v = {}
# 1 R0 基準
A = S.tw_assets(); on = S.on_signal(S.LIVE, S.tw_panel().market); r = S.switch_curve(np.asarray(on, bool), A["00631L"], A["0050"]); m = S.metrics(r["ret"])
v["R0基準"] = dict(cagr=round(m["cagr"], 4), mdd=round(m["mdd"], 4), trades=int(r["trade"].sum()))
# 2 美股 R1：獨立模擬器（不碰 twswing 引擎）＋直接用首尾算年化
p, _ = G.panel(); c, k = G.independent(p); y = (pd.Timestamp(c.index[-1]) - pd.Timestamp(c.index[0])).days / 365.25
x = c.to_numpy(); v["美股R1_獨立模擬"] = dict(cagr=round(float((x[-1] / x[0]) ** (1 / y) - 1), 4), mdd=round(float(min(x[i] / x[: i + 1].max() - 1 for i in range(len(x)))), 4), trades=k)
# 3 SPY 直接用還原價
s = S.us_asset("SPY"); a, b = s["open"]["2000-01-04"], s["close"].iloc[-1]; v["SPY_直接"] = round(float((b / a / 1.001) ** (1 / y) - 1), 4)
# 4 G1：純 Python 重算 R1 36 個月窗 F1 失效格數、全期回撤
D = json.load(open(S.ROOT / "results/backtest.json")); P = {q["id"]: [500000.0] + [float(z[1]) for z in q["monthly"]] for q in D["portfolios"]}
f1 = sum(P["breakout"][i + 36] / P["breakout"][i] <= P["hold_0050"][i + 36] / P["hold_0050"][i] for i in range(109)); pk = dd = 0
for z in P["breakout"]: pk = max(pk, z); dd = min(dd, z / pk - 1)
v["G1_R1_36月窗F1"] = [f1, 109]; v["G1_R1_月底回撤"] = round(dd, 4)
sat = (float(next(q for q in D["core_satellite_variants"] if q["id"] == "intraday_stop")["monthly"][-1][1]) - 0.7 * P["etf"][-1]) / 150000
v["盤中停損衛星_終值倍數"] = round(sat, 2)
# 超額報酬 t（月）
e = np.diff(P["breakout"]) / P["breakout"][:-1] - np.diff(P["hold_0050"]) / np.array(P["hold_0050"][:-1]); v["台股R1減0050_月超額t"] = round(float(e.mean() / e.std(ddof=1) * len(e) ** .5), 2)
e2 = np.diff(P["core_satellite"]) / P["core_satellite"][:-1] - np.diff(P["etf"]) / np.array(P["etf"][:-1]); v["R2減R0_月超額t"] = round(float(e2.mean() / e2.std(ddof=1) * len(e2) ** .5), 2)
cl = p.close["LITE"]["2025-09-05":"2026-06-15"]; ro = p.raw_close["LITE"]["2025-09-05":"2026-06-15"]
v["LITE_查核"] = dict(raw倍數=round(float(ro.iloc[-1] / ro.iloc[0]), 2), 還原倍數=round(float(cl.iloc[-1] / cl.iloc[0]), 2), 最大單日=round(float(cl.pct_change().max()), 3), 最小單日=round(float(cl.pct_change().min()), 3))
# 存活者偏差：扣／加多少
g2, g3, be = rd("g2.json"), rd("g3.json"), rd("bench.json")
ty = g3["base"]["trades"] / y; miss = 401 / (401 + 731); need = -g2["R1原參數_離SPY"]["全期"]
v["存活者偏差"] = dict(R1離SPY=g2["R1原參數_離SPY"]["全期"], 池250等權減RSP_2003起=round(be["對照RSP"]["2003-2026"]["池250等權"] - be["對照RSP"]["2003-2026"]["RSP"], 4), 全池等權減RSP=round(be["對照RSP"]["2003-2026"]["全池等權"] - be["對照RSP"]["2003-2026"]["RSP"], 4),
    每年筆數=round(ty, 1), 缺的股票占比=round(miss, 3), 缺的那些每筆要多賺才追平SPY=round(need / 0.2 / (ty * miss), 4), 現有每筆平均=g3["單筆報酬"]["mean"])
print(json.dumps(v, ensure_ascii=False, indent=1))
_, info = G.panel()
out = dict(family="G", generated="2026-12-25", G1=rd("g1.json"), G2=g2, G2_benchmarks=be, G3_top_trades=g3, G3_random_skip=rd("g3skip.json"), outside_prereg=rd("extra.json"), engine_vs_independent=rd("check.json"), data_cleaning=info, verify=v)
json.dump(out, open("out/famG.json", "w"), ensure_ascii=False, indent=1, default=float)
