"""資料庫升級、還原備份。只用虛構的持股。"""
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select

from hc_holdings_helper import PG, fresh_url, raw_engine
from twswing.web import api, backup, db

T0 = datetime(2026, 12, 1, 3, 4, 5, tzinfo=timezone.utc)
USER = (db.holdings, db.holding_entries, db.trades)


@pytest.fixture()
def url(tmp_path, monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(api, "_engine", None)
    with fresh_url(tmp_path) as u:
        monkeypatch.setenv("DATABASE_URL", u)
        yield u
        if api._engine is not None:
            api._engine.dispose()


def data(**over):
    """一份備份檔：兩檔持倉、一份明細、兩筆賣出。"""
    at = T0.isoformat()
    entry = {"holding_id": 7, "fee": None, "amount": None, "trade_id": None, "note": None, "created_at": at}
    trade = {"stock_id": "9991", "cost": 100.0, "price": 120.0, "bought_on": None, "fees": 10.0, "pnl": 1.5, "note": None, "stop": None, "created_at": at}
    out = {"exported_at": at, "tables": {
        "holdings": [
            {"id": 7, "stock_id": "9991", "shares": 1500, "cost": 101.2345, "bought_on": "2026-01-05", "stop": 90.0, "note": "甲", "created_at": at},
            {"id": 9, "stock_id": "9992", "shares": 33, "cost": None, "bought_on": None, "stop": None, "note": None, "created_at": at}],
        "holding_entries": [
            {**entry, "id": 3, "kind": "open", "date": "2026-01-05", "shares": 2000, "price": 101.2345},
            {**entry, "id": 4, "kind": "sell", "date": "2026-02-05", "shares": 500, "price": 120.0, "trade_id": 5},
            {**entry, "id": 8, "kind": "cash_dividend", "date": "2026-07-05", "shares": None, "price": None, "amount": 321.0}],
        "trades": [{**trade, "id": 5, "shares": 500, "sold_on": "2026-02-05"}, {**trade, "id": 6, "shares": 100, "sold_on": "2026-03-05"}]},
        "kv": {"settings": {"fee_discount": 0.28}, "push": ["x"]}}
    out["tables"].update(over)
    return out


def counts(eng):
    with eng.connect() as conn:
        return [conn.execute(select(func.count()).select_from(t)).scalar() for t in USER]


def run_restore(tmp_path, d):
    f = tmp_path / "user-data.json"
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return backup.main(["restore", str(f), "--yes"])


# ---------- 升級：舊資料一個字都不變 ----------

def test_adding_the_new_column_keeps_every_old_row(url):
    eng = db.get_engine(url)
    db.init_db(eng)
    rows = data()["tables"]
    with eng.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE trades DROP COLUMN snapshot")  # 改版前的樣子
        conn.execute(db.holdings.insert(), [{**r, "created_at": T0} for r in rows["holdings"]])
        conn.execute(db.holding_entries.insert(), [{**r, "created_at": T0} for r in rows["holding_entries"]])
        conn.execute(db.trades.insert(), [{**r, "created_at": T0} for r in rows["trades"]])
    raw = raw_engine(url)

    def dump():
        with raw.connect() as conn:
            return {t: [dict(r) for r in conn.exec_driver_sql(f"SELECT * FROM {t} ORDER BY id").mappings()]
                    for t in ("holdings", "holding_entries", "trades")}

    before = dump()
    assert "snapshot" not in before["trades"][0]
    db.init_db(eng)
    db.init_db(eng)  # 重做一次也一樣
    after = dump()
    assert all(r.pop("snapshot") is None for r in after["trades"])
    assert after == before
    c = TestClient(api.app)
    assert [(h["shares"], h["cost"]) for h in c.get("/api/holdings").json()] == [(1500, 101.2345), (33, None)]
    assert [(t["shares"], t["pnl"]) for t in c.get("/api/trades").json()] == [(100, 1.5), (500, 1.5)]
    raw.dispose()
    eng.dispose()


# ---------- 還原 ----------

@pytest.mark.parametrize("opened", [False, True], ids=["還沒建表", "網站開過一次"])
def test_restore_into_brand_new_database_then_use_it(url, tmp_path, opened):
    if opened:
        db.init_db(db.get_engine(url))
    assert run_restore(tmp_path, data()) == 0
    eng = db.get_engine(url)
    assert counts(eng) == [2, 3, 2]
    assert db.get_kv(eng, "settings") == {"fee_discount": 0.28}
    got = backup.export(eng)["tables"]
    for name, rows in data()["tables"].items():  # 原本的編號、數字都一樣
        assert [{k: v for k, v in r.items() if k != "created_at"} for r in rows] == \
            [{k: v for k, v in r.items() if k not in ("created_at", "snapshot")} for r in got[name]]
    # 還原完馬上能用：新增持倉、明細、賣出都拿到新的編號
    c = TestClient(api.app)
    hid = c.post("/api/holdings", json={"stock_id": "9993", "shares": 10, "cost": 5}).json()["id"]
    assert hid == 10
    e = c.post("/api/holdings/7/entries", json={"kind": "buy", "date": "2026-08-01", "shares": 100, "price": 90}).json()["entries"]
    assert e[-1]["id"] == 9
    assert c.post(f"/api/holdings/{hid}/sell", json={"shares": 4, "price": 6}).status_code == 200
    assert c.get("/api/trades").json()[0]["id"] == 7
    eng.dispose()


@pytest.mark.parametrize("opened", [False, True], ids=["還沒建表", "網站開過一次"])
def test_failed_restore_leaves_nothing_and_can_be_retried(url, tmp_path, opened):
    if opened:
        db.init_db(db.get_engine(url))
    bad = data()
    bad["tables"]["trades"][1]["stock_id"] = None
    with pytest.raises(Exception):
        run_restore(tmp_path, bad)
    eng = db.get_engine(url)
    assert inspect(eng).has_table("holdings") and counts(eng) == [0, 0, 0]
    assert db.get_kv(eng, "settings") is None
    assert run_restore(tmp_path, data()) == 0
    assert counts(eng) == [2, 3, 2]
    eng.dispose()


def test_restore_failing_on_settings_leaves_no_holdings(url, tmp_path):
    bad = data()
    bad["kv"][None] = 1  # 鍵不能是空的
    eng = db.get_engine(url)
    with pytest.raises(Exception):
        backup.restore(eng, bad)
    assert counts(eng) == [0, 0, 0]
    eng.dispose()


@pytest.mark.parametrize("keep", ["holdings", "holding_entries", "trades"])
def test_restore_refuses_any_existing_data(url, tmp_path, keep):
    """三張表只要有一張有資料就不還原，現有的一個字都不動。"""
    eng = db.get_engine(url)
    db.init_db(eng)
    row = {**data()["tables"][keep][0], "created_at": T0}
    with eng.begin() as conn:
        conn.execute(getattr(db, keep).insert().values(**row))
    db.set_kv(eng, "settings", {"fee_discount": 0.6})
    before = backup.export(eng)
    with pytest.raises(RuntimeError, match="不還原"):
        run_restore(tmp_path, data())
    after = backup.export(eng)
    assert (after["tables"], after["kv"]) == (before["tables"], before["kv"])
    eng.dispose()


def test_restore_keeps_settings_already_there(url, tmp_path):
    eng = db.get_engine(url)
    db.init_db(eng)
    db.set_kv(eng, "settings", {"fee_discount": 0.6})
    run_restore(tmp_path, data())
    assert db.get_kv(eng, "settings") == {"fee_discount": 0.6} and db.get_kv(eng, "push") == ["x"]
    eng.dispose()


def test_sequence_sql_text():
    """Postgres：照原編號寫回之後，下一個編號要接在最大的後面。"""
    assert backup.sequence_sql("trades") == "SELECT setval(pg_get_serial_sequence('trades', 'id'), (SELECT max(id) FROM trades))"


@pytest.mark.skipif(not PG, reason="要有測試用的 Postgres（TEST_PG_URL）")
def test_postgres_restore_with_empty_tables(url, tmp_path):
    """只有持倉、沒有明細和賣出：空的表編號從 1 開始。"""
    run_restore(tmp_path, data(holding_entries=[], trades=[]))
    c = TestClient(api.app)
    assert c.post("/api/holdings/9/sell", json={"shares": 3, "price": 6}).status_code == 200
    assert c.get("/api/trades").json()[0]["id"] == 1
    assert c.post("/api/holdings", json={"stock_id": "9993", "shares": 10}).json()["id"] == 10
