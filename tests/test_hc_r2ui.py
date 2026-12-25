"""持倉清單要說得出「這個均價不是全部股數的均價」（有轉入沒填均價）；數字本身照舊。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from twswing.web import api, db


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 't.sqlite'}")
    monkeypatch.delenv("API_KEY", raising=False)
    api._engine = None
    db.init_db(db.get_engine())
    yield TestClient(api.app)
    api._engine = None


def rows(c):
    return {h["stock_id"]: h for h in c.get("/api/holdings").json()}


def test_list_says_when_average_misses_a_transfer(client):
    ids = {s: client.post("/api/holdings", json={"stock_id": s, "shares": 1000, "cost": k, "bought_on": "2026-10-01"}).json()["id"]
           for s, k in (("1101", 40), ("1102", 50), ("1103", None))}
    assert [rows(client)[s]["cost_known"] for s in ids] == [True, True, False]
    move = {"kind": "transfer_in", "date": "2026-11-02", "shares": 500}
    assert client.post(f"/api/holdings/{ids['1101']}/entries", json=move).status_code == 200
    assert client.post(f"/api/holdings/{ids['1102']}/entries", json={**move, "price": 56}).status_code == 200
    r = rows(client)
    assert (r["1101"]["shares"], r["1101"]["cost"], r["1101"]["cost_known"]) == (1500, 40, False)
    assert (r["1102"]["shares"], r["1102"]["cost"], r["1102"]["cost_known"]) == (1500, 52, True)
    # 填了券商的均價就好了
    client.put(f"/api/holdings/{ids['1101']}/match", json={"shares": 1500, "cost": 43})
    r = rows(client)["1101"]
    assert (r["cost"], r["cost_known"]) == (43, True)
