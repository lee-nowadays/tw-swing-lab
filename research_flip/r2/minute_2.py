"""分鐘資料題 6：執行統計（規則見 RULES_minute.md）。全部股票、不看訊號、不算策略賺賠，所以可以用到 2025 年以後。"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from lib import tick  # noqa: E402
from minute_lib import bars60, find  # noqa: E402

db, root, out = sys.argv[1:4]
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, turnover FROM prices WHERE date>='2023-11-01' AND close>0", con)
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}")].sort_values(["stock_id", "date"], kind="stable")
p["adv"] = p.groupby("stock_id").turnover.transform(lambda x: x.shift(1).rolling(20).mean())
p["key"] = p.stock_id.astype(np.int64) * 100000000 + p.date.str.replace("-", "").astype(np.int64)
adv = p.set_index("key").adv
Y = bars60(db, 20231215, 20270101)
a = adv.reindex(Y["key"]).values
TI = [("1~3億", 1e8, 3e8), ("3~10億", 3e8, 1e9), ("10~50億", 1e9, 5e9), (">50億", 5e9, 1e15), ("全部", 1e8, 1e15)]
pc = lambda x: round(100 * float(x), 3)  # noqa: E731
P24, C, O = Y["BC"][:, 4], Y["C"], Y["O"]
prev = pd.Series(C).groupby(pd.Series(Y["sid"])).shift(1).values
mv = np.abs(C / prev - 1)
R = {"qc_60m": Y["qc"], "auction_vs_1324": {}, "tick": {}, "open_vs_first5m": {}, "roll5m": {}}
for yr in ("2024", "2025", "2026", "全部"):
    for t, x, y in TI:
        m = Y["ok"] & (a >= x) & (a < y) & ((Y["ymd"] // 10000 == int(yr)) if yr != "全部" else True) & (mv < .095)
        if m.sum() < 200:
            continue
        d = C[m] / P24[m] - 1
        day = pd.Series(d).groupby(Y["ymd"][m]).mean()
        R["auction_vs_1324"][f"{yr} {t}"] = {"n": int(m.sum()), "abs_mean": pc(np.abs(d).mean()), "abs_median": pc(np.median(np.abs(d))), "abs_p90": pc(np.quantile(np.abs(d), .9)), "signed_mean": pc(d.mean()),
                                            "signed_t_by_day": round(float(day.mean() / day.std() * np.sqrt(len(day))), 2), "same_price_pct": round(100 * float((np.abs(d) < 1e-6).mean()), 1),
                                            "abs_in_ticks": round(float((np.abs(C[m] - P24[m]) / tick(C[m])).mean()), 2)}
        if yr == "全部":
            R["tick"][t] = {"one_tick_pct_mean": pc((tick(C[m]) / C[m]).mean()), "median": pc(np.median(tick(C[m]) / C[m]))}
# ---- 5 分 K
z = np.load(os.path.join(os.environ["EXTRA"], "yf_5m.npz"))
q = pd.DataFrame({k: z[k] for k in z.files}).drop_duplicates(["sid", "ymd", "hm"]).sort_values(["sid", "ymd", "hm"], kind="stable")
q["key"] = q.sid.astype(np.int64) * 100000000 + q.ymd
i = find(Y, q.key.values)
q = q[i >= 0].copy()
i = i[i >= 0]
q["DO"], q["DC"], q["P24"], q["ok"], q["adv"] = O[i], C[i], P24[i], Y["ok"][i], a[i]
f = q[q.hm == 900].set_index("key")
s = q[q.hm == 905].set_index("key").o
f["o905"] = s.reindex(f.index)
f = f[f.ok & ((f.o / f.DO - 1).abs() < .003)]
f["vw"] = (f.h + f.l + f.c) / 3
l20, l25 = q[q.hm == 1320].set_index("key"), q[q.hm == 1325].set_index("key")
R["last_bar_check"] = {"stock_days_5m": int(q.key.nunique()), "days": int(q.ymd.nunique()), "stocks": int(q.sid.nunique()), "has_1325_bar_pct": round(100 * len(l25) / max(q.key.nunique(), 1), 1),
                       "60m_last==5m_1320_close_pct": round(100 * float((np.abs(l20.c / l20.P24 - 1) < 1e-5).mean()), 1), "60m_last==5m_1325_close_pct": round(100 * float((np.abs(l25.c / l25.P24 - 1) < 1e-5).mean()), 1) if len(l25) else None,
                       "5m_1320_close==official_close_pct": round(100 * float((np.abs(l20.c / l20.DC - 1) < 1e-5).mean()), 1), "5m_1325_close==official_close_pct": round(100 * float((np.abs(l25.c / l25.DC - 1) < 1e-5).mean()), 1) if len(l25) else None,
                       "abs_1320close_vs_official": pc(np.abs(l20.DC / l20.c - 1).mean())}
q["lr"] = np.log(q.c) - np.log(q.o.where(q.hm == 900, q.groupby("key").c.shift(1)))
q["lr1"] = q.groupby("key").lr.shift(1)
w = q[q.ok & q.lr1.notna() & (q.hm > 905) & (q.hm < 1325)]
cv = w.groupby("sid").apply(lambda d: pd.Series({"cov": np.cov(d.lr, d.lr1)[0, 1], "adv": d.adv.mean()}))
cv["sp"] = 2 * np.sqrt(np.maximum(-cv["cov"], 0))
for t, x, y in TI:
    g = f[(f.adv >= x) & (f.adv < y)]
    if len(g) > 100:
        u, v = g.vw / g.DO - 1, g.o905 / g.DO - 1
        dt = lambda e: (lambda dd: round(float(dd.mean() / dd.std() * np.sqrt(len(dd))), 2))(e.groupby(g.ymd).mean())  # noqa: E731
        R["open_vs_first5m"][t] = {"n": int(len(g)), "abs_first5m_avg_vs_open": pc(u.abs().mean()), "median": pc(u.abs().median()), "signed": pc(u.mean()), "signed_t": dt(u), "abs_0905_vs_open": pc(v.abs().mean()), "signed_0905": pc(v.mean()), "signed_0905_t": dt(v),
                                   "first5m_range": pc((g.h / g.l - 1).mean())}
    c = cv[(cv.adv >= x) & (cv.adv < y)]
    if len(c) >= 5:
        R["roll5m"][t] = {"stocks": int(len(c)), "roundtrip_spread_mean": pc(c.sp.mean()), "median": pc(c.sp.median()), "positive_cov_pct(估不出來)": round(100 * float((c["cov"] >= 0).mean()), 1)}
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump({"tag": "minute_2", "note": "執行統計，含 2025 年以後，不看訊號與賺賠", "results": R}, open(out, "w"), ensure_ascii=False, indent=1)
print(json.dumps(R, ensure_ascii=False, indent=1))
