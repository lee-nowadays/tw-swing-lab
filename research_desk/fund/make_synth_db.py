"""煙霧測試用：做一個和研究資料庫同 schema 的小型合成 sqlite（約 60 檔假股票＋真 0050），不含任何真實個股資料。
用法：python -I research_desk/fund/make_synth_db.py <repo_root> <out.sqlite> [股票數，預設 60；測執行時間可用 1800]
刻意放進兩個「前視陷阱」，用來檢查程式有沒有偷看未來：
- 投信 t 日買賣超和「t+1 日」個股特有報酬同向：程式如果沒有把法人資料落後一天，t 日收盤的分數會和 t+1 日報酬明顯正相關。
- 月營收的驚喜在「公布月份 1～10 日」就反映在股價：正確在 11 日後才用時應該沒有超額報酬。
另含：一檔 2020 年下市、一檔 2018 年才上市、一檔 1 拆 4、每年 7 月除息 3%、有缺漏的法人資料列。
"""
import sqlite3
import sys

import numpy as np
import pandas as pd

REPO, OUT = sys.argv[1:3]
NSTK = int(sys.argv[3]) if len(sys.argv) > 3 else 60
sys.path.insert(0, f"{REPO}/src")
from twswing.data.store import SCHEMA  # noqa: E402

rng = np.random.default_rng(7)
tw = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"])
e50 = tw[(tw.stock_id == "0050") & (tw.date >= "2015-06-01")].sort_values("date").reset_index(drop=True)
days = pd.DatetimeIndex(e50.date)
n = len(days)
ca50 = pd.read_csv(f"{REPO}/data/market/corporate_actions.csv")
ca50 = ca50[ca50.stock_id == "0050"]
# 0050 的還原日報酬當市場因子
f = pd.Series(1.0, index=days)
for r in ca50.itertuples():
    f[days < pd.Timestamp(r.date)] *= r.after_price / r.before_price
mkt = (e50.close.values * f.values)
mret = np.r_[0.0, mkt[1:] / mkt[:-1] - 1]

inds = ["半導體業", "電子零組件業", "金融保險業", "塑膠工業", "航運業", "其他業"]
ids = ["2330"] + [str(x) for x in rng.choice(np.arange(1101, 9999), NSTK + 10, replace=False) if str(x) != "2330"][:NSTK - 1]
DELIST, IPO, SPLIT = ids[5], ids[6], ids[7]
rows_p, rows_i, rows_r, rows_ca, rows_s = [], [], [], [], []
month_of = days.to_period("M")
dom = days.day.values
for j, sid in enumerate(ids):
    beta = 1.2 if sid == "2330" else rng.uniform(0.6, 1.4)
    iv = 0.008 if sid == "2330" else rng.uniform(0.012, 0.03)
    idio = rng.standard_t(5, n) * iv / np.sqrt(5 / 3)
    # 月營收驚喜：公布月 1～10 日反映在股價（前視陷阱 2）
    months = pd.period_range(days[0].to_period("M") - 14, days[-1].to_period("M"), freq="M")
    surpr = pd.Series(rng.normal(0, 0.15, len(months)), index=months)
    pub_month_surprise = surpr.reindex(month_of - 1).values  # 本月公布的是上個月的營收
    idio = idio + np.where(dom <= 10, pub_month_surprise * 0.012, 0.0)
    r = beta * mret + idio
    r[0] = 0.0
    px = (40 if sid != "2330" else 150) * np.cumprod(1 + r)
    raw = px.copy()
    live = np.ones(n, bool)
    if sid == DELIST:
        live = days <= pd.Timestamp("2020-06-30")
    if sid == IPO:
        live = days >= pd.Timestamp("2018-03-01")
    # 除息（每年 7 月第一個交易日 3%）與拆股（2021-09 1 拆 4）：原始價跟著跳，還原後報酬＝r
    exd = [days[(days.year == y) & (days.month == 7)][0] for y in range(2015, 2027)]
    adj = np.ones(n)
    for d in exd:
        k = days.get_loc(d)
        if k > 0 and live[k] and live[k - 1]:
            before = raw[k - 1]
            adj[k:] *= 0.97
            rows_ca.append((sid, str(d.date()), "dividend", float(before), float(before * 0.97)))
    if sid == SPLIT:
        k = days.searchsorted(pd.Timestamp("2021-09-01"))
        rows_ca.append((sid, str(days[k].date()), "split", float(raw[k - 1] * adj[k - 1]), float(raw[k - 1] * adj[k - 1] / 4)))
        adj[k:] /= 4
    close = raw * adj
    on_frac = rng.uniform(0.2, 0.6)
    opn = np.r_[close[0], close[:-1]] * np.r_[1.0, (1 + r[1:]) ** on_frac] * (adj / np.r_[adj[0], adj[:-1]])
    base_tv = np.exp(rng.uniform(np.log(3e7), np.log(2e10))) if sid != "2330" else 3e10
    tv = base_tv * np.exp(rng.normal(0, 0.4, n)) * (1 + 5 * np.abs(r))
    for k in np.where(live)[0]:
        rows_p.append((sid, str(days[k].date()), float(opn[k]), float(max(opn[k], close[k]) * 1.005),
                       float(min(opn[k], close[k]) * 0.995), float(close[k]), int(tv[k] / close[k]), int(tv[k])))
    # 法人（股）：投信和下一天個股特有報酬同向（前視陷阱 1），外資是 AR(1) 雜訊；隨機缺 10% 的資料列
    ar = np.zeros(n)
    for k in range(1, n):
        ar[k] = 0.8 * ar[k - 1] + rng.normal()
    sh = tv / close
    nxt = np.r_[idio[1:], 0.0] / iv
    trust = nxt * 0.02 * sh + rng.normal(0, 0.005, n) * sh
    foreign = ar * 0.03 * sh
    keep = live & (rng.random(n) > 0.1)
    for k in np.where(keep)[0]:
        rows_i.append((sid, str(days[k].date()), int(foreign[k]), int(trust[k]), int(rng.normal(0, 0.005) * sh[k])))
    # 月營收：基準成長＋驚喜（驚喜在公布月 1～10 日反映，見上）
    lvl = 1e9 * np.exp(rng.uniform(-2, 2))
    for i, m in enumerate(months):
        lvl = lvl * (1 + rng.normal(0.005, 0.02))
        val = lvl * (1 + surpr.iloc[i])
        pub = (m + 1).to_timestamp()
        if pub > days[-1] or (sid == DELIST and pub > pd.Timestamp("2020-07-01")) or (sid == IPO and pub < pd.Timestamp("2017-06-01")):
            continue
        rows_r.append((sid, str(pub.date()), int(m.year), int(m.month), float(val)))
    ind = None if sid == DELIST else ("半導體業" if sid == "2330" else inds[j % len(inds)])
    rows_s.append((sid, f"假{sid}", None if sid == DELIST else "twse", ind, "2020-07-01" if sid == DELIST else None))

for r in e50.itertuples():
    rows_p.append(("0050", str(r.date.date()), r.open, r.high, r.low, r.close, int(r.volume), int(r.turnover)))
for r in ca50.itertuples():
    rows_ca.append(("0050", r.date, r.kind, r.before_price, r.after_price))
rows_s.append(("0050", "元大台灣50", "twse", None, None))

con = sqlite3.connect(OUT)
con.executescript(SCHEMA)
con.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?,?)", rows_p)
con.executemany("INSERT OR REPLACE INTO institutional VALUES (?,?,?,?,?)", rows_i)
con.executemany("INSERT OR REPLACE INTO month_revenue VALUES (?,?,?,?,?)", rows_r)
con.executemany("INSERT OR REPLACE INTO corporate_actions VALUES (?,?,?,?,?)", rows_ca)
con.executemany("INSERT OR REPLACE INTO stocks VALUES (?,?,?,?,?)", rows_s)
con.commit()
print("stocks", len(ids), "price rows", len(rows_p), "inst", len(rows_i), "rev", len(rows_r), "ca", len(rows_ca),
      "delisted", DELIST, "ipo", IPO, "split", SPLIT)
