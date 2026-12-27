"""對帳 (c)：網站真的會走的那條路（正式資料庫只讀行情表＋本機鏡像＋現抓 Yahoo）重算 12-15～12-24，和研究資料庫重疊的日子（到 12-22）比是不是同一檔。
正式資料庫連線設 default_transaction_read_only=on，只碰 prices、institutional、corporate_actions、month_revenue、stocks。輸出沒有代號、價格、報酬。
用法：python recon_2.py <研究 db> <out>（twswing 要先裝網站分支那份）"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd
import sqlite3
from sqlalchemy import create_engine, event

from twswing.overnight import book, features
from twswing.overnight.model import Model, MODEL_PATH
from twswing.web import overnight as ov

rdb, out = sys.argv[1], sys.argv[2]
t0 = time.time()
url = os.environ["DATABASE_URL"].replace("postgres://", "postgresql://", 1).replace("postgresql://", "postgresql+psycopg://", 1).replace("-pooler.", ".", 1)
e = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 20, "options": "-c default_transaction_read_only=on"})


@event.listens_for(e, "begin")
def _ro(conn):
    conn.exec_driver_sql("SET TRANSACTION READ ONLY")


try:
    e.connect().close()
except Exception as err:  # noqa: BLE001 公開的紀錄：不印連線訊息
    sys.exit(f"連不上：{type(err).__name__}")
with e.connect() as c:
    assert c.exec_driver_sql("SHOW default_transaction_read_only").scalar() == "on"
    assert c.exec_driver_sql("SHOW transaction_read_only").scalar() == "on"
O = {"tag": "recon_2", "read_only": True, "mirror_restored": os.path.exists(os.environ["MIRROR_DB"])}
END = "2026-12-24"
SITE = ov.read_market(e, END)
e.dispose()
O["read_seconds"] = round(time.time() - t0)
con = sqlite3.connect(f"file:{rdb}?mode=ro", uri=True)
q = lambda s: pd.read_sql(s, con)  # noqa: E731
LAB = {"prices": q("SELECT * FROM prices WHERE date >= '2024-11-01'"), "actions": q("SELECT * FROM corporate_actions WHERE date >= '2024-11-01'"),
       "inst": q("SELECT * FROM institutional WHERE date >= '2024-11-01'"), "stocks": q("SELECT stock_id, name, market, industry FROM stocks")}
lab_us = q("SELECT stock_id, date, adj_close FROM us_prices WHERE date >= '2026-10-01'")
z = np.load(os.path.join(os.environ["EXTRA"], "yf_60m.npz"))
lab_bars = pd.DataFrame({k: z[k] for k in z.files})
src = ov.Sources()
st = SITE["stocks"]
market = dict(zip(st.stock_id, st.market))
since = lambda d: str((pd.Timestamp(d) - pd.Timedelta(days=760)).date())  # noqa: E731
cut = lambda S, d: {k: (v if k == "stocks" else v[(v.date >= since(d)) & (v.date <= d)]) for k, v in S.items()}  # noqa: E731
days = sorted(SITE["prices"].loc[(SITE["prices"].stock_id == "TAIEX") & (SITE["prices"].date >= "2026-12-15"), "date"])
nxt = {**{a: b for a, b in zip(days, days[1:])}, END: "2026-12-28"}
ids = sorted(set().union(*[set(sum(features.pool_ids(d, cut(SITE, d)["prices"]), [])) for d in days]))
t = time.time()
bars = src.bars(ids, market)
O["yahoo"] = {"asked": len(ids), "got": int(bars.sid.nunique()), "seconds": round(time.time() - t, 1), "last": int(bars.ymd.max()), "bar_starts": sorted(map(int, bars.hm.unique()))}
us = {}
t = time.time()
site_us = src.us("2026-11-20", ov.us_session_before(END))
O["us"] = {"ready": ov.us_ready(site_us, ov.us_session_before(END)), "seconds": round(time.time() - t, 1)}
a = site_us.pivot(index="date", columns="stock_id", values="adj_close").pct_change().loc["2026-12-01":"2026-12-21"]
b = lab_us.pivot(index="date", columns="stock_id", values="adj_close").pct_change().reindex(a.index)
O["us"]["ret_max_diff"] = {k: float((a[k] - b[k]).abs().max()) for k in features.US}

# 除權息預告和 FinMind 備援：用資料庫裡真的有除息的那幾檔驗
t = time.time()
lists = src.ex_lists()
O["ex_lists"] = {k: None if v is None else {"n": len(v), "first": min(d for d, _ in v), "last": max(d for d, _ in v)} for k, v in lists.items()}
O["ex_lists"]["seconds"] = round(time.time() - t, 1)
ac = SITE["actions"]
ac = ac[(ac.date >= "2026-12-08") & (ac.date <= END) & ac.stock_id.str.fullmatch(r"[1-9]\d{3}") & (ac.kind == "dividend")].drop_duplicates("stock_id").head(6)
O["finmind_ex"] = {"asked": len(ac), "said_yes": sum(src.ask_ex(s, d) is True for s, d in zip(ac.stock_id, ac.date)), "wrong_day_said_no": sum(src.ask_ex(s, "2026-12-07") is False for s in ac.stock_id[:3])}
O["ex_in_list_if_listed"] = {m: [sum((d, s) in v for s, d in zip(ac.stock_id, ac.date) if market.get(s) == m), sum(market.get(s) == m and d >= min(x for x, _ in v) for s, d in zip(ac.stock_id, ac.date))] for m, v in lists.items() if v}

M, reg = Model.load(MODEL_PATH), ov.registration()


def one(S, d, B, U):
    s = cut(S, d)
    y = int(d.replace("-", ""))
    lo = int((pd.Timestamp(d) - pd.DateOffset(months=3)).strftime("%Y%m%d"))
    F = features.compute(d, nxt[d], s["prices"], s["actions"], s["inst"], s["stocks"], U, B[(B.ymd <= y) & (B.ymd >= lo) & B.sid.isin(set(map(int, ids)))])
    ex = set(S["actions"].loc[S["actions"].date == nxt[d], "stock_id"])
    r = {}
    for v, side in (("main", F.cut), ("close_info", F.close)):
        p = M.predict(side)
        r[v] = (side, p, [str(F.stock_id[k]) for k in book.rank(p, side.can & ~np.isin(F.stock_id, list(ex)), reg["rule"]["min_pred"])],
                [str(F.stock_id[k]) for k in book.rank(p, side.can & ~np.isin(F.stock_id, list(ex)), -9)])
    return F, r


O["days"], worst = [], {}
for d in days:
    F, r = one(SITE, d, bars, site_us)
    row = {"day": d[5:], "pool": int(F.pool.sum()), "usable_pct": round(100 * F.usable, 1), "same_as_close_pct": round(100 * F.same_as_close, 1), "over": {v: len(r[v][2]) for v in r}}
    if d <= "2026-12-22":
        G, w = one(LAB, d, lab_bars, lab_us)
        row["stocks_only_site/lab"] = [len(set(F.stock_id) - set(G.stock_id)), len(set(G.stock_id) - set(F.stock_id))]
        row["pool_only_site/lab"] = [len(set(F.stock_id[F.pool]) - set(G.stock_id[G.pool])), len(set(G.stock_id[G.pool]) - set(F.stock_id[F.pool]))]
        _, i, j = np.intersect1d(F.stock_id, G.stock_id, return_indices=True)
        for v in r:
            s, p, o, a1 = r[v]
            s2, p2, o2, a2 = w[v]
            k = s.can[i] & s2.can[j]
            A, B = s.X[i][k].astype(float), s2.X[j][k].astype(float)
            df = np.nan_to_num(np.abs(A - B) / np.maximum(np.maximum(np.abs(A), np.abs(B)), 1e-2))
            nan = np.isnan(A) != np.isnan(B)
            for h in np.argsort(-(df > 1e-3).mean(0))[:12]:
                x = worst.setdefault(f"{v}:{s.x_names[h]}", [0, 0.0, 0.0])
                x[0] += int((df[:, h] > 1e-3).sum())
                x[1] = max(x[1], round(float(df[:, h].max()), 5))
                x[2] = max(x[2], round(float(np.quantile(df[:, h], .99)), 5))
            dp = np.abs(p[i][k] - p2[j][k])
            row[v] = {"both_can": int(k.sum()), "pred_diff_median": float(np.median(dp)), "pred_diff_p99": float(np.quantile(dp, .99)), "pred_diff_max": float(dp.max()), "nan_mismatch": int(nan.sum()), "market_diff": float(abs(M.market(s.g) - M.market(s2.g))),
                      "same_pick": (o[:1] == o2[:1]), "same_first_without_threshold": a1[0] == a2[0], "site_first_is_lab_rank": a2.index(a1[0]) + 1 if a1[0] in a2 else None, "over_site/lab": [len(o), len(o2)]}
    O["days"].append(row)
    print(json.dumps(row, ensure_ascii=False), f"{time.time()-t0:.0f}s", flush=True)
O["worst_[幾筆差超過千分之一,最大相對差,99%分位]"] = dict(sorted(worst.items(), key=lambda x: -x[1][0])[:40])
json.dump(O, open(out, "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in O.items() if k != "days"}, ensure_ascii=False))
