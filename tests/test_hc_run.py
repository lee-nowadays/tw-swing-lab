"""每日更新的流程：寫到一半、臨時休市、重算舊日子、推播補送、保險流程。行情和規則狀態都是假的，不連網。"""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import select

from twswing.analysis.panel import MARKET_ID
from twswing.web import api, daily, db, guard, push
from twswing.web.sources import DayData
from twswing.web.trading_calendar import next_tw_day

TP = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[1]
SUB = {"endpoint": "https://push.example.com/abc", "keys": {"p256dh": "k", "auth": "a"}}


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=TP)


class Site:
    """假的一條龍：closed＝交易所那天沒有行情；state[day]＝(燈號, ETF 規則)，沒寫的沿用前一天。"""

    def __init__(self, engine, monkeypatch):
        self.e, self.closed, self.down, self.missing, self.state = engine, set(), set(), {}, {}
        self.calls, self.sent, self.codes, self.computed, self.dashboards = [], [], [], [], []
        monkeypatch.setattr(daily, "compute_and_store", self.compute)
        monkeypatch.setattr(daily, "publish_backtest", lambda e: None)
        monkeypatch.setattr(daily, "update_holidays", lambda *a, **k: None)  # 不連網
        monkeypatch.setattr(push, "_send_one", self.send)
        monkeypatch.setattr(push, "RETRY_WAIT", 0, raising=False)
        db.init_db(engine)
        db.set_kv(engine, "tw_holidays", {"days": [], "fetched": "2026-12-18"})

    def fetch(self, eng, day, source="auto", prev=None):
        self.calls.append((day, prev))
        if day in self.down:
            raise RuntimeError("交易所連不上")
        if day in self.closed:
            return DayData(day, pd.DataFrame(), source="exchange")
        ids = [MARKET_ID, "0050", "00631L", "1101"]
        p = pd.DataFrame([{"stock_id": s, "date": day, "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0,
                           "volume": 1, "turnover": 1} for s in ids])
        inst = pd.DataFrame([{"stock_id": "1101", "date": day, "foreign_net": 1, "trust_net": 0, "dealer_net": 0}])
        return DayData(day, p, institutional=inst, source="exchange", missing=self.missing.get(day, []))

    def compute(self, eng, day, step_accounts=True, errors=None, refetch_since=None):
        past = [d for d in sorted(self.state) if d <= day]
        light, target = self.state[past[-1]] if past else ("green", "00631L")
        row = {"date": day, "light": light, "score": 50.0, "exposure": 1.0, "stock_exposure": 1.0, "etf_on": True,
               "detail": {"etf_target": target}}
        db.upsert(eng, db.market_daily, [row])
        self.computed.append((day, step_accounts))
        return row

    def send(self, sub, payload, v):
        code = self.codes.pop(0) if self.codes else 201
        if code == 201:
            self.sent.append(payload["body"])
        return code

    def run(self, when, day=None, **kw):
        """回傳 (exit code, 這次推了什麼)。"""
        n = len(self.sent)
        rc = daily.run(day, engine=self.e, fetch=self.fetch, side_jobs=False, now=at(when), **kw)
        return rc, self.sent[n:]

    def kv(self, key):
        return db.get_kv(self.e, key)


@pytest.fixture()
def site(tmp_path, monkeypatch):
    s = Site(db.get_engine(f"sqlite:///{tmp_path / 'w.sqlite'}"), monkeypatch)
    s.run("2026-12-16T19:00:00")
    s.run("2026-12-17T19:00:00")
    push.subscribe(s.e, SUB)
    s.calls.clear()
    return s


def client(site, monkeypatch, now=None):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(api, "_engine", site.e)
    monkeypatch.setenv("API_KEY", "secret")
    if now:
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return at(now).astimezone(tz)
        monkeypatch.setattr(api, "datetime", Clock)
    c = TestClient(api.app)
    return lambda path: c.get(path, headers={"X-Api-Key": "secret"}).json()


# ---------- 寫到一半 ----------

def test_half_written_day_is_fetched_again(site, monkeypatch):
    real = daily.store_day

    def dies(eng, data):
        db.upsert(eng, db.prices, data.prices)
        raise ConnectionError("連線斷了")
    monkeypatch.setattr(daily, "store_day", dies)
    with pytest.raises(ConnectionError):
        site.run("2026-12-18T19:00:00")
    monkeypatch.setattr(daily, "store_day", real)
    assert daily.get_incomplete(site.e) == {"2026-12-18": ["寫到一半"]}
    site.calls.clear()
    assert site.run("2026-12-21T19:00:00")[0] == 0
    assert [d for d, _ in site.calls] == ["2026-12-18", "2026-12-21"]
    inst = db.read_df(site.e, select(db.institutional.c.date))["date"]
    assert "2026-12-18" in set(inst) and daily.get_incomplete(site.e) == {}
    assert site.kv("last_run")["complete"] is True
