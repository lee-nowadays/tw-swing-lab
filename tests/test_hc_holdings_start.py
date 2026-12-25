"""網站剛啟動、第一次連資料庫就失敗：之後要能自己好。"""
import pytest
from fastapi.testclient import TestClient

from hc_holdings_helper import fresh_url
from twswing.web import api, db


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


def test_first_connection_failure_does_not_stick(url, monkeypatch):
    real, calls = db.init_db, []

    def flaky(e):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("連不上")
        real(e)

    monkeypatch.setattr(db, "init_db", flaky)
    c = TestClient(api.app, raise_server_exceptions=False)
    assert [c.get("/api/trades").status_code for _ in range(3)] == [500, 200, 200]
    assert len(calls) == 2  # 成功之後不再重做
