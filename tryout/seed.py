"""把試抓的美股配上假的台股、假的持倉，給預覽和截圖用（只在暫存的 SQLite 裡）。"""
import json, os, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, "tests")
from synthetic import fake_revenue, fake_stocks
from twswing.web import api, dashboard, db
from fastapi.testclient import TestClient
e = db.get_engine(os.environ["DATABASE_URL"]); db.init_db(e)
c = TestClient(api.app)
us_day = c.get("/api/us/dashboard").json()["date"]
real_tw = {r.stock_id: r.close for r in db.read_df(e, db.prices.select()).itertuples()}
with e.begin() as x: x.execute(db.prices.delete())
dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(end="2026-12-25", periods=430)]
rng = np.random.default_rng(3)
fs = fake_stocks(dates, n=90)
ids = list(fs.stock_id.unique()); ren = {ids[0]: "2330", ids[1]: "2317", ids[2]: "2454"}
fs["stock_id"] = fs.stock_id.replace(ren)
if "2330" in real_tw:  # 走勢是假的，最後一天接到真的收盤，才不會和 ADR 那張表差太多
    q = fs.stock_id == "2330"; k = real_tw["2330"] / fs[q].close.iloc[-1]
    for col in ("open", "high", "low", "close"): fs.loc[q, col] = (fs.loc[q, col] * k).round(1)
base = {"TAIEX": 28000, "0050": 62, "00631L": 28}
tr = rng.normal(0.0004, 0.01, len(dates)); extra = []
for k, b in base.items():
    r = tr * (2 if k == "00631L" else 1); cl = b * np.exp(np.cumsum(r) - r.sum())
    extra.append(pd.DataFrame({"stock_id": k, "date": dates, "open": cl, "high": cl * 1.004, "low": cl * .996, "close": cl.round(2), "volume": 5_000_000, "turnover": 400_000_000_000 if k == "TAIEX" else 5_000_000_000}))
px = pd.concat([fs, *extra], ignore_index=True)
real = {"2330": "台積電", "2317": "鴻海", "2454": "聯發科", "0050": "元大台灣50", "00631L": "元大台灣50正2", "TAIEX": "加權指數"}
inds = ["半導體業", "電子零組件業", "航運業", "金融保險業", "鋼鐵工業"]
al = [s for s in px.stock_id.unique()]
st = pd.DataFrame({"stock_id": al, "name": [real.get(s, f"假股{s}") for s in al], "market": "twse", "industry": [("ETF" if s in base else "半導體業" if s in real else inds[i % 5]) for i, s in enumerate(al)], "is_common": [s not in base for s in al]})
inst = fs[fs.date >= dates[-60]][["stock_id", "date"]].copy()
for k in ("foreign_net", "trust_net", "dealer_net"): inst[k] = rng.normal(0, 1e5, len(inst)).astype(int)
rev = fake_revenue([s for s in al if s not in base], start="2024-11-01")
def put(t, df):
    rows = df.to_dict("records")
    with e.begin() as x:
        for i in range(0, len(rows), 500): x.execute(t.insert(), rows[i:i + 500])
put(db.prices, px); put(db.stocks, st); put(db.institutional, inst); put(db.month_revenue, rev)
dashboard.build_and_store(e)
taiex = px[px.stock_id == "TAIEX"].close; ma = taiex.tail(200).mean(); on = bool(taiex.iloc[-1] > ma)
put(db.market_daily, pd.DataFrame([{"date": dates[-1], "light": "green", "score": 70.0, "exposure": 1.0, "stock_exposure": .5, "etf_on": on, "detail": {"summary": "假資料", "taiex": float(taiex.iloc[-1]), "ma_long": float(ma), "etf_target": "00631L" if on else "0050"}}]))
last = {s: c.get(f"/api/us/stock/{s}").json()["bars"][-1]["c"] for s in ("NVDA", "VOO", "TQQQ", "MSFT", "TSM", "AAPL")}
def add(s, n, cost, **k):
    r = c.post("/api/holdings", json={"stock_id": s, "shares": n, "cost": cost, **k}); assert r.status_code == 200, r.text; return r.json()["id"]
add("NVDA", 40, round(last["NVDA"] * .72, 2), bought_on="2026-04-08")
add("VOO", 12, round(last["VOO"] * .9, 2), bought_on="2026-02-10")
add("TQQQ", 60, round(last["TQQQ"] * 1.08, 2), bought_on="2026-10-20")
m = add("MSFT", 8, round(last["MSFT"] * .97, 2), bought_on="2026-09-15")
add("TSM", 15, None, stop=round(last["TSM"] * 1.02, 2))
c.post(f"/api/holdings/{m}/entries", json={"kind": "buy", "date": "2026-12-10", "shares": 2, "price": round(last["MSFT"] * 1.01, 2)})
a = add("AAPL", 10, round(last["AAPL"] * .88, 2), bought_on="2026-05-04")
print("sell", c.post(f"/api/holdings/{a}/sell", json={"shares": 10, "price": round(last["AAPL"] * .99, 2), "sold_on": "2026-12-15"}).status_code)
add("0050", 3000, 55.2, bought_on="2026-03-02"); add("00631L", 5000, 24.1, bought_on="2026-08-11"); add("2330", 200, float(px[px.stock_id == "2330"].close.iloc[-1]) * .9, bought_on="2026-06-22")
print("watch", c.put("/api/watchlists", json={"lists": [{"name": "我的自選", "ids": ["NVDA", "GOOGL", "AMD", "QQQ", "TSM", "SOXL", "2330", "0050", "BRK-B"]}]}).status_code)
def get(p):
    r = c.get("/api" + p); return {"s": r.status_code, "d": r.json()}
P = ["/today", "/freshness", "/holdings", "/trades", "/settings", "/portfolios", "/paper", "/push", "/forward", "/dashboard", "/screener", "/etf-lookthrough", "/watchlists", "/us/dashboard", "/us/screener", "/us", "/us/paper", "/us/fx"]
P += [f"/holdings/{h['id']}/entries" for h in c.get("/api/holdings").json()] + [f"/chart/{s}" for s in ("QQQ", "SPY", "NVDA", "2330", "0050")] + [f"/stock/{s}" for s in al if s != "TAIEX"]
P += [f"/portfolios/{x['id']}" for x in c.get("/api/portfolios").json().get("portfolios", [])]
D = {p: get(p) for p in P}
bad = {p: (v["s"], str(v["d"])[:90]) for p, v in D.items() if v["s"] != 200}; print("非 200", bad)
data = Path("out/data"); data.mkdir(parents=True, exist_ok=True)
json.dump(D, open(data / "base.json", "w"), ensure_ascii=False, separators=(",", ":"))
uu = c.get("/api/us/screener").json(); names = [dict(zip(uu["cols"], r)) for r in uu["data"]]
json.dump([{"stock_id": r["id"], "name": r["n"], "en": r.get("en"), "close": r["c"]} for r in names] + st[st.stock_id != "TAIEX"].assign(close=[float(px[px.stock_id == s].close.iloc[-1]) for s in al if s != "TAIEX"])[["stock_id", "name", "close"]].to_dict("records"), open(data / "names.json", "w"), ensure_ascii=False)
B = [{} for _ in range(60)]
for i, r in enumerate(names): B[i % 60][f"/us/stock/{r['id']}"] = get(f"/us/stock/{r['id']}")
json.dump({k: i for i, b in enumerate(B) for k in b}, open(data / "index.json", "w"))
for i, b in enumerate(B): json.dump(b, open(data / f"s{i}.json", "w"), ensure_ascii=False, separators=(",", ":"))
print("stocks bad", [k for b in B for k, v in b.items() if v["s"] != 200], sum(f.stat().st_size for f in data.iterdir()) // 1024, "KB")
