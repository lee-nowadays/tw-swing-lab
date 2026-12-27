"""對帳 (c) 的歸因：正式資料庫一樣一樣換成研究資料庫的（產業、公司行動、法人、行情），看差異從哪來。網站真的會走的那條路（正式資料庫只讀行情表＋本機鏡像＋現抓 Yahoo）重算 12-15～12-24，和研究資料庫重疊的日子（到 12-22）比是不是同一檔。
正式資料庫連線設 default_transaction_read_only=on，只碰 prices、institutional、corporate_actions、month_revenue、stocks。輸出沒有代號、價格、報酬。
用法：python recon_4.py <研究 db> <out>（twswing 要先裝網站分支那份）"""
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
O = {"tag": "recon_4", "read_only": True, "mirror_restored": os.path.exists(os.environ["MIRROR_DB"])}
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


com = LAB["stocks"].set_index("stock_id").industry
I = SITE["stocks"].assign(industry=[com.get(x) if com.get(x) is not None else y for x, y in zip(SITE["stocks"].stock_id, SITE["stocks"].industry)])
S1 = {**SITE, "stocks": I}
S2 = {**S1, "actions": LAB["actions"]}
S3 = {**S2, "inst": LAB["inst"]}
S4 = {**S3, "prices": LAB["prices"]}
ONLY = {"只換產業": S1, "只換公司行動": {**SITE, "actions": LAB["actions"]}, "只換法人": {**SITE, "inst": LAB["inst"]}, "產業＋公司行動": S2, "再加法人": S3, "再加行情": S4}
O["days"] = []
for d in [x for x in days if x <= "2026-12-22"]:
    G, w = one(LAB, d, lab_bars, lab_us)
    row = {"day": d[5:]}
    for k, S in {"原樣": SITE, **ONLY}.items():
        F, r = one(S, d, bars, site_us)
        _, i, j = np.intersect1d(F.stock_id, G.stock_id, return_indices=True)
        row[k] = {}
        for v in r:
            s_, p, o, a1 = r[v]
            s2, p2, o2, a2 = w[v]
            q_ = s_.can[i] & s2.can[j]
            dp = np.abs((p[i] - p2[j])[q_])
            row[k][v] = [bool(o[:1] == o2[:1]), a2.index(a1[0]) + 1 if a1[0] in a2 else None, round(1e4 * float(np.median(dp)), 2), round(1e4 * float(np.quantile(dp, .99)), 2), round(1e4 * float(dp.max()), 2)]
    O["days"].append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)
O["格式"] = "[挑到同一檔, 網站第一名在研究排第幾, 預測差中位數（萬分之一）, 99%分位, 最大]"
a_, b_ = SITE["stocks"].set_index("stock_id").industry, com
k_ = [x for x in a_.index if x in b_.index and x in set(F.stock_id[F.pool])]
O["industry_pairs"] = pd.Series([f"{a_[x]} / {b_[x]}" for x in k_ if a_[x] != b_[x]]).value_counts().head(20).to_dict()
json.dump(O, open(out, "w"), ensure_ascii=False, indent=1)
