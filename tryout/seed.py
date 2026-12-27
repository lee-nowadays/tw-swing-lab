"""預覽和截圖用的假資料：台股、美股、持倉、現金、信貸全部是編的。"""
import json, os, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, "tests")
from synthetic import fake_revenue, fake_stocks
from twswing.web import api, dashboard, db, us_market
from twswing.data import us_universe as uni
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
import test_us_market as T
from twswing.analysis import us_board
T.DAY = DAY; T.DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-10-01", DAY) if T.nyse_open(d.strftime("%Y-%m-%d"))]
u = T.universe(); b = T.bars([*uni.INDEXES, *(x["id"] for x in u), *uni.ETFS, *uni.ADRS])
for tk, v in (("TWD=X", 32.0), ("VOO", 500.0)):
    m = b.stock_id == tk; f = v / b[m].close.iloc[-1]; b.loc[m, ["close", "adj_close"]] *= f
us_market.save(e, b, us_board.compute(b, u, DAY, {x["id"]: x["en"] for x in u}), u, {x["id"]: x["en"] for x in u}, [], [], None, DAY)
FAKE = [s for s in al if s not in base][0]; fpx = float(px[px.stock_id == FAKE].close.iloc[-1])
ID = {}
for s, n, cost, day in (("0050", 2000, 62, "2025-08-12"), ("00631L", 5000, 45, "2026-08-11"), (FAKE, 600, round(fpx * 1.08, 2), "2026-05-07"), ("VOO", 10, 450, "2026-03-02")):
    r = c.post("/api/holdings", json={"stock_id": s, "shares": n, "cost": cost, "bought_on": day}); assert r.status_code == 200, r.text; ID[s] = r.json()["id"]
for d, n, p in (("2025-11-10", 300, 71.5), ("2026-02-09", 300, 88.2), ("2026-06-10", 400, 104.6)):
    r = c.post(f"/api/holdings/{ID['0050']}/entries", json={"kind": "buy", "date": d, "shares": n, "price": p}); assert r.status_code == 200, r.text
print("div", c.post(f"/api/holdings/{ID['0050']}/entries", json={"kind": "cash_dividend", "date": "2026-07-20", "amount": 4200}).status_code)
print("sell", c.post(f"/api/holdings/{ID['00631L']}/sell", json={"shares": 1000, "price": 43.5, "sold_on": "2026-11-18"}).status_code)
print("watch", c.put("/api/watchlists", json={"lists": [{"name": "我的自選", "ids": ["0050", FAKE, "VOO", "YAB"]}]}).status_code)
c.put("/api/settings", json={"holdings_done": True, "fee_discount": 0.6})
M = {"cash": [{"bank": "甲銀行", "ccy": "TWD", "amount": 84300, "on": "2026-12-27"}, {"bank": "乙郵局", "ccy": "TWD", "amount": 21650, "on": "2026-12-27"}],
     "loans": [{"bank": "丙銀行", "left": 312400, "rate": 2.8, "monthly": 6150, "end": "2031-05", "on": "2026-12-27"}, {"bank": "丁銀行", "left": 96800, "rate": 3.4, "monthly": 2480, "end": "2030-09", "on": "2026-12-27"}],
     "lines": {}, "rev": 0}
assert c.put("/api/money", json=M).status_code == 200
L = [("2026-09-28", 265, 150, 210, 218), ("2026-10-05", 280, 151, 210, 212), ("2026-10-06", 276, 151, 205, 212), ("2026-10-22", 470, 154, 60, 212), ("2026-11-03", 498, 158, 90, 206),
     ("2026-11-20", 455, 152, 122, 200), ("2026-11-26", 462, 155, 130, 200), ("2026-12-08", 520, 161, 150, 200), ("2026-12-15", 508, 157, 172, 200), ("2026-12-24", 500, 160, 172, 200)]
db.set_kv(e, "money_log", {"days": [{"day": d, "tw": t * 1000, "us": u * 1000, "cash": k * 1000, "debt": b * 1000, "exposure": round((t * (1.4 if t > 400 else 1) + u) * 1000)} for d, t, u, k, b in L]})
def get(p):
    r = c.get("/api" + p); return {"s": r.status_code, "d": r.json()}
P = ["/today", "/freshness", "/holdings", "/trades", "/settings", "/portfolios", "/paper", "/push", "/forward", "/dashboard", "/screener", "/etf-lookthrough", "/watchlists", "/money", "/money/log", "/us", "/us/dashboard", "/us/screener", "/us/paper"]
P += [f"/holdings/{h['id']}/entries" for h in c.get("/api/holdings").json()] + [f"/chart/{s}" for s in ("QQQ", "SPY", "VOO", "0050", FAKE)] + ["/stock/0050", f"/stock/{FAKE}", "/us/stock/YAB", "/us/stock/VOO"] + [f"/portfolios/{x['id']}" for x in c.get("/api/portfolios").json().get("portfolios", [])]
D = {p: get(p) for p in P}; print("非 200", {p: (v["s"], str(v["d"])[:90]) for p, v in D.items() if v["s"] != 200})
D["/us/fx"] = {"s": 200, "d": {"rate": 32.0, "date": DAY}}; D["/money"]["d"]["fx"] = D["/us/fx"]["d"]
D["TRY"] = {"fake": FAKE}
v = c.post("/api/voice/prepare", json={"areas": ["holdings", "money"], "changes": [{"kind": "buy", "stock": "0050", "shares": 100, "price": 98.5, "date": "2026-12-24"}, {"kind": "cash", "bank": "甲銀行", "delta": -9850}]}); print("voice", v.status_code, v.text[:300])
D["TRY"]["voice"] = get("/voice/waiting")["d"]; D["/voice/waiting"] = {"s": 200, "d": {"waiting": None}}
print("money", json.dumps(D["/money"], ensure_ascii=False))
Path("out").mkdir(exist_ok=True); json.dump(D, open("out/base.json", "w"), ensure_ascii=False, separators=(",", ":"))
