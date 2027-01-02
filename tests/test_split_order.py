"""記分割的先後順序（web/split_order.py）：能算對的算對，不能的擋下來；以前存的不會被改。
同一份例子前端也跑（frontend/tests/split-order.test.js）。股票和數字都是編的。"""
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from twswing.web import api, db

CASES = json.loads((Path(__file__).parent / "fixtures/split-order-cases.json").read_text(encoding="utf-8"))
D = "2026-06-15"


class Site:
    def __init__(self):
        self.c = TestClient(api.app)

    def rows(self, t):
        with api.engine().connect() as conn:
            return [dict(r) for r in conn.execute(select(t).order_by(t.c.id)).mappings()]

    def all(self):
        return [self.rows(t) for t in (db.holdings, db.holding_entries, db.trades)]

    def hold(self, entries=(), shares=300, cost=100.0, bought="2026-01-05", sid="0056"):
        """直接放進資料庫：就像以前已經存好的。"""
        made = datetime(2026, 1, 6)
        with api.engine().begin() as conn:
            conn.execute(insert(db.holdings).values(id=1, stock_id=sid, shares=shares, cost=cost, bought_on=bought, note="", created_at=made))
            for e in entries:
                conn.execute(insert(db.holding_entries).values(holding_id=1, created_at=made, **e))
        return 1

    def act(self, a):
        k = a["kind"]
        if k == "sell":
            return self.c.post("/api/holdings/1/sell", json={"shares": a["shares"], "price": a["price"], "sold_on": a["date"]})
        if k == "edit":
            return self.c.put(f"/api/holdings/1/entries/{a['id']}", json=a["body"])
        if k == "drop":
            return self.c.delete(f"/api/holdings/1/entries/{a['id']}")
        return self.c.post("/api/holdings/1/entries", json=a)

    def now(self):
        h = self.c.get("/api/holdings").json()[0]
        return h["shares"], round(h["cost"], 2)

    def split(self, sid="0056", up=4, day=D):
        """網站看得到的分割：100 元變 100/up。"""
        px = lambda d: 100.0 if d < day else 100.0 / up  # noqa: E731
        db.upsert(api.engine(), db.prices, [{"stock_id": sid, "date": d, "open": px(d), "high": px(d), "low": px(d), "close": px(d)}
                                            for d in ("2026-01-05", "2026-06-12", day, "2026-06-16", "2026-06-30")])
        db.upsert(api.engine(), db.corporate_actions, [{"stock_id": sid, "date": day, "kind": "split" if up > 1 else "capital_reduction", "before_price": 100.0, "after_price": 100.0 / up}])


@pytest.fixture()
def s(tmp_path, monkeypatch):
    e = db.get_engine(f"sqlite:///{tmp_path / 't.sqlite'}")
    db.init_db(e)
    monkeypatch.setattr(api, "_engine", e)
    monkeypatch.delenv("API_KEY", raising=False)
    yield Site()
    e.dispose()


def total(entries):
    r = api.ledger.derive(entries)
    return r["shares"], r["cost"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_cases(s, case):
    shares, cost = total(case["entries"])
    s.hold(case["entries"], shares, cost)
    was = s.all()
    r = s.act(case["act"])
    if "error" in case:
        assert r.status_code == 422 and case["error"] in r.json()["detail"], r.text
        assert s.all() == was  # 擋下來的一個字都沒存
        return
    assert r.status_code == 200, r.text
    assert s.now() == (case["shares"], pytest.approx(case["cost"], abs=0.01))
    assert [x["shares"] for x in s.rows(db.holding_entries) if x["kind"] == "split"] == case["splits"]
    if "gross" in case:
        assert r.json()["pnl"] + r.json()["fees"] == pytest.approx(case["gross"], abs=0.01)


@pytest.mark.parametrize("case", [c for c in CASES if "error" not in c and c["act"]["kind"] in ("buy", "transfer_in", "stock_dividend", "split", "sell")],
                         ids=lambda c: c["name"])
def test_taking_it_back_is_exact(s, case):
    """記完又復原（刪掉那筆）：分割也算回原本的，和沒記過一樣。"""
    shares, cost = total(case["entries"])
    s.hold(case["entries"], shares, cost)
    was = s.rows(db.holding_entries)
    s.act(case["act"])
    r = s.c.delete(f"/api/trades/{s.rows(db.trades)[-1]['id']}") if case["act"]["kind"] == "sell" else s.act({"kind": "drop", "id": s.rows(db.holding_entries)[-1]["id"]})
    assert r.status_code == 200, r.text
    assert s.rows(db.holding_entries) == was and s.now() == (shares, pytest.approx(cost, abs=0.01))


def test_old_records_are_never_touched(s):
    """以前就記錯順序的：打開、改備註、存別的、照券商改，舊的明細和賺賠一個字都不變。"""
    s.hold([{"id": 1, "kind": "open", "date": "2026-01-05", "shares": 300, "price": 100}, {"id": 2, "kind": "sell", "date": D, "shares": 100, "price": 30},
            {"id": 3, "kind": "split", "date": D, "shares": 900}], 1100, 18.1818)
    was = s.all()
    for p in ("/api/holdings", "/api/holdings/1/entries", "/api/trades"):
        assert s.c.get(p).status_code == 200
    assert s.all() == was
    assert s.c.put("/api/holdings/1", json={"stock_id": "0056", "shares": 1100, "cost": 18.1818, "bought_on": "2026-01-05", "note": "x"}).status_code == 200
    assert s.act({"kind": "cash_dividend", "date": "2026-07-01", "amount": 5}).status_code == 200
    assert s.c.put("/api/holdings/1/match", json={"shares": 1100, "cost": 25}).status_code == 200
    assert s.rows(db.holding_entries)[:3] == was[1] and s.now() == (1100, 25)


@pytest.mark.parametrize("day", [D, "2026-06-16"])
def test_sell_waits_for_the_split(s, day):
    """網站知道分割了、還沒登記：先擋賣出，照說的做就對。"""
    s.split()
    s.hold()
    was = s.all()
    sell = {"kind": "sell", "date": day, "shares": 100, "price": 30}
    assert "2026/06/15 股票分割（1 股變 4 股）尚未新增。請先新增「股票分割」" in s.act(sell).json()["detail"] and s.all() == was
    assert s.act({"kind": "split", "date": D, "shares": 900}).status_code == 200
    r = s.act(sell).json()
    assert s.now() == (1100, 25) and r["pnl"] + r["fees"] == pytest.approx(500, abs=0.01)


def test_sell_from_before_the_split_is_fine(s):
    s.split()
    s.hold()
    r = s.act({"kind": "sell", "date": "2026-06-12", "shares": 100, "price": 110})
    assert r.status_code == 200 and s.now() == (200, 100)
    s.act({"kind": "split", "date": D, "shares": 600})
    assert s.now() == (800, 25)


def test_sell_between_the_split_and_matching_the_broker(s):
    """照券商改記在今天，補記的賣出在那之前：那天的均價還是舊的，一樣先記分割；記了現在的股數不變。"""
    s.split()
    s.hold()
    assert s.c.put("/api/holdings/1/match", json={"shares": 1100, "cost": 25}).status_code == 200
    sell = {"kind": "sell", "date": "2026-06-16", "shares": 100, "price": 30}
    assert "請先新增「股票分割」" in s.act(sell).json()["detail"]
    assert s.act({"kind": "split", "date": D, "shares": 900}).status_code == 200
    r = s.act(sell).json()
    assert s.now() == (1100, 25) and r["pnl"] + r["fees"] == pytest.approx(500, abs=0.01)


def test_capital_reduction_has_a_way_out(s):
    """減資記不成分割：照說的「調整股數、均價，把日期改成那天、再記賣出」走得通。"""
    s.split(up=0.5)
    s.hold()
    sell = {"kind": "sell", "date": "2026-06-16", "shares": 50, "price": 210}
    assert "請先用「調整股數、均價」" in s.act(sell).json()["detail"]
    s.c.put("/api/holdings/1/match", json={"shares": 150, "cost": 200})
    e = s.rows(db.holding_entries)[-1]
    assert s.act({"kind": "edit", "id": e["id"], "body": {"date": D, "shares": 150, "price": 200}}).status_code == 200
    r = s.act(sell).json()
    assert s.now() == (100, 200) and r["pnl"] + r["fees"] == pytest.approx(500, abs=0.01)


def test_registered_after_the_split_can_sell(s):
    """分割後才登記、照新股數和新均價的：不擋。"""
    s.split()
    s.c.post("/api/holdings", json={"stock_id": "0056", "shares": 1200, "cost": 25, "bought_on": "2026-01-05"})
    assert s.act({"kind": "sell", "date": "2026-06-30", "shares": 100, "price": 30}).status_code == 200 and s.now() == (1100, 25)


def test_sold_before_there_were_lines(s):
    """賣的時候還沒有明細（美股網站看不到分割）：再記分割擋下來；刪掉賣出、照順序重記就對。"""
    s.hold(sid="VOO")
    sell = {"kind": "sell", "date": D, "shares": 100, "price": 30}
    assert s.act(sell).status_code == 200
    was = s.all()
    assert "請先刪除那筆賣出" in s.act({"kind": "split", "date": D, "shares": 900}).json()["detail"] and s.all() == was
    assert s.c.delete(f"/api/trades/{s.rows(db.trades)[0]['id']}").json()["restored"] == 100
    assert s.act({"kind": "split", "date": D, "shares": 900}).status_code == 200
    assert s.act(sell).json()["pnl"] == 500 and s.now() == (1100, 25)


def test_voice_says_the_split_moved_too(s):
    s.hold([{"id": 1, "kind": "open", "date": "2026-01-05", "shares": 300, "price": 100}, {"id": 2, "kind": "split", "date": D, "shares": 900}], 1200, 25)
    db.upsert(api.engine(), db.stocks, [{"stock_id": "0056", "name": "測試"}])
    r = s.c.post("/api/voice/prepare", json={"changes": [{"kind": "buy", "stock": "0056", "shares": 100, "price": 100, "date": "2026-06-01"}], "areas": ["holdings"]})
    x = r.json()["changes"][0]
    assert x["after"] == {"shares": 1600, "avg_cost": 25.005} and "分割增加的股數會一起重算" in "".join(x["warnings"])
    assert s.now() == (1200, 25)
