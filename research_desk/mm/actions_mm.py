"""ETF 造市／套利交易台：需要全市場研究資料庫的部分（MA1–MA4）。規則見 SPEC.md。
只在 GitHub Actions 讀加密研究資料庫跑；只輸出彙總數字，不輸出個股價格明細。
用法：python research_desk/mm/actions_mm.py <twswing.sqlite> <repo_root> <out.json>
"""
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mmlib import DIR, MN, OOS, book, metrics  # noqa: E402

DB, REPO, OUT = sys.argv[1:4]
BUY = 0.001425 * 0.6 + 0.001
SELL = 0.001425 * 0.6 + 0.003 + 0.001
ETF_BUY, ETF_SELL = 0.001425 * 0.6 + 0.001, 0.001425 * 0.6 + 0.001 + 0.001
START = "2016-01-01"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, open, close, turnover FROM prices WHERE date >= '2015-01-01'", c, parse_dates=["date"])
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}") | (p.stock_id == "0050")]
ca = pd.read_sql("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions", c, parse_dates=["date"])
ca = ca[(ca.before_price > 0) & (ca.after_price > 0)]
try:
    usp = pd.read_sql("SELECT stock_id, date, close, adj_close FROM us_prices WHERE stock_id='TSM'", c, parse_dates=["date"])
except Exception:
    usp = pd.DataFrame()
if len(usp) < 100:
    u_ = pd.read_csv(f"{REPO}/data/market/us_prices.csv", parse_dates=["date"])
    usp = u_[u_.stock_id == "TSM"]

piv = lambda col: p.pivot(index="date", columns="stock_id", values=col)  # noqa: E731
C, O, TV = piv("close"), piv("open"), piv("turnover")
idx = C.index
F = pd.DataFrame(1.0, index=idx, columns=C.columns)
for r in ca[ca.stock_id.isin(C.columns)].itertuples():
    ratio = r.after_price / r.before_price
    if 0.05 < ratio < 20:
        F.loc[F.index < r.date, r.stock_id] *= ratio
AC, AO = C * F, O * F
AO = AO.where(AO > 0).fillna(AC.shift(1))
stocks = [s for s in C.columns if s != "0050"]
liq = TV.rolling(60, min_periods=40).mean()
s_ = pd.Series(idx, index=idx)
ME = (s_.groupby(idx.to_period("M")).cumcount(ascending=False) == 0).values
_um = pd.DataFrame(np.nan, index=idx, columns=C.columns)
_top50 = pd.DataFrame(np.nan, index=idx, columns=C.columns)
for d in idx[ME]:
    l_ = liq.loc[d, stocks].dropna()
    l_ = l_[C.loc[d, l_.index].notna()]
    _um.loc[d] = 0.0; _um.loc[d, l_.nlargest(300).index] = 1.0
    _top50.loc[d] = 0.0; _top50.loc[d, l_.nlargest(50).index] = 1.0
U_MASK = _um.ffill().fillna(0.0).astype(bool)
TOP50 = _top50.ffill().fillna(0.0).astype(bool)
PX = {s: pd.DataFrame({"open": AO[s], "close": AC[s]}) for s in C.columns}
RES = {"meta": {"days": int(len(idx)), "first": str(idx[0].date()), "last": str(idx[-1].date()), "n_stocks": len(stocks)}}


def brief(mt):
    g = lambda k, f: (mt[k] or {}).get(f) if mt.get(k) else None  # noqa: E731
    return {"cagr": g("all", "cagr"), "mdd": g("all", "mdd"), "sharpe": g("all", "sharpe"), "is": g("is", "cagr"),
            "oos": g("oos", "cagr"), "cost2x": mt.get("cagr_cost2x"), "tpy": mt.get("trades_per_year"),
            "tim": mt.get("time_in_market"), "gross": mt.get("avg_gross_when_in"), "rog": mt.get("ret_on_gross"),
            "var95": mt.get("var95_1d"), "var95_in": mt.get("var95_1d_in_market"), "worst_month": mt.get("worst_month"),
            "fires": mt.get("risk_fires")}


def run(syms, do, dc, lim, cost, tol=0.01):
    kw = dict(dec_open=do, dec_close=dc, cost=cost, short_rate=0.015, short_fee=0.0008, lim=lim, tol=tol)
    b, f = book(PX, syms, idx, **kw)
    b2, _ = book(PX, syms, idx, **{**kw, "cmult": 2.0})
    return metrics(b, f, START, b2), b


# 基準
b, _ = book(PX, ["0050"], idx, dec_open=pd.DataFrame({"0050": 1.0}, index=idx), cost=(ETF_BUY, ETF_SELL),
            lim=dict(day=9, cool=0, month=9, gross=1.0))
RES["baseline_0050"] = brief(metrics(b, None, START))

# ---------------- 除息事件 ----------------
pos = {d: i for i, d in enumerate(idx)}
ev = ca[(ca.kind == "dividend") & ca.stock_id.isin(stocks) & ca.date.isin(idx) & (ca.date >= START)].copy()
ev["i"] = ev.date.map(pos)
ev = ev[ev.i >= 15]
Cv, Ov, ACv, AOv = C.values, O.values, AC.values, AO.values
col = {s: j for j, s in enumerate(C.columns)}
rows = []
for r in ev.itertuples():
    j, i = col[r.stock_id], r.i
    c2 = Cv[i - 2, j]
    if not (c2 > 0) or not (0.8 < r.after_price / r.before_price < 1.0):
        continue
    rows.append((r.stock_id, i, (r.before_price - r.after_price) / c2, bool(U_MASK.values[i - 2, j]), bool(U_MASK.values[i - 11, j])))
EV = pd.DataFrame(rows, columns=["sid", "i", "yld", "in_u", "in_u11"])
RES["dividend_events"] = {"n_all": int(len(EV)), "n_in_universe": int(EV.in_u.sum()),
                          "n_yield_ge2": int((EV.in_u & (EV.yld >= 0.02)).sum()), "n_yield_ge4": int((EV.in_u & (EV.yld >= 0.04)).sum())}

# 事件統計（零成本、還原價，扣 0050 同期間報酬）
j50 = col["0050"]


def ev_stat(E, a_off, a_px, b_off, b_px):
    out = []
    for r in E.itertuples():
        j, ia, ib = col[r.sid], r.i + a_off, r.i + b_off
        if ib >= len(idx) or ia < 1:
            continue
        pa = (AOv if a_px == "o" else ACv)[ia, j]; pb = (AOv if b_px == "o" else ACv)[ib, j]
        ha = (AOv if a_px == "o" else ACv)[ia, j50]; hb = (AOv if b_px == "o" else ACv)[ib, j50]
        if pa > 0 and pb > 0:
            out.append((r.i, pb / pa - 1, hb / ha - 1))
    x = pd.DataFrame(out, columns=["i", "r", "h"])
    x["ex"] = x.r - x.h
    dm = x.groupby("i").ex.mean()      # 同一天的事件先平均，再算 t（避免同日事件當成獨立樣本）
    f = lambda s: {"n": int(len(s)), "均%": round(float(s.mean()) * 100, 3),  # noqa: E731
                   "t": round(float(s.mean() / s.std() * np.sqrt(len(s))), 2) if len(s) > 2 and s.std() > 0 else None}
    isd = dm[dm.index < pos_oos]
    return {"事件數": int(len(x)), "原始均%": round(float(x.r.mean()) * 100, 3), "超額（扣0050）按日平均": f(dm),
            "IS": f(isd), "OOS": f(dm[dm.index >= pos_oos]), "勝率%": round(float((x.ex > 0).mean()) * 100, 1)}


pos_oos = int(np.searchsorted(idx, pd.Timestamp(OOS)))
E2, E4 = EV[EV.in_u & (EV.yld >= 0.02)], EV[EV.in_u & (EV.yld >= 0.04)]
WIN = {"D-1開盤→D開盤（跨除息一夜）": (-1, "o", 0, "o"), "D-1收盤→D開盤（除息跳空）": (-1, "c", 0, "o"),
       "D開盤→D收盤（除息日盤中）": (0, "o", 0, "c"), "D-1開盤→D收盤": (-1, "o", 0, "c"), "D-1開盤→D+5收盤": (-1, "o", 5, "c"),
       "D-10開盤→D-1開盤（息前）": (-10, "o", -1, "o"), "D收盤→D+20收盤（息後）": (0, "c", 20, "c")}
RES["dividend_event_stats"] = {f"殖利率≥{nm}": {k: ev_stat(E, *w) for k, w in WIN.items()} for nm, E in (("2%", E2), ("4%", E4))}


def div_book(E, first_off, last_off, exit_at_open, hedged, name):
    """持有的交易日＝[D+first_off .. D+last_off]；exit_at_open＝在 last_off 的下一個交易日開盤出，否則 last_off 當天收盤出。
    每檔 5%、最多 20 檔（進場日額滿就不進，殖利率高的先）。"""
    n = len(idx)
    cnt = np.zeros(n, int)
    names = sorted(E.sid.unique())
    cj = {s: k for k, s in enumerate(names)}
    HO = np.zeros((n, len(names) + 1)); HC = np.zeros((n, len(names) + 1))
    skipped = 0
    E = E.assign(e=E.i + first_off).sort_values(["e", "yld"], ascending=[True, False])
    for r in E.itertuples():
        a, z = r.i + first_off, r.i + last_off
        if a < 1 or z >= n - 1:
            continue
        if cnt[a] >= 20 or HO[a:z + 1, cj[r.sid]].any():
            skipped += 1
            continue
        cnt[a:z + 1] += 1
        HO[a:z + 1, cj[r.sid]] = 0.05
        HC[a:(z + 1 if exit_at_open else z), cj[r.sid]] = 0.05
    if hedged:
        HO[:, -1] = -HO[:, :-1].sum(axis=1); HC[:, -1] = -HC[:, :-1].sum(axis=1)
    syms = names + ["0050"]
    do = pd.DataFrame(HO, index=idx, columns=syms).shift(-1).fillna(0.0)   # 列 d ＝ d+1 開盤後的目標
    dc = pd.DataFrame(HC, index=idx, columns=syms)
    cost = {s: (BUY, SELL) for s in names}; cost["0050"] = (ETF_BUY, ETF_SELL)
    lim = dict(MN, gross=2.0) if hedged else DIR
    mt, b = run(syms, do, dc, lim, cost)
    o = brief(mt); o["skipped_full"] = skipped; o["name"] = name
    return o


cells = []
for ynm, E in (("≥2%", E2), ("≥4%", E4)):
    for exn, (lo, eo) in {"D開盤": (-1, True), "D收盤": (0, False), "D+5收盤": (5, False)}.items():
        for hedged in (True, False):
            o = div_book(E, -1, lo, eo, hedged, f"MA1 殖利率{ynm} D-1開盤→{exn} {'空0050避險' if hedged else '不避險'}")
            cells.append(o)
RES["MA1"] = {"primary": next(x for x in cells if x["name"] == "MA1 殖利率≥2% D-1開盤→D收盤 空0050避險"), "cells": cells}
cells = []
for ynm, E in (("≥2%", EV[EV.in_u11 & (EV.yld >= 0.02)]), ("≥4%", EV[EV.in_u11 & (EV.yld >= 0.04)])):
    for hedged in (True, False):
        cells.append(div_book(E, -10, -2, True, hedged, f"MA2 殖利率{ynm} D-10開盤→D-1開盤 {'空0050避險' if hedged else '不避險'}"))
RES["MA2"] = {"primary": cells[0], "cells": cells,
              "note": "殖利率用 D-2 收盤算；D-11 決定時用的是已公告的股息金額，但分母晚了 9 天（影響篩選門檻附近的少數事件）"}

# ---------------- MA3 台積電 ADR 溢價 → 2330 ----------------
if "2330" in C.columns and len(usp) > 300:
    fx = pd.read_csv(f"{REPO}/research_new/data/usdtwd.csv", parse_dates=["observation_date"]).rename(
        columns={"observation_date": "date", "DEXTAUS": "fx"}).dropna().sort_values("date")
    u = usp.sort_values("date")[["date", "close"]].rename(columns={"date": "usd", "close": "tsm"})
    u = pd.merge_asof(u, fx, left_on="usd", right_on="date").drop(columns="date")
    t = pd.DataFrame({"twd": idx})
    m = pd.merge_asof(t, u, left_on="twd", right_on="usd", allow_exact_matches=False)
    assert (m.usd.dropna() < m.twd[m.usd.notna()]).all()
    implied = pd.Series((m.tsm * m.fx / 5).values, index=idx)
    g = implied / C["2330"].shift(1) - 1                       # D 開盤前可知
    z = (g - g.rolling(60).mean().shift(1)) / g.rolling(60).std().shift(1)
    fresh = pd.Series((m.usd != m.usd.shift(1)).values, index=idx)
    gs = g[idx >= START]
    RES["MA3"] = {"cells": [], "premium_stats": {"平均溢價%": round(float(gs.mean()) * 100, 2), "IS": round(float(gs[gs.index < OOS].mean()) * 100, 2),
                                                 "OOS": round(float(gs[gs.index >= OOS].mean()) * 100, 2), "標準差%": round(float(gs.std()) * 100, 2)}}
    d2 = PX["2330"]
    gap, intra = d2.open / d2.close.shift(1) - 1, d2.close / d2.open - 1
    mk = (idx >= START) & z.notna().values
    RES["MA3"]["premium_stats"].update({"z對2330跳空相關": round(float(np.corrcoef(z[mk], gap[mk].fillna(0))[0, 1]), 3),
                                        "z對2330盤中相關": round(float(np.corrcoef(z[mk], intra[mk].fillna(0))[0, 1]), 3)})
    for zt in (1.0, 1.5, 2.0):
        sig = pd.Series(0.0, index=idx); sig[(z > zt) & fresh] = 1.0; sig[(z < -zt) & fresh] = -1.0
        s0 = sig.replace(0, np.nan)
        for exn in ("D收盤", "D+1開盤", "D+5收盤"):
            if exn == "D收盤":
                ho, hc = sig, sig * 0
            elif exn == "D+1開盤":
                ho, hc = sig, sig
            else:
                ho, hc = s0.ffill(limit=5).fillna(0.0), s0.ffill(limit=4).fillna(0.0)
            for hedged in (False, True):
                w1, w2 = (0.5, -0.5) if hedged else (1.0, 0.0)
                do = pd.DataFrame({"2330": ho * w1, "0050": ho * w2}).shift(-1).fillna(0.0)
                dc = pd.DataFrame({"2330": hc * w1, "0050": hc * w2})
                mt, b = run(["2330", "0050"], do, dc, MN if hedged else DIR, {"2330": (BUY, SELL), "0050": (ETF_BUY, ETF_SELL)})
                o = brief(mt); o.update({"z": zt, "exit": exn, "hedged": hedged, "n_sig": int((sig[idx >= START] != 0).sum())})
                RES["MA3"]["cells"].append(o)
                if zt == 1.5 and exn == "D收盤" and not hedged:
                    RES["MA3"]["primary"] = o
                    kw = dict(dec_open=do, dec_close=dc, cost=(0.0, 0.0), short_rate=0.0, lim=DIR)
                    b0, f0 = book(PX, ["2330", "0050"], idx, **kw)
                    RES["MA3"]["primary_zero_cost"] = brief(metrics(b0, f0, START))
else:
    RES["MA3"] = {"error": "缺 2330 或 TSM 資料"}

# ---------------- MA4 大型股隔夜／盤中 ----------------
on = (AO / AC.shift(1) - 1)
intra = (AC / AO - 1)
mask = TOP50.shift(1).fillna(False).astype(bool)        # 前一天已知的名單
ron = on.where(mask).mean(axis=1)[idx >= START].dropna()
rin = intra.where(mask).mean(axis=1)[idx >= START].dropna()
f4 = lambda s: {"年化算術%": round(float(s.mean() * 252) * 100, 1), "波動%": round(float(s.std() * np.sqrt(252)) * 100, 1),  # noqa: E731
                "t": round(float(s.mean() / s.std() * np.sqrt(len(s))), 2)}
RES["MA4"] = {seg: {"all": f4(s), "is": f4(s[s.index < OOS]), "oos": f4(s[s.index >= OOS]),
                    "含個股來回成本後年化算術%": round(float((s.mean() - BUY - SELL) * 252) * 100, 1)}
              for seg, s in (("隔夜", ron), ("盤中", rin))}

Path(OUT).write_text(json.dumps(RES, ensure_ascii=False, indent=1, default=float))
print("ok")
