"""已登記的資料改版前後一樣嗎：用「和真的一樣形狀」的虛構紀錄，不碰正式資料庫。
  seed  DB OUT   用改版前的程式，經 API 建資料（各種明細都有）、把讀到的全部存成 OUT
  read  DB OUT   用改版後的程式開同一個資料庫，只讀，存成 OUT
  replay DB OUT  用某一版程式從空的資料庫重做同一串舊操作（買、轉入、調整成本、賣、刪、改），存每一步的結果
"""
import json
import os
import sys

cmd, dbfile, out = sys.argv[1:4]
os.environ["DATABASE_URL"] = f"sqlite:///{dbfile}"
os.environ.pop("API_KEY", None)
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import twswing  # noqa: E402
from twswing.web import db  # noqa: E402
from twswing.web.api import app  # noqa: E402

print(cmd, twswing.__path__[0])
eng = db.get_engine()
db.metadata.create_all(eng)
c = TestClient(app)
steps = []


def raw():
    with eng.connect() as conn:
        return {t: [{k: (str(v) if k == "created_at" and cmd != "replay" else v) for k, v in dict(r).items() if not (k == "created_at" and cmd == "replay")}
                    for r in conn.execute(select(getattr(db, t)).order_by(getattr(db, t).c.id)).mappings()]
                for t in ("holdings", "holding_entries", "trades")}


def snapshot():
    hs = c.get("/api/holdings").json()
    return {"raw": raw(), "holdings": hs, "trades": c.get("/api/trades").json(),
            "entries": {h["id"]: {k: v for k, v in c.get(f"/api/holdings/{h['id']}/entries").json().items() if k != "kinds"} for h in hs}}


def do(method, url, body=None):
    r = c.request(method, url, json=body)
    steps.append([method, url, body, r.status_code, {k: v for k, v in r.json().items() if k != "kinds"} if isinstance(r.json(), dict) else r.json(), snapshot()["raw"]])
    return r.json()


def build():
    add = lambda **b: do("POST", "/api/holdings", {"stop": None, "note": "", **b})["id"]  # noqa: E731
    ent = lambda i, **b: do("POST", f"/api/holdings/{i}/entries", b)  # noqa: E731
    # 三檔 ETF，剛登記、沒有明細（成本有小數、一檔沒填成本、一檔沒日期）
    add(stock_id="0056", shares=1234, cost=36.5678, bought_on="2025-12-17")
    add(stock_id="00878", shares=2000, cost=None, bought_on="2025-03-24")
    add(stock_id="006208", shares=305, cost=120.05, bought_on=None, stop=100.5)
    # 轉倉後調整成本
    a = add(stock_id="0051", shares=1000, cost=77.7, bought_on="2024-05-06")
    ent(a, kind="transfer_in", date="2025-06-01", shares=333)
    ent(a, kind="cost_adjust", date="2025-06-02", price=70.1234)
    # 買、配息、配股、分割、賣一部分、補一筆比開帳早的調整成本、同一天兩筆
    b = add(stock_id="0052", shares=700, cost=150, bought_on="2025-01-02")
    ent(b, kind="buy", date="2025-02-03", shares=300, price=160.35, fee=20)
    ent(b, kind="cash_dividend", date="2025-07-20", amount=1500)
    ent(b, kind="split", date="2025-08-01", shares=3000)
    ent(b, kind="stock_dividend", date="2025-08-01", shares=40)
    ent(b, kind="cost_adjust", date="2024-12-01", price=149.99)
    do("POST", f"/api/holdings/{b}/sell", {"shares": 1111, "price": 45.6, "sold_on": "2025-09-09"})
    # 轉入沒填價格（均價算不出來）
    d = add(stock_id="0053", shares=100, cost=90, bought_on="2025-01-02")
    ent(d, kind="transfer_in", date="2025-06-01", shares=50)
    # 改一筆、刪一筆、改停損
    e = add(stock_id="0055", shares=500, cost=25, bought_on="2025-01-02")
    r = ent(e, kind="buy", date="2025-04-01", shares=500, price=27)
    r = ent(e, kind="buy", date="2025-05-01", shares=100, price=26)
    ids = [x["id"] for x in r["entries"]]
    do("PUT", f"/api/holdings/{e}/entries/{ids[1]}", {"date": "2025-04-02", "shares": 400, "price": 27.5})
    do("DELETE", f"/api/holdings/{e}/entries/{ids[2]}")
    do("PUT", f"/api/holdings/{e}", {"stock_id": "0055", "shares": 9, "cost": 9, "bought_on": "2025-01-02", "stop": 20, "note": "x"})
    # 全部賣掉再刪掉賣出紀錄（放回來）
    f = add(stock_id="2412", shares=10, cost=120, bought_on="2025-01-02")
    do("POST", f"/api/holdings/{f}/sell", {"shares": 10, "price": 125, "sold_on": "2025-09-09"})
    do("DELETE", f"/api/trades/{c.get('/api/trades').json()[0]['id']}")


if cmd in ("seed", "replay"):
    build()
json.dump({"snapshot": snapshot(), "steps": steps if cmd == "replay" else []}, open(out, "w"), ensure_ascii=False, indent=1, default=str, sort_keys=True)
