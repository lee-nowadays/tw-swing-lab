"""量化／統計套利交易台：台股全市場（Q08、Q08b、Q09abc、Q10、Q11），規格見 SPEC.md。
只在 GitHub Actions 讀加密研究資料庫跑；只輸出彙總數字（年化、跌幅、Sharpe、次數），不輸出個股價格或持股明細。
用法：python -I research_desk/quant/actions_quant.py <twswing.sqlite> <repo_root> <out.json>
"""
import json
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

DB, REPO, OUT = sys.argv[1:4]
sys.path.insert(0, f"{REPO}/research_traders")
sys.path.insert(0, f"{REPO}/research_desk/quant")
from engine import TW_BUY, TW_SELL, evaluate, latch, load_tw, sma  # noqa: E402
from qsim import adf_t, blend, period_ends, report, rolling_beta, simulate, stats  # noqa: E402

T0 = time.time()
START = "2016-01-01"
BUY = 0.001425 * 0.6 + 0.001
SELL = 0.001425 * 0.6 + 0.003 + 0.001
FUT = 0.0002            # 台指期代理每邊
BORROW, SFEE = 0.015, 0.0008
NAV_NTD = 1e9           # 容量限制假設的部位淨值
STOP = (0.10, 21)
HEDGE = "0050"          # 空 0050 還原價＝空含息指數＝台指期代理

c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, open, close, turnover FROM prices WHERE date >= '2013-06-01'", c,
                parse_dates=["date"])
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}") | (p.stock_id == HEDGE)]
info = pd.read_sql("SELECT stock_id, market, industry FROM stocks", c).set_index("stock_id")
ca = pd.read_sql("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions", c, parse_dates=["date"])
ca = ca[(ca.before_price > 0) & (ca.after_price > 0)]
C = p.pivot(index="date", columns="stock_id", values="close")
O = p.pivot(index="date", columns="stock_id", values="open")
TV = p.pivot(index="date", columns="stock_id", values="turnover")
del p
idx = C.index
# 還原因子：F[t]＝Π(生效日 > t 的 after/before)
M = pd.DataFrame(1.0, index=idx, columns=C.columns)
EX = {}  # 除權息生效日（交易日序號）
for r in ca[ca.stock_id.isin(C.columns)].itertuples():
    ratio = r.after_price / r.before_price
    k = idx.searchsorted(r.date)
    if k >= len(idx):
        continue
    if 0.05 < ratio < 20:
        M.iat[k, M.columns.get_loc(r.stock_id)] *= ratio
    if r.kind == "dividend":
        EX.setdefault(r.stock_id, []).append(k)
EX = {s: np.array(sorted(set(v))) for s, v in EX.items()}
F = M.iloc[::-1].cumprod().iloc[::-1].shift(-1).fillna(1.0)
AC = C * F
AO = (O.where(O > 0) * F)
AO = AO.where(AO.notna() | AC.isna(), AC.shift(1))
del M, F, O
STK = [s for s in C.columns if s != HEDGE]
RET = AC.pct_change(fill_method=None)
liq = TV.rolling(60, min_periods=40).mean()
adv20 = TV.rolling(20, min_periods=10).mean()
BETA = rolling_beta(RET[STK], RET[HEDGE], 60)
IND = info.industry.reindex(STK).fillna("NA")
MKT = info.market.reindex(STK).fillna("")
print("data", C.shape, round(time.time() - T0, 1), flush=True)

WEEKS = [d for d in period_ends(idx, "W-FRI") if d >= pd.Timestamp("2015-06-01")]
MONTHS = [d for d in period_ends(idx, "M") if d >= pd.Timestamp("2015-01-01")]
UNIV, SHORTABLE = {}, {}
for d in MONTHS:
    l_ = liq.loc[d, STK].dropna()
    l_ = l_[C.loc[d, l_.index].notna()]
    u = l_.nlargest(300)
    UNIV[d] = u.index
    tw = u[MKT[u.index] == "twse"]
    SHORTABLE[d] = set(tw.nlargest(150).index)
MK = sorted(UNIV)


def month_of(d):
    j = np.searchsorted(np.array(MK, dtype="datetime64[ns]"), np.datetime64(d), side="right") - 1
    return MK[j] if j >= 0 else None


def ex_soon(s, k, h):
    """股票 s 在交易日序號 k 之後 h 日內（k, k+h] 有除權息生效日。"""
    a = EX.get(s)
    if a is None:
        return False
    j = np.searchsorted(a, k, side="right")
    return j < len(a) and a[j] - k <= h


def cap_weight(s, adv, w, cnt):
    """L3：每檔 ≤ 5% 淨值、≤ 20 日均量 10%（淨值 NT$10 億）。adv：當天 20 日均量 dict。"""
    a = adv.get(s, np.nan)
    lim = min(0.05, 0.10 * a / NAV_NTD) if a == a else 0.0
    if w > lim:
        cnt["name_cap_hits"] += 1
        return lim
    return w


def hedge_w(w, d, lo, hi, cnt):
    w = pd.Series(w, dtype=float)
    b = BETA.loc[d, w.index].fillna(1.0)
    h = -float((w * b).sum())
    if h < lo or h > hi:
        cnt["hedge_cap"] += 1
        h = min(max(h, lo), hi)
    if abs(float((w * b).sum()) + h) > 0.10:
        cnt["beta_band_breach"] += 1
    return h


def new_cnt(*keys):
    return {k: 0 for k in ("hedge_cap", "beta_band_breach", "name_cap_hits") + keys}


# ---------------- 執行與報告 ----------------
COLS_ALL = STK + [HEDGE]
buy_v = pd.Series(BUY, index=COLS_ALL)
sell_v = pd.Series(SELL, index=COLS_ALL)
bor_v = pd.Series(BORROW, index=COLS_ALL)
sf_v = pd.Series(SFEE, index=COLS_ALL)
for v_, x in ((buy_v, FUT), (sell_v, FUT), (bor_v, 0.0), (sf_v, 0.0)):
    v_[HEDGE] = x


def sim(T, stop=STOP, mult=1.0, delay=0):
    names = sorted({s for w, _ in T.values() for s in w.index} | {HEDGE})
    return simulate(T, AO[names], AC[names], buy_v[names].values, sell_v[names].values, bor_v[names].values,
                    sf_v[names].values, None, START, stop, mult, delay)


TW = load_tw(REPO)
tidx = TW["0050"].index.intersection(TW["00631L"].index).intersection(TW["TAIEX"].index)
TAIEX = TW["TAIEX"].close.reindex(tidx)
site = latch(TAIEX > sma(TAIEX, 200) * 1.02, TAIEX < sma(TAIEX, 200) * 0.98)
TWX = {"0050": TW["0050"], "00631L": TW["00631L"]}
ev_site, SITE_R = evaluate(pd.DataFrame({"00631L": site.astype(float), "0050": (~site).astype(float)}), TWX, START, TW_BUY, TW_SELL)
ev_0050, R0050 = evaluate(pd.DataFrame({"0050": 1.0}, index=tidx), TWX, START, TW_BUY, TW_SELL)
RES = {"meta": {"desk": "quant/stat-arb TW", "note": "數字＝年化%/最大跌幅%/Sharpe；2016 起，IS≤2021、OOS≥2022；部位會漂移；台指期代理＝空 0050 還原價（含息）每邊 0.02%"},
       "baselines": {"0050 抱著": ev_0050, "網站規則（TAIEX 200日線±2% → 00631L/0050）": ev_site}}


def rep(T, cnt=None, stop=STOP, neutral=True, extra_runs=False):
    res = sim(T, stop)
    res2 = sim(T, stop, 2.0)
    out = report(res, None, {"0050": R0050}, res2, cnt)
    r = res["r"]
    if neutral:
        b = blend(SITE_R, r, 0.8)
        out["blend_80_site_20_this"] = {"all": stats(b), "is": stats(b[b.index < "2022"]), "oos": stats(b[b.index >= "2022"]),
                                        "site_alone_same_window": stats(SITE_R.reindex(b.index))}
    g = r.reindex(R0050.index).dropna()
    out["realized_beta_vs_0050"] = round(float(np.cov(g, R0050.reindex(g.index))[0, 1] / R0050.reindex(g.index).var()), 3)
    if extra_runs:
        o2 = report(sim(T, stop, 1.0, 1))
        out["delay_1day"] = {k: o2[k] for k in ("all", "is", "oos")}
        z = sim(T, stop, 0.0)
        out["zero_cost_gross"] = {"all": stats(z["r"]), "is": stats(z["r"][z["r"].index < "2022"]), "oos": stats(z["r"][z["r"].index >= "2022"])}
        if stop is not None:
            o3 = report(sim(T, None))
            out["no_stop"] = {k: o3[k] for k in ("all", "is", "oos")}
    return out


def short_overlay(T, H, cnt):
    """L6：每天檢查，空單在除權息生效日前 8 個交易日內（隔天開盤後的持有日距生效日 ≤ 7）就平倉。"""
    days = sorted(T)
    out = dict(T)
    for i, d in enumerate(days):
        w, full = T[d]
        shorts = [s for s in w.index if s != HEDGE and w[s] < 0]
        if not shorts:
            continue
        nxt = days[i + 1] if i + 1 < len(days) else idx[-1]
        k0, k1 = idx.get_loc(d), idx.get_loc(nxt)
        alive = set(shorts)
        for k in range(k0 + 1, k1):
            hit = [s for s in alive if ex_soon(s, k, 8)]
            if hit:
                cnt["forced_cover_exdate"] += len(hit)
                alive -= set(hit)
                dd = idx[k]
                prev = out.get(dd, (pd.Series(dtype=float), False))[0]
                out[dd] = (pd.concat([prev, pd.Series(0.0, index=hit)]), False)
    return out


# ---------------- Q08 / Q08b / Q11 產業中性短期反轉 ----------------
def reversal_targets(lb=5, N=30, mode="hedged", exrule=True):
    """mode：hedged（多方＋空期貨）、longshort（多空＋期貨補 beta）、long（只多）。"""
    cnt = new_cnt("industry_cap_skips", "short_blocked_not_shortable", "short_blocked_exdate", "forced_cover_exdate")
    T = {}
    r_lb = AC / AC.shift(lb) - 1
    icap = int(0.25 * N)
    for d in WEEKS:
        m = month_of(d)
        if m is None:
            continue
        u = list(UNIV[m])
        x = pd.DataFrame({"r": r_lb.loc[d, u], "ind": IND[u].values, "c": AC.loc[d, u]}).dropna()
        big = x.ind.map(x.ind.value_counts()) >= 5
        x = x[big & (x.ind != "NA")]
        if len(x) < N + 5:
            continue
        x["rel"] = x.r - x.groupby("ind").r.transform("median")
        x = x.sort_values("rel")
        adv = adv20.loc[d].dropna().to_dict()
        w = {}
        per = {}
        for s, ind in zip(x.index, x.ind):
            if len(w) >= N:
                break
            if per.get(ind, 0) >= icap:
                cnt["industry_cap_skips"] += 1
                continue
            per[ind] = per.get(ind, 0) + 1
            w[s] = cap_weight(s, adv, 1 / N, cnt)
        k = idx.get_loc(d)
        if mode == "longshort":
            sh = SHORTABLE[m]
            got = 0
            for s in x.index[::-1]:
                if got >= N:
                    break
                if s in w:
                    continue
                if s not in sh:
                    cnt["short_blocked_not_shortable"] += 1
                    continue
                if exrule and ex_soon(s, k, 13):
                    cnt["short_blocked_exdate"] += 1
                    continue
                w[s] = -cap_weight(s, adv, 1 / N, cnt)
                got += 1
            h = hedge_w(w, d, -1.0, 1.0, cnt)
        elif mode == "hedged":
            h = hedge_w(w, d, -1.0, 0.0, cnt)
        else:
            h = 0.0
        w[HEDGE] = h
        T[d] = (pd.Series(w, dtype=float), True)
    if mode == "longshort" and exrule:
        T = short_overlay(T, 5, cnt)
    return T, cnt


out = {}
for lb in (5, 20):
    for N in (30, 50):
        T, cnt = reversal_targets(lb, N, "hedged")
        out[f"回看{lb}日_{N}檔"] = rep(T, cnt, extra_runs=(lb, N) == (5, 30))
RES["Q08 台股產業中性短期反轉＋台指期避險"] = out
print("Q08", round(time.time() - T0, 1), flush=True)

T, cnt = reversal_targets(5, 30, "longshort")
RES["Q08b 台股產業中性短期反轉 多空（融券限制）"] = {"回看5日_30檔": rep(T, cnt, extra_runs=True)}
T, cnt = reversal_targets(5, 30, "longshort", exrule=False)
RES["Q08b 台股產業中性短期反轉 多空（融券限制）"]["診斷_借券版（不受除權息停券限制）"] = rep(T, cnt)
print("Q08b", round(time.time() - T0, 1), flush=True)

# Q11 散戶版：只多＋加權指數 200 日線
TL, _ = reversal_targets(5, 30, "long")
TX = TW["TAIEX"].close.reindex(idx).ffill()
f200 = latch(TX > sma(TX, 200), TX < sma(TX, 200))
out = {"不加濾網（只做多方腳）": rep(TL, None, stop=None, neutral=False)}
T2, cur, prev = {}, None, None
for d in idx[idx >= pd.Timestamp("2015-06-01")]:
    if d in TL:
        cur = TL[d][0]
    if cur is None:
        continue
    on = bool(f200.at[d])
    if d in TL or on != prev:
        T2[d] = (cur if on else pd.Series(0.0, index=cur.index), True)
    prev = on
out["加權指數200日線濾網"] = rep(T2, None, stop=None, neutral=False)
RES["Q11 散戶版 台股反轉多方腳"] = out
print("Q11", round(time.time() - T0, 1), flush=True)


# ---------------- Q09 台股產業動能 ----------------
def indmom_targets(look="6m", version="a"):
    cnt = new_cnt("short_blocked_not_shortable", "short_blocked_exdate", "forced_cover_exdate", "short_to_futures")
    mom = (AC / AC.shift(126) - 1) if look == "6m" else (AC.shift(21) / AC.shift(252) - 1)
    T = {}
    for d in MONTHS:
        if d < pd.Timestamp("2015-06-01"):
            continue
        u = list(UNIV[d])
        x = pd.DataFrame({"m": mom.loc[d, u], "ind": IND[u].values, "c": AC.loc[d, u]}).dropna()
        x = x[x.ind != "NA"]
        g = x.groupby("ind").m.agg(["mean", "count"])
        g = g[g["count"] >= 5]
        if len(g) < 6:
            continue
        adv = adv20.loc[d].dropna().to_dict()
        w = {}
        for ind in g["mean"].nlargest(3).index:
            mem = x.index[x.ind == ind]
            for s in mem:
                w[s] = cap_weight(s, adv, 1 / 3 / len(mem), cnt)
        k = idx.get_loc(d)
        h = 0.0
        if version == "c":
            sh = SHORTABLE[d]
            for ind in g["mean"].nsmallest(3).index:
                mem = list(x.index[x.ind == ind])
                ok = []
                for s in mem:
                    if s not in sh:
                        cnt["short_blocked_not_shortable"] += 1
                    elif ex_soon(s, k, 29):
                        cnt["short_blocked_exdate"] += 1
                    else:
                        ok.append(s)
                if not ok:
                    cnt["short_to_futures"] += 1
                    continue  # 這一份改由期貨代理（下方 beta 對沖會補）
                for s in ok:
                    w[s] = -cap_weight(s, adv, 1 / 3 / len(ok), cnt)
            h = hedge_w(w, d, -1.0, 1.0, cnt)
        elif version == "b":
            h = hedge_w(w, d, -1.0, 0.0, cnt)
        w[HEDGE] = h
        T[d] = (pd.Series(w, dtype=float), True)
    if version == "c":
        T = short_overlay(T, 21, cnt)
    return T, cnt


out = {}
for ver, lbl in (("a", "(a)只做多"), ("b", "(b)只做多＋台指期避險"), ("c", "(c)多前3空後3產業")):
    for look in ("6m", "12-1"):
        T, cnt = indmom_targets(look, ver)
        out[f"{lbl}_{look}"] = rep(T, cnt, stop=None if ver == "a" else STOP, neutral=ver != "a",
                                   extra_runs=(look == "6m" and ver != "a"))
RES["Q09 台股產業動能"] = out
print("Q09", round(time.time() - T0, 1), flush=True)

# ---------------- Q10 產業內共整合配對 ----------------
LOGC = np.log(AC[STK])
LV = LOGC.values
LCOL = {c_: j for j, c_ in enumerate(LOGC.columns)}
FORM = [d for d in MONTHS if d.month in (6, 12)]


def pairs_targets(entry=2.0, npairs=10, gross=0.2, stop_z=4.0, exrule=True):
    cnt = {"formations": 0, "candidate_pairs": 0, "coint_pairs": 0, "pairs_selected": 0, "entries": 0, "z_stops": 0,
           "closed_exdate": 0, "blocked_entry_exdate_days": 0, "closed_missing_price": 0}
    T = {}
    for f in FORM:
        k = idx.get_loc(f)
        if k < 252 or idx[k] < pd.Timestamp("2015-12-01"):
            continue
        cnt["formations"] += 1
        cands = [s for s in SHORTABLE[f] if LOGC[s].iloc[k - 251:k + 1].notna().all()]
        win = LOGC[cands].iloc[k - 251:k + 1]
        byind = pd.Series(IND[cands].values, index=cands)
        res_ = []
        for ind, mem in byind.groupby(byind):
            mem = sorted(mem.index)
            if ind == "NA":
                continue
            for i in range(len(mem)):
                for j in range(i + 1, len(mem)):
                    y, x = win[mem[i]].values, win[mem[j]].values
                    cnt["candidate_pairs"] += 1
                    X = np.column_stack([np.ones(252), x])
                    (a, b), *_ = np.linalg.lstsq(X, y, rcond=None)
                    if not 0.3 <= b <= 3:
                        continue
                    e = y - a - b * x
                    t = adf_t(e)
                    if t < -3.34:
                        res_.append((t, mem[i], mem[j], a, b, e.std()))
        cnt["coint_pairs"] += len(res_)
        res_.sort()
        sel, use = [], {}
        for t in res_:
            if use.get(t[1], 0) < 2 and use.get(t[2], 0) < 2:
                sel.append(t)
                use[t[1]] = use.get(t[1], 0) + 1
                use[t[2]] = use.get(t[2], 0) + 1
            if len(sel) >= npairs:
                break
        cnt["pairs_selected"] += len(sel)
        days = idx[k + 1:k + 127]
        state = {p[1:3]: 0 for p in sel}
        dead = set()
        names = sorted({p[1] for p in sel} | {p[2] for p in sel})
        prev_w = pd.Series(0.0, index=names)
        for n_, d in enumerate(days):
            kk = k + 1 + n_
            last = n_ == len(days) - 1
            noshort = {leg for p_ in sel for leg in p_[1:3] if exrule and ex_soon(leg, kk, 8)}
            for t_, yv, xv, a, b, sd in sel:
                key = (yv, xv)
                s = state[key]
                if last or key in dead:
                    state[key] = 0
                    continue
                py, px_ = LV[kk, LCOL[yv]], LV[kk, LCOL[xv]]
                if py != py or px_ != px_:
                    if s:
                        cnt["closed_missing_price"] += 1
                    state[key] = 0
                    dead.add(key)
                    continue
                z = (py - a - b * px_) / sd
                if s:
                    short_leg = yv if s == -1 else xv
                    if short_leg in noshort:
                        state[key] = 0
                        cnt["closed_exdate"] += 1
                        continue
                    if abs(z) > stop_z:
                        state[key] = 0
                        dead.add(key)
                        cnt["z_stops"] += 1
                    elif (s == -1 and z <= 0) or (s == 1 and z >= 0):
                        state[key] = 0
                else:
                    want = -1 if z > entry else (1 if z < -entry else 0)
                    if want:
                        short_leg = yv if want == -1 else xv
                        if short_leg in noshort:
                            cnt["blocked_entry_exdate_days"] += 1
                        else:
                            state[key] = want
                            cnt["entries"] += 1
            w = pd.Series(0.0, index=names)
            for t_, yv, xv, a, b, sd in sel:
                s = state[(yv, xv)]
                if s:
                    w[yv] += s * gross / (1 + b)
                    w[xv] -= s * gross * b / (1 + b)
            ch = w[(w - prev_w).abs() > 1e-12]
            if len(ch):
                T[d] = (ch, False)
            prev_w = w
    return T, cnt


out = {}
for ent in (2.0, 1.5, 2.5):
    for npr in (10, 5):
        T, cnt = pairs_targets(ent, npr)
        out[f"進場z{ent}_{npr}對"] = rep(T, cnt, extra_runs=(ent, npr) == (2.0, 10))
T, cnt = pairs_targets(2.0, 10, exrule=False)
out["診斷_借券版（不受除權息停券限制）_進場z2.0_10對"] = rep(T, cnt)
RES["Q10 台股產業內共整合配對"] = out
print("Q10", round(time.time() - T0, 1), flush=True)

RES["meta"]["runtime_sec"] = round(time.time() - T0, 1)
RES["meta"]["n_stocks"] = len(STK)
with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(RES, fh, ensure_ascii=False, indent=1)
print("done", OUT)
