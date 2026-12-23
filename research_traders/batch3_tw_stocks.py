"""第 3 批：台股個股策略（B01 Darvas、B02 CAN SLIM 代理、B03 Minervini 樣板、B04 52 週新高、B05 12-1 動能、C04 除息等填息）。
只在 GitHub Actions 讀加密研究資料庫跑；只輸出彙總數字，不輸出原始資料。
用法：python research_traders/batch3_tw_stocks.py <twswing.sqlite> <repo_root> <out.json>
共同設定：
- 股票池：每月底上市櫃普通股（4 碼、非 0 開頭）中，過去 60 日平均成交金額前 300 名（含後來下市的）。
- 價格用除權息還原；收盤決定、下一個交易日開盤成交。
- 成本：手續費 0.1425%×6 折、賣出證交稅 0.3%、每邊滑價 0.1%。
- 月換股策略等權持有到下個月底；事件型（Darvas、除息）每檔 5%、最多 20 檔，其餘現金不計息。
- 2016-01-01 起算，IS 2016–2021、OOS 2022 起。
"""
import json
import sqlite3
import sys

import numpy as np
import pandas as pd

DB, REPO, OUT = sys.argv[1:4]
BUY = 0.001425 * 0.6 + 0.001
SELL = 0.001425 * 0.6 + 0.003 + 0.001
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, open, high, low, close, turnover FROM prices WHERE date >= '2013-06-01'", c,
                parse_dates=["date"])
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}") | (p.stock_id == "0050")]
ca = pd.read_sql("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions", c, parse_dates=["date"])
ca = ca[(ca.before_price > 0) & (ca.after_price > 0)]
rev = pd.read_sql("SELECT stock_id, date, revenue_year, revenue_month, revenue FROM month_revenue", c, parse_dates=["date"])

piv = lambda col: p.pivot(index="date", columns="stock_id", values=col)  # noqa: E731
C, O, H, L, TV = piv("close"), piv("open"), piv("high"), piv("low"), piv("turnover")
idx = C.index
F = pd.DataFrame(1.0, index=idx, columns=C.columns)
for r in ca[ca.stock_id.isin(C.columns)].itertuples():
    ratio = r.after_price / r.before_price
    if 0.05 < ratio < 20:
        F.loc[F.index < r.date, r.stock_id] *= ratio
AC, AO, AH, AL = C * F, O * F, H * F, L * F
AO = AO.where(AO > 0).fillna(AC.shift(1))
on = (AO / AC.shift(1) - 1).fillna(0.0)
intra = (AC / AO - 1).fillna(0.0)
stocks = [s for s in C.columns if s != "0050"]
liq = TV.rolling(60, min_periods=40).mean()
s_ = pd.Series(idx, index=idx)
ME = (s_.groupby(idx.to_period("M")).cumcount(ascending=False) == 0).values

tw = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"])
taiex = tw[tw.stock_id == "TAIEX"].set_index("date").close.reindex(idx).ffill()
mkt_up = taiex > taiex.rolling(200).mean()


def universe(d):
    l_ = liq.loc[d, stocks].dropna()
    l_ = l_[C.loc[d, l_.index].notna()]
    return l_.nlargest(300).index


UNIV = {d: universe(d) for d in idx[ME] if d >= pd.Timestamp("2015-01-01")}
_um = pd.DataFrame(np.nan, index=idx, columns=C.columns)
for d, u in UNIV.items():
    _um.loc[d] = 0.0
    _um.loc[d, u] = 1.0
U_MASK = _um.ffill().fillna(0.0).astype(bool)


def run(W):
    """W：每天「開盤後」的權重。回傳 (日報酬, 年換手)。"""
    held = W.shift(1).fillna(0.0)
    r = (held * on).sum(axis=1)
    dw = W - held
    cost = (dw.clip(lower=0) * BUY).sum(axis=1) + ((-dw).clip(lower=0) * SELL).sum(axis=1)
    r = (1 + r) * (1 + (W * intra).sum(axis=1)) - 1 - cost
    return r, float(dw.abs().sum(axis=1)[idx >= "2016-01-01"].sum() / (len(idx[idx >= "2016-01-01"]) / 252))


def monthly(pick, gate=None):
    W = pd.DataFrame(np.nan, index=idx, columns=C.columns)
    for d in idx[ME]:
        if d < pd.Timestamp("2015-06-01"):
            continue
        ps = list(pick(d)) if (gate is None or gate[d]) else []
        row = pd.Series(0.0, index=C.columns)
        if ps:
            row[ps] = 1.0 / len(ps)
        W.loc[d] = row
    W = W.ffill().fillna(0.0).shift(1).fillna(0.0)
    return W.where(AC.notna() | (W == 0), 0.0)


def stats(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    mdd = (eq / eq.cummax() - 1).min()
    v = r.std() * np.sqrt(252)
    return {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 1), "sharpe": round(r.mean() * 252 / v, 2) if v else 0}


def split(r):
    r = r[r.index >= "2016-01-01"]
    return {"all": stats(r), "is": stats(r[r.index < "2022-01-01"]), "oos": stats(r[r.index >= "2022-01-01"])}


R, EXTRA = {}, {}
R["基準 0050"] = run(pd.DataFrame({"0050": 1.0}, index=idx).reindex(columns=C.columns).fillna(0.0))
R["基準 流動性前300等權"] = run(monthly(lambda d: UNIV[d]))

# 共用指標
hi250, lo250 = AC.rolling(250, min_periods=200).max(), AC.rolling(250, min_periods=200).min()
m50, m150, m200 = (AC.rolling(n, min_periods=n).mean() for n in (50, 150, 200))
ret = lambda n: AC / AC.shift(n) - 1  # noqa: E731
rs_raw = 0.4 * ret(63) + 0.2 * ret(126) + 0.2 * ret(189) + 0.2 * ret(252)

# B05 12-1 個月動能前 30
mom121 = AC.shift(21) / AC.shift(252) - 1
R["B05 12-1 動能前30"] = run(monthly(lambda d: mom121.loc[d, UNIV[d]].dropna().nlargest(30).index))
R["B05 12-1 動能前30＋大盤200MA"] = run(monthly(lambda d: mom121.loc[d, UNIV[d]].dropna().nlargest(30).index, mkt_up))
# B04 最接近 52 週高前 30
near = AC / hi250
R["B04 最接近52週高前30"] = run(monthly(lambda d: near.loc[d, UNIV[d]].dropna().nlargest(30).index))


# B03 Minervini 趨勢樣板（8 條全中；RS 用股票池內百分位）：月底全部符合的股票，最多 30 檔（RS 高的優先）
def minervini(d, cap=30):
    u = UNIV[d]
    c_ = AC.loc[d, u]
    rs = rs_raw.loc[d, u].rank(pct=True) * 100
    ok = ((c_ > m150.loc[d, u]) & (c_ > m200.loc[d, u]) & (m150.loc[d, u] > m200.loc[d, u])
          & (m200.loc[d, u] > m200.shift(21).loc[d, u]) & (m50.loc[d, u] > m150.loc[d, u])
          & (c_ > m50.loc[d, u]) & (c_ >= 1.3 * lo250.loc[d, u]) & (c_ >= 0.75 * hi250.loc[d, u]) & (rs >= 70))
    sel = rs[ok.fillna(False)]
    EXTRA.setdefault("B03_count", []).append(int(len(sel)))
    return sel.nlargest(cap).index


R["B03 Minervini 樣板 最多30"] = run(monthly(minervini))
R["B03 Minervini 樣板＋大盤200MA"] = run(monthly(minervini, mkt_up))

# B02 CAN SLIM 代理：月營收年增 > 25%（最新月與近 3 月平均）、近 12 月營收年增 > 20%、離 52 週高 15% 內、RS 前 20%、大盤 200MA 上
rv = rev.dropna(subset=["revenue"]).copy()
rv["ym"] = rv.revenue_year * 12 + rv.revenue_month
rv = rv.sort_values(["stock_id", "ym"])
g = rv.groupby("stock_id")
rv["yoy"] = rv.revenue / g.revenue.shift(12) - 1
rv.loc[(g.ym.shift(12) != rv.ym - 12), "yoy"] = np.nan
rv["yoy3"] = g.revenue.transform(lambda x: x.rolling(3).sum())
rv["yoy3"] = rv.yoy3 / g.yoy3.shift(12) - 1
rv["r12"] = g.revenue.transform(lambda x: x.rolling(12).sum())
rv["yoy12"] = rv.r12 / g.r12.shift(12) - 1
rv["avail"] = rv.date + pd.Timedelta(days=10)  # 法定每月 10 日前公布


def latest_rev(d, col):
    x = rv[rv.avail <= d].groupby("stock_id")[col].last()
    return x


def canslim(d):
    u = UNIV[d]
    y1, y3, y12 = latest_rev(d, "yoy").reindex(u), latest_rev(d, "yoy3").reindex(u), latest_rev(d, "yoy12").reindex(u)
    rs = rs_raw.loc[d, u].rank(pct=True)
    ok = (y1 > 0.25) & (y3 > 0.25) & (y12 > 0.20) & (near.loc[d, u] >= 0.85) & (rs >= 0.8)
    sel = rs[ok.fillna(False)]
    EXTRA.setdefault("B02_count", []).append(int(len(sel)))
    return sel.nlargest(30).index


R["B02 CANSLIM 代理（營收）＋大盤200MA"] = run(monthly(canslim, mkt_up))


# ---------- 事件型：每檔 5%、最多 20 檔 ----------
def event_portfolio(entries, exits, prio):
    """entries/exits：DataFrame bool（收盤訊號）。隔天開盤進出。"""
    ent, ex = entries.values, exits.values
    pr = prio.values
    alive = AC.notna().values
    W = np.zeros(C.shape)
    hold = np.zeros(C.shape[1], bool)
    trades = 0
    for i in range(len(idx) - 1):
        # 今天收盤的訊號 → 明天開盤生效
        hold = hold & ~ex[i] & alive[i + 1]
        cand = np.where(ent[i] & ~hold & alive[i + 1])[0]
        room = 20 - hold.sum()
        if room > 0 and len(cand):
            order = cand[np.argsort(-np.nan_to_num(pr[i, cand], nan=-9))][:room]
            hold[order] = True
            trades += len(order)
        W[i + 1] = hold * 0.05
    return pd.DataFrame(W, index=idx, columns=C.columns), trades


# B01 Darvas 箱型
def darvas(hv, lv, cv, newhigh):
    n = len(cv)
    entry = np.zeros(n, bool)
    exit_ = np.zeros(n, bool)
    state, top, bot, cnt, stop = 0, np.nan, np.nan, 0, np.nan  # 0 無箱 1 定頂中 2 定底中 3 有箱
    holding = False
    for t in range(n):
        h, l_, c_ = hv[t], lv[t], cv[t]
        if np.isnan(c_):
            state, holding = 0, False
            continue
        if holding and not np.isnan(stop) and c_ < stop:
            exit_[t], holding = True, False
        if state == 0:
            if newhigh[t]:
                state, top, cnt = 1, h, 0
        elif state == 1:
            if h > top:
                top, cnt = h, 0
            else:
                cnt += 1
                if cnt >= 3:
                    state, bot, cnt = 2, l_, 0
        elif state == 2:
            if h > top:
                state, top, cnt = 1, h, 0
            elif l_ < bot:
                bot, cnt = l_, 0
            else:
                cnt += 1
                if cnt >= 3:
                    state = 3
        elif state == 3:
            if c_ > top:
                if not holding:
                    entry[t] = True
                    holding = True
                stop = bot
                state, top, cnt = 1, h, 0
            elif c_ < bot:
                state = 0
        if state == 3 and holding:
            stop = max(stop, bot) if not np.isnan(stop) else bot
    return entry, exit_


newhigh = (AH >= AH.rolling(250, min_periods=200).max()).fillna(False).values
E = np.zeros(C.shape, bool)
X = np.zeros(C.shape, bool)
for j, s in enumerate(C.columns):
    if s == "0050":
        continue
    e, x = darvas(AH[s].values, AL[s].values, AC[s].values, newhigh[:, j])
    E[:, j], X[:, j] = e, x
Ed = pd.DataFrame(E, index=idx, columns=C.columns) & U_MASK
Xd = pd.DataFrame(X, index=idx, columns=C.columns)
Wd, nd = event_portfolio(Ed, Xd, rs_raw)
R["B01 Darvas 箱型（20檔×5%）"] = run(Wd)
EXTRA["B01_trades"] = nd
EXTRA["B01_avg_exposure"] = round(float(Wd[idx >= "2016-01-01"].sum(axis=1).mean()) * 100, 1)
Wd2, _ = event_portfolio(Ed & mkt_up.values[:, None], Xd, rs_raw)
R["B01 Darvas＋大盤200MA才進場"] = run(Wd2)

# C04 除息日買進、填息（收盤 ≥ 除息前收盤）或 60 個交易日賣；殖利率 ≥ 3%
dv = ca[(ca.kind == "dividend") & ca.stock_id.isin(C.columns)].copy()
dv["y"] = 1 - dv.after_price / dv.before_price
dv = dv[(dv.y >= 0.03) & (dv.y < 0.5)]
ent = pd.DataFrame(False, index=idx, columns=C.columns)
fill_px = pd.DataFrame(np.nan, index=idx, columns=C.columns)
for r in dv.itertuples():
    j = idx.searchsorted(r.date)
    if j < 1 or j >= len(idx):
        continue
    ent.iloc[j - 1, ent.columns.get_loc(r.stock_id)] = True  # 除息前一天收盤決定 → 除息日開盤買
    fill_px.iloc[j:j + 60, fill_px.columns.get_loc(r.stock_id)] = r.before_price
ent = ent & U_MASK
filled = (C >= fill_px) & fill_px.notna()
timeout = fill_px.isna() & fill_px.shift(1).notna()
Wc, nc = event_portfolio(ent, filled | timeout, dv.set_index("stock_id").y.groupby(level=0).max().reindex(C.columns)
                         .pipe(lambda s: pd.DataFrame(np.tile(s.values, (len(idx), 1)), index=idx, columns=C.columns)))
R["C04 除息日買、填息或60日賣（殖利率≥3%）"] = run(Wc)
EXTRA["C04_trades"] = nc
EXTRA["C04_avg_exposure"] = round(float(Wc[idx >= "2016-01-01"].sum(axis=1).mean()) * 100, 1)


# ---------- 檢查：大盤濾網為什麼讓 B05/B03 變差那麼多（只輸出彙總） ----------
DIAG = {}
gate_me = mkt_up[pd.Series(ME, index=idx)]
gate_me = gate_me[gate_me.index >= "2015-12-01"]
DIAG["months"] = int(len(gate_me))
DIAG["months_gate_off"] = int((~gate_me).sum())
for name in ("B05 12-1 動能前30", "B03 Minervini 樣板 最多30", "基準 流動性前300等權"):
    r = R[name][0]
    r = r[r.index >= "2016-01-01"]
    mr = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    g = gate_me.copy()
    g.index = (g.index.to_period("M") + 1)
    g = g.reindex(mr.index)
    DIAG[name] = {"next_month_mean_pct_when_gate_on": round(float(mr[g == True].mean()) * 100, 2),  # noqa: E712
                  "next_month_mean_pct_when_gate_off": round(float(mr[g == False].mean()) * 100, 2),  # noqa: E712
                  "yearly_pct": {str(y): round(float(v) * 100, 1) for y, v in ((1 + r).groupby(r.index.year).prod() - 1).items()}}
for name in ("B05 12-1 動能前30＋大盤200MA", "B03 Minervini 樣板＋大盤200MA"):
    r = R[name][0]
    r = r[r.index >= "2016-01-01"]
    DIAG[name] = {"yearly_pct": {str(y): round(float(v) * 100, 1) for y, v in ((1 + r).groupby(r.index.year).prod() - 1).items()}}
tx = taiex[taiex.index >= "2016-01-01"]
DIAG["taiex_yearly_pct"] = {str(y): round(float(v) * 100, 1) for y, v in (tx.groupby(tx.index.year).last() / tx.groupby(tx.index.year).first() - 1).items()}

out = {"coverage": {"stocks": int(len(stocks)), "first": str(idx[0].date()), "last": str(idx[-1].date()),
                    "revenue_rows": int(len(rv)), "div_events_ge3pct": int(len(dv))}}
for k in ("B03_count", "B02_count"):
    if k in EXTRA:
        v = EXTRA.pop(k)
        out[k.replace("count", "picks_per_month")] = {"mean": round(float(np.mean(v)), 1), "min": int(np.min(v)), "max": int(np.max(v))}
out["events"] = EXTRA
out["diag"] = DIAG
for k, (r, t) in R.items():
    out[k] = {"turnover_per_year": round(t, 1), **split(r)}
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
fm = lambda x: f"{x['cagr']:>6}/{x['mdd']:>6}/{x['sharpe']:>5}"  # noqa: E731
for k, v in out.items():
    if isinstance(v, dict) and "all" in v:
        print(f"{k:<36} 換手{v['turnover_per_year']:>6} ALL {fm(v['all'])} IS {fm(v['is'])} OOS {fm(v['oos'])}")
    else:
        print(k, v)
