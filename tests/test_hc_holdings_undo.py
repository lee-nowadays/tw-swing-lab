"""刪掉「全部賣掉」的賣出紀錄：明細、配息、備註要一起回來，也不能併到別列。只用虛構的持股。"""
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from hc_holdings_helper import fresh_url
from twswing.web import api, backup, db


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


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def add(c, **b):
    return ok(c.post("/api/holdings", json={"stock_id": "9991", "shares": 1000, "cost": 30, "bought_on": "2026-01-05", **b}))["id"]


def entry(c, hid, **b):
    b = {"fee": 0, **b} if b["kind"] == "buy" else b  # 這裡測的不是手續費：買進不估手續費，均價才好算
    return ok(c.post(f"/api/holdings/{hid}/entries", json=b))


def sell(c, hid, n, day="2026-12-16"):
    ok(c.post(f"/api/holdings/{hid}/sell", json={"shares": n, "price": 35, "sold_on": day}))
    return c.get("/api/trades").json()[0]["id"]


def undo(c, tid):
    return ok(c.delete(f"/api/trades/{tid}"))


def rows(c):
    return [(h["shares"], h["cost"]) for h in c.get("/api/holdings").json()]


def full(c, hid):
    """列表那一列加上全部明細（編號會換新的，不比）。"""
    h = next(x for x in c.get("/api/holdings").json() if x["id"] == hid)
    e = ok(c.get(f"/api/holdings/{hid}/entries"))
    return {k: h[k] for k in ("stock_id", "shares", "cost", "bought_on", "stop", "note")}, e["summary"], \
        [{k: v for k, v in x.items() if k not in ("id", "holding_id")} for x in e["entries"]]


def rich(c):
    hid = add(c, stop=20, note="長期放")
    entry(c, hid, kind="buy", date="2026-03-02", shares=500, price=33, fee=20, note="加碼")
    entry(c, hid, kind="cash_dividend", date="2026-07-20", amount=900)
    return hid


def only(c):
    h = c.get("/api/holdings").json()
    assert len(h) == 1
    return h[0]["id"]


def test_undo_sell_all_brings_entries_back(c, eng):
    hid = rich(c)
    before = full(c, hid)
    r = undo(c, sell(c, hid, 1500))
    assert r["restored"] == 1500
    now = only(c)
    assert full(c, now) == before
    assert c.get("/api/trades").json() == []
    # 之後照常可以加、可以賣
    entry(c, now, kind="buy", date="2026-12-17", shares=100, price=36)
    assert rows(c)[0][0] == 1600


def test_trades_list_does_not_carry_the_saved_entries(c):
    sell(c, rich(c), 1500)
    t = c.get("/api/trades").json()[0]
    assert set(t) == {"id", "stock_id", "name", "shares", "cost", "price", "bought_on", "sold_on", "fees", "pnl", "note", "stop", "market"}


def test_undo_full_then_partial_ends_in_one_row_with_history(c):
    hid = rich(c)
    before = full(c, hid)
    a = sell(c, hid, 500)
    b = sell(c, hid, 1000)
    undo(c, b)
    assert undo(c, a)["restored"] == 500
    assert full(c, only(c)) == before


def test_undo_partial_first_then_full_keeps_share_count(c):
    """先刪前面那筆部分賣出，再刪全部賣掉的：股數不能多也不能少。"""
    hid = rich(c)
    a = sell(c, hid, 500)
    b = sell(c, hid, 1000)
    undo(c, a)
    undo(c, b)
    assert sum(n for n, _ in rows(c)) == 1500


def test_saved_entries_survive_backup_and_restore(c, eng, tmp_path, monkeypatch):
    hid = rich(c)
    before = full(c, hid)
    sell(c, hid, 1500)
    data = json.loads(json.dumps(backup.export(eng), ensure_ascii=False))
    with fresh_url(tmp_path, "back") as url:
        e2 = db.get_engine(url)
        db.init_db(e2)
        backup.restore(e2, data)
        monkeypatch.setattr(api, "_engine", e2)
        undo(c, c.get("/api/trades").json()[0]["id"])
        assert full(c, only(c)) == before
        e2.dispose()


def test_undo_sell_all_puts_back_exactly_what_the_list_said(c, eng):
    """列表和明細以前就不一致的那種：放回來的是賣掉之前那一列的數字，不多不少，也不會刪不掉。"""
    hid = rich(c)
    with eng.begin() as conn:
        conn.execute(db.holdings.update().where(db.holdings.c.id == hid).values(shares=1400, cost=31.5))
    assert undo(c, sell(c, hid, 1400))["restored"] == 1400
    assert rows(c) == [(1400, 31.5)]


def test_undo_sell_all_never_joins_another_lot(c):
    """同一檔兩筆都沒填買進日、均價不同：賣光第二筆再刪掉，還是兩筆。"""
    add(c, bought_on=None, cost=50)
    b = add(c, bought_on=None, cost=90, note="第二筆")
    undo(c, sell(c, b, 1000))
    h = c.get("/api/holdings").json()
    assert [(x["shares"], x["cost"], x["note"]) for x in h] == [(1000, 50.0, None), (1000, 90.0, "第二筆")]


def test_undo_sell_all_does_not_rewrite_another_lots_entries(c):
    """另一筆有明細、均價剛好一樣：不能把股數加進它的開帳，均價會跑掉。"""
    a = add(c, bought_on=None, cost=90)
    entry(c, a, kind="buy", date="2026-02-02", shares=1000, price=10)
    b = add(c, bought_on=None, cost=50)
    assert rows(c) == [(2000, 50.0), (1000, 50.0)]
    undo(c, sell(c, b, 1000))
    assert rows(c) == [(2000, 50.0), (1000, 50.0)]


def test_undo_chain_after_cost_change_ends_in_one_row(c):
    """賣一部分、改均價、再全部賣掉，照新到舊刪：回到同一列。"""
    hid = add(c)
    a = sell(c, hid, 400)
    ok(c.put(f"/api/holdings/{hid}/match", json={"shares": 600, "cost": 31}))
    b = sell(c, hid, 600)
    undo(c, b)
    undo(c, a)
    assert rows(c) == [(1000, 31.0)]


def test_old_trades_without_saved_entries_work_as_before(c, eng):
    """這個功能之前的賣出紀錄沒有存明細：照舊放回一列。"""
    with eng.begin() as conn:
        conn.execute(db.trades.insert().values(stock_id="9991", shares=300, cost=20.0, price=25.0, bought_on="2026-01-02",
                                               sold_on="2026-02-02", stop=18.0, note="舊", created_at=datetime.now(timezone.utc)))
        assert conn.execute(select(db.trades)).mappings().first().get("snapshot") is None
    assert undo(c, c.get("/api/trades").json()[0]["id"])["restored"] == 300
    h = c.get("/api/holdings").json()[0]
    assert (h["shares"], h["cost"], h["stop"], h["note"], h["bought_on"]) == (300, 20.0, 18.0, "舊", "2026-01-02")
