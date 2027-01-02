"""資產頁：現金、信貸、風險線存讀，和不進公開的備份。金額都是編的。"""

import json
import os
import threading
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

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
    assert r.status_code == 409 and "這次沒有儲存" in r.json()["detail"]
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


DAY = {"rev": 0, "tw": 100000.4, "us": 0, "cash": 50000, "debt": 60000, "exposure": 150000}


def test_one_row_a_day_latest_wins(c, monkeypatch):
    assert c.get("/api/money/log").json() == {"days": []}
    c.put("/api/money/log", json=DAY)
    days = c.put("/api/money/log", json={**DAY, "cash": 70000}).json()["days"]
    assert len(days) == 1 and days[0]["cash"] == 70000 and days[0]["tw"] == 100000
    db.set_kv(api._engine, "money_log", {"days": [{**days[0], "day": "2026-01-05"}, days[0]]})
    assert [x["day"] for x in c.put("/api/money/log", json=DAY).json()["days"]] == ["2026-01-05", days[0]["day"]]
    assert len(c.delete("/api/money/log/2026-01-05").json()["days"]) == 1
    assert c.put("/api/money/log", json={**DAY, "cash": -1}).status_code == 422
    assert c.get("/api/money").json()["rev"] == 0  # 記總數不會動到你填的那一份


def test_log_keeps_the_newest(c, monkeypatch):
    monkeypatch.setattr(money, "LOG_MAX", 2)
    db.set_kv(api._engine, "money_log", {"days": [{"day": "2026-01-05"}, {"day": "2026-01-06"}]})
    assert [x["day"] for x in money.note_day(api._engine, "2026-01-07", money.DayIn(**DAY))] == ["2026-01-06", "2026-01-07"]


def test_log_private(c, monkeypatch):
    c.put("/api/money/log", json={**DAY, "cash": 7654321})
    assert "7654321" not in json.dumps(backup.export(api._engine))
    monkeypatch.setenv("API_KEY", "k")
    assert {c.get("/api/money/log").status_code, c.put("/api/money/log", json=DAY).status_code, c.delete("/api/money/log/2026-01-05").status_code} == {401}


def test_log_ignores_old_version_and_forgets_after_undo(c):
    """別的地方（另一台、用講的）剛改過，舊畫面送來的總數不記；復原時把記錯那天起的拿掉。"""
    c.put("/api/money", json={"cash": [CASH], "loans": [], "rev": 0})
    assert c.put("/api/money/log", json=DAY).json()["days"] == []
    assert len(c.put("/api/money/log", json={**DAY, "rev": 1}).json()["days"]) == 1
    db.set_kv(api._engine, "money_log", {"days": [{"day": "2026-01-05"}, {"day": "2026-01-06"}, {"day": "2026-01-08"}]})
    money.forget_since(api._engine, "2026-01-06")
    assert c.get("/api/money/log").json()["days"] == [{"day": "2026-01-05"}]


def test_same_moment_only_one_wins(tmp_path):
    """兩邊拿同一版同時存：一個成功、一個被擋，不會兩個都說存好了（TEST_PG_URL 有給就用 Postgres 測）。"""
    url = os.environ.get("TEST_PG_URL") or f"sqlite:///{tmp_path / 'r.sqlite'}"
    e = db.get_engine(url)
    db.init_db(e)
    with e.begin() as conn:
        conn.execute(delete(db.kv).where(db.kv.c.key == "money"))
    for rev in range(5):  # 第一次還沒有那一列，也要擋得住
        go, got = threading.Barrier(4), []

        def one(n, rev=rev, go=go, got=got):
            go.wait()
            try:
                money.write(e, money.MoneyIn(cash=[{**CASH, "amount": n}], rev=rev))
                got.append(n)
            except money.Stale:
                pass

        ts = [threading.Thread(target=one, args=(n,)) for n in range(1, 5)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        x = money.saved(e)
        assert len(got) == 1 and x["rev"] == rev + 1 and x["cash"][0]["amount"] == got[0]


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


def test_chart_waits_until_cash_is_settled(c):
    """現金還沒跟著買賣改：總數是錯的，不記進變化圖。整份一次更新就算對過了。"""
    c.put("/api/money", json={"cash": [{**CASH, "on": today()}], "loans": [], "rev": 0})
    c.post("/api/holdings", json={"stock_id": "2330", "shares": 1, "cost": 1000, "bought_on": today(), "bought": True})
    assert c.put("/api/money/log", json={**DAY, "rev": 1}).json()["days"] == []
    r = c.put("/api/money", json={"cash": [{**CASH, "amount": 99000, "on": today()}], "loans": [], "rev": 1, "settled": ask(c)["upto"]})
    assert r.json()["unsettled"] is None
    assert len(c.put("/api/money/log", json={**DAY, "rev": 2}).json()["days"]) == 1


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


Y27 = {"2027-01-01", "2027-02-02", "2027-02-03", "2027-02-04", "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10", "2027-03-01"}


@pytest.mark.parametrize("sold,paid", [("2027-01-27", "2027-01-29"), ("2027-01-28", "2027-02-01"), ("2027-01-29", "2027-02-02"), ("2027-02-01", "2027-02-03"),
                                       ("2027-02-11", "2027-02-15"), ("2027-02-26", "2027-03-03"), ("2026-12-31", "2027-01-05")])
def test_pay_day_around_lunar_new_year(sold, paid):
    """春節前的 2/2、2/3 不能買賣、但照樣扣款：不是等到開紅盤（2/11、2/12）才扣。單獨的國定假日照舊跳過。"""
    assert money._pays(sold, "0050", Y27) == paid


def test_pay_day_when_holidays_are_missing():
    assert money._pays("2024-07-23", "0050", {"2024-07-24", "2024-07-25"}) == "2024-07-29"  # 颱風假連兩天：銀行也沒上班
    assert money._pays("2027-02-01", "0050", set()) == "2027-02-03"
    assert money._pays("2027-02-01", "VOO", Y27) == "2027-02-03"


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


BUDGET = {"pay": 30000, "costs": [{"name": "房租", "ccy": "TWD", "amount": 8000}, {"name": "訂閱", "ccy": "USD", "amount": 20}]}


def test_budget_kept_when_old_page_saves(c):
    """薪水和每月花費：存得進去；還沒更新的舊網頁沒送這一欄，存現金不會把它洗掉；明確送 null 才清掉。"""
    assert c.get("/api/money").json()["budget"] is None
    assert c.put("/api/money", json={"cash": [CASH], "budget": BUDGET, "rev": 0}).json()["budget"] == BUDGET
    assert c.put("/api/money", json={"cash": [], "loans": [LOAN], "rev": 1}).json()["budget"] == BUDGET
    assert c.put("/api/money", json={"cash": [], "budget": None, "rev": 2}).json()["budget"] is None
    for bad in ({"pay": -1}, {"costs": [{"name": " ", "amount": 1}]}, {"costs": [{"name": "房租", "amount": -1}]}, {"costs": [{"name": "房租", "ccy": "JPY", "amount": 1}]}):
        assert c.put("/api/money", json={"budget": bad, "rev": 3}).status_code == 422
