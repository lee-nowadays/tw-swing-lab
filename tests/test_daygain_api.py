"""GET /api/holdings 的 day、day_pnl、day_base：從資料庫讀對、走真的登記和賣出。代號、股數、價格都是編的。"""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from twswing.web import api, db

PREV, DAY = "2026-07-01", "2026-07-02"
OLD = datetime(2026, 1, 5, tzinfo=timezone.utc)


@pytest.fixture()
def site(tmp_path, monkeypatch):
    e = db.get_engine(f"sqlite:///{tmp_path / 'd.sqlite'}")
    db.init_db(e)
    monkeypatch.setattr(api, "_engine", e)
    monkeypatch.delenv("API_KEY", raising=False)
    bars(e, "TAIEX", {PREV: 20000.0, DAY: 20100.0})
    yield e, TestClient(api.app)
    e.dispose()


def bars(e, sid, days):
    db.upsert(e, db.prices, [dict(stock_id=sid, date=d, open=p, high=p, low=p, close=p, volume=1000, turnover=1) for d, p in days.items()])


def act(e, sid, kind, before, after):
    db.upsert(e, db.corporate_actions, [dict(stock_id=sid, date=DAY, kind=kind, before_price=before, after_price=after)])


def hold(e, sid, shares=1000, cost=90.0, bought_on="2026-01-05", at=OLD):
    with e.begin() as conn:
        return conn.execute(db.holdings.insert().values(stock_id=sid, shares=shares, cost=cost, bought_on=bought_on, created_at=at)).inserted_primary_key[0]


def days(c):
    return {h["id"]: (h["day"], h["day_pnl"], h["day_base"]) for h in c.get("/api/holdings").json()}


def test_taiwan_rows(site):
    e, c = site
    for sid, px in (("9991", 103.0), ("9992", 97.0), ("9993", None), ("9994", 51.0)):
        bars(e, sid, {PREV: 200.0 if sid == "9994" else 100.0, **({DAY: px} if px else {})})
    act(e, "9992", "dividend", 100.0, 96.0)
    act(e, "9994", "split", 200.0, 50.0)
    plain, paid, idle, cut, new, none = hold(e, "9991"), hold(e, "9992"), hold(e, "9993"), hold(e, "9994"), hold(e, "9991", cost=101.0, bought_on=DAY), hold(e, "9999")
    got = days(c)
    assert got[plain] == (DAY, 3000, 100000) and got[paid] == (DAY, 1000, 96000) and got[new] == (DAY, 2000, 101000)
    assert got[idle] == (DAY, 0, 100000)  # 那天沒成交：賺賠是 0，寫的是那天，不是它上次成交那天
    assert got[none] == (None, None, None)  # 沒有價格
    row = next(h for h in c.get("/api/holdings").json() if h["id"] == cut)
    assert row["split"] and (row["day_pnl"], row["day_base"]) == (None, None)
    assert c.post(f"/api/holdings/{cut}/entries", json={"kind": "split", "date": DAY, "shares": 3000}).status_code == 200
    assert days(c)[cut] == (DAY, 4000, 200000)  # 登記了就有
    db.set_kv(e, "incomplete_days", {"days": {DAY: ["上櫃行情沒抓到"]}})
    got = days(c)
    assert got[idle] == (PREV, None, None) and got[plain] == (DAY, None, None)  # 行情、除權息沒收齊：不猜
    assert got[new] == (DAY, 2000, 101000)  # 那天才買的用不到前一天的價格
    db.set_kv(e, "incomplete_days", {"days": {DAY: ["上櫃法人沒抓到"]}})
    got = days(c)
    assert got[idle] == (DAY, 0, 100000) and got[plain] == (DAY, 3000, 100000)  # 只少法人：照算


def test_sold_part_that_day(site):
    e, c = site
    bars(e, "9991", {PREV: 100.0, DAY: 103.0})
    hid = hold(e, "9991")
    assert c.post(f"/api/holdings/{hid}/sell", json={"shares": 400, "price": 101, "sold_on": DAY}).status_code == 200
    assert days(c)[hid] == (DAY, 600 * 3 + 400, 100000)
    assert c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": DAY, "shares": 100, "price": 102}).status_code == 200
    assert days(c)[hid] == (DAY, 600 * 3 + 400 + 100, 100000 + 10200)


def test_matching_the_broker_hides_it_for_that_day_only(site):
    """沒有明細的直接改股數：改的那天不知道，資料到了隔天就照新的股數算。"""
    e, c = site
    today = datetime.now(api.TAIPEI).date()
    d = [(today - timedelta(days=n)).isoformat() for n in (1, 0, -1)]
    for sid in ("TAIEX", "9991"):
        bars(e, sid, {d[0]: 100.0, d[1]: 103.0})
    hid = hold(e, "9991")
    assert days(c)[hid] == (d[1], 3000, 100000)
    assert c.put(f"/api/holdings/{hid}/match", json={"shares": 1200, "cost": 91}).status_code == 200
    assert days(c)[hid] == (d[1], None, None)
    for sid in ("TAIEX", "9991"):
        bars(e, sid, {d[2]: 104.0})
    assert days(c)[hid] == (d[2], 1200, 123600)


def test_us_rows(site):
    e, c = site
    px = lambda sid, d, close, adj: dict(stock_id=sid, date=d, open=close, high=close, low=close, close=close, adj_close=adj, volume=1)  # noqa: E731
    db.upsert(e, db.us_prices, [px("SPY", PREV, 600.0, 600.0), px("SPY", DAY, 601.0, 601.0), px("AAAA", PREV, 50.0, 49.0), px("AAAA", DAY, 49.5, 49.5),
                                px("BBBB", PREV, 20.0, 20.0)])
    a, b = hold(e, "AAAA", shares=10), hold(e, "BBBB", shares=10)
    got = days(c)
    assert got[a] == (DAY, 5.0, 490.0)  # 配息 1 元那天：收盤少 0.5，其實賺 0.5
    assert got[b] == (PREV, None, None)  # 這天沒抓到


def test_same_number_of_queries_for_many_rows(site):
    """一次查完：持倉變多，查資料庫的次數不變。"""
    e, c = site
    seen = []
    event.listen(e, "before_cursor_execute", lambda *a: seen.append(a[2]))

    def count():
        seen.clear()
        assert c.get("/api/holdings").status_code == 200
        return len(seen)
    for k in range(30):
        bars(e, f"80{k:02d}", {PREV: 100.0, DAY: 103.0})
    hold(e, "8000")
    first = count()
    for k in range(1, 30):
        hold(e, f"80{k:02d}")
    assert count() == first
