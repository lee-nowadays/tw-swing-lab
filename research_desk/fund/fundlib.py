"""投信交易台研究：共用的組合模擬與績效指標（本機與 Actions 共用）。

sim()：有漂移的組合模擬。targets＝{決策日: {代號: 權重}}，決策日收盤決定、下一個交易日開盤調整到目標；
兩次調整之間各部位隨價格漂移；沒配到的是現金（不計息）。
- 開盤價缺（停牌）的部位當天不能交易，維持原市值。
- 過了最後一個有價格的交易日（下市）仍持有：以最後收盤價扣賣出成本轉現金。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

OOS = "2022-01-01"


def sim(targets, O, C, buy, sell, start, cost_mult=1.0):
    """O, C：DataFrame（列＝交易日、欄＝資產），價格已還原。buy/sell：Series（資產→單邊成本比率）。
    回傳 (日報酬 Series, 雙邊年換手, 每日股票曝險 Series)。"""
    assets = list(C.columns)
    idx = C.index
    dec = sorted(targets)
    first = idx.searchsorted(dec[0], side="right")
    idx = idx[first:]
    if len(idx) == 0:
        raise ValueError("no days")
    Ov = O.reindex(idx).values.astype(float)
    Cv = C.reindex(idx).values.astype(float)
    Cff = C.ffill().reindex(idx).values.astype(float)
    Cprev = C.ffill().shift(1).reindex(idx).values.astype(float)
    pos = {s: i for i, s in enumerate(assets)}
    validC = ~np.isnan(C.values)
    last_valid_date = {}
    for j, s in enumerate(assets):
        w_ = np.where(validC[:, j])[0]
        last_valid_date[s] = C.index[w_[-1]] if len(w_) else C.index[0]
    last_valid_k = np.array([idx.searchsorted(last_valid_date[s], side="right") - 1 for s in assets])
    b = buy.reindex(assets).values * cost_mult
    sl = sell.reindex(assets).values * cost_mult
    exec_at = {}
    for d in dec:
        k = idx.searchsorted(d, side="right")
        if k < len(idx) and (k > 0 or d < idx[0]):
            exec_at[k] = targets[d]
    n = len(assets)
    val = np.zeros(n)
    cash = 1.0
    tot_prev = 1.0
    out = np.zeros(len(idx))
    expo = np.zeros(len(idx))
    turn = 0.0
    turn_start = idx.searchsorted(pd.Timestamp(start))
    for k in range(len(idx)):
        if k > 0:
            on = Ov[k] / Cprev[k]
            on = np.where(np.isnan(on), 1.0, on)
            val = val * on
            dead = (k > last_valid_k) & (val != 0)
            if dead.any():
                cash += float((val[dead] * (1 - sl[dead])).sum())
                val[dead] = 0.0
        if k in exec_at:
            w = np.zeros(n)
            for s, x in exec_at[k].items():
                if x and s in pos:
                    w[pos[s]] = x
            tradable = ~np.isnan(Ov[k])
            tot = val.sum() + cash
            tgt = np.where(tradable, w * tot, val)
            dv = tgt - val
            cost = float((dv.clip(min=0) * b).sum() + ((-dv).clip(min=0) * sl).sum())
            for _ in range(3):  # 成本要從部位裡付：目標＋成本超過總值時縮小可交易部位，不讓現金變負（不借錢）
                over = tgt.sum() + cost - tot
                tsum = tgt[tradable].sum()
                if over <= 1e-12 or tsum <= 0:
                    break
                tgt = np.where(tradable, tgt * (1 - over / tsum), tgt)
                dv = tgt - val
                cost = float((dv.clip(min=0) * b).sum() + ((-dv).clip(min=0) * sl).sum())
            cash = tot - tgt.sum() - cost
            val = tgt
            if k >= turn_start:
                turn += float(np.abs(dv).sum() / tot)
        intra = Cv[k] / Ov[k]
        intra = np.where(np.isnan(intra), np.where(np.isnan(Cv[k]), 1.0, Cv[k] / Cff[k - 1] if k > 0 else 1.0), intra)
        intra = np.where(np.isnan(intra), 1.0, intra)
        val = val * intra
        tot1 = val.sum() + cash
        out[k] = tot1 / tot_prev - 1
        expo[k] = val.sum() / tot1 if tot1 else 0.0
        tot_prev = tot1
    r = pd.Series(out, index=idx)
    e = pd.Series(expo, index=idx)
    r, e = r[r.index >= start], e[e.index >= start]
    yrs = len(r) / 252
    return r, (turn / yrs if yrs else None), e


def _basic(r, b=None):
    r = r.dropna()
    if len(r) < 60:
        return None
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    mdd = (eq / eq.cummax() - 1).min()
    v = r.std() * np.sqrt(252)
    d = {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 1), "sharpe": round(r.mean() * 252 / v, 2) if v else 0.0}
    if b is not None:
        a = (r - b.reindex(r.index).fillna(0.0))
        te = a.std() * np.sqrt(252)
        d["te"] = round(te * 100, 2)
        d["ir"] = round(a.mean() * 252 / te, 2) if te > 1e-9 else None
        d["active_pct_yr"] = round(a.mean() * 252 * 100, 2)
    return d


def metrics(r, bench, turnover=None, expo=None, r_cost2x=None, extra=None):
    """全期／IS／OOS、TE/IR（對 bench）、VaR95、最差月、換手、在場、成本加倍。"""
    mr = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    out = {
        "start": str(r.index[0].date()), "end": str(r.index[-1].date()),
        "all": _basic(r, bench), "is": _basic(r[r.index < OOS], bench), "oos": _basic(r[r.index >= OOS], bench),
        "var95_1d_pct": round(float(-np.percentile(r.values, 5)) * 100, 2),
        "worst_month_pct": round(float(mr.min()) * 100, 1),
        "turnover_two_sided_per_year": round(turnover, 2) if turnover is not None else None,
        "avg_equity_exposure_pct": round(float(expo.mean()) * 100, 1) if expo is not None else None,
        "cagr_cost2x": _basic(r_cost2x)["cagr"] if r_cost2x is not None else None,
    }
    if extra:
        out["limits"] = extra
    return out


def latch(entry, exit_):
    st, cur = np.zeros(len(entry), bool), False
    for i, (a, b_) in enumerate(zip(entry.fillna(False).values, exit_.fillna(False).values)):
        if not cur and a:
            cur = True
        elif cur and b_:
            cur = False
        st[i] = cur
    return pd.Series(st, index=entry.index)


def changes_only(wdf):
    """把每日想要的權重（DataFrame）轉成 targets：第一天＋權重有變的日子。"""
    t = {}
    prev = None
    for d, row in wdf.iterrows():
        v = row.round(6)
        if prev is None or not v.equals(prev):
            t[d] = {k: float(x) for k, x in v.items() if x}
            prev = v
    return t


def site_rule_flag(taiex_close, band=0.02, n=200):
    m = taiex_close.rolling(n).mean()
    return latch(taiex_close > m * (1 + band), taiex_close < m * (1 - band))
