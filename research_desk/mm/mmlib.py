"""ETF 造市／套利交易台：共用的帳本模擬（含風控）和統計。local_mm.py 與 actions_mm.py 都用這份。"""
import numpy as np
import pandas as pd

OOS = "2022-01-01"
USC = (0.0010, 0.0010)
DIR = dict(day=0.02, cool=5, month=0.05, gross=1.0)   # 方向性帳
MN = dict(day=0.01, cool=5, month=0.03, gross=1.0)    # 市場中立帳


# ---------------- 帳本模擬（含風控） ----------------
def book(px, syms, idx, dec_open=None, dec_close=None, policy=None, cost=USC, short_rate=0.0025, short_fee=0.0,
         rf=None, lim=DIR, cmult=1.0, tol=0.01):
    """dec_open：列＝決定日（收盤後），下一個交易日開盤調到該列權重；dec_close：列＝當天，當天收盤調到該列權重。
    整列 NaN＝不動。policy(w_now, k)：收盤後呼叫，回傳隔天開盤目標或 None。
    回傳 DataFrame(r, turn, gmid, gclose, net) 和風控觸發次數。"""
    n, m = len(idx), len(syms)
    O = np.column_stack([px[s].open.reindex(idx).values for s in syms]).astype(float)
    C = np.column_stack([px[s].close.reindex(idx).ffill().values for s in syms]).astype(float)
    O = np.where(np.isnan(O), C, O)
    ron = np.ones((n, m)); ron[1:] = O[1:] / C[:-1]
    rin = C / O
    ron, rin = np.nan_to_num(ron, nan=1.0), np.nan_to_num(rin, nan=1.0)
    DO = dec_open.reindex(idx)[syms].values.astype(float) if dec_open is not None else None
    DC = dec_close.reindex(idx)[syms].values.astype(float) if dec_close is not None else None
    rfd = (rf.reindex(idx).ffill().fillna(0).values / 100 / 252) if rf is not None else np.zeros(n)
    buy = np.array([cost[s][0] if isinstance(cost, dict) else cost[0] for s in syms]) * cmult
    sell = np.array([cost[s][1] if isinstance(cost, dict) else cost[1] for s in syms]) * cmult
    sfee = short_fee * cmult
    month = idx.year * 12 + idx.month
    val, cash = np.zeros(m), 1.0
    st = dict(turn=0.0)
    fires = dict(day=0, month=0, gross=0, hedge=0)
    out = np.zeros((n, 5))
    pending, cool, mblock, mstart = None, 0, False, 1.0

    def trade(tgt):
        nonlocal val, cash
        eq = cash + val.sum()
        g = np.abs(tgt).sum()
        capped = False
        if g > lim["gross"] + 1e-9:
            tgt = tgt * lim["gross"] / g
            capped = True
        tv = tgt * eq
        d = tv - val
        if np.abs(d).max() / eq <= tol:
            return
        if capped:
            fires["gross"] += 1
        c = (np.where(d > 0, d * buy, 0) + np.where(d < 0, -d * sell, 0)).sum()
        c += np.clip(np.maximum(-tv, 0) - np.maximum(-val, 0), 0, None).sum() * sfee
        cash -= d.sum() + c
        val = tv
        st["turn"] += np.abs(d).sum() / eq

    for k in range(n):
        eq0 = cash + val.sum()
        st["turn"] = 0.0
        if k > 0:
            val = val * ron[k]
            if month[k] != month[k - 1]:
                mstart, mblock = eq0, False
        if pending is not None:
            trade(pending)
            pending = None
        gmid = np.abs(val).sum() / (cash + val.sum())
        val = val * rin[k]
        eqp = cash + val.sum()
        longs, shorts = val[val > 0].sum(), -val[val < 0].sum()
        free = eqp - longs
        cash += free * rfd[k] if free > 0 else free * (rfd[k] + 0.005 / 252)
        cash -= shorts * short_rate / 252
        eq1 = cash + val.sum()
        dayret = eq1 / eq0 - 1
        if cool > 0 or mblock:
            if cool > 0:
                cool -= 1
        else:
            if dayret <= -lim["day"]:
                cool = lim["cool"]; fires["day"] += 1
            if eq1 / mstart - 1 <= -lim["month"]:
                mblock = True; fires["month"] += 1
        if cool > 0 or mblock:
            if np.abs(val).sum() > 0:
                pending = np.zeros(m)
        else:
            if DC is not None and not np.isnan(DC[k]).all():
                trade(np.nan_to_num(DC[k]))
            if DO is not None and not np.isnan(DO[k]).all():
                pending = np.nan_to_num(DO[k])
            elif policy is not None:
                pending = policy(val / (cash + val.sum()), k, fires)
        eq2 = cash + val.sum()
        out[k] = (eq2 / eq0 - 1, st["turn"], gmid, np.abs(val).sum() / eq2, val.sum() / eq2)
    return pd.DataFrame(out, index=idx, columns=["r", "turn", "gmid", "gclose", "net"]), fires


def st3(r):
    r = r.dropna()
    if len(r) < 60:
        return None
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    mdd = (eq / eq.cummax() - 1).min()
    v = r.std() * np.sqrt(252)
    return {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 1), "sharpe": round(r.mean() * 252 / v, 2) if v > 0 else 0.0}


def metrics(b, fires=None, start=None, b2=None):
    if start is not None:
        b = b[b.index >= start]
        b2 = b2[b2.index >= start] if b2 is not None else None
    r = b.r
    yrs = len(r) / 252
    g = np.maximum(b.gmid, b.gclose) if "gmid" in b else None
    mret = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    o = {"start": str(r.index[0].date()), "end": str(r.index[-1].date()),
         "all": st3(r), "is": st3(r[r.index < OOS]), "oos": st3(r[r.index >= OOS]),
         "var95_1d": round(float(-np.percentile(r, 5)) * 100, 2),
         "worst_month": round(float(mret.min()) * 100, 1),
         "worst_day": round(float(r.min()) * 100, 1)}
    if b2 is not None:
        o["cagr_cost2x"] = st3(b2.r)["cagr"]
    if g is not None:
        inm = g > 0.01
        o["trades_per_year"] = round(float((b.turn > 0.02).sum()) / yrs, 1)
        o["turnover_per_year"] = round(float(b.turn.sum()) / yrs, 1)
        o["time_in_market"] = round(float(inm.mean()) * 100, 1)
        o["avg_gross_when_in"] = round(float(g[inm].mean()) * 100, 1) if inm.any() else 0.0
        o["avg_net"] = round(float(b.net.mean()) * 100, 1)
        o["var95_1d_in_market"] = round(float(-np.percentile(r[inm], 5)) * 100, 2) if inm.sum() > 20 else None
        tg = float(g.mean())
        o["ret_on_gross"] = round(float(r.mean() * 252 / tg) * 100, 2) if tg > 0 else None
    if fires is not None:
        o["risk_fires"] = dict(fires)
    return o
