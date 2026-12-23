"""風控部：風控規則疊加層回測（規格見 SPEC.md，先寫規格後跑）。
用法：python -I research_desk/risk/local_risk.py <repo_root> <etf.csv.gz> <rates.csv.gz> <out.json>
"""
from __future__ import annotations
import json, math, sys
import numpy as np
import pandas as pd

REPO, ETF, RATES, OUT = sys.argv[1:5]
sys.path.insert(0, f"{REPO}/research_traders")
import engine as E  # noqa: E402

OOS = pd.Timestamp(E.OOS)
LAM = 0.94
Z95 = 1.645
BAND = 0.10


# ---------------- 資料 ----------------
def build_market(market, end=None):
    """回傳 dict：idx、assets{名:DataFrame(open,high,low,close)}、rf(日)、vix、corr、bases{名:(權重DataFrame, k)}。
    end：截斷測試用，只留 ≤end 的資料。"""
    us, rf = E.load_us(ETF, RATES)
    if end is not None:
        us = {k: v[v.index <= end] for k, v in us.items()}
        rf = rf[rf.index <= end]
    vix_us = us["^VIX"].close.dropna()
    cr = pd.concat([us["SPY"].close.pct_change(), us["TLT"].close.pct_change()], axis=1).dropna()
    corr = {w: cr.iloc[:, 0].rolling(w).corr(cr.iloc[:, 1]).dropna() for w in (60, 120)}
    if market == "US":
        q = us["QQQ"]
        idx = q.index
        A = {"QQQ": q}
        for name, k in (("QLD", 2), ("TQQQ", 3)):
            s = E.synth_lev(q, k, us[name], rf)
            # 合成期沒有高低價：ATR 用 QQQ 的 ATR% × k
            A[name] = pd.DataFrame({"open": s.open, "high": np.nan, "low": np.nan, "close": s.close})
        rfd = (rf.reindex(idx).ffill().fillna(0) / 100 / 252)
        ma = E.sma(q.close, 200)
        on = (q.close > ma).astype(float)
        one = pd.Series(1.0, index=idx)
        bases = {
            "d_QQQ": (pd.DataFrame({"QQQ": one}), 1),
            "e_QQQ_200MA": (pd.DataFrame({"QQQ": on}), 1),
            "f1_QLD": (pd.DataFrame({"QLD": one}), 2),
            "f2_TQQQ": (pd.DataFrame({"TQQQ": one}), 3),
        }
        start = pd.Timestamp("2001-01-01")
        lag = False
        buy = sell = E.US_SIDE
    else:
        tw = E.load_tw(REPO)
        if end is not None:
            tw = {k: v[v.index <= end] for k, v in tw.items()}
        idx = tw["0050"].index.intersection(tw["00631L"].index).intersection(tw["TAIEX"].index)
        A = {"0050": tw["0050"].reindex(idx), "00631L": tw["00631L"].reindex(idx)}
        tx = tw["TAIEX"].close.reindex(idx)
        m = E.sma(tx, 200)
        up = E.latch(tx > m * 1.02, tx < m * 0.98).astype(float)
        one = pd.Series(1.0, index=idx)
        zero = pd.Series(0.0, index=idx)
        bases = {
            "a_0050": (pd.DataFrame({"0050": one, "00631L": zero}), 1),
            "b_00631L": (pd.DataFrame({"0050": zero, "00631L": one}), 2),
            "c_site_TW": (pd.DataFrame({"0050": 1 - up, "00631L": up}), 2),
        }
        rfd = pd.Series(0.0, index=idx)
        start = pd.Timestamp("2016-01-01")
        lag = True
        buy, sell = E.TW_BUY, E.TW_SELL

    def align(s):
        """對齊到 idx：美股當日值（同市場）或嚴格早於當日的值（台股）。"""
        pos = s.index.searchsorted(idx, side="left" if lag else "right") - 1
        v = np.where(pos >= 0, s.values[np.clip(pos, 0, None)], np.nan)
        return v

    names = list(A)
    n = len(idx)
    O = np.column_stack([A[a].open.values for a in names]).astype(float)
    C = np.column_stack([A[a].close.values for a in names]).astype(float)
    feat = {}
    for j, a in enumerate(names):
        c = pd.Series(C[:, j], index=idx)
        r = c.pct_change().fillna(0.0)
        var = np.zeros(n)
        v = float((r.iloc[1:21] ** 2).mean()) if n > 21 else 0.0  # 種子：前 20 天（都在起算日之前很久）
        rv = r.values
        for t in range(n):
            if t >= 21:
                v = LAM * v + (1 - LAM) * rv[t] ** 2
            var[t] = v
        sig = pd.Series(np.sqrt(var), index=idx)
        sig[:21] = np.nan
        f = {"sig": sig.values}
        for q_ in (0.25, 0.5, 0.75):
            f[f"sigq{q_}"] = sig.expanding(min_periods=200).quantile(q_).values
        if market == "US" and a != "QQQ":
            kk = 2 if a == "QLD" else 3
            qq = A["QQQ"]
            atrp = (E.atr(qq, 20) / qq.close).values * kk
            f["atr"] = atrp * c.values
        else:
            f["atr"] = E.atr(A[a], 20).values
        f["hi20prev"] = c.shift(1).rolling(20).max().values
        r10 = c / c.shift(10) - 1
        f["worst10"] = r10.rolling(750, min_periods=250).min().values
        f["mu252"] = (r - rfd).rolling(252).mean().values
        feat[j] = f
    M = {"market": market, "idx": idx, "names": names, "O": O, "C": C, "rf": rfd.values, "feat": feat,
         "vix": align(vix_us), "corr60": align(corr[60]), "corr120": align(corr[120]),
         "bases": {b: (w.reindex(columns=names).fillna(0.0).values, k) for b, (w, k) in bases.items()},
         "start": start, "buy": buy, "sell": sell,
         "ym": (idx.year * 100 + idx.month).values, "yr": idx.year.values}
    return M


# ---------------- 疊加層 ----------------
class Overlay:
    """step(t, j, st) → m∈[0,1]。t＝今天收盤的列號；j＝基礎部位持有標的欄號（空手為 None）；
    st：nav（到 t 為止的組合淨值陣列）、ret（組合日報酬）、M（市場資料）、k、t0（起算列）。"""
    def reset(self):
        pass
    def idle(self, t, st):
        """基礎部位空手的那天也會被呼叫，讓有狀態的規則更新。"""
        pass


class NoOverlay(Overlay):
    def step(self, t, j, st):
        return 1.0


class VaRBudget(Overlay):
    def __init__(self, budget):
        self.b = budget
    def step(self, t, j, st):
        s = st["M"]["feat"][j]["sig"][t]
        return 1.0 if not (s > 0) else min(1.0, self.b / (Z95 * s))


class RelVol(Overlay):
    def __init__(self, q):
        self.q = q
    def step(self, t, j, st):
        f = st["M"]["feat"][j]
        s, tg = f["sig"][t], f[f"sigq{self.q}"][t]
        return 1.0 if not (s > 0 and tg > 0) else min(1.0, tg / s)


class DDControl(Overlay):
    def __init__(self, a, b, floor=0.25, win=252):
        self.a, self.b, self.floor, self.win = a, b, floor, win
    def step(self, t, j, st):
        k = st["k"]
        lo = max(st["t0"], t - self.win + 1)
        dd = st["nav"][t] / st["nav"][lo:t + 1].max() - 1
        a, b = -self.a * k, -self.b * k
        if dd >= a:
            return 1.0
        if dd <= b:
            return self.floor
        return 1.0 - (1 - self.floor) * (a - dd) / (a - b)


class CPPI(Overlay):
    def __init__(self, loss, tipp=False, anchor=12):
        self.loss, self.tipp, self.anchor = loss, tipp, anchor   # anchor：每年哪個月的月底重設（主規格＝12 月）
    def reset(self):
        self.ref = None
    def step(self, t, j, st):
        nav = st["nav"][t]
        L = min(0.95, self.loss * st["k"])
        if self.ref is None:
            self.ref = nav
        if self.tipp:
            self.ref = max(self.ref, nav)
        else:
            ym = st["M"]["ym"]
            if t + 1 < len(ym) and ym[t + 1] != ym[t] and ym[t] % 100 == self.anchor:  # 該月最後一個交易日收盤重設（日曆已知，不是前視）
                self.ref = nav
        F = self.ref * (1 - L)
        return float(np.clip((nav - F) / nav / L, 0.0, 1.0))
    def idle(self, t, st):
        self.step(t, None, st)


class DailyLoss(Overlay):
    def __init__(self, x):
        self.x = x
    def step(self, t, j, st):
        return 0.0 if st["ret"][t] <= -self.x * st["k"] else 1.0


class MonthlyStop(Overlay):
    def __init__(self, x):
        self.x = x
    def reset(self):
        self.stopped_ym = None
    def step(self, t, j, st):
        ym = st["M"]["ym"]
        last = (t + 1 < len(ym) and ym[t + 1] != ym[t])  # 月底收盤：下個交易日是新月份
        if last:
            self.stopped_ym = None
            return 1.0
        if self.stopped_ym == ym[t]:
            return 0.0
        # 月初至今：上月最後一個收盤的淨值
        s = t
        while s > st["t0"] and ym[s] == ym[t]:
            s -= 1
        mtd = st["nav"][t] / st["nav"][s] - 1
        if mtd <= -self.x * st["k"]:
            self.stopped_ym = ym[t]
            return 0.0
        return 1.0


class ATRStop(Overlay):
    def __init__(self, mult):
        self.mult = mult
    def reset(self):
        self.j, self.inpos, self.peak = None, True, None
    def step(self, t, j, st):
        c = st["M"]["C"][t, j]
        f = st["M"]["feat"][j]
        if j != self.j:
            self.j, self.inpos, self.peak = j, True, c
            return 1.0
        if self.inpos:
            self.peak = max(self.peak, c)
            if f["atr"][t] > 0 and c < self.peak - self.mult * f["atr"][t]:
                self.inpos = False
                return 0.0
            return 1.0
        if c > f["hi20prev"][t]:
            self.inpos, self.peak = True, c
            return 1.0
        return 0.0
    def idle(self, t, st):
        self.j = None   # 基礎部位出場：下次進場算新部位


class VIXCap(Overlay):
    def __init__(self, th):
        self.th = th
    def step(self, t, j, st):
        v = st["M"]["vix"][t]
        if not (v > 0):
            return 1.0
        a, b, c = self.th
        return 1.0 if v < a else 0.75 if v < b else 0.5 if v < c else 0.25


class StressCap(Overlay):
    def __init__(self, budget):
        self.b = budget
    def step(self, t, j, st):
        w = st["M"]["feat"][j]["worst10"][t]
        return 1.0 if not (w < 0) else min(1.0, self.b / abs(w))


class CorrCap(Overlay):
    def __init__(self, win, th):
        self.win, self.th = win, th
    def step(self, t, j, st):
        c = st["M"][f"corr{self.win}"][t]
        return 0.5 if c > self.th else 1.0


class Kelly(Overlay):
    def __init__(self, frac):
        self.f = frac
    def step(self, t, j, st):
        f = st["M"]["feat"][j]
        mu, s = f["mu252"][t], f["sig"][t]
        if not (s > 0) or np.isnan(mu):
            return 1.0
        return float(np.clip(self.f * mu / s ** 2, 0.0, 1.0))


class Combo(Overlay):
    def __init__(self, parts):
        self.parts = parts
    def reset(self):
        for p in self.parts:
            p.reset()
    def step(self, t, j, st):
        return min(p.step(t, j, st) for p in self.parts)
    def idle(self, t, st):
        for p in self.parts:
            p.idle(t, st)


def menu():
    """{規則: {格子名: (Overlay, 是否主參數)}}"""
    return {
        "R01_VaR預算": {"2.5%": (VaRBudget(0.025), True), "1.5%": (VaRBudget(0.015), False), "3.5%": (VaRBudget(0.035), False)},
        "R02_相對波動目標": {"中位數": (RelVol(0.5), True), "25分位": (RelVol(0.25), False), "75分位": (RelVol(0.75), False)},
        "R03_回撤控制": {"-10k/-25k": (DDControl(0.10, 0.25), True), "-5k/-15k": (DDControl(0.05, 0.15), False), "-15k/-30k": (DDControl(0.15, 0.30), False)},
        "R04_CPPI年度重設": {"20%k": (CPPI(0.20), True), "15%k": (CPPI(0.15), False), "25%k": (CPPI(0.25), False)},
        "R05_TIPP不重設": {"20%k": (CPPI(0.20, True), True), "15%k": (CPPI(0.15, True), False), "25%k": (CPPI(0.25, True), False)},
        "R06_單日虧損上限": {"-3%k": (DailyLoss(0.03), True), "-2%k": (DailyLoss(0.02), False), "-4%k": (DailyLoss(0.04), False)},
        "R07_月停損": {"-8%k": (MonthlyStop(0.08), True), "-6%k": (MonthlyStop(0.06), False), "-10%k": (MonthlyStop(0.10), False)},
        "R08_ATR停損": {"3xATR": (ATRStop(3), True), "2xATR": (ATRStop(2), False), "4xATR": (ATRStop(4), False)},
        "R09_VIX分級上限": {"20/30/40": (VIXCap((20, 30, 40)), True), "15/25/35": (VIXCap((15, 25, 35)), False), "25/35/45": (VIXCap((25, 35, 45)), False)},
        "R10_壓力損失上限": {"15%": (StressCap(0.15), True), "10%": (StressCap(0.10), False), "20%": (StressCap(0.20), False)},
        "R11_股債相關上限": {"60日>0": (CorrCap(60, 0.0), True), "60日>0.2": (CorrCap(60, 0.2), False), "120日>0": (CorrCap(120, 0.0), False)},
        "R12_Kelly上限": {"0.5K": (Kelly(0.5), True), "0.25K": (Kelly(0.25), False), "1.0K": (Kelly(1.0), False)},
        "R13_組合包": {"R01+R03+R07": (Combo([VaRBudget(0.025), DDControl(0.10, 0.25), MonthlyStop(0.08)]), True)},
    }


# ---------------- 模擬 ----------------
def simulate(M, base, ov, costmult=1.0, band=BAND):
    B, k = M["bases"][base]
    O, C, rf, idx = M["O"], M["C"], M["rf"], M["idx"]
    n, na = C.shape
    t0 = int(idx.searchsorted(M["start"])) - 1   # 起算日前一天收盤做第一次決定
    buy, sell = M["buy"] * costmult, M["sell"] * costmult
    nav = np.ones(n); ret = np.zeros(n); mser = np.full(n, np.nan)
    expo = np.zeros(n); var_pred = np.full(n, np.nan); traded = np.zeros(n, bool); turn = np.zeros(n)
    val = np.zeros(na); cash = 1.0
    st = {"nav": nav, "ret": ret, "M": M, "k": k, "t0": t0}
    ov.reset()
    tgt_prev = None; prevB = None
    for t in range(t0, n):
        if t > t0:
            prev_tot = val.sum() + cash
            g = O[t] / C[t - 1]
            val = val * np.where(np.isfinite(g), g, 1.0)
            tot = val.sum() + cash
            cur = val / tot
            tgt = tgt_prev
            d = tgt - cur
            switch = prevB is not None and not np.array_equal(B[t - 1] > 0, prevB > 0)
            de = abs(tgt.sum() - cur.sum())
            edge = (tgt.sum() <= 1e-9 or mser[t - 1] >= 1 - 1e-9) and de >= 0.02
            if switch or de >= band or edge:
                tv_b = np.clip(d, 0, None).sum() * tot
                tv_s = np.clip(-d, 0, None).sum() * tot
                cost = tv_b * buy + tv_s * sell
                val = tgt * tot
                cash = tot - val.sum() - cost
                traded[t] = (tv_b + tv_s) / tot > 0.02
                turn[t] = (tv_b + tv_s) / tot
            prevB = B[t - 1]
            tot_open = val.sum() + cash
            w_open = val / tot_open
            expo[t] = w_open.sum()
            sig_prev = np.array([M["feat"][j]["sig"][t - 1] for j in range(na)])
            if expo[t] > 1e-9:
                var_pred[t] = Z95 * float(np.nansum(w_open * sig_prev))
            g = C[t] / O[t]
            val = val * np.where(np.isfinite(g), g, 1.0)
            cash = cash * (1 + rf[t])
            tot = val.sum() + cash
            ret[t] = tot / prev_tot - 1
            nav[t] = nav[t - 1] * (1 + ret[t])
        b = B[t]
        if b.sum() > 0:
            j = int(np.argmax(b))
            m = float(ov.step(t, j, st))
        else:
            m = 1.0   # 基礎部位空手：規則不適用（但仍讓有狀態的規則更新）
            ov.idle(t, st)
        mser[t] = m
        tgt_prev = m * b
    sl = slice(t0 + 1, n)
    return {"idx": idx[sl], "ret": ret[sl], "m": mser[t0:n - 1], "base_on": (B[t0:n - 1].sum(axis=1) > 0),
            "expo": expo[sl], "var_pred": var_pred[sl], "traded": traded[sl], "turn": turn[sl], "m_full": mser, "t0": t0}


def pstats(r):
    r = np.asarray(r)
    if len(r) < 60:
        return None
    eq = np.cumprod(1 + r)
    yrs = len(r) / 252
    cagr = eq[-1] ** (1 / yrs) - 1
    mdd = (eq / np.maximum.accumulate(eq) - 1).min()
    vol = r.std(ddof=1) * math.sqrt(252)
    sh = r.mean() * 252 / vol if vol > 0 else 0.0
    cal = cagr / abs(mdd) if mdd < 0 else 0.0
    return {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 1), "sharpe": round(sh, 3), "calmar": round(cal, 3)}


def kupiec(x, n, p=0.05):
    if n == 0:
        return None
    ph = x / n
    def ll(q):
        a = (n - x) * math.log(1 - q) if q < 1 else (0 if n == x else -1e9)
        b = x * math.log(q) if x > 0 else 0.0
        return a + b
    lr = -2 * (ll(p) - ll(ph)) if 0 < ph < 1 else -2 * (ll(p) - 0.0)
    return {"n": int(n), "breaches": int(x), "rate_pct": round(ph * 100, 2), "LR": round(lr, 2),
            "p_value": round(math.erfc(math.sqrt(max(lr, 0) / 2)), 4)}


def report(M, base, ov):
    s = simulate(M, base, ov)
    s2 = simulate(M, base, ov, costmult=2.0)
    idx, r = s["idx"], s["ret"]
    isn = idx < OOS
    rs = pd.Series(r, index=idx)
    mon = (1 + rs).groupby(idx.to_period("M")).prod() - 1
    has = ~np.isnan(s["var_pred"])
    br = int((r[has] < -s["var_pred"][has]).sum())
    m, on = s["m"], s["base_on"]
    lim = (m < 1 - 1e-9) & on
    fires = int((lim[1:] & ~lim[:-1]).sum() + (1 if lim[0] else 0))
    yrs = len(r) / 252
    return {
        "all": pstats(r), "is": pstats(r[isn]), "oos": pstats(r[~isn]),
        "cagr_cost2x": pstats(s2["ret"])["cagr"],
        "trades_per_year": round(float(s["traded"].sum()) / yrs, 1),
        "turnover_per_year": round(float(s["turn"].sum()) / yrs, 2),
        "avg_exposure_pct": round(float(s["expo"].mean()) * 100, 1),
        "var95_1d_expost_pct": round(float(-np.percentile(r, 5)) * 100, 2),
        "var_backtest": kupiec(br, int(has.sum())),
        "worst_month_pct": round(float(mon.min()) * 100, 1), "worst_month": str(mon.idxmin()),
        "fires": fires, "days_limited_pct": round(float(lim.mean()) * 100, 1),
        "min_m": round(float(np.nanmin(m)), 2),
    }, s


def helps(base_res, res):
    ok = True
    why = []
    for p in ("is", "oos"):
        ds = res[p]["sharpe"] - base_res[p]["sharpe"]
        dc = res[p]["calmar"] - base_res[p]["calmar"]
        if not (ds >= 0.03 or dc >= 0.03):
            ok = False
            why.append(f"{p}:dS={ds:+.2f},dCal={dc:+.2f}")
    if res["all"]["cagr"] < 0.8 * base_res["all"]["cagr"]:
        ok = False; why.append("年化少超過20%")
    if res["cagr_cost2x"] < 0.8 * base_res["cagr_cost2x"]:
        ok = False; why.append("成本加倍後年化少超過20%")
    return ok, ";".join(why)


def main():
    out = {"meta": {"date": "2026-12-23", "lambda": LAM, "band": BAND, "oos": E.OOS,
                    "criterion": "IS與OOS各自 Sharpe+0.03 或 Calmar+0.03；全期年化與成本加倍年化不得低於基礎的80%"},
           "bases": {}, "overlays": {}, "engine_check": {}, "asset_var_model": {}, "lookahead": {}}
    MK = {mk: build_market(mk) for mk in ("TW", "US")}
    base_series = {}
    for mk, M in MK.items():
        # 共用引擎對照
        px = {a: pd.DataFrame({"open": M["O"][:, j], "close": M["C"][:, j]}, index=M["idx"]) for j, a in enumerate(M["names"])}
        rfs = pd.Series(M["rf"] * 100 * 252, index=M["idx"]) if mk == "US" else None
        for b, (W, k) in M["bases"].items():
            res, s = report(M, b, NoOverlay())
            out["bases"][b] = dict(res, market=mk, k=k, start=str(s["idx"][0].date()), end=str(s["idx"][-1].date()))
            base_series[b] = s
            w = pd.DataFrame(W, index=M["idx"], columns=M["names"])
            ev, _ = E.evaluate(w, px, M["start"], buy=M["buy"], sell=M["sell"], rf=rfs)
            out["engine_check"][b] = {"engine": ev["all"], "this": {k_: res["all"][k_] for k_ in ("cagr", "mdd", "sharpe")}}
        # 單一標的 EWMA VaR 模型回測（收盤對收盤，預測只用前一天）
        for j, a in enumerate(M["names"]):
            c = M["C"][:, j]; r = c[1:] / c[:-1] - 1; sg = M["feat"][j]["sig"][:-1]
            t0 = int(M["idx"].searchsorted(M["start"])) - 1
            r, sg = r[t0:], sg[t0:]
            out["asset_var_model"][a] = kupiec(int((r < -Z95 * sg).sum()), len(r))
    for rule, cells in menu().items():
        out["overlays"][rule] = {}
        for cell, (_, main_) in cells.items():
            rows = {}
            for mk, M in MK.items():
                for b in M["bases"]:
                    ov = menu()[rule][cell][0]
                    res, s = report(M, b, ov)
                    ok, why = helps(out["bases"][b], res)
                    res["helps"], res["fail_reason"] = ok, why
                    rows[b] = res
            out["overlays"][rule][cell] = {"main": main_, "bases": rows}
    # 彙總判定
    summ = {}
    for rule, cells in out["overlays"].items():
        mainc = [c for c, v in cells.items() if v["main"]][0]
        hb = [b for b, r in cells[mainc]["bases"].items() if r["helps"]]
        robust = [b for b in hb if all(v["bases"][b]["helps"] for v in cells.values())]
        tw = sum(out["bases"][b]["market"] == "TW" for b in hb); us = len(hb) - tw
        summ[rule] = {"main_cell": mainc, "helps_on": hb, "n_helps": len(hb), "tw": tw, "us": us,
                      "overall_helps": len(hb) >= 4 and tw >= 1 and us >= 1, "robust_on": robust}
    out["summary"] = summ
    # 截斷前視測試：砍到 T 重算，T 之前的 m 必須一樣
    for mk, T in (("TW", "2022-06-30"), ("US", "2015-06-30")):
        Mt = build_market(mk, end=pd.Timestamp(T))
        worst = 0.0; cnt = 0
        for rule, cells in menu().items():
            for cell in cells:
                for b in Mt["bases"]:
                    a = simulate(MK[mk], b, menu()[rule][cell][0])
                    c = simulate(Mt, b, menu()[rule][cell][0])
                    L = len(c["m"])
                    dm = float(np.nanmax(np.abs(a["m"][:L] - c["m"][:L])))
                    dr = float(np.abs(a["ret"][:len(c["ret"])] - c["ret"]).max())
                    worst = max(worst, dm, dr); cnt += 1
        out["lookahead"][mk] = {"truncate_at": T, "runs_compared": cnt, "max_abs_diff_m_or_ret": worst}
    # 事後加的敏感度檢查（不在事前規格內，不算進判定）：R04 的重設月份換成 1～12 月
    ph = {}
    for a in range(1, 13):
        row = {}
        for mk, M in MK.items():
            for b in M["bases"]:
                res, _ = report(M, b, CPPI(0.20, anchor=a))
                ok, why = helps(out["bases"][b], res)
                row[b] = {"cagr": res["all"]["cagr"], "mdd": res["all"]["mdd"], "sharpe": res["all"]["sharpe"],
                          "calmar": res["all"]["calmar"], "helps": ok}
        ph[str(a)] = row
    out["posthoc_R04_reset_month"] = ph
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(out["engine_check"], ensure_ascii=False))
    print(json.dumps(out["lookahead"]))
    print(json.dumps(out["summary"], ensure_ascii=False, indent=0))


if __name__ == "__main__":
    main()
