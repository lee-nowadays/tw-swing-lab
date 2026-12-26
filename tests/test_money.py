"""資產頁：現金、信貸、風險線存讀，和不進公開的備份。金額都是編的。"""

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from twswing.web import api, backup, db, money
from twswing.web.trading_calendar import prev_tw_day

ON = "2026-01-05"
CASH = {"bank": "甲銀行", "ccy": "TWD", "amount": 100000, "on": ON}
LOAN = {"bank": "丙銀行", "left": 60000, "rate": 3, "monthly": 5000, "end": "2029-05", "on": ON}


@pytest.fixture()
def c(tmp_path, monkeypatch):
    e = db.get_engine(f"sqlite:///{tmp_path / 'm.sqlite'}")
    db.init_db(e)
    monkeypatch.setattr(api, "_engine", e)
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    return TestClient(api.app)


def test_empty_then_save_and_read_back(c):
    x = c.get("/api/money").json()
    assert x["cash"] is None and x["loans"] is None and x["rev"] == 0 and x["fx"] is None and x["lev"] == {}
    assert set(x["lines"].values()) == {None}  # 風險線不幫你填
    r = c.put("/api/money", json={"cash": [CASH], "loans": [], "lines": {"cash_min": 10}, "rev": 0})
    assert r.status_code == 200, r.text
    x = c.get("/api/money").json()
    assert x["cash"] == [CASH] and x["loans"] == [] and x["rev"] == 1
    assert x["lines"] == {"exposure_max": None, "cash_min": 10, "months_min": None}
    r = c.put("/api/money", json={"cash": [CASH], "loans": [LOAN], "rev": 1})
    assert r.status_code == 200 and c.get("/api/money").json()["loans"] == [LOAN]


def test_other_device_changed_first(c):
    assert c.put("/api/money", json={"cash": [CASH], "rev": 0}).status_code == 200
    r = c.put("/api/money", json={"cash": [], "rev": 0})
    assert r.status_code == 409 and "沒有存" in r.json()["detail"]
    assert c.get("/api/money").json()["cash"] == [CASH]


@pytest.mark.parametrize("bad", [
    {"cash": [{**CASH, "bank": "甲銀行 012-3456"}]}, {"cash": [{**CASH, "bank": "０１２３４５"}]}, {"cash": [{**CASH, "bank": "  "}]},
    {"cash": [{**CASH, "amount": -1}]}, {"cash": [{**CASH, "ccy": "JPY"}]}, {"loans": [{**LOAN, "end": "2029-13"}]},
    {"loans": [{**LOAN, "left": None}]}, {"lines": {"exposure_max": 0}}, {"lines": {"cash_min": 101}},
])
def test_rejects(c, bad):
    assert c.put("/api/money", json={**bad, "rev": 0}).status_code == 422
    assert c.get("/api/money").json()["rev"] == 0


def test_leverage_of_held_us_etfs(c):
    for sid in ("TQQQ", "VOO", "0050", "SOXS", "TSLL"):
        assert c.post("/api/holdings", json={"stock_id": sid, "shares": 1, "cost": 1}).status_code == 200
    assert c.get("/api/money").json()["lev"] == {"TQQQ": 3, "SOXS": -3, "TSLL": 2}


def test_needs_key(c, monkeypatch):
    monkeypatch.setenv("API_KEY", "k")
    assert c.get("/api/money").status_code == 401 and c.put("/api/money", json={}).status_code == 401


def test_never_in_the_public_backup(c):
    """備份檔放在公開的 repo（加密），現金、信貸不放進去；持倉照舊。"""
    c.put("/api/money", json={"cash": [{**CASH, "amount": 1234567}], "loans": [LOAN], "rev": 0})
    db.set_kv(api._engine, "settings", {"fee_discount": 0.28})
    out = backup.export(api._engine)
    assert "money" not in out["kv"] and "settings" in out["kv"]
    assert "1234567" not in json.dumps(out) and "甲銀行" not in json.dumps(out, ensure_ascii=False)


def test_last_trade_day(c):
    """登記原本就有的不算；記了買進、賣出才算，用來提醒現金可能不對了。"""
    hid = c.post("/api/holdings", json={"stock_id": "0050", "shares": 100, "cost": 50, "bought_on": "2026-01-02"}).json()["id"]
    assert c.get("/api/money").json()["last_trade"] is None
    assert c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": "2026-02-03", "shares": 10, "price": 60}).status_code == 200
    assert c.get("/api/money").json()["last_trade"] == "2026-02-03"
    assert c.post(f"/api/holdings/{hid}/sell", json={"shares": 5, "price": 70, "sold_on": "2026-03-04"}).status_code == 200
    assert c.get("/api/money").json()["last_trade"] == "2026-03-04"


def test_buying_a_new_stock_counts_as_a_trade(c):
    """「買了」沒登記過的股票走登記那條路，不寫買進明細：另外記日期。只登記原本就有的不算。"""
    r = c.post("/api/holdings", json={"stock_id": "2330", "shares": 1, "cost": 1, "bought_on": "2026-04-05", "bought": True})
    assert r.status_code == 200, r.text
    assert c.get("/api/money").json()["last_trade"] == "2026-04-05"
    c.post("/api/holdings", json={"stock_id": "2317", "shares": 1, "cost": 1, "bought_on": "2026-02-01", "bought": True})
    assert c.get("/api/money").json()["last_trade"] == "2026-04-05"


def ask(c):
    return c.get("/api/money").json()["unsettled"]


def today():
    return datetime.now(api.TAIPEI).date().isoformat()


def test_asks_about_cash_after_trades_the_same_day(c):
    """早上填好現金、同一天記買賣：要問現金改了沒。改別家銀行不算數，要自己說改好了。"""
    hid = c.post("/api/holdings", json={"stock_id": "0050", "shares": 100, "cost": 50, "bought_on": "2026-01-02"}).json()["id"]
    x = c.put("/api/money", json={"cash": [{**CASH, "on": today()}], "loans": [], "rev": 0}).json()
    assert x["unsettled"] is None and ask(c) is None  # 本來就有的持股不問
    assert c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": today(), "shares": 10, "price": 60}).status_code == 200
    first = ask(c)
    assert first["day"] == today() and first["stocks"] == ["0050"]
    x = c.put("/api/money", json={"cash": [{**CASH, "on": today()}, {**CASH, "bank": "乙銀行", "on": today()}], "loans": [], "rev": 1}).json()
    assert x["unsettled"] == first
    assert c.post(f"/api/holdings/{hid}/sell", json={"shares": 5, "price": 70, "sold_on": today()}).status_code == 200
    assert c.post("/api/money/settled", json={"upto": first["upto"]}).json()["unsettled"]["upto"] > first["upto"]  # 中間又記的那筆還要問
    assert c.post("/api/money/settled", json={"upto": ask(c)["upto"]}).json()["unsettled"] is None
    assert c.get("/api/money").json()["rev"] == 2 and c.get("/api/money").json()["cash"][1]["bank"] == "乙銀行"


def test_asks_for_new_stock_and_forgets_when_removed(c):
    c.put("/api/money", json={"cash": [{**CASH, "on": today()}], "rev": 0})
    hid = c.post("/api/holdings", json={"stock_id": "2330", "shares": 1, "cost": 1000, "bought_on": today(), "bought": True}).json()["id"]
    assert ask(c)["stocks"] == ["2330"]
    c.delete(f"/api/holdings/{hid}")
    assert ask(c) is None


def test_old_trades_and_no_cash_are_not_asked(c):
    hid = c.post("/api/holdings", json={"stock_id": "0050", "shares": 100, "cost": 50, "bought_on": "2025-01-02"}).json()["id"]
    buy = {"kind": "buy", "shares": 10, "price": 60}
    c.post(f"/api/holdings/{hid}/entries", json={**buy, "date": "2025-12-01"})
    assert ask(c) is None  # 還沒填現金
    c.put("/api/money", json={"cash": [CASH], "rev": 0})
    c.post(f"/api/holdings/{hid}/entries", json={**buy, "date": "2025-12-05"})  # 補登填現金之前買的
    assert ask(c) is None
    c.post(f"/api/holdings/{hid}/entries", json={**buy, "date": ON})
    assert ask(c)["day"] == ON
    x = c.put("/api/money", json={"cash": [CASH], "rev": 1, "settled": ask(c)["upto"]}).json()
    assert x["unsettled"] is None and "settled" not in x


def test_undo_keeps_other_questions(c):
    c.put("/api/money", json={"cash": [{**CASH, "on": today()}], "rev": 0})
    c.post("/api/holdings", json={"stock_id": "2330", "shares": 1, "cost": 1000, "bought_on": today(), "bought": True})
    money.set_last_buy(api._engine, "2026-01-01")
    assert money.last_buy(api._engine) == "2026-01-01" and ask(c)["stocks"] == ["2330"]


def ago(n):
    """n 個交易日以前。"""
    day = today()
    for _ in range(n):
        day = prev_tw_day(day, api.tw_holidays(api._engine))
    return day


def cash_now(c, amount=100000, **more):
    x = c.get("/api/money").json()
    r = c.put("/api/money", json={"cash": [{**CASH, "amount": amount, "on": today()}], "loans": [], "rev": x["rev"], **more})
    assert r.status_code == 200, r.text
    return r.json()["unsettled"]


def test_bought_but_not_paid_yet(c):
    """台股兩個交易日後才扣款：昨天買、今天照銀行餘額填現金，要問；扣完了才填的不問。"""
    hid = c.post("/api/holdings", json={"stock_id": "0050", "shares": 100, "cost": 50, "bought_on": "2025-01-02"}).json()["id"]
    buy = {"kind": "buy", "shares": 10, "price": 60}
    c.post(f"/api/holdings/{hid}/entries", json={**buy, "date": ago(4)})
    assert cash_now(c) is None
    c.post(f"/api/holdings/{hid}/entries", json={**buy, "date": ago(1)})
    x = ask(c)
    assert x["stocks"] == ["0050"] and x["day"] == ago(1) and x["due"] >= today()
    c.post("/api/money/settled", json={"upto": x["upto"]})
    assert ask(c) is None
    assert cash_now(c, 200000)["day"] == ago(1)  # 說過改好了，但錢還沒扣又改現金：可能是照銀行餘額填的，再問一次
    assert cash_now(c, 150000, settled=ask(c)["upto"]) is None
    x = c.get("/api/money").json()
    assert c.put("/api/money", json={"cash": x["cash"], "loans": [LOAN], "rev": x["rev"]}).json()["unsettled"] is None  # 只改信貸不用再問


def test_first_fill_right_after_buying(c):
    c.post("/api/holdings", json={"stock_id": "2330", "shares": 1, "cost": 1000, "bought_on": ago(1), "bought": True})
    c.post("/api/holdings", json={"stock_id": "2317", "shares": 1, "cost": 100, "bought_on": ago(5), "bought": True})
    assert cash_now(c)["stocks"] == ["2330"]


def test_matching_shares_asks_but_cost_only_does_not(c):
    """只用「照券商改」把股數改多，現金一樣沒扣：也要問。只改均價、其他不是買賣的明細不問。"""
    hid = c.post("/api/holdings", json={"stock_id": "0050", "shares": 100, "cost": 50, "bought_on": "2025-01-02"}).json()["id"]
    assert cash_now(c) is None
    assert c.put(f"/api/holdings/{hid}/match", json={"shares": 100, "cost": 51}).status_code == 200
    assert ask(c) is None
    assert c.put(f"/api/holdings/{hid}/match", json={"shares": 150, "cost": 51}).status_code == 200  # 還沒有明細的
    x = ask(c)
    assert x["stocks"] == ["0050"]
    c.post("/api/money/settled", json={"upto": x["upto"]})
    for e in ({"kind": "cash_dividend", "amount": 5}, {"kind": "stock_dividend", "shares": 3}):
        assert c.post(f"/api/holdings/{hid}/entries", json={**e, "date": today()}).status_code == 200
    assert ask(c) is None
    assert c.put(f"/api/holdings/{hid}/match", json={"shares": 200, "cost": 52}).status_code == 200  # 有明細的
    assert ask(c)["stocks"] == ["0050"]


def test_future_time_does_not_silence_later_trades(c):
    hid = c.post("/api/holdings", json={"stock_id": "0050", "shares": 100, "cost": 50, "bought_on": "2025-01-02"}).json()["id"]
    cash_now(c)
    c.post("/api/money/settled", json={"upto": "2099-01-01T00:00:00Z"})
    c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": today(), "shares": 10, "price": 60})
    assert ask(c)["stocks"] == ["0050"]
