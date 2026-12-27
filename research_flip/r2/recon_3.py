"""對帳 (c) 的追查：正式和研究資料庫的原始資料差在哪（只有筆數）。網站真的會走的那條路（正式資料庫只讀行情表＋本機鏡像＋現抓 Yahoo）重算 12-15～12-24，和研究資料庫重疊的日子（到 12-22）比是不是同一檔。
正式資料庫連線設 default_transaction_read_only=on，只碰 prices、institutional、corporate_actions、month_revenue、stocks。輸出沒有代號、價格、報酬。
用法：python recon_3.py <研究 db> <out>（twswing 要先裝網站分支那份）"""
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
O = {"tag": "recon_3", "read_only": True, "mirror_restored": os.path.exists(os.environ["MIRROR_DB"])}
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
st = SITE["stocks"]
W0, W1 = "2025-10-01", "2026-12-22"
f = lambda x: x[x.stock_id.str.fullmatch(r"[1-9]\\d{3}") & (x.date >= W0) & (x.date <= W1)]  # noqa: E731
from twswing.overnight import features as ft
pool = set()
for d in ("2026-12-15", "2026-12-16", "2026-12-22"):
    x = SITE["prices"]
    pool |= set(ft.pool_ids(d, x[(x.date >= "2026-09-01") & (x.date <= d)])[0])
O["pool"] = len(pool)
P = lambda x: x[x.stock_id.isin(pool)]  # noqa: E731
a, b = P(f(SITE["prices"])), P(f(LAB["prices"]))
m = a.merge(b, on=["stock_id", "date"], how="outer", suffixes=("", "_l"), indicator=True)
O["prices"] = {"both": int((m._merge == "both").sum()), "only_site": m[m._merge == "left_only"].groupby("date").size().sort_values(ascending=False).head(8).to_dict(), "only_site_n": int((m._merge == "left_only").sum()),
               "only_lab": m[m._merge == "right_only"].groupby("date").size().sort_values(ascending=False).head(8).to_dict(), "only_lab_n": int((m._merge == "right_only").sum()), "only_lab_stocks": int(m[m._merge == "right_only"].stock_id.nunique())}
q2 = m[m._merge == "both"]
for c in ("open", "high", "low", "close", "volume", "turnover"):
    r = (q2[c].astype(float) - q2[c + "_l"].astype(float)).abs() / q2[c + "_l"].astype(float).abs().clip(lower=1e-9)
    z = q2[r > (1e-6 if c not in ("volume", "turnover") else 1e-3)]
    O["prices"][c] = {"n": len(z), "stocks": int(z.stock_id.nunique()), "dates": int(z.date.nunique()), "first": z.date.min() if len(z) else None, "last": z.date.max() if len(z) else None, "median_rel": float(r[r > 1e-6].median()) if (r > 1e-6).any() else 0.0, "n_any": int((r > 1e-9).sum())}
a, b = P(f(SITE["inst"])), P(f(LAB["inst"]))
m = a.merge(b, on=["stock_id", "date"], how="outer", suffixes=("", "_l"), indicator=True)
O["inst"] = {k: {"n": int((m._merge == k).sum()), "top_dates": m[m._merge == k].groupby("date").size().sort_values(ascending=False).head(8).to_dict()} for k in ("left_only", "right_only")}
q2 = m[m._merge == "both"]
for c in ("foreign_net", "trust_net", "dealer_net"):
    z = q2[(q2[c].fillna(0).astype(float) - q2[c + "_l"].fillna(0).astype(float)).abs() > 0]
    O["inst"][c] = {"n": len(z), "of": len(q2), "dates": int(z.date.nunique()), "last": z.date.max() if len(z) else None, "nan_site": int(q2[c].isna().sum()), "nan_lab": int(q2[c + "_l"].isna().sum())}
a, b = (P(f(x["actions"][(x["actions"].before_price > 0) & (x["actions"].after_price > 0)])) for x in (SITE, LAB))
m = a.merge(b, on=["stock_id", "date"], how="outer", suffixes=("", "_l"), indicator=True)
O["actions"] = {**{k: int((m._merge == k).sum()) for k in ("both", "left_only", "right_only")}, "left_kinds": m[m._merge == "left_only"].kind.value_counts().to_dict(), "right_kinds": m[m._merge == "right_only"].kind_l.value_counts().to_dict(),
                "ratio_diff": int((((m.after_price / m.before_price) - (m.after_price_l / m.before_price_l)).abs() > 1e-4).sum()), "right_dates": sorted(m[m._merge == "right_only"].date.unique())[-8:], "left_dates": sorted(m[m._merge == "left_only"].date.unique())[-8:]}
a, b = SITE["stocks"].set_index("stock_id"), LAB["stocks"].set_index("stock_id")
k = sorted(pool & set(a.index) & set(b.index))
O["stocks"] = {"common": len(k), "industry_diff": int((a.industry.reindex(k).fillna("") != b.industry.reindex(k).fillna("")).sum()), "industry_null_site": int(a.industry.reindex(k).isna().sum()), "industry_null_lab": int(b.industry.reindex(k).isna().sum()), "market_diff": int((a.market.reindex(k).fillna("") != b.market.reindex(k).fillna("")).sum())}
x, y = (s["prices"][(s["prices"].stock_id == "TAIEX") & (s["prices"].date >= W0) & (s["prices"].date <= W1)].set_index("date") for s in (SITE, LAB))
O["taiex"] = {c: [int(((x[c] - y[c]).abs() > .01).sum()), int(x[c].isna().sum()), len(x), len(y)] for c in ("open", "close")}
O["first_date_site"] = {k: str(v.date.min()) for k, v in SITE.items() if k != "stocks"}
g = SITE["prices"][SITE["prices"].stock_id.isin(pool)].groupby("stock_id").size()
h = LAB["prices"][LAB["prices"].stock_id.isin(pool) & (LAB["prices"].date >= O["first_date_site"]["prices"])].groupby("stock_id").size().reindex(g.index)
O["history_rows"] = {"site_shorter_by_5+": int((g < h - 5).sum()), "lab_shorter_by_5+": int((h < g - 5).sum()), "lab_nan": int(h.isna().sum())}
json.dump(O, open(out, "w"), ensure_ascii=False, indent=1, default=str)
print(json.dumps(O, ensure_ascii=False, default=str))
