"""獨立檢查用的假資料（編的）。在要測的那一版的 repo 根目錄跑：python chk/seed.py"""
import os, sys
sys.path.insert(0, "tests")
import numpy as np, pandas as pd
from synthetic import fake_revenue, fake_stocks
from twswing.web import api, dashboard, db, us_market
from twswing.data import us_universe as uni
from fastapi.testclient import TestClient
e = db.get_engine(os.environ["DATABASE_URL"]); db.init_db(e); api._engine = e; H = {"X-Api-Key": os.environ.get("API_KEY", "")}; c = TestClient(api.app, headers=H)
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
def put(t, df): db.upsert(e, t, df.to_dict("records"), 500)
put(db.prices, px); put(db.stocks, st); put(db.institutional, inst); put(db.month_revenue, fake_revenue([s for s in al if s not in base], start="2024-11-01"))
dashboard.build_and_store(e)
put(db.market_daily, pd.DataFrame([{"date": d, "light": "red", "score": 20.0, "exposure": .3, "stock_exposure": 0., "etf_on": False, "detail": {"summary": "假資料", "etf_target": "0050"}} for d in dates[-6:]]))
import test_us_market as T
from twswing.analysis import us_board
T.DAY = DAY; T.DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-10-01", DAY) if T.nyse_open(d.strftime("%Y-%m-%d"))]
u = T.universe(); b = T.bars([*uni.INDEXES, *(x["id"] for x in u), *uni.ETFS, *uni.ADRS])
for t, v in (("TWD=X", 32.0), ("VOO", 500.0)):
    m = b.stock_id == t; f = v / b[m].close.iloc[-1]; b.loc[m, ["close", "adj_close"]] *= f
res = us_board.compute(b, u, DAY, {x["id"]: x["en"] for x in u})
us_market.save(e, b, res, u, {x["id"]: x["en"] for x in u}, [], [], None, DAY)
for s, n, cost in (("0050", 3000, 90), ("00631L", 5000, 45), ("VOO", 10, 450)):
    r = c.post("/api/holdings", json={"stock_id": s, "shares": n, "cost": cost, "bought_on": "2026-03-02"}); assert r.status_code == 200, r.text
c.put("/api/settings", json={"holdings_done": True, "fee_discount": 0.6})
print("fx", c.get("/api/money").json()["fx"], [(h["stock_id"], h["close"]) for h in c.get("/api/holdings").json()])
