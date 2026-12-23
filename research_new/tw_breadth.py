"""第十批：台股市場寬度（全市場普通股站上自己 200 日線的比例）當正二開關。只在 Actions 跑，只輸出彙總數字。
用法：python research_new/tw_breadth.py <twswing.sqlite> <repo_root> <out.json>
寬度用還原價、200 日線至少 180 天資料才算；ETF 價格用 repo 的 data/market（0050、00631L、加權）。
"""
import json
import sqlite3
import sys

import numpy as np
import pandas as pd

DB, REPO, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
BUY = 0.001425 * 0.6 + 0.001
SELL = 0.001425 * 0.6 + 0.001 + 0.001

c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, close FROM prices WHERE date >= '2014-01-01'", c, parse_dates=["date"])
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}")]
ca = pd.read_sql("SELECT stock_id, date, before_price, after_price FROM corporate_actions", c, parse_dates=["date"])
C = p.pivot(index="date", columns="stock_id", values="close")
F = pd.DataFrame(1.0, index=C.index, columns=C.columns)
for r in ca[ca.stock_id.isin(C.columns) & (ca.before_price > 0) & (ca.after_price > 0)].itertuples():
    ratio = r.after_price / r.before_price
    if 0.05 < ratio < 20:
        F.loc[F.index < r.date, r.stock_id] *= ratio
A = C * F
m200 = A.rolling(200, min_periods=180).mean()
valid = m200.notna() & A.notna()
breadth = ((A > m200) & valid).sum(axis=1) / valid.sum(axis=1).replace(0, np.nan) * 100

# ETF
px = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"])
cae = pd.read_csv(f"{REPO}/data/market/corporate_actions.csv", parse_dates=["date"])
E = {}
for sid, d in px.groupby("stock_id"):
    d = d.set_index("date").sort_index()[["open", "close"]].astype(float)
    f = pd.Series(1.0, index=d.index)
    for _, r in cae[cae.stock_id == sid].iterrows():
        f[d.index < r.date] *= r.after_price / r.before_price
    E[sid] = d.mul(f, axis=0)
idx = E["0050"].index.intersection(E["00631L"].index)
br = breadth.reindex(idx).ffill()
tx = E["TAIEX"].close.reindex(idx)
tm200 = tx.rolling(200).mean()
tm50 = tx.rolling(50).mean()


def run(flag):
    f = flag.reindex(idx).fillna(False).astype(bool).shift(1).fillna(False).astype(bool)  # 收盤決定、隔天開盤
    W = pd.DataFrame({"0050": (~f).astype(float), "00631L": f.astype(float)}, index=idx)
    o = pd.DataFrame({s: E[s].open.reindex(idx) for s in W})
    cl = pd.DataFrame({s: E[s].close.reindex(idx) for s in W})
    held = W.shift(1).fillna(0.0)
    r = (held * (o / cl.shift(1) - 1).fillna(0.0)).sum(axis=1)
    dw = W - held
    cost = (dw.clip(lower=0) * BUY).sum(axis=1) + ((-dw).clip(lower=0) * SELL).sum(axis=1)
    r = (1 + r) * (1 + (W * (cl / o - 1).fillna(0.0)).sum(axis=1)) - 1 - cost
    return r, int((dw.abs().sum(axis=1) > 1e-9).sum())


def stats(r):
    eq = (1 + r).cumprod()
    cagr = eq.iloc[-1] ** (252 / len(r)) - 1
    mdd = (eq / eq.cummax() - 1).min()
    return {"cagr": round(cagr * 100, 1), "mdd": round(mdd * 100, 1), "sharpe": round(r.mean() / r.std() * np.sqrt(252), 2)}


def split(r):
    r = r[r.index >= "2016-01-01"]
    return {"all": stats(r), "is": stats(r[r.index < "2022-01-01"]), "oos": stats(r[r.index >= "2022-01-01"])}


def hyst(cond_on, cond_off):
    st, cur = [], False
    for a, b in zip(cond_on, cond_off):
        if not cur and a: cur = True
        elif cur and b: cur = False
        st.append(cur)
    return pd.Series(st, index=idx)


site = hyst((tx > tm200 * 1.02).values, (tx < tm200 * 0.98).values)
hi = tx.rolling(250, min_periods=120).max()
t3 = []
armed = on_ = False
for v, h, m, s_ in zip(tx, hi, tm50, site):
    if v <= h * 0.85: armed = True
    if s_: armed = on_ = False
    elif on_ and v < m: on_ = False
    elif armed and v > m: on_, armed = True, False
    t3.append(on_)
t3 = site | pd.Series(t3, index=idx)

R = {"TW 0050 一直抱": run(pd.Series(False, index=idx)), "TW 現行": run(site), "TW T3": run(t3)}
for th in (40, 50, 60):
    R[f"B1 寬度>{th}拿正二"] = run(hyst((br > th + 5).values, (br < th - 5).values))
for th in (30, 40, 50):
    R[f"B2 現行且寬度>{th}"] = run(site & (br > th))
for up, dn in ((60, 40), (55, 35), (65, 45)):
    early = hyst((br > up).values, (br < dn).values)
    R[f"B3 現行或寬度>{up}(<{dn}退)"] = run(site | early)
    R[f"B3b T3或寬度>{up}(<{dn}退)"] = run(t3 | early)

desc = br[br.index >= "2016-01-01"].describe().round(1).to_dict()
out = {"breadth_summary": desc, "breadth_now": round(float(br.iloc[-1]), 1), "last_date": str(idx[-1].date())}
for k, (r, n) in R.items():
    out[k] = {"trades": n, **split(r)}
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
fm = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}"
print("寬度摘要", desc, "最新", out["breadth_now"], out["last_date"])
for k, v in out.items():
    if isinstance(v, dict) and "all" in v:
        print(f"{k:<26} n={v['trades']:>4} ALL {fm(v['all'])} IS {fm(v['is'])} OOS {fm(v['oos'])}")
