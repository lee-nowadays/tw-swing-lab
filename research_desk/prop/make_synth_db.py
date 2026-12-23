"""產生假的研究資料庫（schema 同 src/twswing/data/store.py），只用來 smoke test actions_prop.py。
價格是隨機漫步，沒有任何真實資料。
用法：python -I research_desk/prop/make_synth_db.py <repo_root> <out.sqlite> [n_stocks]
"""
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO, OUT = Path(sys.argv[1]), sys.argv[2]
NS = int(sys.argv[3]) if len(sys.argv) > 3 else 40
schema = (REPO / "src/twswing/data/store.py").read_text()
schema = schema.split('SCHEMA = """', 1)[1].split('"""', 1)[0]
rng = np.random.default_rng(42)
days = pd.read_csv(REPO / "data/market/prices.csv", parse_dates=["date"])
days = pd.DatetimeIndex(sorted(days[days.stock_id == "TAIEX"].date.unique()))
days = days[days >= "2014-06-01"]
T = len(days)
Path(OUT).unlink(missing_ok=True)
con = sqlite3.connect(OUT)
con.executescript(schema)
mkt = rng.normal(0.0003, 0.011, T)
rows, irows, rrows, crows, srows = [], [], [], [], []
for k in range(NS):
    sid = str(1101 + k * (37 if NS <= 200 else 4))
    beta = rng.uniform(0.6, 1.4)
    r = beta * mkt + rng.normal(0, 0.018, T)
    # 偶爾的漲停與大跌
    jumps = rng.random(T) < 0.004
    r[jumps] = 0.098
    r = np.clip(r, -0.1, 0.1)
    raw = 30 * np.exp(rng.normal(0, 0.5)) * np.cumprod(1 + r)
    start = 0 if k % 7 else rng.integers(100, 600)          # 有些晚上市
    end = T if k != 5 else T // 2                             # 第 5 檔下市
    adj = np.ones(T)
    # 每年 7 月除息 3% 左右（原始價在除息日跳空，下面記到 corporate_actions）
    close = raw.copy()
    for y in range(2015, 2027):
        e = days.searchsorted(pd.Timestamp(f"{y}-07-15"))
        if start < e < end:
            yld = rng.uniform(0.01, 0.06)
            crows.append((sid, str(days[e].date()), "dividend", float(close[e - 1]), float(close[e - 1] * (1 - yld))))
            close[e:] *= (1 - yld)
    opn = close / (1 + r) * (1 + rng.normal(0, 0.004, T))
    opn = np.r_[close[0], close[:-1]] * (1 + (close / np.r_[close[0], close[:-1]] - 1) * rng.uniform(0.2, 0.8, T))
    hi = np.maximum(opn, close) * (1 + np.abs(rng.normal(0, 0.006, T)))
    hi[jumps] = close[jumps]
    lo = np.minimum(opn, close) * (1 - np.abs(rng.normal(0, 0.006, T)))
    vol = (rng.lognormal(np.log(8e6), 0.6, T) * (1 + 3 * jumps)).astype(int)
    tv = (vol * close).astype(int)
    for t in range(start, end):
        rows.append((sid, str(days[t].date()), float(opn[t]), float(hi[t]), float(lo[t]), float(close[t]), int(vol[t]), int(tv[t])))
        fn = int(rng.normal(0, 0.15) * vol[t] + 0.3 * vol[t] * r[t] / 0.02)
        tn = int(rng.normal(0, 0.05) * vol[t] * (rng.random() < 0.3))
        dn = int(rng.normal(0, 0.08) * vol[t] - 0.2 * vol[t] * (r[t] < -0.03))
        if days[t] >= pd.Timestamp("2015-01-01"):
            irows.append((sid, str(days[t].date()), fn, tn, dn))
    base = rng.uniform(5e8, 5e9)
    g = 1.0
    for m in pd.period_range("2014-01", "2026-11", freq="M"):
        g *= np.exp(rng.normal(0.005, 0.12))
        pub = (m + 1).to_timestamp()
        if pub >= days[start] and pub <= days[end - 1]:
            rrows.append((sid, str(pub.date()), m.year, m.month, float(base * g)))
    srows.append((sid, f"假{k}", "twse", "測試", str(days[end - 1].date()) if end < T else None))
# 0050 也放一列（策略會濾掉非 4 碼／0 開頭）
con.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)", rows)
con.executemany("INSERT INTO institutional VALUES (?,?,?,?,?)", irows)
con.executemany("INSERT INTO month_revenue VALUES (?,?,?,?,?)", rrows)
con.executemany("INSERT INTO corporate_actions VALUES (?,?,?,?,?)", crows)
con.executemany("INSERT INTO stocks VALUES (?,?,?,?,?)", srows)
con.commit()
print("rows", len(rows), "inst", len(irows), "rev", len(rrows), "ca", len(crows))
