"""轉入沒填均價：均價就是不知道，每一頁都一樣，賣出不算賺賠。12/25 以前存的還留著舊均價，讀的時候拿掉、資料庫不動。只用虛構的持股。"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from hc_holdings_helper import fresh_url
from twswing.web import api, db


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    with fresh_url(tmp_path) as url:
        e = db.get_engine(url)
        db.init_db(e)
        monkeypatch.setattr(api, "_engine", e)
        yield TestClient(api.app)
        e.dispose()


def ago(n):
    return (datetime.now(api.TAIPEI).date() - timedelta(days=n)).isoformat()


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def rows(c):
    return {h["stock_id"]: h for h in c.get("/api/holdings").json()}


def add(c, sid="1101", shares=1000, cost=40):
    return ok(c.post("/api/holdings", json={"stock_id": sid, "shares": shares, "cost": cost, "bought_on": ago(300)}))["id"]


def move(c, hid, **b):
    return ok(c.post(f"/api/holdings/{hid}/entries", json={"kind": "transfer_in", "date": ago(50), "shares": 500, **b}))


def stored(hid):
    with api.engine().connect() as conn:
        return conn.execute(select(db.holdings.c.cost).where(db.holdings.c.id == hid)).scalar()


def old_row(c, **b):
    """12/25 以前存的樣子：轉入沒填均價，資料庫裡留著轉入之前的均價。"""
    hid = add(c, **b)
    move(c, hid)
    with api.engine().begin() as conn:
        conn.execute(update(db.holdings).where(db.holdings.c.id == hid).values(cost=40))
    return hid


def sell(c, hid, n, day=0):
    return ok(c.post(f"/api/holdings/{hid}/sell", json={"shares": n, "price": 60, "sold_on": ago(day)}))


def test_average_unknown_after_a_transfer_without_price(client):
    a, b = add(client), add(client, "1102", cost=50)
    move(client, a)
    move(client, b, price=56)
    r = rows(client)
    assert (r["1101"]["shares"], r["1101"]["cost"]) == (1500, None)
    assert (r["1102"]["shares"], r["1102"]["cost"]) == (1500, 52)
    client.put(f"/api/holdings/{a}/match", json={"shares": 1500, "cost": 43})
    assert rows(client)["1101"]["cost"] == 43


def test_old_rows_read_as_unknown_and_stay_untouched_until_edited(client):
    hid, other = old_row(client), add(client, "1102", cost=50)
    r = rows(client)
    assert (r["1101"]["cost"], r["1102"]["cost"]) == (None, 50)
    assert ok(client.get(f"/api/holdings/{hid}/entries"))["summary"]["cost"] is None
    assert api.read_holdings(api.engine()).set_index("stock_id")["cost"].isna().to_dict() == {"1101": True, "1102": False}  # 規則那幾行用這份
    # 只看、只改停損價：資料庫裡的不動
    ok(client.put(f"/api/holdings/{hid}", json={"stock_id": "1101", "shares": 1500, "cost": None, "stop": 30}))
    assert (stored(hid), stored(other)) == (40, 50)
    # 改了那一檔（加一筆配息）才照明細重算
    ok(client.post(f"/api/holdings/{hid}/entries", json={"kind": "cash_dividend", "date": ago(1), "amount": 100}))
    assert stored(hid) is None


@pytest.mark.parametrize("n", [500, 1500])
def test_selling_from_an_old_row_never_makes_up_a_profit(client, n):
    hid = old_row(client)
    r = sell(client, hid, n)
    assert (r["pnl"], r["left"]) == (None, 1500 - n)
    t = client.get("/api/trades").json()[0]
    assert (t["pnl"], t["cost"]) == (None, None)
    # 刪掉：股數、明細放回來，均價還是不知道
    assert ok(client.delete(f"/api/trades/{t['id']}"))["restored"] == n
    h = rows(client)["1101"]
    assert (h["shares"], h["cost"]) == (1500, None)
    assert [e["kind"] for e in ok(client.get(f"/api/holdings/{h['id']}/entries"))["entries"]] == ["open", "transfer_in"]


def test_sale_dated_before_the_transfer_still_knows_its_average(client):
    hid = old_row(client)
    r = sell(client, hid, 200, day=60)  # 轉入之前賣的：那天的均價是 40
    assert r["pnl"] == pytest.approx((60 - 40) * 200 - r["fees"], abs=0.02)
    assert rows(client)["1101"]["cost"] is None


def test_uneven_old_ledger_with_blank_price_does_not_crash(client):
    hid = old_row(client)
    now = datetime.now(api.timezone.utc)
    with api.engine().begin() as conn:  # 舊版沒擋下來的：那天沒有這麼多股可以賣
        conn.execute(db.holding_entries.insert().values(holding_id=hid, kind="sell", date=ago(200), shares=1200, price=1, created_at=now))
    assert rows(client)["1101"]["cost"] is None
    assert client.post(f"/api/holdings/{hid}/sell", json={"shares": 100, "price": 60}).status_code == 422
    assert sell(client, hid, 1500)["pnl"] is None  # 全部賣掉照舊可以
