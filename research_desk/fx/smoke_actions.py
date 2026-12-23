"""actions_fx.py 的煙霧測試：用和研究資料庫相同 schema 造一個合成 sqlite（隨機資料，非真實），跑一次。
用法：python -I research_desk/fx/smoke_actions.py <repo_root> <tmp_dir>"""
import sqlite3
import subprocess
import sys

import numpy as np
import pandas as pd

REPO, TMP = sys.argv[1:3]
sys.path.insert(0, f"{REPO}/src")
from twswing.data.store import SCHEMA  # noqa: E402

db = f"{TMP}/synthetic.sqlite"
c = sqlite3.connect(db)
c.executescript(SCHEMA)
dates = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"]).query("stock_id=='TAIEX'").date
rng = np.random.default_rng(0)
rows_p, rows_i = [], []
for k in range(40):
    sid = f"{1101 + k}"
    pxs = 50 * np.exp(np.cumsum(rng.normal(0, 0.02, len(dates))))
    fn = rng.normal(0, 1e6, len(dates)).astype(int)
    for d, p, f in zip(dates.dt.strftime("%Y-%m-%d"), pxs, fn):
        rows_p.append((sid, d, p, p, p, p, 1000000, int(p * 1e6)))
        rows_i.append((sid, d, int(f), 0, 0))
c.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)", rows_p)
c.executemany("INSERT INTO institutional VALUES (?,?,?,?,?)", rows_i)
c.commit()
c.close()
subprocess.run([sys.executable, "-I", f"{REPO}/research_desk/fx/actions_fx.py", db, REPO, f"{TMP}/smoke_out.json"], check=True)
print("smoke ok")
