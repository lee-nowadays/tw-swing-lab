"""A 族：R0 換參數（登記檔 4.A）。輸出 out/famA.json（只有彙總，沒有每日序列）。

看結果前就定好的細節：
- 對照「同曝險固定比例」：同一段、00631L 比例＝該格在這段收盤拿 00631L 的天數比例（A6 再乘上正二比例），其餘 0050，每月調回。
- 子期間主結果＝從 2015 連續跑再切；另做兩種重新開始：
  freshA＝到 2021 年底以前的價格都看得到，但從現金開始、2022 第一天開盤才進場；
  freshB＝連均線都只用 2022 起的資料重新暖機（最不利的情況）。
- A3 EMA：span=n、adjust=False、前 n 天不算；線性加權：權重 1..n。
- A4 0050 停牌日價格往前補。未還原＝只修 2025-06 分割，不還原配息。
- A5 晚做 k 天＝訊號往後挪 k 天（暖機期一樣第一天就買 0050）。每週/每月看一次＝只有那天的收盤能改變狀態；
  週幾放假→改看同週下一個交易日，後面都沒有→同週最後一個交易日；當月不足 k 天→月底那天。
- A6 拿正二時沒放正二的部分放 0050；換手日設定比例、之後每月底調回；現金利息 0。
- 看到第一輪結果後才加的（不取代登記的主結果）：
  mix_aligned＝固定比例也改成第 1 天開盤才買、扣進場成本（stresslib.mix_curve 是第 0 天收盤就有部位，規則和 0050 是第 1 天開盤才買，
  2015-01-06 剛好大跌，差這一晚對固定比例不利）；F3 拆兩半；CSCV 用「贏過 0050 的部分」再算一次退化；兩段期間名次相關。
- A7 每日報酬分 16 等份（除不盡丟最前面幾天）；同分用平均名次；樣本內並列第一取天數小、緩衝小的。
  往前走：第一次挑在 2017 年 1 月（n=300 的均線 2016-03 才有值，2016 年 1 月挑等於還沒資料）；同年化並列同上。
"""
import json
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
from stresslib import cut, fails, grade, hold_curve, metrics, mix_curve, side_costs, switch_curve, tw_assets, tw_panel  # noqa: E402

OUT = Path(__file__).parent / "out"
NS = [50, 75, 100, 125, 150, 175, 200, 225, 250, 275, 300]
BANDS = [0, .01, .02, .03, .04, .05]
PER = {"full": (None, None), "2015-21": (None, "2021-12-31"), "2022-26": ("2022-01-01", None)}
FK = ["F1_return", "F2_sharpe", "F3_crash", "F4_timing"]

P = tw_panel(); T = tw_assets()
L2, L1 = T["00631L"], T["0050"]
DATES = pd.Index(P.dates.astype(str))
_r = P.raw_close["0050"].ffill().copy()
_r[DATES < "2025-06-18"] *= 47.16 / 188.65
SRC = pd.DataFrame({"taiex": P.market, "0050adj": P.close["0050"].ffill(), "0050raw": _r})
N = len(DATES)


# ---------- 訊號 ----------
def band_state(px, ma, up, dn, check=None):
    s = np.where(px > ma * (1 + up), 1.0, np.where(px < ma * (1 - dn), 0.0, np.nan))
    if check is not None:
        s[~check] = np.nan
    s[np.isnan(np.asarray(ma, float))] = 0.0
    return pd.Series(s).ffill().fillna(0).to_numpy().astype(bool)


def average(px, n, kind="sma"):
    if kind == "sma":
        return px.rolling(n, min_periods=n).mean()
    if kind == "ema":
        return px.ewm(span=n, adjust=False, min_periods=n).mean()
    w = np.arange(1, n + 1, dtype=float); w /= w.sum()
    v = px.to_numpy(float); out = np.full(len(v), np.nan)
    if len(v) >= n:
        out[n - 1:] = np.convolve(v, w[::-1], "valid")
    return pd.Series(out, index=px.index)


def week_check(dates, wd):
    d = pd.to_datetime(dates); g = pd.DataFrame({"i": range(len(d)), "wd": d.weekday, "wk": d - pd.to_timedelta(d.weekday, unit="D")})
    m = np.zeros(len(d), bool)
    for _, x in g.groupby("wk"):
        later = x[x.wd >= wd]
        m[(later.i.iloc[0] if len(later) else x.i.iloc[-1])] = True
    return m


def month_check(dates, k):
    ym = pd.Series(dates.str[:7]); m = np.zeros(len(dates), bool)
    for _, x in ym.groupby(ym):
        m[x.index[min(k, len(x)) - 1]] = True
    return m


def sig(src, n=200, up=.02, dn=.02, kind="sma", source="taiex", lag=0, weekday=None, monthday=None):
    px = src[source]; d = pd.Index(src.index.astype(str))
    ck = week_check(d, weekday) if weekday is not None else (month_check(d, monthday) if monthday is not None else None)
    on = band_state(px.to_numpy(float), average(px, n, kind).to_numpy(), up, dn, ck)
    return np.r_[np.zeros(lag, bool), on[: len(on) - lag]] if lag else on


# ---------- A6 用的多標的模擬 ----------
def weights_curve(on, w_on, w_off, A, B):
    """w=(正二,0050,現金)。換手日開盤調到目標，之後每月底收盤調回。回傳 (每日報酬, 每天正二目標比例)。"""
    b, s = side_costs(); n = len(on); idx = pd.Index(A.index.astype(str)); mon = idx.str[:7]
    O = np.c_[A["open"], B["open"], np.ones(n)]; C = np.c_[A["close"], B["close"], np.ones(n)]
    v = np.array([0., 0., 1.]); tgt = None; out = np.zeros(n); wa = np.zeros(n)

    def trade(v, w):
        tot = v.sum(); V = tot
        for _ in range(30):
            d = w * V - v; d[2] = 0
            V = tot - b * d.clip(0).sum() - s * (-d).clip(0).sum()
        return w * V
    prev = 1.0
    for i in range(1, n):
        want = np.array(w_on if on[i - 1] else w_off, float)
        ok = not np.isnan(O[i, :2]).any()
        if ok and (tgt is None or (want != tgt).any()):
            v = trade(v * O[i] / C[i - 1], want) * C[i] / O[i]; tgt = want
        else:
            v = v * C[i] / C[i - 1]
        if tgt is not None and i + 1 < n and mon[i + 1] != mon[i]:
            v = trade(v, tgt)
        out[i] = v.sum() / prev - 1; prev = v.sum(); wa[i] = tgt[0] if tgt is not None else 0
    return pd.Series(out, index=A.index), wa


# ---------- 每一格 ----------
def cells():
    c = []
    for n in NS:
        for b in BANDS:
            c.append(("A1", f"n{n}_b{b:.0%}", dict(n=n, up=b, dn=b), None))
    for u in (0, .01, .02, .03, .04):
        for d in (0, .01, .02, .03, .04):
            c.append(("A2", f"up{u:.0%}_dn{d:.0%}", dict(up=u, dn=d), None))
    for k in ("ema", "wma"):
        for n in (150, 200, 250):
            for b in (0, .02):
                c.append(("A3", f"{k}{n}_b{b:.0%}", dict(kind=k, n=n, up=b, dn=b), None))
    for s in ("taiex", "0050adj", "0050raw"):
        for n in (150, 200, 250):
            c.append(("A4", f"{s}_n{n}", dict(source=s, n=n), None))
    for k in range(11):
        c.append(("A5_lag", f"lag{k}", dict(lag=k), None))
    for w in range(5):
        c.append(("A5_week", f"wd{w + 1}", dict(weekday=w), None))
    for k in range(1, 21):
        c.append(("A5_month", f"md{k}", dict(monthday=k), None))
    for name, wo in (("0050", (0, 1, 0)), ("cash", (0, 0, 1)), ("half", (0, .5, .5))):
        for w in (.25, .5, .75, 1.0):
            c.append(("A6", f"off_{name}_w{w:.0%}", {}, ((w, 1 - w, 0), wo)))
    return c


def simulate(kw, wt, src, A, B, on=None):
    on = sig(src, **kw) if on is None else on
    if wt is None:
        r = switch_curve(on, A, B)
        return r["ret"], (r["held"] == 1).to_numpy(float), r["trade"].to_numpy(), (r["held"] == 0).to_numpy(float)
    ret, wa = weights_curve(on, *wt, A, B)
    ch = np.r_[False, True, np.diff(on[:-1].astype(int)) != 0]
    held_on = np.r_[False, on[:-1]]
    return ret, wa, ch, np.where(held_on, wt[0][1], wt[1][1])


def mix_aligned(w, A, B):
    """固定比例，第 1 天開盤才買、扣進場成本（跟規則、0050 一樣）。"""
    A, B = A.copy(), B.copy()
    for x in (A, B):
        x.iloc[0, x.columns.get_loc("close")] = x["open"].iloc[1]
    r = mix_curve(w, A, B); r.iloc[1] = (1 + r.iloc[1]) / (1 + side_costs()[0]) - 1
    return r


def judge(ret, w2, tr, w1, A, B, bench, start, end, three=False):
    r = cut(ret, start, end); k = slice(N_loc(ret, start, end)[0] + 1, N_loc(ret, start, end)[1])
    w = float(np.mean(w2[k])); i0, i1 = N_loc(ret, start, end)
    m = metrics(r); mx = metrics(mix_curve(w, A.iloc[i0:i1], B.iloc[i0:i1]))
    o = {q: m[q] for q in ("cagr", "mdd", "sharpe", "vol", "worst_12m")}
    o.update(trades=int(tr[k].sum()), share2x=w, mix_cagr=mx["cagr"], mix_mdd=mx["mdd"], mix_sharpe=mx["sharpe"],
             excess_mix=m["cagr"] - mx["cagr"], excess_0050=m["cagr"] - bench["cagr"], fail=fails(m, bench, mx))
    al = metrics(mix_aligned(w, A.iloc[i0:i1], B.iloc[i0:i1]))["cagr"] if i0 == 0 else mx["cagr"]  # 切出來的段落本來就都有部位
    o.update(mix_aligned_cagr=al, F4_aligned=bool(m["cagr"] <= al), F3_10pp=bool(m["mdd"] < bench["mdd"] - .10), F3_50=bool(m["mdd"] < -.50))
    if three:  # A6 補充：連現金比例也對齊的三標的固定比例
        w1m = float(np.mean(w1[k]))
        o["mix3_cagr"] = metrics(weights_curve(np.ones(i1 - i0, bool), (w, w1m, max(0, 1 - w - w1m)), (0, 0, 1), A.iloc[i0:i1], B.iloc[i0:i1])[0])["cagr"]
    return o


def N_loc(ret, start, end):
    idx = ret.index.astype(str)
    i0 = 0 if start is None else max(0, int(np.searchsorted(idx, start)) - 1)
    return i0, (len(idx) if end is None else int(np.searchsorted(idx, end, side="right")))


def bench_of(A, B, start, end):
    return {"0050": metrics(cut(hold_curve(B), start, end)), "00631L": metrics(cut(hold_curve(A), start, end))}


def pct(vals, x):  # 贏過多少格（同分算一半）
    v = np.asarray(vals); return float(((v < x - 1e-12).mean() + (np.abs(v - x) <= 1e-12).mean() / 2))


def summarize(res, r0):
    out = {"cells": len(res)}
    for f in FK:
        s = sum(x["fail"][f] for x in res.values())
        out[f] = {"failed": int(s), "share": s / len(res), "grade": grade(s / len(res))}
    out["post_hoc"] = {q: int(sum(x[q] for x in res.values())) for q in ("F4_aligned", "F3_10pp", "F3_50")}
    if all("mix3_cagr" in x for x in res.values()):
        out["post_hoc"]["F4_mix3"] = int(sum(x["cagr"] <= x["mix3_cagr"] for x in res.values()))
    for q in ("cagr", "mdd", "sharpe", "excess_mix"):
        v = {k: x[q] for k, x in res.items()}; a = np.array(list(v.values()))
        out[q] = {"min": float(a.min()), "p25": float(np.quantile(a, .25)), "median": float(np.median(a)), "p75": float(np.quantile(a, .75)),
                  "max": float(a.max()), "worst_cell": min(v, key=v.get), "R0": r0[q], "R0_percentile": pct(a, r0[q])}
    out["trades_range"] = [min(x["trades"] for x in res.values()), max(x["trades"] for x in res.values())]
    return out


FAM = ["A1", "A1_near9", "A2", "A3", "A4", "A5_lag", "A5_week", "A5_month", "A6", "ALL"]


def pick(res, fam):
    if fam == "A1_near9":
        ok = {f"n{n}_b{b:.0%}" for n in (175, 200, 225) for b in (.01, .02, .03)}
        return {k: v for (f, k), v in res.items() if f == "A1" and k in ok}
    if fam == "ALL":
        return {f"{f}:{k}": v for (f, k), v in res.items()}
    return {k: v for (f, k), v in res.items() if f == fam}


def run_all(src, A, B, periods, sigs=None):
    """sigs：若給，直接用這些訊號（已切好）。"""
    C = cells(); res = {p: {} for p in periods}; daily = {}
    bench = {p: bench_of(A, B, *periods[p]) for p in periods}
    for fam, name, kw, wt in C:
        x = simulate(kw, wt, src, A, B, None if sigs is None else sigs[(fam, name)])
        if fam == "A1":
            daily[name] = x[0].to_numpy()
        for p, (s, e) in periods.items():
            res[p][(fam, name)] = judge(*x, A, B, bench[p]["0050"], s, e, three=fam == "A6")
    summ = {p: {f: summarize(pick(res[p], f), res[p][("A1", "n200_b2%")]) for f in FAM} for p in periods}
    return res, summ, bench, daily


def heat(res):
    g = lambda q: [[res[("A1", f"n{n}_b{b:.0%}")][q] for b in BANDS] for n in NS]  # noqa: E731
    h = {"rows_n": NS, "cols_band": BANDS, **{q: g(q) for q in ("cagr", "mdd", "sharpe", "excess_mix", "excess_0050", "trades", "share2x")}}
    h["fail"] = {f: [[int(res[("A1", f"n{n}_b{b:.0%}")]["fail"][f]) for b in BANDS] for n in NS] for f in FK}
    return h


# ---------- A7 ----------
def cscv(R, bench, S=16, per_year=250):
    """R：T×N 每日報酬；bench：{名稱: T 向量}。Bailey 等人的組合對稱交叉驗證。"""
    nb = len(R) // S; R = R[len(R) - nb * S:]; T = len(R)
    names = list(bench); B = np.c_[tuple(bench[k][-T:] for k in names)] if names else np.zeros((T, 0))
    X = np.c_[R, B].reshape(S, nb, -1); K = R.shape[1]
    s1, s2, sl = X.sum(1), (X ** 2).sum(1), np.log1p(X).sum(1)
    comb = np.array(list(combinations(range(S), S // 2))); M = np.zeros((len(comb), S)); np.put_along_axis(M, comb, 1, 1)
    h = nb * S // 2

    def perf(W, kind):
        if kind == "cagr":
            return np.expm1(W @ sl * per_year / h)
        mu = W @ s1 / h; var = (W @ s2 - h * mu ** 2) / (h - 1)
        return mu / np.sqrt(var) * np.sqrt(per_year)
    out = {"S": S, "days_per_block": nb, "T_used": T, "combos": len(comb)}
    for kind in ("cagr", "sharpe"):
        I, O = perf(M, kind), perf(1 - M, kind); r = np.arange(len(M))
        best = np.argmax(I[:, :K] >= I[:, :K].max(1, keepdims=True) - 1e-12, 1)
        o = O[r, best]; Ov = O[:, :K]
        lt = (Ov < o[:, None] - 1e-12).sum(1); eq = (np.abs(Ov - o[:, None]) <= 1e-12).sum(1)
        w = (lt + (eq + 1) / 2) / (K + 1); lam = np.log(w / (1 - w)); i = I[r, best]
        sl_, ic = np.polyfit(i, o, 1)
        d = {"PBO": float((lam <= 0).mean()), "median_oos_rank_pct": float(np.median(w)), "slope": float(sl_), "intercept": float(ic),
             "r2": float(np.corrcoef(i, o)[0, 1] ** 2), "is_mean": float(i.mean()), "oos_mean": float(o.mean()),
             "oos_grid_median_mean": float(np.median(Ov, 1).mean()), "p_oos_negative": float((o < 0).mean())}
        for j, nm in enumerate(names):
            d[f"p_oos_loss_vs_{nm}"] = float((o <= O[:, K + j]).mean())
        if "0050" in names:  # 登記外：扣掉同一批段落的 0050 再看退化
            j = K + names.index("0050"); xi, xo = i - I[:, j], o - O[:, j]
            d["excess0050"] = {"is_mean": float(xi.mean()), "oos_mean": float(xo.mean()), "slope": float(np.polyfit(xi, xo, 1)[0]),
                               "oos_grid_median_mean": float((np.median(Ov, 1) - O[:, j]).mean())}
        u, c = np.unique(best, return_counts=True); q = np.argsort(-c)[:5]
        d["picked_top5"] = {A1N[u[z]]: round(float(c[z] / len(M)), 4) for z in q}; d["distinct_picked"] = len(u)
        out[kind] = d
    return out


A1N = [f"n{n}_b{b:.0%}" for n in NS for b in BANDS]
A1S = None


def walk_forward(R, S_on, first_year, sel_start=0, tie="small"):
    """每年 1 月（前一年最後一個交易日收盤後）用過去年化最高的那格，隔年照做。從現金重新開始，R0、0050 同一天開始。"""
    yr = DATES.str[:4].astype(int).to_numpy(); picks = {}; on = np.zeros(N, bool); last_y = yr[-1]
    cum = np.log1p(R).cumsum(0)
    for y in range(first_year, last_y + 1):
        j = int(np.flatnonzero(yr < y)[-1])  # 最後看得到的一天
        tot = cum[j] - cum[sel_start]
        c = np.flatnonzero(tot >= tot.max() - 1e-12); k = int(c[0] if tie == "small" else c[-1])
        e = N if y == last_y else int(np.flatnonzero(yr == y)[-1])
        on[j:e] = S_on[k][j:e]; yrs = (pd.Timestamp(DATES[j]) - pd.Timestamp(DATES[sel_start])).days / 365.25
        r0r = float((tot > tot[A1N.index("n200_b2%")] + 1e-12).sum() + 1)
        picks[y] = {"pick": A1N[k], "ties": len(c), "past_cagr": float(np.expm1(tot[k] / yrs)), "R0_rank_of_66": r0r}
    i0 = int(np.flatnonzero(yr < first_year)[-1]); A, B = L2.iloc[i0:], L1.iloc[i0:]
    wf = switch_curve(on[i0:], A, B); r0 = switch_curve(S_on[A1N.index("n200_b2%")][i0:], A, B); b = hold_curve(B); a = hold_curve(A)
    out = {"first_pick": f"{first_year}-01", "start": DATES[i0], "picks": picks}
    for p, (s, e) in PER.items():
        q0, q1 = N_loc(wf["ret"], s, e); w = float((wf["held"].iloc[q0 + 1:q1] == 1).mean()); w0 = float((r0["held"].iloc[q0 + 1:q1] == 1).mean())
        mm = lambda x: {k: metrics(x)[k] for k in ("cagr", "mdd", "sharpe")}  # noqa: E731
        d = {"wf": mm(cut(wf["ret"], s, e)), "R0": mm(cut(r0["ret"], s, e)), "0050": mm(cut(b, s, e)), "00631L": mm(cut(a, s, e)),
             "mix_wf": mm(mix_curve(w, A.iloc[q0:q1], B.iloc[q0:q1])), "mix_R0": mm(mix_curve(w0, A.iloc[q0:q1], B.iloc[q0:q1])),
             "mix_wf_aligned_cagr": metrics(mix_aligned(w, A.iloc[q0:q1], B.iloc[q0:q1]))["cagr"] if q0 == 0 else None,
             "share2x_wf": w, "share2x_R0": w0, "trades_wf": int(wf["trade"].iloc[q0 + 1:q1].sum()), "trades_R0": int(r0["trade"].iloc[q0 + 1:q1].sum())}
        d["fail_wf"] = fails(d["wf"], d["0050"], d["mix_wf"]); d["fail_R0"] = fails(d["R0"], d["0050"], d["mix_R0"]); out[p] = d
    yy = {}
    for y in range(first_year, last_y + 1):
        f = lambda x: float(np.expm1(np.log1p(x[x.index.astype(str).str[:4] == str(y)]).sum()))  # noqa: E731
        yy[y] = {"wf": f(wf["ret"]), "R0": f(r0["ret"]), "0050": f(b)}
    out["by_year"] = yy; return out


def clean(o):
    if isinstance(o, dict): return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, (np.bool_, bool)): return bool(o)
    if isinstance(o, (np.integer,)): return int(o)
    if isinstance(o, (float, np.floating)): return round(float(o), 6)
    return o


def main():
    J = {"meta": {"data": [DATES[0], DATES[-1]], "days": N, "criteria": "PREREG 3", "cells_per_period": len(cells())}}
    C = cells(); allsig = {(f, k): sig(SRC, **kw) for f, k, kw, _ in C}
    res, summ, bench, daily = run_all(SRC, L2, L1, PER, allsig)
    J["bench"] = bench; J["summary"] = summ
    J["cells"] = {p: {f"{f}:{k}": v for (f, k), v in res[p].items()} for p in PER}
    J["A1_heatmap"] = {p: heat(res[p]) for p in PER}

    # 重新開始
    i0 = N_loc(L2["close"], "2022-01-01", None)[0]; one = {"2022-26": (None, None)}
    ra = run_all(SRC.iloc[i0:], L2.iloc[i0:], L1.iloc[i0:], one, {k: v[i0:] for k, v in allsig.items()})
    rb = run_all(SRC.iloc[i0:], L2.iloc[i0:], L1.iloc[i0:], one)
    J["fresh_2022"] = {"freshA_keep_history": {"summary": ra[1]["2022-26"], "bench": ra[2]["2022-26"], "heatmap": heat(ra[0]["2022-26"])},
                       "freshB_rewarm": {"summary": rb[1]["2022-26"], "bench": rb[2]["2022-26"], "heatmap": heat(rb[0]["2022-26"])}}

    # 暖機期：全部格子從第 300 天（2016-03）同一天開始
    k = 299; cs = {"full": (None, None), "2015-21": (None, "2021-12-31")}
    rc = run_all(SRC.iloc[k:], L2.iloc[k:], L1.iloc[k:], cs, {q: v[k:] for q, v in allsig.items()})
    J["common_start"] = {"start": DATES[k], "bench": rc[2], "summary": rc[1], "A1_heatmap": {p: heat(rc[0][p]) for p in cs}}
    w = {}
    for p in cs:
        a = np.array([res[p][("A1", q)]["cagr"] for q in A1N]); c = np.array([rc[0][p][("A1", q)]["cagr"] for q in A1N])
        ea = a - bench[p]["0050"]["cagr"]; ec = c - rc[2][p]["0050"]["cagr"]; nn = np.array([n for n in NS for _ in BANDS])
        w[p] = {"rank_corr_cagr": float(pd.Series(a).rank().corr(pd.Series(c).rank())), "excess0050_warm_mean_by_n": {n: float(ea[nn == n].mean()) for n in NS},
                "excess0050_common_mean_by_n": {n: float(ec[nn == n].mean()) for n in NS},
                "corr_n_vs_cagr_warm": float(np.corrcoef(nn, a)[0, 1]), "corr_n_vs_cagr_common": float(np.corrcoef(nn, c)[0, 1])}
    # 暖機期（第 1–299 天）每個天數累積報酬
    w["return_first_299_days_by_n"] = {n: float(np.mean([np.prod(1 + daily[f"n{n}_b{b:.0%}"][1:k + 1]) - 1 for b in BANDS])) for n in NS}
    h5, h2 = (float(np.prod(1 + hold_curve(x).to_numpy()[1:k + 1]) - 1) for x in (L1, L2)); w["return_first_299_days_0050"] = h5; w["return_first_299_days_00631L"] = h2
    J["warmup"] = w

    # 看到結果後才加：2015–21 的 F4 是不是「沒有均線那段」造成的？換起點看 R0；另看終點停在 2026-09-30
    def r0_from(k, start, end, n=200, bd=.02):
        A, B = L2.iloc[k:], L1.iloc[k:]; r = switch_curve(sig(SRC, n=n, up=bd, dn=bd)[k:], A, B); q0, q1 = N_loc(r["ret"], start, end)
        w_ = float((r["held"].iloc[q0 + 1:q1] == 1).mean()); m = metrics(cut(r["ret"], start, end)); bb = metrics(cut(hold_curve(B), start, end))
        x = metrics((mix_aligned if q0 == 0 else mix_curve)(w_, A.iloc[q0:q1], B.iloc[q0:q1]))
        return {"cagr": m["cagr"], "mdd": m["mdd"], "sharpe": m["sharpe"], "sharpe_0050": bb["sharpe"], "excess_mix_aligned": m["cagr"] - x["cagr"]}
    J["posthoc_start_shift_2015_21"] = {DATES[z]: r0_from(z, None, "2021-12-31") for z in (0, 50, 100, 150, 199, 250, 299, 350, 400)}
    z = [r0_from(199, None, "2021-12-31", n, b)["excess_mix_aligned"] <= 0 for n in NS if n <= 200 for b in BANDS]
    J["posthoc_day200_n_le_200_F4"] = {"start": DATES[199], "failed": int(sum(z)), "cells": len(z)}
    J["posthoc_end_2026_09_30"] = {"full": r0_from(0, None, "2026-09-30"), "2022-26": r0_from(0, "2022-01-01", "2026-09-30")}

    # A7
    R = np.c_[tuple(daily[q] for q in A1N)]; b5 = hold_curve(L1).to_numpy(); r0 = daily["n200_b2%"]
    J["A7_cscv"] = {}
    for p, (s, e) in {**PER, "full_common_start": (DATES[300], None)}.items():
        a, z = N_loc(L2["close"], s, e); w0 = float(np.mean(res["full"][("A1", "n200_b2%")]["share2x"]))
        mx = mix_curve(w0, L2, L1).to_numpy()
        J["A7_cscv"][p] = cscv(R[a + 1:z], {"0050": b5[a + 1:z], "mix73": mx[a + 1:z], "R0": r0[a + 1:z]})
    S_on = [allsig[("A1", q)] for q in A1N]
    J["A7_walkforward"] = {"main_2017": walk_forward(R, S_on, 2017), "common_window_select_2017": walk_forward(R, S_on, 2017, sel_start=299),
                           "tie_large_2017": walk_forward(R, S_on, 2017, tie="large"),
                           "first_2018": walk_forward(R, S_on, 2018), "first_2019": walk_forward(R, S_on, 2019), "first_2020": walk_forward(R, S_on, 2020)}

    # 有效變體數：和 0050 的每日差額的相關矩陣特徵值
    X = R[300:] - b5[300:, None]; ev = np.linalg.eigvalsh(np.corrcoef(X.T)); 
    J["effective"] = {"distinct_signal_paths_A1": len({s.tobytes() for s in S_on}), "eff_variants_participation_ratio": float(ev.sum() ** 2 / (ev ** 2).sum()),
                      "top_eigen_share": float(ev[-1] / ev.sum())}
    # 登記外：R0 對固定比例的每日差額 t 值
    ca = {p: pd.Series([res[p][("A1", q)]["cagr"] for q in A1N]).rank() for p in PER}; xm = {p: pd.Series([res[p][("A1", q)]["excess_mix"] for q in A1N]).rank() for p in PER}
    top = np.argsort(-ca["2015-21"].to_numpy())[:10]
    J["extra_rank_2015_21_vs_2022_26"] = {"spearman_cagr": float(ca["2015-21"].corr(ca["2022-26"])), "spearman_excess_mix": float(xm["2015-21"].corr(xm["2022-26"])),
                                          "top10_IS_mean_OOS_percentile": float(((ca["2022-26"].to_numpy()[top] - .5) / 66).mean())}
    ex = {}
    for p, (s, e) in PER.items():
        a, z = N_loc(L2["close"], s, e); m = mix_curve(res[p][("A1", "n200_b2%")]["share2x"], L2.iloc[a:z], L1.iloc[a:z]).to_numpy()[1:]
        d = r0[a + 1:z] - m; ex[p] = {"mean_ann": float(d.mean() * 250), "t": float(d.mean() / d.std(ddof=1) * np.sqrt(len(d)))}
    J["extra_R0_vs_mix_tstat"] = ex
    OUT.mkdir(exist_ok=True); (OUT / "famA.json").write_text(json.dumps(clean(J), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
