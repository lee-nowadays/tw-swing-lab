"""持倉第二輪：剛好賣一半的補記、兩筆記錯的賣出、一模一樣的兩列、升級當下的資料庫。只用虛構的持股。"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect as real_inspect
from sqlalchemy.dialects import postgresql

from hc_holdings_helper import PG, fresh_url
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


def ago(n):
    return (datetime.now(api.TAIPEI).date() - timedelta(days=n)).isoformat()


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def add(c, **b):
    return ok(c.post("/api/holdings", json={"stock_id": "9991", "shares": 1000, "cost": 100, "bought_on": ago(300), **b}))["id"]


def sell(c, hid, n, day):
    return ok(c.post(f"/api/holdings/{hid}/sell", json={"shares": n, "price": 150, "sold_on": day}))


def matched(c, n, **b):
    """有明細、今天剛對過帳（改成 n 股）的一檔。"""
    hid = add(c, **b)
    ok(c.post(f"/api/holdings/{hid}/entries", json={"kind": "cash_dividend", "date": ago(50), "amount": 10}))
    ok(c.put(f"/api/holdings/{hid}/match", json={"shares": n, "cost": 100}))
    return hid


def shares(c):
    return [h["shares"] for h in c.get("/api/holdings").json()]


# ---------- 對帳之後才補記對帳之前的賣出，賣的剛好等於剩下的 ----------

def test_back_dated_sale_equal_to_the_matched_number_keeps_the_rest(c):
    hid = matched(c, 500)
    r = sell(c, hid, 500, ago(3))
    assert r["left"] == 500 and shares(c) == [500]
    assert ok(c.get(f"/api/holdings/{hid}/entries"))["summary"]["shares"] == 500
    t = c.get("/api/trades").json()[0]
    assert ok(c.delete(f"/api/trades/{t['id']}"))["restored"] == 0
    assert shares(c) == [500]


@pytest.mark.parametrize("day", [0, -1])
def test_real_sell_all_still_removes_the_holding(c, day):
    """對帳當天或之後全部賣掉：照舊移出，刪掉紀錄也照舊整筆放回。"""
    hid = matched(c, 500, note="長期")
    assert sell(c, hid, 500, ago(day))["left"] == 0 and shares(c) == []
    assert ok(c.delete(f"/api/trades/{c.get('/api/trades').json()[0]['id']}"))["restored"] == 500
    h = c.get("/api/holdings").json()[0]
    assert (h["shares"], h["note"]) == (500, "長期")


# ---------- 以前留下的兩筆記錯的賣出 ----------

@pytest.mark.parametrize("order", [1, -1])
def test_two_impossible_old_sales_can_both_be_deleted(c, eng, order):
    hid = add(c, shares=100)
    ok(c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": ago(0), "shares": 1000, "price": 200, "fee": 0}))
    now = datetime.now(timezone.utc)
    with eng.begin() as conn:
        for d in (9, 8):  # 那天只有 100 股，各賣了 300：舊版沒有擋
            tid = conn.execute(db.trades.insert().values(stock_id="9991", shares=300, cost=190, price=1, bought_on=ago(300),
                                                         sold_on=ago(d), created_at=now)).inserted_primary_key[0]
            conn.execute(db.holding_entries.insert().values(holding_id=hid, kind="sell", date=ago(d), shares=300, price=1,
                                                            trade_id=tid, created_at=now))
        conn.execute(db.holdings.update().values(shares=500))
    first, second = [t["id"] for t in c.get("/api/trades").json()][::order]
    assert ok(c.delete(f"/api/trades/{first}"))["restored"] == 300 and shares(c) == [800]
    assert ok(c.delete(f"/api/trades/{second}"))["restored"] == 300 and shares(c) == [1100]
    assert ok(c.get(f"/api/holdings/{hid}/entries"))["summary"]["shares"] == 1100
    assert sell(c, hid, 100, ago(0))["left"] == 1000


# ---------- 同一檔、同一天、同價的兩列 ----------

@pytest.mark.parametrize("a, b", [({"note": "甲"}, {"note": "乙"}), ({"stop": 80}, {"stop": 60})])
def test_undo_does_not_join_a_lot_with_another_note_or_stop(c, a, b):
    add(c, **a)
    hid = add(c, **b)
    before = [(h["shares"], h["note"], h["stop"]) for h in c.get("/api/holdings").json()]
    sell(c, hid, 1000, ago(0))
    ok(c.delete(f"/api/trades/{c.get('/api/trades').json()[0]['id']}"))
    assert [(h["shares"], h["note"], h["stop"]) for h in c.get("/api/holdings").json()] == before


# ---------- 剛上新版 ----------

def test_backup_works_before_anyone_opened_the_new_site(eng, c):
    add(c)
    with eng.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE trades DROP COLUMN snapshot")  # 改版前的樣子
    out = backup.export(eng)["tables"]
    assert [h["shares"] for h in out["holdings"]] == [1000] and out["trades"] == []


def old_look(monkeypatch):
    """檢查欄位的時候還沒有，要加的時候另一邊已經加好了。"""
    def look(e):
        i = real_inspect(e)
        return NS(get_table_names=i.get_table_names,
                  get_columns=lambda t: [x for x in i.get_columns(t) if (t, x["name"]) != ("trades", "snapshot")])
    monkeypatch.setattr(db, "inspect", look)


@pytest.mark.skipif(not PG, reason="要有測試用的 Postgres（TEST_PG_URL）")
def test_two_programs_adding_the_column_together(eng, monkeypatch):
    old_look(monkeypatch)
    db.add_missing_columns(eng)


def test_postgres_adds_columns_only_if_missing(monkeypatch):
    sql = []

    @contextmanager
    def begin():
        yield NS(exec_driver_sql=sql.append)
    monkeypatch.setattr(db, "inspect", lambda e: NS(get_table_names=lambda: ["trades"], get_columns=lambda t: []))
    db.add_missing_columns(NS(dialect=postgresql.dialect(), begin=begin))
    assert 'ALTER TABLE "trades" ADD COLUMN IF NOT EXISTS "snapshot" JSON' in sql


def test_hanging_connection_gives_up(monkeypatch):
    """第一次連線沒有回應：10 秒就放棄，不會讓整個網站一直等下去。"""
    psycopg = pytest.importorskip("psycopg")
    got = {}

    def connect(*a, **k):
        got.update(k)
        raise psycopg.OperationalError("連不上")
    monkeypatch.setattr(psycopg, "connect", connect)
    with pytest.raises(Exception, match="連不上"):
        db.get_engine("postgresql://u@db.example.com/x").connect()
    assert got["connect_timeout"] == 10
