"""假資料庫（隨機漫步＋10% 漲跌停、升降單位），只用來測程式。用法：python -I make_synth.py <repo> <out.sqlite> <n>"""
import sqlite3, sys
from pathlib import Path
import numpy as np, pandas as pd
REPO, OUT, NS = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
schema = (REPO / "src/twswing/data/store.py").read_text().split('SCHEMA = """', 1)[1].split('"""', 1)[0]
rng = np.random.default_rng(7)
days = pd.bdate_range("2014-06-02", "2026-12-22"); T = len(days)
def tk(p): return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5
def rd(p): t = tk(p); return round(round(p / t) * t, 2)
Path(OUT).unlink(missing_ok=True); con = sqlite3.connect(OUT); con.executescript(schema)
mk = rng.normal(0.0003, 0.01, T)
for k in range(NS):
    sid = str(1101 + k * 7); c = rng.uniform(15, 300); rows = []; ir = []; cr = []
    for t in range(T):
        ref = c
        if days[t].month == 7 and days[t].day in (15, 16, 17) and days[t].dayofweek == (k % 5):
            a = round(c * .97, 2); cr.append((sid, str(days[t].date()), "dividend", c, a)); ref = a
        lu, ld = np.floor(ref * 1.1 / tk(ref * 1.1) + 1e-6) * tk(ref * 1.1), np.ceil(ref * .9 / tk(ref * .9) - 1e-6) * tk(ref * .9)
        path = ref * np.exp(np.cumsum(np.r_[rng.normal(0, .009), rng.normal(mk[t] / 10, rng.choice([.006, .02], p=[.9, .1]), 10)]))
        path = np.clip([rd(x) for x in path], ld, lu).round(2)
        o, h, l, c = path[0], path.max(), path.min(), path[-1]
        if c < 5: c = 20.0
        v = int(rng.lognormal(np.log(4e6), .5) * (1 + 40 * abs(c / ref - 1)))
        rows.append((sid, str(days[t].date()), float(o), float(max(h, c)), float(min(l, c)), float(c), v, int(v * c)))
        ir.append((sid, str(days[t].date()), int(rng.normal(0, .15) * v), int(rng.normal(0, .05) * v), 0))
    con.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO institutional VALUES (?,?,?,?,?)", ir)
    con.executemany("INSERT OR IGNORE INTO corporate_actions VALUES (?,?,?,?,?)", cr)
    con.execute("INSERT INTO stocks VALUES (?,?,?,?,?)", (sid, "假", "twse", "測試", None))
for sid, m in (("TAIEX", 1), ("0050", 1)):
    c = 10000 * np.cumprod(1 + mk); o = np.r_[c[0], c[:-1]]
    con.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)", [(sid, str(d.date()), a, max(a, b), min(a, b), b, 1, 1) for d, a, b in zip(days, o, c)])
con.commit()
