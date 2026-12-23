"""自營部交易台：需要全市場台股個股資料庫的策略（SPEC §3：A1～A8），只在 GitHub Actions 跑。

用法：python -I research_desk/prop/actions_prop.py <twswing.sqlite> <repo_root> <out.json>
只輸出彙總數字（年化、跌幅、Sharpe、次數…），不輸出任何個股代號或價格明細。

時點（防偷看未來，SPEC §1.1）
- 價格：第 t 天收盤後決定 → OT[t+1]（t+1 開盤成交）。A7a 是唯一的收盤成交（上限版，有偏誤）。
- 三大法人：第 t 天資料在收盤後才公布 → 最早 t+1 開盤。
- 月營收：只在「該月第一個日期 ≥ 11 日的交易日」收盤當作已知 → 隔天開盤。
- 除息日：假設 15 個交易日前已公告（A8）。
"""
import gc
import json
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

DB, REPO, OUT = sys.argv[1], Path(sys.argv[2]).resolve(), sys.argv[3]
sys.path.insert(0, str(REPO / "research_traders"))
sys.path.insert(0, str(REPO / "research_desk" / "prop"))
from engine import latch, load_tw, sma  # noqa: E402
import deskrisk as dk  # noqa: E402

T0 = time.time()
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, open, high, low, close, turnover FROM prices WHERE date >= '2014-06-01'", con,
                parse_dates=["date"])
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}")]
ca = pd.read_sql("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions", con, parse_dates=["date"])
ca = ca[(ca.before_price > 0) & (ca.after_price > 0)]
inst = pd.read_sql("SELECT stock_id, date, foreign_net, trust_net, dealer_net FROM institutional", con, parse_dates=["date"])
rev = pd.read_sql("SELECT stock_id, date, revenue_year, revenue_month, revenue FROM month_revenue", con, parse_dates=["date"])
con.close()

piv = lambda df, col: df.pivot(index="date", columns="stock_id", values=col)  # noqa: E731
C = piv(p, "close").sort_index()
idx, cols = C.index, C.columns
O, H, TVr = (piv(p, k).reindex(index=idx, columns=cols) for k in ("open", "high", "turnover"))
T, N = C.shape

# 除權息還原：F[t] = 之後（日期 > t）所有事件 after/before 的乘積
R = np.ones((T, N))
cpos = {s: j for j, s in enumerate(cols)}
for r in ca[ca.stock_id.isin(cols)].itertuples():
    ratio = r.after_price / r.before_price
    k = idx.searchsorted(r.date)
    if 0.05 < ratio < 20 and 0 < k < T:
        R[k, cpos[r.stock_id]] *= ratio
cp = np.cumprod(R[::-1], axis=0)[::-1]
F = np.vstack([cp[1:], np.ones((1, N))])
Cv, Hv = C.values, H.values
AC = Cv * F
AO = O.values * F
AO = np.where((AO > 0) & ~np.isnan(AO), AO, np.nan)
TV = TVr.values
del p, O, H, TVr
gc.collect()

# 流動性與股票池
adv20 = pd.DataFrame(TV, index=idx).rolling(20, min_periods=15).mean().values
adv60 = pd.DataFrame(TV, index=idx).rolling(60, min_periods=40).mean().values
age = np.cumsum(~np.isnan(Cv), axis=0)
U = (adv20 >= 1e8) & (Cv >= 10) & (age >= 120) & ~np.isnan(Cv)
me = pd.Series(idx, index=idx)
ME = (me.groupby(idx.to_period("M")).cumcount(ascending=False) == 0).values


def top_by_adv60(n):
    """上個月底 60 日均成交金額前 n 名（只在股票池內），套用到下個月每一天。"""
    m = np.full((T, N), np.nan)
    for i in np.where(ME)[0]:
        v = np.where(U[i], adv60[i], np.nan)
        ok = ~np.isnan(v)
        if ok.sum() == 0:
            m[i] = 0
            continue
        rk = pd.Series(v).rank(ascending=False, method="first").values
        m[i] = np.where(ok & (rk <= n), 1.0, 0.0)
    m = pd.DataFrame(m).ffill().shift(1).fillna(0).values.astype(bool)
    return m & U


TOP100, TOP150, TOP300 = top_by_adv60(100), top_by_adv60(150), top_by_adv60(300)

# 法人（股數 × 原始收盤 = 金額）；資料庫開始日之前當作沒有資料
inst_first = inst.date.min()
have_inst = (idx >= inst_first)[:, None]


def inst_val(col):
    x = piv(inst, col).reindex(index=idx, columns=cols).values
    x = np.where(have_inst, np.nan_to_num(x, nan=0.0), np.nan)
    return x * Cv


FV, TRV, DV = inst_val("foreign_net"), inst_val("trust_net"), inst_val("dealer_net")
del inst
gc.collect()


def rsum(x, n):
    return pd.DataFrame(x).rolling(n, min_periods=n).sum().values


def ret(n):
    return AC / pd.DataFrame(AC).shift(n).values - 1


alive_next = np.vstack([~np.isnan(AO[1:]) | ~np.isnan(Cv[1:]), np.zeros((1, N), bool)])


def event_book(S, prio, Hd, X=None, K=10, w=0.10):
    """策略自己的持股（不含風控）：S[i] 為 i 收盤的進場訊號 → i+1 開盤進；持有 Hd 個交易日（第 Hd+1 天開盤出），
    X[i] 為出場訊號（i+1 開盤出）。最多 K 檔，每檔 w。回傳 OT（T×N）與進場次數。"""
    hold = np.zeros(N, bool)
    agev = np.zeros(N, int)
    OT = np.zeros((T, N))
    n_ent = 0
    pr = np.nan_to_num(prio, nan=-1e18)
    for i in range(T - 1):
        agev[hold] += 1
        ex = hold & (agev >= Hd)
        if X is not None:
            ex |= hold & X[i]
        hold &= ~ex
        agev[ex] = 0
        room = K - int(hold.sum())
        if room > 0:
            cand = np.where(S[i] & ~hold & alive_next[i])[0]
            if len(cand):
                pick = cand[np.argsort(-pr[i, cand], kind="stable")][:room]
                hold[pick] = True
                agev[pick] = 0
                n_ent += len(pick)
        OT[i + 1] = hold * w
    return OT, n_ent


# 台指期代理（避險腿）與 ETF 基準：用本機 repo 的 0050／00631L／加權指數
TW = load_tw(str(REPO))
taiex = TW["TAIEX"].reindex(idx)
HO = taiex.open.values
HC = taiex.close.values
O2 = np.column_stack([AO, HO])
C2 = np.column_stack([AC, HC])
ADV2 = np.column_stack([adv20, np.full(T, 1e15)])
KINDS = ["stk"] * N
KINDS2 = KINDS + ["fut"]

RES, NEI, INFO = {}, {}, {}


def full(name, OT, CT=None, hedge=False, n_sig=None):
    if hedge:
        OTx = np.column_stack([OT, np.full(T, np.nan)])
        CTx = None if CT is None else np.column_stack([CT, np.full(T, np.nan)])
        s, _ = dk.evaluate(idx, O2, C2, OTx, CTx, kinds=KINDS2, adv=ADV2, hedge=N)
        g = dk.run_book(idx, O2, C2, OTx, CTx, kinds=KINDS2, adv=ADV2, hedge=N, risk=False, cost_mult=0.0)
    else:
        s, _ = dk.evaluate(idx, AO, AC, OT, CT, kinds=KINDS, adv=adv20)
        g = dk.run_book(idx, AO, AC, OT, CT, kinds=KINDS, adv=adv20, risk=False, cost_mult=0.0)
    gs = dk._s(g["r"])
    s["cagr_gross_no_risk_no_cost"] = gs["cagr"] if gs else None
    if n_sig is not None:
        yrs = (idx >= dk.START).sum() / 252
        s["strategy_entries_per_year_before_risk"] = round(n_sig / yrs, 1)
    RES[name] = s
    print(dk.fmt_row(name, s), f"[{time.time()-T0:.0f}s]", flush=True)


def nb(name, OT, CT=None):
    res = dk.run_book(idx, AO, AC, OT, CT, kinds=KINDS, adv=adv20)
    s = dk.summarize(res)
    NEI[name] = {k: s[k] for k in ("all", "is", "oos", "entries_per_year", "time_in_market_pct", "risk_fired")}
    print("  neighbour", dk.fmt_row(name, {**s, "cagr_cost2x": None}), flush=True)


# ---------------- 基準 ----------------
def etf_base():
    sy = ["0050", "00631L"]
    bi = TW["0050"].index.intersection(TW["00631L"].index)
    bi = bi[(bi >= idx[0]) & (bi <= idx[-1])]
    bO = np.column_stack([TW[s].open.reindex(bi).values for s in sy])
    bC = np.column_stack([TW[s].close.reindex(bi).values for s in sy])
    OT = np.zeros((len(bi), 2))
    OT[:, 0] = 1.0
    out = {"BASE 0050 抱著": dk.summarize(dk.run_book(bi, bO, bC, OT, kinds=["etf", "etf"], risk=False))}
    tx = TW["TAIEX"].close.reindex(bi)
    st = latch(tx > sma(tx, 200) * 1.02, tx < sma(tx, 200) * 0.98).shift(1).fillna(False).astype(bool).values
    OT = np.column_stack([(~st).astype(float), st.astype(float)])
    out["BASE 網站規則 200MA±2%"] = dk.summarize(dk.run_book(bi, bO, bC, OT, kinds=["etf", "etf"], risk=False))
    return out


for k, v in etf_base().items():
    RES[k] = v
    print(dk.fmt_row(k, {**v, "cagr_cost2x": None}))
# 股票池等權（月換，不套風控）
OTu = np.full((T, N), np.nan)
cur = None
for i in range(T):
    if cur is not None:
        OTu[i] = cur
    if ME[i]:
        n = U[i].sum()
        cur = np.where(U[i], 1.0 / max(n, 1), 0.0)
RES["BASE 股票池等權（月換）"] = dk.summarize(dk.run_book(idx, AO, AC, OTu, kinds=KINDS, risk=False))
print(dk.fmt_row("BASE 股票池等權", {**RES["BASE 股票池等權（月換）"], "cagr_cost2x": None}), flush=True)

# ---------------- A1 外資大買超跟單 ----------------
f3 = rsum(FV, 3) / adv20
fpos3 = rsum((FV > 0).astype(float), 3) == 3
S1 = TOP150 & (f3 >= 0.10) & fpos3
INFO["A1_signals_per_year"] = round(float(S1[idx >= dk.START].sum()) / ((idx >= dk.START).sum() / 252), 1)
for Hd in (5, 3, 10):
    OT, ne = event_book(S1, f3, Hd)
    (full if Hd == 5 else nb)(f"A1 外資大買跟單 持有{Hd}天" + (" ★主" if Hd == 5 else ""), OT,
                              **({"n_sig": ne} if Hd == 5 else {}))

# ---------------- A2 投信初買 ----------------
t3 = rsum(TRV, 3) / adv20
tpos3 = rsum((TRV > 0).astype(float), 3) >= 2
prior60 = pd.DataFrame(rsum(TRV, 60)).shift(3).values
tneg3 = rsum((TRV < 0).astype(float), 3) == 3
for th in (0.05, 0.03, 0.10):
    S2 = U & (t3 >= th) & tpos3 & (prior60 <= 0)
    OT, ne = event_book(S2, t3, 20, X=tneg3)
    (full if th == 0.05 else nb)(f"A2 投信初買 門檻{th*100:.0f}%" + (" ★主" if th == 0.05 else ""), OT,
                                 **({"n_sig": ne} if th == 0.05 else {}))

# ---------------- A3 季底投信作帳 ----------------
qe = [i for i in range(T - 1) if idx[i].month in (3, 6, 9, 12) and idx[i + 1].month != idx[i].month]
t20 = rsum(TRV, 20) / adv20
for back in (15, 20, 10):
    OT = np.zeros((T, N))
    ne = 0
    for q in qe:
        d = q - (back - 1)                       # 倒數第 back 個交易日（最後一天是倒數第 1）
        if d < 1:
            continue
        v = np.where(U[d] & (t20[d] > 0), t20[d], np.nan)
        ok = np.where(~np.isnan(v))[0]
        pick = ok[np.argsort(-v[ok])][:10]
        OT[d + 1:q, pick] = 0.10                 # d+1 開盤進，季底最後一天 q 開盤出
        ne += len(pick)
    (full if back == 15 else nb)(f"A3 季底作帳 倒數{back}日進" + (" ★主" if back == 15 else ""), OT,
                                 **({"n_sig": ne} if back == 15 else {}))

# ---------------- A4 自營商賣壓反轉 ----------------
d3 = rsum(DV, 3) / adv20
r5 = ret(5)
for th in (-0.10, -0.05, -0.20):
    S4 = TOP300 & (d3 <= th) & (r5 <= -0.05)
    OT, ne = event_book(S4, -d3, 5)
    (full if th == -0.10 else nb)(f"A4 自營商賣壓反轉 {th*100:.0f}%" + (" ★主" if th == -0.10 else ""), OT,
                                  **({"n_sig": ne} if th == -0.10 else {}))

# ---------------- A5 月營收公告後漂移 ----------------
rv = rev.dropna(subset=["revenue"]).copy()
rv = rv[rv.stock_id.isin(cols) & (rv.revenue > 0)]
rv["ym"] = rv.revenue_year * 12 + rv.revenue_month - 1
key = rv.set_index(["stock_id", "ym"]).revenue
key = key[~key.index.duplicated(keep="last")]
rv["prev12"] = key.reindex(list(zip(rv.stock_id, rv.ym - 12))).values
rv["yoy"] = rv.revenue / rv.prev12 - 1
yk = rv.set_index(["stock_id", "ym"]).yoy
yk = yk[~yk.index.duplicated(keep="last")]
rv["prior"] = np.nanmean(np.column_stack([yk.reindex(list(zip(rv.stock_id, rv.ym - k))).values for k in (1, 2, 3)]), axis=1)
rv.loc[np.column_stack([yk.reindex(list(zip(rv.stock_id, rv.ym - k))).isna().values for k in (1, 2, 3)]).any(axis=1),
       "prior"] = np.nan
rv["surp"] = rv.yoy - rv.prior
rv["pm"] = rv.date.dt.to_period("M")
dec_days = {}
for i, d in enumerate(idx):
    pm = d.to_period("M")
    if d.day >= 11 and pm not in dec_days:
        dec_days[pm] = i
YOY = np.full((T, N), np.nan)
SUR = np.full((T, N), np.nan)
for r in rv.itertuples():
    i = dec_days.get(r.pm)
    if i is not None:
        YOY[i, cpos[r.stock_id]] = r.yoy
        SUR[i, cpos[r.stock_id]] = r.surp
INFO["A5_revenue_rows"] = int(len(rv))
for th in (0.15, 0.10, 0.25):
    S5 = U & (YOY >= 0.20) & (SUR >= th)
    OT, ne = event_book(S5, SUR, 20)
    (full if th == 0.15 else nb)(f"A5 營收加速 surprise≥{th*100:.0f}pp" + (" ★主" if th == 0.15 else ""), OT,
                                 **({"n_sig": ne} if th == 0.15 else {}))

# ---------------- A6 大型股短期反轉 ----------------
m200 = pd.DataFrame(AC).rolling(200, min_periods=200).mean().values
wk = idx.to_period("W")
wdec = [i for i in range(T - 1) if wk[i + 1] != wk[i]]


def reversal_ot(n):
    rn = ret(n)
    OT = np.zeros((T, N))
    ne = 0
    for a, i in enumerate(wdec):
        v = np.where(TOP100[i] & (AC[i] > m200[i]), rn[i], np.nan)
        ok = np.where(~np.isnan(v))[0]
        pick = ok[np.argsort(v[ok])][:10]
        j = wdec[a + 1] if a + 1 < len(wdec) else T - 1
        OT[i + 1:j + 1] = 0.0
        OT[i + 1:j + 1, pick] = 0.10
        ne += len(pick)
    return OT, ne


OT6, ne6 = reversal_ot(5)
full("A6a 大型股5日反轉 只做多 ★主", OT6, n_sig=ne6)
full("A6b 大型股5日反轉＋台指期避險", OT6, hedge=True, n_sig=ne6)
for n in (3, 10):
    nb(f"A6a 大型股{n}日反轉 只做多", reversal_ot(n)[0])

# ---------------- A7 漲停隔日沖 ----------------
up = (AC / pd.DataFrame(AC).shift(1).values >= 1.095) & (Cv >= Hv) & U
pr7 = TV / pd.DataFrame(adv20).shift(1).values
pick7 = np.zeros((T, N), bool)
for i in range(T):
    c = np.where(up[i])[0]
    if len(c):
        pick7[i, c[np.argsort(-np.nan_to_num(pr7[i, c]))][:10]] = True
INFO["A7_limit_up_events_per_year"] = round(float(up[idx >= dk.START].sum()) / ((idx >= dk.START).sum() / 252), 1)
CTa = np.where(pick7, 0.10, np.nan)
OTa = np.zeros((T, N))
full("A7a 漲停收盤買→隔天開盤賣（上限版）", OTa, CTa, n_sig=int(pick7[idx >= dk.START].sum()))
OTb = np.vstack([np.zeros((1, N)), np.where(pick7[:-1], 0.10, 0.0)])
CTb = np.zeros((T, N))
full("A7b 漲停隔天開盤買→收盤賣（當沖）", OTb, CTb, n_sig=int(pick7[idx >= dk.START].sum()))

# ---------------- A8 除息前卡位 ----------------
dv = ca[(ca.kind == "dividend") & ca.stock_id.isin(cols)].copy()
dv["y"] = 1 - dv.after_price / dv.before_price
dv = dv[(dv.y >= 0.02) & (dv.y < 0.5)]
INFO["A8_div_events_ge2pct"] = int(len(dv))
for back in (10, 15, 5):
    S8 = np.zeros((T, N), bool)
    P8 = np.full((T, N), np.nan)
    for r in dv.itertuples():
        e = idx.searchsorted(r.date)
        i = e - back - 1                          # 決定日：除息日前第 back+1 個交易日收盤
        if 0 <= i < T and e < T:
            j = cpos[r.stock_id]
            if U[i, j]:
                S8[i, j] = True
                P8[i, j] = r.y
    OT, ne = event_book(S8, P8, back - 1)         # 除息前第 back 天開盤進，除息前一天開盤出
    (full if back == 10 else nb)(f"A8 除息前卡位 前{back}日進" + (" ★主" if back == 10 else ""), OT,
                                 **({"n_sig": ne} if back == 10 else {}))

out = {"meta": {"stocks": int(N), "first": str(idx[0].date()), "last": str(idx[-1].date()),
                "institutional_first": str(inst_first.date()) if pd.notna(inst_first) else None,
                "avg_universe_size": round(float(U[idx >= dk.START].sum(axis=1).mean()), 1),
                "runtime_s": round(time.time() - T0, 1), "risk": dk.RISK, "start": str(dk.START.date()),
                "oos": str(dk.OOS.date())},
       "info": INFO, "results": RES, "neighbours": NEI}
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps(out["meta"], ensure_ascii=False), json.dumps(INFO, ensure_ascii=False))
