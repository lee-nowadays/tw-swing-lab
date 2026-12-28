"""在網站上直接講一句（POST /api/voice/say）：聽懂 → 試算 → 按了才寫 → 復原。股票、銀行、數字都是編的。"""

import re

import pytest
from sqlalchemy import select

from test_voice import DAY, Site, s, world  # noqa: F401 s 是 fixture
from twswing.web import api, backup, db, money, push, voice

SAID = "1月5號買了 9991 一百股，一百塊"


@pytest.fixture(autouse=True)
def fixed_day(monkeypatch):
    """今天固定成 2026-01-06（週二），「昨天」「1月5號」才對得到假的行情。"""
    monkeypatch.setattr(voice, "today", lambda: "2026-01-06")


def bank(s: Site, *rows, loans=()):  # noqa: F811
    rev = s.c.get("/api/money").json()["rev"]
    r = s.c.put("/api/money", json={"cash": [{"bank": b, "amount": a, "on": DAY, **({"ccy": c[0]} if c else {})} for b, a, *c in rows], "loans": list(loans), "rev": rev})
    assert r.status_code == 200, r.text


def say(s, text, status=200, **kw):  # noqa: F811
    r = s.c.post("/api/voice/say", json={"text": text, **kw})
    assert r.status_code == status, r.text
    return r.json() if status == 200 else r.json()["detail"]


def test_say_then_press(s):  # noqa: F811
    s.hold("9991", 300, 80)
    was = world()
    r = say(s, SAID)
    assert r == {"id": s.waiting()["id"]} and world() == was  # 還沒寫；沒填過現金就不問哪一家
    x = s.waiting()["changes"][0]
    assert "買進 9991 測試甲 100 股，每股 100 元" in x["what"] and DAY in x["what"]
    assert (x["before"], x["after"]) == ({"shares": 300, "avg_cost": 80}, {"shares": 400, "avg_cost": 85})
    assert s.yes(r["id"])["saved"] and s.yes(r["id"])["already"]
    assert s.held()["9991"] == (400, 85)
    say(s, "復原剛剛那筆")
    assert s.waiting()["undo"] is True and s.held()["9991"] == (400, 85)
    s.yes(s.waiting()["id"])
    assert world() == was


def test_same_as_claude(s):  # noqa: F811
    """同一件事，從 Claude 準備和在網站上講，看到的一樣。"""
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    a = s.ask({"kind": "buy", "stock": "測試甲", "shares": 100, "price": 100, "date": DAY}, {"kind": "cash", "bank": "甲銀行", "delta": -10000})["changes"]
    say(s, "1月5號買了測試甲一百股一百塊，甲銀行扣一萬")
    assert s.waiting()["changes"] == a


def test_not_heard_changes_nothing(s):  # noqa: F811
    s.hold("9991", 300, 80)
    first = say(s, SAID)
    was = world()
    assert "還缺成交價" in say(s, "買了 9991 一百股", 422)
    assert "網站找不到「測試丁」" in say(s, "買了測試丁一百股八十九塊", 422)
    assert "持倉裡沒有" in say(s, "1月5號賣了9992一百股一百塊", 422)
    assert "作廢" not in str(s.waiting()) and s.waiting()["id"] == first["id"]  # 沒聽懂的不會把前一份弄丟
    assert world() == was


@pytest.mark.parametrize("text,kw", [("x" * 301, {}), ("買了 9991 一百股 一百塊", {"ccy": "EUR"})])
def test_bad_request(s, text, kw):  # noqa: F811
    assert s.c.post("/api/voice/say", json={"text": text, **kw}).status_code == 422


def test_huge_number(s):  # noqa: F811
    assert "不合理" in say(s, "買了9991一百股 九億塊", 422)


def test_pick_a_bank(s):  # noqa: F811
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000), ("乙銀行", 30000), ("丙銀行", 100, "USD"))
    r = say(s, SAID)
    assert r["way"] == "out" and [b["bank"] for b in r["banks"]] == ["甲銀行", "乙銀行"]  # 台股不列美元帳戶
    r2 = say(s, SAID, **r["banks"][1])
    assert "banks" not in r2 and s.waiting()["id"] == r2["id"]
    c = s.waiting()["changes"][1]
    assert (c["before"], c["after"]) == ({"amount": 30000}, {"amount": 20000}) and any("還沒算手續費" in w for w in c["warnings"])
    assert "作廢" in s.yes(r["id"], 409)
    s.yes(r2["id"])
    assert s.held()["9991"] == (400, 85) and world()["unsettled"] is None  # 買賣和現金一起講的，資產頁不再問
    assert "不用再選銀行" in say(s, "甲銀行扣五千", 422, bank="甲銀行", ccy="TWD")
    assert "不用再選銀行" in say(s, SAID + "，甲銀行扣一萬", 422, bank="甲銀行", ccy="TWD")


def test_sale_and_dividend_go_in(s):  # noqa: F811
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    assert say(s, "1月5號賣了9991一百股一百塊")["way"] == "in"
    assert say(s, "9991配息三千塊")["way"] == "in"
    say(s, "9991配息三千塊進甲銀行")
    s.yes(s.waiting()["id"])
    assert world()["cash"][0]["amount"] == 53000


def test_said_twice_asks_first(s):  # noqa: F811
    s.hold("9991", 300, 80)
    s.yes(say(s, SAID)["id"])
    r = say(s, SAID)
    assert r["id"] is None and "可能記過了" in r["again"] and s.waiting() is None and s.held()["9991"][0] == 400
    s.yes(say(s, SAID, again=True)["id"])
    assert s.held()["9991"][0] == 500


def test_undo_by_number_and_nothing_to_undo(s):  # noqa: F811
    assert "沒有可以復原的" in say(s, "復原剛剛那筆", 422)
    s.hold("9991", 300, 80)
    was = world()
    a = say(s, SAID)["id"]
    s.yes(a)
    b = say(s, "9991 停損設七十")["id"]
    s.yes(b)
    s.yes(say(s, "復原剛剛那筆")["id"])
    s.yes(say(s, "復原剛剛那筆")["id"])  # 接著再說一次：再往前一筆，不是把復原又復原
    assert world() == was
    assert "已經復原過" in say(s, f"復原第 {a} 筆", 409)
    assert "沒有這一筆" in say(s, "復原第 999 筆", 404)


def test_changed_in_between(s):  # noqa: F811
    hid = s.hold("9991", 300, 80)
    r = say(s, SAID)
    s.c.put(f"/api/holdings/{hid}/match", json={"shares": 7, "cost": 80})
    detail = s.yes(r["id"], 409)
    assert "沒有寫" in detail and "Claude" not in detail


def test_no_push_and_not_counted(s, monkeypatch):  # noqa: F811
    """人就在網站上，不用再推到手機；也不會把 Claude 一天的次數用掉、不會被它擋住。"""
    s.hold("9991", 300, 80)
    sent = []
    monkeypatch.setattr(push, "subs", lambda e: [{"endpoint": "x"}])
    monkeypatch.setattr(push, "send", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(voice, "MAX_A_DAY", 2)
    for _ in range(5):
        say(s, SAID)
    assert sent == []
    s.ask({"kind": "stop", "stock": "9991", "price": 70})
    s.ask({"kind": "stop", "stock": "9991", "price": 71})
    assert "太多次" in s.ask({"kind": "stop", "stock": "9991", "price": 72}, status=429)
    assert say(s, SAID)["id"] and len(sent) == 2


def test_what_was_said_is_not_kept(s):  # noqa: F811
    """那句話本身不存；記下來的跟 Claude 準備的一樣，也不進每天的備份。"""
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    say(s, "1月5號買了9991一百股一百塊，甲銀行扣一萬")
    with api._engine.connect() as conn:
        r = dict(conn.execute(select(voice.voice_changes)).mappings().one())
    assert "一百股" not in str(r) and "voice_changes" not in [t.name for t in backup.USER_TABLES]


def test_needs_password(s, monkeypatch):  # noqa: F811
    monkeypatch.setenv("API_KEY", "k")
    assert s.c.post("/api/voice/say", json={"text": SAID}).status_code == 401
    assert s.c.post("/api/voice/say", json={"text": SAID}, headers={"x-api-key": "k"}).status_code == 200


def test_names_on_the_site(s):  # noqa: F811
    """認名字用網站現在有的：全部股票、手上的、資產頁的銀行、自選股的組。"""
    bank(s, ("測試郵局", 100), loans=[{"bank": "測試信貸銀行", "left": 9000, "on": DAY}])
    s.hold("9992", 100, 50)
    with api._engine.connect() as conn:
        w = voice.world(conn)
    assert w.names["測試甲"] == "9991" and w.held == {"9992": 100} and w.banks == ["測試郵局", "測試信貸銀行"] and w.lists == ["我的自選"]
    for text, want in (("測試乙二買了十股一百塊", "9993 測試乙二"), ("測試郵局存五百", "測試郵局"), ("測試信貸銀行信貸還剩八千", "測試信貸銀行"), ("買了ZZZZ 3股 五塊美元", "ZZZZ 假美股"), ("9992全部賣掉一百塊", "100 股")):
        say(s, text)
        assert want in re.sub(r"\s+", " ", s.waiting()["changes"][0]["what"]), text


def test_nickname_is_said_out_loud(s):  # noqa: F811
    db.upsert(api._engine, db.stocks, [{"stock_id": "0050", "name": "元大台灣50"}])
    say(s, "買了五零一股八十九塊")
    x = s.waiting()["changes"][0]
    assert "0050 元大台灣50 1 股" in x["what"] and any("五零" in w for w in x["warnings"])


def test_everything_in_one_breath(s):  # noqa: F811
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000), ("乙銀行", 30000), loans=[{"bank": "丙銀行", "left": 9000, "on": DAY}])
    was = world()
    say(s, "1月5號買了9991一百股一百塊甲銀行扣一萬乙銀行現金改成四萬丙銀行信貸還剩八千九")
    assert len(s.waiting()["changes"]) == 4
    rid = s.waiting()["id"]
    s.yes(rid)
    assert (s.held()["9991"], [c["amount"] for c in world()["cash"]], world()["loans"][0]["left"]) == ((400, 85), [40000, 40000], 8900)
    say(s, f"復原第 {rid} 筆")
    s.yes(s.waiting()["id"])
    assert world() == was and money.saved(api._engine)["cash"][0]["amount"] == 50000
