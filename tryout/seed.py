"""預覽和截圖用的假資料：台股、美股、持倉、現金、信貸全部是編的。"""
import json, os, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, "tests")
from synthetic import fake_revenue, fake_stocks
from twswing.web import api, dashboard, db
from fastapi.testclient import TestClient
e = db.get_engine(os.environ["DATABASE_URL"]); db.init_db(e); c = TestClient(api.app)
DAY = "2026-12-24"
dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(end=DAY, periods=430)]
rng = np.random.default_rng(3); fs = fake_stocks(dates, n=60)
base = {"TAIEX": 28000, "0050": 100, "00631L": 40}; extra = []
tr = np.concatenate([rng.normal(0.0008, 0.006, 330), rng.normal(-0.0025, 0.009, 100)])
for k, b in base.items():
    r = tr * (2 if k == "00631L" else 1); cl = b * np.exp(np.cumsum(r) - r.sum())
    extra.append(pd.DataFrame({"stock_id": k, "date": dates, "open": cl, "high": cl * 1.004, "low": cl * .996, "close": cl.round(2), "volume": 5_000_000, "turnover": 400_000_000_000 if k == "TAIEX" else 5_000_000_000}))
px = pd.concat([fs, *extra], ignore_index=True)
real = {"0050": "元大台灣50", "00631L": "元大台灣50正2", "TAIEX": "加權指數"}
inds = ["半導體業", "電子零組件業", "航運業", "金融保險業", "鋼鐵工業"]; al = list(px.stock_id.unique())
st = pd.DataFrame({"stock_id": al, "name": [real.get(s, f"假股{s}") for s in al], "market": "twse", "industry": [("ETF" if s in base else inds[i % 5]) for i, s in enumerate(al)], "is_common": [s not in base for s in al]})
inst = fs[fs.date >= dates[-60]][["stock_id", "date"]].copy()
for k in ("foreign_net", "trust_net", "dealer_net"): inst[k] = rng.normal(0, 1e5, len(inst)).astype(int)
def put(t, df):
    rows = df.to_dict("records")
    with e.begin() as x:
        for i in range(0, len(rows), 500): x.execute(t.insert(), rows[i:i + 500])
put(db.prices, px); put(db.stocks, st); put(db.institutional, inst); put(db.month_revenue, fake_revenue([s for s in al if s not in base], start="2024-11-01"))
dashboard.build_and_store(e)
t = px[px.stock_id == "TAIEX"].close; ma = t.tail(200).mean(); assert t.iloc[-1] < ma * .98
put(db.market_daily, pd.DataFrame([{"date": DAY, "light": "red", "score": 20.0, "exposure": .3, "stock_exposure": 0., "etf_on": False, "detail": {"summary": "假資料", "taiex": float(t.iloc[-1]), "ma_long": float(ma), "etf_target": "0050"}}]))
put(db.us_prices, pd.DataFrame([{"stock_id": "VOO", "date": DAY, "open": 500.0, "high": 500.0, "low": 500.0, "close": 500.0, "volume": 1}]))
for s, n, cost in (("0050", 3000, 90), ("00631L", 5000, 45), ("VOO", 10, 450)):
    r = c.post("/api/holdings", json={"stock_id": s, "shares": n, "cost": cost, "bought_on": "2026-03-02"}); assert r.status_code == 200, r.text
c.put("/api/settings", json={"holdings_done": True, "fee_discount": 0.6})
M = {"cash": [{"bank": "甲銀行活存", "ccy": "TWD", "amount": 80000, "on": "2026-12-26"}, {"bank": "乙銀行定存", "ccy": "TWD", "amount": 60000, "on": "2026-12-26"}, {"bank": "丙銀行外幣", "ccy": "USD", "amount": 1000, "on": "2026-12-26"}],
     "loans": [{"bank": "丁銀行信貸", "left": 200000, "rate": 3, "monthly": 6000, "end": "2029-11", "on": "2026-11-20"}],
     "lines": {}, "rev": 0}
assert c.put("/api/money", json=M).status_code == 200
L = [("2026-09-28", 265, 150, 210, 218), ("2026-10-05", 280, 151, 210, 212), ("2026-10-06", 276, 151, 205, 212), ("2026-10-22", 470, 154, 60, 212), ("2026-11-03", 498, 158, 90, 206),
     ("2026-11-20", 455, 152, 122, 200), ("2026-11-26", 462, 155, 130, 200), ("2026-12-08", 520, 161, 150, 200), ("2026-12-15", 508, 157, 172, 200), ("2026-12-24", 500, 160, 172, 200)]
db.set_kv(e, "money_log", {"days": [{"day": d, "tw": t * 1000, "us": u * 1000, "cash": k * 1000, "debt": b * 1000, "exposure": round((t * (1.4 if t > 400 else 1) + u) * 1000)} for d, t, u, k, b in L]})
def get(p):
    r = c.get("/api" + p); return {"s": r.status_code, "d": r.json()}
P = ["/today", "/freshness", "/holdings", "/trades", "/settings", "/portfolios", "/paper", "/push", "/forward", "/dashboard", "/screener", "/etf-lookthrough", "/watchlists", "/money", "/money/log", "/us"]
P += [f"/holdings/{h['id']}/entries" for h in c.get("/api/holdings").json()] + ["/chart/0050", "/stock/0050"]
D = {p: get(p) for p in P}; print("非 200", {p: (v["s"], str(v["d"])[:90]) for p, v in D.items() if v["s"] != 200})
D["/us/fx"] = {"s": 200, "d": {"rate": 32.0, "date": DAY}}; D["/money"]["d"]["fx"] = D["/us/fx"]["d"]
D["/money"]["d"]["unsettled"] = {"day": "2026-12-26", "stocks": ["0050"], "upto": "2026-12-26T03:00:00.000000+00:00", "due": "2026-12-29"}
print("money", json.dumps(D["/money"], ensure_ascii=False))
Path("out").mkdir(exist_ok=True); json.dump(D, open("out/base.json", "w"), ensure_ascii=False, separators=(",", ":"))
