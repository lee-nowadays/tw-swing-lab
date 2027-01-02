"""手機推播（web/push）：金鑰、訂閱、哪些變動要推、同一天不重推、404／410 自動刪訂閱。需要 sqlalchemy（CI 跑）。"""

import pytest

from twswing.web import db, push


@pytest.fixture()
def eng(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'p.sqlite'}")
    db.init_db(e)
    return e


SUB = {"endpoint": "https://push.example.com/abc", "keys": {"p256dh": "k", "auth": "a"}}


def test_vapid_made_once_and_kept(eng):
    v = push.vapid(eng)
    assert v["public"] and "PRIVATE KEY" in v["private"]
    assert push.vapid(eng) == v
    assert len(push._b64(b"x" * 65)) == 87  # 未壓縮公鑰 65 bytes → base64url 87 字


def test_subscribe_dedupes_and_validates(eng):
    assert push.subscribe(eng, SUB, "iPhone") == 1
    assert push.subscribe(eng, SUB, "iPhone") == 1
    with pytest.raises(ValueError):
        push.subscribe(eng, {"endpoint": "http://x", "keys": {}})
    assert push.unsubscribe(eng, SUB["endpoint"]) == 0


def test_send_removes_gone_and_counts(eng):
    push.subscribe(eng, SUB)
    push.subscribe(eng, {**SUB, "endpoint": "https://push.example.com/gone"})
    codes = {"https://push.example.com/abc": 201, "https://push.example.com/gone": 410}
    r = push.send(eng, "t", "b", sender=lambda s, payload, v: codes[s["endpoint"]])
    assert r == {"sent": 1, "failed": 0, "removed": 1}
    assert [s["endpoint"] for s in push.subs(eng)] == ["https://push.example.com/abc"]


def test_tw_changes_only_on_light_or_rule_change():
    prev = {"light": "yellow", "detail": {"etf_target": "0050"}}
    assert push.tw_changes(None, prev) == []
    assert push.tw_changes(prev, {"light": "yellow", "detail": {"etf_target": "0050"}}) == []
    lines = push.tw_changes(prev, {"light": "red", "detail": {"etf_target": "00631L"}})
    assert lines == ["台股大盤由「普通」轉為「偏弱」。", "ETF 轉換策略改為持有正2（00631L）。"]
    assert not any(w in "".join(lines) for w in ("買進", "賣出", "賣掉"))


def test_us_changes():
    assert push.us_changes({"on": True, "detail": {"changed": False}}) == []
    assert push.us_changes({"on": False, "detail": {"changed": True}}) == ["QQQ 200 日線策略改為持有現金。"]


def test_notify_once_per_key_and_skips_without_subs(eng):
    calls = []

    def sender(s, payload, v):
        calls.append(payload)
        return 201
    assert push.notify(eng, "tw:2026-12-23", ["x"], "t", sender=sender) is None  # 沒人訂閱
    push.subscribe(eng, SUB)
    assert push.notify(eng, "tw:2026-12-23", [], "t", sender=sender) is None  # 沒變動
    assert push.notify(eng, "tw:2026-12-23", ["x", "y"], "t", sender=sender)["sent"] == 1
    assert push.notify(eng, "tw:2026-12-23", ["x"], "t", sender=sender) is None  # 同一天不重推
    assert calls == [{"title": "t", "body": "x\ny", "url": "/"}]


def test_real_sender_turns_errors_into_failures(eng, monkeypatch):
    """真的 pywebpush：PEM 金鑰要能轉成 Vapid；連線錯誤算失敗、不中斷（審查 12/23）。"""
    pytest.importorskip("pywebpush")
    import pywebpush

    seen = {}

    def fake(info, data, vapid_private_key=None, vapid_claims=None, ttl=0, timeout=None):
        seen["key"] = vapid_private_key
        raise ConnectionError("網路斷了")
    monkeypatch.setattr(pywebpush, "webpush", fake)
    v = push.vapid(eng)
    assert push._send_one(SUB, {"title": "t"}, v) == 0
    from py_vapid import Vapid01
    assert isinstance(seen["key"], Vapid01)


def test_guard_checks_database_not_run_status(eng, monkeypatch):
    """12/23：保險流程看資料庫（last_run 完整）而不是執行有沒有成功；休市不動；最後一次還沒好就推播。"""
    from twswing.web import guard

    db.set_kv(eng, "tw_holidays", {"days": ["2026-12-25"]})
    assert guard.check(eng, "2026-12-26")["why"] == "休市"  # 週六
    assert guard.check(eng, "2026-12-25")["why"] == "休市"  # 休市表
    assert guard.check(eng, "2026-12-24")["need"] is True
    db.set_kv(eng, "last_run", {"date": "2026-12-24", "complete": True})
    assert guard.check(eng, "2026-12-24")["need"] is False
    push.subscribe(eng, SUB)
    sent = []
    r = guard.check(eng, "2026-12-28", final=True, sender=lambda s, p, v: sent.append(p) or 201)
    assert r["need"] and r["push"]["sent"] == 1 and "12/28" in sent[0]["body"]
    guard.check(eng, "2026-12-28", final=True, sender=lambda s, p, v: sent.append(p) or 201)
    assert len(sent) == 1  # 同一天只推一次


def test_final_guard_says_what_is_missing(eng):
    """行情有進來、只是後面有一部分沒跑完：推播不說「資料尚未更新」。"""
    from twswing.analysis.panel import MARKET_ID
    from twswing.web import guard

    push.subscribe(eng, SUB)
    sent = []

    def sender(s, p, v):
        sent.append(p)
        return 201
    guard.check(eng, "2026-12-28", final=True, sender=sender)
    db.upsert(eng, db.prices, [{"stock_id": MARKET_ID, "date": "2026-12-29", "open": 1.0, "high": 1.0, "low": 1.0,
                                "close": 1.0, "volume": 1, "turnover": 1}])
    db.set_kv(eng, "last_run", {"date": "2026-12-29", "complete": False})
    r = guard.check(eng, "2026-12-29", final=True, sender=sender)
    assert r["need"] and "的台股資料尚未更新" in sent[0]["body"]
    assert "台股收盤價已更新" in sent[1]["body"] and "尚未更新" not in sent[1]["body"] and "12/29" in sent[1]["body"]


def test_late_guard_looks_at_the_night_before(eng, monkeypatch, capsys):
    """12/24 04:52 那次：12/23 已經更新好，卻去看還沒開盤的 12/24，差點推「資料還沒進來」。"""
    from datetime import datetime, timedelta, timezone

    from twswing.web import guard
    from twswing.web.trading_calendar import session_day

    tp = timezone(timedelta(hours=8))
    now = {"t": datetime(2026, 12, 24, 4, 52, tzinfo=tp)}
    monkeypatch.setattr(guard, "session_day", lambda: session_day(now["t"]))
    monkeypatch.setattr(guard.db, "get_engine", lambda url=None: eng)
    monkeypatch.setattr(guard, "update_attention", lambda e, h: print("看名單"))
    monkeypatch.setattr(push, "_send_one", lambda *a: pytest.fail("不該推播"))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    push.subscribe(eng, SUB)
    db.set_kv(eng, "tw_holidays", {"days": ["2027-01-01"]})  # 沒有 12/25
    db.set_kv(eng, "last_run", {"date": "2026-12-23", "complete": True})
    guard.main(["--final"])
    out = capsys.readouterr().out
    assert "2026-12-23：已完整更新" in out and "看名單" in out
    for t in (datetime(2026, 12, 25, 23, 40, tzinfo=tp), datetime(2026, 12, 26, 4, 50, tzinfo=tp)):
        now["t"] = t
        guard.main(["--final"])
        assert "2026-12-25：休市" in capsys.readouterr().out


def test_us_notes_hide_private_tickers():
    """公開的執行紀錄不出現你持股的美股代號（12/23 審查）。"""
    from twswing.web import us_daily

    notes = us_daily.mask_private(["yfinance 失敗：['QQQ', 'NVDA'] timed out", "NVDAX 不是 NVDA"], ["QQQ", "SPY", "NVDA"])
    assert notes == ["yfinance 失敗：['QQQ', '（你的持股）'] timed out", "NVDAX 不是 （你的持股）"]
