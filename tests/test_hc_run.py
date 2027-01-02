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


# ---------- 臨時休市（颱風假） ----------

def test_sudden_closed_day_is_remembered_the_next_trading_day(site):
    """週五颱風假、當晚跑三次都是空的；週一再看一次還是空的就記成休市，週一的「上一個交易日」是週四。"""
    site.closed = {"2026-12-18"}
    for t in ("18:30", "19:30", "21:30"):
        assert site.run(f"2026-12-18T{t}:00") == (0, [])
    assert "2026-12-18" not in daily.tw_holidays(site.e)  # 當晚還不能確定
    site.calls.clear()
    site.run("2026-12-21T18:30:00")
    assert site.calls == [("2026-12-18", "2026-12-17"), ("2026-12-21", "2026-12-17")]
    assert "2026-12-18" in daily.tw_holidays(site.e)


def test_two_empty_answers_in_one_night_are_not_enough(site):
    """當晚一次、過了午夜又一次，還算同一個晚上：可能只是交易所晚公布，不能記成休市。"""
    site.closed = {"2026-12-18"}
    site.run("2026-12-18T21:30:00")
    site.run("2026-12-19T01:30:00")
    assert "2026-12-18" not in daily.tw_holidays(site.e)
    site.closed = set()
    site.run("2026-12-21T18:30:00")
    assert site.calls[-2:] == [("2026-12-18", "2026-12-17"), ("2026-12-21", "2026-12-18")]


def test_not_published_yet_is_not_a_closed_day(site):
    site.closed = {"2026-12-18"}
    site.run("2026-12-18T18:30:00")
    site.closed = set()
    site.run("2026-12-18T19:30:00")
    site.run("2026-12-21T18:30:00")
    assert "2026-12-18" not in daily.tw_holidays(site.e)
    assert site.calls[-1] == ("2026-12-21", "2026-12-18")


def test_guard_says_maybe_closed_only_when_exchange_answered_empty(site):
    site.closed = {"2026-12-18"}
    site.run("2026-12-18T21:30:00")
    r = guard.check(site.e, "2026-12-18", final=True)
    assert r["need"] and r["push"]["sent"] == 1
    assert "可能是臨時休市" in site.sent[-1] and "也可能尚未公布" in site.sent[-1] and "12/18" in site.sent[-1]
    # 交易所連不上：不是休市，照舊說還沒進來
    site.closed, site.down = set(), {"2026-12-21"}
    assert site.run("2026-12-21T21:30:00")[0] == 1
    guard.check(site.e, "2026-12-21", final=True)
    assert "的台股資料尚未更新" in site.sent[-1] and "休市" not in site.sent[-1]


def test_guard_maybe_closed_when_an_earlier_day_was_filled(site):
    """前一天漏跑、今天臨時休市：同一次補了前一天，今天還是要說可能休市。"""
    site.closed = {"2026-12-21"}
    site.run("2026-12-21T21:30:00")
    guard.check(site.e, "2026-12-21", final=True)
    assert "可能是臨時休市" in site.sent[-1]


# ---------- 休市日之後的下一個交易日 ----------

@pytest.mark.parametrize("now, data, closed", [
    ("2026-12-26T10:00:00", "2026-12-24", "2026-12-25"),
    ("2027-01-02T10:00:00", "2026-12-31", "2027-01-01"),
])
def test_calendar_still_lists_the_holiday_just_passed(site, monkeypatch, now, data, closed):
    db.set_kv(site.e, "tw_holidays", {"days": ["2027-01-01"], "fetched": "2026-12-18"})
    client(site, monkeypatch, now)
    hol = daily.tw_holidays(site.e)
    cal = api.calendar_info(hol)
    assert closed in cal["tw_holidays"] and closed in cal["us_holidays"]
    assert next_tw_day(data, set(cal["tw_holidays"])) == next_tw_day(data, hol)


# ---------- 更新失敗的提示 ----------

def failed_at(site, monkeypatch):
    return client(site, monkeypatch)("/api/today")["health"]["failed_at"]


def test_clean_run_clears_old_failure(site, monkeypatch):
    err = {"at": "2099-01-01T00:00:00+00:00", "error": "連不上"}
    site.run("2026-12-24T19:00:00")
    db.set_kv(site.e, "last_error", err)
    assert failed_at(site, monkeypatch)
    assert site.run("2026-12-25T19:30:00")[0] == 0  # 休市日
    assert failed_at(site, monkeypatch) is None
    db.set_kv(site.e, "last_error", err)
    assert site.run("2026-12-24T21:30:00")[0] == 0  # 已經完整更新過
    assert failed_at(site, monkeypatch) is None
    db.set_kv(site.e, "last_error", err)
    site.closed = {"2026-12-28"}
    assert site.run("2026-12-28T19:30:00")[0] == 0  # 交易所正常回應、沒有行情
    assert failed_at(site, monkeypatch) is None


def test_failing_run_keeps_the_failure(site, monkeypatch):
    db.set_kv(site.e, "last_error", {"at": "2099-01-01T00:00:00+00:00", "error": "連不上"})
    site.down = {"2026-12-18"}
    assert site.run("2026-12-18T19:30:00")[0] == 1
    assert failed_at(site, monkeypatch)


# ---------- 補跑舊的日子 ----------

def test_old_day_rerun_leaves_the_newest_day_alone(site, monkeypatch):
    from twswing.web import attention, chips, dashboard, etfthrough
    site.state = {"2026-12-17": ("red", "0050")}
    site.run("2026-12-18T19:00:00")
    before = site.kv("last_run")
    assert before["date"] == "2026-12-18" and daily.already_done(site.e, "2026-12-18")
    db.set_kv(site.e, "push_sent", [])
    site.sent.clear()
    monkeypatch.setattr(attention, "refresh", lambda *a: "")
    monkeypatch.setattr(etfthrough, "update", lambda *a: "")
    monkeypatch.setattr(chips, "update", lambda *a, **k: [])
    built = []
    monkeypatch.setattr(dashboard, "build_and_store", lambda e, d: built.append(d) or {"date": d})
    assert daily.run("2026-12-17", engine=site.e, fetch=site.fetch, now=at("2026-12-18T21:00:00")) == 0
    assert site.computed[-1][0] == "2026-12-17"
    assert built == ["2026-12-18"] and site.sent == []
    assert site.kv("last_run") == before and daily.already_done(site.e, "2026-12-18")
    assert site.kv("freshness")["last_run"]["date"] == "2026-12-18"
    # 手動重跑最新那天：照常
    assert daily.run("2026-12-18", engine=site.e, fetch=site.fetch, now=at("2026-12-18T21:10:00")) == 0
    assert built[-1] == "2026-12-18" and site.kv("last_run")["days"] == ["2026-12-18"]


def test_gap_filled_before_today_is_published(site):
    """週四收不齊、週五完整；週一補齊週四，但週一的還沒公布：最新的一天還是週五。"""
    site.missing = {"2026-12-18": ["上櫃行情"]}
    site.run("2026-12-18T19:00:00")
    site.run("2026-12-21T19:00:00")
    site.missing, site.closed = {}, {"2026-12-22"}
    site.run("2026-12-22T18:30:00")
    assert site.computed[-1][0] == "2026-12-18" and daily.get_incomplete(site.e) == {}
    assert site.kv("last_run")["date"] == "2026-12-21"


# ---------- 推播：和上次說過的比 ----------

def test_first_run_compares_with_the_stored_day(site):
    """還沒有「上次說過的」：和資料庫存著的最後一天比，剛上新版的第一晚有變也要說。"""
    db.set_kv(site.e, "push_told_tw", None)
    site.state = {"2026-12-17": ("red", "0050"), "2026-12-18": ("yellow", "00631L")}
    assert site.run("2026-12-18T19:00:00") == (0, ["12/18 收盤：\n台股大盤由「偏強」轉為「普通」。"])
    assert site.kv("push_told_tw") == {"date": "2026-12-18", "light": "yellow", "etf_target": "00631L"}
    site.state["2026-12-21"] = ("green", "00631L")
    assert site.run("2026-12-21T19:00:00")[1] == ["12/21 收盤：\n台股大盤由「普通」轉為「偏強」。"]


RED = "台股大盤由「偏強」轉為「偏弱」。\nETF 轉換策略改為持有 0050。"


def test_change_is_told_once_on_time(site):
    site.state = {"2026-12-18": ("red", "0050")}
    assert site.run("2026-12-18T18:30:00") == (0, [f"12/18 收盤：\n{RED}"])
    assert site.run("2026-12-18T19:30:00") == (0, [])
    assert site.run("2026-12-18T21:30:00", force=True) == (0, [])
    assert site.run("2026-12-21T18:30:00") == (0, [])


def test_change_on_a_missed_day_is_told_next_time(site):
    site.state = {"2026-12-18": ("red", "0050")}
    assert site.run("2026-12-21T18:30:00") == (0, [f"12/21 收盤（和 12/17 比）：\n{RED}"])
    assert site.run("2026-12-22T18:30:00") == (0, [])


def test_change_computed_after_midnight_waits_for_daytime(site):
    site.state = {"2026-12-18": ("red", "0050")}
    assert site.run("2026-12-19T01:30:00") == (0, [])  # 半夜不響
    assert site.run("2026-12-21T18:30:00") == (0, [f"12/21 收盤（和 12/17 比）：\n{RED}"])


def test_change_waits_until_the_day_is_complete(site):
    site.state = {"2026-12-18": ("red", "0050")}
    site.missing = {"2026-12-18": ["上櫃行情"]}
    assert site.run("2026-12-18T18:30:00") == (0, [])
    site.missing = {}
    assert site.run("2026-12-18T19:30:00") == (0, [f"12/18 收盤：\n{RED}"])


def test_changed_and_back_before_told_is_silent(site):
    site.state = {"2026-12-18": ("red", "0050"), "2026-12-21": ("green", "00631L")}
    assert site.run("2026-12-21T18:30:00") == (0, [])
    assert site.run("2026-12-22T18:30:00") == (0, [])


def test_undelivered_change_is_sent_later_the_same_evening(site):
    site.state = {"2026-12-18": ("red", "0050")}
    site.codes = [0, 0, 0]
    assert site.run("2026-12-18T18:30:00") == (0, [])
    assert site.run("2026-12-18T19:30:00") == (0, [f"12/18 收盤：\n{RED}"])
    assert site.run("2026-12-18T21:30:00") == (0, [])


def test_undelivered_change_is_sent_the_next_day(site):
    site.state = {"2026-12-18": ("red", "0050")}
    site.codes = [0, 500, 503]
    assert site.run("2026-12-18T18:30:00") == (0, [])
    assert site.run("2026-12-21T18:30:00") == (0, [f"12/21 收盤（和 12/17 比）：\n{RED}"])


def test_no_subscriber_moves_on(site):
    push.unsubscribe(site.e, SUB["endpoint"])
    site.state = {"2026-12-18": ("red", "0050")}
    site.run("2026-12-18T18:30:00")
    push.subscribe(site.e, SUB)
    assert site.run("2026-12-21T18:30:00") == (0, [])  # 開通知以前的變動不補


def test_unknown_etf_rule_day_does_not_lose_the_change(site):
    site.state = {"2026-12-18": ("green", None), "2026-12-21": ("green", "0050")}
    assert site.run("2026-12-18T18:30:00") == (0, [])
    assert "ETF 轉換策略改為持有 0050。" in site.run("2026-12-21T18:30:00")[1][0]


def test_holiday_run_tells_what_was_computed_after_midnight(site):
    """12/24 的更新過了午夜才跑；12/25 休市，晚上那次照樣補說，不用等到下週一。"""
    site.run("2026-12-23T18:30:00")
    site.state = {"2026-12-24": ("red", "0050")}
    assert site.run("2026-12-25T01:30:00") == (0, [])
    assert site.run("2026-12-25T18:30:00") == (0, [f"12/24 收盤：\n{RED}"])
    assert site.run("2026-12-25T19:30:00") == (0, [])


def test_us_change_is_told_once_even_when_late(site, monkeypatch):
    """美股：變的那天來源還沒有資料，隔天一次補兩天也要說；沒送到就下次再說；全新的資料庫第一次不推。"""
    from twswing.web import us_daily
    rows = []
    monkeypatch.setattr(us_daily, "fetch", lambda e, s, f=None: (pd.DataFrame({"x": [1]}), "測試", []))
    monkeypatch.setattr(us_daily, "store", lambda *a: None)
    monkeypatch.setattr(us_daily, "compute_and_store", lambda e: rows[-1])

    def run(day, on, changed=False, codes=()):
        rows.append({"date": day, "on": on, "detail": {"changed": changed, "summary": ""}})
        site.codes, n = list(codes), len(site.sent)
        assert us_daily.run(site.e, now=at(f"{day}T23:00:00")) == 0
        return site.sent[n:]
    off, hold = ["QQQ 200 日線策略改為持有現金。"], ["QQQ 200 日線策略改為持有 QQQ。"]
    assert run("2026-12-14", True, changed=True) == []
    assert run("2026-12-14", True) == []  # 12/15 變了，但來源還沒有 12/15
    assert run("2026-12-16", False) == off
    assert run("2026-12-17", False) == []
    assert run("2026-12-18", True, changed=True, codes=[0, 0, 0]) == []
    assert run("2026-12-21", True) == hold
    assert run("2026-12-22", True) == []


def test_test_push_does_not_make_you_wait(site, monkeypatch):
    client(site, monkeypatch)
    site.codes = [0, 201]
    with pytest.raises(api.HTTPException):
        api.push_test(api.PushEndpoint(endpoint=SUB["endpoint"]))
    assert site.codes == [201]


def test_send_retries_only_temporary_errors(site):
    for codes, want in (([0, 201], {"sent": 1, "failed": 0, "removed": 0}),
                        ([429, 503, 201], {"sent": 1, "failed": 0, "removed": 0}),
                        ([400, 201], {"sent": 0, "failed": 1, "removed": 0}),
                        ([500, 500, 500, 201], {"sent": 0, "failed": 1, "removed": 0})):
        site.codes = list(codes)
        assert push.send(site.e, "t", "b") == want, codes


# ---------- 推播的簽章 ----------

def test_signature_header_is_the_current_standard(site, monkeypatch):
    """簽章照 RFC 8292：Authorization 裡同時有簽章和公鑰。"""
    pywebpush = pytest.importorskip("pywebpush")
    from types import SimpleNamespace

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    monkeypatch.undo()
    got = {}

    def post(*a, headers=None, **k):
        got.update(headers)
        return SimpleNamespace(status_code=201, text="", headers={}, reason="")
    monkeypatch.setattr(pywebpush.requests, "post", post)
    monkeypatch.setattr(pywebpush.requests.Session, "post", post)
    pub = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    v = push.vapid(site.e)
    sub = {"endpoint": "https://push.example.com/x", "keys": {"p256dh": push._b64(pub), "auth": push._b64(b"a" * 16)}}
    assert push._send_one(sub, {"title": "t"}, v) == 201
    auth = {k.lower(): x for k, x in got.items()}
    assert auth["authorization"].startswith("vapid t=") and v["public"] in auth["authorization"]
    assert "crypto-key" not in auth


# ---------- 新鮮度 ----------

def test_freshness_says_whether_the_last_run_finished(site, monkeypatch):
    get = client(site, monkeypatch)
    site.run("2026-12-18T18:30:00")
    assert get("/api/freshness")["last_run"]["complete"] is True

    def compute(eng, day, step_accounts=True, errors=None, refetch_since=None):
        errors.append("模擬帳戶沒更新")
        return site.compute(eng, day)
    monkeypatch.setattr(daily, "compute_and_store", compute)
    assert site.run("2026-12-21T18:30:00")[0] == 1
    assert get("/api/freshness")["last_run"]["complete"] is False


# ---------- 流程檔 ----------

def test_piped_python_steps_fail_when_python_fails():
    """`python -m … | tee` 要寫 shell: bash 才有 pipefail，不然程式壞掉那一步還是綠燈。"""
    n = 0
    for f in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for step in re.split(r"\n      - ", f.read_text(encoding="utf-8")):
            if "| tee" in step and "python -m" in step:
                n += 1
                assert re.search(r"\n        shell: bash\b", step), (f.name, step.splitlines()[0])
    assert n >= 6
