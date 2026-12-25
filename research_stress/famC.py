"""C 族彙總：讀 scratch 裡 C1–C4 的中間檔，寫 out/famC.json（只有彙總，沒有每日序列）。
重跑順序：famC_c3.py check；famC_c3.py run 20|60|120；famC_c3.py finer 20|60|120；famC_c3.py run 60 400；famC_c3.py orig 1|250；famC_c4.py；famC_c12.py；famC_verify.py；famC.py
"""
import glob, hashlib, json, os
from collections import OrderedDict
import numpy as np
import pandas as pd
import famC_c3 as K
import stresslib as S

SC = "/home/claude/scratch/famC/"
HERE = os.path.dirname(os.path.abspath(__file__))
R4 = lambda x: round(float(x), 4)
rng = np.random.default_rng(7)
BIX = rng.integers(0, 5000, (400, 5000))


def st(x):
    qs = np.quantile(x, [.05, .5, .95]); b = np.quantile(x[BIX], [.05, .5, .95], axis=1).std(1)
    return {"p5": R4(qs[0]), "p50": R4(qs[1]), "p95": R4(qs[2]), "se": [R4(v) for v in b]}


def prob(x):
    p = float(np.mean(x)); return {"p": R4(p), "se": R4(np.sqrt(p * (1 - p) / len(x)))}


def load(tag, L, n, pre=200):
    return dict(np.load(f"{SC}c3_{tag}_{L}_{n}_{pre}.npz"))


def cell(z):
    o = {"d_per_day": round(float(z["d"]), 7), **{f"P_{f}": prob(z[f]) for f in ("F1", "F2", "F3", "F4")}}
    for k in K.ACC:
        o[k] = {"cagr": st(z[k + "_cagr"]), "mdd": st(z[k + "_mdd"]), "P_mdd_lt_-50": prob(z[k + "_mdd"] < -.5)}
    o["diff_0050"] = st(z["rule_cagr"] - z["h0_cagr"]); o["diff_mix"] = st(z["rule_cagr"] - z["mix_cagr"])
    o["P_mdd_10pp_deeper"] = prob(z["rule_mdd"] < z["h0_mdd"] - .10)
    o["P_rule_le_2x"] = prob(z["rule_cagr"] <= z["h2_cagr"])
    o["w_mean"] = R4(z["w"].mean()); o["trades_p50"] = float(np.median(z["trades"]))
    return o


def cross(xs, ys):
    """x 由小到大，y 第一次由負轉正的線性內插；沒有就 None。"""
    for a, b, c, d in zip(xs[:-1], xs[1:], ys[:-1], ys[1:]):
        if c < 0 <= d: return float(a + (b - a) * (-c) / (d - c))
    return None


def breakeven(zs, bench):
    X = [z["h0_cagr"] for z in zs]; Y = [z["rule_cagr"] - z[bench + "_cagr"] for z in zs]
    pt = cross([np.median(x) for x in X], [np.median(y) for y in Y])
    b = [cross([np.median(x[i]) for x in X], [np.median(y[i]) for y in Y]) for i in BIX[:200]]
    ok = [v for v in b if v is not None]
    return {"0050_annual": None if pt is None else R4(pt), "mc_se": R4(np.std(ok)) if len(ok) > 100 else None, "median_diff": [R4(np.median(y)) for y in Y], "at_0050": [R4(np.median(x)) for x in X]}


def count(rows, keys):
    return {k: {"fail": int(sum(r[k] for r in rows)), "n": len(rows), "share": R4(np.mean([r[k] for r in rows])), "grade": S.grade(float(np.mean([r[k] for r in rows])))} for k in keys}


def main():
    out = OrderedDict(); p = K.pool()
    e, tr = S.run_engine(S.target_assets(S.LIVE, S.tw_assets()["TAIEX"]["close"]))
    e0 = e / e.iloc[0]
    out["baseline_engine"] = {"cagr": R4(e0.iloc[-1] ** (365.25 / (pd.Timestamp(e.index[-1]) - pd.Timestamp(e.index[0])).days) - 1), "mdd": R4((e / e.cummax() - 1).min()), "buys": int(sum(1 for t in tr if (t.get("side") if isinstance(t, dict) else t.side) == "buy"))}
    c12 = json.load(open(SC + "c12.json"))
    out["pool"] = {"days": len(p["rt"]), "per_year": R4(p["ppy"]), "0050_vol": R4(p["r0"].std() * np.sqrt(250)), "2x_minus_2times0050_per_year": R4((p["r2"] - 2 * p["r0"]).mean() * p["ppy"]), "beta_2x_on_0050": R4(np.cov(p["r2"], p["r0"])[0, 1] / p["r0"].var(ddof=1))}
    # C1
    c1 = {}
    for th, rows in c12["C1"].items():
        g = {"全部": rows, "跌": [r for r in rows if r["kind"] == "跌"], "漲": [r for r in rows if r["kind"] == "漲"]}
        g["只算規則有拿過正二的段"] = [r for r in rows if r["w"] > 0]
        c1[th] = {"segments": rows, "count": {k: count([r["fail"] for r in v], ["F1_return", "F2_sharpe", "F3_crash", "F4_timing"]) for k, v in g.items() if v}}
        comp = lambda v, k: R4(np.prod([1 + r[k] for r in v]) - 1)
        c1[th]["compound"] = {k: {a: comp(g[k], a) for a in ("rule", "h0", "h2", "mix", "mixall")} for k in ("跌", "漲")}
    out["C1"] = c1
    # C2（只數事前分界的 10 格；全期分界是對照）
    c2 = {}
    for per, d in c12["C2"].items():
        use = [v["fail"] for k, v in d.items() if "對照" not in k and "fail" in v]
        c2[per] = {"cells": d, "count": count(use, ["F1", "F2", "F3", "F4"])}
    out["C2"] = c2
    # C3
    c3 = {}; order = ["-5%", "0%", "+5%", "+10%", "原樣"]
    r0 = c12["R0"]
    for L in (20, 60, 120):
        zs = [load("run", L, n) for n in order]
        c3[str(L)] = {n: cell(z) for n, z in zip(order, zs)}
        c3[str(L)]["breakeven_vs_0050"] = breakeven(zs, "h0"); c3[str(L)]["breakeven_vs_mix"] = breakeven(zs, "mix")
        z = zs[-1]
        c3[str(L)]["actual_percentile_in_原樣"] = {"rule_minus_0050": R4((z["rule_cagr"] - z["h0_cagr"] < .3038 - .1836).mean()), "rule_minus_mix": R4((z["rule_cagr"] - z["mix_cagr"] < .3038 - .2702).mean()), "rule_mdd_deeper_than_actual": R4((z["rule_mdd"] < r0["rule"]["mdd"]).mean())}
    grid = [c3[str(L)][n] for L in (20, 60, 120) for n in order]
    out["C3"] = {"by_L": c3, "count_cells_majority_fail": {f: {"fail": sum(c[f"P_{f}"]["p"] > .5 for c in grid), "n": 15} for f in ("F1", "F2", "F3", "F4")},
                 "count_paths": {f: {"share": R4(np.mean([c[f"P_{f}"]["p"] for c in grid])), "n": 75000, "grade": S.grade(np.mean([c[f"P_{f}"]["p"] for c in grid]))} for f in ("F1", "F2", "F3", "F4")},
                 "count_paths_by_drift": {n: {f: R4(np.mean([c3[str(L)][n][f"P_{f}"]["p"] for L in (20, 60, 120)])) for f in ("F1", "F2", "F3", "F4")} for n in order}}
    # C4
    c4 = json.load(open(SC + "c4.json")); grp = {"全部23": list(c4), "盤整12": [k for k in c4 if "盤整" in k], "下跌5": [k for k in c4 if "型" in k or "慢跌" in k], "跳空6": [k for k in c4 if "跳空" in k]}
    out["C4"] = {"generator_sha256": hashlib.sha256(open(os.path.join(HERE, "famC_paths.py"), "rb").read()).hexdigest(), "sha_before_results": open(SC + "paths_sha_before_results.txt").read().split()[0], "scenarios": c4,
                 "count": {g: {v: count([{f: c4[k][v]["fail"][f] > .5 for f in ("F1", "F2", "F3", "F4")} for k in ks], ["F1", "F2", "F3", "F4"]) for v in ("骨架", "雜訊")} for g, ks in grp.items()}}
    # 登記外
    ex = {}
    for L in (20, 60, 120):
        fine = ["+2%", "+3%", "+4%", "+5%", "+6%", "+7%", "+8%", "+10%", "+12%", "+14%", "+16%"]
        zs = [load("run" if n in ("+5%", "+10%") else "finer", L, n) for n in fine]
        ex[f"finer_L{L}"] = {"P_F1": {n: R4(z["F1"].mean()) for n, z in zip(fine, zs)}, "P_F4": {n: R4(z["F4"].mean()) for n, z in zip(fine, zs)}, "breakeven_vs_0050": breakeven(zs, "h0")}
    ex["pre400_L60"] = {n: cell(load("run", 60, n, 400)) for n in order}
    for L in (1, 250): ex[f"原樣_L{L}"] = cell(load("orig", L, "原樣"))
    out["verify"] = json.load(open(SC + "verify.json"))
    out["unregistered"] = ex
    json.dump(out, open(os.path.join(HERE, "out", "famC.json"), "w"), ensure_ascii=False, indent=1)
    print(out["baseline_engine"], out["pool"])
    for th in c1: print(th, json.dumps(c1[th]["count"], ensure_ascii=False), c1[th]["compound"])
    for per in c2: print(per, c2[per]["count"])
    for L in c3:
        for n in order:
            c = c3[L][n]; print(L, n, "F1", c["P_F1"], "F2", c["P_F2"]["p"], "F3", c["P_F3"]["p"], "F4", c["P_F4"], "dd50", c["rule"]["P_mdd_lt_-50"], c["h0"]["P_mdd_lt_-50"]["p"], c["h2"]["P_mdd_lt_-50"]["p"], c["mix"]["P_mdd_lt_-50"]["p"], "10pp", c["P_mdd_10pp_deeper"]["p"], *[(k, c[k]["cagr"]) for k in K.ACC], "MDD", c["rule"]["mdd"]["p50"], c["h0"]["mdd"]["p50"], "d0050", c["diff_0050"], "dmix", c["diff_mix"], c["P_rule_le_2x"]["p"], c["w_mean"])
        print(c3[L]["breakeven_vs_0050"], c3[L]["breakeven_vs_mix"], c3[L]["actual_percentile_in_原樣"])
    print(out["C3"]["count_cells_majority_fail"], out["C3"]["count_paths"], out["C3"]["count_paths_by_drift"])
    print(json.dumps(out["C4"]["count"], ensure_ascii=False)); print(out["C4"]["generator_sha256"] == out["C4"]["sha_before_results"])
    for L in (20, 60, 120): print(ex[f"finer_L{L}"])
    for L in (1, 250): c = ex[f"原樣_L{L}"]; print(L, c["P_F1"], c["P_F4"], c["diff_mix"], c["P_F3"])


if __name__ == "__main__":
    main()
