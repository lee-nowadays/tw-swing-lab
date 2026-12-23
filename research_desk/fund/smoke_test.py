"""actions_fund.py 的煙霧測試（只用合成資料庫，不碰真實資料）。
用法：python -I research_desk/fund/smoke_test.py <repo_root> <workdir>
1. 做合成資料庫（make_synth_db.py，內含兩個前視陷阱）。
2. 照原樣跑 actions_fund.py；再跑一個故意「偷看」的版本（法人不落後一天、營收公布前 20 天就能用）。
3. 檢查：陷阱在正確版不生效、在偷看版生效；手算法人比率與營收可用日；各項限制在每個調整日都成立；下市股票有處理。
"""
import json
import runpy
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO, WORK = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
HERE = Path(__file__).resolve().parent
WORK.mkdir(parents=True, exist_ok=True)
DB = WORK / "synth.sqlite"
if DB.exists():
    DB.unlink()
subprocess.run([sys.executable, "-I", str(HERE / "make_synth_db.py"), str(REPO), str(DB)], check=True)


def run_script(path, out):
    old = sys.argv
    sys.argv = [str(path), str(DB), str(REPO), str(out)]
    try:
        return runpy.run_path(str(path), run_name="__main__")
    finally:
        sys.argv = old


G = run_script(HERE / "actions_fund.py", WORK / "out.json")

leak_dir = WORK / "leaky"
leak_dir.mkdir(exist_ok=True)
shutil.copy(HERE / "fundlib.py", leak_dir / "fundlib.py")
src = (HERE / "actions_fund.py").read_text()
a = "ratio = (val.rolling(20, min_periods=15).sum() / TV.rolling(20, min_periods=15).sum()).shift(1)"
b = 'rv["avail"] = rv.date + pd.Timedelta(days=10)'
assert src.count(a) == 1 and src.count(b) == 1
src = src.replace(a, a[:-len(".shift(1)")]).replace(b, 'rv["avail"] = rv.date - pd.Timedelta(days=20)')
(leak_dir / "actions_fund.py").write_text(src)
L = run_script(leak_dir / "actions_fund.py", WORK / "out_leaky.json")

checks = {}


def ok(name, cond, detail):
    checks[name] = {"pass": bool(cond), "detail": detail}


# 1. 法人落後一天：t 日分數和 t+1 日盤中報酬的橫斷面相關
def ic(T, AC, AO):
    nxt = (AC.shift(-1) / AO.shift(-1) - 1)
    days = [d for d in T.index if d >= pd.Timestamp("2016-01-01")][:-1]
    cs = []
    for d in days[::3]:
        x, y = T.loc[d], nxt.loc[d]
        m = x.notna() & y.notna()
        if m.sum() > 20:
            cs.append(np.corrcoef(x[m], y[m])[0, 1])
    return float(np.mean(cs))


ic_ok, ic_leak = ic(G["TRUST"], G["AC"], G["AO"]), ic(L["TRUST"], L["AC"], L["AO"])
ok("trust_lag_trap", abs(ic_ok) < 0.03 and ic_leak > 0.05, {"ic_correct": round(ic_ok, 4), "ic_leaky": round(ic_leak, 4)})

# 2. 營收可用日陷阱：衛星單獨（營收動能）在偷看版應明顯變好
ro, rl = json.load(open(WORK / "out.json"))["results"], json.load(open(WORK / "out_leaky.json"))["results"]
k = "F03 衛星單獨：營收動能20檔等權"
ew = ro["基準 股票池前300等權（月換）"]["all"]["cagr"]
ok("revenue_avail_trap", rl[k]["all"]["cagr"] - ro[k]["all"]["cagr"] > 5 and abs(ro[k]["all"]["cagr"] - ew) < 8,
   {"correct": ro[k]["all"]["cagr"], "leaky": rl[k]["all"]["cagr"], "universe_ew": ew})

# 3. 手算投信比率（t 日用 t−20～t−1）
con = sqlite3.connect(DB)
inst = pd.read_sql("SELECT stock_id, date, trust_net FROM institutional", con, parse_dates=["date"])
px = pd.read_sql("SELECT stock_id, date, close, turnover FROM prices", con, parse_dates=["date"])
rng = np.random.default_rng(1)
idx = G["idx"]
errs = []
for _ in range(5):
    s = rng.choice([c for c in G["stocks"] if G["C"][c].notna().sum() > 500])
    d = rng.choice(idx[(idx > "2017-01-01") & G["C"][s].notna().values])
    p_ = px[(px.stock_id == s) & (px.date < d)].sort_values("date").tail(20)
    t_ = inst[inst.stock_id == s].set_index("date").trust_net.reindex(p_.date).fillna(0.0)
    man = float((t_.values * p_.close.values).sum() / p_.turnover.sum())
    errs.append(abs(man - G["TRUST"].loc[d, s]))
ok("trust_ratio_manual", max(errs) < 1e-9, {"max_abs_err": max(errs)})

# 4. 營收可用日：月中 10 日以前只能看到上上個月營收
rev = pd.read_sql("SELECT stock_id, date, revenue_year, revenue_month FROM month_revenue", con, parse_dates=["date"])
s = G["stocks"][3]
d_before = idx[(idx >= "2020-03-02") & (idx <= "2020-03-10")][-1]
d_after = idx[idx >= "2020-03-11"][0]
v_b, v_a = G["REV1"].loc[d_before, s], G["REV1"].loc[d_after, s]
rv = G["rv"]
exp_b = rv[(rv.stock_id == s) & (rv.revenue_year == 2020) & (rv.revenue_month == 1)].yoy1.iloc[0]
exp_a = rv[(rv.stock_id == s) & (rv.revenue_year == 2020) & (rv.revenue_month == 2)].yoy1.iloc[0]
ok("revenue_available_after_10th", np.isclose(v_b, exp_b) and np.isclose(v_a, exp_a),
   {"before_11th_uses": "2020-01", "after_uses": "2020-02"})

# 5. 限制：重建多因子衛星（衛星 35%、TE 4%，最容易觸發）每個調整日的權重
tg, cn = G["satellite_strategy"](G["sc_multi"], sat=0.35, budget=0.04)
viol = []
IND, ADV20, NAV = G["IND"], G["ADV20"], G["NAV"]
for d, w in tg.items():
    st = {s: x for s, x in w.items() if s != "0050"}
    inv = sum(w.values())
    if not (0.70 - 1e-9 <= inv <= 0.95 + 1e-9):
        viol.append(("invested", str(d.date()), inv))
    if st and max(st.values()) > 0.10 + 1e-9:
        viol.append(("single", str(d.date())))
    ind = pd.Series(st).groupby(IND.reindex(list(st)).values).sum() if st else pd.Series(dtype=float)
    if len(ind) and ind.max() > 0.10 + 1e-9:
        viol.append(("industry", str(d.date()), float(ind.max())))
    for s, x in st.items():
        if x > 0.6 * ADV20.loc[d, s] / NAV + 1e-9:
            viol.append(("liquidity", str(d.date()), s))
    if "2330" in st:
        viol.append(("tsmc_in_satellite", str(d.date())))
ok("limits_hold_every_rebalance", not viol, {"violations": viol[:5], "limit_counts": cn})

# 6. 下市股票：下市前在股票池、之後不在；結果沒有缺值
dl = [s for s in G["stocks"] if G["C"][s].last_valid_index() < pd.Timestamp("2021-01-01")]
inu_before = any(dl[0] in G["UNIV"][d].index for d in G["ME"] if d < pd.Timestamp("2020-06-01"))
inu_after = any(dl[0] in G["UNIV"][d].index for d in G["ME"] if d > pd.Timestamp("2020-07-31"))
nan_res = [k for k, v in ro.items() if v["all"] is None or any(x is None for x in (v["all"]["cagr"], v["all"]["mdd"]))]
ok("delisted_handled", inu_before and not inu_after and not nan_res, {"delisted": len(dl), "nan_results": nan_res})

# 7. 0050 抱著和本機引擎（engine.load_tw）一致
loc = json.load(open(HERE / "results_local.json"))["基準 0050 抱著"]["all"]["cagr"]
ok("0050_matches_local", abs(ro["基準 0050 抱著"]["all"]["cagr"] - loc) < 0.1, {"actions": ro["基準 0050 抱著"]["all"]["cagr"], "local": loc})

# 8. TE 預算：故意設很小的預算，事前 TE 要剛好壓到預算
d = G["ME"][60]
names = list(G["UNIV"][d].index[:20].drop("2330", errors="ignore"))
c8 = G["new_cnt"]()
w8 = G["build"](d, names, 0.35, 0.015, c8, [])
st = pd.Series({s: x for s, x in w8.items() if s != "0050"})
p_ = G["POS"][d]
R = G["Rd"][list(st.index)].iloc[p_ - 119:p_ + 1].fillna(0.0).values
rb = G["r50"].iloc[p_ - 119:p_ + 1].values
act = R @ st.values + w8["0050"] * rb - rb
te8 = float(act.std() * np.sqrt(252))
ok("te_budget_binds", c8["te_scaled_months"] == 1 and abs(te8 - 0.015) < 0.0015, {"ex_ante_te": round(te8, 4), "budget": 0.015})

json.dump(checks, open(WORK / "smoke_checks.json", "w"), ensure_ascii=False, indent=1)
for k_, v in checks.items():
    print(("PASS " if v["pass"] else "FAIL ") + k_, json.dumps(v["detail"], ensure_ascii=False, default=str))
print("runtime_sec(synthetic):", G["cov"]["runtime_sec"])
sys.exit(0 if all(v["pass"] for v in checks.values()) else 1)
