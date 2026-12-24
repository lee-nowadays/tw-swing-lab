"""12/24 走查：策略回測頁的個股圖要還原分割（00631L 以前看起來從 500 跌到 22）。"""
from datetime import date, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from twswing.web import api, db


@pytest.fixture()
def client(tmp_path, monkeypatch):
    eng = db.get_engine(f"sqlite:///{tmp_path / 'c.sqlite'}")
    db.metadata.create_all(eng)
    days = [(date.today() - timedelta(days=100 - i)).isoformat() for i in range(100)]
    rows, acts = [], []
    for sid, before in (("00631L", 440.0), ("2330", 20.0), ("1101", 20.0)):
        for i, d in enumerate(days):
            c = (before if i < 50 else 20.0) + (i % 5) * 0.1
            rows.append({"stock_id": sid, "date": d, "open": c, "high": c + 0.5, "low": c - 0.5, "close": c,
                         "volume": 1000, "turnover": 20000})
    acts = [{"stock_id": "00631L", "date": days[50], "kind": "split", "before_price": 440.0, "after_price": 20.0},
            {"stock_id": "2330", "date": days[50], "kind": "dividend", "before_price": 20.0, "after_price": 19.0}]
    with eng.begin() as conn:
        conn.execute(db.prices.insert(), rows)
        conn.execute(db.corporate_actions.insert(), acts)
        conn.execute(db.picks.insert(), [{"stock_id": "00631L", "date": days[40], "kind": "etf", "pattern": "etf",
                                          "rank": 0, "close": 440.0}])
    monkeypatch.setattr(api, "engine", lambda: eng)
    monkeypatch.delenv("API_KEY", raising=False)
    return TestClient(api.app), days


def test_chart_adjusts_split(client):
    c, days = client
    got = c.get("/api/chart/00631l").json()  # 小寫也能開
    b = pd.DataFrame(got["bars"])
    assert len(b) == 100 and got["stock_id"] == "00631L"
    assert b[["open", "high", "low", "close"]].max().max() < 22  # 沒有 440
    assert b["ma20"].dropna().between(19, 21).all() and b["ma60"].dropna().between(19, 21).all()
    assert b["close"].iloc[-1] == 20.4  # 最新價格就是現在的價格
    assert not [k for k in b.columns if k.startswith("adj_")]
    # 圖上的「規則」只標日期，還原之後那一天還在
    assert [(s["date"], s["status"]) for s in got["signals"]] == [(days[40], "rule")]


def test_chart_without_split_unchanged(client):
    c, _ = client
    a = c.get("/api/chart/2330").json()["bars"]  # 有除息、沒分割：價格是當天看得到的那個
    b = c.get("/api/chart/1101").json()["bars"]
    assert a == b
    close = pd.Series([20.0 + (i % 5) * 0.1 for i in range(100)])
    assert [x["close"] for x in a] == close.tolist()
    assert a[-1]["ma20"] == pytest.approx(close.rolling(20).mean().iloc[-1])
