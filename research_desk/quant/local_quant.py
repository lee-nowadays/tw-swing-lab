"""量化／統計套利交易台：本機回測（Q01～Q07，美股），規格見 SPEC.md。
用法：python -I research_desk/quant/local_quant.py <repo_root> <usdata_dir> <out.json>
"""
import glob
import json
import sys
import time

import numpy as np
import pandas as pd

REPO, USD, OUT = sys.argv[1:4]
sys.path.insert(0, f"{REPO}/research_traders")
sys.path.insert(0, f"{REPO}/research_desk/quant")
from engine import evaluate, latch, load_us, sma  # noqa: E402
from qsim import adf_t, blend, period_ends, report, rolling_beta, simulate, stats  # noqa: E402

T0 = time.time()
US, RATES = load_us(f"{USD}/etf.csv.gz", f"{USD}/rates.csv.gz")
RF = RATES / 100 / 252            # engine 用 dtb3/100/252
SIDE, BORROW = 0.001, 0.0025
SECT = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
STOP = (0.10, 21)
START = "2001-01-01"
RES = {"meta": {"desk": "quant/stat-arb", "note": "數字＝年化%/最大跌幅%/Sharpe；IS≤2021、OOS≥2022；部位會漂移；美股每邊 0.10%、空單年 0.25%"}}


def frame(tickers, start="1999-01-01"):
    idx = US["SPY"].index
    idx = idx[idx >= start]
    O = pd.DataFrame({t: US[t].open.reindex(idx) for t in tickers})
    C = pd.DataFrame({t: US[t].close.reindex(idx) for t in tickers})
    return O, C


def run(targets, O, C, start, stop=STOP, delay=0, extra=None, name=None, bench=True):
    res = simulate(targets, O, C, SIDE, SIDE, BORROW, 0.0, RF, start, stop, 1.0, delay)
    res2 = simulate(targets, O, C, SIDE, SIDE, BORROW, 0.0, RF, start, stop, 2.0, delay)
    b = {"SPY": SPY_R} if bench else None
    out = report(res, RF, b, res2, extra)
    return out, res["r"]


def diag(targets, O, C, start, stop=STOP):
    """成本敏感度（診斷用，不是策略格）：零成本＝有沒有訊號；每邊 3bp＝機構 ETF 實際成本量級。"""
    out = {}
    for lbl, side, bor in (("零成本毛報酬", 0.0, 0.0), ("每邊3bp_借券0.25%", 0.0003, BORROW)):
        res = simulate(targets, O, C, side, side, bor, 0.0, RF, start, stop, 1.0, 0)
        r = res["r"]
        out[lbl] = {"all": stats(r), "is": stats(r[r.index < "2022"]), "oos": stats(r[r.index >= "2022"])}
    return out


# ---------------- 基準 ----------------
def base_returns(start):
    out, rs = {}, {}
    for sym in ("SPY", "QQQ"):
        d = US[sym]
        ev, r = evaluate(pd.DataFrame({sym: 1.0}, index=d.index), US, start, rf=RATES)
        out[f"{sym} 抱著"], rs[f"{sym} 抱著"] = ev, r
    q = US["QQQ"]
    f = latch(q.close > sma(q.close, 200), q.close < sma(q.close, 200))
    ev, r = evaluate(pd.DataFrame({"QQQ": f.astype(float)}), US, start, rf=RATES)
    out["QQQ 200日線"], rs["QQQ 200日線"] = ev, r
    return out, rs


BASE01, BR01 = base_returns(START)
BASE04, BR04 = base_returns("2004-01-01")
RES["baselines_2001"] = BASE01
RES["baselines_2004"] = BASE04
SPY_R = BR01["SPY 抱著"]
QQQMA = BR01["QQQ 200日線"]


def add_blend(out, r):
    q = QQQMA.reindex(r.index).dropna()
    bl = blend(q, r.reindex(q.index), 0.8)
    out["blend_80_qqq200_20_this"] = {"all": stats(bl), "is": stats(bl[bl.index < "2022"]), "oos": stats(bl[bl.index >= "2022"]),
                                      "qqq200_alone_same_window": stats(q)}
    return out


# ---------------- Q01 類股殘差反轉 ----------------
O9, C9 = frame(SECT + ["SPY"])
RET = C9.pct_change()
BETA120 = rolling_beta(RET[SECT], RET["SPY"], 120)
WEEKS = [d for d in period_ends(C9.index, "W-FRI") if d >= pd.Timestamp("2000-06-01")]
MONTHS = [d for d in period_ends(C9.index, "M") if d >= pd.Timestamp("2000-06-01")]


def hedge(w, betas, cap, cnt):
    """加 SPY 讓 beta＝0；超過上限就卡住並記數。"""
    h = -float((w * betas.reindex(w.index).fillna(1.0)).sum())
    if abs(h) > cap:
        cnt["hedge_cap"] += 1
        h = np.sign(h) * cap
    net = float((w * betas.reindex(w.index).fillna(1.0)).sum()) + h
    if abs(net) > 0.10:
        cnt["beta_band_breach"] += 1
    w = w.copy()
    w["SPY"] = w.get("SPY", 0.0) + h
    return w


def q01_targets(lb=5, long_only=False, rnd=None):
    cnt = {"hedge_cap": 0, "beta_band_breach": 0, "rebalances": 0}
    T, picks = {}, {}
    r5 = C9 / C9.shift(lb) - 1
    for d in WEEKS:
        b = BETA120.loc[d]
        if b.isna().any():
            continue
        e = (r5.loc[d, SECT] - b * r5.loc[d, "SPY"]).dropna()
        if len(e) < 9:
            continue
        if rnd is not None:
            e = pd.Series(rnd.permutation(len(e)), index=e.index, dtype=float)
        lo, hi = e.nsmallest(3).index, e.nlargest(3).index
        picks[d] = list(lo)
        w = pd.Series(0.0, index=SECT)
        w[lo] = 1 / 3
        if not long_only:
            w[hi] = -1 / 3
            w = hedge(w, b, 0.5, cnt)
        T[d] = (w, True)
        cnt["rebalances"] += 1
    return T, cnt, picks


out = {}
for lb in (5, 10, 21):
    T, cnt, _ = q01_targets(lb)
    o, r = run(T, O9, C9, START, extra=cnt)
    if lb == 5:
        o = add_blend(o, r)
        o2, _ = run(T, O9, C9, START, delay=1)
        o["delay_1day"] = {"all": o2["all"], "is": o2["is"], "oos": o2["oos"]}
        o3, _ = run(T, O9, C9, START, stop=None)
        o["no_stop"] = {"all": o3["all"], "is": o3["is"], "oos": o3["oos"]}
        o["cost_sensitivity"] = diag(T, O9, C9, START)
    out[f"回看{lb}日"] = o
# 隨機選類股（檢查模擬器）：5 個種子
rnd_res = []
for seed in range(5):
    T, _, _ = q01_targets(5, rnd=np.random.default_rng(seed))
    o, _ = run(T, O9, C9, START, stop=None, bench=False)
    rnd_res.append(o["all"]["cagr"])
out["隨機選類股_無停損_5種子_年化"] = rnd_res
rnd0 = []
for seed in range(5):
    T, _, _ = q01_targets(5, rnd=np.random.default_rng(seed))
    rnd0.append(stats(simulate(T, O9, C9, 0.0, 0.0, 0.0, 0.0, RF, START, None)["r"])["cagr"])
out["隨機選類股_零成本_無停損_5種子_年化（應接近國庫券）"] = rnd0
out["同期國庫券年化"] = round(float(((1 + RF.reindex(SPY_R.index).ffill().fillna(0)).prod()) ** (252 / len(SPY_R)) - 1) * 100, 2)
RES["Q01 美股類股殘差反轉（中性）"] = out
print("Q01", time.time() - T0, flush=True)

# ---------------- Q02 類股共整合配對 ----------------
LOGC = np.log(C9[SECT])
FORM = [d for d in period_ends(C9.index, "M") if d.month in (6, 12) and d >= pd.Timestamp("2000-06-01")]


def q02_targets(entry=2.0, stop_z=4.0, npairs=5, gross=0.4):
    cnt = {"hedge_cap": 0, "beta_band_breach": 0, "pairs_selected": 0, "pair_entries": 0, "z_stops": 0,
           "formations_with_no_pair": 0}
    T = {}
    idx = C9.index
    for f in FORM:
        k = idx.get_loc(f)
        if k < 252:
            continue
        win = LOGC.iloc[k - 251:k + 1]
        if win.isna().any().any():
            continue
        cand = []
        for i in range(9):
            for j in range(i + 1, 9):
                y, x = win.iloc[:, i].values, win.iloc[:, j].values
                X = np.column_stack([np.ones(252), x])
                (a, b), *_ = np.linalg.lstsq(X, y, rcond=None)
                if not 0.3 <= b <= 3:
                    continue
                e = y - a - b * x
                t = adf_t(e)
                if t < -3.34:
                    cand.append((t, SECT[i], SECT[j], a, b, e.std()))
        cand.sort()
        sel = cand[:npairs]
        cnt["pairs_selected"] += len(sel)
        if not sel:
            cnt["formations_with_no_pair"] += 1
        days = idx[k + 1:k + 127]
        state = {p[1:3]: 0 for p in sel}
        dead = set()
        prev_w = pd.Series(0.0, index=SECT + ["SPY"])
        for n_, d in enumerate(days):
            last = n_ == len(days) - 1
            for t_, yv, xv, a, b, sd in sel:
                key = (yv, xv)
                z = (LOGC.at[d, yv] - a - b * LOGC.at[d, xv]) / sd
                s = state[key]
                if last:
                    state[key] = 0
                    continue
                if s == 0 and key not in dead:
                    if z > entry:
                        state[key] = -1
                        cnt["pair_entries"] += 1
                    elif z < -entry:
                        state[key] = 1
                        cnt["pair_entries"] += 1
                elif s != 0:
                    if abs(z) > stop_z:
                        state[key] = 0
                        dead.add(key)
                        cnt["z_stops"] += 1
                    elif (s == -1 and z <= 0) or (s == 1 and z >= 0):
                        state[key] = 0
            w = pd.Series(0.0, index=SECT)
            for t_, yv, xv, a, b, sd in sel:
                s = state[(yv, xv)]
                if s:
                    w[yv] += s * gross / (1 + b)
                    w[xv] -= s * gross * b / (1 + b)
            if (w != 0).any():
                w = hedge(w, BETA120.loc[d], 0.5, cnt)
            else:
                w["SPY"] = 0.0
            w = w.reindex(SECT + ["SPY"]).fillna(0.0)
            ch = w[(w - prev_w).abs() > 1e-12]
            if len(ch):
                T[d] = (ch, False)
            prev_w = w
    return T, cnt


out = {}
for ent in (2.0, 1.5, 2.5):
    T, cnt = q02_targets(entry=ent)
    o, r = run(T, O9, C9, START, extra=cnt)
    if ent == 2.0:
        o = add_blend(o, r)
        o["cost_sensitivity"] = diag(T, O9, C9, START)
    out[f"進場z{ent}"] = o
RES["Q02 美股類股共整合配對"] = out
print("Q02", time.time() - T0, flush=True)


# ---------------- Q03 / Q04 比值均值回歸 ----------------
def ratio_targets(a, b, n, entry, start, beta_neutral=False, stop_z=4.0, tmax=63):
    O2, C2 = frame([a, b])
    L = np.log(C2[a] / C2[b])
    z = (L - L.rolling(n).mean()) / L.rolling(n).std()
    rr = C2.pct_change()
    bet = rolling_beta(rr[[a]], rr[b], 120)[a].clip(0.8, 1.6)
    cnt = {"entries": 0, "z_stops": 0, "time_stops": 0}
    T, s, age, blocked = {}, 0, 0, False
    for d in C2.index[C2.index >= pd.Timestamp(start) - pd.Timedelta(days=10)]:
        zz = z.at[d]
        if np.isnan(zz):
            continue
        new = s
        if s == 0:
            if blocked and abs(zz) < entry:
                blocked = False
            if not blocked and zz > entry:
                new = -1
            elif not blocked and zz < -entry:
                new = 1
            if new:
                cnt["entries"] += 1
                age = 0
        else:
            age += 1
            if abs(zz) > stop_z:
                new, blocked = 0, True
                cnt["z_stops"] += 1
            elif (s == -1 and zz <= 0) or (s == 1 and zz >= 0):
                new = 0
            elif age >= tmax:
                new, blocked = 0, True
                cnt["time_stops"] += 1
        if new != s:
            if new == 0:
                w = pd.Series({a: 0.0, b: 0.0})
            elif beta_neutral:
                bt = bet.at[d] if not np.isnan(bet.at[d]) else 1.0
                k = 2 / (1 + bt)
                w = pd.Series({a: new * k, b: -new * k * bt})
            else:
                w = pd.Series({a: float(new), b: -float(new)})
            T[d] = (w, True)
            s = new
    return T, cnt, O2, C2


for qid, (a, b, st, bn) in {"Q03 SPY／RSP 比值均值回歸": ("SPY", "RSP", "2004-01-01", False),
                            "Q04 QQQ／SPY 比值均值回歸（beta 中性）": ("QQQ", "SPY", START, True)}.items():
    out = {}
    for n in (20, 60, 120):
        for ent in (1.5, 2.0, 2.5):
            T, cnt, O2, C2 = ratio_targets(a, b, n, ent, st, bn)
            o, r = run(T, O2, C2, st, extra=cnt)
            if (n, ent) == (60, 2.0):
                o = add_blend(o, r)
                # 實際 beta（對 SPY）
                g = r.reindex(SPY_R.index).dropna()
                o["realized_beta_vs_SPY"] = round(float(np.cov(g, SPY_R.reindex(g.index))[0, 1] / SPY_R.reindex(g.index).var()), 3)
            out[f"窗{n}_進場{ent}"] = o
    RES[qid] = out
print("Q03/Q04", time.time() - T0, flush=True)


# ---------------- Q05 類股動能多空 ----------------
def q05_targets(skip_from):
    cnt = {"hedge_cap": 0, "beta_band_breach": 0}
    mom = C9.shift(21) / C9.shift(skip_from) - 1
    T = {}
    for d in MONTHS:
        m = mom.loc[d, SECT].dropna()
        b = BETA120.loc[d]
        if len(m) < 9 or b.isna().any():
            continue
        w = pd.Series(0.0, index=SECT)
        w[m.nlargest(3).index] = 1 / 3
        w[m.nsmallest(3).index] = -1 / 3
        T[d] = (hedge(w, b, 0.5, cnt), True)
    return T, cnt


out = {}
for lbl, sk in (("12-1", 252), ("6-1", 126)):
    T, cnt = q05_targets(sk)
    o, r = run(T, O9, C9, START, extra=cnt)
    if lbl == "12-1":
        o = add_blend(o, r)
        o["cost_sensitivity"] = diag(T, O9, C9, START)
    out[lbl] = o
RES["Q05 美股類股動能多空"] = out
print("Q05", time.time() - T0, flush=True)

# ---------------- Q06 散戶版：反轉多方腳＋SPY 200 日線 ----------------
_, _, PICKS = q01_targets(5)
spy = US["SPY"].close
F200 = latch(spy > sma(spy, 200), spy < sma(spy, 200)).reindex(C9.index).fillna(False)
out = {}
for lbl, use_f in (("加SPY200日線", True), ("不加濾網", False)):
    T, cur, on_prev = {}, None, None
    wk = set(PICKS)
    for d in C9.index[C9.index >= pd.Timestamp("2000-06-01")]:
        on = bool(F200.at[d]) if use_f else True
        if d in wk:
            cur = PICKS[d]
        if cur is None:
            continue
        if d in wk or on != on_prev:
            w = pd.Series(0.0, index=SECT)
            if on:
                w[cur] = 1 / 3
            T[d] = (w, True)
        on_prev = on
    o, r = run(T, O9, C9, START, stop=None)
    o["cost_sensitivity"] = diag(T, O9, C9, START, stop=None)
    out[lbl] = o
RES["Q06 散戶版 類股反轉多方腳"] = out
print("Q06", time.time() - T0, flush=True)

# ---------------- Q07 S&P 500 成份股 類股殘差反轉（存活者偏差） ----------------
parts = [pd.read_csv(f, parse_dates=["date"]) for f in sorted(glob.glob(f"{USD}/stocks_0*.csv.gz"))]
S = pd.concat(parts, ignore_index=True)
S = S[S.date >= "1999-01-01"].drop_duplicates(["ticker", "date"])
S["k"] = (S.adj_close / S.close).replace([np.inf, -np.inf], np.nan)
S["ao"] = S.open * S.k
S["dv"] = S.close * S.volume
idx = C9.index
SC = S.pivot(index="date", columns="ticker", values="adj_close").reindex(idx)
SO = S.pivot(index="date", columns="ticker", values="ao").reindex(idx)
RAW = S.pivot(index="date", columns="ticker", values="close").reindex(idx)
DV = S.pivot(index="date", columns="ticker", values="dv").reindex(idx).rolling(60, min_periods=40).mean()
del S, parts
SR = SC.pct_change(fill_method=None)
SEC_R = RET[SECT]
SPYR = RET["SPY"]
names = list(SC.columns)
print("Q07 data", SC.shape, time.time() - T0, flush=True)


def stdz(X):
    m = np.nanmean(X, axis=0)
    s = np.nanstd(X, axis=0)
    Z = (X - m) / np.where(s > 0, s, np.nan)
    return np.nan_to_num(Z), (~np.isnan(X)).sum(axis=0)


# 每月底類股歸屬（過去 252 日相關係數最高）
ASSIGN = {}
for d in MONTHS:
    k = idx.get_loc(d)
    if k < 252:
        continue
    X = SR.iloc[k - 251:k + 1].values
    E = SEC_R.iloc[k - 251:k + 1].values
    Zx, cntx = stdz(X)
    Ze, _ = stdz(E)
    corr = Ze.T @ Zx / 252
    best = np.array(SECT)[corr.argmax(axis=0)]
    ok = cntx >= 200
    ASSIGN[d] = pd.Series(best[ok], index=np.array(names)[ok])


def q07_targets(lb=5):
    cnt = {"hedge_cap": 0, "beta_band_breach": 0, "name_cap_hits": 0, "avg_names_long": 0, "weeks": 0}
    T = {}
    r5 = SC / SC.shift(lb) - 1
    sec5 = C9[SECT] / C9[SECT].shift(lb) - 1
    spy5 = C9["SPY"] / C9["SPY"].shift(lb) - 1
    mkeys = sorted(ASSIGN)
    for d in WEEKS:
        mk = [m for m in mkeys if m <= d]
        if not mk:
            continue
        asg = ASSIGN[mk[-1]]
        k = idx.get_loc(d)
        u = DV.loc[d].dropna()
        u = u[(RAW.loc[d, u.index] > 5) & r5.loc[d, u.index].notna()]
        u = u.nlargest(500).index.intersection(asg.index)
        if len(u) < 100:
            continue
        win = SR.iloc[k - 119:k + 1][u]
        secw = SEC_R.iloc[k - 119:k + 1]
        sec_of = asg[u]
        er = pd.Series(index=u, dtype=float)
        bspy = pd.Series(index=u, dtype=float)
        for s_ in SECT:
            m = sec_of.index[sec_of == s_]
            if len(m) == 0:
                continue
            x = secw[s_]
            Y = win[m]
            bet = (Y.sub(Y.mean())).mul(x - x.mean(), axis=0).mean() / x.var(ddof=0)
            er[m] = r5.loc[d, m] - bet.fillna(1.0) * sec5.at[d, s_]
        xs = SPYR.iloc[k - 119:k + 1]
        bspy = (win.sub(win.mean())).mul(xs - xs.mean(), axis=0).mean() / xs.var(ddof=0)
        longs, shorts = [], []
        for s_ in SECT:
            e = er[sec_of.index[sec_of == s_]].dropna()
            if len(e) < 10:
                continue
            q = max(1, int(len(e) * 0.1))
            longs += list(e.nsmallest(q).index)
            shorts += list(e.nlargest(q).index)
        wl = min(1 / len(longs), 0.02)
        ws = min(1 / len(shorts), 0.02)
        if 1 / len(longs) > 0.02 or 1 / len(shorts) > 0.02:
            cnt["name_cap_hits"] += 1
        w = pd.Series(0.0, index=names + ["SPY"])
        w[longs] = wl
        w[shorts] = -ws
        bb = bspy.reindex(longs + shorts).fillna(1.0)
        h = -float((w[longs + shorts] * bb).sum())
        if abs(h) > 0.5:
            cnt["hedge_cap"] += 1
            h = np.sign(h) * 0.5
        w["SPY"] = h
        if abs(float((w[longs + shorts] * bb).sum()) + h) > 0.1:
            cnt["beta_band_breach"] += 1
        T[d] = (w[w != 0], True)
        cnt["avg_names_long"] += len(longs)
        cnt["weeks"] += 1
    cnt["avg_names_long"] = round(cnt["avg_names_long"] / max(cnt["weeks"], 1), 1)
    return T, cnt


T7, cnt7 = q07_targets(5)
print("Q07 targets", time.time() - T0, flush=True)
OA = pd.concat([SO, O9[["SPY"]]], axis=1)
CA = pd.concat([SC, C9[["SPY"]]], axis=1)
o, r = run(T7, OA, CA, START, extra=cnt7)
o = add_blend(o, r)
o2, _ = run(T7, OA, CA, START, delay=1)
o["delay_1day"] = {"all": o2["all"], "is": o2["is"], "oos": o2["oos"]}
o3, _ = run(T7, OA, CA, START, stop=None)
o["no_stop"] = {"all": o3["all"], "is": o3["is"], "oos": o3["oos"], "cagr_cost2x": o3.get("cagr_cost2x")}
o["cost_sensitivity"] = diag(T7, OA, CA, START)
o["bias"] = "存活者偏差：只有現在還在或有價的成份股，沒有成份股歷史 → 結果是上限"
RES["Q07 S&P500 成份股類股殘差反轉（存活者偏差）"] = {"回看5日": o}
print("Q07", time.time() - T0, flush=True)

RES["meta"]["runtime_sec"] = round(time.time() - T0, 1)
with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(RES, fh, ensure_ascii=False, indent=1)
print("done", OUT)
