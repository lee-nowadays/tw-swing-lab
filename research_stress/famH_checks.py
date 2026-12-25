"""H2 成交時點、H4 選股／選規則偏差、H5 行情異常值、H3 附帶量化（2015 暖身期）。

    python famH_checks.py h2 | h4 | h5 | warmup
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stresslib as S  # noqa: E402

from twswing.analysis.etf import ETF_GRID, EtfRule, on_signal, target_assets  # noqa: E402
from twswing.analysis.panel import build_panel  # noqa: E402
from twswing.analysis.regime import compute_regime  # noqa: E402

OUT = Path("/home/claude/scratch/famH")
PERIODS = {"全期": (None, None), "2015–21": S.IS, "2022–26": S.OOS}
BUY, SELL = S.side_costs()


def save(name, d):
    (OUT / f"{name}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1, default=float))
    print(json.dumps(d, ensure_ascii=False, indent=1, default=float)[:9000])


# ---------- 獨立寫的逐日帳本（不用 stresslib.switch_curve） ----------
def ledger(on, A, B, lag=1, at="open", buy=BUY, sell=SELL):
    """on[i]＝第 i 天收盤後想拿 A。lag 天後在 at（open/close）成交；lag=0、at=close 是同一天收盤（做不到，只當對照）。
    任一邊那天沒有價格就順延。逐日記股數，回傳每日報酬。"""
    n = len(on)
    ra, rb = A["raw_ok"].to_numpy(), B["raw_ok"].to_numpy()
    px = {1: (A["open"].to_numpy(), A["close"].to_numpy()), 0: (B["open"].to_numpy(), B["close"].to_numpy())}
    cash, units, held = 1.0, 0.0, -1
    v = np.empty(n); trades = []; share_on = np.zeros(n)
    for i in range(n):
        def swap(p_i):
            nonlocal cash, units, held
            j = i - lag
            if j < 0:
                return
            w = int(on[j])
            if w == held or not (ra[i] and rb[i]):
                return
            if held >= 0:
                cash = units * px[held][p_i][i] * (1 - sell)
            units = cash / (px[w][p_i][i] * (1 + buy)); cash = 0.0; held = w
            trades.append(A.index[i])
        if at == "open":
            swap(0)
        else:
            pass
        val = cash if held < 0 else units * px[held][1][i]
        if at == "close":
            swap(1)
            val = cash if held < 0 else units * px[held][1][i]
        v[i] = val; share_on[i] = held == 1
    r = pd.Series(v, index=A.index).pct_change().fillna(0.0)
    return r, trades, pd.Series(share_on, index=A.index)


def assets(panel):
    out = {}
    for s in ("0050", "00631L", "TAIEX"):
        out[s] = pd.DataFrame({"open": panel.open[s], "close": panel.close[s].ffill(), "raw_ok": panel.open[s].notna()})
    return out


def judge(r, share, A, H50, per, w=None):
    a, b = PERIODS[per]
    m = S.metrics(S.cut(r, a, b)); bm = S.metrics(S.cut(H50, a, b))
    w = float(S.cut(share, a, b).iloc[1:].mean()) if w is None else w
    mix = S.metrics(S.cut(S.mix_curve(w, A["00631L"], A["0050"], "M"), a, b))
    return {"cagr": m["cagr"], "mdd": m["mdd"], "sharpe": m["sharpe"], "b_cagr": bm["cagr"], "b_mdd": bm["mdd"], "b_sharpe": bm["sharpe"],
            "w": w, "mix_cagr": mix["cagr"], "mix_mdd": mix["mdd"], **S.fails(m, bm, mix)}


# ---------- H2 ----------
def h2():
    P = S.tw_panel(); A = assets(P); on = on_signal(S.LIVE, P.market).to_numpy()
    H50 = S.hold_curve(A["0050"])
    var = {"當天收盤（做不到，對照）": (0, "close"), "隔天開盤（正式）": (1, "open"), "隔天收盤": (1, "close"), "晚一天開盤": (2, "open")}
    out = {"cells": {}, "check": {}}
    base = None
    for name, (lag, at) in var.items():
        r, tr, sh = ledger(on, A["00631L"], A["0050"], lag, at)
        if name.startswith("隔天開盤"):
            base = r
            sw = S.switch_curve(on, A["00631L"], A["0050"])
            eng, etr = S.run_engine(target_assets(S.LIVE, P.market))
            out["check"] = {"跟 switch_curve 每日報酬最大差": float((r - sw["ret"]).abs().max()), "跟引擎期末淨值比": float((1 + r).prod() / (eng.iloc[-1] / 500_000) - 1),
                            "換手次數": len(tr), "引擎買進次數": sum(t.side == "buy" for t in etr)}
            out["switch_dates"] = tr
        for per in PERIODS:
            out["cells"][f"{name}｜{per}"] = judge(r, sh, A, H50, per)
        out["cells"][f"{name}｜全期"]["trades"] = len(tr)
    # 每一次換手：隔天開盤 vs 訊號日收盤、vs 隔天收盤（正＝晚成交有利），不含第一次進場
    rows = []
    a, b = A["00631L"], A["0050"]
    for d in out["switch_dates"][1:]:
        i = list(a.index).index(d); w = bool(on[i - 1]); sgn = 1 if w else -1
        gap = (a.open.iloc[i] / a.close.iloc[i - 1]) / (b.open.iloc[i] / b.close.iloc[i - 1]) - 1
        intr = (a.close.iloc[i] / a.open.iloc[i]) / (b.close.iloc[i] / b.open.iloc[i]) - 1
        ma = P.market.rolling(200).mean().iloc[i - 1]
        rows.append({"fill": d, "to": "00631L" if w else "0050", "隔夜代價%": -sgn * gap * 100, "開盤到收盤%": sgn * intr * 100,
                     "加權離線%": (P.market.iloc[i - 1] / ma - 1) * 100})
    out["per_switch"] = rows
    save("h2", out)


# ---------- H4 ----------
def grid_curves(panel):
    A = assets(panel); score = compute_regime(panel)["score"]
    R, names, share = {}, [], {}
    for k, rule in enumerate(ETF_GRID()):
        on = on_signal(rule, panel.market, score).to_numpy()
        c = S.switch_curve(on, A["00631L"], A["0050"] if rule.off else None)
        R[k] = c["ret"]; share[k] = float((c["held"] == 1).mean()); names.append(rule)
    return pd.DataFrame(R), names, share, A


def ranks(m, key):
    return m[key].rank(ascending=False, method="min").astype(int)


def table(R, a, b):
    return pd.DataFrame({k: S.metrics(S.cut(R[k], a, b)) for k in R}).T[["cagr", "mdd", "sharpe"]].astype(float)


def psr(sr, sr0, n, sk, ku):
    from math import erf, sqrt
    z = (sr - sr0) * np.sqrt(n - 1) / np.sqrt(1 - sk * sr + (ku - 1) / 4 * sr ** 2)
    return 0.5 * (1 + erf(z / sqrt(2))), float(z)


def ppf(p):
    from statistics import NormalDist
    return NormalDist().inv_cdf(p)


def dsr(x, trial_sr, N):
    """x：挑中的規則每日序列；trial_sr：88 條的每日 Sharpe；N：有效試驗數。"""
    sr = x.mean() / x.std(); sk = ((x - x.mean()) ** 3).mean() / x.std() ** 3; ku = ((x - x.mean()) ** 4).mean() / x.std() ** 4
    g = 0.5772156649
    v = trial_sr.std(ddof=1)
    sr0 = 0.0 if N <= 1 else v * ((1 - g) * ppf(1 - 1 / N) + g * ppf(1 - 1 / (N * np.e)))
    p, z = psr(sr, sr0, len(x), sk, ku)
    return {"N": N, "sr_年化": sr * np.sqrt(250), "運氣門檻_年化": sr0 * np.sqrt(250), "DSR": p, "z": z}


def sb_index(n, L, rng):
    idx = np.empty(n, int); idx[0] = rng.integers(n); new = rng.random(n) < 1 / L; st = rng.integers(n, size=n)
    for i in range(1, n):
        idx[i] = st[i] if new[i] else (idx[i - 1] + 1) % n
    return idx


def h4():
    P = S.tw_panel(); R, rules, share, A = grid_curves(P); H50 = S.hold_curve(A["0050"])
    k0 = next(k for k, r in enumerate(rules) if r == S.LIVE)
    out = {"n_rules": len(rules), "note": "大盤分數 8 條用只有加權的分數（正式回測用全市場寬度，數字不同）"}
    first_ma = str(P.market.index[199])  # 200 日線第一次有值
    T = {"樣本內 2015–21": table(R, *S.IS), "樣本外 2022–26": table(R, *S.OOS), "全期": table(R, None, None),
         f"樣本內（{first_ma} 起，所有規則都有均線）": table(R, first_ma, S.IS[1])}
    b = {k: S.metrics(S.cut(H50, *v)) for k, v in (("樣本內 2015–21", S.IS), ("樣本外 2022–26", S.OOS), ("全期", (None, None)),
                                                   (f"樣本內（{first_ma} 起，所有規則都有均線）", (first_ma, S.IS[1])))}
    out["chosen"] = {k: {"cagr": t.cagr[k0], "sharpe": t.sharpe[k0], "mdd": t.mdd[k0], "rank_cagr": int(ranks(t, "cagr")[k0]), "rank_sharpe": int(ranks(t, "sharpe")[k0]),
                         "rank_mdd": int(t.mdd.rank(ascending=False, method="min")[k0]), "median_rule_cagr": t.cagr.median(), "0050": b[k]["cagr"],
                         "best": rules[int(t.cagr.idxmax())].describe(), "best_cagr": t.cagr.max(),
                         "share_rules_below_0050": float((t.cagr <= b[k]["cagr"]).mean())} for k, t in T.items()}
    i, o = T["樣本內 2015–21"], T["樣本外 2022–26"]
    out["IS_vs_OOS_rank_corr"] = {"cagr": float(i.cagr.rank().corr(o.cagr.rank())), "sharpe": float(i.sharpe.rank().corr(o.sharpe.rank()))}
    top = i.cagr.nlargest(10).index
    out["IS前10名在樣本外"] = {"平均名次": float(ranks(o, "cagr")[top].mean()), "名次": ranks(o, "cagr")[top].tolist(), "樣本外年化中位": float(o.cagr[top].median()), "全部88條樣本外年化中位": float(o.cagr.median())}
    on50 = [k for k, r in enumerate(rules) if r.off == "0050" and r.kind == "ma"]
    out["樣本內年化分布"] = {"max": i.cagr.max(), "p90": i.cagr.quantile(.9), "median": i.cagr.median(), "min": i.cagr.min()}
    # deflated Sharpe：原始報酬、相對 0050、相對同曝險固定比例
    ris = {k: S.cut(R[k], *S.IS).iloc[1:] for k in R}; h = S.cut(H50, *S.IS).iloc[1:]
    X = pd.DataFrame(ris); AX = np.log1p(X).sub(np.log1p(h), axis=0)
    res = {}
    for lab, Y in (("原始報酬（虛無＝Sharpe 0）", X), ("相對 0050 的超額（虛無＝跟 0050 一樣）", AX)):
        sr = Y.mean() / Y.std(); C = Y.corr().to_numpy(); rho = float((C.sum() - len(C)) / (len(C) * (len(C) - 1)))
        row = {"平均兩兩相關": rho}
        for r_, lab2 in ((0.0, "相關 0（88 個獨立）"), (rho, "實際平均相關"), (0.5, "相關 0.5"), (0.9, "相關 0.9")):
            row[lab2] = dsr(Y[k0], sr, r_ + (1 - r_) * 88)
        row["不修正（只試 1 條）"] = dsr(Y[k0], sr, 1)
        res[lab] = row
    out["DSR_樣本內"] = res
    # 每條規則用自己的同曝險固定比例當對手（擇時超額）
    MX = {}
    for k in R:
        w = float((S.cut(S.switch_curve(on_signal(rules[k], P.market, compute_regime(P)["score"] if rules[k].kind == "score" else None).to_numpy(), A["00631L"],
                                        A["0050"] if rules[k].off else None)["held"], *S.IS).iloc[1:] == 1).mean())
        mx = S.mix_curve(w, A["00631L"], A["0050"] if rules[k].off else None, "M")
        MX[k] = np.log1p(ris[k]) - np.log1p(S.cut(mx, *S.IS).iloc[1:])
    MX = pd.DataFrame(MX); sr = MX.mean() / MX.std(); C = MX.corr().to_numpy(); rho = float((C.sum() - 88) / (88 * 87))
    res["相對同曝險固定比例的超額（虛無＝沒有擇時）"] = {"平均兩兩相關": rho, "相關 0（88 個獨立）": dsr(MX[k0], sr, 88), "實際平均相關": dsr(MX[k0], sr, rho + (1 - rho) * 88),
                                                       "相關 0.9": dsr(MX[k0], sr, .9 + .1 * 88), "不修正（只試 1 條）": dsr(MX[k0], sr, 1),
                                                       "年化超額": float(MX[k0].mean() * 250)}
    # White reality check＋贏家詛咒（定常區塊）
    rng = np.random.default_rng(1225)
    rc = {}
    n = len(X); L_is = np.log1p(X).to_numpy(); lh = np.log1p(h).to_numpy(); yrs = n / 243.0
    for L in (20, 60, 120):
        B = 2000
        mx_a, mx_m, curse, curse_x, same, naive_a, naive_m = [], [], [], [], 0, [], []
        Aa, Ma = AX.to_numpy(), MX.to_numpy(); ma_, mm_ = Aa.mean(0), Ma.mean(0)
        true = L_is.sum(0) / yrs
        for _ in range(B):
            ix = sb_index(n, L, rng)
            da = Aa[ix].mean(0) - ma_; dm = Ma[ix].mean(0) - mm_
            mx_a.append(da.max()); mx_m.append(dm.max()); naive_a.append(da[k0]); naive_m.append(dm[k0])
            g = L_is[ix].sum(0) / yrs; w = int(g.argmax()); same += w == k0
            curse.append(np.exp(g[w]) - np.exp(true[w]))
            curse_x.append((g[w] - lh[ix].sum() / yrs) - (true[w] - lh.sum() / yrs))
        rc[f"區塊{L}天"] = {"p_贏0050_考慮挑過": float((np.array(mx_a) >= ma_.max()).mean()), "p_贏0050_不考慮": float((np.array(naive_a) >= ma_[k0]).mean()),
                          "p_贏同曝險_考慮挑過": float((np.array(mx_m) >= mm_.max()).mean()), "p_贏同曝險_只看R0": float((np.array(naive_m) >= mm_[k0]).mean()),
                          "擇時超額最高的規則": rules[int(mm_.argmax())].describe(),
                          "贏家詛咒_年化高估中位": float(np.median(curse)), "贏家詛咒_年化高估平均": float(np.mean(curse)), "贏家詛咒_相對0050對數超額高估平均": float(np.mean(curse_x)),
                          "重抽樣後還是挑到同一條": same / B}
    out["reality_check_樣本內"] = rc
    save("h4", out)


# ---------- H5 ----------
def raw():
    return (pd.read_csv(S.DATA / "prices.csv", dtype={"stock_id": str}), pd.read_csv(S.DATA / "corporate_actions.csv", dtype={"stock_id": str}))


def r0_of(p, a):
    P = build_panel(p, a); A = assets(P); on = on_signal(S.LIVE, P.market).to_numpy()
    r, tr, sh = ledger(on, A["00631L"], A["0050"])
    return r, tr, sh, A, S.hold_curve(A["0050"]), S.hold_curve(A["00631L"])


def scan():
    p, a = raw(); P = build_panel(p, a); C, O = P.close, P.open
    T, X, L = C["TAIEX"], C["0050"], C["00631L"]
    r = pd.DataFrame({"t": T.pct_change(), "x": X.dropna().pct_change().reindex(T.index), "l": L.dropna().pct_change().reindex(T.index)})
    r["l-2x"] = r.l - 2 * r.x; r["x-t"] = r.x - r.t; r["l-2t"] = r.l - 2 * r.t
    og = pd.DataFrame({"xo": O["0050"] / X.ffill().shift(1) - 1, "lo": O["00631L"] / L.ffill().shift(1) - 1}); og["lo-2xo"] = og.lo - 2 * og.xo
    return p, a, P, r, og


if __name__ == "__main__":
    {"h2": h2, "h4": h4}.get(sys.argv[1], lambda: None)()
    if sys.argv[1] == "scan":
        p, a, P, r, og = scan(); pd.set_option("display.width", 200)
        print("|l-2x|>3.5%:\n", (r[r["l-2x"].abs() > .035] * 100).round(2).to_string()); print("|x-t|>1.5%\n", (r[r["x-t"].abs() > .017] * 100).round(2).to_string())
        print("open gap |lo-2xo|>2.5%\n", (og[og["lo-2xo"].abs() > .025] * 100).round(2).to_string())
        print(r.describe().T)


def h5():
    p, a, P, r, og = scan(); m = P.market
    out = {"scan": {}, "cells": {}}
    W = {s: g.set_index("date").sort_index() for s, g in p.groupby("stock_id")}
    bad = {s: int(((g.high < g[["open", "close", "low"]].max(axis=1)) | (g.low > g[["open", "close"]].min(axis=1))).sum()) for s, g in W.items()}
    out["scan"]["OHLC 不合理筆數"] = bad
    out["scan"]["對加權缺的日子"] = {s: sorted(set(W["TAIEX"].index) - set(g.index)) for s, g in W.items()}
    out["scan"]["整天一個價（ETF 鎖漲跌停）"] = {s: [f"{d} {100 * (W[s].close[d] / W[s].close.shift(1)[d] - 1):+.1f}%" for d in W[s].index[(W[s].high == W[s].low)]] for s in ("0050", "00631L")}
    out["scan"]["週六補班日有交易"] = [d for d in m.index if pd.Timestamp(d).weekday() >= 5]
    f = lambda q: [{"date": d, **{k: round(float(v) * 100, 2) for k, v in x.items()}} for d, x in q.iterrows()]  # noqa: E731
    out["scan"]["|正二−2×0050|>3.5%"] = f(r[r["l-2x"].abs() > .035][["x", "l", "l-2x"]])
    out["scan"]["|正二開盤跳空−2×0050 開盤跳空|>2.5%"] = f(og[og["lo-2xo"].abs() > .025])
    out["scan"]["除權息分割日 0050−加權（％，應接近 0）"] = {d: round(float(r["x-t"][d]) * 100, 2) for d in a[a.stock_id == "0050"].date}
    out["scan"]["分割日"] = f(r.loc[["2025-06-18", "2026-03-31"]][["t", "x", "l"]])
    c = W["00631L"]
    out["scan"]["2015-01-23 正二 開÷前收"] = float(c.open["2015-01-23"] / c.close.shift(1)["2015-01-23"]); out["scan"]["2015-01-23 正二 收÷前收"] = float(c.close["2015-01-23"] / c.close.shift(1)["2015-01-23"])

    def setpx(q, sid, d, col, v):
        q.loc[(q.stock_id == sid) & (q.date == d), col] = v

    def base():
        return p.copy(), a.copy()

    def fix_open(days):
        q, z = base()
        for d in days:
            pc = float(W["00631L"].close.shift(1)[d]); setpx(q, "00631L", d, "open", pc * (1 + 2 * og.xo[d]))
        return q, z

    def fix_jump():
        q, z = base(); d = "2025-04-08"
        k = (1 + 2 * r.x[d]) / (1 + r.l[d])  # 之後所有正二價格一起乘，等於把那天報酬改成 2 倍
        k0 = (q.stock_id == "00631L") & (q.date >= d); cols = ["open", "high", "low", "close"]; q.loc[k0, cols] = q.loc[k0, cols].astype(float) * k
        z.loc[z.stock_id == "00631L", ["before_price"]] *= k; z.loc[z.stock_id == "00631L", ["after_price"]] *= k
        return q, z

    def fill_halt(sid, lev):
        q, z = base(); g = W[sid]; miss = sorted(set(m.index) - set(g.index)); prev = m.index[list(m.index).index(miss[0]) - 1]
        c0 = float(g.close[prev]); rows = []
        for d in miss:
            c1 = c0 * (1 + lev * float(r.t[d])); rows.append({"stock_id": sid, "date": d, "open": c0, "high": max(c0, c1), "low": min(c0, c1), "close": c1, "volume": 1, "turnover": 1}); c0 = c1
        return pd.concat([q, pd.DataFrame(rows)], ignore_index=True), z

    def split_exact():
        q, z = base(); z["after_price"] = z["after_price"].astype(float)
        k4, k22 = (z.stock_id == "0050") & (z.kind == "split"), z.stock_id == "00631L"
        z.loc[k4, "after_price"] = z.before_price[k4] / 4; z.loc[k22, "after_price"] = z.before_price[k22] / 22
        return q, z

    def no_sat():
        q, z = base(); sat = pd.to_datetime(q.date).dt.weekday >= 5
        return q[~sat], z
    gaps = list(og.index[og["lo-2xo"].abs() > .025])
    V = {"原始資料": base, "1 修 2015-01-23 正二開盤": lambda: fix_open(["2015-01-23"]), "2 修 5 個開盤跳空異常": lambda: fix_open(gaps), "3 2025-04-08 正二改成 2×0050": fix_jump,
         "4 0050 停牌 5 天用加權補": lambda: fill_halt("0050", 1), "5 正二停牌 4 天用 2×加權補": lambda: fill_halt("00631L", 2), "6 分割比率用精確 4、22": split_exact, "7 拿掉 8 個週六交易日": no_sat}
    b = None
    for name, fn in V.items():
        q, z = fn(); ret, tr, sh, A, H50, HL = r0_of(q, z)
        if b is None:
            b = tr
        for per in PERIODS:
            out["cells"][f"{name}｜{per}"] = judge(ret, sh, A, H50, per)
        out["cells"][f"{name}｜全期"].update(trades=len(tr), switch_dates_changed=sorted(set(tr) ^ set(b)))
        out["cells"][f"{name}｜全期"]["hold_00631L_cagr"] = S.metrics(HL)["cagr"]
    # 漏掉任何一天的加權（網站漏抓）：訊號會不會變
    on = on_signal(S.LIVE, m); base_on = on.to_numpy(); n = len(m); chg = []
    x = m.to_numpy()
    for i in range(1, n - 1):
        o2 = on_signal(S.LIVE, pd.Series(np.delete(x, i))).to_numpy(); diff = int((o2 != np.delete(base_on, i)).sum())
        if diff:
            chg.append((m.index[i], diff))
    out["leave_one_day_out"] = {"天數": n - 2, "訊號有任何一天改變的": len(chg), "最多改變幾天": max([k for _, k in chg] or [0]), "例子": chg[:10]}
    # 加權收盤加雜訊
    rng = np.random.default_rng(5); nz = {}
    A = assets(P); H50 = S.hold_curve(A["0050"])
    for sd in (0.0005, 0.001, 0.002, 0.005):
        res = []
        for _ in range(200):
            o2 = on_signal(S.LIVE, m * (1 + rng.normal(0, sd, n))).to_numpy(); c2 = S.switch_curve(o2, A["00631L"], A["0050"]); res.append((S.metrics(c2["ret"])["cagr"], int(c2["trade"].sum())))
        res = np.array(res); nz[str(sd)] = {"cagr_p5": np.percentile(res[:, 0], 5), "cagr_p50": np.median(res[:, 0]), "cagr_p95": np.percentile(res[:, 0], 95), "換手": [int(res[:, 1].min()), int(res[:, 1].max())]}
    out["noise"] = nz
    save("h5", out)


def warmup():
    """2015-01～10 還沒有 200 日均線，程式一律當成「拿 0050」。用 2014 年均值的假設範圍，估真的歷史下規則會怎麼做。
    2014 年底規則應該是拿正二：從 stress-2x 分支公布的每年換手次數推得（2009-04 轉多，之後 2、1、5、2 次）。"""
    P = S.tw_panel(); A = assets(P); m = P.market; on = on_signal(S.LIVE, m).to_numpy(); H50 = S.hold_curve(A["0050"])
    out = {"first_ma_date": str(m.index[199]), "cells": {}}
    c = m.to_numpy(); cs = np.cumsum(c)
    cases = {"現在的程式（沒有均線＝0050）": None, "2014 均值 8,900": 8900, "2014 均值 9,000": 9000, "2014 均值 9,100": 9100, "2014 均值 9,200": 9200, "2014 均值 9,300": 9300}
    for name, M in cases.items():
        o = on.copy(); st = True; flips = []
        if M:
            for i in range(199):
                ma = (cs[i] + (199 - i) * M) / 200
                new = True if c[i] > ma * 1.02 else (False if c[i] < ma * .98 else st)
                if new != st:
                    flips.append(f"{m.index[i]}→{'00631L' if new else '0050'}")
                st = new; o[i] = st
            j = 199  # 均線有了以後，還在緩衝帶裡的日子沿用 st
            ma_ = m.rolling(200).mean().to_numpy()
            while j < len(c) and ma_[j] * .98 <= c[j] <= ma_[j] * 1.02:
                o[j] = st; j += 1
        r, tr, sh = ledger(o, A["00631L"], A["0050"])
        for per in ("全期", "2015–21"):
            out["cells"][f"{name}｜{per}"] = c_ = judge(r, sh, A, H50, per)
            mx = S.mix_curve(c_["w"], A["00631L"], A["0050"], "M"); L, X = A["00631L"], A["0050"]  # 起點對齊版（同 aligned）
            mx.iloc[1] = (c_["w"] * L.close.iloc[1] / L.open.iloc[1] + (1 - c_["w"]) * X.close.iloc[1] / X.open.iloc[1]) / (1 + BUY) - 1
            c_["mix_cagr_起點對齊"] = S.metrics(S.cut(mx, *PERIODS[per]))["cagr"]
        out["cells"][f"{name}｜全期"].update(flips=flips, trades=len(tr))
        y = S.cut(r, "2015-01-01", "2015-12-31"); out["cells"][f"{name}｜全期"]["2015 報酬"] = float((1 + y).prod() - 1)
    save("warmup", out)


if __name__ == "__main__" and sys.argv[1] in ("h5", "warmup"):
    globals()[sys.argv[1]]()


def halt_bug():
    """引擎：舊標的停牌賣不掉時，買單仍用零頭現金成交，之後「已經持有」就不再補買 → 賣掉的錢一直放著。88 條全部用正式引擎跑，跟快版比。"""
    P = S.tw_panel(); R, rules, share, A = grid_curves(P); score = compute_regime(P)["score"]
    pub = {x["label"]: x["out_of_sample"]["cagr"] for x in json.loads((S.ROOT / "results" / "backtest.json").read_text())["etf_search"]}
    rows = []
    for k, r in enumerate(rules):
        c, tr = S.run_engine(target_assets(r, P.market, score), "2022-01-01")
        e = S.metrics(c.pct_change().fillna(0)); f = S.metrics(S.cut(R[k], "2022-01-01"))
        tiny = [f"{t.date} {t.sid} {t.shares}股" for t in tr if t.side == "buy" and t.shares * t.price < 5000]
        idle = 0
        if abs(e["cagr"] - f["cagr"]) > 0.01 or tiny:
            rows.append({"rule": r.describe(), "引擎 樣本外年化": e["cagr"], "快版（等兩邊都能成交）": f["cagr"], "零頭買單": tiny, "公布的": pub.get(r.describe())})
    save("halt_bug", {"checked": len(rules), "affected": rows, "R0 引擎 vs 快版": None})


if __name__ == "__main__" and sys.argv[1] == "halt_bug":
    halt_bug()


def aligned():
    """登記外：stresslib.mix_curve 第 0 天收盤就有部位、不扣進場成本；改成跟規則一樣第 1 天開盤才買，重算 F4。"""
    P = S.tw_panel(); A = assets(P); on = on_signal(S.LIVE, P.market).to_numpy(); L, X = A["00631L"], A["0050"]; out = {}
    for name, (lag, at) in {"當天收盤": (0, "close"), "隔天開盤": (1, "open"), "隔天收盤": (1, "close"), "晚一天開盤": (2, "open")}.items():
        r, _, sh = ledger(on, L, X, lag, at)
        for per, (a, b) in PERIODS.items():
            w = float(S.cut(sh, a, b).iloc[1:].mean()); mx = S.mix_curve(w, L, X, "M")
            g = w * L.close.iloc[1] / L.open.iloc[1] + (1 - w) * X.close.iloc[1] / X.open.iloc[1]; mx.iloc[1] = g / (1 + BUY) - 1
            m, q = S.metrics(S.cut(r, a, b))["cagr"], S.metrics(S.cut(mx, a, b))["cagr"]; out[f"{name}｜{per}"] = {"規則": m, "固定比例（起點對齊）": q, "差": m - q, "F4": bool(m <= q)}
    save("aligned", out)


if __name__ == "__main__" and sys.argv[1] == "aligned":
    aligned()
