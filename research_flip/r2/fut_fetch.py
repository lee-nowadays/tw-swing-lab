"""抓個股期貨每日行情（FinMind 免費；只在 Actions 跑）。挑法只看現股成交金額，不看報酬：
全部小型（100 股）＋ TX、MTX、TMF ＋ 標準契約按標的 2015～2024 總成交金額由大到小，補到 REQ_MAX 次為止。
存兩個檔：fut_pre2025.npz（分析用）、fut_lock.npz（2025 起，分析程式不讀）。輸出只有筆數，沒有價格。"""
import json, os, sqlite3, sys, time
import numpy as np, pandas as pd, requests
db, root, out = sys.argv[1:4]
API, H = "https://api.finmindtrade.com/api/v4/data", {"Authorization": f"Bearer {os.environ['FINMIND_TOKEN']}"}
REQ_MAX = 412
nreq, n402 = 0, 0


def get(**k):
    global nreq, n402
    for a in range(3):
        if nreq >= REQ_MAX or n402 >= 3:
            return None
        nreq += 1
        try:
            r = requests.get(API, params=k, headers=H, timeout=180)
            if r.status_code == 402:
                n402 += 1; print("402", nreq, flush=True); time.sleep(1200); continue
            j = r.json()
            if r.status_code == 200:
                time.sleep(1.6); return pd.DataFrame(j.get("data", []))
            print("狀態", r.status_code, flush=True)
        except Exception as e:
            print("錯", type(e).__name__, flush=True)
        time.sleep(5)
    return pd.DataFrame()


d = get(dataset="TaiwanFutOptDailyInfo")
d = d[(d.type == "TaiwanFuturesDaily") & d.code.str.fullmatch(r"[A-Z]{2}F")].copy()
con = sqlite3.connect(db)
st = pd.read_sql("SELECT stock_id, name FROM stocks", con)
tv = pd.read_sql("SELECT stock_id, SUM(turnover) tv FROM prices WHERE date >= '2015-01-01' AND date < '2025-01-01' GROUP BY stock_id", con).set_index("stock_id").tv
st = st[st.stock_id.str.fullmatch(r"[1-9]\d{3}")].copy()
st["tv"] = st.stock_id.map(tv).fillna(0)
nm = st.sort_values("tv", ascending=False).drop_duplicates("name").set_index("name").stock_id.to_dict()
ALIAS = {"三陽": "2206", "光磊": "2340", "輔祥": "6120", "大榮": "2608", "三商行": "2905", "國巨": "2327", "漢微科": "3658", "智通": "8932", "台灣虎航": "6757"}   # 改名；分析時用價格再核對
d["small"] = d.name.str.startswith("小型")
d["nm"] = d.name.str.replace("^小型", "", regex=True).str.replace("期貨.*$", "", regex=True).str.strip()
d["sid"] = d.nm.map(lambda x: nm.get(x) or ALIAS.get(x))
d = d[d.sid.notna()].copy()
d["tv"] = d.sid.map(tv).fillna(0)
s = d[d.small].sort_values("tv", ascending=False); b = d[~d.small].sort_values("tv", ascending=False)
plan = [("TX", "TX", 0), ("MTX", "TX", 1), ("TMF", "TX", 1)] + [(c, i, 1) for c, i in zip(s.code, s.sid)] + [(c, i, 0) for c, i in zip(b.code, b.sid)]
print("計畫", len(plan), "小型", len(s), "標準", len(b), flush=True)
parts, meta, bad = [], [], []
for c, sid, sm in plan:
    x = get(dataset="TaiwanFuturesDaily", data_id=c, start_date="2015-01-01", end_date="2026-12-24")
    if x is None:
        break
    if not len(x):
        bad.append(c); continue
    x = x[x.contract_date.astype(str).str.fullmatch(r"\d{6}")]
    x = x.assign(cm=x.contract_date.astype(int), am=(x.trading_session == "after_market").astype(np.int8), dn=x.date.str.replace("-", "").astype(int))
    x["rk"] = x.groupby(["dn", "am"]).cm.rank(method="first")
    x = x[x.rk <= 3]
    meta.append([c, sid, sm])
    q = np.column_stack([np.full(len(x), len(meta) - 1), x.dn, x.cm, x.am, x.open, x["max"], x["min"], x.close, x.volume, x.settlement_price, x.open_interest]).astype(np.float64)
    parts.append(q)
    if len(meta) % 40 == 0:
        print(len(meta), "檔", nreq, "次", flush=True)
A = np.vstack(parts)
cols = np.array(["ci", "date", "cm", "am", "open", "high", "low", "close", "vol", "settle", "oi"])
mt = np.array(meta, dtype=str)
for f, m in (("fut_pre2025", A[:, 1] < 20250101), ("fut_lock", A[:, 1] >= 20250101)):
    np.savez_compressed(os.path.join(os.environ["SAVE"], f + ".npz"), a=A[m], cols=cols, meta=mt)
o = {"requests": nreq, "n402": n402, "plan": len(plan), "got": len(meta), "empty": len(bad), "small_got": sum(int(m[2]) for m in meta), "std_not_fetched": max(0, len(plan) - len(meta) - len(bad)),
     "rows": len(A), "rows_pre2025": int((A[:, 1] < 20250101).sum()), "matched_F_codes": len(d), "stocks": int(d.sid.nunique())}
os.makedirs(os.path.dirname(out), exist_ok=True); json.dump(o, open(out, "w"), ensure_ascii=False, indent=1); print(o)
