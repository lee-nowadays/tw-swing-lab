"""賣出日期填早一點（有明細的持倉）：列表、明細、賣出紀錄三邊的數字要一致。只用虛構的持股。"""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from hc_holdings_helper import fresh_url
from twswing.web import api, db

TODAY = datetime.now(api.TAIPEI).date()


def ago(n):
    return (TODAY - timedelta(days=n)).isoformat()


@pytest.fixture()
def eng(tmp_path, monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    with fresh_url(tmp_path) as url:
        e = db.get_engine(url)
        db.init_db(e)
        monkeypatch.setattr(api, "_engine", e)
        yield e
        e.dispose()


@pytest.fixture()
def c(eng):
    return TestClient(api.app, raise_server_exceptions=False)


def add(c, **b):
    return c.post("/api/holdings", json={"stock_id": "9991", "shares": 1000, "cost": 100, "bought_on": ago(300), **b}).json()["id"]


def entry(c, hid, **b):
    b = {"fee": 0, **b} if b["kind"] == "buy" else b  # 這裡測的不是手續費：買進不估手續費，均價才好算
    r = c.post(f"/api/holdings/{hid}/entries", json=b)
    assert r.status_code == 200, r.text
    return r.json()


def sell(c, hid, shares, day, price=150):
    return c.post(f"/api/holdings/{hid}/sell", json={"shares": shares, "price": price, "sold_on": day})


def row(c, hid):
    h = next(x for x in c.get("/api/holdings").json() if x["id"] == hid)
    return h["shares"], h["cost"]


def summary(c, hid):
    r = c.get(f"/api/holdings/{hid}/entries")
    assert r.status_code == 200, r.text
    s = r.json()["summary"]
    return s["shares"], round(s["cost"], 4)


def test_sale_dated_before_match_keeps_matched_shares(c):
    """今天照券商改成 1200 股，再補記昨天賣的 200 股：1200 已經是賣完的數字，不能再扣一次。"""
    hid = add(c)
    entry(c, hid, kind="cash_dividend", date=ago(50), amount=10)
    c.put(f"/api/holdings/{hid}/match", json={"shares": 1200, "cost": 101})
    r = sell(c, hid, 200, ago(1))
    assert r.status_code == 200
    assert row(c, hid) == summary(c, hid) == (1200, 101.0)
    assert r.json()["left"] == 1200
    # 再記一筆配息，數字也不會跳
    entry(c, hid, kind="cash_dividend", date=ago(0), amount=10)
    assert row(c, hid) == (1200, 101.0)
    # 賣出紀錄的成本＝賣的那天的均價
    t = c.get("/api/trades").json()[0]
    assert t["cost"] == 100
    # 刪掉這筆賣出：股數以對帳為準
    assert c.delete(f"/api/trades/{t['id']}").json()["restored"] == 0
    assert row(c, hid) == summary(c, hid) == (1200, 101.0)


def test_sale_dated_before_buy_uses_cost_of_that_day(c):
    """今天用 200 加買 1000 股，再補記前天賣的 500 股：賣的是 100 買的那些，賺賠用 100 算。"""
    hid = add(c)
    entry(c, hid, kind="buy", date=ago(0), shares=1000, price=200)
    r = sell(c, hid, 500, ago(2)).json()
    want = round((500 * 100 + 1000 * 200) / 1500, 4)
    assert row(c, hid) == summary(c, hid) == (1500, want)
    t = c.get("/api/trades").json()[0]
    assert t["cost"] == 100
    fees = api.sell_fees("9991", 500, 150, 0.6)
    assert t["fees"] == r["fees"] == pytest.approx(fees, abs=0.01)
    assert t["pnl"] == r["pnl"] == pytest.approx(50 * 500 - fees, abs=0.01)
    # 付出去的錢：賣掉的成本加上剩下的成本，一塊都沒少
    assert t["cost"] * 500 + 1500 * row(c, hid)[1] == pytest.approx(300_000, abs=0.2)


def test_sale_bigger_than_held_that_day_is_refused(c):
    hid = add(c, shares=100)
    entry(c, hid, kind="buy", date=ago(0), shares=1000, price=200)
    before = row(c, hid)
    r = sell(c, hid, 500, ago(1))
    assert r.status_code == 422 and "100 股" in r.json()["detail"]
    assert c.get("/api/trades").json() == []
    assert row(c, hid) == before == summary(c, hid)
    assert len(c.get(f"/api/holdings/{hid}/entries").json()["entries"]) == 2


def test_backdated_sale_that_breaks_a_later_sale_is_refused(c):
    """那天雖然夠賣，但之後已經賣過一次，加起來超過：整筆不存。"""
    hid = add(c)
    entry(c, hid, kind="cash_dividend", date=ago(50), amount=10)
    assert sell(c, hid, 900, ago(5)).status_code == 200
    entry(c, hid, kind="buy", date=ago(1), shares=1000, price=100)
    assert sell(c, hid, 500, ago(9)).status_code == 422
    assert len(c.get("/api/trades").json()) == 1
    assert row(c, hid) == summary(c, hid) == (1100, 100.0)


def test_cost_unknown_that_day_falls_back_to_registered_cost(c):
    """轉入沒填價格、之後才調整成本：賣的那天算不出均價，用現在登記的。"""
    hid = add(c, cost=None)
    entry(c, hid, kind="cost_adjust", date=ago(1), price=120)
    assert sell(c, hid, 200, ago(3)).status_code == 200
    t = c.get("/api/trades").json()[0]
    assert t["cost"] == 120 and t["pnl"] is not None
    assert row(c, hid) == summary(c, hid) == (800, 120.0)


def test_sale_today_and_plain_holding_unchanged(c):
    """今天賣、沒有明細、全部賣掉：和以前一樣，用登記的均價。"""
    hid = add(c)
    entry(c, hid, kind="buy", date=ago(3), shares=1000, price=200)
    assert sell(c, hid, 500, ago(0)).json()["left"] == 1500
    assert row(c, hid) == summary(c, hid) == (1500, 150.0)
    assert c.get("/api/trades").json()[0]["cost"] == 150
    assert sell(c, hid, 1500, ago(9)).json()["left"] == 0
    assert c.get("/api/trades").json()[0]["cost"] == 150
    plain = add(c, stock_id="9992", cost=33.3333333)
    assert sell(c, plain, 400, ago(200)).json()["left"] == 600
    assert row(c, plain) == (600, 33.3333333)
    assert c.get("/api/trades").json()[0]["cost"] == 33.3333333


def _break(eng, hid):
    """以前存成的樣子：明細裡有一筆賣出比那天的股數還多。"""
    with eng.begin() as conn:
        conn.execute(db.holding_entries.insert().values(holding_id=hid, kind="sell", date=ago(400), shares=5000, price=1, trade_id=1))


def test_entries_that_do_not_add_up_say_so(c, eng):
    hid = add(c)
    entry(c, hid, kind="cash_dividend", date=ago(0), amount=10)
    _break(eng, hid)
    r = c.get(f"/api/holdings/{hid}/entries")
    assert r.status_code == 422 and "賣出" in r.json()["detail"]


def test_match_repairs_list_even_when_ledger_already_agrees(c, eng):
    """列表和明細以前就不一致：照明細的數字再存一次，列表要跟著對。"""
    hid = add(c)
    entry(c, hid, kind="cash_dividend", date=ago(0), amount=10)
    with eng.begin() as conn:
        conn.execute(db.holdings.update().where(db.holdings.c.id == hid).values(shares=700))
    r = c.put(f"/api/holdings/{hid}/match", json={"shares": 1000, "cost": 100}).json()
    assert row(c, hid) == (1000, 100.0)
    assert [e["kind"] for e in r["entries"]] == ["open", "cash_dividend"]  # 沒有多記一筆


@pytest.mark.parametrize("method", ["put", "delete"])
def test_edit_and_delete_entry_lock_the_holding_first(c, eng, method):
    hid = add(c)
    eid = entry(c, hid, kind="buy", date=ago(3), shares=1000, price=200)["entries"][-1]["id"]
    seen = []

    def note(conn, stmt, *_):
        if getattr(stmt, "is_select", False):
            locked = getattr(stmt, "_for_update_arg", None) is not None
            seen.append(("lock " if locked else "read ") + stmt.get_final_froms()[0].name)
        else:
            seen.append("write")

    event.listen(eng, "before_execute", note)
    try:
        kw = {"json": {"date": ago(4), "shares": 500, "price": 200}} if method == "put" else {}
        assert getattr(c, method)(f"/api/holdings/{hid}/entries/{eid}", **kw).status_code == 200
    finally:
        event.remove(eng, "before_execute", note)
    assert [x for x in seen if x != "read kv"][0] == "lock holdings", seen  # 設定（手續費幾折）先讀沒關係


def test_buy_fee_is_counted_once(c):
    """「買了」填成交價：手續費算進均價（和券商一樣），賣出只扣賣出那邊的。從頭到尾只扣一次。"""
    hid = c.post("/api/holdings", json={"stock_id": "9991", "shares": 1000, "cost": 50, "bought_on": ago(9), "bought": True}).json()["id"]
    assert row(c, hid) == (1000, 50.042)  # 50,000 × 0.1425% × 6 折＝42 元
    r = c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": ago(5), "shares": 1000, "price": 60}).json()
    assert r["entries"][-1]["fee"] == 51 and row(c, hid) == (2000, round((50_042 + 60_051) / 2000, 4))
    eid = r["entries"][-1]["id"]
    assert c.put(f"/api/holdings/{hid}/entries/{eid}", json={"date": ago(5), "shares": 1000, "price": 70}).json()["entries"][-1]["fee"] == 59
    got = sell(c, hid, 2000, ago(0), 80).json()
    out = 160_000 - 136 - 480  # 賣出手續費 136、證交稅 480
    assert (got["fees"], got["pnl"]) == (616, pytest.approx(out - 50_042 - 70_059, abs=0.2))


def test_old_purchase_without_fee_keeps_its_average_when_only_the_date_changes(c):
    hid = add(c, cost=50)
    eid = entry(c, hid, kind="buy", date=ago(5), shares=1000, price=60)["entries"][-1]["id"]
    with api.engine().begin() as conn:
        conn.execute(api.db.holding_entries.update().values(fee=None))  # 以前存的都沒有手續費
    url = f"/api/holdings/{hid}/entries/{eid}"
    assert c.put(url, json={"date": ago(4), "shares": 1000, "price": 60}).status_code == 200 and row(c, hid) == (2000, 55)
    assert c.put(url, json={"date": ago(4), "shares": 1000, "price": 70}).status_code == 200 and row(c, hid) == (2000, 60.0295)


def test_broker_average_and_old_records_stay_as_they_are(c):
    """照券商的均價登記的已經含手續費：不再加。美股不估。已經存著的賣出紀錄，之後再賣也不會改到它。"""
    a = add(c, cost=50)
    us = c.post("/api/holdings", json={"stock_id": "KO", "shares": 10, "cost": 50, "bought_on": ago(9), "bought": True}).json()["id"]
    assert row(c, a)[1] == 50 and row(c, us)[1] == 50
    sell(c, a, 400, ago(3))
    with api.engine().begin() as conn:
        conn.execute(api.db.trades.update().values(fees=999.5, pnl=1.25))
    sell(c, a, 300, ago(0))
    t = c.get("/api/trades").json()
    assert (t[1]["fees"], t[1]["pnl"]) == (999.5, 1.25) and t[0]["pnl"] != 1.25
