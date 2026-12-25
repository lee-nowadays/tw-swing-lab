"""B 族：換年份、換起點、換終點。R0 規則固定不動，只動「看哪一段」。

跑法：OMP_NUM_THREADS=1 python3 famB.py        → out/famB.json
細節（寫程式時、看結果前定的）：
- 起始日 t＝收盤後看訊號那天，t+1 開盤買進（買進成本照扣）；t 當天沒有部位。H 年窗＝t 到 t+H 年當天或之前最後一個交易日，資料不夠長的不算。
- 「到最後」只算剩下 ≥1 個日曆年的起始日（太短的年化沒有意義），另外報 ≥20 個交易日的版本。
- 同曝險固定比例：00631L 的比例＝規則在同一窗內（進場日起）拿 00631L 的天數比例，每月最後一個交易日收盤調回、扣成本；進場同一天開盤、扣同樣買進成本。
- 平手（差 < 1e-9）照登記的「≤」算失效；另報扣掉「結構性平手」（規則整窗都拿 0050，或整窗都拿 00631L）的版本。
- 日曆年／分段（B1、B3、B4）是連續跑再切，前一天收盤當起點，不重算進場成本。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

import stresslib as S

OUT = Path(__file__).resolve().parent / "out"
SCR = Path("/home/claude/scratch/famB")
EPS = 1e-9
A_ = S.tw_assets()
L, C, TX = A_["00631L"], A_["0050"], A_["TAIEX"]["close"]
IDX = L.index.astype(str)
DT = pd.to_datetime(IDX)
N = len(IDX)
ON = S.on_signal(S.LIVE, TX).to_numpy()
FULL = S.switch_curve(ON, L, C)
RULE = FULL["ret"].to_numpy(); HELD = FULL["held"].to_numpy()
CORE = S.hold_curve(C).to_numpy(); LEV = S.hold_curve(L).to_numpy()
MA_OK = int(np.flatnonzero(TX.rolling(200).mean().notna().to_numpy())[0])
FIRST_L = int(np.flatnonzero(HELD == 1)[0])
BUY, SELL = S.side_costs()
YM = np.array([d[:7] for d in IDX]); YR = np.array([int(d[:4]) for d in IDX])
OK = L["open"].notna().to_numpy() & C["open"].notna().to_numpy()
KEYS = ("F1_return", "F2_sharpe", "F3_crash", "F4_timing")


def met(r, i0):
    """跟 stresslib.metrics 同算法的 numpy 版；r[0] 是起點那天（忽略報酬）。i0＝r[0] 在全期的位置。"""
    x = r[1:]
    eq = np.r_[1.0, np.cumprod(1 + x)]
    yrs = (DT[i0 + len(r) - 1] - DT[i0]).days / 365.25
    sd = x.std(ddof=1)
    return {"total": eq[-1] - 1, "cagr": eq[-1] ** (1 / yrs) - 1, "mdd": (eq / np.maximum.accumulate(eq) - 1).min(),
            "sharpe": x.mean() / sd * np.sqrt(250) if sd > 0 else np.nan}


def mix_entry(w, i0, i1):
    """同曝險固定比例，[i0..i1]，i0 收盤後決定、第一個兩檔都有開盤的日子開盤進場、月底調回。回傳每日報酬（r[0]=0）。"""
    e = i0 + 1
    while not OK[e]:
        e += 1
    ac, bc = L["close"].to_numpy(), C["close"].to_numpy()
    seg = np.arange(e, i1 + 1)
    ym = YM[seg]
    last = np.flatnonzero(ym[1:] != ym[:-1])  # 月底（後面還有交易日）在 seg 裡的位置
    base = np.r_[-1, last]  # 每個月的基準日
    m = np.zeros(len(seg), int); m[last + 1] = 1; m = np.cumsum(m)
    Ab = np.r_[L["open"].iloc[e] * (1 + BUY), ac[seg[last]]]
    Bb = np.r_[C["open"].iloc[e] * (1 + BUY), bc[seg[last]]]
    a = ac[seg] / Ab[m]; b = bc[seg] / Bb[m]
    g = w * a + (1 - w) * b
    k = last
    net = g[k] - np.abs(w * a[k] - w * g[k]) * (BUY + SELL)
    g[k] = net
    lvl = np.r_[1.0, np.cumprod(net)][m] * g
    eq = np.r_[np.ones(e - i0), lvl]
    r = np.zeros(i1 - i0 + 1); r[1:] = eq[1:] / eq[:-1] - 1
    return r


def ff(m, b, x):
    """第 3 節四條，平手容忍 EPS（平手算失效）。"""
    return {"F1_return": bool(m["cagr"] <= b["cagr"] + EPS), "F2_sharpe": bool(m["sharpe"] < b["sharpe"] - EPS),
            "F3_crash": bool(m["mdd"] < b["mdd"] - 0.10 or m["mdd"] < -0.50),
            "F4_timing": bool(m["cagr"] <= x["cagr"] + EPS)}


def tally(rows, keep=None):
    rows = [r for r in rows if keep is None or keep(r)]
    n = len(rows); o = {"n": n}
    for k in KEYS:
        c = sum(r[k] for r in rows)
        o[k] = {"failed": int(c), "share": round(c / n, 4) if n else None, "grade": S.grade(c / n) if n else None}
    return o


def rnd(d):
    return {k: (round(float(v), 4) if isinstance(v, (float, np.floating)) else v) for k, v in d.items()}


def seg_cell(label, a, b):
    i0, i1 = max(0, a - 1), b
    w = float((HELD[a:b + 1] == 1).mean()) if a > 0 else float((HELD[1:b + 1] == 1).mean())
    r, c, l = met(RULE[i0:i1 + 1], i0), met(CORE[i0:i1 + 1], i0), met(LEV[i0:i1 + 1], i0)
    x = met(S.mix_curve(w, L.iloc[i0:i1 + 1], C.iloc[i0:i1 + 1]).to_numpy(), i0)
    tx = TX.iloc[i1] / TX.iloc[i0] - 1
    return {"label": label, "start": IDX[i0], "end": IDX[i1], "taiex": round(tx, 4), "w": round(w, 4),
            "n_switch": int(FULL["trade"].to_numpy()[max(a, 1):b + 1].sum()),
            "rule": rnd(r), "0050": rnd(c), "00631L": rnd(l), "mix": rnd(x), **ff(r, c, x)}


# ---------- B1 / B3 / B4 ----------
def b1():
    rows = []
    for y in range(2015, 2027):
        d = np.flatnonzero(YR == y); rows.append(seg_cell(str(y), d[0], d[-1]))
    nd = lambda r: 0 < r["w"] < 1  # noqa: E731
    ud = {}
    for nm, f in (("up", lambda r: r["taiex"] > 0), ("down", lambda r: r["taiex"] <= 0)):
        g = [r for r in rows if f(r)]
        ud[nm] = {"years": [r["label"] for r in g], **tally(g),
                  "rule_beats_0050": int(sum(not r["F1_return"] for r in g)),
                  "ties_all_0050": [r["label"] for r in g if r["w"] == 0],
                  "chained": {k: round(float(np.prod([1 + r[k]["total"] for r in g]) - 1), 4) for k in ("rule", "0050", "00631L", "mix")}}
    return {"rows": rows, "all": tally(rows), "excl_all_0050_years": tally(rows, lambda r: r["w"] > 0), "excl_ties": tally(rows, nd), "up_down": ud}


def drop_years(ys):
    keep = np.flatnonzero(~np.isin(YR, ys)); keep = keep[keep > 0]
    yrs = (DT[-1] - DT[0]).days / 365.25
    for y in ys:
        d = np.flatnonzero(YR == y); yrs -= (DT[d[-1]] - DT[max(0, d[0] - 1)]).days / 365.25
    w = float((HELD[keep] == 1).mean())
    mx = S.mix_curve(w, L, C).to_numpy() if len(ys) == 1 else None

    def m(r):
        x = r[keep]; eq = np.r_[1.0, np.cumprod(1 + x)]
        return {"cagr": eq[-1] ** (1 / yrs) - 1, "mdd": (eq / np.maximum.accumulate(eq) - 1).min(), "sharpe": x.mean() / x.std(ddof=1) * np.sqrt(250)}
    r, c = m(RULE), m(CORE)
    x = m(mx if mx is not None else mix_entry(w, 0, N - 1))
    return {"label": "+".join(map(str, ys)), "w": round(w, 4), "rule": rnd(r), "0050": rnd(c), "00631L": rnd(m(LEV)), "mix": rnd(x), **ff(r, c, x)}


def b3():
    rows = [drop_years([y]) for y in range(2015, 2027)]
    return {"rows": rows, "all": tally(rows)}


def b4():
    rows = []
    for a, b in ((2015, 2018), (2019, 2021), (2022, 2024), (2025, 2026)):
        d = np.flatnonzero((YR >= a) & (YR <= b)); rows.append(seg_cell(f"{a}-{b}", d[0], d[-1]))
    return {"rows": rows, "all": tally(rows)}


# ---------- B2 ----------
def rule_from(t, wait=False):
    """新起點 t：直接用 stresslib.switch_curve 跑切片。wait=True：先拿 0050，直到下一次「0050→正二」的換檔才跟上。"""
    on = ON[t:].copy()
    if wait and on[0]:
        f = np.flatnonzero(~on)
        on[: (f[0] if len(f) else len(on))] = False
    c = S.switch_curve(on, L.iloc[t:], C.iloc[t:])
    return c["ret"].to_numpy(), c["held"].to_numpy()


def ends(t, H):
    if H is None:
        return N - 1
    lim = DT[t] + pd.DateOffset(years=H)
    if lim > DT[-1]:
        return None
    return int(DT.searchsorted(lim, side="right")) - 1


def b2_grid():
    hz = {"1y": 1, "3y": 3, "5y": 5, "to_end": None}
    rec = []
    for t in range(0, N - 21):
        rr = {"now": rule_from(t), "wait": rule_from(t, True)}
        core = S.switch_curve(np.zeros(N - t, bool), L.iloc[t:], C.iloc[t:])["ret"].to_numpy()  # 0050 同一套進場日
        lev = S.switch_curve(np.ones(N - t, bool), L.iloc[t:], C.iloc[t:])["ret"].to_numpy()
        for h, H in hz.items():
            e = ends(t, H)
            if e is None:
                continue
            n = e - t + 1
            c, l = met(core[:n], t), met(lev[:n], t)
            for v, (r, held) in rr.items():
                hh = held[1:n]; hh = hh[hh >= 0]
                w = float((hh == 1).mean())
                m = met(r[:n], t); x = met(mix_entry(w, t, e), t)
                rec.append({"t": t, "e": e, "h": h, "v": v, "w": w, "yrs": (DT[e] - DT[t]).days / 365.25,
                            "taiex": TX.iloc[e] / TX.iloc[t] - 1, "state": bool(ON[t]),
                            **{f"r_{k}": q for k, q in m.items()}, **{f"c_{k}": q for k, q in c.items()},
                            **{f"l_{k}": q for k, q in l.items()}, **{f"x_{k}": q for k, q in x.items()}, **ff(m, c, x)})
    d = pd.DataFrame(rec); d.to_pickle(SCR / "b2.pkl")
    return d


def shares(d):
    o = {"n": len(d)}
    for k in KEYS:
        s = d[k].mean() if len(d) else np.nan
        o[k] = {"failed": int(d[k].sum()), "share": round(float(s), 4), "grade": S.grade(s)} if len(d) else None
    return o


def nonoverlap(d, H):
    """不重疊：每一個相位（起點往後挪幾天）各切出一串首尾相接的 H 年窗。只取窗數最多的相位，回報失效比例的中位數與範圍。"""
    byt = d.set_index("t"); res = []
    for p in range(0, int(d["t"].min()) + 250 * H):
        if p not in byt.index:
            continue
        t = p; ts = []
        while t in byt.index:
            ts.append(t); t = int(byt.loc[t, "e"])
        res.append((len(ts), {k: byt.loc[ts, k].sum() for k in KEYS}))
    mx = max(n for n, _ in res); g = [f for n, f in res if n == mx]
    return {"windows_per_chain": mx, "phases": len(g),
            **{k: {"median": float(np.median([f[k] for f in g])), "min": int(min(f[k] for f in g)), "max": int(max(f[k] for f in g))} for k in KEYS}}


def b2_summary(d):
    out = {}
    for h in ("1y", "3y", "5y", "to_end"):
        for v in ("now", "wait"):
            g = d[(d.h == h) & (d.v == v)]
            if h == "to_end":
                short = g; g = g[g.yrs >= 1]
            ex = g.r_cagr - g.c_cagr; tx = g.r_cagr - g.x_cagr
            o = {"registered": shares(g), "signal_ready_starts": shares(g[g.t >= MA_OK]),
                 "excl_ties": shares(g[(g.w > 0) & (g.w < 1)]), "n_all_0050": int((g.w == 0).sum()), "n_all_lev": int((g.w == 1).sum()),
                 "taiex_up_windows": shares(g[g.taiex > 0]), "taiex_down_windows": shares(g[g.taiex <= 0]),
                 "vs_00631L_return_lower": round(float((g.r_cagr <= g.l_cagr + EPS).mean()), 4),
                 "excess_cagr_vs_0050": {q: round(float(ex.quantile(p)), 4) for q, p in (("min", 0), ("p5", .05), ("p25", .25), ("median", .5), ("p75", .75), ("max", 1))},
                 "excess_cagr_vs_mix": {q: round(float(tx.quantile(p)), 4) for q, p in (("min", 0), ("p5", .05), ("p25", .25), ("median", .5), ("p75", .75), ("max", 1))},
                 "rule_mdd_worst": round(float(g.r_mdd.min()), 4), "core_mdd_worst": round(float(g.c_mdd.min()), 4)}
            j = ex.idxmin(); k = tx.idxmin()
            for nm, q in (("worst_vs_0050", g.loc[j]), ("worst_vs_mix", g.loc[k])):
                o[nm] = {"start": IDX[int(q.t)], "end": IDX[int(q.e)], "w": round(q.w, 3), "rule_cagr": round(q.r_cagr, 4), "0050_cagr": round(q.c_cagr, 4),
                         "mix_cagr": round(q.x_cagr, 4), "rule_mdd": round(q.r_mdd, 4), "0050_mdd": round(q.c_mdd, 4)}
            o["by_start_year"] = {int(y): {"n": len(z), **{kk: round(float(z[kk].mean()), 3) for kk in KEYS}, "median_excess": round(float((z.r_cagr - z.c_cagr).median()), 4)}
                                  for y, z in g.groupby(YR[g.t])}
            if h != "to_end":
                o["nonoverlapping"] = nonoverlap(g, int(h[0]))
            else:
                o["nonoverlapping"] = "全部共用同一個終點，實際上只有 1 條路徑"
                o["starts_with_20d_left"] = shares(short)
            full = g[g.t == 0]
            if len(full):
                o["first_day_start_percentile"] = {"vs_0050": round(float((ex <= ex.loc[full.index[0]]).mean()), 4), "vs_mix": round(float((tx <= tx.loc[full.index[0]]).mean()), 4)}
            out[f"{h}/{v}"] = o
    return out


def worst_starts():
    """每個起點抱到最後：最多賠到成本以下多深、幾年後才最後一次低於成本；0050 同一天開始比。"""
    rec = []
    for t in range(0, N - 21):
        core = S.switch_curve(np.zeros(N - t, bool), L.iloc[t:], C.iloc[t:])["ret"].to_numpy()
        for v in ("now", "wait"):
            r, _ = rule_from(t, v == "wait")
            q = {"t": t, "v": v, "state": bool(ON[t])}
            eqs = {}
            for nm, x in (("rule", r), ("0050", core)):
                eq = np.r_[1.0, np.cumprod(1 + x[1:])]; eqs[nm] = eq
                lo = int(eq.argmin()); below = np.flatnonzero(eq < 1 - EPS)
                last = int(below[-1]) if len(below) else 0
                q |= {f"{nm}_low": eq[lo] - 1, f"{nm}_low_i": t + lo, f"{nm}_last_below_i": t + last, f"{nm}_days": (DT[t + last] - DT[t]).days,
                      f"{nm}_open": bool(last == len(eq) - 1), f"{nm}_mdd": (eq / np.maximum.accumulate(eq) - 1).min(), f"{nm}_total": eq[-1] - 1}
            rel = eqs["rule"] / eqs["0050"]; b = np.flatnonzero(rel < 1 - EPS); last = int(b[-1]) if len(b) else 0
            q |= {"rel_low": rel.min() - 1, "rel_low_i": t + int(rel.argmin()), "rel_days": (DT[t + last] - DT[t]).days, "rel_last_i": t + last,
                  "rel_open": bool(last == len(rel) - 1), "rel_end": rel[-1] - 1}
            rec.append(q)
    d = pd.DataFrame(rec); d.to_pickle(SCR / "starts.pkl"); return d


def worst_summary(d):
    out = {}
    def show(q):  # noqa: E306
        o = {"start": IDX[int(q.t)], "state": "00631L" if q.state else "0050"}
        for nm in ("rule", "0050"):
            o[nm] = {"max_loss_from_cost": round(q[f"{nm}_low"], 4), "low_date": IDX[int(q[f"{nm}_low_i"])], "last_day_below_cost": IDX[int(q[f"{nm}_last_below_i"])],
                     "years_to_last_below": round(q[f"{nm}_days"] / 365.25, 2), "still_below_at_end": bool(q[f"{nm}_open"]), "mdd": round(q[f"{nm}_mdd"], 4), "total_to_end": round(q[f"{nm}_total"], 4)}
        o["vs_0050"] = {"worst_gap": round(q.rel_low, 4), "worst_gap_date": IDX[int(q.rel_low_i)], "last_day_behind": IDX[int(q.rel_last_i)], "years_behind": round(q.rel_days / 365.25, 2),
                        "still_behind_at_end": bool(q.rel_open), "gap_at_end": round(q.rel_end, 4)}
        return o
    for v in ("now", "wait"):
        g = d[d.v == v].copy(); o = {}
        for nm, col, asc in (("deepest_loss", "rule_low", True), ("longest_below_cost", "rule_days", False), ("deepest_gap_vs_0050", "rel_low", True), ("longest_behind_0050", "rel_days", False)):
            h = g.sort_values(col, ascending=asc); pick = []
            for _, q in h.iterrows():
                if all(abs(q.t - p) > 120 for p in [z.t for z in pick]):
                    pick.append(q)
                if len(pick) == 4:
                    break
            o[nm] = [show(q) for q in pick]
        for y in (1, 2, 3, 4):
            o[f"share_starts_below_cost_after_{y}y"] = {nm: round(float((g[f"{nm}_days"] > y * 365.25).mean()), 4) for nm in ("rule", "0050")}
            o[f"share_starts_behind_0050_after_{y}y"] = round(float((g["rel_days"] > y * 365.25).mean()), 4)
        o["share_starts_loss_gt_30pct"] = {nm: round(float((g[f"{nm}_low"] < -.30).mean()), 4) for nm in ("rule", "0050")}
        o["share_starts_loss_gt_40pct"] = {nm: round(float((g[f"{nm}_low"] < -.40).mean()), 4) for nm in ("rule", "0050")}
        o["n_starts"] = len(g)
        out[v] = o
    return out


def rel_dd(a, b, top=4):
    """相對財富 a/b 的回檔：每一段從前高到收復。"""
    w = np.r_[1.0, np.cumprod(1 + a[1:])] / np.r_[1.0, np.cumprod(1 + b[1:])]
    pk = np.maximum.accumulate(w); at = w >= pk * (1 - EPS)
    ep = []; i = 0
    while i < len(w):
        if at[i]:
            i += 1; continue
        j = i
        while j < len(w) and not at[j]:
            j += 1
        lo = i + int(np.argmin(w[i:j]))
        rec = j < len(w)
        ep.append({"peak": IDX[i - 1], "trough": IDX[lo], "recovered": IDX[j] if rec else None, "depth": round(w[lo] / pk[lo] - 1, 4),
                   "years": round((DT[j if rec else -1] - DT[i - 1]).days / 365.25, 2)})
        i = j
    return {"deepest": sorted(ep, key=lambda e: e["depth"])[:top], "longest": sorted(ep, key=lambda e: -e["years"])[:top], "final_ratio": round(float(w[-1]), 3)}


# ---------- B5 ----------
def b5():
    me = [int(np.flatnonzero(YM == m)[-1]) for m in sorted(set(YM))]
    rows = []
    for e in me:
        yrs = (DT[e] - DT[0]).days / 365.25
        if yrs < 0.98:
            continue
        w = float((HELD[1:e + 1] == 1).mean())
        r, c, l, x = met(RULE[:e + 1], 0), met(CORE[:e + 1], 0), met(LEV[:e + 1], 0), met(mix_entry(w, 0, e), 0)
        rows.append({"end": IDX[e], "e": e, "w": round(w, 4), "rule": rnd(r), "0050": rnd(c), "00631L": rnd(l), "mix": rnd(x), "rel_wealth_vs_0050": round((1 + r["total"]) / (1 + c["total"]), 3), **ff(r, c, x)})
    lc = {}
    mx = mix_entry(float((HELD[1:] == 1).mean()), 0, N - 1)
    lr = {"0050": np.log1p(RULE) - np.log1p(CORE), "mix": np.log1p(RULE) - np.log1p(mx), "00631L": np.log1p(RULE) - np.log1p(LEV)}
    for k, z in lr.items():
        by = {int(y): round(float(z[YR == y].sum()), 4) for y in range(2015, 2027)}; tot = float(z.sum())
        lc[k] = {"log_excess_by_year": by, "total": round(tot, 4), "share_2023_2026": round(float(z[YR >= 2023].sum()) / tot, 4),
                 "2015_2022": round(float(z[YR <= 2022].sum()), 4), "2023_2026": round(float(z[YR >= 2023].sum()), 4)}
    last = {k: ([r["end"] for r in rows if r[k]] or [None])[-1] for k in KEYS}
    ex = np.array([r["rule"]["cagr"] - r["0050"]["cagr"] for r in rows]); tx = np.array([r["rule"]["cagr"] - r["mix"]["cagr"] for r in rows])
    return {"rows": rows, "all": tally(rows), "after_first_lev_buy": tally(rows, lambda r: r["e"] >= FIRST_L), "end_2015_2022": tally(rows, lambda r: r["end"] < "2023"),
            "end_2019_on": tally(rows, lambda r: r["end"] >= "2019"), "by_end_year": {y: tally(rows, lambda r, y=y: r["end"][:4] == str(y)) for y in range(2015, 2027) if any(r["end"][:4] == str(y) for r in rows)},
            "last_failing_end": last, "attribution": lc,
            "published_end_percentile": {"excess_vs_0050": round(float((ex <= ex[-1]).mean()), 4), "excess_vs_mix": round(float((tx <= tx[-1]).mean()), 4)},
            "worst_vs_0050": rows[int(ex.argmin())], "worst_vs_mix": rows[int(tx.argmin())]}


# ---------- 登記外 ----------
def extra():
    from itertools import combinations
    out = {}
    two = [drop_years(list(p)) for p in combinations(range(2015, 2027), 2)]
    out["drop_two_years"] = {"all": tally(two), "worst_vs_0050": sorted([{"y": r["label"], "excess": round(r["rule"]["cagr"] - r["0050"]["cagr"], 4), "rule": r["rule"]["cagr"], "0050": r["0050"]["cagr"], "mix": r["mix"]["cagr"]} for r in two], key=lambda q: q["excess"])[:5],
                             "worst_vs_mix": sorted([{"y": r["label"], "excess": round(r["rule"]["cagr"] - r["mix"]["cagr"], 4)} for r in two], key=lambda q: q["excess"])[:5]}
    me = [int(np.flatnonzero(YM == m)[-1]) for m in sorted(set(YM))]
    rows = []
    for a in me:
        if a > N - 60:
            continue
        r, held = rule_from(a); core = S.switch_curve(np.zeros(N - a, bool), L.iloc[a:], C.iloc[a:])["ret"].to_numpy()
        for e in me:
            if (DT[e] - DT[a]).days < 365 - 5:
                continue
            n = e - a + 1; w = float((held[1:n] == 1).mean())
            m, c, x = met(r[:n], a), met(core[:n], a), met(mix_entry(w, a, e), a)
            rows.append({"a": IDX[a], "e": IDX[e], "w": w, "yrs": (DT[e] - DT[a]).days / 365.25, **ff(m, c, x)})
    out["month_start_x_month_end"] = {"all": tally(rows), "end_by_2022": tally(rows, lambda r: r["e"] < "2023"), "start_2016_on": tally(rows, lambda r: r["a"] >= "2015-10-30"),
                                      **{f"len_{lo}_{hi}y": tally(rows, lambda r, lo=lo, hi=hi: lo <= r["yrs"] + .02 < hi) for lo, hi in ((1, 2), (2, 3), (3, 5), (5, 8), (8, 13))}}
    mx = mix_entry(float((HELD[1:] == 1).mean()), 0, N - 1)
    for nm, b in (("0050", CORE), ("mix", mx)):
        z = pd.Series(np.log1p(RULE) - np.log1p(b), index=YM).groupby(level=0).sum().to_numpy()[1:]
        o = {}
        for sp, q in (("all", z), ("to_2022", z[: 95]), ("from_2023", z[95:])):
            q0 = q - q.mean(); n = len(q); v = (q0 ** 2).sum() / n
            for k in range(1, 7):
                v += 2 * (1 - k / 7) * (q0[k:] * q0[:-k]).sum() / n
            o[sp] = {"months": n, "mean_annual_log_excess": round(q.mean() * 12, 4), "nw_t": round(q.mean() / np.sqrt(v / n), 2)}
        out[f"monthly_active_t_vs_{nm}"] = o
    return out


def b5_from(i0):
    """登記外：起點改成 i0（200 日線第一次算得出來那天），終點每個月底往前移。"""
    r, held = rule_from(i0); core = S.switch_curve(np.zeros(N - i0, bool), L.iloc[i0:], C.iloc[i0:])["ret"].to_numpy(); rows = []
    for m in sorted(set(YM)):
        e = int(np.flatnonzero(YM == m)[-1]); n = e - i0 + 1
        if (DT[e] - DT[i0]).days < 360:
            continue
        w = float((held[1:n] == 1).mean()); q, c, x = met(r[:n], i0), met(core[:n], i0), met(mix_entry(w, i0, e), i0)
        rows.append({"end": IDX[e], "excess_0050": round(q["cagr"] - c["cagr"], 4), "excess_mix": round(q["cagr"] - x["cagr"], 4), **ff(q, c, x)})
    return {"start": IDX[i0], "all": tally(rows), "end_by_2022": tally(rows, lambda z: z["end"] < "2023"), "end_2023_on": tally(rows, lambda z: z["end"] >= "2023"),
            "last_failing_end": {k: ([z["end"] for z in rows if z[k]] or [None])[-1] for k in KEYS}, "year_ends": [z for z in rows if z["end"][5:7] == "12"]}


def warmup():
    """登記外（看完結果後加的）：2015 年 1–10 月 200 日線算不出來，程式一律當「拿 0050」。改用「有幾天算幾天」（至少 60 天）的均線看 2015 差多少。"""
    out = {}
    for mp in (1, 60, 120):
        ma = TX.rolling(200, min_periods=mp).mean()
        st = pd.Series(np.where(TX > ma * 1.02, 1.0, np.where(TX < ma * .98, 0.0, np.nan)), index=TX.index)
        st[ma.isna()] = 0.0; on = st.ffill().fillna(0).astype(bool).to_numpy()
        c = S.switch_curve(on, L, C); r = c["ret"].to_numpy(); h = c["held"].to_numpy()
        w = float((h[1:] == 1).mean()); m, x = met(r, 0), met(mix_entry(w, 0, N - 1), 0)
        y = np.flatnonzero(YR == 2015)[-1] + 1
        out[f"min_{mp}d"] = {"cagr": round(m["cagr"], 4), "mdd": round(m["mdd"], 4), "sharpe": round(m["sharpe"], 3), "w": round(w, 4), "mix_cagr": round(x["cagr"], 4), "trades": int(c["trade"].sum()),
                              "ret_2015": round(float(np.prod(1 + r[1:y]) - 1), 4), "0050_2015": round(float(np.prod(1 + CORE[1:y]) - 1), 4)}
    r = RULE[MA_OK:].copy(); c = CORE[MA_OK:]; w = float((HELD[MA_OK + 1:] == 1).mean())
    out["from_ma_ready"] = {"start": IDX[MA_OK], "rule": rnd(met(r, MA_OK)), "0050": rnd(met(c, MA_OK)), "w": round(w, 4), "mix": rnd(met(mix_entry(w, MA_OK, N - 1), MA_OK))}
    return out


def by_state(d):
    """登記外：起點當天規則說拿正二 / 拿 0050 分開看。"""
    g = d[d.v == "now"]
    return {f"{h}/{'00631L' if s else '0050'}": {**shares(z), "median_excess": round(float((z.r_cagr - z.c_cagr).median()), 4)} for (h, s), z in g[g.yrs >= .98].groupby(["h", "state"])}


def to_end_before_crash():
    """登記外：終點退到 2026-10-30（11 月大跌前），「到最後」的四條各剩多少。"""
    e = int(np.flatnonzero(YM == "2026-10")[-1]); rows = []
    for t in range(0, e - 249, 5):
        r, held = rule_from(t); n = e - t + 1
        core = S.switch_curve(np.zeros(N - t, bool), L.iloc[t:], C.iloc[t:])["ret"].to_numpy()
        w = float((held[1:n] == 1).mean()); rows.append(ff(met(r[:n], t), met(core[:n], t), met(mix_entry(w, t, e), t)))
    return {"end": IDX[e], "every_5th_start": tally(rows)}


def main():
    res = {"meta": {"data_end": IDX[-1], "days": N, "ma_ready": IDX[MA_OK], "first_00631L_buy": IDX[FIRST_L], "share_days_00631L": round(float((HELD[1:] == 1).mean()), 4)}}
    mx = mix_entry(res["meta"]["share_days_00631L"], 0, N - 1)
    res["baseline"] = {"rule": rnd(met(RULE, 0)), "0050": rnd(met(CORE, 0)), "00631L": rnd(met(LEV, 0)), "mix": rnd(met(mx, 0)), "trades": int(FULL["trade"].sum())}
    res["B1"], res["B3"], res["B4"], res["B5"] = b1(), b3(), b4(), b5()
    d = pd.read_pickle(SCR / "b2.pkl") if (SCR / "b2.pkl").exists() and not os.environ.get("FRESH") else b2_grid()
    s = pd.read_pickle(SCR / "starts.pkl") if (SCR / "starts.pkl").exists() and not os.environ.get("FRESH") else worst_starts()
    res["B2"] = b2_summary(d); res["B2_worst_starts"] = worst_summary(s)
    res["relative_drawdown"] = {"vs_0050": rel_dd(RULE, CORE), "vs_mix": rel_dd(RULE, mx), "vs_00631L": rel_dd(RULE, LEV)}
    res["extra_unregistered"] = extra()
    res["extra_unregistered"] |= {"b5_from_ma_ready": b5_from(MA_OK), "warmup_2015": warmup(), "by_start_state": by_state(d), "to_end_ending_2026_10": to_end_before_crash()}
    for r in res["B5"]["rows"]:
        r.pop("e")
    OUT.mkdir(exist_ok=True)
    (OUT / "famB.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


if __name__ == "__main__":
    main()
