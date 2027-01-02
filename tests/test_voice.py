"""用講的記一筆（voice.py）：先試算、在網站上按了才寫、不會寫兩次、可以復原。股票、銀行、數字都是編的。"""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from hc_holdings_helper import fresh_url
from twswing.web import api, backup, db, money, push, voice

BOTH = ["holdings", "money"]
DAY = "2026-01-05"  # 週一


def rows(t):
    with api._engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(t).order_by(*t.primary_key.columns)).mappings()]


def world(*skip):
    """會被改到的每一張表，除了登記時間：拿來比「完全沒動」「完全復原」。"""
    drop = ("created_at", *skip)
    out = {t.name: [{k: v for k, v in r.items() if k not in drop} for r in rows(t)] for t in (db.holdings, db.holding_entries, db.trades)}
    m = db.get_kv(api._engine, "money", {}) or {}
    out["last_trade"], out["unsettled"] = money.last_trade(api._engine), money.unsettled(api._engine)
    out["watch"] = api.read_lists(api._engine)
    return {**out, "cash": m.get("cash"), "loans": m.get("loans"), "lines": m.get("lines")}


class Site:
    def __init__(self, c):
        self.c = c

    def ask(self, *changes, status=200, areas=BOTH):
        r = self.c.post("/api/voice/prepare", json={"changes": list(changes), "areas": areas})
        assert r.status_code == status, r.text
        return r.json() if status == 200 else r.json()["detail"]

    def yes(self, rid, status=200):
        """在網站上按「寫進去」。"""
        r = self.c.post("/api/voice/confirm", json={"id": rid})
        assert r.status_code == status, r.text
        return r.json() if status == 200 else r.json()["detail"]

    def do(self, *changes):
        p = self.ask(*changes)
        w = self.waiting()
        assert (w["id"], w["changes"]) == (p["id"], p["changes"])  # 網站給你看的，和 Claude 拿到的一樣
        r = self.yes(p["id"])
        assert r["changes"] == p["changes"] and self.waiting() is None
        return r

    def waiting(self):
        return self.c.get("/api/voice/waiting").json()["waiting"]

    def log(self, areas="holdings,money"):
        return self.c.get(f"/api/voice/log?areas={areas}").json()

    def undo(self, rid, status=200):
        r = self.c.post("/api/voice/prepare-undo", json={"id": rid, "areas": BOTH})
        assert r.status_code == status, r.text
        return self.yes(r.json()["id"]) if status == 200 else r.json()["detail"]

    def hold(self, sid, shares, cost, day=DAY):
        return self.c.post("/api/holdings", json={"stock_id": sid, "shares": shares, "cost": cost, "bought_on": day}).json()["id"]

    def held(self):
        return {h["stock_id"]: (h["shares"], h["cost"]) for h in self.c.get("/api/holdings").json()}


@pytest.fixture()
def s(tmp_path, monkeypatch):
    with fresh_url(tmp_path) as url:
        e = db.get_engine(url)
        db.init_db(e)
        monkeypatch.setattr(api, "_engine", e)
        monkeypatch.delenv("API_KEY", raising=False)
        monkeypatch.delenv("RENDER", raising=False)
        db.upsert(e, db.stocks, [{"stock_id": k, "name": n} for k, n in
                                 (("9991", "測試甲"), ("9992", "測試乙"), ("9993", "測試乙二"), ("0099", "假的五十"))])
        db.upsert(e, db.us_symbols, [{"stock_id": "ZZZZ", "name": "假美股", "en": "Fake"}])
        db.upsert(e, db.prices, [{"stock_id": k, "date": DAY, "open": 100.0, "high": 105.0, "low": 95.0, "close": 100.0}
                                 for k in ("9991", "9992", "0099")])
        yield Site(TestClient(api.app))
        e.dispose()


BUY = {"kind": "buy", "stock": "9991", "shares": 100, "price": 100, "date": DAY}
SELL = {**BUY, "kind": "sell", "price": 104}


# ---------- 先試算，按了才寫 ----------

def test_prepare_changes_nothing(s):
    s.hold("9991", 300, 80)
    s.c.put("/api/money", json={"cash": [{"bank": "甲銀行", "amount": 5000, "on": DAY}], "loans": [], "rev": 0})
    was = world()
    s.ask(BUY, SELL, {"kind": "match", "stock": "9991", "shares": 7, "price": 1}, {"kind": "buy", "stock": "9992", "shares": 1, "price": 100, "date": DAY},
          {"kind": "cash", "bank": "甲", "amount": 1}, {"kind": "loan", "bank": "丙銀行", "amount": 9, "new": True})
    assert world() == was
    assert s.log()["records"] == [] and s.log()["latest"]["state"] == "等使用者在網站確認"


def test_buy_more_says_before_and_after(s):
    s.hold("9991", 300, 80)
    p = s.ask(BUY)
    x = p["changes"][0]
    assert p["saved"] is False and "買進 9991 測試甲 100 股，每股 100 元，共 10,000 元" in x["what"]
    assert x["before"] == {"shares": 300, "avg_cost": 80} and x["after"] == {"shares": 400, "avg_cost": 85.02} and "warnings" not in x  # 買進手續費 8 元算進均價
    assert s.yes(p["id"])["saved"] is True
    assert s.held() == {"9991": (400, 85.02)}


def test_pressing_twice_writes_once(s):
    s.hold("9991", 300, 80)
    p = s.ask(BUY)
    first, again = s.yes(p["id"]), s.yes(p["id"])
    assert again["already"] is True and again["id"] == first["id"]
    assert s.held()["9991"][0] == 400


def test_no_such_one_or_too_late(s):
    s.hold("9991", 300, 80)
    assert "已失效" in s.yes(12345, 409)
    p = s.ask(BUY)
    with api._engine.begin() as conn:
        conn.execute(update(voice.voice_changes).values(at=voice.voice_changes.c.at - voice.CODE_MINUTES * 60 - 1))
    assert s.waiting() is None and "已失效，未儲存" in s.log()["latest"]["state"]
    assert "沒有儲存" in s.yes(p["id"], 409) and s.held()["9991"][0] == 300


def test_only_the_newest_one_waits(s):
    """講錯了重講一次：前一份作廢，按不到，不會兩份都寫。"""
    s.hold("9991", 300, 80)
    a, b = s.ask(BUY), s.ask({**BUY, "shares": 10})
    assert "replaced" not in a and b["replaced"] is True and s.waiting()["id"] == b["id"]
    assert "已失效" in s.yes(a["id"], 409) and s.held()["9991"][0] == 300
    s.yes(b["id"])
    assert s.held()["9991"][0] == 310 and "replaced" not in s.ask({**BUY, "shares": 20})


def test_saying_no_on_the_site(s):
    s.hold("9991", 300, 80)
    p, drop = s.ask(BUY), lambda i: s.c.post("/api/voice/drop", json={"id": i}).json()["dropped"]
    assert drop(p["id"]) is True and s.waiting() is None and "按「取消」" in s.log()["latest"]["state"]
    assert "已失效" in s.yes(p["id"], 409) and s.held()["9991"][0] == 300
    rid = s.do(BUY)["id"]
    assert drop(rid) is False and s.log()["records"][0]["id"] == rid  # 寫好了的不受影響


def test_no_code_goes_back_to_claude(s):
    """Claude 拿到的東西裡沒有確認碼：寫進去只有網站那個按鈕。"""
    s.hold("9991", 300, 80)
    p = s.ask(BUY)
    assert set(p) == {"id", "minutes", "saved", "changes", "phone"} and p["saved"] is False
    assert s.c.post("/api/voice/confirm", json={"code": "abcdef", "areas": BOTH}).status_code == 422


def test_changed_on_the_site_after_prepare(s):
    hid = s.hold("9991", 300, 80)
    p = s.ask(BUY)
    s.c.put(f"/api/holdings/{hid}/match", json={"shares": 500, "cost": 80})
    was = world()
    assert "沒有儲存" in s.yes(p["id"], 409)
    assert world() == was


def test_said_the_same_thing_twice(s):
    """講過、寫好了，又講一次一模一樣的：先擋，真的又買一次才放。"""
    s.hold("9991", 300, 80)
    s.do(BUY)
    assert "可能重複" in s.ask(BUY, status=409)
    s.do({**BUY, "again": True})
    assert s.held()["9991"][0] == 500
    s.do(SELL)
    assert "可能重複" in s.ask(SELL, status=409)
    new = {"kind": "buy", "stock": "9992", "shares": 10, "price": 100, "date": DAY}
    s.do(new)
    assert "可能重複" in s.ask(new, status=409)
    d = {"kind": "cash_dividend", "stock": "9991", "amount": 50, "date": DAY}
    s.do(d)
    assert "可能重複" in s.ask(d, status=409)


# ---------- 和網站「記一筆」同一套算法 ----------

def test_same_numbers_as_the_site(s, tmp_path, monkeypatch):
    """同樣的事，一邊用講的、一邊叫網站原本的 API：每張表都要一樣。"""
    s.hold("9991", 300, 80)
    for c in (BUY, {**SELL, "shares": 50}, {"kind": "stock_dividend", "stock": "9991", "shares": 20, "date": DAY},
              {"kind": "cash_dividend", "stock": "9991", "amount": 123, "date": DAY}, {"kind": "match", "stock": "9991", "shares": 380, "price": 82}):
        s.do(c)
    ids = ("id", "holding_id", "trade_id")  # Postgres 試算過的編號會跳號
    voiced = world(*ids)
    e = db.get_engine(f"sqlite:///{tmp_path / 'other.sqlite'}")
    db.init_db(e)
    monkeypatch.setattr(api, "_engine", e)
    hid = s.hold("9991", 300, 80)
    entries = f"/api/holdings/{hid}/entries"
    for method, path, body in (
            ("POST", entries, {"kind": "buy", "date": DAY, "shares": 100, "price": 100}),
            ("POST", f"/api/holdings/{hid}/sell", {"shares": 50, "price": 104, "sold_on": DAY}),
            ("POST", entries, {"kind": "stock_dividend", "date": DAY, "shares": 20}),
            ("POST", entries, {"kind": "cash_dividend", "date": DAY, "amount": 123}),
            ("PUT", f"/api/holdings/{hid}/match", {"shares": 380, "cost": 82})):
        assert s.c.request(method, path, json=body).status_code == 200
    assert world(*ids) == voiced


def test_sell_part_then_all(s):
    s.hold("9991", 300, 80)
    r = s.do(SELL)["changes"][0]
    assert r["after"]["shares"] == 200 and r["realized"]["pnl"] == s.c.get("/api/trades").json()[0]["pnl"]
    r = s.do({**SELL, "shares": 200})["changes"][0]
    assert r["after"] == {"shares": 0, "avg_cost": None} and s.held() == {}


def test_new_stock_and_already_owned(s):
    s.do({"kind": "buy", "stock": "zzzz", "shares": 2, "price": 10.5, "date": DAY}, {"kind": "have", "stock": "9992", "shares": 5})
    assert s.held() == {"ZZZZ": (2, 10.5), "9992": (5, None)}
    assert "目前持有 5 股" in s.ask({"kind": "have", "stock": "9992", "shares": 5}, status=422)


def test_match_keeps_what_you_did_not_say(s):
    s.hold("9991", 300, 80)
    s.do({"kind": "match", "stock": "9991", "price": 79})
    assert s.held()["9991"] == (300, 79)
    p = s.ask({"kind": "match", "stock": "9991", "shares": 200})
    assert "請改說「賣出」" in "".join(p["changes"][0]["warnings"])


# ---------- 聽錯、說不清楚 ----------

def test_stock_by_name(s):
    s.hold("9991", 300, 80)
    assert s.ask({**BUY, "stock": "測試甲"})["changes"][0]["what"].startswith("買進 9991")
    assert s.ask({**BUY, "stock": "９９９１"})["changes"][0]["what"].startswith("買進 9991")
    assert "買進 9992" in s.ask({**BUY, "stock": "測試乙"})["changes"][0]["what"]  # 名字完全一樣的優先
    assert "9992 測試乙、9993 測試乙二" in s.ask({**BUY, "stock": "試乙"}, status=422)
    assert "查無「沒這檔」" in s.ask({**BUY, "stock": "沒這檔"}, status=422)


@pytest.fixture()
def etf(s):
    db.upsert(api._engine, db.stocks, [{"stock_id": k, "name": n} for k, n in (("0050", "元大台灣50"), ("00631L", "元大台灣50正2"), ("00675L", "富邦臺灣加權正2"),
                                                                              ("00981A", "主動統一台股增長"), ("2050", "三一測試"))])
    return s


@pytest.mark.parametrize("said, sid", [("五零", "0050"), ("五十", "0050"), ("零零五零", "0050"), ("〇〇五〇", "0050"), ("台灣五十", "0050"), ("臺灣50", "0050"),
                                       ("正二", "00631L"), ("五零正二", "00631L"), ("台灣五十正二", "00631L"), ("零零九八一a", "00981A"), ("三一測試", "2050")])
def test_spoken_names(etf, said, sid):
    """口語的叫法。不是代號或全名的，要說出來對到哪一檔。"""
    x = etf.ask({**BUY, "stock": said})["changes"][0]
    assert x["what"].startswith(f"買進 {sid} ")
    loose = said not in ("零零五零", "〇〇五〇", "零零九八一a", "三一測試")
    assert any("」辨識為 " in w for w in x["warnings"]) == loose


def test_spoken_leveraged_one_prefers_what_you_hold(etf):
    """手上只有別家的正二：先看手上的；手上兩檔都有就問，不猜。說「五零」不會記到名字裡有 50 的正二。"""
    etf.hold("00675L", 10, 100)
    assert etf.ask({**BUY, "stock": "正二"})["changes"][0]["what"].startswith("買進 00675L")
    etf.hold("00631L", 10, 100)
    assert "00675L 富邦臺灣加權正2" in etf.ask({**BUY, "stock": "正二"}, status=422)
    assert etf.ask({**BUY, "stock": "五零"})["changes"][0]["what"].startswith("買進 0050")
    assert etf.ask({**BUY, "stock": "五零正二"})["changes"][0]["what"].startswith("買進 00631L")


def test_loosely_said_names_can_still_be_written(etf):
    """說得比較口語、有提醒的那種，按下去照樣寫得進去。"""
    etf.do({"kind": "cash", "bank": "國泰世華銀行", "ccy": "USD", "amount": 5, "new": True})
    etf.do({**BUY, "stock": "五零"}, {**BUY, "stock": "正二"}, {"kind": "cash", "bank": "國泰", "amount": 4})
    assert set(etf.held()) == {"0050", "00631L"}


def test_exact_name_beats_the_one_you_hold(s):
    """手上只有「測試乙二」，說「測試乙」：是另一檔，不能記到手上那檔。只有一部分像的才用手上的，而且要說出來。"""
    s.hold("9993", 10, 100)
    assert s.ask({**BUY, "stock": "測試乙"})["changes"][0]["what"].startswith("買進 9992")
    x = s.ask({"kind": "cash_dividend", "stock": "乙二", "amount": 5, "date": DAY})["changes"][0]
    assert x["what"].startswith("9993") and "「乙二」辨識為 9993 測試乙二" in x["warnings"]


def test_us_ticker_that_is_also_in_a_name_you_hold(s):
    db.upsert(api._engine, db.stocks, [{"stock_id": "9994", "name": "ZZZZ-測試丙"}, {"stock_id": "9995", "name": "臺灣 測試丁"}])
    s.hold("9994", 10, 100)
    assert "9994 ZZZZ-測試丙 名稱也包含" in "".join(s.ask({**BUY, "stock": "zzzz"})["changes"][0]["warnings"])
    assert s.ask({**BUY, "stock": "臺灣 測試丁"})["changes"][0]["what"].startswith("買進 9995")


def test_registered_on_the_site_then_said_it(s):
    """網站上先登記過（均價含手續費、日期沒填），又講一次：提醒，不擋。隔很久買一樣的股數不提醒。"""
    warn = lambda **o: "".join(s.ask({**BUY, **o})["changes"][0].get("warnings", []))  # noqa: E731
    s.hold("9991", 100, 100.2, None)
    assert "相似紀錄（未填日期，100 股" in warn()
    hid = s.hold("9992", 100, 100.2, "2026-01-02")
    assert "相似紀錄" in warn(stock="9992") and "相似紀錄" not in warn(stock="9992", date="2026-01-12") and "相似紀錄" not in warn(stock="9992", shares=99)
    s.c.post(f"/api/holdings/{hid}/sell", json={"shares": 40, "price": 100, "sold_on": DAY})
    assert "相似紀錄" in warn(stock="9992")  # 賣掉一部分之後
    again = {"kind": "sell", "stock": "9992", "shares": 40, "price": 100.5, "date": "2026-01-06"}  # 賣出也一樣，日期差一天
    assert "相似紀錄（2026-01-05，40 股，每股 100）" in "".join(s.ask(again)["changes"][0]["warnings"])


def test_us_price_is_checked_against_that_day(s):
    db.upsert(api._engine, db.us_series, [{"stock_id": "ZZZZ", "date": DAY, "close": 200.0,
                                           "data": {"d": ["2025-06-02", DAY], "c": [50.0, 200.0], "v": [1, 1]}}])
    warn = lambda day, px: "".join(s.ask({"kind": "buy", "stock": "ZZZZ", "shares": 1, "price": px, "date": day})["changes"][0].get("warnings", []))  # noqa: E731
    assert warn(DAY, 201) == "" and "差很多，請確認" in warn(DAY, 51)
    assert "差很多，請確認" not in warn("2025-06-03", 51) and "無法核對成交價" in warn("2025-09-01", 51)


@pytest.mark.parametrize("bad, text", [
    ({"kind": "sell", "stock": "9992", "shares": 1, "price": 1}, "持股中沒有 9992"),
    ({**SELL, "shares": 301}, "300"),
    ({"kind": "buy", "stock": "9991", "shares": 1}, "缺少：價格"),
    ({**BUY, "bank": "甲"}, "這種紀錄不用說：銀行"),
    ({**BUY, "date": (date.today() + timedelta(days=3)).isoformat()}, "晚於今天"),
    ({**BUY, "date": "2026-02-30"}, "日期 2026-02-30 不存在"),
    ({"kind": "match", "stock": "9991"}, "調整股數、均價，至少要說一項"),
    ({"kind": "split", "stock": "9991"}, "「1 股變幾股」"),
    ({"kind": "split", "stock": "9991", "ratio": 2, "shares": 600}, "「分割後總股數」，說一個就好"),
    ({"kind": "split", "stock": "9991", "ratio": 2}, "請說分割日期"),
    ({"kind": "split", "stock": "9991", "shares": 100, "date": "2026-01-06"}, "減資請說「調整股數、均價」"),
    ({"kind": "split", "stock": "9992", "ratio": 2, "date": DAY}, "持股中沒有"),
    ({"kind": "stop", "stock": "9991"}, "請說停損價多少，或說刪除"),
    ({"kind": "stop", "stock": "9991", "remove": True}, "未設定停損價"),
    ({"kind": "stop", "stock": "9992", "price": 5}, "請先新增持股再設定停損價"),
    ({"kind": "watch", "stock": "9991", "remove": True}, "自選股中沒有 9991"),
    ({"kind": "watch", "stock": "9991", "list": "沒這組"}, "目前群組：「我的自選」"),
    ({"kind": "cash", "bank": "甲"}, "一次說一種"),
    ({"kind": "cash", "bank": "甲", "amount": 1, "delta": 1}, "一次說一種"),
    ({"kind": "loan", "bank": "甲"}, "請說信貸要改哪一項"),
    ({"kind": "cash", "bank": "甲", "amount": 1}, "目前沒有任何銀行"),
    ({"kind": "cash", "bank": "0123456789", "amount": 1, "new": True}, "帳號"),
])
def test_refuses(s, bad, text):
    s.hold("9991", 300, 80)
    was = world()
    assert text in s.ask(bad, status=422)
    assert world() == was


@pytest.mark.parametrize("over", [{"shares": 0}, {"shares": -5}, {"shares": 1.5}, {"price": 0}, {"price": -1}, {"date": "1/5"}, {"fee": 3}, {"kind": "merge"}, {"kind": "split", "ratio": 1}])
def test_bad_numbers_stop_at_the_door(s, over):
    s.hold("9991", 300, 80)
    s.ask({**BUY, **over}, status=422)


def test_odd_things_are_said_out_loud(s):
    s.hold("9991", 30, 80)
    warn = lambda **over: "".join(s.ask({**BUY, **over})["changes"][0].get("warnings", []))  # noqa: E731
    assert warn() == ""
    assert "最低 95、最高 105" in warn(price=10)
    assert "10 倍以上" in warn(shares=1000) and "（1 張）" in s.ask({**BUY, "shares": 1000})["changes"][0]["what"]
    assert "休市" in warn(date="2026-01-04")
    assert "差很多，請確認" in warn(date="2026-01-06", price=200)


def test_two_rows_of_one_stock(s):
    s.hold("9991", 1, 1)
    s.hold("9991", 2, 2)
    assert "在持股頁有 2 筆" in s.ask(BUY, status=422)


# ---------- 現金、信貸 ----------

@pytest.fixture()
def m(s):
    body = {"cash": [{"bank": "甲銀行", "amount": 100000, "on": DAY}, {"bank": "甲銀行", "ccy": "USD", "amount": 50, "on": DAY},
                     {"bank": "乙商業銀行", "amount": 7000, "on": DAY}],
            "loans": [{"bank": "丙銀行", "left": 60000, "rate": 3, "monthly": 5000, "end": "2029-05", "on": DAY}], "lines": {"cash_min": 10}, "rev": 0}
    assert s.c.put("/api/money", json=body).status_code == 200
    return s


def test_cash(m):
    r = m.do({"kind": "cash", "bank": "乙", "amount": 9000})["changes"][0]
    assert r == {"what": "乙商業銀行 的台幣現金改為 9,000", "before": {"amount": 7000}, "after": {"amount": 9000}}
    r = m.do({"kind": "cash", "bank": "甲", "ccy": "TWD", "delta": -30000})["changes"][0]
    assert r["after"] == {"amount": 70000} and "減少 30,000，餘額 70,000" in r["what"]
    assert "可能重複" in m.ask({"kind": "cash", "bank": "甲", "ccy": "TWD", "delta": -30000}, status=409)
    x = m.c.get("/api/money").json()
    assert [c["amount"] for c in x["cash"]] == [70000, 50, 9000] and x["cash"][1]["on"] == DAY != x["cash"][0]["on"]
    assert x["lines"]["cash_min"] == 10 and x["loans"][0]["left"] == 60000 and x["rev"] == 3


def test_cash_unclear(m):
    assert "好幾筆現金：甲銀行、甲銀行（美元）" in m.ask({"kind": "cash", "bank": "甲", "amount": 1}, status=422)
    d = m.ask({"kind": "cash", "bank": "丁銀行", "amount": 1}, status=422)
    assert "查無「丁銀行」的現金" in d and "乙商業銀行" in d and "7000" not in d and "7,000" not in d
    assert "餘額會變成負的" in m.ask({"kind": "cash", "bank": "乙", "delta": -7001}, status=422)
    assert "的現金，不用新增" in m.ask({"kind": "cash", "bank": "乙銀行", "amount": 1, "new": True}, status=422)
    assert "10 倍以上" in "".join(m.ask({"kind": "cash", "bank": "乙", "amount": 700})["changes"][0]["warnings"])


@pytest.mark.parametrize("have, said", [("現金", "台新"), ("台灣銀行", "台灣企銀"), ("台新銀行", "台新證券"), ("永豐銀行", "永豐金證券")])
def test_another_bank_is_not_that_bank(s, have, said):
    s.do({"kind": "cash", "bank": have, "amount": 5, "new": True})
    assert f"查無「{said}」的現金。目前有：{have}" in s.ask({"kind": "cash", "bank": said, "amount": 9}, status=422)


def test_short_bank_names(s):
    s.do({"kind": "cash", "bank": "國泰世華銀行", "amount": 5, "new": True}, {"kind": "cash", "bank": "臺灣銀行", "amount": 5, "new": True})
    assert s.ask({"kind": "cash", "bank": "國泰", "amount": 6})["changes"][0]["warnings"] == ["「國泰」辨識為「國泰世華銀行」"]
    assert "warnings" not in s.ask({"kind": "cash", "bank": "台灣銀行", "amount": 6})["changes"][0]


def test_currency_not_said(s):
    """只有美元那一筆、沒說幣別：要說出來；說是新的就是台幣另外一筆。"""
    s.do({"kind": "cash", "bank": "甲銀行", "ccy": "USD", "amount": 5000, "new": True})
    assert "先算在 甲銀行 的美元現金" in "".join(s.ask({"kind": "cash", "bank": "甲銀行", "amount": 30000})["changes"][0]["warnings"])
    s.do({"kind": "cash", "bank": "甲銀行", "amount": 30000, "new": True})
    assert [(c["ccy"], c["amount"]) for c in s.c.get("/api/money").json()["cash"]] == [("USD", 5000), ("TWD", 30000)]


def test_to_zero_and_from_zero(m):
    """改成 0 和從 0 改上去，沒有倍數可以比，也要說。"""
    warn = lambda *c: "".join(m.ask(*c)["changes"][-1].get("warnings", []))  # noqa: E731
    zero = {"kind": "cash", "bank": "乙", "amount": 0}
    assert "從 7,000 變成 0" in warn(zero) and "變成 0" in warn({"kind": "cash", "bank": "乙", "delta": -7000})
    m.do(zero)
    assert "原本是 0，請確認位數" in warn({"kind": "cash", "bank": "乙", "amount": 7000}) and warn(zero) == ""
    assert "貸款餘額從 60,000 變成 0" in warn({"kind": "loan", "bank": "丙", "amount": 0})
    assert "月付金從 5,000 變成 0" in warn({"kind": "loan", "bank": "丙", "monthly": 0}) and warn({"kind": "loan", "bank": "丙", "amount": 55000}) == ""


def test_trade_without_cash_is_asked_about(m):
    """只講買賣：給 Claude 銀行名字和大概的錢去問，網站上也寫。一起講了、沒填過現金、復原的都不問。"""
    m.hold("9991", 300, 80)
    p = m.ask(BUY, {**SELL, "shares": 50})
    assert p["cash"]["about"] == {"TWD": -4800} and p["cash"]["banks"] == ["甲銀行", "甲銀行（美元）", "乙商業銀行"]
    assert "本次未更新現金" in m.waiting()["changes"][-1]["warnings"][-1]
    d = m.ask(BUY, areas=["holdings"])["cash"]
    assert set(d) == {"ask"} and "甲銀行" not in d["ask"]  # 沒開放現金的連線不給銀行名字
    p = m.ask(BUY, {"kind": "cash", "bank": "乙", "delta": -5000})
    assert "cash" not in p and "現金" not in str([x.get("warnings") for x in p["changes"]])
    d = {"kind": "cash_dividend", "stock": "9991", "amount": 50, "date": DAY}  # 配息：資產頁不問，但順便問錢進哪一家
    p = m.ask(d)
    assert p["cash"]["about"] == {"TWD": 50} and "warnings" not in p["changes"][0]
    p = m.ask({"kind": "match", "stock": "9991", "shares": 299})  # 股數變了多半是忘了記的買賣
    assert "扣款或入帳銀行是哪一家" in p["cash"]["ask"] and p["cash"]["about"] == {} and "本次未更新現金" in p["changes"][0]["warnings"][-1]
    for c in ({"kind": "match", "stock": "9991", "price": 81}, {"kind": "stock_dividend", "stock": "9991", "shares": 9, "date": DAY}):
        assert "cash" not in m.ask(c)  # 沒有錢進出的不問


@pytest.mark.parametrize("ago, lags", [(0, True), (12, False)])
def test_bank_has_not_taken_the_money_yet(m, ago, lags):
    """台股買完兩個交易日才扣款：這時照銀行餘額說「改成多少」，要提醒那筆還沒扣。用增減講的不用。"""
    bought = (date.fromisoformat(voice.today()) - timedelta(days=ago)).isoformat()
    m.hold("9991", 300, 80, "2025-12-01")
    m.do({**BUY, "date": bought}, {"kind": "cash", "bank": "乙", "delta": -100})
    warn = lambda **c: "".join(m.ask({"kind": "cash", "bank": "乙", **c})["changes"][0].get("warnings", []))  # noqa: E731
    assert asking() == []
    assert ("9991 的交割款可能" in warn(amount=6000)) is lags and "的交割款可能" not in warn(delta=-5) and "的交割款可能" not in warn(remove=True)
    m.do({"kind": "cash", "bank": "乙", "delta": -5})  # 只講增減：本來是對的，加減完還是對的，不再問
    assert asking() == []
    was = world()
    r = m.do({"kind": "cash", "bank": "乙", "amount": 6000})["id"]
    assert (asking() == ["9991"]) is lags
    m.undo(r)
    assert world() == was
    m.do({**BUY, "date": bought, "price": 101}, {"kind": "cash", "bank": "乙", "amount": 6000})  # 買賣一起講的：提醒過就好，不再問
    assert asking() == []


def test_undo_match_stops_asking(m):
    m.hold("9991", 300, 80, "2025-12-01")
    was, r = world(), m.do({"kind": "match", "stock": "9991", "shares": 400})["id"]
    assert asking() == ["9991"]
    m.undo(r)
    assert asking() == [] and world() == was


def asking():
    return (money.unsettled(api._engine) or {}).get("stocks", [])


def test_the_money_page_stops_asking_only_when_the_cash_was_said(m):
    """買賣和現金一起講的不再問；只講買賣的會問，補講那筆的錢（paid）才停；別家銀行改了不算。復原之後問題也照原樣回來。"""
    m.hold("9991", 300, 80, "2025-12-01")
    cash = {"kind": "cash", "bank": "乙", "delta": -100}
    was = world()
    both = m.do(BUY, cash)["id"]
    assert asking() == []
    m.undo(both)
    assert world() == was
    buy = m.do({"kind": "buy", "stock": "9992", "shares": 1, "price": 100, "date": DAY})["id"]
    assert asking() == ["9992"]
    asked, p = world(), m.ask(cash)
    assert "會問 9992" in p["cash"]["ask"] and "paid" in p["cash"]["ask"] and "這次的金額沒有算到" in p["changes"][0]["warnings"][-1]
    a = m.yes(p["id"])["id"]
    assert asking() == ["9992"]
    m.undo(a)
    p = m.ask({**cash, "paid": True})
    assert "cash" not in p and "不會再問 9992" in p["changes"][0]["warnings"][-1]
    b = m.yes(p["id"])["id"]
    assert asking() == []
    # 現金已經另外改過，再復原買賣：先說現金不會跟著變回去
    u = m.c.post("/api/voice/prepare-undo", json={"id": buy, "areas": BOTH}).json()
    assert "現金不會一起復原" in u["changes"][0]["warnings"][0] and m.waiting()["undo"] is True
    m.undo(b)
    assert world() == asked and asking() == ["9992"]  # 又開始問了
    u = m.c.post("/api/voice/prepare-undo", json={"id": buy, "areas": BOTH}).json()
    assert "warnings" not in u["changes"][0]
    m.yes(u["id"])
    assert world() == was


def test_trade_on_the_site_after_you_saw_the_card(m):
    """準備好之後，又在網站上記了別的買賣：「不再提醒」會連那筆一起算，所以不寫，重講一次。"""
    hid = m.hold("9991", 300, 80)
    m.do({"kind": "buy", "stock": "9992", "shares": 1, "price": 100, "date": DAY})
    p = m.ask({"kind": "cash", "bank": "乙", "delta": -100, "paid": True})
    m.c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": DAY, "shares": 5, "price": 100})
    assert "沒有儲存" in m.yes(p["id"], 409) and asking() == ["9991", "9992"]


def test_no_cash_filled_yet_is_not_asked(s):
    assert "cash" not in s.ask({"kind": "buy", "stock": "9991", "shares": 1, "price": 100, "date": DAY})
    assert "warnings" not in s.waiting()["changes"][0]


def test_loan(m):
    r = m.do({"kind": "loan", "bank": "丙", "amount": 55000})["changes"][0]
    assert r["before"] == {"left": 60000} and r["after"] == {"left": 55000}  # 只給有改的那幾格
    m.do({"kind": "loan", "bank": "丁銀行", "amount": 1000, "monthly": 100, "new": True})
    m.do({"kind": "loan", "bank": "丙", "rate": 2.5})
    x = m.c.get("/api/money").json()["loans"]
    assert (x[0]["left"], x[0]["rate"], x[0]["monthly"], x[0]["end"]) == (55000, 2.5, 5000, "2029-05") and x[1]["bank"] == "丁銀行"
    assert "小數點" in "".join(m.ask({"kind": "loan", "bank": "丙", "rate": 25})["changes"][0]["warnings"])
    m.do({"kind": "loan", "bank": "丁", "remove": True})
    assert len(m.c.get("/api/money").json()["loans"]) == 1


def test_pay_and_costs(m):
    """薪水和每月花費：說到的才改、同名的換金額、0 是拿掉；現金和信貸不動，復原回到原本。"""
    get = lambda: m.c.get("/api/money").json()  # noqa: E731
    was, cost = get(), lambda name, amount, ccy="TWD": {"name": name, "ccy": ccy, "amount": amount}
    first = m.do({"kind": "budget", "pay": 30000, "costs": [cost("房租", 8000), cost("訂閱", 20, "USD"), cost("保險", 0)]})
    assert first["changes"][0]["what"] == "每月收支：薪資收入 30,000、房租 8,000、訂閱 20 美元"
    x = get()
    assert x["budget"] == {"pay": 30000, "costs": [cost("房租", 8000), cost("訂閱", 20, "USD")]}
    assert (x["cash"], x["loans"]) == (was["cash"], was["loans"])
    r = m.do({"kind": "budget", "costs": [cost("房租", 9000), cost("訂閱", 0)]})
    assert r["changes"][0]["what"] == "每月收支：房租 9,000（原本 8,000）、刪除 訂閱（原本 20 美元）"
    assert get()["budget"] == {"pay": 30000, "costs": [cost("房租", 9000)]}
    assert "10 倍" in "".join(m.ask({"kind": "budget", "pay": 300000})["changes"][0]["warnings"])
    assert m.log()["records"][0]["what"] == ["修改薪資收入和每月支出"]  # 紀錄清單不列金額
    m.undo(r["id"])
    assert len(get()["budget"]["costs"]) == 2
    m.undo(first["id"])
    assert get()["budget"] is None
    assert "至少要說一項" in m.ask({"kind": "budget"}, status=422) and "不用記" in m.ask({"kind": "budget", "costs": [cost("保險", 0)]}, status=422)
    # 只說「保險 0」不等於沒有花費；同一次說兩個同名的要擋，不然只會留最後一個
    zero = m.do({"kind": "budget", "pay": 30000, "costs": [cost("保險", 0)]})
    assert get()["budget"] == {"pay": 30000, "costs": None}
    m.undo(zero["id"])
    assert "支出名稱重複" in m.ask({"kind": "budget", "costs": [cost("訂閱", 400), cost("訂閱", 90)]}, status=422)
    # 記現金不會把薪水和花費洗掉；在網頁上改過之後，復原要擋
    again = m.do({"kind": "budget", "pay": 1000})
    m.do({"kind": "cash", "bank": "乙", "delta": 1})
    assert get()["budget"]["pay"] == 1000
    now = get()
    m.c.put("/api/money", json={**{k: now[k] for k in ("cash", "loans", "lines", "rev")}, "budget": {"pay": 2000}})
    assert "復原會蓋掉後來的修改" in m.undo(again["id"], 409)


def test_first_bank_ever(s):
    rid = s.do({"kind": "cash", "bank": "甲銀行", "amount": 5, "new": True})["id"]
    x = s.c.get("/api/money").json()
    assert x["cash"][0]["ccy"] == "TWD" and x["loans"] is None  # 信貸還是「沒填」，不是「沒有」
    s.undo(rid)
    assert s.c.get("/api/money").json()["cash"] is None  # 復原也是回到「沒填」


# ---------- 一次說好幾件 ----------

def test_all_or_nothing(m):
    m.hold("9991", 300, 80)
    was = world()
    assert m.ask(BUY, {**SELL, "shares": 999}, status=422).startswith("第 2 項：")
    p = m.ask(BUY, {"kind": "cash", "bank": "乙", "delta": -5000})
    assert len(p["changes"]) == 2 and world() == was
    rid = m.yes(p["id"])["id"]
    assert m.held()["9991"][0] == 400 and m.c.get("/api/money").json()["cash"][2]["amount"] == 2000
    m.undo(rid)
    assert world() == was


# ---------- 紀錄和復原 ----------

@pytest.mark.parametrize("changes", [
    [BUY], [SELL], [{**SELL, "shares": 300}], [BUY, SELL, {**SELL, "shares": 300, "price": 99}],
    [{"kind": "match", "stock": "9991", "shares": 1, "price": 1}], [{"kind": "buy", "stock": "9992", "shares": 1, "price": 100, "date": DAY}],
    [{"kind": "cash_dividend", "stock": "9991", "amount": 5, "date": DAY}], [{"kind": "cash", "bank": "乙", "amount": 1}],
    [{"kind": "cash", "bank": "甲", "ccy": "TWD", "remove": True}], [{"kind": "cash", "bank": "丁", "amount": 1, "new": True}],
    [{"kind": "loan", "bank": "丙", "remove": True}], [{"kind": "loan", "bank": "丙", "amount": 1, "end": "2030-01"}],
    [{"kind": "split", "stock": "9991", "ratio": 4, "date": DAY}], [{"kind": "transfer_in", "stock": "9991", "shares": 50, "price": 70, "date": DAY}],
    [{"kind": "transfer_in", "stock": "9991", "shares": 50}], [{"kind": "transfer_in", "stock": "9992", "shares": 50}],
    [{"kind": "stop", "stock": "9991", "price": 70}], [{"kind": "watch", "stock": "9992"}],
    [{"kind": "watch", "stock": "9992"}, {"kind": "watch", "stock": "9991"}, {"kind": "watch", "stock": "9992", "remove": True}, BUY],
])
@pytest.mark.parametrize("with_lines", [False, True])
def test_undo_puts_everything_back(m, changes, with_lines):
    hid = m.hold("9991", 300, 80, "2025-12-01")
    if with_lines:
        m.c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": DAY, "shares": 100, "price": 90})
    was, r = world(), m.do(*changes)
    assert world() != was
    back = m.undo(r["id"])
    assert world() == was and back["changes"][0]["what"].startswith("復原：")
    assert "這筆已復原" in m.undo(r["id"], 409) and "復原的紀錄不能再復原" in m.undo(back["id"], 409)
    log = m.log()["records"]
    assert [(x["undone"], x["can_undo"]) for x in log] == [(False, False), (True, False)]


# ---------- 停損價、自選股、分割、轉入 ----------

def test_stop_price_is_only_a_reminder(s):
    hid = s.hold("9991", 300, 80)
    s.c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": DAY, "shares": 100, "price": 90})
    row = lambda: {k: v for k, v in rows(db.holdings)[0].items() if k not in ("stop", "created_at")}  # noqa: E731
    was = row()
    x = s.do({"kind": "stop", "stock": "9991", "price": 70})["changes"][0]
    assert "不會自動賣出" in x["what"] and (x["before"], x["after"]) == ({"stop": None}, {"stop": 70})
    assert rows(db.holdings)[0]["stop"] == 70 and row() == was  # 其他欄位一個都不動
    warn = lambda p: "".join(s.ask({"kind": "stop", "stock": "9991", "price": p})["changes"][0].get("warnings", []))  # noqa: E731
    assert "不低於最新收盤價" in warn(100) and "一半" in warn(7) and warn(75) == ""
    assert "停損價已是 70" in s.ask({"kind": "stop", "stock": "9991", "price": 70}, status=422)
    s.do({"kind": "stop", "stock": "9991", "remove": True})
    assert rows(db.holdings)[0]["stop"] is None


def test_watchlist(s):
    put = lambda *g: s.c.put("/api/watchlists", json={"lists": [{"name": n, "ids": i} for n, i in g]})  # noqa: E731
    ids = lambda: {x["name"]: x["ids"] for x in s.c.get("/api/watchlists").json()["lists"]}  # noqa: E731
    x = s.do({"kind": "watch", "stock": "測試甲"})
    assert "加入自選股「我的自選」" in x["changes"][0]["what"] and ids() == {"我的自選": ["9991"]}
    assert "「我的自選」已有 9991" in s.ask({"kind": "watch", "stock": "9991"}, status=422)
    put(("我的自選", ["9991", "9992", "9993"]), ("美股", ["ZZZZ"]))
    assert "「我的自選」、「美股」" in s.ask({"kind": "watch", "stock": "0099"}, status=422)
    s.do({"kind": "watch", "stock": "0099", "list": "美"})
    r = s.do({"kind": "watch", "stock": "9992", "remove": True})["id"]  # 只在一組裡，不用說哪一組
    assert ids() == {"我的自選": ["9991", "9993"], "美股": ["ZZZZ", "0099"]}
    s.c.put("/api/watchlists", json={"lists": [{"name": "我的自選", "ids": ["9991", "9993", "0099"]}, {"name": "美股", "ids": ["ZZZZ", "0099"]}]})
    s.undo(r)
    assert ids()["我的自選"] == ["9991", "9992", "9993", "0099"]  # 放回原本的位置，後來加的還在
    r = s.do({"kind": "watch", "stock": "9993", "list": "美股"})["id"]
    put(("我的自選", ["9991"]))
    assert "復原會蓋掉後來的修改" in s.undo(r, 409)
    s.c.post("/api/holdings", json={"stock_id": "9991", "shares": 1, "cost": 1, "bought_on": DAY})
    p = s.ask({"kind": "watch", "stock": "9992"}, areas=["holdings"])
    assert "warnings" not in p["changes"][0] and "cash" not in p


def test_split_and_transfer_match_the_site(s, tmp_path, monkeypatch):
    """網站的「記一筆」：分割存多出來的股數、轉入照填的均價。用講的要一模一樣。"""
    hid = s.hold("9991", 300, 80, "2025-12-01")
    s.c.put(f"/api/holdings/{hid}", json={"stock_id": "9991", "shares": 300, "cost": 80, "bought_on": "2025-12-01", "stop": 60, "note": ""})
    p = s.ask({"kind": "split", "stock": "9991", "ratio": 4, "date": DAY})["changes"][0]
    assert "300 股變為 1,200 股（1 股變 4 股）" in p["what"] and p["after"] == {"shares": 1200, "avg_cost": 20}
    assert "停損價 60 還是分割前的價位" in "".join(p["warnings"]) and "查無這檔尚未新增的股票分割" in "".join(p["warnings"])
    assert "現金" not in "".join(p["warnings"])  # 沒有錢進出
    s.do({"kind": "split", "stock": "9991", "shares": 1200, "date": DAY})
    assert "可能重複" in s.ask({"kind": "split", "stock": "9991", "ratio": 4, "date": DAY}, status=409)
    s.do({"kind": "transfer_in", "stock": "9991", "shares": 200, "price": 27, "date": DAY})
    assert s.held()["9991"] == (1400, 21)
    ids = ("id", "holding_id", "trade_id")
    said = world(*ids)
    e = db.get_engine(f"sqlite:///{tmp_path / 'other.sqlite'}")
    db.init_db(e)
    monkeypatch.setattr(api, "_engine", e)
    hid = s.hold("9991", 300, 80, "2025-12-01")
    s.c.put(f"/api/holdings/{hid}", json={"stock_id": "9991", "shares": 300, "cost": 80, "bought_on": "2025-12-01", "stop": 60, "note": ""})
    s.c.post(f"/api/holdings/{hid}/entries", json={"kind": "split", "date": DAY, "shares": 900})
    s.c.post(f"/api/holdings/{hid}/entries", json={"kind": "transfer_in", "date": DAY, "shares": 200, "price": 27})
    assert {**world(*ids), "watch": 0} == {**said, "watch": 0}


def test_split_uses_the_shares_of_that_day(s):
    """分割之後才買的不能再乘一次。"""
    hid = s.hold("9991", 100, 80, "2025-12-01")
    s.c.post(f"/api/holdings/{hid}/entries", json={"kind": "buy", "date": "2026-01-08", "shares": 50, "price": 20})
    x = s.ask({"kind": "split", "stock": "9991", "ratio": 4, "date": DAY})["changes"][0]
    assert "100 股變為 400 股" in x["what"] and x["after"]["shares"] == 450 and "之後增加的 50 股" in "".join(x["warnings"])
    x = s.ask({"kind": "split", "stock": "9991", "ratio": 1.01, "date": "2026-01-09"})["changes"][0]
    assert "150 股變為 151 股" in x["what"] and "不足 1 股的沒算" in "".join(x["warnings"])


def line(s, hid, kind, day, shares, price=None):
    r = s.c.post(f"/api/holdings/{hid}/entries", json={"kind": kind, "date": day, "shares": shares, "price": price, **({"fee": 0} if kind == "buy" else {})})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("how", [{"ratio": 4}, {"shares": 1370}])
def test_split_does_not_multiply_what_came_in_that_day(s, how):
    """分割那天開盤就是新價位：那天買的、轉入的、配到的照加；前一天的要乘，後一天的不乘。手算 300×4＋100＋50＋20＝1,370。"""
    hid = s.hold("9991", 200, 100, "2025-12-01")
    line(s, hid, "buy", "2026-01-02", 100, 100)
    for kind, n, px in (("buy", 60, 25), ("buy", 40, 25), ("transfer_in", 50, 25), ("stock_dividend", 20, None)):
        line(s, hid, kind, DAY, n, px)
    line(s, hid, "buy", "2026-01-08", 7, 25)
    x = s.do({"kind": "split", "stock": "9991", "date": DAY, **how})["changes"][0]
    assert "300 股變為 1,200 股（1 股變 4 股），加上當天增加的 170 股，合計 1,370 股" in x["what"]
    assert (x["before"]["shares"], x["after"]["shares"]) == (477, 1377)
    assert s.held()["9991"] == (1377, round((30000 + 157 * 25) / 1377, 4))


def test_split_total_that_forgot_that_day(s):
    """說的「一共」忘了算那天買的：會問，不會默默記。"""
    hid = s.hold("9991", 300, 100, "2025-12-01")
    line(s, hid, "buy", DAY, 100, 25)
    ask = lambda **k: s.ask({"kind": "split", "stock": "9991", "date": DAY, **k})["changes"][0]  # noqa: E731
    assert "有沒有包含當天增加的" in "".join(ask(shares=1200)["warnings"])
    assert "有沒有包含" not in "".join(ask(shares=1300)["warnings"])
    assert "分割前為 300 股，當天增加 100 股" in s.ask({"kind": "split", "stock": "9991", "date": DAY, "shares": 400}, status=422)


def test_split_same_day_agrees_with_the_reminder(s):
    """網站的提醒（splits.py）和用講的算出一樣的股數；記完就不再提醒。"""
    db.upsert(api._engine, db.corporate_actions, [{"stock_id": "9991", "date": DAY, "kind": "split", "before_price": 400.0, "after_price": 100.0}])
    db.upsert(api._engine, db.prices, [{"stock_id": "9991", "date": "2025-12-01", "open": 400.0, "high": 401.0, "low": 399.0, "close": 400.0}])
    hid = s.hold("9991", 300, 400, "2025-12-01")
    line(s, hid, "buy", DAY, 100, 100)
    assert api.split_due(api._engine)[hid]["shares"] == 1300
    x = s.do({"kind": "split", "stock": "9991", "ratio": 4})["changes"][0]
    assert x["after"] == {"shares": 1300, "avg_cost": 100} and "warnings" not in x and api.split_due(api._engine) == {}


@pytest.mark.parametrize("day", [DAY, "2026-01-08"])
def test_split_after_a_sale_is_already_recorded(s, day):
    """分割那天或之後的賣出先記了，那筆是用分割前的均價算賺賠：擋下來，照說的順序重記就會對。"""
    hid = s.hold("9991", 300, 100, "2025-12-01")
    line(s, hid, "buy", "2026-01-02", 100, 100)
    r = s.do({"kind": "sell", "stock": "9991", "shares": 100, "price": 30, "date": day})["id"]
    was = world()
    assert "請先復原或刪除那筆賣出" in s.ask({"kind": "split", "stock": "9991", "ratio": 4, "date": DAY}, status=422) and world() == was
    s.undo(r)
    s.do({"kind": "split", "stock": "9991", "ratio": 4, "date": DAY})
    x = s.do({"kind": "sell", "stock": "9991", "shares": 100, "price": 30, "date": day})["changes"][0]
    assert s.held()["9991"] == (1500, 25) and x["realized"]["pnl"] == round(500 - x["realized"]["fees"], 2)


def test_split_after_a_sale_without_lines(s):
    s.hold("9991", 300, 100, "2025-12-01")
    s.do({"kind": "sell", "stock": "9991", "shares": 100, "price": 30, "date": DAY})
    assert "請先復原或刪除那筆賣出" in s.ask({"kind": "split", "stock": "9991", "ratio": 4, "date": DAY}, status=422)
    assert "200 股變為 800 股" in s.ask({"kind": "split", "stock": "9991", "ratio": 4, "date": "2026-01-08"})["changes"][0]["what"]  # 分割前賣的不影響


def test_late_buy_from_before_the_split(s):
    """分割記完才補講分割前的買進：網站會照著重算，要說出來。"""
    s.hold("9991", 300, 100, "2025-12-01")
    s.do({"kind": "split", "stock": "9991", "ratio": 4, "date": DAY})
    warn = lambda day: "".join(s.ask({"kind": "buy", "stock": "9991", "shares": 100, "price": 100, "date": day})["changes"][0].get("warnings", []))  # noqa: E731
    assert "分割增加的股數會一起重算" in warn("2026-01-02") and "重算" not in warn(DAY)


def test_split_already_taken_care_of(s):
    """照券商改過、記過分割、分割後才買的：不用再記，也不會跳出一張看不懂的卡片。"""
    no = lambda sid="9991", **k: s.ask({"kind": "split", "stock": sid, "ratio": 4, "date": DAY, **k}, status=422)  # noqa: E731
    hid = s.hold("9991", 300, 100, "2025-12-01")
    line(s, hid, "buy", "2026-01-02", 100, 100)
    s.do({"kind": "match", "stock": "9991", "shares": 1600, "price": 25})
    assert "已經調整過股數、均價，不用再新增股票分割" in no() and "已經調整過股數、均價" in s.ask({"kind": "split", "stock": "9991", "shares": 6400, "date": DAY}, status=422)
    s.hold("9992", 300, 100)
    assert "已經是分割後的股數" in no("9992")
    line(s, s.hold("9993", 300, 100, "2025-12-01"), "split", "2026-01-08", 900)
    assert "已有股票分割紀錄" in no("9993") and "已有股票分割紀錄" in no("9993", date="2026-01-08", again=True)
    # 分割前照券商改過的，照樣可以記
    with api._engine.begin() as conn:
        conn.execute(db.holding_entries.update().where(db.holding_entries.c.kind == "match").values(date="2026-01-03", shares=500))
    assert "500 股變為 2,000 股" in s.ask({"kind": "split", "stock": "9991", "ratio": 4, "date": DAY})["changes"][0]["what"]


def test_split_the_site_already_noticed(s):
    """網站看得到的分割：不用說日期，股數不一樣會提醒；記完就不再提醒。"""
    db.upsert(api._engine, db.corporate_actions, [{"stock_id": "9991", "date": DAY, "kind": "split", "before_price": 400.0, "after_price": 100.0}])
    s.hold("9991", 300, 400, "2025-12-01")
    db.upsert(api._engine, db.prices, [{"stock_id": "9991", "date": "2025-12-01", "open": 400.0, "high": 401.0, "low": 399.0, "close": 400.0}])
    x = s.ask({"kind": "split", "stock": "9991", "ratio": 4})["changes"][0]
    assert f"日期 {DAY}" in x["what"] and "warnings" not in x
    assert "分割後為 1,200 股，請和券商核對" in "".join(s.ask({"kind": "split", "stock": "9991", "shares": 1100})["changes"][0]["warnings"])
    s.do({"kind": "split", "stock": "9991", "ratio": 4})
    assert api.split_due(api._engine) == {}


def test_transfer_without_a_price(s):
    s.hold("9991", 300, 80)
    x = s.do({"kind": "transfer_in", "stock": "9991", "shares": 100, "date": DAY})["changes"][0]
    assert x["after"] == {"shares": 400, "avg_cost": None} and "均價和損益暫時算不出來" in x["warnings"][0]
    x = s.do({"kind": "transfer_in", "stock": "9992", "shares": 7, "date": DAY})["changes"][0]
    assert x["what"].startswith("匯入 9992") and s.held()["9992"] == (7, None) and money.last_trade(api._engine) is None


def test_undo_in_order(m):
    m.hold("9991", 300, 80)
    was, a = world(), m.do(BUY)["id"]
    b = m.do({**BUY, "shares": 7})["id"]
    assert "之後又改過" in m.undo(a, 409)
    m.undo(b)
    m.undo(a)
    assert world() == was


def test_undo_never_overwrites_later_edits(m):
    hid = m.hold("9991", 300, 80)
    r, c = m.do(BUY)["id"], m.do({"kind": "cash", "bank": "乙", "amount": 1})["id"]
    m.c.put(f"/api/holdings/{hid}", json={"stock_id": "9991", "shares": 400, "cost": 85, "bought_on": DAY, "stop": 70, "note": ""})
    x = m.c.get("/api/money").json()
    x["cash"][2]["amount"] = 5
    m.c.put("/api/money", json={k: x[k] for k in ("cash", "loans", "lines", "rev")})
    was = world()
    assert "復原會蓋掉後來的修改" in m.undo(r, 409) and "復原會蓋掉後來的修改" in m.undo(c, 409)
    assert world() == was


def test_undo_cash_keeps_other_banks(m):
    r = m.do({"kind": "cash", "bank": "乙", "amount": 1})["id"]
    m.do({"kind": "cash", "bank": "甲", "ccy": "USD", "amount": 60})
    m.undo(r)
    assert [c["amount"] for c in m.c.get("/api/money").json()["cash"]] == [100000, 60, 7000]


def test_undo_drops_the_wrong_days_from_the_chart(m, monkeypatch):
    """淨資產變化圖：記錯到復原之間的那幾天拿掉；之前的、記錯之前當天就記好的留著。先說清楚。不影響總數的（配息）不動。"""
    m.hold("9991", 300, 80)
    now = voice.today()
    log = lambda: [(d["day"], d["cash"]) for d in m.c.get("/api/money/log").json()["days"]]  # noqa: E731
    note = lambda day, cash: money.note_day(api._engine, day, money.DayIn(  # noqa: E731
        tw=1, us=0, cash=cash, debt=0, exposure=1, rev=money.saved(api._engine)["rev"]))
    note("2026-01-01", 1)
    note(now, 2)
    div = m.do({"kind": "cash_dividend", "stock": "9991", "amount": 5, "date": DAY})["id"]
    bad = m.do({"kind": "cash", "bank": "乙", "amount": 1})["id"]
    note(now, 3)
    note("2099-01-01", 4)
    m.undo(div)
    assert log() == [("2026-01-01", 1), (now, 3), ("2099-01-01", 4)]
    p = m.c.post("/api/voice/prepare-undo", json={"id": bad, "areas": BOTH}).json()
    assert "自 2099-01-01 起的 1 筆" in "".join(p["changes"][0]["warnings"]) and len(log()) == 3  # 還沒說對，什麼都沒動
    m.yes(p["id"])
    assert log() == [("2026-01-01", 1), (now, 2)]


def test_undo_one_of_two_new_stocks(s):
    """同一天買兩檔新的，復原先買的：另一檔還在，「記過買賣」的日子不能跟著不見。"""
    a = s.do({"kind": "buy", "stock": "9991", "shares": 1, "price": 100, "date": DAY})["id"]
    b = s.do({"kind": "buy", "stock": "9992", "shares": 1, "price": 100, "date": DAY})["id"]
    s.undo(a)
    assert money.last_trade(api._engine) == DAY
    s.undo(b)


def test_undo_two_new_banks_in_any_order(s):
    a, b = (s.do({"kind": "cash", "bank": k, "amount": 5, "new": True})["id"] for k in ("甲銀行", "乙銀行"))
    s.undo(a)
    s.undo(b)
    assert s.c.get("/api/money").json()["cash"] is None  # 還沒填
    s.c.put("/api/money", json={"cash": [], "loans": [], "rev": s.c.get("/api/money").json()["rev"]})
    s.undo(s.do({"kind": "cash", "bank": "甲銀行", "amount": 5, "new": True})["id"])
    assert s.c.get("/api/money").json()["cash"] == []  # 本來就說沒有


def test_first_save_at_the_same_moment(s, monkeypatch):
    """第一次填、網站剛好也在存：說沒有寫，不是當掉。"""
    def late(e, body):
        raise money.Stale
    p = s.ask({"kind": "cash", "bank": "甲銀行", "amount": 5, "new": True})
    monkeypatch.setattr(money, "write", late)
    assert "沒有儲存" in s.yes(p["id"], 409)


def test_confirm_after_undo_does_not_write_again(s):
    s.hold("9991", 300, 80)
    p = s.ask(BUY)
    s.undo(s.yes(p["id"])["id"])
    assert "已復原" in s.yes(p["id"], 409) and s.held()["9991"][0] == 300


# ---------- 權限、隱私 ----------

def test_only_what_the_connection_opened(m):
    m.hold("9991", 300, 80)
    cash = {"kind": "cash", "bank": "不存在", "amount": 1}
    d = m.ask(BUY, cash, status=403, areas=["holdings"])
    assert "沒有開放這項功能" in d and "甲銀行" not in d  # 沒開放就連銀行名字也不說
    assert "9991" not in m.ask({**SELL, "stock": "x"}, status=403, areas=["money"])
    m.ask(BUY, status=403, areas=[])
    p = m.ask({"kind": "cash", "bank": "乙", "amount": 1})
    assert m.log("holdings") == {"latest": None, "records": []}
    rid = m.yes(p["id"])["id"]
    r = m.c.post("/api/voice/prepare-undo", json={"id": rid, "areas": ["holdings"]})
    assert r.status_code == 403 and m.log("holdings")["records"] == []


def test_log_has_no_cash_amounts(m):
    m.do({"kind": "cash", "bank": "乙", "amount": 4321}, {"kind": "loan", "bank": "丙", "amount": 54321})
    t = json.dumps(m.log(), ensure_ascii=False)
    assert "修改 乙商業銀行 的台幣現金" in t and "修改 丙銀行 的信貸" in t
    assert not any(n in t for n in ("4321", "4,321", "54,321", "7000", "7,000"))


def test_old_records_go_away_even_if_you_never_speak_again(m):
    """90 天到了，打開網站就會刪；拿掉的銀行不會一直留在紀錄裡。"""
    m.do({"kind": "cash", "bank": "乙", "remove": True})
    age = lambda days: update(voice.voice_changes).values(at=voice.time.time() - days * 86400)  # noqa: E731
    with api._engine.begin() as conn:
        conn.execute(age(89))
    assert m.waiting() is None and len(rows(voice.voice_changes)) == 1
    with api._engine.begin() as conn:
        conn.execute(age(91))
    assert m.waiting() is None and rows(voice.voice_changes) == []


def test_never_in_the_public_backup(m):
    m.do({"kind": "cash", "bank": "乙", "amount": 7654321})
    t = json.dumps(backup.export(api._engine), ensure_ascii=False)
    assert "7654321" not in t and "7,654,321" not in t and "乙商業銀行" not in t and "voice_changes" not in t


def test_phone_hears_about_it_without_numbers(m, monkeypatch):
    sent = []
    monkeypatch.setattr(push, "subs", lambda e: [{"endpoint": "https://push.example/1", "keys": {}}])
    monkeypatch.setattr(push, "send", lambda e, title, body, url="/": sent.append(title + body))
    m.hold("9991", 300, 80)
    p = m.ask(BUY, {"kind": "cash", "bank": "乙", "amount": 4321})
    assert p["phone"] is True and len(sent) == 1 and "將變更持股、資產資料" in sent[0] and "「取消」" in sent[0] and not any(x in sent[0] for x in ("4321", "4,321", "乙", "9991", "100"))
    m.yes(p["id"])
    assert len(sent) == 1  # 自己按的，不用再通知一次


def test_push_failure_does_not_matter(s, monkeypatch):
    monkeypatch.setattr(push, "subs", lambda e: 1 / 0)
    assert s.ask({"kind": "buy", "stock": "9991", "shares": 1, "price": 100, "date": DAY})["phone"] is False
    s.yes(s.waiting()["id"])
    assert s.held()["9991"] == (1, 101)  # 零股手續費最低 1 元


def test_needs_key(s, monkeypatch):
    monkeypatch.setenv("API_KEY", "k")
    for method, path in (("post", "prepare"), ("post", "prepare-undo"), ("post", "confirm"), ("post", "drop"), ("get", "log"), ("get", "waiting")):
        assert getattr(s.c, method)(f"/api/voice/{path}").status_code == 401


def test_daily_limit(s, monkeypatch):
    monkeypatch.setattr(voice, "MAX_A_DAY", 2)
    s.hold("9991", 300, 80)
    rid = s.do(BUY)["id"]
    s.ask({**BUY, "shares": 5})
    assert "次數已達上限" in s.ask({**BUY, "shares": 6}, status=429)
    s.undo(rid)  # 次數用完也要能復原，復原另外算
    assert s.held()["9991"][0] == 300
