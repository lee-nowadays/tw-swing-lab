"""exec 共用：沿用 select_1.py 的特徵和訓練（只換年份），另外做「13:24 看得到的資料」版本的 B-S 預測。規則見 RULES_exec.md。"""
import json
import os
import sys

import numpy as np
import pandas as pd

import lib
from lib import EPS, Log, account, net, nw_t, topn
from minute_lib import add_trailing, bars60, find

_one0 = lib._one


def _one_plus(d, ca):
    f = _one0(d, ca)
    f["AC6"], f["AC30"] = lib.lag(f["AC"], 6), lib.lag(f["AC"], 30)     # 剔除條件用
    return f


lib._one = _one_plus


def front(root, years, bars_hi=None):
    """跑 select_1 前半（資料、特徵、訓練），只訓練 S 目標、只訓練 years。bars_hi：讀 60 分 K 到哪一天為止（None＝不做 13:24 版）。"""
    r2 = root + "/research_flip/r2/"
    src = open(r2 + "select_1.py", encoding="utf-8").read()
    src = src[:src.index("SG = {")]

    def rep(a, b):
        nonlocal src
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    rep("range(2018, 2025)", "YEARS_")
    rep('us = sorted(k for k in M if k.startswith("us_prev_") and np.isfinite(M[k]).mean() > .9)', "us = US_ or sorted(k for k in M if k.startswith('us_prev_') and np.isfinite(M[k]).mean() > .9)")
    rep("        pR[te] = HistGradientBoostingRegressor(**HP).fit(Z[tr], yr_).predict(Z[te])\n", "")
    rep("        a, c = zs(Z[tr], Z[te])\n        pL[te] = Ridge(alpha=1000.).fit(a, yr_).predict(c)\n", "")
    rep("pX[te] = HistGradientBoostingRegressor(**HP).fit(Z[tr], ye).predict(Z[te])",
        "mx = HistGradientBoostingRegressor(**HP).fit(Z[tr], ye)\n        pX[te] = mx.predict(Z[te])\n        tree = mx")
    rep("pm[d_te] = Ridge(alpha=100.).fit(a, np.clip(um[d_tr], *np.quantile(um[d_tr], [.005, .995]))).predict(c)",
        "rg_ = Ridge(alpha=100.).fit(a, np.clip(um[d_tr], *np.quantile(um[d_tr], [.005, .995])))\n        pm[d_te] = rg_.predict(c)\n"
        "        if nm == 'B' and Q_ is not None:\n            Q_.predict(Y, tree, rg_, G[d_tr], zs, YR)")
    rep('for nm, f, m in (("A", fA, MA)', 'Q_ = BUILD_(globals())\nfor nm, f, m in (("A", fA, MA)')
    us = json.load(open(r2 + "out/select_1.json"))["us"]
    g = {"__name__": "select_front", "YEARS_": list(years), "US_": us, "BUILD_": (lambda G: None) if bars_hi is None else (lambda G: At1324(G, sys.argv[1], bars_hi))}
    exec(compile(src, "select_1_front", "exec"), g)
    return g


class At1324:
    """把今天的價量換成 13:24 看得到的，重算 B 組特徵。idx：有合格分 K、估得出量的列。"""

    def __init__(s, G, db, hi):
        D, M, bar, fB, MB, U, di, T, key = (G[k] for k in ("D", "M", "bar", "fB", "MB", "U", "di", "T", "key"))
        s.G, N = G, G["N"]
        Y = add_trailing(bars60(db, 20231215, hi))
        s.qc = Y["qc"]
        assert Y["ymd"].max() < hi
        dt = pd.DatetimeIndex(D["date"])
        nm = pd.Series(G["X"]["names"]).astype(np.int64).values
        i = find(Y, nm[D["sid"]] * 100000000 + (dt.year * 10000 + dt.month * 100 + dt.day).values.astype(np.int64))
        okb = (i >= 0) & Y["ok"][i]
        C, F, O, ref, LU, AC = (D[k] for k in ("C", "F", "O", "ref", "LU", "AC"))
        w = lambda a, z: np.where(okb, a[i], z)  # noqa: E731
        P = w(Y["BC"][:, 4], C)                                   # 沒有分 K 的用收盤（只影響大盤、產業平均；自己不會被選）
        H = np.maximum(w(np.nanmax(Y["BH"], 1), D["H"]), np.maximum(P, O))
        L = np.minimum(w(np.nanmin(Y["BL"], 1), D["L"]), np.minimum(P, O))
        cv = np.where(okb, Y["CV"][i, 5] * Y["cal"][i], np.nan)     # 估的全日量（股）
        tv = np.where(okb, Y["estTV"][i], np.nan)
        s.has = okb & np.isfinite(tv) & (tv > 0)
        s.P, s.okb = P, okb
        A, e = P * F, P / C - 1                                   # e：收盤→13:24 的相對差
        r, on = P / ref - 1, D["on"]
        dA = A - AC
        # 大盤、產業
        den = np.maximum(np.bincount(di[U], minlength=T), 1)
        bc = lambda v: np.bincount(di[U], weights=np.nan_to_num(np.asarray(v, float)[U]), minlength=T) / den  # noqa: E731
        ma = {k: D[f"ma{k}"] + dA / k for k in (5, 10, 20, 60, 200)}
        s.days = np.unique(di[okb])
        u_r = bc(r)
        g2 = {"b20": bc(A > ma[20]), "b5": bc(A > ma[5]), "advr": bc(r > 0), "nlu": np.log1p(np.bincount(di[P >= LU - EPS], minlength=T).astype(float)), "u_r": u_r}
        strong = (r >= .05) & U
        n5 = pd.Series(strong.astype(int)).groupby(key).transform("sum").values - strong
        ind_r = pd.Series(np.where(U, r, np.nan)).groupby(key).transform("mean").values
        # 加權指數在 13:24 的估計：前 60 天迴歸係數 × 13:24→收盤的個股漲跌
        tsmc, tx_r = nm[D["sid"]] == 2330, M["tx_r"]
        oth = ~tsmc & ~D["tpex"] & U
        adv = np.where(np.isfinite(D["adv20"]), D["adv20"], 0)
        wav = lambda x: np.bincount(di[oth], weights=(x * adv)[oth], minlength=T) / np.maximum(np.bincount(di[oth], weights=adv[oth], minlength=T), 1)  # noqa: E731
        one = lambda x: np.bincount(di[tsmc], weights=np.asarray(x, float)[tsmc], minlength=T)  # noqa: E731
        cr = np.nan_to_num(D["r"])
        x1, x2 = np.c_[one(cr), wav(cr)], np.c_[one(C / P - 1), wav(C / P - 1)]
        sh, fit = np.zeros(T), []
        for d in s.days:
            q = slice(max(d - 60, 0), d)
            b = np.linalg.lstsq(np.c_[x1[q], np.ones(d - q.start)], np.nan_to_num(tx_r[q]), rcond=None)[0]
            sh[d] = b[:2] @ x2[d]
            fit.append((b[:2] @ x1[d], tx_r[d]))
        fit = np.array(fit)
        s.tx_diag = {"proxy_corr_daily": round(float(np.corrcoef(fit[:, 0], fit[:, 1])[0, 1]), 3), "shift_mean_pct": round(100 * float(sh[s.days].mean()), 3), "shift_abs_pct": round(100 * float(np.abs(sh[s.days]).mean()), 3)}
        c0 = M["tx_close"]
        c1 = c0 / (1 + sh)
        pc = np.r_[np.nan, c0[:-1]]
        txr = c1 / pc - 1
        txvol = np.full(T, np.nan)
        for d in s.days:
            txvol[d] = np.std(np.r_[tx_r[d - 19:d], txr[d]], ddof=1)
        g2.update(tx_r=txr, tx_dy=c1 / M["tx_open"] - 1, txvol=txvol, tx_ret5=c1 / lib.lag(c0, 5) - 1, **{f"tx_{k}": c1 / (M[f"tx_ma{k}"] + (c1 - c0) / k) - 1 for k in (5, 20, 60, 200)})
        assert set(g2) <= set(MB)
        s.M24 = {**MB, **g2}
        # 個股
        rg = H - L
        b = {"r": r, "dy": P / O - 1, "pos": np.where(rg > EPS, (P - L) / np.where(rg > EPS, rg, 1), 1.), "vr": tv / D["adv20"], "vr60": cv / D["v60"], "vmax": cv / D["vmax20"],
             "body": (P - O) / ref, "upsh": (H - np.maximum(P, O)) / ref, "amp": rg / ref, "touch": (H >= LU - EPS).astype(float), "lu": (P >= LU - EPS).astype(float), "ind_n5": n5, "ind_r": ind_r}
        for k in (3, 5, 10, 20, 60):
            b[f"ret{k}"] = (1 + D[f"ret{k}"]) * (1 + e) - 1
        for k in (5, 20, 60):
            b[f"dy{k}"] = D[f"dy{k}"] + (b["dy"] - D["dy"]) / k
        for k in (5, 10, 20, 60, 200):
            b[f"c_ma{k}"] = A / ma[k] - 1
        rest = 19 * ((D["bbu"] - D["ma20"]) / 2) ** 2 + 20 * D["ma20"] ** 2 - AC ** 2        # 其他 19 天的平方和
        sd = np.sqrt(np.maximum(rest + A ** 2 - 20 * ma[20] ** 2, 0) / 19)
        b["c_bbu"], b["bbw"] = A / (ma[20] + 2 * sd) - 1, 2 * sd / ma[20]
        m0 = np.log1p(np.maximum(D["ret20"], -.99)) / 20 + D["vol20"] ** 2 / 2                    # 20 日平均日報酬（近似）
        m1 = m0 + (r - D["r"]) / 20
        b["vol20"] = np.sqrt(np.maximum(19 * D["vol20"] ** 2 + 20 * m0 ** 2 - D["r"] ** 2 + r ** 2 - 20 * m1 ** 2, 0) / 19)
        osc = D["osc"] + dA * (2 / 13 - 2 / 27) * .8
        b["osc"], b["dosc"] = osc / A, (osc - D["posc"]) / A
        for k in (20, 60, 120, 240):
            b[f"c_hc{k}"] = A / D[f"hc{k}"] - 1
        b["r_x"], b["r_ind"] = r - u_r[di], r - ind_r
        assert set(b) == set(bar), set(b) ^ set(bar)
        s.F24, s.idx = {**fB, **b}, np.where(s.has & U)[0]
        s.Vtrue = {"vr": D["vr"] * .95, "vr60": D["vr60"] * .95, "vmax": bar["vmax"] * .95}
        z = s.idx
        s.feat_diag = {k: round(float(np.corrcoef(np.nan_to_num(np.asarray(fB[k], float)[z]), np.nan_to_num(b[k][z]))[0, 1]), 3) for k in ("r", "pos", "vr", "c_ma20", "c_bbu", "bbw", "vol20", "osc", "ret5", "ind_r", "r_x")}
        s.p = {"24": np.full(N, np.nan), "24v": np.full(N, np.nan)}

    def _mat(s, f, z):
        di, v = s.G["di"], list(f.values()) + [x[s.G["di"]] for x in s.M24.values()]
        Z = np.column_stack([np.asarray(x, float)[z] for x in v]).astype(np.float32)
        Z[~np.isfinite(Z)] = np.nan
        return Z

    def predict(s, Y, tree, ridge, Gtr, zs, YR):
        G = s.G
        z = s.idx[YR[G["di"][s.idx]] == Y]
        if len(z) == 0:
            return
        g = np.column_stack(list(s.M24.values())).astype(float)
        g[~np.isfinite(g)] = np.nan
        d = np.unique(G["di"][z])
        pm = np.full(G["T"], np.nan)
        pm[d] = ridge.predict(zs(Gtr, g[d])[1])
        for a, f in (("24", s.F24), ("24v", {**s.F24, **s.Vtrue})):
            s.p[a][z] = tree.predict(s._mat(f, z)) + pm[G["di"][z]]


_pc = lambda x, n=3: None if x is None or not np.isfinite(x) else round(100 * float(x), n)  # noqa: E731


def streak(x):
    m = c = 0
    for v in x:
        c = c + 1 if v <= 0 else 0
        m = max(m, c)
    return m


def full_stats(L, tr, m=None):
    """seg_stats 再加日平均勝率、最大連敗、最差 10 筆。m：只取哪些交易。"""
    k, g, d = tr if m is None else (a[m] for a in tr)
    if len(k) == 0:
        return {"n": 0, "days": 0}
    o = L.seg_stats(g, d)
    x = net(g, "c2")
    dm = pd.Series(x).groupby(d).mean().values
    o["gross_day"] = _pc(pd.Series(g).groupby(d).mean().mean())
    o["max_lose_streak_trades"], o["max_lose_streak_days"] = streak(x[np.argsort(d, kind="stable")]), streak(dm)
    o["worst10_c2"], o["day_win_c2"] = _pc(np.sort(x)[:10].mean()), round(100 * float((dm > 0).mean()), 1)
    return o
