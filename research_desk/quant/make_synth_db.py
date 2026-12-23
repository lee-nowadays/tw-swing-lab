"""煙霧測試用：做一個和研究資料庫同 schema 的假資料庫（約 60 檔假股票、6 個產業、1 檔下市、有除息）。
用法：python research_desk/quant/make_synth_db.py <repo_root> <out.sqlite>
價格是隨機產生的（有產業因子＋短期反轉＋一對共整合），只用來確認 actions_quant.py 跑得完、數字合理。
"""
import sqlite3
import sys

import numpy as np
import pandas as pd

REPO, OUT = sys.argv[1:3]
NSTK = int(sys.argv[3]) if len(sys.argv) > 3 else 60  # 第 3 個參數：股票數（測執行時間用）
src = open(f"{REPO}/src/twswing/data/store.py", encoding="utf-8").read()
SCHEMA = src.split('SCHEMA = """')[1].split('"""')[0]
rng = np.random.default_rng(7)
days = pd.bdate_range("2014-06-02", "2026-12-16")
T = len(days)
inds = ["半導體業", "金融保險業", "塑膠工業", "航運業", "電子零組件業", "食品工業"]
mkt = rng.normal(0.0004, 0.011, T)
ids, rows, stocks, acts = [], [], [], []
keep = {}
for i in range(NSTK):
    sid = str(1101 + i * 7)
    ind = inds[i % 6]
    ids.append(sid)
    beta = rng.uniform(0.6, 1.4)
    indf = np.random.default_rng(100 + i % 6).normal(0, 0.006, T)
    e = rng.normal(0, 0.015, T)
    r = beta * mkt + indf + e - 0.25 * np.concatenate([[0], e[:-1]])  # 有一點短期反轉
    ltr = np.log(50) + np.cumsum(r)
    if i == 7:  # 第 7 檔和第 1 檔（同產業）共整合：log 價 = 第 1 檔 + 常數 + AR(1) 雜訊
        u = np.zeros(T)
        for t in range(1, T):
            u[t] = 0.9 * u[t - 1] + rng.normal(0, 0.01)
        ltr = keep[1] + np.log(1.2) + u
    keep[i] = ltr
    end = T if i != 13 else T // 2  # 第 13 檔中途下市
    div = np.zeros(T)
    for y in range(2015, 2027):  # 每年 7 月除息 3%：原始價在除息日掉 3%
        k = days.searchsorted(pd.Timestamp(f"{y}-07-15"))
        if 0 < k < end:
            div[k:] += np.log(0.97)
            px_before = float(np.exp(ltr[k - 1] + div[k - 1]))
            acts.append((sid, days[k].strftime("%Y-%m-%d"), "dividend", px_before, px_before * 0.97))
    px = np.exp(ltr + div)
    o = px * np.exp(rng.normal(0, 0.004, T))
    tv = (rng.lognormal(19, 0.6, T) * (1 + i / 30)).astype(np.int64)
    for t in range(end):
        rows.append((sid, days[t].strftime("%Y-%m-%d"), float(o[t]), float(max(o[t], px[t]) * 1.005),
                     float(min(o[t], px[t]) * 0.995), float(px[t]), 1000, int(tv[t])))
    stocks.append((sid, f"假{i}", "twse" if i % 4 else "tpex", ind, days[end - 1].strftime("%Y-%m-%d") if end < T else None))
# 0050：大盤
px = 60 * np.exp(np.cumsum(mkt))
for t in range(T):
    rows.append(("0050", days[t].strftime("%Y-%m-%d"), float(px[t]), float(px[t]), float(px[t]), float(px[t]), 1000, 10 ** 10))
stocks.append(("0050", "假0050", "twse", "ETF", None))
con = sqlite3.connect(OUT)
con.executescript(SCHEMA)
con.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)", rows)
con.executemany("INSERT INTO stocks VALUES (?,?,?,?,?)", stocks)
con.executemany("INSERT INTO corporate_actions VALUES (?,?,?,?,?)", acts)
con.commit()
print("rows", len(rows), "stocks", len(stocks), "actions", len(acts))
