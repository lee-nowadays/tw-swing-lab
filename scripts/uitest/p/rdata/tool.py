"""tool.py CMD DBURL OUT：哪一版程式看 PYTHONPATH。seed 建舊資料／read 只讀／replay 重做舊操作／cases 刪賣出紀錄等情境／copy 把種子 sqlite 搬進 Postgres"""
import json, os, sys, threading
cmd, url, out = sys.argv[1:4]
os.environ["DATABASE_URL"] = url
os.environ.pop("API_KEY", None)
from datetime import datetime, timezone  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, inspect, select  # noqa: E402
import twswing  # noqa: E402
from twswing.web import api, db  # noqa: E402
eng = db.get_engine()
print(cmd, twswing.__path__[0], eng.dialect.name)
if cmd == "copy":
    db.init_db(eng)
    src = create_engine("sqlite:////tmp/web-seed.sqlite")
    have = set(inspect(src).get_table_names())
    keep = ["TAIEX", "0050", "00631L", "2330", "2317", "2412", "2454", "2881", "2882", "1301", "3008"]
    n = {}
    for t in db.metadata.sorted_tables:
        if t.name not in have or t.name in ("holdings", "holding_entries", "trades"):
            continue
        q = select(t)
        if t.name in ("prices", "institutional", "credit"):
            q = q.where(t.c.stock_id.in_(keep))
        with src.connect() as a:
            rows = [dict(r) for r in a.execute(q).mappings()]
        if rows:
            with eng.begin() as b:
                b.execute(t.insert(), rows)
        n[t.name] = len(rows)
    print(n)
    sys.exit()
c = TestClient(api.app)
api.engine()  # 照正式的走：init_db（建表、補欄位、改型別）
steps = []


def raw(drop_time=False):
    with eng.connect() as conn:
        return {t: [{k: v for k, v in dict(r).items() if not (drop_time and k == "created_at")}
                    for r in conn.execute(select(getattr(db, t)).order_by(getattr(db, t).c.id)).mappings()] for t in ("holdings", "holding_entries", "trades")}


def schema():
    i = inspect(eng)
    return {t: [(x["name"], str(x["type"]), x["nullable"]) for x in i.get_columns(t)] for t in ("holdings", "holding_entries", "trades", "kv")}


def snapshot(dt=False):
    hs = c.get("/api/holdings").json()
    return {"raw": raw(dt), "schema": schema(), "holdings": hs, "trades": c.get("/api/trades").json(), "settings": c.get("/api/settings").json(),
            "entries": {h["id"]: {k: v for k, v in c.get(f"/api/holdings/{h['id']}/entries").json().items() if k != "kinds"} for h in hs}}


def do(m, u, b=None):
    r = c.request(m, u, json=b)
    j = r.json()
    steps.append([m, u, b, r.status_code, {k: v for k, v in j.items() if k not in ("kinds", "restored")} if isinstance(j, dict) else j, raw(True)])
    return j


add = lambda **b: do("POST", "/api/holdings", {"stop": None, "note": "", **b})["id"]  # noqa: E731
ent = lambda i, **b: do("POST", f"/api/holdings/{i}/entries", b)  # noqa: E731
sell = lambda i, n, p=35.4, d="2026-12-16": do("POST", f"/api/holdings/{i}/sell", {"shares": n, "price": p, "sold_on": d})  # noqa: E731
last = lambda: c.get("/api/trades").json()[0]["id"]  # noqa: E731


def build():
    add(stock_id="0056", shares=1234, cost=36.5678, bought_on="2025-12-17")
    add(stock_id="00878", shares=2000, cost=None, bought_on="2025-03-24")
    add(stock_id="006208", shares=305, cost=120.05, bought_on=None, stop=100.5)
    a = add(stock_id="0051", shares=1000, cost=77.7, bought_on="2024-05-06")
    ent(a, kind="transfer_in", date="2025-06-01", shares=333)
    ent(a, kind="cost_adjust", date="2025-06-02", price=70.1234)
    b = add(stock_id="0052", shares=700, cost=150, bought_on="2025-01-02")
    ent(b, kind="buy", date="2025-02-03", shares=300, price=160.35, fee=20)
    ent(b, kind="cash_dividend", date="2025-07-20", amount=1500)
    ent(b, kind="split", date="2025-08-01", shares=3000)
    ent(b, kind="stock_dividend", date="2025-08-01", shares=40)
    ent(b, kind="cost_adjust", date="2024-12-01", price=149.99)
    sell(b, 1111, 45.6, "2025-09-09")
    d = add(stock_id="0053", shares=100, cost=90, bought_on="2025-01-02")
    ent(d, kind="transfer_in", date="2025-06-01", shares=50)
    do("PUT", f"/api/holdings/{d}/match", {"shares": 151, "cost": 91.2345})
    e = add(stock_id="0055", shares=500, cost=25, bought_on="2025-01-02")
    ent(e, kind="buy", date="2025-04-01", shares=500, price=27)
    ids = [x["id"] for x in ent(e, kind="buy", date="2025-05-01", shares=100, price=26)["entries"]]
    do("PUT", f"/api/holdings/{e}/entries/{ids[1]}", {"date": "2025-04-02", "shares": 400, "price": 27.5})
    do("DELETE", f"/api/holdings/{e}/entries/{ids[2]}")
    do("PUT", f"/api/holdings/{e}", {"stock_id": "0055", "shares": 9, "cost": 9, "bought_on": "2025-01-02", "stop": 20, "note": "x"})
    f = add(stock_id="2412", shares=10, cost=120, bought_on="2025-01-02")
    sell(f, 10, 125, "2025-09-09")
    do("DELETE", f"/api/trades/{last()}")
    g = add(stock_id="QQQ", shares=3, cost=400.12, bought_on="2025-01-02")
    sell(g, 1, 500, "2025-09-09")
    do("PUT", "/api/settings", {"capital": 500000, "fee_discount": 0.28, "holdings_done": True})


def cases():
    """每個情境一個代號，回最後的列（股數、均價、買進日）和刪紀錄的回應"""
    res = {}
    rows = lambda s: [(h["shares"], h["cost"], h["bought_on"], h["stop"]) for h in c.get("/api/holdings").json() if h["stock_id"] == s]  # noqa: E731
    undo = lambda t: (lambda r: [r.status_code, r.json()])(c.delete(f"/api/trades/{t}"))  # noqa: E731
    A = dict(shares=3000, cost=36.5, bought_on="2025-12-16")

    def case(name):
        def deco(fn):
            s = f"9{len(res):03d}"
            try:
                r = fn(s)
            except Exception as x:  # noqa: BLE001
                r = repr(x)[:300]
            res[name] = {"undo": r, "rows": rows(s)}
        return deco

    @case("沒明細，賣 1000 刪掉")
    def _(s):
        i = add(stock_id=s, **A); sell(i, 1000); return undo(last())

    @case("買進日空白，賣 1000 刪掉")
    def _(s):
        i = add(stock_id=s, **{**A, "bought_on": None}); sell(i, 1000); return undo(last())

    @case("買進日空白、均價空白，賣 1000 刪掉")
    def _(s):
        i = add(stock_id=s, shares=3000, cost=None, bought_on=None); sell(i, 1000); return undo(last())

    @case("賣後改均價再刪")
    def _(s):
        i = add(stock_id=s, **A); sell(i, 1000); t = last(); do("PUT", f"/api/holdings/{i}/match", {"shares": 2000, "cost": 36.2}); return undo(t)

    @case("賣後加買再刪")
    def _(s):
        i = add(stock_id=s, **A); sell(i, 1000); t = last(); ent(i, kind="buy", date="2026-12-16", shares=100, price=35); return undo(t)

    @case("同一天同股數同價賣兩次，刪第一筆再刪第二筆")
    def _(s):
        i = add(stock_id=s, **A); sell(i, 1000); t1 = last(); sell(i, 1000); t2 = last(); a = undo(t1), rows(s); return a, undo(t2)

    @case("有明細，同一天同樣賣兩次，刪第一筆")
    def _(s):
        i = add(stock_id=s, **A); ent(i, kind="buy", date="2026-12-10", shares=1000, price=35); sell(i, 1000); t1 = last(); sell(i, 1000); return undo(t1)

    @case("有明細賣一部分再賣光，刪後面再刪前面")
    def _(s):
        i = add(stock_id=s, **A); ent(i, kind="buy", date="2026-12-10", shares=1000, price=35); sell(i, 1000); t1 = last(); sell(i, 3000); t2 = last(); a = undo(t2), rows(s); return a, undo(t1)

    @case("兩列同一天買（30 塊 500 股、36.5 塊 3000 股），36.5 那列賣光再刪")
    def _(s):
        add(stock_id=s, shares=500, cost=30, bought_on="2025-12-16"); i = add(stock_id=s, **A); sell(i, 3000); return undo(last())

    @case("賣後用改股數改回 3000，再刪賣出紀錄（沒明細）")
    def _(s):
        i = add(stock_id=s, **A); sell(i, 1000); t = last(); do("PUT", f"/api/holdings/{i}/match", {"shares": 3000, "cost": 36.5}); return undo(t)

    @case("賣後對帳再刪（有明細）")
    def _(s):
        i = add(stock_id=s, **A); ent(i, kind="cash_dividend", date="2026-01-10", amount=5); sell(i, 1000); t = last(); do("PUT", f"/api/holdings/{i}/match", {"shares": 5000, "cost": 36}); return undo(t)

    @case("股數超過 21 億")
    def _(s):
        r = TestClient(api.app, raise_server_exceptions=False).post("/api/holdings", json={"stock_id": s, "shares": 3000000000}); return r.status_code, r.text[:100]

    @case("兩台同時賣 2000（只有 3000）")
    def _(s):
        i = add(stock_id=s, **A); o = []
        ts = [threading.Thread(target=lambda: o.append(TestClient(api.app).post(f"/api/holdings/{i}/sell", json={"shares": 2000, "price": 35}).status_code)) for _ in range(2)]
        [t.start() for t in ts]; [t.join() for t in ts]; return sorted(o)

    @case("兩台同時刪同一筆賣出紀錄")
    def _(s):
        i = add(stock_id=s, **A); sell(i, 1000); t = last(); o = []
        ts = [threading.Thread(target=lambda: o.append(TestClient(api.app).delete(f"/api/trades/{t}").status_code)) for _ in range(2)]
        [t_.start() for t_ in ts]; [t_.join() for t_ in ts]; return sorted(o)
    q = lambda x: [(r["stock_id"], r["name"]) for r in c.get("/api/stocks", params={"q": x}).json()][:3]  # noqa: E731
    db.upsert(eng, db.stocks, [{"stock_id": "00646", "name": "元大S&P500"}, {"stock_id": "00712", "name": "復華富時不動產"}, {"stock_id": "00757", "name": "統一FANG+"}])
    res["找股票"] = {x: q(x) for x in ("元大s&p500", "fang+", "%", "00646")}
    return res


if cmd in ("seed", "replay"):
    build()
r = {"cases": cases()} if cmd == "cases" else {"snapshot": snapshot(cmd == "replay"), "steps": steps if cmd == "replay" else []}
json.dump(r, open(out, "w"), ensure_ascii=False, indent=1, default=str, sort_keys=True)
