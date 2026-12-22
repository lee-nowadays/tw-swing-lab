"""S&P 500 個股新因子（2026-12-22）：低波動、短期反轉、靠近 52 週高點。
用法：python -I research_new/bt_stocks.py <usdata_dir> <sp500_hist_csv> <out.json>
限制：資料只有「現在還查得到」的股票（下市的多半沒有）→ 存活者偏差，所以一定和同一個股票池的等權重比。
"""
import glob
import json
import sys

import numpy as np
import pandas as pd

D, HIST, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
SIDE = 0.0010  # 每邊 10bp（個股 15bp 在 r 的規格；這裡再做壓力測試）

parts = [pd.read_csv(f, parse_dates=["date"], usecols=["date", "ticker", "open", "close", "adj_close", "volume"])
         for f in sorted(glob.glob(f"{D}/s[0-9].csv.gz"))]
s = pd.concat(parts)
s = s[s.date >= "1999-01-01"]
k = (s.adj_close / s.close).replace([np.inf, -np.inf], np.nan)
s["aopen"] = s.open * k
C = s.pivot_table(index="date", columns="ticker", values="adj_close")
O = s.pivot_table(index="date", columns="ticker", values="aopen")
V = s.pivot_table(index="date", columns="ticker", values="volume") * s.pivot_table(index="date", columns="ticker", values="close")
O = O.where(O > 0).fillna(C.shift(1))
idx = C.index

h = pd.read_csv(HIST, parse_dates=["date"])
rows = []
for d, t in zip(h.date, h.tickers):
    ss = set(t.split(","))
    rows.append(pd.Series([c in ss for c in C.columns], index=C.columns, name=d))
M = pd.DataFrame(rows)
M = M[~M.index.duplicated(keep="last")]
M = M.reindex(M.index.union(idx)).ffill().reindex(idx).fillna(False).astype(bool)

e = pd.read_csv(f"{D}/etf.csv.gz", parse_dates=["date"])
spy = e[e.ticker == "SPY"].set_index("date").adj_close.reindex(idx)
ief = e[e.ticker == "IEF"].set_index("date")
ief_c = ief.adj_close.reindex(idx)
ief_o = (ief.open * ief.adj_close / ief.close).reindex(idx)

ret_cc = C / C.shift(1) - 1
on = (O / C.shift(1) - 1)
intra = (C / O - 1)


def run(W, side=SIDE, hedge=None):
    """W：成交日開盤要持有的權重（列＝日）。hedge：同 index 的 IEF 權重。"""
    W = W.reindex(idx).fillna(0.0)
    held = W.shift(1).fillna(0.0)
    r_on = (held * on.fillna(0.0)).sum(axis=1)
    r_in = (W * intra.fillna(0.0)).sum(axis=1)
    if hedge is not None:
        hd = hedge.reindex(idx).fillna(0.0)
        hh = hd.shift(1).fillna(0.0)
        r_on += hh * (ief_o / ief_c.shift(1) - 1).fillna(0.0)
        r_in += hd * (ief_c / ief_o - 1).fillna(0.0)
        turn = (W - held).abs().sum(axis=1) + (hd - hh).abs()
    else:
        turn = (W - held).abs().sum(axis=1)
    r = (1 + r_on) * (1 + r_in) - 1 - turn * side
    return r, float(turn.sum() / (len(idx) / 252))


def stats(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    cagr = eq.iloc[-1] ** (1 / yrs) - 1
    mdd = (eq / eq.cummax() - 1).min()
    vol = r.std() * np.sqrt(252)
    return {"cagr": round(cagr * 100, 1), "mdd": round(mdd * 100, 1), "sharpe": round(r.mean() * 252 / vol, 2)}


def split(r, start="2001-01-01"):
    r = r[r.index >= start]
    return {"all": stats(r), "is": stats(r[r.index < "2022-01-01"]), "oos": stats(r[r.index >= "2022-01-01"])}


s_ = pd.Series(idx, index=idx)
month_end = s_.groupby(idx.to_period("M")).cumcount(ascending=False) == 0
week_end = s_.groupby(idx.to_period("W-FRI")).cumcount(ascending=False) == 0


def hold_from(signal_days, picks_fn):
    """在 signal_days 收盤選股，下一個交易日開盤換倉，持有到下一次。"""
    W = pd.DataFrame(np.nan, index=idx, columns=C.columns)
    for d in idx[signal_days.values]:
        p = picks_fn(d)
        row = pd.Series(0.0, index=C.columns)
        if len(p):
            row[p] = 1.0 / len(p)
        W.loc[d] = row
    return W.ffill().fillna(0.0).shift(1).fillna(0.0)


vol252 = ret_cc.rolling(252, min_periods=200).std()
liq = V.rolling(60, min_periods=40).median()
mom5 = C / C.shift(5) - 1
ma200 = C.rolling(200, min_periods=180).mean()
hi252 = C.rolling(252, min_periods=200).max()
near = C / hi252


def elig(d):
    m = M.loc[d] & C.loc[d].notna() & vol252.loc[d].notna()
    return m[m].index


R = {}
# 基準：同一個股票池（現在查得到的成份股）每月等權重
R["基準 成份股等權重（同股票池）"] = run(hold_from(month_end, elig))
# SPY 另算（不在個股表裡）
spy_o = (e[e.ticker == "SPY"].set_index("date").pipe(lambda x: x.open * x.adj_close / x.close)).reindex(idx)
r_spy = ((spy_o / spy.shift(1)) * (spy / spy_o) - 1).fillna(0.0)
R["基準 SPY"] = (r_spy, 0.0)

# L1 低波動 50 檔
for n in (30, 50, 100):
    R[f"L1 低波動{n}檔"] = run(hold_from(month_end, lambda d, n=n: vol252.loc[d, elig(d)].nsmallest(n).index))
# L1h 低波動 50 檔 + SPY 跌破 200MA 改 IEF
spy_dn = (spy < spy.rolling(200).mean())
W = hold_from(month_end, lambda d: vol252.loc[d, elig(d)].nsmallest(50).index)
off = spy_dn.where(month_end).ffill().shift(1).fillna(False).astype(bool)
R["L1h 低波動50＋SPY200MA避險"] = run(W.mul(~off, axis=0), hedge=off.astype(float))

# R1 短期反轉：每週五選 5 日跌最多 20 檔（流動性前半），持一週
def rev(d, n=20, trend=False):
    el = elig(d)
    l = liq.loc[d, el].dropna()
    el = l[l >= l.median()].index
    if trend:
        el = el[(C.loc[d, el] > ma200.loc[d, el]).values]
    return mom5.loc[d, el].dropna().nsmallest(n).index


R["R1 短期反轉20檔週換"] = run(hold_from(week_end, rev))
R["R1t 短期反轉20檔（只挑200MA上）"] = run(hold_from(week_end, lambda d: rev(d, 20, True)))
R["R1t 同上 成本加倍"] = run(hold_from(week_end, lambda d: rev(d, 20, True)), side=SIDE * 2)

# H1 最靠近 52 週高點 50 檔（月換）
R["H1 靠近52週高50檔"] = run(hold_from(month_end, lambda d: near.loc[d, elig(d)].dropna().nlargest(50).index))

out = {k: {"turnover_per_year": round(t, 1), **split(r)} for k, (r, t) in R.items()}
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
f = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}"
for k, v in out.items():
    print(f"{k:<28} 換手{v['turnover_per_year']:>6} ALL {f(v['all'])} IS {f(v['is'])} OOS {f(v['oos'])}")
