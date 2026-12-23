"""ETF 造市／套利交易台：本機回測（MM01–MM10）。規則見 SPEC.md（先寫好才跑）。
用法：python -I research_desk/mm/local_mm.py <repo_root> <etf.csv.gz> <rates.csv.gz> <out.json>
只讀本機資料，不連網。
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO, ETF, RATES, OUT = sys.argv[1:5]
sys.path.insert(0, str(Path(REPO) / "research_traders"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mmlib import DIR, MN, book, metrics, st3  # noqa: E402
from engine import OOS, TW_BUY, TW_SELL, US_SIDE, evaluate, latch, load_tw, load_us, sma  # noqa: E402

US, RF = load_us(ETF, RATES)
TW = load_tw(REPO)
TW["TAIEX"] = TW["TAIEX"]
_u = pd.read_csv(f"{REPO}/data/market/us_prices.csv", parse_dates=["date"])
USX = {s: d.set_index("date").sort_index() for s, d in _u.groupby("stock_id")}
CA = pd.read_csv(f"{REPO}/data/market/corporate_actions.csv", parse_dates=["date"])
RAW = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"])

TWC = (TW_BUY, TW_SELL)          # 散戶 ETF 成本
USC = (US_SIDE, US_SIDE)
FUT = (0.0002, 0.0002)           # 交易台期貨代理成本
ZERO = (0.0, 0.0)


def run(px, syms, idx, start=None, **kw):
    b, f = book(px, syms, idx, **kw)
    b2, _ = book(px, syms, idx, **{**kw, "cmult": 2.0})
    mt = metrics(b, f, start, b2)
    if kw.get("rf") is not None:
        mt["tbill"] = tbill(b.index if start is None else b.index[b.index >= start])
    return mt, b


def tbill(idx):
    """同期間只放國庫券的年化（美股策略空手賺國庫券，所以要對照）。"""
    r = RF.reindex(idx).ffill().fillna(0) / 100 / 252
    c = lambda x: round(float((1 + x).prod() ** (252 / len(x)) - 1) * 100, 2) if len(x) > 60 else None  # noqa: E731
    return {"all": c(r), "is": c(r[r.index < OOS]), "oos": c(r[r.index >= OOS])}


def brief(mt):
    """格子用的精簡輸出。"""
    g = lambda k, f: (mt[k] or {}).get(f) if mt.get(k) else None  # noqa: E731
    return {"cagr": g("all", "cagr"), "mdd": g("all", "mdd"), "sharpe": g("all", "sharpe"), "is": g("is", "cagr"),
            "oos": g("oos", "cagr"), "cost2x": mt.get("cagr_cost2x"), "tpy": mt.get("trades_per_year"),
            "tim": mt.get("time_in_market"), "fires": mt.get("risk_fires"),
            **({"tbill": mt["tbill"]["all"]} if mt.get("tbill") else {})}


def frame(idx, syms, fill=np.nan):
    return pd.DataFrame(fill, index=idx, columns=syms)


RES = {"baselines": {}, "strategies": {}}
PRIM_R = {}


# ---------------- 基準 ----------------
def base_from_r(r):
    return metrics(pd.DataFrame({"r": r}))


TWI = TW["0050"].index.intersection(TW["00631L"].index).intersection(TW["TAIEX"].index)
TAIEX = TW["TAIEX"].close.reindex(TWI)
TWX = {"0050": TW["0050"], "00631L": TW["00631L"]}
ones = pd.Series(True, index=TWI)
for name, w in {
    "0050 抱著": pd.DataFrame({"0050": ones.astype(float)}),
    "00631L 抱著": pd.DataFrame({"00631L": ones.astype(float)}),
    "網站台股規則（加權200MA±2%→00631L/0050）": (lambda s: pd.DataFrame({"00631L": s.astype(float), "0050": (~s).astype(float)}))(
        latch(TAIEX > sma(TAIEX, 200) * 1.02, TAIEX < sma(TAIEX, 200) * 0.98)),
}.items():
    ev, r = evaluate(w, TWX, "2016-01-01", TW_BUY, TW_SELL)
    m_ = base_from_r(r); m_["cagr_cost2x"] = ev["cagr_cost2x"]; m_["changes_per_year"] = ev["changes_per_year"]
    RES["baselines"]["TW 2016起｜" + name] = m_
Q = US["QQQ"]
for st_ in ("2001-01-01", "2003-06-01", "2010-03-11", "2016-01-01"):
    for name, w in {"QQQ 抱著": pd.DataFrame({"QQQ": pd.Series(1.0, index=Q.index)}),
                    "QQQ 200日線": pd.DataFrame({"QQQ": (Q.close > sma(Q.close, 200)).astype(float)}),
                    "SPY 抱著": pd.DataFrame({"SPY": pd.Series(1.0, index=US["SPY"].index)})}.items():
        ev, r = evaluate(w, US, st_, US_SIDE, US_SIDE, rf=RF)
        m_ = base_from_r(r); m_["cagr_cost2x"] = ev["cagr_cost2x"]; m_["changes_per_year"] = ev["changes_per_year"]
        RES["baselines"][f"US {st_[:7]}起｜{name}"] = m_


# ---------------- MM01 / MM02 槓桿 ETF 收盤再平衡流量 ----------------
def rebal_flow(px, sym, sig_ret, idx, ths, cost_models, start, rf, short_rate, short_fee, prim_th):
    out = {"cells": []}
    x = sig_ret.reindex(idx)
    for th in ths:
        raw = pd.Series(0.0, index=idx)
        raw[x <= -th] = 1.0
        raw[x >= th] = -1.0
        for side in ("跌後買", "漲後空", "兩邊"):
            s = raw.clip(lower=0) if side == "跌後買" else raw.clip(upper=0) if side == "漲後空" else raw
            variants = {
                "收盤進→隔天開盤出": dict(dec_close=pd.DataFrame({sym: s}), dec_open=frame(idx, [sym], 0.0)),
                "收盤進→隔天收盤出": dict(dec_close=pd.DataFrame({sym: s})),
                "隔天開盤進→隔天收盤出（引擎約定）": dict(dec_open=pd.DataFrame({sym: s}), dec_close=frame(idx, [sym], 0.0)),
            }
            for vn, kw in variants.items():
                for cn, cst in cost_models.items():
                    mt, b = run(px, [sym], idx, start, cost=cst, rf=rf, short_rate=short_rate, short_fee=short_fee,
                                lim=DIR, **kw)
                    cell = {"th": th, "side": side, "variant": vn, "cost": cn, **brief(mt)}
                    out["cells"].append(cell)
                    if th == prim_th and side == "兩邊" and vn == "收盤進→隔天開盤出":
                        out.setdefault("primary", {})[cn] = mt
                        PRIM_R[f"{sym}-flow-{cn}"] = b.r
                    if th == prim_th and side == "跌後買" and vn == "收盤進→隔天開盤出":
                        out.setdefault("retail_long_only", {})[cn] = mt
                    if th == prim_th and side == "兩邊" and vn.startswith("隔天開盤進"):
                        out.setdefault("engine_convention", {})[cn] = mt
    # 延後一天（偷看檢查）：訊號多延一天
    s = pd.Series(0.0, index=idx); s[x <= -prim_th] = 1.0; s[x >= prim_th] = -1.0
    mt, _ = run(px, [sym], idx, start, cost=ZERO, rf=rf, short_rate=short_rate, lim=DIR,
                dec_close=pd.DataFrame({sym: s.shift(1).fillna(0)}), dec_open=frame(idx, [sym], 0.0))
    out["lag1_zero_cost"] = brief(mt)
    mt, _ = run(px, [sym], idx, start, cost=ZERO, rf=rf, short_rate=short_rate, lim=DIR,
                dec_close=pd.DataFrame({sym: s}), dec_open=frame(idx, [sym], 0.0))
    out["primary_zero_cost"] = brief(mt)
    # 事件統計：訊號日之後的隔夜／隔日盤中平均報酬
    d = px[sym].reindex(idx)
    on = (d.open.shift(-1) / d.close - 1)
    nx = (d.close.shift(-1) / d.open.shift(-1) - 1)
    m = idx >= start
    evs = {}
    for lab, cond in {"大跌日": x <= -prim_th, "大漲日": x >= prim_th, "其他日": x.abs() < prim_th}.items():
        for per, mask in {"all": m, "is": m & (idx < OOS), "oos": m & (idx >= OOS)}.items():
            c_ = cond & mask
            evs[f"{lab}|{per}"] = {"n": int(c_.sum()), "隔夜均%": round(float(on[c_].mean()) * 100, 3),
                                   "隔夜t": round(float(on[c_].mean() / on[c_].std() * np.sqrt(c_.sum())), 2) if c_.sum() > 2 else None,
                                   "隔日盤中均%": round(float(nx[c_].mean()) * 100, 3)}
    out["event_stats"] = evs
    return out


taiex_ret = TW["TAIEX"].close.pct_change()
RES["strategies"]["MM01"] = rebal_flow(TWX, "0050", taiex_ret, TWI[TWI >= "2015-12-01"], [0.01, 0.015, 0.02, 0.03],
                                       {"散戶ETF": TWC, "交易台期貨": FUT}, "2016-01-01", None, 0.015, 0.0008, 0.015)
qi = US["QQQ"].index[US["QQQ"].index >= "2010-02-11"]
RES["strategies"]["MM02_QQQ"] = rebal_flow(US, "QQQ", US["^NDX"].close.pct_change(), qi, [0.01, 0.02, 0.03, 0.04],
                                           {"美股ETF": USC, "交易台期貨": FUT}, "2010-03-11", RF, 0.0025, 0.0, 0.02)
si = US["SOXX"].index[US["SOXX"].index >= "2010-03-11"]
RES["strategies"]["MM02_SOXX"] = rebal_flow(US, "SOXX", US["SOXX"].close.pct_change(), si, [0.02, 0.03, 0.04, 0.05],
                                            {"美股ETF": USC, "交易台期貨": FUT}, "2010-04-12", RF, 0.0025, 0.0, 0.03)


# ---------------- MM03 波動耗損收割 ----------------
def decay(px, lev, und, k, band, cost, rf, short_rate, short_fee, start, reverse=False, unit=0.2):
    idx = px[lev].index.intersection(px[und].index)
    idx = idx[idx >= pd.Timestamp(start) - pd.Timedelta(days=5)]
    syms = [und, lev]
    tgt = np.array([k * unit, -unit]) * (-1.0 if reverse else 1.0)

    def policy(w, kk, fires):
        if np.abs(w).sum() < 1e-6:
            return tgt
        net = w[0] + k * w[1]
        if abs(net) > band or band == 0:
            if band > 0:
                fires["hedge"] += 1
            return tgt
        return None

    b, f = book(px, syms, idx, policy=policy, cost=cost, rf=rf, short_rate=short_rate, short_fee=short_fee, lim=MN,
                tol=0.0)
    b2, _ = book(px, syms, idx, policy=policy, cost=cost, rf=rf, short_rate=short_rate, short_fee=short_fee, lim=MN,
                 tol=0.0, cmult=2.0)
    mt = metrics(b, dict(f), start, b2)
    if rf is not None:
        mt["tbill"] = tbill(b.index[b.index >= start])
    return mt, b


m3 = {"cells": [], "primary": {}}
PAIRS3 = [("TQQQ", "QQQ", 3, "2010-03-11"), ("SOXL", "SOXX", 3, "2010-04-12"), ("UPRO", "SPY", 3, "2009-07-25"),
          ("QLD", "QQQ", 2, "2006-07-21"), ("SSO", "SPY", 2, "2006-07-21")]
for lev, und, k, st_ in PAIRS3:
    for band in (0, 0.025, 0.05, 0.10, 0.20):
        mt, b = decay(US, lev, und, k, band, USC, RF, 0.0025, 0.0, st_)
        m3["cells"].append({"pair": f"空{lev}/多{und}", "band": band, **brief(mt),
                            "gross": mt["avg_gross_when_in"], "rog": mt["ret_on_gross"]})
        if band == 0.05:
            m3["primary"][f"空{lev}/多{und}"] = mt
            PRIM_R[f"decay-{lev}"] = b.r
for rev in (False, True):
    for band in (0, 0.025, 0.05, 0.10, 0.20):
        mt, b = decay(TWX, "00631L", "0050", 2, band, TWC, None, 0.015, 0.0008, "2016-01-01", reverse=rev)
        nm = "MM03b 多00631L/空0050" if rev else "空00631L/多0050"
        m3["cells"].append({"pair": nm, "band": band, **brief(mt), "gross": mt["avg_gross_when_in"], "rog": mt["ret_on_gross"]})
        if band == 0.05:
            m3["primary"][nm] = mt
            PRIM_R[nm] = b.r
# 追蹤差統計：槓桿 ETF 年化報酬 − k×標的每日報酬複利（看耗損以外的常數項）
trk = {}
for lev, und, k, st_, px in [(a, b_, c_, d_, US) for a, b_, c_, d_ in PAIRS3] + [("00631L", "0050", 2, "2016-01-01", TWX)]:
    i_ = px[lev].index.intersection(px[und].index); i_ = i_[i_ >= st_]
    rl, ru = px[lev].close.reindex(i_).pct_change().dropna(), px[und].close.reindex(i_).pct_change().dropna()
    dd = rl - k * ru
    trk[f"{lev} − {k}×{und}"] = {"每日差年化%": round(float(dd.mean() * 252) * 100, 2),
                                 "IS": round(float(dd[dd.index < OOS].mean() * 252) * 100, 2),
                                 "OOS": round(float(dd[dd.index >= OOS].mean() * 252) * 100, 2),
                                 "每日差標準差%": round(float(dd.std()) * 100, 3)}
_i = TWI[TWI >= "2016-01-01"]
_d = TW["00631L"].close.reindex(_i).pct_change() - 2 * TW["TAIEX"].close.reindex(_i).pct_change()
_d50 = TW["0050"].close.reindex(_i).pct_change() - TW["TAIEX"].close.reindex(_i).pct_change()
for nm_, dd in {"00631L − 2×加權（不含息指數）": _d.dropna(), "0050（含息）− 加權（不含息）": _d50.dropna()}.items():
    trk[nm_] = {"每日差年化%": round(float(dd.mean() * 252) * 100, 2), "IS": round(float(dd[dd.index < OOS].mean() * 252) * 100, 2),
                "OOS": round(float(dd[dd.index >= OOS].mean() * 252) * 100, 2), "每日差標準差%": round(float(dd.std()) * 100, 3)}
m3["daily_tracking_diff"] = trk
RES["strategies"]["MM03"] = m3


# ---------------- MM04 折溢價代理（追蹤誤差反轉） ----------------
def hold_sig(sig, h, lag_from):
    """回傳：過去 [d-h+1 .. d-lag_from] 內最近一個非零訊號。"""
    s = sig.replace(0, np.nan)
    if lag_from == 0:
        return (s.ffill(limit=h - 1) if h > 1 else s).fillna(0.0)
    if h < 2:
        return pd.Series(0.0, index=sig.index)
    s1 = s.shift(1)
    return (s1.ffill(limit=h - 2) if h > 2 else s1).fillna(0.0)


def premium_proxy(px, lev, und, k, sig_und_close, start, cost, rf, short_rate, short_fee, wl, wu, extra_lag=0):
    idx = px[lev].index.intersection(px[und].index).intersection(sig_und_close.index)
    idx = idx[idx >= pd.Timestamp(start) - pd.Timedelta(days=150)]
    e = px[lev].close.reindex(idx).pct_change() - k * sig_und_close.reindex(idx).pct_change()
    z = e / e.rolling(60).std().shift(1)
    cells, prim = [], None
    for zt in (1.5, 2.0, 2.5):
        sig = pd.Series(0.0, index=idx); sig[z > zt] = -1.0; sig[z < -zt] = 1.0
        sig = sig.shift(extra_lag).fillna(0.0) if extra_lag else sig
        for h in (1, 3):
            for entry in ("當天收盤", "隔天開盤"):
                if entry == "當天收盤":
                    pc = hold_sig(sig, h, 0)
                    kw = dict(dec_close=pd.DataFrame({lev: pc * wl, und: -pc * wu}))
                else:
                    po, pc = hold_sig(sig, h, 0), hold_sig(sig, h, 1)
                    kw = dict(dec_open=pd.DataFrame({lev: po * wl, und: -po * wu}),
                              dec_close=pd.DataFrame({lev: pc * wl, und: -pc * wu}))
                mt, b = run(px, [lev, und], idx, start, cost=cost, rf=rf, short_rate=short_rate, short_fee=short_fee,
                            lim=MN, **kw)
                cells.append({"z": zt, "hold": h, "entry": entry, **brief(mt), "rog": mt["ret_on_gross"],
                              "n_sig": int((sig[idx >= start] != 0).sum())})
                if zt == 2.0 and h == 1 and entry == "隔天開盤":
                    prim = mt
                    PRIM_R[f"prem-{lev}"] = b.r
    return {"primary": prim, "cells": cells}


RES["strategies"]["MM04_TW"] = premium_proxy(TWX, "00631L", "0050", 2, TW["TAIEX"].close, "2016-01-01", TWC, None,
                                             0.015, 0.0008, 1 / 3, 2 / 3)
RES["strategies"]["MM04_US"] = premium_proxy(US, "TQQQ", "QQQ", 3, US["QQQ"].close, "2010-06-15", USC, RF, 0.0025, 0.0,
                                             0.25, 0.75)
RES["strategies"]["MM04_TW"]["lag1_cells"] = premium_proxy(TWX, "00631L", "0050", 2, TW["TAIEX"].close, "2016-01-01", TWC,
                                                           None, 0.015, 0.0008, 1 / 3, 2 / 3, extra_lag=1)["cells"]

# ---------------- MM05 隔夜／盤中 ----------------
m5 = {"cells": [], "primary": {}, "decomp": {}}
for sym, px, st_, rf, costs, sr, sf in [("0050", TWX, "2016-01-01", None, {"零成本": ZERO, "交易台期貨": FUT, "散戶": TWC}, 0.015, 0.0008),
                                        ("00631L", TWX, "2016-01-01", None, {"零成本": ZERO, "交易台期貨": FUT, "散戶": TWC}, 0.015, 0.0008)] + \
        [(s, US, "2001-01-01" if s not in ("TQQQ",) else "2010-03-11", RF, {"零成本": ZERO, "交易台期貨": FUT, "散戶": USC}, 0.0025, 0.0)
         for s in ("QQQ", "SPY", "IWM", "SOXX", "TQQQ")]:
    idx = px[sym].index
    idx = idx[idx >= pd.Timestamp(st_) - pd.Timedelta(days=5)]
    d = px[sym].reindex(idx)
    on, intra = (d.open / d.close.shift(1) - 1).dropna(), (d.close / d.open - 1).dropna()
    on, intra = on[on.index >= st_], intra[intra.index >= st_]
    dec = {}
    for per, f_ in {"all": lambda s: s, "is": lambda s: s[s.index < OOS], "oos": lambda s: s[s.index >= OOS]}.items():
        dec[per] = {"隔夜年化算術%": round(float(f_(on).mean() * 252) * 100, 1), "盤中年化算術%": round(float(f_(intra).mean() * 252) * 100, 1),
                    "隔夜波動%": round(float(f_(on).std() * np.sqrt(252)) * 100, 1), "盤中波動%": round(float(f_(intra).std() * np.sqrt(252)) * 100, 1)}
    m5["decomp"][sym] = dec
    one, zero = frame(idx, [sym], 1.0), frame(idx, [sym], 0.0)
    for seg, kw in {"隔夜": dict(dec_close=one, dec_open=zero), "盤中": dict(dec_open=one, dec_close=zero)}.items():
        for cn, cst in costs.items():
            mt, b = run(px, [sym], idx, st_, cost=cst, rf=None, short_rate=sr, short_fee=sf, lim=DIR, **kw)
            m5["cells"].append({"sym": sym, "seg": seg, "cost": cn, **brief(mt)})
            if seg == "隔夜" and cn == "交易台期貨" and sym in ("0050", "QQQ"):
                m5["primary"][sym] = mt
                PRIM_R[f"overnight-{sym}"] = b.r
        # 不套風控的零成本（看風控本身的影響）
        mt, _ = run(px, [sym], idx, st_, cost=ZERO, rf=None, lim=dict(day=9, cool=0, month=9, gross=1.0), **kw)
        m5["cells"].append({"sym": sym, "seg": seg, "cost": "零成本、無風控", **brief(mt)})
RES["strategies"]["MM05"] = m5

# ---------------- MM06 0050 除息日 ----------------
m6 = {"cells": [], "events": []}
idx6 = TWI[TWI >= "2015-12-01"]
div = CA[(CA.stock_id == "0050") & (CA.kind == "dividend") & (CA.date >= "2016-01-01")]
raw50 = RAW[RAW.stock_id == "0050"].set_index("date").sort_index()
pos = {d: idx6.get_loc(d) for d in div.date if d in idx6}
for r_ in div.itertuples():
    if r_.date not in raw50.index:
        continue
    i = raw50.index.get_loc(r_.date)
    fut_ = raw50.iloc[i:i + 250]
    fill = np.argmax((fut_.close >= r_.before_price).values) if (fut_.close >= r_.before_price).any() else None
    # 分割後的日期 before_price 已是新價，直接比
    m6["events"].append({"date": str(r_.date.date()), "yield%": round((r_.before_price - r_.after_price) / r_.before_price * 100, 2),
                         "open_vs_ref%": round((raw50.open.iloc[i] / r_.after_price - 1) * 100, 2),
                         "close_vs_ref%": round((raw50.close.iloc[i] / r_.after_price - 1) * 100, 2),
                         "taiex_day%": round(float(taiex_ret.get(r_.date, np.nan)) * 100, 2),
                         "fill_days": int(fill) if fill is not None else None})
ev_ = pd.DataFrame(m6["events"])
m6["event_summary"] = {"n": len(ev_), "開盤相對參考價均%": round(float(ev_["open_vs_ref%"].mean()), 3),
                       "收盤相對參考價均%": round(float(ev_["close_vs_ref%"].mean()), 3),
                       "收盤相對參考價−加權當日均%": round(float((ev_["close_vs_ref%"] - ev_["taiex_day%"]).mean()), 3),
                       "收盤超額t": round(float((ev_["close_vs_ref%"] - ev_["taiex_day%"]).mean() / (ev_["close_vs_ref%"] - ev_["taiex_day%"]).std() * np.sqrt(len(ev_))), 2),
                       "填息天數中位": float(ev_.fill_days.median()), "20天內填息比例%": round(float((ev_.fill_days <= 20).mean()) * 100, 0)}
for ent in (1, 5):
    for ex in ("D開盤", "D收盤", "D+5收盤"):
        for hedged in (True, False):
            tgt = np.array([1.0, -0.5]) if hedged else np.array([1.0, 0.0])
            do, dc = frame(idx6, ["0050", "00631L"]), frame(idx6, ["0050", "00631L"])
            for d, p in pos.items():
                do.iloc[p - ent - 1] = tgt
                if ex == "D開盤":
                    do.iloc[p - 1] = 0.0
                elif ex == "D收盤":
                    dc.iloc[p] = 0.0
                elif p + 5 < len(idx6):
                    dc.iloc[p + 5] = 0.0
            lim = dict(MN, gross=1.0) if hedged else DIR
            mt, b = run(TWX, ["0050", "00631L"], idx6, "2016-01-01", cost=TWC, short_rate=0.015, short_fee=0.0008,
                        lim=lim, dec_open=do, dec_close=dc)
            # 每次事件的報酬
            eq = (1 + b.r).cumprod()
            per = []
            for d, p in pos.items():
                a, z_ = p - ent - 1, min(p + 6, len(idx6) - 1)
                per.append(eq.iloc[z_] / eq.iloc[a] - 1)
            per = np.array(per)
            m6["cells"].append({"entry": f"D-{ent}開盤", "exit": ex, "hedged": hedged, **brief(mt),
                                "n": len(per), "每次均%": round(float(per.mean()) * 100, 3),
                                "勝率%": round(float((per > 0).mean()) * 100, 0),
                                "t": round(float(per.mean() / per.std() * np.sqrt(len(per))), 2) if per.std() > 0 else None})
            if ent == 1 and ex == "D收盤" and hedged:
                m6["primary"] = mt
                b0, _ = book(TWX, ["0050", "00631L"], idx6, cost=ZERO, short_rate=0.0, lim=lim, dec_open=do, dec_close=dc)
                eq0_ = (1 + b0.r).cumprod()
                p0 = np.array([eq0_.iloc[min(p + 6, len(idx6) - 1)] / eq0_.iloc[p - ent - 1] - 1 for p in pos.values()])
                m6["primary_zero_cost_per_event"] = {"每次均%": round(float(p0.mean()) * 100, 3), "勝率%": round(float((p0 > 0).mean()) * 100, 0),
                                                     "t": round(float(p0.mean() / p0.std() * np.sqrt(len(p0))), 2)}
RES["strategies"]["MM06"] = m6

# ---------------- MM07 月底股債再平衡 ----------------
m7 = {"cells": []}
i7 = US["SPY"].index.intersection(US["TLT"].index)
i7 = i7[i7 >= "2002-08-01"]
spy, tlt = US["SPY"].close.reindex(i7), US["TLT"].close.reindex(i7)
per_ = i7.to_period("M")
months = sorted(set(per_))[1:-1]   # 去掉第一個（沒有上月底）和最後一個（未完整）月
for th in (0.0, 0.02, 0.04):
    for win in (3, 5):
        for qonly in (False, True):
            for legs in ("SPY/TLT", "只SPY"):
                if legs == "只SPY" and not (win == 5 and not qonly):
                    continue
                do, dc = frame(i7, ["SPY", "TLT"]), frame(i7, ["SPY", "TLT"])
                ntr = 0
                for mth in months:
                    if qonly and mth.month % 3 != 0:
                        continue
                    locs = np.where(per_ == mth)[0]
                    if len(locs) < win + 3:
                        continue
                    dpos, last, prev = locs[-(win + 1)], locs[-1], locs[0] - 1
                    d_ = (spy.iloc[dpos] / spy.iloc[prev]) - (tlt.iloc[dpos] / tlt.iloc[prev])
                    if abs(d_) <= th:
                        continue
                    sgn = -1.0 if d_ > 0 else 1.0
                    do.iloc[dpos] = [0.5 * sgn, -0.5 * sgn if legs == "SPY/TLT" else 0.0]
                    dc.iloc[last] = 0.0
                    ntr += 1
                mt, b = run(US, ["SPY", "TLT"], i7, "2002-09-01", cost=USC, rf=RF, short_rate=0.0025, lim=MN,
                            dec_open=do, dec_close=dc)
                m7["cells"].append({"th": th, "window": win, "quarter_only": qonly, "legs": legs, "n_trades": ntr, **brief(mt),
                                    "rog": mt["ret_on_gross"]})
                if th == 0.0 and win == 5 and not qonly and legs == "SPY/TLT":
                    m7["primary"] = mt
                    PRIM_R["monthend"] = b.r
RES["strategies"]["MM07"] = m7


# ---------------- MM08 近似替代品配對 ----------------
PAIRS8 = [("SPY", "RSP"), ("SOXX", "SMH"), ("IWM", "MDY"), ("QQQ", "XLK"), ("DIA", "SPY")]
i8 = None
for a, b_ in PAIRS8:
    for s in (a, b_):
        i8 = US[s].index if i8 is None else i8.intersection(US[s].index)
i8 = i8[i8 >= "2002-10-01"]


def pair_state(a, b_, L, zt, idx, zstop=4.0, maxhold=20):
    s = np.log(US[a].close.reindex(idx) / US[b_].close.reindex(idx))
    z = ((s - s.rolling(L).mean().shift(1)) / s.rolling(L).std().shift(1)).values
    st, days, locked, out = 0, 0, False, np.zeros(len(idx))
    nstop = 0
    for i, zi in enumerate(z):
        if np.isnan(zi):
            continue
        if st == 0:
            if locked and abs(zi) < zt:
                locked = False
            if not locked:
                if zi > zt:
                    st, days = -1, 0
                elif zi < -zt:
                    st, days = 1, 0
        else:
            days += 1
            if abs(zi) > zstop:
                st, locked = 0, True; nstop += 1
            elif (st == 1 and zi >= 0) or (st == -1 and zi <= 0) or days >= maxhold:
                st = 0
        out[i] = st
    return pd.Series(out, index=idx), nstop


m8 = {"cells": [], "per_pair": {}}
syms8 = sorted({s for p in PAIRS8 for s in p})
for L in (20, 60, 120):
    for zt in (1.5, 2.0, 2.5):
        W = frame(i8, syms8, 0.0)
        stops = 0
        for a, b_ in PAIRS8:
            stt, ns = pair_state(a, b_, L, zt, i8)
            W[a] += stt * 0.10; W[b_] -= stt * 0.10; stops += ns
        mt, b = run(US, syms8, i8, "2003-06-01", cost=USC, rf=RF, short_rate=0.0025, lim=MN, dec_open=W)
        m8["cells"].append({"L": L, "z": zt, **brief(mt), "gross": mt["avg_gross_when_in"], "rog": mt["ret_on_gross"], "z_stops": stops})
        if L == 60 and zt == 2.0:
            m8["primary"] = mt; m8["primary"]["z_stops"] = stops
            PRIM_R["pairs"] = b.r
            Wl = W.shift(1).fillna(0.0)
            mt_l, _ = run(US, syms8, i8, "2003-06-01", cost=USC, rf=RF, short_rate=0.0025, lim=MN, dec_open=Wl)
            m8["lag1"] = brief(mt_l)
for a, b_ in PAIRS8:
    stt, ns = pair_state(a, b_, 60, 2.0, i8)
    W = frame(i8, [a, b_], 0.0); W[a] = stt * 0.5; W[b_] = -stt * 0.5
    mt, _ = run(US, [a, b_], i8, "2003-06-01", cost=USC, rf=RF, short_rate=0.0025, lim=MN, dec_open=W)
    m8["per_pair"][f"{a}/{b_}（各50%）"] = {**brief(mt), "rog": mt["ret_on_gross"], "z_stops": ns}
RES["strategies"]["MM08"] = m8

# ---------------- MM09 類股籃子 vs SPY ----------------
SEC = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
i9 = US["SPY"].index
for s in SEC:
    i9 = i9.intersection(US[s].index)
i9 = i9[i9 >= "1999-06-01"]
Rs = pd.DataFrame({s: US[s].close.reindex(i9).pct_change() for s in SEC}).fillna(0.0)
ry = US["SPY"].close.reindex(i9).pct_change().fillna(0.0)
Wb = np.full((len(i9), len(SEC)), np.nan)
X, y = Rs.values, ry.values
for i in range(251, len(i9)):
    Wb[i] = np.linalg.lstsq(X[i - 250:i], y[i - 250:i], rcond=None)[0]
e9 = pd.Series(y - np.nansum(Wb * X, axis=1), index=i9).where(~np.isnan(Wb[:, 0]))
c5 = e9.rolling(5).sum()
z9 = c5 / c5.rolling(250).std().shift(1)
Wn = pd.DataFrame(Wb, index=i9, columns=SEC)
Wn = Wn.div(Wn.sum(axis=1), axis=0)
m9 = {"cells": [], "weights_check": {"負權重日數比例%": round(float((Wb[251:] < 0).any(axis=1).mean()) * 100, 1),
                                     "權重和平均": round(float(np.nansum(Wb[251:], axis=1).mean()), 3),
                                     "殘差每日標準差%": round(float(e9.std()) * 100, 3)}}
for zt in (1.5, 2.0, 2.5):
    sig = pd.Series(0.0, index=i9); sig[z9 > zt] = -1.0; sig[z9 < -zt] = 1.0
    for h in (1, 5, 10):
        po, pc = hold_sig(sig, h, 0), hold_sig(sig, h, 1)
        do = Wn.mul(-po * 0.5, axis=0).fillna(0.0); do["SPY"] = po * 0.5
        dc = Wn.mul(-pc * 0.5, axis=0).fillna(0.0); dc["SPY"] = pc * 0.5
        mt, b = run(US, SEC + ["SPY"], i9, "2001-01-01", cost=USC, rf=RF, short_rate=0.0025, lim=MN, dec_open=do, dec_close=dc)
        m9["cells"].append({"z": zt, "hold": h, **brief(mt), "rog": mt["ret_on_gross"]})
        if zt == 2.0 and h == 5:
            m9["primary"] = mt
            PRIM_R["basket"] = b.r
            mt0, _ = run(US, SEC + ["SPY"], i9, "2001-01-01", cost=ZERO, rf=None, short_rate=0.0, lim=MN, dec_open=do, dec_close=dc)
            m9["primary_zero_cost"] = brief(mt0)
RES["strategies"]["MM09"] = m9

# ---------------- MM10 ADR 隔夜訊號 → 0050 盤中 ----------------
m10 = {"cells": []}
i10 = TWI[TWI >= "2015-12-01"]
for src in ("TSM", "^SOX"):
    u = USX[src].adj_close.pct_change().dropna().rename("u").reset_index().rename(columns={"date": "usd"})
    t = pd.DataFrame({"twd": i10})
    mrg = pd.merge_asof(t, u, left_on="twd", right_on="usd", allow_exact_matches=False)
    mrg.loc[mrg.usd == mrg.usd.shift(1), "u"] = 0.0     # 同一個美股日不重複用
    usig = pd.Series(mrg.u.values, index=i10)           # 可用於 D 日開盤
    assert (mrg.usd.dropna() < mrg.twd[mrg.usd.notna()]).all()
    for th in (0.02, 0.03, 0.04):
        for mode in ("反轉", "順勢"):
            s = pd.Series(0.0, index=i10); s[usig >= th] = -1.0; s[usig <= -th] = 1.0
            if mode == "順勢":
                s = -s
            do = pd.DataFrame({"0050": s.shift(-1)})    # 列＝前一個台股交易日；隔天（D）開盤成交
            for cn, cst in {"散戶ETF": TWC, "交易台期貨": FUT}.items():
                mt, b = run(TWX, ["0050"], i10, "2016-01-01", cost=cst, short_rate=0.015, short_fee=0.0008, lim=DIR,
                            dec_open=do.fillna(0.0), dec_close=frame(i10, ["0050"], 0.0))
                m10["cells"].append({"src": src, "th": th, "mode": mode, "cost": cn, **brief(mt)})
                if src == "TSM" and th == 0.03 and mode == "反轉":
                    m10.setdefault("primary", {})[cn] = mt
    # 統計：美股訊號 vs 0050 跳空與盤中
    d = TW["0050"].reindex(i10)
    gap, intra = d.open / d.close.shift(1) - 1, d.close / d.open - 1
    m_ = i10 >= "2016-01-01"
    m10.setdefault("stats", {})[src] = {
        "跳空對訊號相關": round(float(np.corrcoef(usig[m_].fillna(0), gap[m_].fillna(0))[0, 1]), 3),
        "盤中對訊號相關": round(float(np.corrcoef(usig[m_].fillna(0), intra[m_].fillna(0))[0, 1]), 3),
        "訊號≥+3%後盤中均%": round(float(intra[m_ & (usig >= 0.03)].mean()) * 100, 3), "n+": int((m_ & (usig >= 0.03)).sum()),
        "訊號≤-3%後盤中均%": round(float(intra[m_ & (usig <= -0.03)].mean()) * 100, 3), "n-": int((m_ & (usig <= -0.03)).sum())}
RES["strategies"]["MM10"] = m10

# 自我檢查：用這裡的帳本模擬重做兩個基準，應該和 engine.evaluate 幾乎一樣
NOLIM = dict(day=9, cool=0, month=9, gross=1.0)
_s = latch(TAIEX > sma(TAIEX, 200) * 1.02, TAIEX < sma(TAIEX, 200) * 0.98)
b_, _ = book(TWX, ["0050", "00631L"], TWI, dec_open=pd.DataFrame({"0050": (~_s).astype(float), "00631L": _s.astype(float)}),
             cost=TWC, short_rate=0.0, lim=NOLIM, tol=0.5)
RES["selfcheck"] = {"網站規則（帳本模擬）": st3(b_.r[b_.index >= "2016-01-01"]),
                    "網站規則（engine）": RES["baselines"]["TW 2016起｜網站台股規則（加權200MA±2%→00631L/0050）"]["all"]}
b_, _ = book(US, ["QQQ"], Q.index[Q.index >= "2000-01-01"], dec_open=pd.DataFrame({"QQQ": (Q.close > sma(Q.close, 200)).astype(float)}),
             cost=USC, rf=RF, lim=NOLIM)
RES["selfcheck"]["QQQ 200日線（帳本模擬）"] = st3(b_.r[b_.index >= "2001-01-01"])
RES["selfcheck"]["QQQ 200日線（engine）"] = RES["baselines"]["US 2001-01起｜QQQ 200日線"]["all"]

# 主要版之間的相關（月報酬）
pr = pd.DataFrame({k: (1 + v).groupby(v.index.to_period("M")).prod() - 1 for k, v in PRIM_R.items()})
RES["primary_monthly_corr"] = json.loads(pr.corr().round(2).to_json())

Path(OUT).write_text(json.dumps(RES, ensure_ascii=False, indent=1, default=lambda o: None if isinstance(o, float) and np.isnan(o) else float(o)))
print("ok", len(json.dumps(RES)))
