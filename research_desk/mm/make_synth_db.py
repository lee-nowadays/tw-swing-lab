"""做一個假的小型研究資料庫（同 schema）來煙霧測試 actions_mm.py。不含任何真實個股資料：
個股是隨機漫步；0050 用 repo 內公開的 data/market/prices.csv；2330 是用 TSM ADR 報酬加雜訊合成的。
故意埋一個已知效果：除息日只跌掉股息的 80% → 「D-1 收盤→D 開盤」還原報酬應該約等於 0.2×殖利率，用來確認程式抓得到。
用法：python research_desk/mm/make_synth_db.py <repo_root> <out.sqlite>
"""
import sqlite3
import sys

import numpy as np
import pandas as pd

REPO, OUT = sys.argv[1:3]
rng = np.random.default_rng(7)
tw = pd.read_csv(f"{REPO}/data/market/prices.csv")
days = sorted(tw[tw.stock_id == "0050"].date.unique())
n = len(days)
con = sqlite3.connect(OUT)
con.executescript("""
CREATE TABLE prices (stock_id TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, turnover INTEGER, PRIMARY KEY (stock_id, date));
CREATE TABLE corporate_actions (stock_id TEXT, date TEXT, kind TEXT, before_price REAL, after_price REAL, PRIMARY KEY (stock_id, date, kind));
CREATE TABLE us_prices (stock_id TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, adj_close REAL, PRIMARY KEY (stock_id, date));
""")
z = tw[tw.stock_id == "0050"]
con.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)",
                [("0050", r.date, r.open, r.high, r.low, r.close, int(r.volume), int(r.turnover)) for r in z.itertuples()])
ca0 = pd.read_csv(f"{REPO}/data/market/corporate_actions.csv")
con.executemany("INSERT INTO corporate_actions VALUES (?,?,?,?,?)",
                [(r.stock_id, r.date, r.kind, r.before_price, r.after_price) for r in ca0[ca0.stock_id == "0050"].itertuples()])
us = pd.read_csv(f"{REPO}/data/market/us_prices.csv")
tsm = us[us.stock_id == "TSM"]
con.executemany("INSERT INTO us_prices VALUES (?,?,?,?,?,?,?)",
                [("TSM", r.date, r.open, r.high, r.low, r.close, r.adj_close) for r in tsm.itertuples()])
mkt = rng.normal(0.0004, 0.009, n)
yrs = np.array([d[:4] for d in days])
ids = [str(1101 + 7 * k) for k in range(360)] + ["2330"]
tsm_ret = tsm.set_index("date").adj_close.pct_change()
for sid in ids:
    on = rng.normal(0.0002, 0.008, n) + 0.5 * mkt
    intra = rng.normal(0.0001, 0.012, n) + 0.5 * mkt
    if sid == "2330":   # 隔夜跟著前一個美股日的 TSM 報酬
        prev = pd.Series(tsm_ret.reindex(sorted(set(days) | set(tsm_ret.index))).shift(1).ffill()).reindex(days).fillna(0).values
        on = 0.8 * prev + rng.normal(0, 0.004, n)
    px, o_, c_ = 20 + 200 * rng.random(), np.zeros(n), np.zeros(n)
    exd = {}
    for y in sorted(set(yrs)):
        cand = [i for i in range(n) if yrs[i] == y and days[i][5:7] in ("06", "07", "08")]
        if cand:
            exd[int(rng.choice(cand))] = 0.01 + 0.05 * rng.random()
    rows, cas = [], []
    scale = 10 ** rng.uniform(6.0, 9.5)
    for i in range(n):
        if i in exd and i > 0:
            div = round(px * exd[i], 2)
            cas.append((sid, days[i], "dividend", round(px, 2), round(px - div, 2)))
            px_ref = px - 0.8 * div          # 埋的效果：只跌 80%
        else:
            px_ref = px
        o = px_ref * (1 + on[i]); cl = o * (1 + intra[i])
        rows.append((sid, days[i], round(o, 2), round(max(o, cl) * 1.003, 2), round(min(o, cl) * 0.997, 2), round(cl, 2),
                     int(scale / cl), int(scale * (0.5 + rng.random()))))
        px = round(cl, 2)
    if sid != "2330" and rng.random() < 0.1:     # 一成股票中途下市
        rows = rows[: int(n * (0.3 + 0.6 * rng.random()))]
    con.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT OR IGNORE INTO corporate_actions VALUES (?,?,?,?,?)", [x for x in cas if x[1] <= rows[-1][1]])
con.commit()
print("ok", OUT)
