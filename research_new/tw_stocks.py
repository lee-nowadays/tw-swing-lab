"""台股個股新因子（2026-12-23）：只在 GitHub Actions 讀研究資料庫跑，只輸出彙總數字，不輸出任何原始資料。
用法：python research_new/tw_stocks.py <twswing.sqlite> <out.json>
股票池：每月底，上市櫃普通股（4 碼、非 0 開頭）、過去 60 日平均成交金額前 300 名（含後來下市的）。
每月底收盤選股，下個交易日開盤等權買進，持有一個月。成本：手續費 0.1425%×6 折、賣出證交稅 0.3%、每邊滑價 0.1%。
策略（事先固定）：
  F1 低波動 30 檔（過去 250 日日報酬標準差最小）
  F2 高殖利率 30 檔（過去 365 天除息參考價跌幅加總）
  F3 投信 20 日買超佔成交金額 前 30
  F4 短期反轉：每週五選過去 5 日跌最多 30 檔，持一週
  F5 低波動＋高殖利率：兩個排名相加前 30
基準：同股票池等權重（月換）、0050。
"""
import json
import sqlite3
import sys

import numpy as np
import pandas as pd

DB, OUT = sys.argv[1], sys.argv[2]
BUY = 0.001425 * 0.6 + 0.001
SELL = 0.001425 * 0.6 + 0.003 + 0.001
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, open, close, turnover FROM prices WHERE date >= '2014-01-01'", c,
                parse_dates=["date"])
common = p.stock_id.str.fullmatch(r"[1-9]\d{3}")
p = p[common | (p.stock_id == "0050")]
ca = pd.read_sql("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions", c, parse_dates=["date"])
ca = ca[(ca.before_price > 0) & (ca.after_price > 0)]
inst = pd.read_sql("SELECT stock_id, date, trust_net FROM institutional WHERE date >= '2014-01-01'", c, parse_dates=["date"])

C = p.pivot(index="date", columns="stock_id", values="close")
O = p.pivot(index="date", columns="stock_id", values="open")
TV = p.pivot(index="date", columns="stock_id", values="turnover")
idx = C.index
# 還原：生效日之前的價格乘上 after/before
F = pd.DataFrame(1.0, index=idx, columns=C.columns)
for r in ca[ca.stock_id.isin(C.columns)].itertuples():
    ratio = r.after_price / r.before_price
    if 0.05 < ratio < 20:
        F.loc[F.index < r.date, r.stock_id] *= ratio
AC, AO = C * F, (O * F)
AO = AO.where(AO > 0).fillna(AC.shift(1))

# 殖利率：過去 365 天除息（dividend）參考價跌幅加總
dv = ca[ca.kind == "dividend"].copy()
dv["y"] = 1 - dv.after_price / dv.before_price
dv = dv[(dv.y > 0) & (dv.y < 0.5)]
Y = dv.pivot_table(index="date", columns="stock_id", values="y", aggfunc="sum").reindex(idx).fillna(0.0)
Y = Y.reindex(columns=C.columns).fillna(0.0).rolling(250, min_periods=1).sum()

T = inst.pivot_table(index="date", columns="stock_id", values="trust_net").reindex(idx).reindex(columns=C.columns)
T = T.fillna(0.0).where(C.notna())  # 沒有資料列＝投信當天沒買賣
trust_ratio = (T * C).rolling(20, min_periods=15).sum() / TV.rolling(20, min_periods=15).sum()

ret = AC / AC.shift(1) - 1
vol = ret.rolling(250, min_periods=200).std()
liq = TV.rolling(60, min_periods=40).mean()
on = (AO / AC.shift(1) - 1).fillna(0.0)
intra = (AC / AO - 1).fillna(0.0)
stocks = [s for s in C.columns if s != "0050"]

s_ = pd.Series(idx, index=idx)
month_end = (s_.groupby(idx.to_period("M")).cumcount(ascending=False) == 0).values
week_end = (s_.groupby(idx.to_period("W-FRI")).cumcount(ascending=False) == 0).values


def universe(d):
    l = liq.loc[d, stocks].dropna()
    l = l[C.loc[d, l.index].notna()]
    return l.nlargest(300).index


def run(W):
    held = W.shift(1).fillna(0.0)
    r = (held * on).sum(axis=1)
    dw = W - held
    cost = (dw.clip(lower=0) * BUY).sum(axis=1) + ((-dw).clip(lower=0) * SELL).sum(axis=1)
    r = (1 + r) * (1 + (W * intra).sum(axis=1)) - 1 - cost
    return r, float(dw.abs().sum(axis=1).sum() / (len(idx) / 252))


def weights(days, pick):
    W = pd.DataFrame(np.nan, index=idx, columns=C.columns)
    for d in idx[days]:
        if d < pd.Timestamp("2015-06-01"):
            continue
        ps = list(pick(d))
        row = pd.Series(0.0, index=C.columns)
        if ps:
            row[ps] = 1.0 / len(ps)
        W.loc[d] = row
    W = W.ffill().fillna(0.0).shift(1).fillna(0.0)
    # 持有期間下市（之後沒有價格）：那天之後權重歸零，算當作以最後價格出場
    return W.where(AC.notna() | (W == 0), 0.0)


def stats(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    mdd = (eq / eq.cummax() - 1).min()
    vol_ = r.std() * np.sqrt(252)
    return {"cagr": round(cagr * 100, 1), "mdd": round(mdd * 100, 1), "sharpe": round(r.mean() * 252 / vol_, 2)}


def split(r):
    r = r[r.index >= "2016-01-01"]
    return {"all": stats(r), "is": stats(r[r.index < "2022-01-01"]), "oos": stats(r[r.index >= "2022-01-01"])}


R = {}
if "0050" in C.columns:
    R["基準 0050"] = run(pd.DataFrame({"0050": 1.0}, index=idx).reindex(columns=C.columns).fillna(0.0))
R["基準 流動性前300等權"] = run(weights(month_end, universe))
R["F1 低波動30"] = run(weights(month_end, lambda d: vol.loc[d, universe(d)].dropna().nsmallest(30).index))
R["F2 高殖利率30"] = run(weights(month_end, lambda d: Y.loc[d, universe(d)].nlargest(30).index))
R["F3 投信20日買超比 前30"] = run(weights(month_end, lambda d: trust_ratio.loc[d, universe(d)].dropna().nlargest(30).index))
R["F4 短期反轉30 週換"] = run(weights(week_end, lambda d: (AC.loc[d] / AC.shift(5).loc[d] - 1)[universe(d)].dropna().nsmallest(30).index))


def lv_dy(d):
    u = universe(d)
    v = vol.loc[d, u].dropna()
    y = Y.loc[d, v.index]
    score = v.rank() + (-y).rank()
    return score.nsmallest(30).index


R["F5 低波動＋高殖利率30"] = run(weights(month_end, lv_dy))

cov = {"stocks_in_db": int(len(stocks)), "first_date": str(idx[0].date()), "last_date": str(idx[-1].date()),
       "inst_stocks": int(inst.stock_id.nunique()), "div_events": int(len(dv))}
out = {"coverage": cov}
for k, (r, t) in R.items():
    out[k] = {"turnover_per_year": round(t, 1), **split(r)}
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
f = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}"
print(cov)
for k, v in out.items():
    if k != "coverage":
        print(f"{k:<22} 換手{v['turnover_per_year']:>6} ALL {f(v['all'])} IS {f(v['is'])} OOS {f(v['oos'])}")
