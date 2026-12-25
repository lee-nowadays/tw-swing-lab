"""F 族：換市場、換年代（登記檔 4.F）。用法：OMP_NUM_THREADS=1 python research_stress/famF.py
輸出 research_stress/out/famF.json（只有彙總，沒有每日序列）。以下設定都在看結果前定好。
- 成本：登記檔第 1 節的基本成本（買 0.1855%、賣 0.2855%）；敏感度：每邊 0.05%、每邊 0.30%（repo 裡 U1 美股登記的手續費 0.25%+滑價 0.05%）。
- 合成 2 倍費用 1%（登記）；跟實際 SSO/QLD 核對後發現每年高估約 0.6–0.7 點，另加費用 1.7% 的敏感度（看到核對結果後、看到規則結果前加的）。
- 訊號：同一檔未還原收盤價。評估起點：R0／R3 = 均線算得出來那天；A1 格點 = 第 300 個交易日（66 格同一起點）。
- 分段：連續跑再切，切點前一天收盤當起點。同曝險比例在每一段各自算、每月調回。
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stresslib as S  # noqa: E402

OUT = Path(__file__).resolve().parent / "out" / "famF.json"
SECT = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
IDX = ["^GSPC", "^IXIC", "^NDX", "^RUT"]
TK = ["SPY", "QQQ", "DIA", "MDY", "IWM", "SMH", "SOXX"] + SECT + IDX
PER = {"2000-03~2002-10": ("2000-03-01", "2002-10-31"), "2007-10~2009-03": ("2007-10-01", "2009-03-31"),
       "2010-19": ("2010-01-01", "2019-12-31"), "2020-26": ("2020-01-01", "2026-12-31")}
NS = [50, 75, 100, 125, 150, 175, 200, 225, 250, 275, 300]
BANDS = [0, .01, .02, .03, .04, .05]
COSTS = {"base": S.side_costs(), "low_0.05%": (.0005, .0005), "site_us_0.30%": (.003, .003)}
FKEYS = ["F1_return", "F2_sharpe", "F3_crash", "F4_timing"]


# ---------- 快速工具 ----------
def sig(raw, n, band):
    return S.on_signal(S.EtfRule("ma", n=n, band=band, on="A", off="B"), raw).to_numpy()


def seg(dates, start, end):
    """回傳 (i0, i1)：i0 是起點前一天（當基準），報酬算 i0+1..i1。"""
    return max(0, int(np.searchsorted(dates, start)) - 1), int(np.searchsorted(dates, end, side="right")) - 1


def met(r, yrs):
    """跟 stresslib.metrics 一樣（main 裡有核對）。r 不含基準日。"""
    eq = np.cumprod(1 + r)
    pk = np.maximum.accumulate(np.r_[1.0, eq])[1:]
    sd = r.std(ddof=1)
    return {"cagr": float(eq[-1] ** (1 / yrs) - 1), "mdd": float((eq / pk - 1).min()),
            "sharpe": float(r.mean() / sd * np.sqrt(250)) if sd > 0 else np.nan, "vol": float(sd * np.sqrt(250))}


def mix(w, ra, rb, mon, cost):
    """固定比例 w，月底收盤調回，成本 = 調整金額×cost。向量化版的 stresslib.mix_curve（main 裡有核對）。"""
    n = len(ra)
    first = np.r_[True, mon[1:] != mon[:-1]]
    st = np.flatnonzero(first); g = np.cumsum(first) - 1
    ca, cb = np.cumprod(1 + ra), np.cumprod(1 + rb)
    a0, b0 = np.r_[1.0, ca][st], np.r_[1.0, cb][st]
    va, vb = w * ca / a0[g], (1 - w) * cb / b0[g]
    tot = va + vb
    r = tot / np.r_[1.0, tot[:-1]] - 1
    r[st] = tot[st] - 1
    last = np.r_[st[1:] - 1, n - 1][:-1]  # 最後一段不調
    k = 1 - np.abs(va[last] - w * tot[last]) / tot[last] * cost
    r[last] = (1 + r[last]) * k - 1
    return r


class Mkt:
    """一檔：1 倍 A1、2 倍合成 A2、國庫券。"""

    def __init__(s, t, open_mode="open", fee=.01):
        s.t = t
        s.A = S.us_asset(t)
        if open_mode == "close":  # 改成隔天收盤成交
            s.A = s.A.assign(open=s.A["close"])
        s.L = S.synth_lev(s.A, 2.0, fee=fee)
        s.dates = np.array([str(x) for x in s.A.index], dtype=object); s.mon = np.array([d[:7] for d in s.dates])
        s.dt = pd.to_datetime(s.dates).to_numpy()
        s.r1 = s.A["close"].pct_change().fillna(0).to_numpy(); s.r2 = s.L["close"].pct_change().fillna(0).to_numpy()
        s.rf = (S.tbill().reindex(s.A.index).ffill().bfill() / 252).to_numpy()
        s.n = len(s.dates)

    def yrs(s, i0, i1):
        return float((s.dt[i1] - s.dt[i0]) / np.timedelta64(1, "D")) / 365.25

    def rule(s, on, costs=COSTS["base"], delay=0, to_cash=False):
        d = S.switch_curve(on, s.A if to_cash else s.L, None if to_cash else s.A, buy=costs[0], sell=costs[1], delay=delay)
        return d["ret"].to_numpy(), d["held"].to_numpy(), d["trade"].to_numpy()

    def cell(s, r, held, trade, i0, i1, costs=COSTS["base"], to_cash=False, rf_cash=False, full=True):
        """一格：規則、1 倍、同曝險、2 倍的指標和四條標準。"""
        a, b = i0 + 1, i1 + 1; y = s.yrs(i0, i1)
        on = held[a:b] == 1; w = float(on.mean())
        cash = s.rf[a:b] if rf_cash else np.zeros(b - a)
        rr = r[a:b]
        if to_cash:
            if rf_cash:
                rr = rr + np.where((held[a:b] == 0) & ~trade[a:b], cash, 0)
            m = mix(w, s.r1[a:b], cash, s.mon[a:b], max(costs))
        else:
            m = mix(w, s.r2[a:b], s.r1[a:b], s.mon[a:b], sum(costs))
        o = {"rule": met(rr, y), "hold": met(s.r1[a:b], y), "mix": met(m, y)}
        if full and not to_cash:
            o["lev2"] = met(s.r2[a:b], y)
        o["fails"] = S.fails(o["rule"], o["hold"], o["mix"])
        o["F3_rel"] = bool(o["rule"]["mdd"] < o["hold"]["mdd"] - .10); o["F3_abs"] = bool(o["rule"]["mdd"] < -.5)
        o["hold_abs"] = bool(o["hold"]["mdd"] < -.5)
        o["w"] = w; o["trades"] = int(trade[a:b].sum()); o["start"], o["end"] = s.dates[a], s.dates[i1]
        return o


def tally(cells):
    n = len(cells)
    if not n:
        return {"n": 0}
    o = {"n": n}
    for k in FKEYS:
        f = sum(c["fails"][k] for c in cells); o[k] = [f, round(f / n, 4), S.grade(f / n)]
    for k in ("F3_rel", "F3_abs", "hold_abs"):
        o[k] = round(sum(c[k] for c in cells) / n, 4)
    o["mdd_shallower_than_hold"] = round(np.mean([c["rule"]["mdd"] > c["hold"]["mdd"] for c in cells]), 4)
    ex = lambda a, b, k: np.array([c[a][k] - c[b][k] for c in cells])  # noqa: E731
    for nm, a, b, k in [("cagr_vs_hold", "rule", "hold", "cagr"), ("cagr_vs_mix", "rule", "mix", "cagr"),
                        ("mdd_vs_hold", "rule", "hold", "mdd"), ("mdd_vs_mix", "rule", "mix", "mdd"), ("sharpe_vs_hold", "rule", "hold", "sharpe"),
                        ("sharpe_vs_mix", "rule", "mix", "sharpe")]:
        x = ex(a, b, k); o[nm] = {"median": float(np.median(x)), "p10": float(np.quantile(x, .1)), "p90": float(np.quantile(x, .9)), "min": float(x.min())}
    return o


def slim(c):
    return {k: ({q: round(v, 4) for q, v in x.items()} if isinstance(x, dict) and k != "fails" else (round(x, 4) if isinstance(x, float) else x)) for k, x in c.items()}


# ---------- 各段 ----------
def validate():
    """合成倍數 vs 實際 ETF。"""
    res = {}
    for real, base, lev in [("SSO", "SPY", 2), ("SPUU", "SPY", 2), ("QLD", "QQQ", 2), ("UPRO", "SPY", 3), ("SPXL", "SPY", 3), ("TQQQ", "QQQ", 3)]:
        R = S.us_asset(real); X = S.synth_lev(S.us_asset(base), lev)
        d = pd.concat([R["close"].pct_change(), X["close"].reindex(R.index).pct_change()], axis=1, keys=["real", "syn"]).dropna()
        y = (pd.Timestamp(d.index[-1]) - pd.Timestamp(R.index[0])).days / 365.25
        m = {k: met(d[k].to_numpy(), y) for k in d}
        yr = (1 + d).groupby(d.index.str[:4]).prod() - 1
        diff = (yr["syn"] - yr["real"])
        lg = np.log1p(d); mo = lg.groupby(d.index.str[:7]).sum()
        res[real] = {"base": base, "lev": lev, "from": R.index[0], "real": m["real"], "syn": m["syn"],
                     "cagr_syn_minus_real": m["syn"]["cagr"] - m["real"]["cagr"], "mdd_syn_minus_real": m["syn"]["mdd"] - m["real"]["mdd"],
                     "daily_corr": float(d.corr().iloc[0, 1]), "monthly_log_diff_std": float((mo.syn - mo.real).std()),
                     "annual_diff": {k: round(float(v), 4) for k, v in diff.items()}, "annual_abs_mean": float(diff.abs().mean()), "annual_abs_max": float(diff.abs().max()),
                     "annual_real": {k: round(float(v), 4) for k, v in yr["real"].items()}}
    # 規則 R0 用真的 2 倍 vs 合成 2 倍
    for real, base in [("SSO", "SPY"), ("QLD", "QQQ")]:
        A = S.us_asset(base); on = pd.Series(sig(A["raw_close"], 200, .02), index=A.index)
        R = S.us_asset(real); ix = R.index; A = A.loc[ix]; X = S.synth_lev(S.us_asset(base), 2).loc[ix]
        res[real]["R0_with_real"] = S.metrics(S.switch_curve(on[ix], R, A)["ret"]); res[real]["R0_with_syn"] = S.metrics(S.switch_curve(on[ix], X, A)["ret"])
    return res


def open_quality():
    d = S.us_long(); d = d[d["ticker"].isin(TK)].sort_values(["ticker", "date"]).copy()
    d["pc"] = d.groupby("ticker")["close"].shift(1); d["y"] = d["date"].str[:4].astype(int)
    d["bad"] = (d["open"] == d["pc"]) | (d["open"] == d["close"])
    d["era"] = pd.cut(d["y"], [1992, 1999, 2005, 2015, 2026], labels=["1993-99", "2000-05", "2006-15", "2016-26"])
    return d.pivot_table(index="ticker", columns="era", values="bad", aggfunc="mean", observed=False).round(4).astype(object).where(lambda x: x.notna(), None).T.to_dict()


def windows(m, i_ready):
    """每季起點的 10 年窗。"""
    q = pd.PeriodIndex(pd.to_datetime(m.dates), freq="Q").astype(str).to_numpy()
    st = np.flatnonzero(np.r_[False, q[1:] != q[:-1]])
    last = pd.Timestamp(m.dt[-1])
    for i in st:
        if i - 1 < i_ready:
            continue
        e = pd.Timestamp(m.dt[i]) + pd.DateOffset(years=10) - pd.Timedelta(days=1)
        if e > last:
            break
        yield i - 1, int(np.searchsorted(m.dates, e.strftime("%Y-%m-%d"), side="right")) - 1


def era(c):
    y = int(c["start"][:4])
    return "起點1993-99" if y <= 1999 else ("起點2000-09" if y <= 2009 else "起點2010-16")


def f12(open_mode="open", costs=COSTS["base"], tickers=TK, detail=True, fee=.01):
    full, wins, per = {}, {}, {k: {} for k in PER}
    for t in tickers:
        m = Mkt(t, open_mode, fee); on = sig(m.A["raw_close"], 200, .02); r, h, tr = m.rule(on, costs)
        i0 = 199
        full[t] = m.cell(r, h, tr, i0, m.n - 1, costs)
        wins[t] = [m.cell(r, h, tr, a, b, costs) for a, b in windows(m, i0)]
        for k, (s0, s1) in PER.items():
            a, b = seg(m.dates, s0, s1)
            if m.dates[0] <= s0 and a >= i0:
                per[k][t] = m.cell(r, h, tr, a, b, costs)
    W = [c for v in wins.values() for c in v]
    out = {"full": {"tally": tally(list(full.values()))}, "windows": {"all": tally(W)}, "periods": {k: {"tally": tally(list(v.values())), "missing": [t for t in tickers if t not in v]} for k, v in per.items()}}
    out["windows"]["by_era"] = {e: tally([c for c in W if era(c) == e]) for e in ["起點1993-99", "起點2000-09", "起點2010-16"]}
    out["windows"]["by_ticker"] = {t: {"n": len(v), **{k: round(np.mean([c["fails"][k] for c in v]), 4) for k in FKEYS}, "F3_rel": round(np.mean([c["F3_rel"] for c in v]), 4),
                                       "worst_vs_hold": slim(min(v, key=lambda c: c["rule"]["cagr"] - c["hold"]["cagr"]))} for t, v in wins.items() if v}
    grp = {"寬基指數/ETF": ["SPY", "DIA", "MDY", "IWM", "^GSPC", "^RUT"], "科技/那斯達克": ["QQQ", "SMH", "SOXX", "XLK", "^IXIC", "^NDX"], "其他類股": [x for x in SECT if x != "XLK"]}
    out["windows"]["by_group"] = {g: tally([c for t in ts if t in wins for c in wins[t]]) for g, ts in grp.items()}
    # 每檔一票：先算每檔失效比例再平均（避免窗多的檔佔太多）
    out["windows"]["ticker_equal_mean"] = {k: round(float(np.mean([v[k] for v in out["windows"]["by_ticker"].values()])), 4) for k in FKEYS}
    if W:
        out["windows"]["worst_vs_hold"] = {"ticker": min(((t, c) for t, v in wins.items() for c in v), key=lambda x: x[1]["rule"]["cagr"] - x[1]["hold"]["cagr"])[0],
                                           **slim(min(W, key=lambda c: c["rule"]["cagr"] - c["hold"]["cagr"]))}
    if detail:
        out["full"]["by_ticker"] = {t: slim(c) for t, c in full.items()}
        for k in PER:
            out["periods"][k]["by_ticker"] = {t: slim(c) for t, c in per[k].items()}
    return out


def f3_grid():
    """每檔 × 66 格：全期（第 300 個交易日起）和四個登記期間。另外記 (200,2%) 的百分位。"""
    cells = {"全期": {}, **{k: {} for k in PER}}
    for t in TK:
        m = Mkt(t)
        for n in NS:
            for b in BANDS:
                r, h, tr = m.rule(sig(m.A["raw_close"], n, b))
                cells["全期"][(t, n, b)] = m.cell(r, h, tr, 299, m.n - 1)
                for k, (s0, s1) in PER.items():
                    a, e = seg(m.dates, s0, s1)
                    if m.dates[0] <= s0 and a >= n - 1:
                        cells[k][(t, n, b)] = m.cell(r, h, tr, a, e)
    near = lambda n, b: n in (175, 200, 225) and b in (.01, .02, .03)  # noqa: E731
    out = {}
    for p, c in cells.items():
        o = {"all": tally(list(c.values())), "near9": tally([v for (t, n, b), v in c.items() if near(n, b)]), "by_ticker": {}}
        for t in TK:
            mine = {(n, b): v for (tt, n, b), v in c.items() if tt == t}
            if (200, .02) not in mine:
                continue
            pct = {}
            for k in ("cagr", "sharpe", "mdd"):
                x = np.array([v["rule"][k] for v in mine.values()]); z = mine[(200, .02)]["rule"][k]
                pct[k] = round(float(((x < z).sum() + .5 * (x == z).sum()) / len(x) * 100), 1)
            x = np.array([v["rule"]["cagr"] for v in mine.values()])
            wk = min(mine, key=lambda q: mine[q]["rule"]["cagr"] - mine[q]["hold"]["cagr"])
            bk = max(mine, key=lambda q: mine[q]["rule"]["cagr"])
            o["by_ticker"][t] = {"cells": len(mine), "R0_pct": pct, "fails": {k: round(np.mean([v["fails"][k] for v in mine.values()]), 4) for k in FKEYS},
                                 "cagr_min_med_max": [round(float(q), 4) for q in (x.min(), np.median(x), x.max())], "R0_cagr": round(mine[(200, .02)]["rule"]["cagr"], 4),
                                 "hold_cagr": round(mine[(200, .02)]["hold"]["cagr"], 4), "worst_cell": [*wk, slim(mine[wk])["rule"]], "best_cell_nb": list(bk)}
        P = [v["R0_pct"] for v in o["by_ticker"].values()]
        o["R0_pct_summary"] = {k: {"median": float(np.median([q[k] for q in P])), "min": min(q[k] for q in P), "max": max(q[k] for q in P)} for k in ("cagr", "sharpe", "mdd")}
        o["by_n"] = {n: {k: round(np.mean([v["fails"][k] for (t, nn, b), v in c.items() if nn == n]), 3) for k in FKEYS} for n in NS}
        o["by_band"] = {str(b): {k: round(np.mean([v["fails"][k] for (t, nn, bb), v in c.items() if bb == b]), 3) for k in FKEYS} for b in BANDS}
        wt = min(c, key=lambda q: c[q]["rule"]["cagr"] - c[q]["hold"]["cagr"])
        o["worst_cell"] = [*wt, slim(c[wt])]
        out[p] = o
    return out


def crises():
    """兩次大跌：每條線自己的高點到低點、多久回到高點。"""
    out = {}
    for t in TK:
        m = Mkt(t); on = sig(m.A["raw_close"], 200, .02); r, h, tr = m.rule(on); o = {}
        for nm, lo, a, b in [("2000-02", "1999-10-01", "2000-01-01", "2003-06-30"), ("2007-09", "2007-01-01", "2007-07-01", "2009-06-30")]:
            i0 = max(199, int(np.searchsorted(m.dates, lo))); ia, ib = int(np.searchsorted(m.dates, a)), int(np.searchsorted(m.dates, b))
            if m.dates[199] > a:
                continue
            e = {}
            for k, x in (("rule", r), ("hold", m.r1), ("lev2", m.r2)):
                eq = np.cumprod(1 + np.where(np.arange(m.n) <= i0, 0, x))
                pk = np.maximum.accumulate(eq[i0:ib + 1]); dd = eq[i0:ib + 1] / pk - 1
                j = int(np.argmin(dd)); p = i0 + int(np.argmax(eq[i0:i0 + j + 1])); tr_ = i0 + j
                rec = np.flatnonzero(eq[tr_:] >= eq[p])
                e[k] = {"depth": round(float(dd[j]), 4), "peak": m.dates[p], "trough": m.dates[tr_],
                        "recovered": m.dates[tr_ + rec[0]] if len(rec) else None, "years_peak_to_recover": round(m.yrs(p, tr_ + rec[0]), 2) if len(rec) else None}
            hs = h[ia:ib + 1]
            e["rule_share_2x_from_hold_peak_to_trough"] = round(float((h[int(np.searchsorted(m.dates, e["hold"]["peak"])) + 1:int(np.searchsorted(m.dates, e["hold"]["trough"])) + 1] == 1).mean()), 3)
            e["trades"] = int(tr[ia:ib + 1].sum()); o[nm] = e
        out[t] = o
    return out


def f4():
    """R3：站上均線拿 1 倍、否則現金。QQQ、SPY × n{100,150,200,250} × 緩衝{0,1,2,3%} × 晚 0–5 天。"""
    out = {}
    P = {"全期": None, **PER}
    allc = {"cash0": {k: [] for k in P}, "tbill": {k: [] for k in P}}; key = {}
    for t in ("QQQ", "SPY"):
        m = Mkt(t); key[t] = {}
        for n in (100, 150, 200, 250):
            for b in (0, .01, .02, .03):
                on = sig(m.A["raw_close"], n, b)
                for dl in range(6):
                    r, h, tr = m.rule(on, delay=dl, to_cash=True)
                    for p, v in P.items():
                        a, e = (254, m.n - 1) if v is None else seg(m.dates, *v)  # 250 日線＋最多晚 5 天
                        if a < n - 1 + dl:
                            continue
                        for cn, rf in (("cash0", False), ("tbill", True)):
                            c = m.cell(r, h, tr, a, e, to_cash=True, rf_cash=rf); c["id"] = (t, n, b, dl); allc[cn][p].append(c)
        # 主角兩格：登記的無緩衝、網站實際的 1%；含 10 年窗和成本敏感度
        for nm, b in (("R3登記_緩衝0", 0), ("網站實際_緩衝1%", .01)):
            key[t][nm] = {}
            for cn, cs in COSTS.items():
                r, h, tr = m.rule(sig(m.A["raw_close"], 200, b), cs, to_cash=True)
                for rf in (False, True):
                    full = m.cell(r, h, tr, 199, m.n - 1, cs, True, rf)
                    w = [m.cell(r, h, tr, a, e, cs, True, rf) for a, e in windows(m, 199)]
                    pr = {}
                    for p, v in PER.items():
                        a, e = seg(m.dates, *v)
                        if a >= 199:
                            pr[p] = slim(m.cell(r, h, tr, a, e, cs, True, rf))
                    key[t][nm][f"{cn}|{'tbill' if rf else 'cash0'}"] = {"full": slim(full), "windows": tally(w), "windows_by_era": {e: tally([c for c in w if era(c) == e]) for e in ["起點1993-99", "起點2000-09", "起點2010-16"]}, "periods": pr}
    for cn in allc:
        out[cn] = {}
        for p, c in allc[cn].items():
            o = {"all": tally(c), "QQQ": tally([x for x in c if x["id"][0] == "QQQ"]), "SPY": tally([x for x in c if x["id"][0] == "SPY"])}
            for t in ("QQQ", "SPY"):
                mine = [x for x in c if x["id"][0] == t]
                for nm, b in (("R3登記_緩衝0", 0), ("網站實際_緩衝1%", .01)):
                    z = [x for x in mine if x["id"] == (t, 200, b, 0)]
                    if z:
                        o[f"{t}_{nm}_pct"] = {k: round(float(np.mean([x["rule"][k] < z[0]["rule"][k] for x in mine]) * 100 + 50 * np.mean([x["rule"][k] == z[0]["rule"][k] for x in mine])), 1) for k in ("cagr", "sharpe", "mdd")}
            wc = min(c, key=lambda x: x["rule"]["cagr"] - x["hold"]["cagr"]); o["worst"] = slim(wc)
            o["by_delay"] = {d: {**{k: round(np.mean([x["fails"][k] for x in c if x["id"][3] == d]), 3) for k in FKEYS}, "cagr_vs_hold_med": round(float(np.median([x["rule"]["cagr"] - x["hold"]["cagr"] for x in c if x["id"][3] == d])), 4)} for d in range(6)}
            out[cn][p] = o
    out["key"] = key
    return out


def eff_markets():
    """有效獨立市場數 = (Σλ)²/Σλ²（相關係數矩陣特徵值）。報酬本身、以及「規則−1倍」「規則−同曝險」的超額。"""
    R, X, Y = {}, {}, {}
    for t in TK:
        m = Mkt(t); r, h, _ = m.rule(sig(m.A["raw_close"], 200, .02))
        w = float((h[200:] == 1).mean()); mx = np.zeros(m.n); mx[200:] = mix(w, m.r2[200:], m.r1[200:], m.mon[200:], sum(COSTS["base"]))
        mk = lambda v: pd.Series(np.where(np.arange(m.n) < 200, np.nan, v), index=m.dates)  # noqa: E731
        R[t], X[t], Y[t] = mk(np.log1p(m.r1)), mk(np.log1p(r) - np.log1p(m.r1)), mk(np.log1p(r) - np.log1p(mx))
    out = {}
    for nm, D in (("1倍報酬", R), ("規則−1倍", X), ("規則−同曝險", Y)):
        D = pd.DataFrame(D); d = D.dropna()
        for f, g in (("日", d), ("月", d.groupby(d.index.str[:7]).sum())):
            C = g.corr().to_numpy(); l = np.linalg.eigvalsh(C)
            out[f"{nm}|{f}"] = {"from": d.index[0], "n_eff": round(float(l.sum() ** 2 / (l ** 2).sum()), 2), "top_eig_share": round(float(l[-1] / l.sum()), 3), "mean_corr": round(float((C.sum() - len(C)) / (len(C) * (len(C) - 1))), 3)}
        mo = D.groupby(D.index.str[:7]).sum(min_count=10)
        if nm != "1倍報酬":
            tstat = lambda x: float(x.mean() / x.std() * np.sqrt(len(x)))  # noqa: E731
            pool = mo.mean(axis=1).dropna()
            out[nm + "|月超額t值(登記外)"] = {"每檔": {t: round(tstat(mo[t].dropna()), 2) for t in TK}, "20檔平均": round(tstat(pool), 2), "20檔平均年化log": round(float(pool.mean() * 12), 4),
                                       "去掉2000-02與2007-09": round(tstat(pool[[not ("2000-03" <= x <= "2002-10" or "2007-10" <= x <= "2009-03") for x in pool.index]]), 2),
                                       "分段": {a + "~" + b: [round(tstat(pool[a:b]), 2), round(float(pool[a:b].mean() * 12), 4)] for a, b in (("1993-01", "1999-12"), ("2000-01", "2009-12"), ("2010-01", "2019-12"), ("2020-01", "2026-12"))}}
    return out


def shifts(step=10):
    """登記外：訊號整段循環平移（同天數、同段數），R0 的年化在平移分布的百分位。"""
    out = {}
    for t in TK:
        m = Mkt(t); s0 = sig(m.A["raw_close"], 200, .02)[199:]; L = len(s0); o = {}
        for nm, cash in (("R0", False), ("R3_緩衝0", True)):
            if cash and t not in ("QQQ", "SPY"):
                continue
            z = s0 if not cash else sig(m.A["raw_close"], 200, 0)[199:]
            A, B = (m.A, None) if cash else (m.L, m.A); A = A.iloc[199:]; B = None if B is None else B.iloc[199:]
            v = []
            for k in range(0, L, step):
                x = S.switch_curve(np.roll(z, k), A, B)["ret"].to_numpy()[1:]; q = met(x, m.yrs(199, m.n - 1)); v.append((q["cagr"], q["sharpe"], q["mdd"]))
            v = np.array(v); o[nm] = {"shifts": len(v) - 1, **{k: round(float((v[1:, i] < v[0, i]).mean() * 100), 1) for i, k in enumerate(("cagr", "sharpe", "mdd"))}, "median_shift_cagr": round(float(np.median(v[1:, 0])), 4), "median_shift_mdd": round(float(np.median(v[1:, 2])), 4)}
        out[t] = o
    return out


def real_product():
    """登記外：R0 改用真的 SSO／QLD（2006-06 起），對照 1 倍和同曝險。"""
    out = {}
    for real, base in (("SSO", "SPY"), ("QLD", "QQQ")):
        m = Mkt(base); on = sig(m.A["raw_close"], 200, .02); L = S.us_asset(real); i = int(np.searchsorted(m.dates, str(L.index[0])))
        A, B = L, m.A.iloc[i:]; d = S.switch_curve(on[i:], A, B); r, h, tr = (d[k].to_numpy() for k in ("ret", "held", "trade"))
        m.r2 = np.r_[np.zeros(i), L["close"].pct_change().fillna(0).to_numpy()]
        z = lambda x, v: np.r_[np.full(i, v), x]  # noqa: E731
        out[real] = slim(m.cell(z(r, 0.), z(h, -1), z(tr, False), i + 1, m.n - 1))
    return out


def family_total():
    """各登記區塊的失效格子加總（重疊窗、相關市場都照算格子，不是獨立樣本）。看到各區塊結果後才加的加總。"""
    d = json.loads(OUT.read_text()); R, G, F = d["R0"], d["grid"], d["F4"]
    blk = {"F1/F2_R0": [R["full"]["tally"], R["windows"]["all"]] + [v["tally"] for v in R["periods"].values()], "F3_66格": [v["all"] for v in G.values()], "F4_R3格點_現金0": [v["all"] for v in F["cash0"].values()]}
    blk["R0加66格合計"] = blk["F1/F2_R0"] + blk["F3_66格"]
    out = {}
    for k, v in blk.items():
        n = sum(x["n"] for x in v); out[k] = {"n": n, **{q: [sum(x[q][0] for x in v), round(sum(x[q][0] for x in v) / n, 4), S.grade(sum(x[q][0] for x in v) / n)] for q in FKEYS}}
    return out


def checks():
    """快版跟共用程式對帳、重現台股 R0。"""
    a = S.tw_assets(); on = S.on_signal(S.LIVE, a["TAIEX"]["close"]); c = S.switch_curve(on, a["00631L"], a["0050"]); q = S.metrics(c["ret"])
    o = {"TW_R0": {"cagr": round(q["cagr"], 4), "mdd": round(q["mdd"], 4), "trades": int(c["trade"].sum())}}
    m = Mkt("SPY"); r, h, tr = m.rule(sig(m.A["raw_close"], 200, .02)); y = m.yrs(199, m.n - 1)
    z = S.metrics(pd.Series(r, index=m.dates).iloc[199:]); f = met(r[200:], y)
    o["met_max_diff"] = max(abs(z[k] - f[k]) for k in ("cagr", "mdd", "sharpe", "vol"))
    x = S.mix_curve(.6, m.L.iloc[199:], m.A.iloc[199:]).to_numpy()[1:]; g = mix(.6, m.r2[200:], m.r1[200:], m.mon[200:], sum(COSTS["base"]))
    o["mix_max_daily_diff"] = float(np.abs(x - g).max())
    return o


if __name__ == "__main__":
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    jobs = {"checks": checks, "validate": validate, "open_quality": open_quality, "R0": f12, "crises": crises, "F4": f4, "eff_markets": eff_markets,
            "R0_next_close": lambda: f12("close", detail=False), "R0_low_cost": lambda: f12(costs=COSTS["low_0.05%"], detail=False), "R0_fee1.7%": lambda: f12(fee=.017, detail=False), "grid": f3_grid, "shifts_登記外": shifts, "real_product_登記外": real_product, "family_total": family_total}
    for k in sys.argv[1:] or jobs:
        t0 = time.time(); old[k] = jobs[k](); print(k, round(time.time() - t0, 1), "s", flush=True)
        OUT.write_text(json.dumps(old, ensure_ascii=False, indent=1, default=str))
