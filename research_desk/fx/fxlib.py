"""外匯／利率台研究共用函式（2026-12-23）。規格見 SPEC.md。

淨值日曆＝台股交易日。每個資產在「台股 i-1 收盤 → 台股 i 收盤」這段分成兩截：
  pre ：成交前（舊權重）；post：成交後（新權重）。
  台股 ETF：pre＝隔夜（i-1 收 → i 開），post＝盤中。
  美國資產：成交在「第一個日期 ≥ 台股 i-1 的美股交易日」開盤（台北 i-1 晚上），
           pre＝上一個美股收盤 → 該美股開盤（含換匯到該日 DEXTAUS），post＝剩下到台股 i 時點的部分。
  美國資產在台股 i 的台幣價值＝（日期 < 台股 i 的最後一個美股收盤）×（日期 < 台股 i 的最後一個 DEXTAUS）。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TW_BUY = 0.001425 * 0.6 + 0.001
TW_SELL = 0.001425 * 0.6 + 0.001 + 0.001
US_SIDE = 0.0010
FX_RETAIL = 0.0010
FX_DESK = 0.0001
FWD = 0.0002
ROLL = 0.0012  # 遠期滾動價差，每年
OOS = "2022-01-01"
START = "2016-01-04"

# 央行重貼現率（近似，手打；生效日為決議次日）
CBC = [("2015-09-25", 1.75), ("2015-12-18", 1.625), ("2016-03-25", 1.50), ("2016-07-01", 1.375),
       ("2020-03-20", 1.125), ("2022-03-18", 1.375), ("2022-06-17", 1.50), ("2022-09-23", 1.625),
       ("2022-12-16", 1.75), ("2023-03-24", 1.875), ("2024-03-22", 2.00)]

US_UNDER = {"QQQ_U": "QQQ", "QQQ_H": "QQQ", "IEF_U": "IEF", "IEF_H": "IEF", "BILL_U": "BILL", "BILL_H": "BILL"}
KEYS = ["CASH", "0050", "00631L", "QQQ_U", "QQQ_H", "IEF_U", "IEF_H", "BILL_U", "BILL_H"]
HEDGED = {"QQQ_H", "IEF_H", "BILL_H"}
UNHEDGED = {"QQQ_U", "IEF_U", "BILL_U"}
USD = HEDGED | UNHEDGED
DUR = {"IEF_U": 7.5, "IEF_H": 7.5, "BILL_U": 0.25, "BILL_H": 0.25}
TO_H = {"QQQ_U": "QQQ_H", "IEF_U": "IEF_H", "BILL_U": "BILL_H"}


def known_before(dates, s):
    """s 中日期嚴格早於 dates 每個元素的最後一筆。"""
    s = s.dropna().sort_index()
    pos = s.index.searchsorted(pd.DatetimeIndex(dates), side="left") - 1
    vals = np.where(pos >= 0, s.values[np.clip(pos, 0, None)], np.nan)
    return pd.Series(vals, index=dates)


def twd_rate(days, mode="main"):
    """台幣短率（%）。main：重貼現率−1.2（下限 0.05）；zero：0；policy：重貼現率。"""
    p = pd.Series({pd.Timestamp(d): v for d, v in CBC}).sort_index()
    pol = known_before(pd.DatetimeIndex(days) + pd.Timedelta(days=1), p).fillna(1.75).values
    if mode == "zero":
        v = np.zeros(len(days))
    elif mode == "policy":
        v = pol
    else:
        v = np.maximum(pol - 1.2, 0.05)
    return pd.Series(v, index=days)


def hyst200(px, band=0.02, n=200):
    m = px.rolling(n).mean()
    st, cur = [], False
    for v, mm in zip(px.values, m.values):
        if np.isnan(mm):
            st.append(False)
            continue
        if not cur and v > mm * (1 + band):
            cur = True
        elif cur and v < mm * (1 - band):
            cur = False
        st.append(cur)
    return pd.Series(st, index=px.index)


class Market:
    """把所有資產切成台股日曆上的 pre/post 兩截報酬。"""

    def __init__(self, tw, us=None, rf=None, fx=None, end=None, twd_mode="main", roll=ROLL, basis=0.0):
        idx = tw["0050"].index.intersection(tw["00631L"].index).intersection(tw["TAIEX"].index)
        idx = idx[idx >= "2015-01-05"]
        if end is not None:
            idx = idx[idx <= end]
        self.idx = idx
        n = len(idx)
        self.pre = pd.DataFrame(0.0, index=idx, columns=KEYS)
        self.post = pd.DataFrame(0.0, index=idx, columns=KEYS)
        for k in ("0050", "00631L"):
            d = tw[k].reindex(idx)
            self.pre[k] = (d.open / d.close.shift(1) - 1).fillna(0.0)
            self.post[k] = (d.close / d.open - 1).fillna(0.0)
        cal = np.r_[0, (idx[1:] - idx[:-1]).days].astype(float)
        self.twd = twd_rate(idx, twd_mode)
        self.pre["CASH"] = self.twd.values / 100 * cal / 365
        self.available = {"CASH", "0050", "00631L"}
        if us is None:
            return
        fx = fx.dropna().sort_index()
        self.fx = fx
        qd = us["QQQ"].index
        rfu = rf.reindex(qd).ffill().bfill()
        gap = np.r_[0, (qd[1:] - qd[:-1]).days].astype(float)
        bill = pd.Series(np.cumprod(1 + rfu.shift(1).fillna(rfu.iloc[0]).values / 100 * gap / 365), index=qd)
        P = {"QQQ": us["QQQ"], "IEF": us["IEF"], "BILL": pd.DataFrame({"open": bill, "close": bill})}
        # 美元利率（決策日已知：日期 < 台股 i）
        self.usd = known_before(idx, rf)
        prev = idx.insert(0, idx[0] - pd.Timedelta(days=5))[:-1]  # 台股 i-1
        for u, px in P.items():
            px = px.dropna()
            ud = px.index
            c, o = px.close.values, px.open.values
            j_prev = ud.searchsorted(prev, side="left") - 1      # 日期 < 台股 i-1 的最後美股日
            j_cur = ud.searchsorted(idx, side="left") - 1        # 日期 < 台股 i
            j1 = ud.searchsorted(prev, side="left")              # 第一個 ≥ 台股 i-1
            has = (j1 < len(ud)) & (j1 <= j_cur) & (j_prev >= 0)
            j1c = np.clip(j1, 0, len(ud) - 1)
            f_prev = known_before(prev, fx).values
            f_cur = known_before(idx, fx).values
            f1 = known_before(ud[j1c] + pd.Timedelta(days=1), fx).values  # 日期 ≤ 成交美股日
            cp = c[np.clip(j_prev, 0, None)]
            cc = c[np.clip(j_cur, 0, None)]
            o1 = o[j1c]
            ok = (j_prev >= 0) & (j_cur >= 0) & ~np.isnan(f_prev)
            # 未避險
            vprev, vcur = cp * f_prev, cc * f_cur
            pre_u = np.where(has, o1 * f1 / vprev - 1, vcur / vprev - 1)
            post_u = np.where(has, vcur / (vprev * (1 + pre_u)) - 1, 0.0)
            # 避險：美元報酬＋(台幣−美元−滾動−基差)
            carry = (self.twd.shift(1).bfill().values - known_before(prev, rf).values - (roll + basis) * 100) / 100 * cal / 365
            pre_h = np.where(has, o1 / cp - 1, cc / cp - 1) + carry
            post_h = np.where(has, cc / o1 - 1, 0.0)
            for k, a, b in ((f"{u}_U", pre_u, post_u), (f"{u}_H", pre_h, post_h)):
                self.pre[k] = np.where(ok, a, 0.0)
                self.post[k] = np.where(ok, b, 0.0)
                self.available.add(k)
        self.pre = self.pre.fillna(0.0)
        self.post = self.post.fillna(0.0)

    @property
    def total(self):
        return (1 + self.pre) * (1 + self.post) - 1


def vec(d):
    w = np.zeros(len(KEYS))
    for k, v in d.items():
        w[KEYS.index(k)] += v
    if w.sum() < 1 - 1e-9:
        w[0] += 1 - w.sum()
    return w


def trade_cost(dv, fx_spot, mult):
    c = 0.0
    for tk in ("0050", "00631L"):
        d = dv[KEYS.index(tk)]
        c += d * TW_BUY if d > 0 else -d * TW_SELL
    for u in ("QQQ", "IEF"):
        c += abs(dv[KEYS.index(f"{u}_U")] + dv[KEYS.index(f"{u}_H")]) * US_SIDE
    c += abs(sum(dv[KEYS.index(k)] for k in USD)) * fx_spot
    c += abs(sum(dv[KEYS.index(k)] for k in HEDGED)) * FWD
    return c * mult


LIM = dict(fx_open=0.5, dur=5.0, var=0.04, var_n=60, mtd=-0.08, tol=0.10)


def apply_limits(w, R, i, cnt, lim):
    """w：目標權重向量；R：資產台幣日報酬矩陣（numpy）；i：決策日位置。回傳調整後權重與觸發旗標。"""
    w = w.copy()
    fired = set()
    # L1 外匯淨部位
    ui = [KEYS.index(k) for k in UNHEDGED]
    s = w[ui].sum()
    if s > lim["fx_open"] + 1e-9:
        f = lim["fx_open"] / s
        for k in UNHEDGED:
            a, b = KEYS.index(k), KEYS.index(TO_H[k])
            w[b] += w[a] * (1 - f)
            w[a] *= f
        fired.add("L1")
    # L2 存續期間
    d = sum(w[KEYS.index(k)] * v for k, v in DUR.items())
    if d > lim["dur"] + 1e-9:
        bil = sum(w[KEYS.index(k)] * DUR[k] for k in ("BILL_U", "BILL_H"))
        bonds = [KEYS.index(k) for k in ("IEF_U", "IEF_H")]
        dur_b = sum(w[j] * 7.5 for j in bonds)
        f = max(lim["dur"] - bil, 0) / dur_b
        for j in bonds:
            w[0] += w[j] * (1 - f)
            w[j] *= f
        fired.add("L2")
    # L3 VaR
    n = lim["var_n"]
    if i >= n:
        h = R[i - n + 1:i + 1] @ w
        var = 1.645 * h.std()
        if var > lim["var"]:
            f = lim["var"] / var
            risky = np.arange(1, len(KEYS))
            w[0] += w[risky].sum() * (1 - f)
            w[risky] *= f
            fired.add("L3")
    return w, fired


def simulate(mk, raw, limited=False, mult=1.0, fx_spot=FX_RETAIL, lim=None, trade_stop=None, start=START):
    """raw：list，長度＝交易日數，第 i 個是 i 日收盤決定的新目標（dict）或 None（不變）。
    月底排定的再平衡也用 dict 表示（即使和前一個一樣）。回傳 dict（日報酬、權重、各種計數）。"""
    lim = lim or LIM
    idx = mk.idx
    PRE, POST = mk.pre[KEYS].values, mk.post[KEYS].values
    R = mk.total[KEYS].values
    N = len(idx)
    v = vec({})
    nav_prev = 1.0
    rets = np.zeros(N)
    W = np.zeros((N, len(KEYS)))
    pending = None
    cur_raw = None
    last_tgt = None
    nav = np.ones(N)
    month_start_nav = 1.0
    stopped = False
    fires = {k: [0, 0] for k in ("L1", "L2", "L3", "L4", "L5")}
    prev_fired = set()
    trades = []
    # L5
    pos_active, entry_nav, blocked = False, None, False
    for i in range(N):
        if i > 0:
            v = v * (1 + PRE[i])
            if pending is not None:
                tot = v.sum()
                tgt = pending * tot
                dv = (tgt - v) / tot
                c = trade_cost(dv, fx_spot, mult)
                if np.abs(dv).sum() > 0.02:
                    trades.append(i)
                v = tgt * (1 - c)
                pending = None
            v = v * (1 + POST[i])
        tot = v.sum()
        rets[i] = tot / nav_prev - 1 if i > 0 else 0.0
        nav_prev = tot
        nav[i] = tot
        W[i] = v / tot
        # ---- i 日收盤決策 ----
        new_month = i > 0 and idx[i].month != idx[i - 1].month
        if i > 0 and idx[i].month != idx[i - 1].month:
            month_start_nav = nav[i - 1]
        raw_changed = raw[i] is not None
        if raw_changed:
            cur_raw = raw[i]
        if cur_raw is None:
            continue
        if not limited:
            if raw_changed:
                pending = vec(cur_raw)
            continue
        fired = set()
        # L4 月損失上限
        if stopped and new_month:
            stopped = False
            raw_changed = True  # 重新建倉
        if not stopped and nav[i] / month_start_nav - 1 <= lim["mtd"] and idx[i] >= pd.Timestamp(start):
            stopped = True
            fired.add("L4")
        # L5 單筆停損
        active = abs(cur_raw.get("CASH", 0.0) - 1.0) > 1e-9 if isinstance(cur_raw, dict) else True
        if trade_stop is not None:
            if not active:
                blocked = False
                pos_active, entry_nav = False, None
            elif not blocked:
                if not pos_active:
                    pos_active, entry_nav = True, nav[i]
                elif nav[i] / entry_nav - 1 <= -trade_stop:
                    blocked, pos_active = True, False
                    fired.add("L5")
                    raw_changed = True
        if stopped or blocked:
            tgt = vec({})
        else:
            tgt, f2 = apply_limits(vec(cur_raw), R, i, fires, lim)
            fired |= f2
        if idx[i] >= pd.Timestamp(start):
            if i == 0 or idx[i - 1] < pd.Timestamp(start):
                prev_fired = set()
            for k in fired:
                fires[k][0] += 1
                if k not in prev_fired:
                    fires[k][1] += 1
        prev_fired = fired
        if raw_changed or last_tgt is None or np.abs(tgt - last_tgt).sum() / 2 > lim["tol"] or \
                ("L4" in fired):
            if last_tgt is None or np.abs(tgt - last_tgt).sum() > 1e-9 or raw_changed:
                pending = tgt
                last_tgt = tgt
    r = pd.Series(rets, index=idx)
    keep = idx >= pd.Timestamp(start)
    return {"r": r[keep], "W": pd.DataFrame(W, index=idx, columns=KEYS)[keep],
            "trades": sum(1 for t in trades if idx[t] >= pd.Timestamp(start)),
            "fires": {k: {"days": a, "episodes": b} for k, (a, b) in fires.items() if a}}


def _st(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    cagr = eq.iloc[-1] ** (1 / yrs) - 1
    mdd = (eq / eq.cummax() - 1).min()
    vol = r.std() * np.sqrt(252)
    return {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 1),
            "sharpe": round(r.mean() * 252 / vol, 2) if vol > 0 else 0.0}


def metrics(res, res2=None):
    r, W = res["r"], res["W"]
    yrs = len(r) / 252
    risky = 1 - W["CASH"] - W["BILL_H"]
    mon = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    out = {"all": _st(r), "is": _st(r[r.index < OOS]), "oos": _st(r[r.index >= OOS]),
           "cagr_cost2x": _st(res2["r"])["cagr"] if res2 else None,
           "trades_per_year": round(res["trades"] / yrs, 1),
           "time_in_market": round(float((risky > 0.05).mean()) * 100, 1),
           "avg_weight": {k: round(float(W[k].mean()) * 100, 1) for k in KEYS if W[k].mean() > 0.005},
           "var95_1d": round(float(-np.percentile(r, 5)) * 100, 2),
           "worst_month": round(float(mon.min()) * 100, 1),
           "limit_fires": res["fires"]}
    return out
