"""G1：只用 results/backtest.json 已凍結的彙總（月底淨值、格點、成本壓力）套第 3 節標準。不碰台股個股原始資料。"""
import json
import numpy as np
import pandas as pd
import stresslib as S

D = json.load(open(S.ROOT / "results" / "backtest.json"))
PORT = {p["id"]: p for p in D["portfolios"]}
CAP = 500_000.0


def series(m):  # 月底淨值；最前面補 2015-01-05 的本金
    s = pd.Series({k: float(v) for k, v in m}); s.index = pd.PeriodIndex(s.index, freq="M")
    return pd.concat([pd.Series({s.index[0] - 1: CAP}), s])


V = {"R0": series(PORT["etf"]["monthly"]), "R1": series(PORT["breakout"]["monthly"]),
     "R2": series(PORT["core_satellite"]["monthly"]), "0050": series(PORT["hold_0050"]["monthly"])}
# 不再平衡的核心加衛星 = 七成 R0 + 三成個股，所以其他寫法的「衛星」可以從月底淨值反推
VAR = {v["id"]: series(v["monthly"]) for v in D["core_satellite_variants"]}


def mm(s):
    r = s.pct_change().dropna(); n = len(r)
    sd = r.std()
    return dict(cagr=float((s.iloc[-1] / s.iloc[0]) ** (12 / n) - 1), mdd=float((s / s.cummax() - 1).min()),
                sharpe=float(r.mean() / sd * 12 ** .5) if sd > 0 else 0.0)


def grade_cells(cells):
    o = {}
    for k in ("F1_return", "F2_sharpe", "F3_crash"):
        f = sum(c[k] for c in cells); o[k] = dict(fail=int(f), n=len(cells), share=round(f / len(cells), 3), grade=S.grade(f / len(cells)))
    return o


def windows(x, b, L):
    out = []
    for i in range(len(x) - L):
        m, q = mm(x.iloc[i:i + L + 1]), mm(b.iloc[i:i + L + 1])
        out.append(dict(start=str(x.index[i + 1]), end=str(x.index[i + L]), cagr=m["cagr"], bench=q["cagr"], mdd=m["mdd"], bench_mdd=q["mdd"], **S.fails(m, q)))
    return out


def main():
    R = {}
    b = V["0050"]
    for r in ("R1", "R2", "R0"):
        x = V[r]; o = {}
        yrs = []
        for y in range(2015, 2027):
            sel = (x.index.year == y) | (x.index == pd.Period(f"{y - 1}-12", "M"))
            m, q = mm(x[sel]), mm(b[sel])
            tot, btot = x[sel].iloc[-1] / x[sel].iloc[0] - 1, b[sel].iloc[-1] / b[sel].iloc[0] - 1
            f = S.fails(m, q)
            f["F1_return"] = bool(tot <= btot)
            yrs.append(dict(year=y, ret=round(tot, 4), bench=round(btot, 4), mdd=round(m["mdd"], 3), sharpe=round(m["sharpe"], 2), bench_sharpe=round(q["sharpe"], 2), **f))
        o["years"] = yrs; o["years_grade"] = grade_cells(yrs)
        o["years_grade_from2016"] = grade_cells(yrs[1:])
        for L in (12, 36):
            w = windows(x, b, L); o[f"roll{L}_grade"] = grade_cells(w)
            w2 = [c for c in w if c["start"] >= "2015-11"]; o[f"roll{L}_grade_from201511"] = grade_cells(w2)
            d = np.array([c["cagr"] - c["bench"] for c in w])
            o[f"roll{L}"] = dict(n=len(w), nonoverlap=144 // L, median_excess=round(float(np.median(d)), 4), worst_excess=round(float(d.min()), 4),
                                 worst_excess_window=[w[int(d.argmin())]["start"], w[int(d.argmin())]["end"]],
                                 worst_cagr=round(min(c["cagr"] for c in w), 4), worst_mdd=round(min(c["mdd"] for c in w), 4))
        per = {}
        for nm, (a, z) in {"全期": ("2014-12", "2026-12"), "2015-21": ("2014-12", "2021-12"), "2022-26": ("2021-12", "2026-12")}.items():
            m, q = mm(x[a:z]), mm(b[a:z]); per[nm] = {k: round(v, 4) for k, v in m.items()} | {"bench_" + k: round(v, 4) for k, v in q.items()} | S.fails(m, q)
        o["periods_monthly"] = per
        # 用公布的每日口徑數字再判一次
        pid = {"R1": "breakout", "R2": "core_satellite", "R0": "etf"}[r]; dd = {}
        for k in ("all", "in_sample", "out_of_sample"):
            m, q = PORT[pid][k], PORT["hold_0050"][k]
            f = S.fails(dict(cagr=m["cagr"], sharpe=m["sharpe"], mdd=m["max_drawdown"]), dict(cagr=q["cagr"], sharpe=q["sharpe"], mdd=q["max_drawdown"]))
            dd[k] = dict(cagr=m["cagr"], mdd=m["max_drawdown"], sharpe=m["sharpe"], pf=m["profit_factor"], trades=m["trades"], b_cagr=q["cagr"], b_mdd=q["max_drawdown"], b_sharpe=q["sharpe"], **f)
        o["periods_published"] = dd
        R[r] = o
    # 相關係數
    ret = pd.DataFrame({k: v.pct_change() for k, v in V.items()}).dropna()
    R["corr_monthly"] = {"全期": ret.corr().round(3).to_dict(), "2015-11起": ret["2015-11":].corr().round(3).to_dict(), "2022起": ret["2022-01":].corr().round(3).to_dict()}
    dn = ret[ret["0050"] < -0.05]
    R["months_0050_down5"] = dict(n=len(dn), mean={k: round(float(dn[k].mean()), 4) for k in dn}, R1_lost=int((dn["R1"] < 0).sum()))
    # 衛星加了什麼、少了什麼
    sat = {"實際 R1": V["R1"], "0050": V["0050"], "現金": V["0050"] * 0 + CAP, "R0 本身（＝不分衛星）": V["R0"]}
    R["satellite_vs_alternatives"] = {}
    for k, s in sat.items():
        c = 0.7 * V["R0"] + 0.3 * s
        R["satellite_vs_alternatives"][k] = {p: {a: round(v, 4) for a, v in mm(c[a0:z0]).items()} for p, (a0, z0) in {"全期": ("2014-12", "2026-12"), "2015-21": ("2014-12", "2021-12"), "2022-26": ("2021-12", "2026-12")}.items()}
    chk = 0.7 * V["R0"] + 0.3 * V["R1"]
    R["R2_identity_max_rel_err"] = round(float((chk / V["R2"] - 1).abs().max()), 5)
    w1 = 0.3 * V["R1"] / chk
    R["satellite_weight"] = {str(k): round(float(w1[k]), 3) for k in w1.index if k.month == 12} | {"max": round(float(w1.max()), 3), "max_month": str(w1.idxmax())}
    R["R2_minus_R0_by_year"] = {y["year"]: round(y["ret"] - z["ret"], 4) for y, z in zip(R["R2"]["years"], R["R0"]["years"])}
    for L in (12, 36):
        d = np.array([a["cagr"] - c["cagr"] for a, c in zip(windows(V["R2"], V["0050"], L), windows(V["R0"], V["0050"], L))])
        dm = np.array([a["mdd"] - c["mdd"] for a, c in zip(windows(V["R2"], V["0050"], L), windows(V["R0"], V["0050"], L))])
        R[f"R2_minus_R0_roll{L}"] = dict(n=len(d), share_worse_return=round(float((d < 0).mean()), 3), median=round(float(np.median(d)), 4), worst=round(float(d.min()), 4), best=round(float(d.max()), 4), share_deeper_dd=round(float((dm < 0).mean()), 3), median_dd_change=round(float(np.median(dm)), 4))
    # 反推其他寫法的個股衛星
    R["implied_satellite"] = {}
    for k in ("close_stop", "intraday_stop", "hindsight_universe"):
        s = (VAR[k] - 0.7 * V["R0"]) / 0.3
        s = s.where(s.index > s.index[0], CAP)
        R["implied_satellite"][k] = {p: {a: round(v, 4) for a, v in mm(s[a0:z0]).items()} | {"mult": round(float(s[a0:z0].iloc[-1] / s[a0:z0].iloc[0]), 2)} for p, (a0, z0) in {"全期": ("2014-12", "2026-12"), "2015-21": ("2014-12", "2021-12"), "2022-26": ("2021-12", "2026-12")}.items()}
    # 停損太遠不買
    R["skip_capped"] = {f"{v['id']}|skip={v['skip_if_stop_capped']}": {k: {q: v[k][q] for q in ("cagr", "max_drawdown", "sharpe", "trades", "profit_factor")} for k in ("in_sample", "out_of_sample", "all")} for v in D["stop_capped_variants"]}
    # 9 格格點（樣本內）
    q = D["bench_0050"]["in_sample"]; q = dict(cagr=q["cagr"], sharpe=q["sharpe"], mdd=q["max_drawdown"]); g = []
    for x in D["patterns"]["breakout"]["grid"] or []:
        m = x["in_sample"]; g.append(dict(n=x["params"]["opts"]["n"], trail=x["params"]["trail_ma"], cagr=m["cagr"], mdd=m["max_drawdown"], sharpe=m["sharpe"], pf=m["profit_factor"], **S.fails(dict(cagr=m["cagr"], sharpe=m["sharpe"], mdd=m["max_drawdown"]), q)))
    R["tw_grid_is"] = g
    if g: R["tw_grid_grade"] = grade_cells(g)
    c = D["patterns"]["breakout"]["best"]
    cs = D["patterns"]["breakout"]["cost_stress"]["in_sample"]
    R["cost_stress_is"] = dict(slippage=0.003, cagr=cs["cagr"], mdd=cs["max_drawdown"], sharpe=cs["sharpe"], pf=cs["profit_factor"], **S.fails(dict(cagr=cs["cagr"], sharpe=cs["sharpe"], mdd=cs["max_drawdown"]), q))
    R["halves_is"] = {k: {a: v[a] for a in ("cagr", "max_drawdown", "sharpe", "profit_factor")} | {"b_" + a: D["bench_0050"]["in_sample_halves"][k][a] for a in ("cagr", "max_drawdown", "sharpe")} for k, v in c["in_sample_halves"].items()}
    ls = D["light_compare"]["breakout"]["follow_light"]
    R["follow_light_R1"] = {k: {a: ls[k][a] for a in ("cagr", "max_drawdown", "sharpe", "profit_factor")} for k in ls}
    R["oos_standalone_R1"] = {k: c["out_of_sample"][k] for k in ("cagr", "max_drawdown", "sharpe", "trades", "profit_factor")} | {"bench": {k: D["bench_0050"]["out_of_sample"][k] for k in ("cagr", "max_drawdown", "sharpe")}, "oos_would_pass": D["patterns"]["breakout"]["oos_would_pass"]}
    # R1 靠哪幾個月（2015-11 起）
    r1 = ret["R1"]; top = r1.sort_values(ascending=False)
    base = V["R1"].iloc[-1] / CAP
    R["R1_drop_best_months"] = {k: round(float((base / np.prod(1 + top.iloc[:k])) ** (1 / 12) - 1), 4) for k in (0, 1, 3, 5, 10)}
    b0 = V["0050"].iloc[-1] / CAP; tb = ret["0050"].sort_values(ascending=False)
    R["0050_drop_best_months"] = {k: round(float((b0 / np.prod(1 + tb.iloc[:k])) ** (1 / 12) - 1), 4) for k in (0, 1, 3, 5, 10)}
    R["R1_peak_2026"] = dict(peak_month=str(V["R1"].idxmax()), dd_from_peak=round(float(V["R1"].iloc[-1] / V["R1"].max() - 1), 4))
    json.dump(R, open("/home/claude/scratch/famG/g1.json", "w"), ensure_ascii=False, indent=1)
    return R


if __name__ == "__main__":
    R = main()
    for r in ("R1", "R2", "R0"):
        o = R[r]; print("=====", r)
        for y in o["years"]: print(y["year"], y["ret"], y["bench"], y["mdd"], y["sharpe"], y["bench_sharpe"], int(y["F1_return"]), int(y["F2_sharpe"]), int(y["F3_crash"]))
        for k in o:
            if k != "years": print(k, json.dumps(o[k], ensure_ascii=False))
    for k in R:
        if k not in ("R0", "R1", "R2"): print(k, json.dumps(R[k], ensure_ascii=False))
