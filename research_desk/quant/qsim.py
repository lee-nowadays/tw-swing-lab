"""量化交易台：會漂移的多空模擬器＋風險數字（本機和 Actions 共用）。

和 research_traders/engine.py 的差別：
- 部位在兩次調整之間隨價格漂移（不是每天回到目標權重；每天回到目標本身就是反轉策略，會高估反轉）。
- 支援放空：借券年費（逐日按空單市值扣）、新開空單手續費、放空賣出照賣出成本（台股含證交稅）。
- 回撤停損（L5）：收盤淨值從高點跌 ≥ dd → 隔天開盤全平、停 cool 個交易日，之後重設高點、照最新目標進場。
時間約定和 engine.py 一樣：決定日收盤算目標，下一個交易日開盤成交（delay=1 再晚一天）。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

OOS = "2022-01-01"


def simulate(targets, O, C, buy, sell, borrow=0.0, short_fee=0.0, rf=None, start=None,
             stop=None, cost_mult=1.0, delay=0):
    """targets：{決定日: (Series 權重, full)}。full=True：全部調到目標（沒列到的歸零）；
    full=False：只調 Series 裡有列到的標的（值＝該標的新的總權重），其餘讓它漂移。
    O、C：還原開盤／收盤（DataFrame，同 index、同欄，可有 NaN＝沒交易）。
    buy/sell/borrow(年)/short_fee：每欄的成本（陣列或純量）。rf：每日現金利率（Series，小數/日）。
    stop：(dd, cool) 或 None。"""
    cols = list(C.columns)
    idx = C.index
    n, T = len(cols), len(idx)
    Cv = C.values.astype(float)
    Ov = O.reindex(index=idx, columns=cols).values.astype(float)
    Cfv = C.ffill().values.astype(float)
    prevC = np.vstack([np.full(n, np.nan), Cfv[:-1]])
    Ofv = np.where(np.isnan(Ov), prevC, Ov)        # 停牌日：開盤＝前收（不動）
    Cfv = np.where(np.isnan(Cv), Ofv, Cfv)
    bb = np.broadcast_to(np.asarray(buy, float), (n,)) * cost_mult
    ss = np.broadcast_to(np.asarray(sell, float), (n,)) * cost_mult
    bo = np.broadcast_to(np.asarray(borrow, float), (n,)) * cost_mult / 252
    sf = np.broadcast_to(np.asarray(short_fee, float), (n,)) * cost_mult
    rfd = rf.reindex(idx).ffill().fillna(0.0).values if rf is not None else np.zeros(T)
    valid = ~np.isnan(Cv)
    last_valid = np.where(valid.any(axis=0), T - 1 - np.argmax(valid[::-1], axis=0), -1)
    col_pos = {c: j for j, c in enumerate(cols)}
    pend = {}
    for d in sorted(targets):
        w, full = targets[d]
        k = idx.searchsorted(pd.Timestamp(d), side="right") + delay
        if k >= T:
            continue
        v = np.full(n, np.nan)
        w = w[w.index.isin(col_pos.keys())].dropna()
        v[[col_pos[c] for c in w.index]] = w.values
        if full:
            v = np.nan_to_num(v)
        if k in pend and not full:
            old, of = pend[k]
            v = np.where(np.isnan(v), old, v)
            full = of
        pend[k] = (v, full)
    st = 0 if start is None else int(idx.searchsorted(pd.Timestamp(start)))
    pos = np.zeros(n)
    cash, nav_prev = 1.0, 1.0
    desired = np.zeros(n)
    hwm, liq_at, flat_until, stops = 1.0, -1, -1, 0
    R, G, NET, COST, TURN = (np.zeros(T) for _ in range(5))
    for k in range(T):
        if k > 0:
            f = Ofv[k] / Cfv[k - 1]
            pos = pos * np.where(np.isfinite(f), f, 1.0)
        cost = 0.0
        dead = (last_valid < k) & (pos != 0)
        if dead.any():
            cost += np.where(pos[dead] > 0, pos[dead] * ss[dead], -pos[dead] * bb[dead]).sum()
            cash += pos[dead].sum()
            pos[dead] = 0.0
        nav_open = cash + pos.sum()
        tgt, mask = None, None
        if k in pend:
            v, full = pend[k]
            desired = v.copy() if full else np.where(np.isnan(v), desired, v)
            if k >= flat_until and k != liq_at:
                tgt, mask = (v, np.ones(n, bool)) if full else (np.nan_to_num(v), ~np.isnan(v))
        if k == liq_at:
            tgt, mask = np.zeros(n), np.ones(n, bool)
        elif k == flat_until:
            tgt, mask = desired.copy(), np.ones(n, bool)
            hwm = nav_open
        if tgt is not None and nav_open > 0:
            mask = mask & ~np.isnan(Ov[k]) & (last_valid >= k)
            d = np.where(mask, tgt * nav_open - pos, 0.0)
            cost += (np.clip(d, 0, None) * bb).sum() + (np.clip(-d, 0, None) * ss).sum()
            opened_short = np.minimum(pos, 0) - np.minimum(pos + d, 0)
            cost += (np.clip(opened_short, 0, None) * sf).sum()
            pos = pos + d
            cash -= d.sum()
            TURN[k] = np.abs(d).sum() / nav_open
        f = Cfv[k] / Ofv[k]
        pos = pos * np.where(np.isfinite(f), f, 1.0)
        cost += (np.clip(-pos, 0, None) * bo).sum()
        cash = cash * (1 + rfd[k]) - cost
        nav = cash + pos.sum()
        R[k] = nav / nav_prev - 1 if k > 0 else 0.0
        COST[k] = cost / nav_prev
        G[k] = np.abs(pos).sum() / nav
        NET[k] = pos.sum() / nav
        nav_prev = nav
        if k < st:
            hwm = nav
            continue
        hwm = max(hwm, nav)
        if stop is not None and k >= flat_until and k != liq_at and G[k] > 0.05 and nav / hwm - 1 <= -stop[0]:
            stops += 1
            liq_at, flat_until = k + 1, k + 1 + stop[1]
    sl = slice(st, None)
    yrs = (T - st) / 252
    s = lambda a: pd.Series(a, index=idx).iloc[sl]  # noqa: E731
    return {"r": s(R), "gross": s(G), "net": s(NET), "cost": s(COST),
            "turnover": round(float(TURN[sl].sum() / yrs), 2),
            "changes": round(float((TURN[sl] > 0.02).sum() / yrs), 1), "stops": stops}


# ---------------- 指標 ----------------
def stats(r):
    r = r.dropna()
    if len(r) < 60:
        return None
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    mdd = (eq / eq.cummax() - 1).min()
    v = r.std() * np.sqrt(252)
    return {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 1), "sharpe": round(r.mean() * 252 / v, 2) if v else 0.0}


def risk(r):
    m = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    return {"var95_1d": round(float(-np.percentile(r.dropna(), 5)) * 100, 2),
            "worst_month": round(float(m.min()) * 100, 1)}


def report(res, rf=None, bench=None, cost2x=None, extra=None):
    """res：simulate 的回傳。bench：{名稱: 日報酬}（算相關係數）。"""
    r = res["r"]
    out = {"start": str(r.index[0].date()), "all": stats(r), "is": stats(r[r.index < OOS]),
           "oos": stats(r[r.index >= OOS])}
    out.update(risk(r))
    g = float(res["gross"].mean())
    rfd = rf.reindex(r.index).ffill().fillna(0.0) if rf is not None else 0.0
    ex = float((r - rfd).mean() * 252)
    out.update({"avg_gross": round(g * 100, 1), "avg_net": round(float(res["net"].mean()) * 100, 1),
                "excess_ret_on_gross": round(ex / g * 100, 2) if g > 0.05 else None,
                "turnover_per_year": res["turnover"], "trade_days_per_year": res["changes"],
                "cost_per_year": round(float(res["cost"].sum() / (len(r) / 252)) * 100, 2),
                "dd_stops": res["stops"]})
    if cost2x is not None:
        s2 = stats(cost2x["r"])
        out["cagr_cost2x"] = s2["cagr"] if s2 else None
    if bench:
        out["corr"] = {k: round(float(r.corr(b.reindex(r.index))), 2) for k, b in bench.items()}
    if extra:
        out["limits"] = extra
    return out


def blend(a, b, wa=0.8):
    """每日再平衡的 wa/1-wa 混合（近似；實務是每月再平衡）。"""
    i = a.index.intersection(b.index)
    return wa * a.reindex(i) + (1 - wa) * b.reindex(i)


def rolling_beta(R, m, n):
    """R：各標的日報酬 DataFrame；m：市場日報酬 Series。回傳 n 日滾動 beta。"""
    mm = m.reindex(R.index)
    cov = (R.mul(mm, axis=0)).rolling(n, min_periods=int(n * 0.8)).mean() - \
        R.rolling(n, min_periods=int(n * 0.8)).mean().mul(mm.rolling(n, min_periods=int(n * 0.8)).mean(), axis=0)
    var = mm.rolling(n, min_periods=int(n * 0.8)).var(ddof=0)
    return cov.div(var, axis=0)


def adf_t(e):
    """ADF t 值（落後 1 期、無常數）：Δe_t = ρ e_{t-1} + γ Δe_{t-1} + u。"""
    e = np.asarray(e, float)
    de = np.diff(e)
    y = de[1:]
    X = np.column_stack([e[1:-1], de[:-1]])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    u = y - X @ beta
    s2 = u @ u / (len(y) - 2)
    cov = s2 * np.linalg.inv(X.T @ X)
    return beta[0] / np.sqrt(cov[0, 0])


def period_ends(idx, freq):
    """每週（freq='W-FRI'）或每月（'M'）最後一個交易日。"""
    s = pd.Series(idx, index=idx)
    return list(pd.DatetimeIndex(s.groupby(idx.to_period(freq)).max().values))
