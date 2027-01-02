"""12/25 走查後的修正：持倉（後端）。只用虛構的持股。"""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from twswing.web import api, db

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.fixture()
def eng(tmp_path, monkeypatch):
    e = db.get_engine(f"sqlite:///{tmp_path / 'a.sqlite'}")
    db.init_db(e)
    monkeypatch.setattr(api, "_engine", e)
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    return e


@pytest.fixture()
def c(eng):
    return TestClient(api.app)


def rows(c, sid="0056"):
    return [(h["shares"], None if h["cost"] is None else round(h["cost"], 4)) for h in c.get("/api/holdings").json() if h["stock_id"] == sid]


def add(c, **b):
    return c.post("/api/holdings", json={"stock_id": "0056", "shares": 3000, "cost": 36.5, "bought_on": "2025-12-16", **b}).json()["id"]


def sell(c, hid, n=1000):
    assert c.post(f"/api/holdings/{hid}/sell", json={"shares": n, "price": 35.4, "sold_on": "2026-12-16"}).status_code == 200
    return c.get("/api/trades").json()[0]["id"]


def undo(c, tid):
    r = c.delete(f"/api/trades/{tid}")
    assert r.status_code == 200, r.text
    return r.json()


def entry(c, hid, **b):
    b = {"fee": 0, **b} if b["kind"] == "buy" else b  # 這裡測的不是手續費：買進不估手續費，均價才好算
    r = c.post(f"/api/holdings/{hid}/entries", json=b)
    assert r.status_code == 200, r.text
    return r.json()


# ---------- 刪賣出紀錄：放回原本那一列 ----------

def test_undo_sale_after_buying_more_goes_back_to_same_row(c):
    """holder 高-3：賣完再加買（這時才有明細），刪掉賣出紀錄，不能變成兩列。"""
    hid = add(c)
    tid = sell(c, hid)
    entry(c, hid, kind="buy", date="2026-12-16", shares=100, price=35)
    assert undo(c, tid)["restored"] == 1000
    assert rows(c) == [(3100, round((3000 * 36.5 + 100 * 35) / 3100, 4))]
    e = c.get(f"/api/holdings/{hid}/entries").json()
    assert [(x["kind"], x["shares"]) for x in e["entries"]] == [("open", 3000), ("buy", 100)]
    # 明細和股數對得起來：再記一筆不會跳回舊的股數
    entry(c, hid, kind="stock_dividend", date="2026-12-17", shares=10)
    assert rows(c)[0][0] == 3110


def test_undo_sale_after_cost_changed(c):
    hid = add(c)
    tid = sell(c, hid)
    c.put(f"/api/holdings/{hid}/match", json={"shares": 2000, "cost": 36.2})
    assert undo(c, tid)["restored"] == 1000
    assert rows(c) == [(3000, 36.2)]


def test_undo_sale_with_entries_uses_trade_id(c):
    hid = add(c)
    entry(c, hid, kind="buy", date="2026-12-10", shares=1000, price=35.5)
    tid = sell(c, hid)
    entry(c, hid, kind="cost_adjust", date="2026-12-17", price=36)
    other = add(c, cost=36.25)  # 同一天買、均價剛好等於賣出那時的平均：也不能放錯列
    assert undo(c, tid)["restored"] == 1000
    assert rows(c) == [(4000, 36.0), (3000, 36.25)]
    kinds = [x["kind"] for x in c.get(f"/api/holdings/{hid}/entries").json()["entries"]]
    assert kinds == ["open", "buy", "cost_adjust"]
    assert c.get(f"/api/holdings/{other}/entries").json()["entries"] == []


def test_undo_sale_after_reconciling_shares_keeps_broker_number(c):
    """賣出後又照券商對過股數：以對帳為準，不多加；回傳 restored=0，畫面才不會說放回去了。"""
    hid = add(c)
    entry(c, hid, kind="buy", date="2026-12-10", shares=1000, price=35.5)
    tid = sell(c, hid)
    c.put(f"/api/holdings/{hid}/match", json={"shares": 5000, "cost": 36})
    assert undo(c, tid)["restored"] == 0
    assert rows(c) == [(5000, 36.0)]


def test_undo_sale_never_merges_different_purchases(c, eng):
    # 買進日不同：另外一列
    hid = add(c)
    tid = sell(c, hid, 3000)
    add(c, bought_on="2026-01-05", shares=500, cost=30)
    undo(c, tid)
    assert rows(c) == [(500, 30.0), (3000, 36.5)]
    # 都沒填買進日、均價不同，而且是賣出之後才登記的：不是同一筆，也不能併
    a = add(c, stock_id="00878", bought_on=None, shares=1000, cost=20)
    tid = sell(c, a, 1000)
    add(c, stock_id="00878", bought_on=None, shares=200, cost=25)
    undo(c, tid)
    assert rows(c, "00878") == [(200, 25.0), (1000, 20.0)]
    # 同一天買的兩列、均價都改過：分不出是哪一列，另外放一列
    ids = [add(c, stock_id="0052", shares=100, cost=x) for x in (50, 60)]
    tid = sell(c, ids[0], 40)
    for i, cost in zip(ids, (51, 61)):
        c.put(f"/api/holdings/{i}/match", json={"shares": 60 if i == ids[0] else 100, "cost": cost})
    undo(c, tid)
    assert rows(c, "0052") == [(60, 51.0), (100, 61.0), (40, 50.0)]


def test_undo_sale_untouched_and_sold_out_work_as_before(c):
    hid = add(c, stop=30)
    undo(c, sell(c, hid))
    assert rows(c) == [(3000, 36.5)]
    undo(c, sell(c, hid, 3000))
    h = c.get("/api/holdings").json()
    assert [(x["shares"], x["cost"], x["bought_on"], x["stop"]) for x in h] == [(3000, 36.5, "2025-12-16", 30.0)]
    assert c.get("/api/trades").json() == []


# ---------- 代號 ----------

def test_is_us_only_ascii_letters():
    assert db.is_us("QQQ") and db.is_us("BRK-B") and db.is_us("qqq")
    for s in ("台積電", "２３３０", "ＱＱＱ", "00631L", "2330", ""):
        assert not db.is_us(s), s


def test_codes_are_upper_case_and_search_ignores_case(c, eng):
    db.upsert(eng, db.stocks, [{"stock_id": "00631L", "name": "元大台灣50正2"}, {"stock_id": "00646", "name": "元大S&P500"},
                               {"stock_id": "2330", "name": "台積電"}])
    c.post("/api/holdings", json={"stock_id": " 00631l ", "shares": 10})
    h = c.get("/api/holdings").json()[0]
    assert (h["stock_id"], h["name"], h["market"]) == ("00631L", "元大台灣50正2", "tw")
    ids = lambda q: [x["stock_id"] for x in c.get("/api/stocks", params={"q": q}).json()]  # noqa: E731
    assert ids("00631l") == ["00631L"] and ids("s&p") == ["00646"] and ids("台積電") == ["2330"]
    assert ids("NVDA") == [] and ids("00999A") == []  # 沒收錄的回空的，前端問一次再加
    # 沒收錄的照樣加得進去
    c.post("/api/holdings", json={"stock_id": "nvda", "shares": 1})
    c.post("/api/holdings", json={"stock_id": "00999A", "shares": 1})
    assert {(x["stock_id"], x["market"]) for x in c.get("/api/holdings").json()} >= {("NVDA", "us"), ("00999A", "tw")}


# ---------- 停損價、今天頁 ----------

def seed_market(eng, days=60):
    today = datetime.now(timezone.utc).date()
    ds = [(today - timedelta(days=i)).isoformat() for i in range(days, 0, -1)]
    db.upsert(eng, db.stocks, [{"stock_id": "0056", "name": "元大高股息"}, {"stock_id": "2317", "name": "鴻海"}])
    db.upsert(eng, db.prices, [{"stock_id": s, "date": d, "open": p, "high": p, "low": p, "close": p, "volume": 1000, "turnover": 1000}
                               for s, p in (("TAIEX", 20000.0), ("0056", 35.4), ("2317", 212.0)) for d in ds])
    return ds


def test_search_puts_exact_name_first(c, eng):
    """打「統一」：名字有統一的 ETF 很多，1216 以前被擠到 20 筆之外。"""
    db.upsert(eng, db.stocks, [{"stock_id": f"00{i:03d}", "name": f"統一ETF{i}"} for i in range(100, 130)] + [{"stock_id": "1216", "name": "統一"}])
    got = c.get("/api/stocks", params={"q": "統一"}).json()
    assert got[0]["stock_id"] == "1216" and len(got) == 20


def test_stop_with_buy_date_through_api(c, eng):
    """holder 高-1：停損價加買進日期（加入表單預設就會填），日期是文字，以前整份台股的規則狀態變空的。"""
    ds = seed_market(eng)
    hit = add(c, stop=36, bought_on=ds[5])
    miss = add(c, stock_id="2317", shares=100, cost=200, stop=150, bought_on="2020-01-02")
    rules = {r["holding_id"]: r["lines"] for r in api.holding_rules(eng)}
    assert set(rules) == {hit, miss}
    assert "已碰到" in rules[hit][0] and "沒碰到" in rules[miss][0]
    assert not any("賣" in x for v in rules.values() for x in v)
    # 買進之後除息過：照使用者填的數字比，和持倉頁說的一樣（12/25 審查：以前今天頁會說沒碰到）
    db.upsert(eng, db.corporate_actions, [{"stock_id": "0056", "date": ds[30], "kind": "dividend", "before_price": 100.0, "after_price": 95.0}])
    line = {r["holding_id"]: r["lines"] for r in api.holding_rules(eng)}[hit][0]
    assert line.startswith("你設的停損價 36：規則目前是已碰到")
    t = c.get("/api/today").json()  # 還沒算過燈號也讀得到
    assert {r["holding_id"] for r in t["holding_rules"]} == {hit, miss}


def test_today_detail_has_no_light_text(c, eng):
    ds = seed_market(eng)
    detail = {"light_text": "今天不要買", "etf_target": "0050", "summary": "x", "taiex": 20000}
    db.upsert(eng, db.market_daily, [{"date": ds[-1], "light": "red", "score": 0.1, "exposure": 0.0, "detail": detail}])
    t = c.get("/api/today").json()
    assert t["light_text"] == "大盤轉弱"
    assert t["detail"] == {k: v for k, v in detail.items() if k != "light_text"}
    assert "今天不要買" not in json.dumps(t, ensure_ascii=False)


# ---------- 已登記的資料照舊 ----------

def test_registered_data_reads_the_same(c, eng):
    """直接寫進資料庫的舊資料（改版前存的樣子），讀到的股數、均價、明細一個字都不變，讀的動作也不改資料。"""
    with eng.begin() as conn:
        conn.execute(db.holdings.insert(), [
            {"id": 1, "stock_id": "0056", "shares": 1234, "cost": 36.5678, "bought_on": "2025-12-17", "stop": None, "note": "", "created_at": T0},
            {"id": 2, "stock_id": "00878", "shares": 2000, "cost": None, "bought_on": None, "stop": 20.5, "note": None, "created_at": T0},
            {"id": 3, "stock_id": "0052", "shares": 1140, "cost": 149.99, "bought_on": "2025-01-02", "stop": None, "note": "x", "created_at": T0}])
        blank = {"shares": None, "price": None, "fee": None, "amount": None, "trade_id": None, "note": None, "holding_id": 3, "created_at": T0}
        conn.execute(db.holding_entries.insert(), [
            {**blank, "id": 1, "kind": "open", "date": "2025-01-02", "shares": 700, "price": 150.0},
            {**blank, "id": 2, "kind": "buy", "date": "2025-02-03", "shares": 400, "price": 160.35, "fee": 20.0},
            {**blank, "id": 3, "kind": "cash_dividend", "date": "2025-07-20", "amount": 1500.0},
            {**blank, "id": 4, "kind": "stock_dividend", "date": "2025-08-01", "shares": 40},
            {**blank, "id": 5, "kind": "cost_adjust", "date": "2025-08-02", "price": 149.99}])
    raw = lambda: [[dict(r) for r in eng.connect().execute(select(t).order_by(t.c.id)).mappings()] for t in (db.holdings, db.holding_entries)]  # noqa: E731
    before = raw()
    got = [{k: h[k] for k in ("id", "stock_id", "shares", "cost", "bought_on", "stop", "note")} for h in c.get("/api/holdings").json()]
    assert got == [{k: r[k] for k in ("id", "stock_id", "shares", "cost", "bought_on", "stop", "note")} for r in before[0]]
    e = c.get("/api/holdings/3/entries").json()
    assert [{k: x[k] for k in ("id", "kind", "date", "shares", "price", "fee", "amount", "trade_id", "note")} for x in e["entries"]] == \
        [{k: r[k] for k in ("id", "kind", "date", "shares", "price", "fee", "amount", "trade_id", "note")} for r in before[1]]
    assert [(x["after_shares"], None if x["after_cost"] is None else round(x["after_cost"], 4)) for x in e["entries"]] == \
        [(700, 150.0), (1100, 153.7818), (1100, 153.7818), (1140, 148.386), (1140, 149.99)]
    assert e["summary"] == {"shares": 1140, "cost": 149.99, "cost_known": True, "dividends": 1500.0}
    assert raw() == before
