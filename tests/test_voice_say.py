"""在網站上直接講一句（POST /api/voice/say）：聽懂 → 試算 → 按了才寫 → 復原。股票、銀行、數字都是編的。"""

import re

import pytest
from sqlalchemy import select

from hc_holdings_helper import PG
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
    assert r == {"id": s.waiting()["id"]} and "banks" not in s.waiting() and world() == was  # 還沒寫；沒填過現金就不問哪一家
    x = s.waiting()["changes"][0]
    assert "買進 9991 測試甲 100 股，每股 100 元" in x["what"] and DAY in x["what"]
    assert (x["before"], x["after"]) == ({"shares": 300, "avg_cost": 80}, {"shares": 400, "avg_cost": 85.02})
    assert s.yes(r["id"])["saved"] and s.yes(r["id"])["already"]
    assert s.held()["9991"] == (400, 85.02)
    say(s, "復原剛剛那筆")
    assert s.waiting()["undo"] is True and s.held()["9991"] == (400, 85.02)
    s.yes(s.waiting()["id"])
    assert world() == was


def test_first_buy_of_a_stock_said_twice(s):  # noqa: F811
    """新的一檔：登記的均價加了手續費，再講一次一樣的還是認得出來。"""
    s.yes(say(s, SAID)["id"])
    assert s.held()["9991"] == (100, 100.08)
    assert say(s, SAID)["n"] == 0


def test_same_as_claude(s):  # noqa: F811
    """同一件事，從 Claude 準備和在網站上講，看到的一樣。"""
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    a = s.ask({"kind": "buy", "stock": "測試甲", "shares": 100, "price": 100, "date": DAY}, {"kind": "cash", "bank": "甲銀行", "delta": -10000})["changes"]
    s.c.post("/api/voice/drop", json={"id": s.waiting()["id"]})
    say(s, "1月5號買了測試甲一百股一百塊，甲銀行扣一萬")
    assert s.waiting()["changes"] == a


def test_not_heard_changes_nothing(s):  # noqa: F811
    s.hold("9991", 300, 80)
    first = say(s, SAID)
    was = world()
    assert "請說每股成交價" in say(s, "買了 9991 一百股", 422)
    assert "查無「查無丁」" in say(s, "買了查無丁一百股八十九塊", 422)
    assert "持股中沒有" in say(s, "1月5號賣了9992一百股一百塊", 422)
    assert "失效" not in str(s.waiting()) and s.waiting()["id"] == first["id"]  # 沒聽懂的不會把前一份弄丟
    assert world() == was


@pytest.mark.parametrize("text,kw", [("x" * 301, {}), ("買了 9991 一百股 一百塊", {"ccy": "EUR"})])
def test_bad_request(s, text, kw):  # noqa: F811
    assert s.c.post("/api/voice/say", json={"text": text, **kw}).status_code == 422


def test_huge_number(s):  # noqa: F811
    assert "數字太大" in say(s, "買了9991一百股 九億塊", 422)


def pick(s, rid, bank, status=200):  # noqa: F811
    r = s.c.post("/api/voice/bank", json={"id": rid, "bank": bank})
    assert r.status_code == status, r.text
    return r.json()["id"] if status == 200 else r.json()["detail"]


def test_pick_a_bank(s):  # noqa: F811
    db.upsert(api._engine, db.stocks, [{"stock_id": "0050", "name": "元大台灣50"}])
    s.hold("0050", 300, 80)
    bank(s, ("甲銀行", 5000), ("乙銀行", 30000), ("丙銀行", 100, "USD"))
    rid = say(s, "昨天買了五零一百股一百塊")["id"]
    w = s.waiting()
    assert (w["way"], w["banks"]) == ("out", ["甲銀行", "乙銀行"])  # 台股不列美元帳戶
    assert "餘額會變成負的" in pick(s, rid, "甲銀行", 422)
    assert s.waiting()["id"] == rid and s.waiting()["banks"]  # 餘額不夠：原來那份還在，可以改選別家
    assert "不用選這家銀行" in pick(s, rid, "丙銀行", 422)
    new = pick(s, rid, "乙銀行")
    w = s.waiting()
    assert w["id"] == new and "banks" not in w
    first, c = w["changes"]
    assert any("五零" in x for x in first["warnings"]) and not any("未更新現金" in x or "前一筆" in x for x in first["warnings"]) and DAY in first["what"]
    assert (c["before"], c["after"]) == ({"amount": 30000}, {"amount": 20000}) and any("未含手續費" in x for x in c["warnings"])
    assert "已失效" in s.yes(rid, 409) and "已失效" in pick(s, rid, "乙銀行", 409)
    s.yes(new)
    assert s.held()["0050"] == (400, 85.02) and world()["unsettled"] is None  # 買賣和現金一起講的，資產頁不再問


def test_only_what_was_said_here_asks_which_bank(s):  # noqa: F811
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    s.ask({"kind": "buy", "stock": "9991", "shares": 100, "price": 100, "date": DAY})
    assert "banks" not in s.waiting()  # Claude 準備的：它自己會問
    for text in ("甲銀行扣五千", SAID + "，甲銀行扣一萬", "9991 停損設七十"):
        say(s, text)
        assert "banks" not in s.waiting(), text


def test_sale_and_dividend_go_in(s):  # noqa: F811
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    say(s, "1月5號賣了9991一百股一百塊")
    assert s.waiting()["way"] == "in"
    pick(s, say(s, "9991配息三千塊")["id"], "甲銀行")
    assert "手續費" not in str(s.waiting()["changes"])
    s.yes(s.waiting()["id"])
    assert world()["cash"][0]["amount"] == 53000


def test_the_one_before_is_not_lost_quietly(s):  # noqa: F811
    """連著講兩件，第一件還沒按：第二張卡要說第一件不會寫。Claude 準備的那份也一樣。"""
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    say(s, SAID)
    say(s, "甲銀行存五千")
    w = s.waiting()["changes"][0]["warnings"]
    assert any("前一筆沒有按確認，不會儲存" in x and "9991" in x for x in w)
    s.ask({"kind": "stop", "stock": "9991", "price": 70})
    say(s, SAID)
    assert any("停損價" in x and "不會儲存" in x for x in s.waiting()["changes"][0]["warnings"])
    s.c.post("/api/voice/drop", json={"id": s.waiting()["id"]})
    say(s, SAID)
    assert "不會儲存" not in str(s.waiting())


def test_total_said_as_price(s):  # noqa: F811
    s.hold("9991", 300, 80)
    assert "如果說的是總金額" in say(s, "1月5號買了9991一張十萬塊", 422)
    assert "如果說的是總金額" in say(s, "1月5號賣了9991一百股一萬塊", 422)
    for text in ("登記9992一張均價十萬塊", "9991照券商改成一千股，均價十萬塊", "1月5號轉入9991一張，均價十萬塊"):
        assert "如果說的是總金額" in say(s, text, 422), text
    say(s, "1月5號賣了9991一百股十塊")  # 差很多、但不像總價：不擋，照樣提醒
    assert any("成交價 10 不在此範圍" in x for x in s.waiting()["changes"][0]["warnings"])


def test_no_recent_price_does_not_block(s):  # noqa: F811
    """網站沒有行情（新上市、美股沒收錄）或行情太舊，不能拿來擋。"""
    with api._engine.begin() as conn:
        conn.execute(db.prices.insert().values(stock_id="9993", date="2025-11-03", open=100.0, high=100.0, low=100.0, close=100.0))
    for text in ("1月5號買了測試乙二一百股一萬塊", "1月5號買了ZZZZ 10股五百塊美元"):
        say(s, text)
        assert any("無法核對成交價" in x for x in s.waiting()["changes"][0]["warnings"]), text


def test_pick_a_bank_with_other_things(s):  # noqa: F811
    """同一句還有停損、信貸：選了銀行，那些都還在；寫好之後一次復原全部。"""
    s.hold("9991", 300, 80)
    bank(s, ("甲", 50000), ("甲銀行", 30000), loans=[{"bank": "丙銀行", "left": 9000, "on": DAY}])
    was = world()
    rid = say(s, SAID + "，9991 停損設七十，丙銀行信貸還剩八千九")["id"]
    assert s.waiting()["banks"] == ["甲", "甲銀行"]  # 名字很像的兩家，選哪一家就是哪一家
    new = pick(s, rid, "甲銀行")
    assert len(s.waiting()["changes"]) == 4
    s.yes(new)
    assert [c["amount"] for c in world()["cash"]] == [50000, 20000] and world()["loans"][0]["left"] == 8900 and s.held()["9991"] == (400, 85.02)
    assert "先前已儲存" in pick(s, new, "甲", 409)
    say(s, f"復原第 {new} 筆")
    s.yes(s.waiting()["id"])
    assert world() == was
    assert "復原" in pick(s, new, "甲", 409)


def test_same_bank_twice_in_one_breath(s):  # noqa: F811
    """每一筆各說一次「甲銀行」：依序算，復原也倒著一筆一筆還。"""
    s.hold("9991", 300, 80, "2025-06-02")  # 跟這次不同天：同一天的話，最近買進日復原時故意留著（undo_last_buy）
    bank(s, ("甲銀行", 50000))
    was = world()
    rid = say(s, "1月5號買了9991一百股一百塊從甲銀行扣，買了9992一百股一百塊從甲銀行扣，甲銀行存五千")["id"]
    assert [c["after"].get("amount") for c in s.waiting()["changes"]] == [None, 40000, None, 30000, 35000]
    s.yes(rid)
    assert world()["cash"][0]["amount"] == 35000
    s.yes(say(s, "復原剛剛那筆")["id"])
    assert world() == was


def test_pick_a_bank_twice_asks_first(s):  # noqa: F811
    """買賣說過是真的又有一筆，選了銀行也不會再問那一項；那家剛剛扣過一樣的，要問。"""
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    s.yes(pick(s, say(s, SAID)["id"], "甲銀行"))
    assert say(s, SAID)["n"] == 0
    rid = say(s, SAID, again=[0])["id"]
    r = s.c.post("/api/voice/bank", json={"id": rid, "bank": "甲銀行"}).json()
    assert r["id"] is None and r["n"] == 1 and "可能重複" in r["again"] and s.waiting()["id"] == rid
    r = s.c.post("/api/voice/bank", json={"id": rid, "bank": "甲銀行", "again": [1]}).json()
    s.yes(r["id"])
    assert world()["cash"][0]["amount"] == 30000 and s.held()["9991"][0] == 500


def test_said_broker_then_picked_a_bank(s):  # noqa: F811
    """「用甲銀行買」說的是在哪裡買，現金沒動；之後選了銀行，那句提醒就不對了。"""
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    rid = say(s, "1月5號用甲銀行買了9991一百股一百塊")["id"]
    assert "的現金未修改" in str(s.waiting()["changes"])
    pick(s, rid, "甲銀行")
    assert "未修改" not in str(s.waiting()["changes"])


def test_drop_says_if_it_was_already_written(s):  # noqa: F811
    s.hold("9991", 300, 80)
    drop = lambda i: s.c.post("/api/voice/drop", json={"id": i}).json()  # noqa: E731
    a = say(s, SAID)["id"]
    s.yes(a)
    assert drop(a) == {"dropped": False, "saved": True} and s.held()["9991"][0] == 400
    b = say(s, "9991 停損設七十")["id"]
    assert drop(b) == {"dropped": True, "saved": False} and drop(b) == {"dropped": False, "saved": False}


def test_said_twice_asks_first(s):  # noqa: F811
    s.hold("9991", 300, 80)
    s.hold("9992", 300, 80)
    both = SAID + "，1月5號買了 9992 一百股，一百塊"
    s.yes(say(s, both)["id"])
    r = say(s, both)
    assert r["id"] is None and r["n"] == 0 and "可能重複" in r["again"] and s.waiting() is None and s.held()["9991"][0] == 400
    r = say(s, both, again=[0])  # 只放行說過的那一項，另一項也重複要再問
    assert r["id"] is None and r["n"] == 1 and "9992" in r["again"]
    s.yes(say(s, both, again=[0, 1])["id"])
    assert s.held()["9991"][0] == s.held()["9992"][0] == 500


def test_undo_by_number_and_nothing_to_undo(s):  # noqa: F811
    assert "沒有可復原的" in say(s, "復原剛剛那筆", 422)
    s.hold("9991", 300, 80)
    was = world()
    a = say(s, SAID)["id"]
    s.yes(a)
    b = say(s, "9991 停損設七十")["id"]
    s.yes(b)
    s.yes(say(s, "復原剛剛那筆")["id"])
    s.yes(say(s, "復原剛剛那筆")["id"])  # 接著再說一次：再往前一筆，不是把復原又復原
    assert world() == was
    assert "這筆已復原" in say(s, f"復原第 {a} 筆", 409)
    assert "查無這筆紀錄" in say(s, "復原第 999 筆", 404)


def test_changed_in_between(s):  # noqa: F811
    hid = s.hold("9991", 300, 80)
    r = say(s, SAID)
    s.c.put(f"/api/holdings/{hid}/match", json={"shares": 7, "cost": 80})
    detail = s.yes(r["id"], 409)
    assert "沒有儲存" in detail and "Claude" not in detail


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
    assert "次數已達上限" in s.ask({"kind": "stop", "stock": "9991", "price": 72}, status=429)
    assert say(s, SAID)["id"] and len(sent) == 2


def test_what_was_said_is_not_kept(s):  # noqa: F811
    """那句話本身不存；記下來的跟 Claude 準備的一樣，也不進每天的備份。"""
    s.hold("9991", 300, 80)
    bank(s, ("甲銀行", 50000))
    say(s, "1月5號買了9991一百股一百塊，甲銀行扣一萬")
    with api._engine.connect() as conn:
        r = dict(conn.execute(select(voice.voice_changes)).mappings().one())
    assert "一百股" not in str(r) and "voice_changes" not in str(backup.USER_TABLES)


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
    assert (s.held()["9991"], [c["amount"] for c in world()["cash"]], world()["loans"][0]["left"]) == ((400, 85.02), [40000, 40000], 8900)
    say(s, f"復原第 {rid} 筆")
    s.yes(s.waiting()["id"])
    assert world() == was and money.saved(api._engine)["cash"][0]["amount"] == 50000


@pytest.mark.skipif(not PG, reason="同時準備要用 Postgres 才測得出來")
def test_two_at_once_leaves_one_waiting(s):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor

    s.hold("9991", 300, 80)
    for _ in range(10):
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda n: say(s, f"9991 停損設{n}塊"), (71, 72, 73, 74)))
        with api._engine.connect() as conn:
            assert len(conn.execute(select(voice.voice_changes.c.id).where(voice.voice_changes.c.status == "pending")).all()) == 1
