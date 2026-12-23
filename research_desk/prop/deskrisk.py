"""自營部交易台的帳本模擬器（含風控），本機與 Actions 共用。

約定
- O、C：T×N 還原開盤／收盤價（NaN＝沒交易）。
- OT[t]：第 t 天「開盤」要成交的目標權重（在 t−1 收盤或 t 開盤前就已知的資訊決定）。
  CT[t]：第 t 天「收盤」要成交的目標權重（用 t 收盤時已知的資訊決定）。
  NaN＝沒有指令（維持現狀）；0＝出場；≠0＝持有（已持有同方向就不動，讓部位漂移；沒有持有就以該權重進場）。
- 單位：淨值從 1.0 開始；帳本規模 BOOK 元 × 淨值。
- 風控（SPEC §1.3）：R1 單一個股上限、R2 流動性（ADV）、R3 總曝險、R4 單筆停損、R5 持有天數、
  R6 單日虧損上限、R7 單月虧損上限、R8 部門回撤停損＋冷卻。
  R4/R5 強迫出場的檔：要等策略訊號先歸零、或過 20 個交易日，才可再進。
  R6～R8 整個帳本平倉：停權（隔天／當月／20 日冷卻）結束後，照當時策略訊號恢復（不封鎖個別檔）。
  （SPEC 原寫「所有強迫平倉都等訊號歸零」，第一次跑發現 0050 抱著這種訊號永遠不歸零的策略會永遠空手，改成上面的規則，見 REPORT。）
"""
from __future__ import annotations

import numpy as np
import pandas as pd

OOS = pd.Timestamp("2022-01-01")
START = pd.Timestamp("2016-01-01")

RISK = dict(book=3e8, name_cap=0.10, gross=1.0, stop=0.08, max_hold=20, daily=0.03, month=0.08,
            dd=0.15, cool=20)

# 成本（每邊，占成交金額）
STK = dict(buy=0.001425 * 0.6 + 0.001, sell=0.001425 * 0.6 + 0.003 + 0.001, dt=0.001425 * 0.6 + 0.0015 + 0.001)
ETF = dict(buy=0.001425 * 0.6 + 0.001, sell=0.001425 * 0.6 + 0.001 + 0.001, dt=0.001425 * 0.6 + 0.001 + 0.001)
STK_DESK = dict(buy=0.001, sell=0.004, dt=0.0025)
ETF_DESK = dict(buy=0.001, sell=0.002, dt=0.002)
FUT = dict(buy=0.0002, sell=0.0002, dt=0.0002)


def cost_vectors(kinds, mult=1.0, desk=False):
    """kinds：每欄 'stk' / 'etf' / 'fut'。回傳 (buy, sell, dt) 三個陣列。"""
    tab = {"stk": STK_DESK if desk else STK, "etf": ETF_DESK if desk else ETF, "fut": FUT}
    b = np.array([tab[k]["buy"] for k in kinds]) * mult
    s = np.array([tab[k]["sell"] for k in kinds]) * mult
    d = np.array([tab[k]["dt"] for k in kinds]) * mult
    return b, s, d


def run_book(dates, O, C, OT, CT=None, kinds=None, adv=None, hedge=None, risk=True, cost_mult=1.0, desk_cost=False,
             start=START, params=None):
    """回傳 dict：r（日報酬 Series）、gross（每日最大曝險）、entries、counts（R4～R8）。"""
    P = dict(RISK)
    if params:
        P.update(params)
    dates = pd.DatetimeIndex(dates)
    O = np.asarray(O, float)
    C = np.asarray(C, float)
    T, N = C.shape
    OT = np.asarray(OT, float)
    CT = np.full((T, N), np.nan) if CT is None else np.asarray(CT, float)
    kinds = kinds or ["stk"] * N
    buy, sell, dts = cost_vectors(kinds, cost_mult, desk_cost)
    is_stk = np.array([k == "stk" for k in kinds])
    is_h = np.zeros(N, bool)
    if hedge is not None:
        is_h[hedge] = True
    adv_frac = np.where(is_stk, 0.05, 0.25)
    adv = None if adv is None else np.asarray(adv, float)

    t0 = int(dates.searchsorted(start))
    pos = np.zeros(N)
    cash = 1.0
    nav_prev = 1.0
    entry_px = np.full(N, np.nan)
    entry_day = np.full(N, -1)
    opened_today = np.zeros(N, bool)
    blocked = np.zeros(N, bool)
    block_until = np.zeros(N, int)
    exit_next = np.zeros(N, bool)
    flatten_next = False
    stand_down = -1
    month_lock = False
    cool_until = -1
    hwm = 1.0
    month_nav = 1.0
    last_c = np.where(np.isnan(C[t0 - 1]), np.nan, C[t0 - 1]) if t0 > 0 else np.full(N, np.nan)
    cnt = {"R4_stop": 0, "R5_maxhold": 0, "R6_daily": 0, "R7_month": 0, "R8_drawdown": 0}
    entries = 0
    ret = np.zeros(T)
    gross = np.zeros(T)

    def trade(delta, px_ok, dt_mask=None):
        nonlocal cash
        delta = np.where(px_ok, delta, 0.0)
        c = np.where(delta > 0, delta * buy, 0.0) + np.where(delta < 0, -delta * sell, 0.0)
        if dt_mask is not None:
            c = np.where((delta < 0) & dt_mask, -delta * dts, c)
        cash -= delta.sum() + c.sum()
        return delta

    def place(tgt, px, adv_row, allow_new, dt_open_short=None):
        """依目標下單（開盤或收盤）。回傳新進場的 mask。"""
        nonlocal pos, entries
        nav = cash + pos.sum()
        ok = ~np.isnan(px)
        instr = ~np.isnan(tgt) & ok & ~is_h
        tz = np.where(instr, tgt, 0.0)
        exits = instr & (tz == 0) & (pos != 0)
        flip = instr & (tz != 0) & (pos != 0) & (np.sign(tz) != np.sign(pos))
        out = exits | flip
        d = np.where(out, -pos, 0.0)
        new = instr & (tz != 0) & ((pos == 0) | flip) & ~blocked & allow_new
        want = np.where(new, tz * nav, 0.0)
        if risk:
            capn = np.where(is_stk, P["name_cap"] * nav, np.inf)
            want = np.sign(want) * np.minimum(np.abs(want), capn)
            if adv_row is not None:
                cap_adv = adv_frac * np.nan_to_num(adv_row, nan=0.0) / P["book"]
                want = np.sign(want) * np.minimum(np.abs(want), cap_adv)
        # ETF 部位若因流動性上限沒買足，之後幾天可以補到目標（每天仍受 ADV 上限）；個股不補、讓部位漂移
        top = (instr & (tz != 0) & (pos != 0) & ~flip & ~is_stk & ~blocked & allow_new
               & (np.abs(pos) < 0.9 * np.abs(tz) * nav))
        add = np.where(top, np.sign(tz) * (np.abs(tz) * nav - np.abs(pos)), 0.0)
        if risk and adv_row is not None:
            cap_adv = adv_frac * np.nan_to_num(adv_row, nan=0.0) / P["book"]
            add = np.sign(add) * np.minimum(np.abs(add), cap_adv)
        exist = np.abs(np.where(out | is_h, 0.0, pos)).sum()
        room = max(P["gross"] * nav - exist, 0.0)
        tot = np.abs(want).sum() + np.abs(add).sum()
        if tot > room and tot > 0:
            want *= room / tot
            add *= room / tot
        new = new & (np.abs(want) > 1e-9)
        d = d + np.where(new, want, 0.0) + add
        dt_mask = None
        if dt_open_short is not None:
            dt_mask = dt_open_short & new & (want < 0)
        d = trade(d, ok, dt_mask)
        pos = pos + d
        pos[np.abs(pos) < 1e-12] = 0.0
        entries += int(new.sum())
        return new

    def hedge_adj(px):
        nonlocal pos
        if hedge is None:
            return
        nav = cash + pos.sum()
        tgt = -np.clip(np.where(is_h, 0.0, pos), 0, None).sum()
        cur = pos[hedge]
        if (abs(tgt - cur) > 0.02 * nav or (tgt == 0 and cur != 0)) and not np.isnan(px[hedge]):
            d = np.zeros(N)
            d[hedge] = tgt - cur
            pos = pos + trade(d, np.ones(N, bool))

    for t in range(t0, T):
        if t > 0 and dates[t].month != dates[t - 1].month:
            month_nav = nav_prev
            month_lock = False
        if t == cool_until:
            hwm = nav_prev
        # 隔夜
        o, c = O[t], C[t]
        o = np.where(np.isnan(o) & ~np.isnan(c), c, o)
        g_on = np.where(np.isnan(o) | np.isnan(last_c), 1.0, o / last_c)
        pos = pos * g_on
        gross_on = np.abs(pos[~is_h]).sum() / max(cash + pos.sum(), 1e-12)
        opened_today[:] = False
        # 開盤
        tgt = OT[t].copy()
        raw = OT[t]
        blocked &= ~((raw == 0) | (CT[t] == 0))
        blocked &= t < block_until
        if risk:
            name_force = exit_next & (pos != 0)
            force = name_force.copy()
            if flatten_next:
                force |= (pos != 0) & ~is_h
            tgt[force] = 0.0
            # 單檔停損／持有到期：該檔要等訊號歸零、或 20 個交易日後才可再進；
            # 整個帳本平倉（R6～R8）不封鎖個別檔，停權期滿後照當時訊號恢復。
            blocked |= name_force
            block_until[name_force] = t + 20
        exit_next[:] = False
        flatten_next = False
        allow = not (risk and (t == stand_down or month_lock or t < cool_until))
        adv_o = adv[t - 1] if (adv is not None and t > 0) else None
        dt_short = (CT[t] == 0)
        new = place(tgt, o, adv_o, allow, dt_short)
        entry_px[new] = o[new]
        entry_day[new] = t
        opened_today |= new
        hedge_adj(o)
        gross_in = np.abs(pos[~is_h]).sum() / max(cash + pos.sum(), 1e-12)
        # 盤中
        g_in = np.where(np.isnan(c) | np.isnan(o), 1.0, c / o)
        pos = pos * g_in
        # 收盤
        tgt = CT[t].copy()
        dead = np.isnan(c) & (pos != 0) & ~is_h      # 停牌／下市：以最後價出清
        tgt[dead] = 0.0
        px_c = np.where(dead, 1.0, c)
        if np.any(~np.isnan(tgt)):
            nav = cash + pos.sum()
            instr = ~np.isnan(tgt)
            sell_dt = instr & (tgt == 0) & (pos > 0) & opened_today
            # 收盤出場：當天開盤才進的多單算當沖
            d = np.where(instr & (tgt == 0) & (pos != 0), -pos, 0.0)
            pos = pos + trade(d, ~np.isnan(px_c), sell_dt)
            pos[np.abs(pos) < 1e-12] = 0.0
            ent = np.where(instr & (tgt != 0), tgt, np.nan)
            if np.any(~np.isnan(ent)):
                new = place(ent, c, adv[t] if adv is not None else None, allow)
                entry_px[new] = c[new]
                entry_day[new] = t
        hedge_adj(c)
        nav = cash + pos.sum()
        ret[t] = nav / nav_prev - 1
        gross[t] = max(gross_on, gross_in, np.abs(pos[~is_h]).sum() / max(nav, 1e-12))
        last_c = np.where(np.isnan(c), last_c, c)
        # ---- 收盤後風控 ----
        if risk:
            held = (pos != 0) & ~is_h & ~np.isnan(c)
            stop = held & (((pos > 0) & (c <= entry_px * (1 - P["stop"]))) |
                           ((pos < 0) & (c >= entry_px * (1 + P["stop"]))))
            nxt = OT[t + 1] if t + 1 < T else np.full(N, np.nan)
            cnt["R4_stop"] += int((stop & (nxt != 0)).sum())
            mh = held & is_stk & ~stop & (t - entry_day >= P["max_hold"] - 1)
            cnt["R5_maxhold"] += int((mh & (nxt != 0)).sum())
            exit_next = stop | mh
            if ret[t] <= -P["daily"]:
                flatten_next = True
                stand_down = t + 1
                cnt["R6_daily"] += 1
            if not month_lock and nav / month_nav - 1 <= -P["month"]:
                flatten_next = True
                month_lock = True
                cnt["R7_month"] += 1
            if t >= cool_until:
                hwm = max(hwm, nav)
                if nav / hwm - 1 <= -P["dd"]:
                    flatten_next = True
                    cool_until = t + 1 + P["cool"]
                    cnt["R8_drawdown"] += 1
        nav_prev = nav
    idx = dates[t0:]
    return {"r": pd.Series(ret[t0:], index=idx), "gross": pd.Series(gross[t0:], index=idx),
            "entries": entries, "counts": cnt}


# ---------------- 指標 ----------------
def _s(r):
    r = r.dropna()
    if len(r) < 60:
        return None
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    mdd = (eq / eq.cummax() - 1).min()
    v = r.std() * np.sqrt(252)
    return {"cagr": round(float(cagr) * 100, 2), "mdd": round(float(mdd) * 100, 1),
            "sharpe": round(float(r.mean() * 252 / v), 2) if v > 0 else 0.0}


def summarize(res, extra_runs=None):
    r, g = res["r"], res["gross"]
    yrs = len(r) / 252
    inm = g > 1e-9
    mo = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    out = {"all": _s(r), "is": _s(r[r.index < OOS]), "oos": _s(r[r.index >= OOS]),
           "entries_per_year": round(res["entries"] / yrs, 1),
           "time_in_market_pct": round(float(inm.mean()) * 100, 1),
           "avg_gross_pct": round(float(g.mean()) * 100, 1),
           "var95_1d_pct": round(float(-np.percentile(r, 5)) * 100, 2),
           "var95_1d_inmarket_pct": round(float(-np.percentile(r[inm], 5)) * 100, 2) if inm.sum() > 20 else None,
           "worst_month_pct": round(float(mo.min()) * 100, 1),
           "risk_fired": res["counts"]}
    for k, v in (extra_runs or {}).items():
        s = _s(v["r"])
        out[k] = s["cagr"] if s else None
    return out


def evaluate(dates, O, C, OT, CT=None, **kw):
    """主結果＋成本加倍＋自營商成本＋不套風控，全部重跑整條路徑。"""
    base = run_book(dates, O, C, OT, CT, **kw)
    ex = {"cagr_cost2x": run_book(dates, O, C, OT, CT, **{**kw, "cost_mult": 2.0}),
          "cagr_desk_cost": run_book(dates, O, C, OT, CT, **{**kw, "desk_cost": True})}
    if kw.get("risk", True):
        nr = run_book(dates, O, C, OT, CT, **{**kw, "risk": False})
        ex["cagr_no_risk_limits"] = nr
        s = _s(nr["r"])
        mdd_nr = s["mdd"] if s else None
    out = summarize(base, ex)
    if kw.get("risk", True):
        out["mdd_no_risk_limits"] = mdd_nr
    return out, base


def fmt_row(name, s):
    a, i, o = s["all"], s["is"], s["oos"]
    return (f"{name:<38} ALL {a['cagr']:>6}/{a['mdd']:>6}/{a['sharpe']:>5}  IS {i['cagr']:>6}/{i['sharpe']:>5}  "
            f"OOS {o['cagr']:>6}/{o['sharpe']:>5}  2x {s.get('cagr_cost2x')}  in {s['time_in_market_pct']}%  "
            f"n/y {s['entries_per_year']}  risk {s['risk_fired']}")
