"""個股期貨：先看代號和名稱對得到幾檔（只用 1 次 FinMind，不抓行情）。"""
import json, os, re, sqlite3, sys
import pandas as pd, requests
db, root, out = sys.argv[1:4]
r = requests.get("https://api.finmindtrade.com/api/v4/data", params={"dataset": "TaiwanFutOptDailyInfo"}, headers={"Authorization": f"Bearer {os.environ['FINMIND_TOKEN']}"}, timeout=120)
d = pd.DataFrame(r.json().get("data", [])); d = d[d.type == "TaiwanFuturesDaily"].copy()
con = sqlite3.connect(db)
st = pd.read_sql("SELECT stock_id, name, market, delisted_on FROM stocks", con)
last = pd.read_sql("SELECT stock_id, SUM(turnover) tv FROM prices WHERE date >= '2015-01-01' AND date < '2025-01-01' GROUP BY stock_id", con).set_index("stock_id").tv
one = st[st.stock_id.str.fullmatch(r"[1-9]\d{3}")]
nm = one.groupby("name").stock_id.apply(list).to_dict()
d["small"] = d.name.str.startswith("小型"); d["nm"] = d.name.str.replace("^小型", "", regex=True).str.replace("期貨.*$", "", regex=True).str.strip()
d["sid"] = d.nm.map(lambda x: nm.get(x, [None])[0]); d["last"] = d.code.str[-1]
a = d[d.sid.isna()]
o = {"futures_codes": len(d), "len": d.code.str.len().value_counts().to_dict(), "matched": int(d.sid.notna().sum()), "matched_F": int((d.sid.notna() & (d["last"] == "F")).sum()),
     "matched_stocks": int(d.sid.nunique()), "small": int(d.small.sum()), "small_matched": int((d.small & d.sid.notna()).sum()), "last_char": d["last"].value_counts().to_dict(),
     "dup_names_in_stocks": sum(len(v) > 1 for v in nm.values()), "n_stocks": len(one), "stocks_noname": int((one.name.isna() | (one.name == "")).sum()),
     "per_stock_F": d[(d["last"] == "F") & d.sid.notna()].groupby("sid").size().value_counts().to_dict(),
     "unmatched": [f"{c}:{n}" for c, n in zip(a.code, a.name)], "matched_nonF": [f"{c}:{n}" for c, n in zip(d.code, d.name) if c[-1] != "F"][:60],
     "small_list": [f"{c}:{n}" for c, n in zip(d.code[d.small], d.name[d.small])]}
q = pd.Series({s: last.get(s, 0) for s in d.sid.dropna().unique()}).sort_values(ascending=False)
o["cum_turnover_share_of_all"] = {str(k): round(float(q.head(k).sum() / last[last.index.str.fullmatch(r"[1-9]\d{3}")].sum()), 3) for k in (100, 150, 200, 250, 300)}
os.makedirs(os.path.dirname(out), exist_ok=True); json.dump(o, open(out, "w"), ensure_ascii=False, indent=0, default=str); print("ok", o["matched"])
