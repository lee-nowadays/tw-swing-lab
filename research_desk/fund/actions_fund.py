"""投信交易台：需要全市場台股研究資料庫的部分（F03～F11），只在 GitHub Actions 跑。
用法：python research_desk/fund/actions_fund.py <twswing.sqlite> <repo_root> <out.json>
只輸出彙總數字（績效、限制觸發次數、事件研究平均），不輸出任何個股價格明細或選股名單。
規則與參數見 SPEC.md（跑之前固定）。
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fundlib import changes_only, metrics, sim, site_rule_flag  # noqa: E402

T0 = time.time()
DB, REPO, OUT = sys.argv[1:4]
START = "2016-01-01"
NAV = 1e10            # 假設基金規模 100 億（只用來算流動性上限）
LIQ_MULT = 0.6        # 部位 ≤ 0.6 × ADV20（20% 參與率、3 天）
INVESTED = 0.95       # 股票部位（核心＋衛星）；現金 5%
SINGLE_CAP = 0.10
IND_CAP = 0.10
TE_WIN = 120
STK_BUY = 0.001425 * 0.6 + 0.001
STK_SELL = STK_BUY + 0.003
ETF_BUY = STK_BUY
ETF_SELL = STK_BUY + 0.001
TSMC = "2330"


def log(*a):
    print(f"[{time.time() - T0:6.0f}s]", *a, flush=True)


# ---------------- 讀資料 ----------------
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, open, close, turnover FROM prices WHERE date >= '2014-06-01'", con,
                parse_dates=["date"])
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}") | (p.stock_id == "0050")]
ca = pd.read_sql("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions", con, parse_dates=["date"])
ca = ca[(ca.before_price > 0) & (ca.after_price > 0)]
rev = pd.read_sql("SELECT stock_id, date, revenue_year, revenue_month, revenue FROM month_revenue", con, parse_dates=["date"])
inst = pd.read_sql("SELECT stock_id, date, foreign_net, trust_net FROM institutional WHERE date >= '2014-06-01'", con,
                   parse_dates=["date"])
stk = pd.read_sql("SELECT stock_id, industry FROM stocks", con)
log("loaded", len(p), "price rows")

C = p.pivot(index="date", columns="stock_id", values="close").astype(float)
O = p.pivot(index="date", columns="stock_id", values="open").astype(float)
TV = p.pivot(index="date", columns="stock_id", values="turnover").astype(float)
del p
idx = C.index
cols = C.columns
F = pd.DataFrame(1.0, index=idx, columns=cols)
for r in ca[ca.stock_id.isin(cols)].itertuples():
    ratio = r.after_price / r.before_price
    if 0.05 < ratio < 20:
        F.loc[F.index < r.date, r.stock_id] *= ratio
AC = C * F
AO = (O * F).where(O > 0)
AO = AO.where(AC.notna())
del F
stocks = [s for s in cols if s != "0050"]
IND = stk.set_index("stock_id").industry.reindex(cols).fillna("未知").replace("", "未知")

Rd = AC.pct_change(fill_method=None)
r50 = Rd["0050"].fillna(0.0)
ADV20 = TV.rolling(20, min_periods=15).mean()
LIQ60 = TV.rolling(60, min_periods=40).mean()
VOL = Rd.rolling(250, min_periods=120).std()
MOM61 = AC.shift(21) / AC.shift(126) - 1


def inst_ratio(col):
    """法人買超金額 ÷ 成交金額（20 日），落後一天使用。另回傳 20 日中買超天數、每日買超金額。"""
    X = inst.pivot_table(index="date", columns="stock_id", values=col).reindex(index=idx, columns=cols)
    X = X.fillna(0.0).where(C.notna())
    val = X * C
    ratio = (val.rolling(20, min_periods=15).sum() / TV.rolling(20, min_periods=15).sum()).shift(1)
    days = (X > 0).astype(float).where(C.notna()).rolling(20, min_periods=15).sum().shift(1)
    return ratio, days, val


TRUST, TRUST_DAYS, _ = inst_ratio("trust_net")
FOR, _, FOR_VAL = inst_ratio("foreign_net")
MKT_FLOW = FOR_VAL[stocks].sum(axis=1)  # 全市場外資買超金額（當天）
log("institutional done")

# 月營收：3 個月合計年增、最近一月年增；可用日＝公布月 1 日＋10 天
rv = rev.dropna(subset=["revenue"]).copy()
rv["ym"] = rv.revenue_year * 12 + rv.revenue_month
rv = rv.sort_values(["stock_id", "ym"])
g = rv.groupby("stock_id")
ok12 = g.ym.shift(12) == rv.ym - 12
rv["yoy1"] = (rv.revenue / g.revenue.shift(12) - 1).where(ok12)
rv["s3"] = g.revenue.transform(lambda x: x.rolling(3).sum())
ok3 = (g.ym.shift(2) == rv.ym - 2) & ok12
rv["yoy3"] = (rv.s3 / rv.groupby("stock_id").s3.shift(12) - 1).where(ok3)
rv["avail"] = rv.date + pd.Timedelta(days=10)
rv = rv[rv.stock_id.isin(cols)]


def rev_panel(col):
    pv = rv.pivot_table(index="avail", columns="stock_id", values=col, aggfunc="last")
    days = (rv.avail - pd.Timestamp("2000-01-01")).dt.days.astype(float)
    av = rv.assign(a=days).pivot_table(index="avail", columns="stock_id", values="a", aggfunc="last")
    u = pv.index.union(idx)
    pv = pv.reindex(u).ffill().reindex(idx).reindex(columns=cols)
    av = av.reindex(u).ffill().reindex(idx).reindex(columns=cols)
    now = (idx - pd.Timestamp("2000-01-01")).days.values.astype(float)
    age = -av.sub(now, axis=0)
    return pv.where(age <= 70)  # 超過 70 天沒有新營收（停止公布）就不用


REV3, REV1 = rev_panel("yoy3"), rev_panel("yoy1")
log("revenue done")

s_ = pd.Series(idx, index=idx)
ME = idx[(s_.groupby(idx.to_period("M")).cumcount(ascending=False) == 0).values]
ME = ME[ME >= pd.Timestamp(START) - pd.Timedelta(days=40)]
WE = idx[(s_.groupby(idx.to_period("W-FRI")).cumcount(ascending=False) == 0).values]
WE = WE[WE >= pd.Timestamp(START) - pd.Timedelta(days=10)]
POS = {d: i for i, d in enumerate(idx)}


def universe(d):
    l_ = LIQ60.loc[d, stocks].dropna()
    l_ = l_[C.loc[d, l_.index].notna()]
    return l_.sort_values(ascending=False).iloc[:300]


UNIV = {d: universe(d) for d in ME}
log("universe done")

BUY = pd.Series(STK_BUY, index=cols)
SELL = pd.Series(STK_SELL, index=cols)
BUY["0050"], SELL["0050"] = ETF_BUY, ETF_SELL


def run(targets, bench, extra=None):
    assets = sorted({s for w in targets.values() for s in w} | {"0050"})
    Os, Cs = AO[assets], AC[assets]
    r, turn, e = sim(targets, Os, Cs, BUY[assets], SELL[assets], START)
    r2, _, _ = sim(targets, Os, Cs, BUY[assets], SELL[assets], START, cost_mult=2.0)
    return r, metrics(r, bench if bench is not None else r, turn, e, r2, extra)


# ---------------- 衛星組合建構（限制寫在這裡） ----------------
def pick(score, prev, n, use_buffer=True, max_new=None, cnt=None):
    """score：Series（高＝好），已限在股票池、去掉缺值。回傳選出的名單。"""
    score = score.drop(TSMC, errors="ignore").sort_values(ascending=False)
    rank = pd.Series(np.arange(1, len(score) + 1), index=score.index)
    max_new = n // 2 if max_new is None else max_new
    ind_n = {}
    per_ind = int(np.floor(IND_CAP * n / SAT_FOR_IND[0] + 1e-9)) if SAT_FOR_IND[0] > 0 else n

    def ok_ind(s):
        return ind_n.get(IND[s], 0) < per_ind

    def add(s, lst):
        lst.append(s)
        ind_n[IND[s]] = ind_n.get(IND[s], 0) + 1

    chosen = []
    ind_hit = False
    if use_buffer and prev:
        keep = [s for s in prev if s in rank.index and rank[s] <= 2 * n]
        for s in sorted(keep, key=lambda s: rank[s]):
            if len(chosen) < n and ok_ind(s):
                add(s, chosen)
    new = 0
    turn_hit = False
    for s in score.index:
        if len(chosen) >= n:
            break
        if s in chosen:
            continue
        if not ok_ind(s):
            ind_hit = True
            continue
        if use_buffer and prev and s not in prev:
            if new >= max_new:
                turn_hit = True
                break
            new += 1
        add(s, chosen)
    if len(chosen) < n and use_buffer and prev:  # 換手上限卡住：補回排名較好的舊持股（股票池內、分數不缺）
        for s in sorted([s for s in prev if s in rank.index and s not in chosen], key=lambda s: rank[s]):
            if len(chosen) < n and ok_ind(s):
                add(s, chosen)
        for s in score.index:  # 還不夠才突破新進上限
            if len(chosen) >= n:
                break
            if s not in chosen and ok_ind(s):
                add(s, chosen)
    if cnt is not None:
        cnt["turnover_limit_months"] += int(turn_hit)
        cnt["industry_cap_months"] += int(ind_hit)
    return chosen


SAT_FOR_IND = [0.25]  # 目前衛星大小（給產業上限換算檔數用）


def te_scale(d, w_sat, budget, cnt):
    """事前 TE：過去 TE_WIN 日 k×Σw(r_i−r0050) − 現金×r0050；回傳最大 k∈[0,1] 使 TE ≤ 預算。"""
    p_ = POS[d]
    lo = max(0, p_ - TE_WIN + 1)
    names = list(w_sat.index)
    R = Rd[names].iloc[lo:p_ + 1].fillna(0.0).values
    rb = r50.iloc[lo:p_ + 1].values
    A = (R - rb[:, None]) @ w_sat.values
    cash = 1 - INVESTED
    a = A.var() * 252
    b = -2 * cash * np.cov(A, rb)[0, 1] * 252
    c = cash * cash * rb.var() * 252 - budget * budget
    if a + b + c <= 0:
        return 1.0
    if a <= 1e-12:
        return 1.0
    disc = b * b - 4 * a * c
    k = (-b + np.sqrt(max(disc, 0.0))) / (2 * a)
    k = float(np.clip(k, 0.0, 1.0))
    cnt["te_scaled_months"] += 1
    return k


def build(d, names, sat, budget, cnt, ks):
    """名單 → 權重（流動性上限、單一個股上限、TE 預算），回傳 {代號: 權重}。"""
    if not names:
        return {"0050": INVESTED}
    w = pd.Series(sat / len(names), index=names)
    cap = (LIQ_MULT * ADV20.loc[d, names] / NAV).fillna(0.0)
    hit = w > cap
    cnt["liquidity_capped_positions"] += int(hit.sum())
    w = np.minimum(w, cap)
    w = w.clip(upper=SINGLE_CAP)
    w = w[w > 0]
    if len(w) == 0:
        return {"0050": INVESTED}
    k = te_scale(d, w, budget, cnt)
    ks.append(k)
    w = w * k
    out = {s: float(x) for s, x in w.items() if x > 1e-6}
    out["0050"] = INVESTED - sum(out.values())
    return out


def new_cnt():
    return {"months": 0, "months_with_picks": 0, "turnover_limit_months": 0, "industry_cap_months": 0,
            "liquidity_capped_positions": 0, "te_scaled_months": 0}


def satellite_strategy(score_fn, n=20, sat=0.25, budget=0.06, use_buffer=True, univ_fn=None):
    cnt, ks, tg, sat_w = new_cnt(), [], {}, []
    prev = []
    SAT_FOR_IND[0] = sat
    for d in ME:
        u = univ_fn(d) if univ_fn else UNIV[d].index
        sc = score_fn(d, u)
        sc = sc.dropna() if sc is not None else pd.Series(dtype=float)
        cnt["months"] += 1
        names = pick(sc, prev, n, use_buffer, cnt=cnt) if len(sc) else []
        cnt["months_with_picks"] += int(bool(names))
        w = build(d, names, sat, budget, cnt, ks)
        tg[d] = w
        sat_w.append(INVESTED - w["0050"])
        prev = [s for s in w if s != "0050"]
    cnt["avg_te_k"] = round(float(np.mean(ks)), 3) if ks else None
    cnt["min_te_k"] = round(float(np.min(ks)), 3) if ks else None
    cnt["avg_satellite_weight_pct"] = round(float(np.mean(sat_w)) * 100, 1)
    first = next((d for d, w in tg.items() if len(w) > 1), None)
    cnt["first_month_with_picks"] = str(first.date()) if first is not None else None
    return tg, cnt


def sleeve_raw(score_fn, n=20, univ_fn=None):
    """衛星單獨：每月前 n 名等權 100%（不設任何限制、沒有緩衝區），看因子本身。缺名單的月份持 0050。"""
    tg = {}
    for d in ME:
        u = univ_fn(d) if univ_fn else UNIV[d].index
        sc = score_fn(d, u)
        sc = sc.dropna().drop(TSMC, errors="ignore") if sc is not None else pd.Series(dtype=float)
        top = sc.sort_values(ascending=False).index[:n]
        tg[d] = {s: 1.0 / len(top) for s in top} if len(top) else {"0050": 1.0}
    return tg


# ---------------- 分數 ----------------
def sc_rev(d, u):
    s = REV3.loc[d, u]
    return s.where(REV1.loc[d, u] > 0)


def sc_lowvol(d, u):
    return -VOL.loc[d, u]


def sc_trust(d, u):
    return TRUST.loc[d, u]


def sc_foreign(d, u):
    return FOR.loc[d, u]


def sc_multi(d, u):
    parts = [f(d, u).rank(pct=True) for f in (lambda d, u: REV3.loc[d, u], sc_lowvol, sc_trust, sc_foreign)]
    m = pd.concat(parts, axis=1)
    return m.mean(axis=1).where(m.notna().sum(axis=1) >= 3)


def univ_mid(d):
    u = UNIV[d].index
    return u[100:300] if len(u) >= 200 else u[len(u) // 3:]  # 真實資料永遠是 101～300 名；小型合成資料才用後 2/3


def sc_mid_trust(d, u):
    s = TRUST.loc[d, u]
    return s.where((TRUST_DAYS.loc[d, u] >= 10) & (s > 0))


# ---------------- 基準 ----------------
RES, DIAG = {}, {}
ones = {d: {"0050": 1.0} for d in ME[:1]}
R50, _ = run(ones, None)
_, RES["基準 0050 抱著"] = run(ones, R50)
_, RES["基準 0050 95%＋現金 5%"] = run({ME[0]: {"0050": INVESTED}}, R50)
_, RES["基準 股票池前300等權（月換）"] = run({d: {s: 1.0 / len(UNIV[d]) for s in UNIV[d].index} for d in ME}, R50)
try:
    sys.path.insert(0, str(Path(REPO) / "research_traders"))
    from engine import load_tw  # noqa: E402
    TW = load_tw(REPO)
    tidx = TW["0050"].index.intersection(TW["00631L"].index).intersection(TW["TAIEX"].index)
    flag = site_rule_flag(TW["TAIEX"].close.reindex(tidx))
    dec = tidx[tidx >= pd.Timestamp(START) - pd.Timedelta(days=7)]
    wdf = pd.DataFrame({"0050": (~flag).astype(float), "00631L": flag.astype(float)}).loc[dec]
    Ot = pd.DataFrame({s: TW[s].open.reindex(tidx) for s in ("0050", "00631L")})
    Ct = pd.DataFrame({s: TW[s].close.reindex(tidx) for s in ("0050", "00631L")})
    bt = pd.Series({"0050": ETF_BUY, "00631L": ETF_BUY})
    t_ = changes_only(wdf)
    rs, tu, es = sim(t_, Ot, Ct, bt, bt + 0.001, START)
    rs2, _, _ = sim(t_, Ot, Ct, bt, bt + 0.001, START, cost_mult=2.0)
    RES["基準 網站台股規則（200MA±2%，00631L/0050）"] = metrics(rs, R50, tu, es, rs2)
except Exception as ex:  # noqa: BLE001
    DIAG["site_rule_error"] = repr(ex)
log("benchmarks done")

# ---------------- F03～F06、F09 衛星策略 ----------------
tg, cn = satellite_strategy(sc_rev)
_, RES["F03 增強指數：營收動能衛星25% TE6%"] = run(tg, R50, cn)
_, RES["F03 衛星單獨：營收動能20檔等權"] = run(sleeve_raw(sc_rev), R50)
log("F03")

for sat in (0.15, 0.25, 0.35):
    for te in (0.04, 0.06, 0.08):
        tg, cn = satellite_strategy(sc_multi, sat=sat, budget=te)
        nm = f"F04 增強指數：多因子衛星{sat*100:.0f}% TE{te*100:.0f}%" + ("（主）" if (sat, te) == (0.25, 0.06) else "")
        _, RES[nm] = run(tg, R50, cn)
_, RES["F04 衛星單獨：多因子20檔等權"] = run(sleeve_raw(sc_multi), R50)
for nm, f in (("營收3月年增", lambda d, u: REV3.loc[d, u]), ("低波動", sc_lowvol), ("投信買超比", sc_trust), ("外資買超比", sc_foreign)):
    _, RES[f"F04 因子單獨：{nm}20檔等權"] = run(sleeve_raw(f), R50)
log("F04")

tg, cn = satellite_strategy(sc_foreign)
_, RES["F05 增強指數：外資買超衛星25% TE6%"] = run(tg, R50, cn)
log("F05")


# F06 產業輪動
def f06_targets(sat=0.25, budget=0.06, raw=False):
    cnt, ks, tg = new_cnt(), [], {}
    ind_months = []
    for d in ME:
        u = UNIV[d].index
        m = MOM61.loc[d, u]
        ind = IND[u]
        df = pd.DataFrame({"m": m, "ind": ind, "liq": LIQ60.loc[d, u]}).dropna(subset=["m"])
        df = df[df.ind != "未知"]
        gsz = df.groupby("ind").m.size()
        med = df.groupby("ind").m.median()[gsz >= 5].sort_values(ascending=False)
        top = list(med.index[:3])
        names = []
        for i_ in top:
            x = df[(df.ind == i_) & (df.index != TSMC)].liq.sort_values(ascending=False).index[:5]
            names += list(x)
        cnt["months"] += 1
        cnt["months_with_picks"] += int(bool(names))
        ind_months.append(len(top))
        if raw:
            tg[d] = {s: 1.0 / len(names) for s in names} if names else {"0050": 1.0}
        else:
            tg[d] = build(d, names, sat, budget, cnt, ks)
    cnt["avg_te_k"] = round(float(np.mean(ks)), 3) if ks else None
    cnt["min_te_k"] = round(float(np.min(ks)), 3) if ks else None
    sw = [INVESTED - w.get("0050", 0) for w in tg.values()]
    cnt["avg_satellite_weight_pct"] = round(float(np.mean(sw)) * 100, 1)
    return tg, cnt


tg, cn = f06_targets()
_, RES["F06 產業輪動：前3產業×5檔 衛星25% TE6%"] = run(tg, R50, cn)
tg, _ = f06_targets(raw=True)
_, RES["F06 衛星單獨：前3產業×5檔等權"] = run(tg, R50)
log("F06")

tg, cn = satellite_strategy(sc_mid_trust, sat=0.30, budget=0.08, univ_fn=univ_mid)
_, RES["F09 中小型投信愛股 衛星30% TE8%"] = run(tg, R50, cn)
_, RES["F09 衛星單獨：中小型投信愛股20檔等權"] = run(sleeve_raw(sc_mid_trust, univ_fn=univ_mid), R50)
log("F09")

# ---------------- F07 季底作帳、F08 事件研究 ----------------
QE = [d for d in idx[(s_.groupby(idx.to_period("Q")).cumcount(ascending=False) == 0).values]
      if d >= pd.Timestamp(START) and POS[d] >= 11]


def univ_at(d):
    me = ME[ME <= d]
    return UNIV[me[-1]].index if len(me) else pd.Index([])


def f07(entry_off, exit_at_T_open):
    cnt, ks, tg = new_cnt(), [], {ME[0]: {"0050": INVESTED}}
    for T in QE:
        pT = POS[T]
        dd = idx[pT - entry_off - 1]
        u = univ_at(dd)
        sc = TRUST.loc[dd, u]
        sc = sc[sc > 0].dropna()
        names = list(sc.drop(TSMC, errors="ignore").sort_values(ascending=False).index[:20])
        cnt["months"] += 1
        cnt["months_with_picks"] += int(bool(names))
        tg[dd] = build(dd, names, 0.25, 0.06, cnt, ks)
        tg[idx[pT - 1] if exit_at_T_open else T] = {"0050": INVESTED}
    cnt["avg_te_k"] = round(float(np.mean(ks)), 3) if ks else None
    return tg, cnt


for eo in (10, 5):
    for xo in (False, True):
        tg, cn = f07(eo, xo)
        nm = f"F07 季底作帳 進場T-{eo} 出場{'T開盤' if xo else 'T+1開盤'}" + ("（主）" if (eo, xo) == (10, False) else "")
        _, RES[nm] = run(tg, R50, cn)
log("F07")


def event_study():
    rows = {"buy_top20_preQ": [], "buy_top20_postQ": [], "sell_top20_preQ": [], "sell_top20_postQ": []}
    when = {k: [] for k in rows}
    for T in QE:
        pT = POS[T]
        if pT + 20 >= len(idx):
            continue
        dd = idx[pT - 11]
        u = univ_at(dd)
        sc = TRUST.loc[dd, u].dropna()
        groups = {"buy": sc[sc > 0].sort_values(ascending=False).index[:20],
                  "sell": sc[sc < 0].sort_values().index[:20]}
        for g_, names in groups.items():
            if len(names) < 5:
                continue
            a0, a1 = idx[pT - 10], T
            b0, b1 = idx[pT + 1], idx[pT + 20]
            pre = (AC.loc[a1, names] / AO.loc[a0, names] - 1).dropna().mean() - (AC.loc[a1, "0050"] / AO.loc[a0, "0050"] - 1)
            post = (AC.loc[b1, names] / AO.loc[b0, names] - 1).dropna().mean() - (AC.loc[b1, "0050"] / AO.loc[b0, "0050"] - 1)
            for k_, v_ in ((f"{g_}_top20_preQ", pre), (f"{g_}_top20_postQ", post)):
                rows[k_].append(v_)
                when[k_].append(T >= pd.Timestamp("2022-01-01"))
    out = {}
    for k, v in rows.items():
        v = np.array(v, dtype=float)
        oos = np.array(when[k], dtype=bool)
        good = np.isfinite(v)
        v, oos = v[good], oos[good]
        if len(v) < 3:
            out[k] = {"n_quarters": int(len(v))}
            continue
        out[k] = {"n_quarters": int(len(v)), "mean_excess_pct": round(float(v.mean()) * 100, 2),
                  "median_excess_pct": round(float(np.median(v)) * 100, 2),
                  "t_stat": round(float(v.mean() / (v.std(ddof=1) / np.sqrt(len(v)))), 2) if v.std(ddof=1) > 0 else None,
                  "hit_rate_pct": round(float((v > 0).mean()) * 100, 1),
                  "is_mean_excess_pct": round(float(v[~oos].mean()) * 100, 2) if (~oos).any() else None,
                  "oos_mean_excess_pct": round(float(v[oos].mean()) * 100, 2) if oos.any() else None}
    return out


DIAG["F08_event_study（相對0050超額報酬，pre=[T-10開盤,T收盤]，post=[T+1開盤,T+20收盤]）"] = event_study()
log("F08")

# ---------------- F10 外資資金流水位 ----------------
for W in (20, 60):
    flow = MKT_FLOW.rolling(W, min_periods=int(W * 0.75)).sum().shift(1)
    lvl = pd.Series(np.where(flow > 0, INVESTED, 0.75), index=idx)
    lvl[flow.isna()] = INVESTED
    wk = lvl.loc[WE]
    tg = changes_only(pd.DataFrame({"0050": wk}))
    sw = int((wk[wk.index >= START].diff().abs() > 0).sum())
    nm = f"F10 外資資金流水位 {W}日" + ("（主）" if W == 20 else "")
    _, RES[nm] = run(tg, R50, {"switches": sw, "weeks_low_level_pct": round(float((wk[wk.index >= START] < 0.9).mean()) * 100, 1)})
log("F10")

# ---------------- F11 台積電 10% 上限 ----------------
def f11(capped):
    cnt = {"months": 0, "tsmc_cap_binding_months": 0, "other_stock_cap_binding_months": 0}
    tg, west = {}, {}
    for d in ME:
        if TSMC not in cols or np.isnan(AC.loc[d, TSMC]):
            continue
        u = UNIV[d]
        X = u.drop(TSMC, errors="ignore").iloc[:49]
        wX = X / X.sum()
        p_ = POS[d]
        lo = max(0, p_ - TE_WIN + 1)
        rX = Rd[wX.index].iloc[lo:p_ + 1].fillna(0.0).values @ wX.values
        rT = Rd[TSMC].iloc[lo:p_ + 1].fillna(0.0).values
        rb = r50.iloc[lo:p_ + 1].values
        x, y = rT - rX, rb - rX
        w = float(np.clip((x @ y) / (x @ x), 0.1, 0.8)) if (x @ x) > 0 else 0.3
        west.setdefault(d.year, []).append(w)
        t = INVESTED * w
        if capped and t > SINGLE_CAP:
            t = SINGLE_CAP
            cnt["tsmc_cap_binding_months"] += 1
        rest = (INVESTED - t) * wX
        for _ in range(5):
            over = rest > SINGLE_CAP
            if not over.any():
                break
            cnt["other_stock_cap_binding_months"] += 1
            ex = (rest[over] - SINGLE_CAP).sum()
            rest[over] = SINGLE_CAP
            rest[~over] += ex * rest[~over] / rest[~over].sum()
        cnt["months"] += 1
        tg[d] = {TSMC: t, **{s: float(v) for s, v in rest.items()}}
    return tg, cnt, {str(k): round(float(np.mean(v)), 3) for k, v in west.items()}


if TSMC in cols:
    tg, cn, west = f11(False)
    _, RES["F11a 指數複製代理（台積電不設上限）"] = run(tg, R50, cn)
    tg, cn, _ = f11(True)
    _, RES["F11b 指數複製代理（台積電 ≤10%）"] = run(tg, R50, cn)
    DIAG["F11_estimated_tsmc_weight_in_0050_by_year"] = west
log("F11")

cov = {"stocks": int(len(stocks)), "first_date": str(idx[0].date()), "last_date": str(idx[-1].date()),
       "month_ends": int(len(ME)), "quarter_ends": int(len(QE)), "revenue_rows": int(len(rv)),
       "inst_rows": int(len(inst)), "industries": int(IND[stocks].nunique()),
       "universe_size_min": int(min(len(v) for v in UNIV.values())),
       "universe_300th_adv60_median_mnTWD": round(float(np.median([v.iloc[-1] for v in UNIV.values() if len(v)])) / 1e6, 1),
       "runtime_sec": round(time.time() - T0, 1)}
out = {"coverage": cov, "diag": DIAG, "results": RES}
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
for k, v in RES.items():
    a, i, o = v["all"], v["is"], v["oos"]
    print(f"{k:<36} ALL {a['cagr']:>6}/{a['mdd']:>6}/{a['sharpe']:>5} TE{a.get('te')} IR{a.get('ir')} | IS {i and i['cagr']} "
          f"OOS {o and o['cagr']} | 換手{v['turnover_two_sided_per_year']} 2x{v['cagr_cost2x']} {v.get('limits', '')}")
print(json.dumps(cov, ensure_ascii=False))
print(json.dumps(DIAG, ensure_ascii=False, indent=1))
