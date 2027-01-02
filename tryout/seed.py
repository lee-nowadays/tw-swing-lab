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
DAY = "2026-12-31"; USDAY = "2026-12-31"
dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(end=DAY, periods=431) if d.strftime("%Y-%m-%d") != "2026-12-25"]
rng = np.random.default_rng(3); fs = fake_stocks(dates, n=260)
base = {"TAIEX": 28000, "0050": 100, "00631L": 40}; extra = []
tr = np.concatenate([rng.normal(0.0008, 0.006, 330), rng.normal(-0.0025, 0.009, 100)])
for k, b in base.items():
    r = tr * (2 if k == "00631L" else 1); cl = b * np.exp(np.cumsum(r) - r.sum())
    extra.append(pd.DataFrame({"stock_id": k, "date": dates, "open": cl, "high": cl * 1.004, "low": cl * .996, "close": cl.round(2), "volume": 5_000_000, "turnover": 400_000_000_000 if k == "TAIEX" else 5_000_000_000}))
px = pd.concat([fs, *extra], ignore_index=True)
real = {"0050": "元大台灣50", "00631L": "元大台灣50正2", "TAIEX": "加權指數"}
NAMES = ["假股甲", "測試電子", "範例科技-KY", "樣本航運", "虛構金控", "示範精密工業", "編造光電", "假鋼"]
inds = ["半導體業", "電子零組件業", "航運業", "金融保險業", "鋼鐵工業"]; al = list(px.stock_id.unique())
st = pd.DataFrame({"stock_id": al, "name": [real.get(s, NAMES[i % len(NAMES)] + ("" if i < len(NAMES) else str(i))) for i, s in enumerate(al)], "market": "twse", "industry": [("ETF" if s in base else inds[i % 5]) for i, s in enumerate(al)], "is_common": [s not in base for s in al]})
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
T.DAY = USDAY; T.DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-10-01", USDAY) if T.nyse_open(d.strftime("%Y-%m-%d"))]
u = T.universe(); b = T.bars([*uni.INDEXES, *(x["id"] for x in u), *uni.ETFS, *uni.ADRS])
for tk, v in (("TWD=X", 32.0), ("VOO", 500.0)):
    m = b.stock_id == tk; f = v / b[m].close.iloc[-1]; b.loc[m, ["close", "adj_close"]] *= f
us_market.save(e, b, us_board.compute(b, u, USDAY, {x["id"]: x["en"] for x in u}), u, {x["id"]: x["en"] for x in u}, [], [], None, USDAY)
q = b[b.stock_id == "QQQ"].sort_values("date").close; qm = float(q.tail(200).mean()); qd = float(q.iloc[-1]) / qm - 1
put(db.us_daily, pd.DataFrame([{"date": USDAY, "on": qd > 0, "exposure": 1.0 if qd > 0 else 0.0, "detail": {"summary": "假資料", "qqq": round(float(q.iloc[-1]), 2), "ma200": round(qm, 2), "dist": qd, "band": 0.01, "changed": False}}]))
db.set_kv(e, "backtest", json.load(open("results/backtest.json", encoding="utf-8")))
FAKE = [s for s in al if s not in base][0]; fpx = float(px[px.stock_id == FAKE].close.iloc[-1])
ID = {}
for s, n, cost, day in (("0050", 20000, 62, "2025-08-12"), ("00631L", 30000, 45, "2026-08-11"), (FAKE, 3000, round(fpx * 1.08, 2), "2026-05-07"), ("VOO", 10, 450, "2026-03-02")):
    r = c.post("/api/holdings", json={"stock_id": s, "shares": n, "cost": cost, "bought_on": day}); assert r.status_code == 200, r.text; ID[s] = r.json()["id"]
for d, n, p in (("2025-11-10", 1000, 71.5), ("2026-02-09", 1500, 88.2), ("2026-06-10", 1200, 104.6)):
    r = c.post(f"/api/holdings/{ID['0050']}/entries", json={"kind": "buy", "date": d, "shares": n, "price": p}); assert r.status_code == 200, r.text
print("div", c.post(f"/api/holdings/{ID['0050']}/entries", json={"kind": "cash_dividend", "date": "2026-07-20", "amount": 21400}).status_code)
print("sell", c.post(f"/api/holdings/{ID['00631L']}/sell", json={"shares": 1000, "price": 43.5, "sold_on": "2026-11-18"}).status_code)
print("watch", c.put("/api/watchlists", json={"lists": [{"name": "我的自選", "ids": ["0050", FAKE, "VOO", "YAB"]}]}).status_code)
c.put("/api/settings", json={"holdings_done": True, "fee_discount": 0.6})
M = {"cash": [{"bank": "甲銀行", "ccy": "TWD", "amount": 284300, "on": "2026-12-30"}, {"bank": "乙郵局", "ccy": "TWD", "amount": 121650, "on": "2026-12-30"}],
     "loans": [{"bank": "丙銀行", "left": 1186400, "rate": 2.8, "monthly": 16150, "end": "2031-05", "on": "2026-12-30"}, {"bank": "丁銀行", "left": 458200, "rate": 3.4, "monthly": 7480, "end": "2030-09", "on": "2026-12-30"}],
     "lines": {}, "rev": 0}
assert c.put("/api/money", json=M).status_code == 200
L = [("2026-09-28", 3180, 0, 260, 1790), ("2026-10-06", 3240, 0, 255, 1770), ("2026-10-22", 3420, 0, 230, 1765), ("2026-11-03", 3510, 0, 310, 1745), ("2026-11-20", 3390, 0, 330, 1720), ("2026-11-26", 3460, 0, 340, 1720), ("2026-12-08", 3650, 0, 380, 1700), ("2026-12-15", 3600, 0, 400, 1665), ("2026-12-24", 3720, 0, 400, 1650), ("2026-12-31", 3790, 160, 405, 1645)]
db.set_kv(e, "money_log", {"days": [{"day": d, "tw": t * 1000, "us": u * 1000, "cash": k * 1000, "debt": b * 1000, "exposure": round((t * 1.3 + u) * 1000)} for d, t, u, k, b in L]})
def get(p):
    r = c.get("/api" + p); return {"s": r.status_code, "d": r.json()}
P = ["/today", "/freshness", "/holdings", "/trades", "/settings", "/portfolios", "/paper", "/push", "/forward", "/dashboard", "/screener", "/etf-lookthrough", "/watchlists", "/money", "/money/log", "/us", "/us/dashboard", "/us/screener", "/us/paper"]
P += [f"/holdings/{h['id']}/entries" for h in c.get("/api/holdings").json()] + [f"/chart/{s}" for s in ("QQQ", "SPY", "VOO", "0050", FAKE)] + ["/stock/0050", f"/stock/{FAKE}", "/us/stock/YAB", "/us/stock/VOO"] + [f"/portfolios/{x['id']}" for x in c.get("/api/portfolios").json().get("portfolios", [])]
D = {p: get(p) for p in P}; print("非 200", {p: (v["s"], str(v["d"])[:90]) for p, v in D.items() if v["s"] != 200})
D["/us/fx"] = {"s": 200, "d": {"rate": 32.0, "date": USDAY}}; D["/money"]["d"]["fx"] = D["/us/fx"]["d"]
D["TRY"] = {"fake": FAKE}
v = c.post("/api/voice/prepare", json={"areas": ["holdings", "money"], "changes": [{"kind": "buy", "stock": "0050", "shares": 100, "price": 100, "date": "2026-12-24"}, {"kind": "cash", "bank": "甲銀行", "delta": -10000}]}); print("voice", v.status_code, v.text[:300])
D["TRY"]["voice"] = get("/voice/waiting")["d"]; D["/voice/waiting"] = {"s": 200, "d": {"waiting": None}}
print("money", json.dumps(D["/money"], ensure_ascii=False))
# ---- 模擬帳戶、隔日沖、模擬實驗：照正式畫面的樣子編的數字 ----
PD = [x for x in dates if x >= "2026-01-02"]; r2 = np.random.default_rng(11)
def curve(end):
    w = np.cumsum(r2.normal(0, .011, len(PD))); w = w - w[0] - np.linspace(0, 1, len(PD)) * (w[-1] - w[0] - np.log(1 + end))
    return [{"date": d, "equity": round(1e6 * float(np.exp(v)))} for d, v in zip(PD, w)]
PP = D["/paper"]["d"]; PP["config"].update(start_on="2026-01-02", main="stocks"); PP["data_date"] = DAY
NM = {s["stock_id"]: s["name"] for s in st.to_dict("records")}; SOME = [s for s in al if s not in base][3:8]; CL = {s: float(px[px.stock_id == s].close.iloc[-1]) for s in [*SOME, "0050", "00631L"]}
for a in PP["accounts"]:
    end = {"stocks": .0315, "half": .214, "all": .171, "early": .171, "hold0050": .286}[a["id"]]
    cv = curve(end); a.update(started_on="2026-01-02", updated_on=DAY, equity=cv[-1]["equity"], curve=cv); a["return"] = cv[-1]["equity"] / 1e6 - 1
    if a["benchmark"]: continue
    hold = [("0050", .66)] + ([(x, .05) for x in SOME] if a["id"] == "stocks" else []); pos = []
    for k, (x, w) in enumerate(hold):
        c0 = CL[x] / (1 + [-.06, .11, .2, -.04, .03, .28][k]); n = int(a["equity"] * w / CL[x])
        pos.append({"stock_id": x, "name": NM[x], "shares": n, "cost": round(c0, 2), "close": CL[x], "value": n * CL[x], "pnl": n * (CL[x] - c0), "pnl_pct": CL[x] / c0 - 1, "sleeves": ["ETF 換檔規則" if x == "0050" else "新高突破"], "weight": n * CL[x] / a["equity"], "stop": None if x == "0050" else round(c0 * .9, 2), "entry_date": "2026-11-20"})
    tr_ = [{"id": k, "date": d, "side": sd, "stock_id": x, "name": NM[x], "shares": 120, "price": CL[x], "fee": 20, "pnl": pn, "reason": why, "sleeve": "新高突破"} for k, (d, sd, x, pn, why) in enumerate([("2026-12-31", "buy", SOME[0], None, "創 60 日新高且帶量"), ("2026-12-30", "sell", SOME[1], 3120, "收盤跌破 20 日線"), ("2026-12-22", "sell", SOME[2], -1840, "收盤跌破停損價")])]
    PP["detail"][a["id"]] = {"date": DAY, "equity": a["equity"], "cash": a["equity"] - sum(x["value"] for x in pos), "positions": pos, "orders": [] if a["id"] != "stocks" else [{"side": "buy", "stock_id": SOME[4], "name": NM[SOME[4]], "shares": None, "value": 51000, "reason": "創 60 日新高且帶量", "sleeve": "新高突破"}],
        "trades": tr_ if a["id"] == "stocks" else tr_[:0], "trade_count": 3 if a["id"] == "stocks" else 0, "fees_total": 1260, "dividends_total": 8200, "skipped": [{"date": "2026-12-23", "stock_id": SOME[3], "name": NM[SOME[3]], "reason": "開盤漲停，沒買", "sleeve": "新高突破"}] if a["id"] == "stocks" else []}
def flip(name, days, seed, kind):
    g = np.random.default_rng(seed); rows, eq, cv, x = [], 1.0, [], []
    for i, d in enumerate(days):
        s_ = SOME[int(g.integers(5))]; last_ = i == len(days) - 1
        if g.random() < .2 and not last_ or (last_ and kind == "ai" and len(days) == 1): rows.append({"date": d, "status": "none", "stock_id": None, "price_1324": None, "buy": None, "sell_date": None, "sell": None, "net": None, "flag": None, "reason": None, "sell_at": None, "name": None})
        else:
            net = None if last_ else float(g.normal(.001, .018)); b_ = round(CL[s_], 1)
            rows.append({"date": d, "status": "bought", "stock_id": s_, "price_1324": b_, "buy": b_, "sell_date": None if last_ else days[i + 1], "sell": None if last_ else round(b_ * (1.00671 + net), 1), "net": net, "flag": None, "reason": None, "sell_at": None if last_ else "open", "name": NM[s_]})
            if net is not None: eq *= 1 + net; x.append(net)
        if kind == "ai": rows[-1]["ai"] = {"asks": 3, "votes": 2, "saved_at": "12:54", "why": "前十檔今天都沒有夠強的理由，風險比較大" if rows[-1]["stock_id"] is None else "量能放大、產業轉強，尾盤有機會續強", "against": "大盤還在 200 日線下", "top3": [], "news": [{"source": "中央社", "title": "假的新聞標題，只是看畫面", "url": None}]}
        cv.append({"date": d, "ret": round(eq - 1, 6)})
    x = np.array(x); m = lambda v: float(v.mean()) if len(v) else None
    main = {"days": len(rows), "bought": sum(r["status"] == "bought" for r in rows), "closed": len(x), "wins": int((x > 0).sum()), "win_rate": m(x > 0) if len(x) else None, "avg_win": m(x[x > 0]), "avg_loss": m(x[x <= 0]), "avg_net": m(x), "return": eq - 1 if len(x) else None, "max_drawdown": -.041 if len(x) else None, "missed": 0, "not_filled": 0, "held": 0, "curve": cv}
    h = [{"date": d, "ret": round(.002 * i, 5)} for i, d in enumerate(days)]
    return {"state": "running", "state_text": "進行中", "start_on": days[0], "judge_on": "2027-12-28", "data_date": days[-1], "name": name, "main": main, "hold0050": {"return": h[-1]["ret"], "curve": h}, "compare": [{"id": "slip2", "name": "", "avg_net": -.001, "return": -.02}, {"id": "full_fee", "name": "", "avg_net": -.0005, "return": -.01}] if len(x) else [], "rows": rows[::-1]}
K = (("", "隔日沖", 5, "main"), ("-vote", "隔日沖投票版", 6, "vote"), ("-ai", "隔日沖 AI 版", 7, "ai"))
for k, n, sd, kind in K: D["/overnight" + k] = {"s": 200, "d": flip(n, [x for x in dates if x >= "2026-12-28"], sd, kind)}
D["TRY"]["flip"] = {"/overnight" + k: flip(n, [x for x in dates if x >= "2026-12-01"], sd, kind) for k, n, sd, kind in K}
F = json.load(open("tryout/forward.json")); D["/forward"]["d"] = {**F["a"], "needs_user": 0, "rules": [{**r, "needs_user": False, "state": "checking", "state_text": "進行中", "lines": []} for r in F["a"]["rules"]]}; D["TRY"]["fwd"] = F["b"]
PP["last_run"] = None
# 美股模擬帳戶：真的程式、編的價格（2008 起，中間有一次大跌）
from twswing.web import us_paper
from twswing.data.us import nyse_open
LD = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2008-06-26", USDAY) if nyse_open(d.strftime("%Y-%m-%d"))]
mk = np.random.default_rng(5).normal(0.00052, 0.0095, len(LD)); mk[60:170] -= 0.006
fr = []
for k, (t_, be, p0) in enumerate((("VT", .97, 33), ("SPY", 1.0, 110), ("QQQ", 1.18, 42), ("VIG", .82, 45))):
    cl = p0 * np.exp(np.cumsum(mk * be + np.random.default_rng(40 + k).normal(0.00003 * k, .0025, len(LD))))
    dv = [round(float(c_) * .004, 4) if d[5:7] in ("03", "06", "09", "12") and "18" <= d[8:] <= "24" and LD[i - 1][8:] < "18" else 0.0 for i, (d, c_) in enumerate(zip(LD, cl))]
    fr.append(pd.DataFrame({"stock_id": t_, "date": LD, "open": cl, "close": cl, "div": dv}))
fr = pd.concat(fr, ignore_index=True)
q_ = fr[(fr.stock_id == "QQQ") & (fr.date >= "2024-10-01")]
with e.begin() as x: x.execute(db.us_prices.delete().where(db.us_prices.c.stock_id == "QQQ"))
db.upsert(e, db.us_prices, [{"stock_id": "QQQ", "date": r.date, "open": r.open, "high": r.open, "low": r.open, "close": r.close, "volume": 1} for r in q_.itertuples()])
db.set_kv(e, "us_dividends", {"QQQ": {r.date: r.div for r in q_.itertuples() if r.div}})
try: us_paper.step(e)
except Exception as x: print("step", repr(x))
print(us_paper.step_mix(e, lambda: fr, None, USDAY))
for q in ("", "?span=all", "?span=five", "?span=year"): D["/us/paper" + q] = get("/us/paper" + q)
print("us paper", [(a["id"], a.get("return"), a.get("mdd")) for a in D["/us/paper"]["d"]["accounts"]] if D["/us/paper"]["s"] == 200 else D["/us/paper"])
D["/stocks"] = {"s": 200, "d": [{"stock_id": x["stock_id"], "name": x["name"], "close": float(px[px.stock_id == x["stock_id"]].close.iloc[-1])} for x in st.to_dict("records") if x["stock_id"] != "TAIEX"]}
Path("out").mkdir(exist_ok=True); json.dump(D, open("out/base.json", "w"), ensure_ascii=False, separators=(",", ":"))
