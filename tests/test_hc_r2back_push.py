"""剛上新版的第一個晚上（美股是第一個早上）規則就變：要說一次，也只說一次。行情和規則狀態都是假的，不連網。"""

import pandas as pd
import pytest

from test_hc_r2back_run import Site2, site  # noqa: F401
from test_hc_run import RED, SUB, at
from twswing.web import db, push


# ---------- 剛上新版的第一個晚上 ----------

def fresh(site, sent=()):
    """舊版留下的樣子：有每天的燈號，沒有「上次說過的」。"""
    db.set_kv(site.e, push.TOLD_TW, None)
    db.set_kv(site.e, push.SENT_KEY, list(sent))


def test_first_evening_change_is_told_once(site):
    fresh(site)
    site.state = {"2026-12-18": ("red", "0050")}
    assert site.run("2026-12-18T18:30:00") == (0, [f"12/18 收盤：\n{RED}"])
    assert site.run("2026-12-18T19:30:00") == (0, [])
    assert site.run("2026-12-18T21:30:00", force=True) == (0, [])
    assert site.run("2026-12-21T18:30:00") == (0, [])


@pytest.mark.parametrize("why", ["沒收齊", "沒送到", "過了午夜"])
def test_first_evening_change_survives_a_bad_evening(site, why):
    fresh(site)
    site.state = {"2026-12-18": ("red", "0050")}
    when = "2026-12-18T18:30:00"
    if why == "沒收齊":
        site.missing = {"2026-12-18": ["上櫃行情"]}
    elif why == "沒送到":
        site.codes = [0, 0, 0]
    else:
        when = "2026-12-19T01:00:00"
    assert site.run(when) == (0, [])
    site.missing = {}
    assert site.run("2026-12-21T18:30:00") == (0, [f"12/21 收盤（和 12/17 比）：\n{RED}"])
    assert site.run("2026-12-22T18:30:00") == (0, [])


@pytest.mark.parametrize("sent", [True, False])
def test_change_from_the_last_old_evening(site, sent):
    """舊版最後一晚有變：舊版推過就不重推；那晚沒送到，新版第一次補說一次。更早的變動都不說。"""
    site.state = {"2026-12-18": ("yellow", "00631L"), "2026-12-21": ("red", "0050")}
    push.unsubscribe(site.e, SUB["endpoint"])
    site.run("2026-12-18T18:30:00")
    site.run("2026-12-21T18:30:00")
    push.subscribe(site.e, SUB)
    fresh(site, ["tw:2026-12-21"] if sent else [])
    text = "12/22 收盤（和 12/18 比）：\n" + RED.replace("偏強", "普通")
    assert site.run("2026-12-22T18:30:00") == (0, [] if sent else [text])
    assert site.run("2026-12-23T18:30:00") == (0, [])


def test_brand_new_site_has_nothing_to_tell(tmp_path, monkeypatch):
    s = Site2(db.get_engine(f"sqlite:///{tmp_path / 'n.sqlite'}"), monkeypatch)
    push.subscribe(s.e, SUB)
    s.state = {"2026-12-16": ("red", "0050")}
    assert s.run("2026-12-16T18:30:00") == (0, [])
    s.state["2026-12-17"] = ("green", "0050")
    assert s.run("2026-12-17T18:30:00")[1] == ["12/17 收盤：\n台股大盤從「轉弱」變成「偏強」。"]


def test_one_phone_getting_it_counts_as_told(site):
    """兩支手機、一支沒收到：算說過了，下次不重推（push.py 開頭寫的就是這樣）。"""
    push.subscribe(site.e, {**SUB, "endpoint": "https://push.example.com/second"})
    site.state = {"2026-12-18": ("red", "0050")}
    site.codes = [201, 400]
    assert site.run("2026-12-18T18:30:00") == (0, [f"12/18 收盤：\n{RED}"])
    assert site.run("2026-12-21T18:30:00") == (0, [])


@pytest.fixture()
def us(site, monkeypatch):
    """美股：rows＝資料庫裡每天的規則狀態（舊版算的），run(日期, 狀態) 跑新版一次。"""
    from twswing.web import us_daily
    monkeypatch.setattr(us_daily, "fetch", lambda e, s, f=None: (pd.DataFrame({"x": [1]}), "測試", []))
    monkeypatch.setattr(us_daily, "store", lambda *a: None)

    def put(day, on, changed):
        row = {"date": day, "on": on, "exposure": float(on), "detail": {"changed": changed, "summary": ""}}
        db.upsert(site.e, db.us_daily, [row])
        return row

    def run(day, on, changed=False, codes=()):
        monkeypatch.setattr(us_daily, "compute_and_store", lambda e: put(day, on, changed))
        site.codes, n = list(codes), len(site.sent)
        assert us_daily.run(site.e, now=at(f"{day}T23:00:00")) == 0
        return site.sent[n:]
    run.put = put
    return run


OFF = ["QQQ 200 日線規則轉為放現金狀態。"]


def test_us_first_morning_change_is_told_once(us):
    us.put("2026-12-16", True, True)
    us.put("2026-12-17", True, False)
    assert us("2026-12-18", False, changed=True) == OFF
    assert us("2026-12-18", False, changed=True) == []
    assert us("2026-12-21", False) == []


def test_us_first_morning_change_not_delivered_is_told_later(us):
    us.put("2026-12-17", True, False)
    assert us("2026-12-18", False, changed=True, codes=[0, 0, 0]) == []
    assert us("2026-12-21", False) == OFF


@pytest.mark.parametrize("sent", [True, False])
def test_us_change_from_the_last_old_morning(site, us, sent):
    us.put("2026-12-17", False, True)
    db.set_kv(site.e, push.SENT_KEY, ["us:2026-12-17"] if sent else [])
    assert us("2026-12-18", False) == ([] if sent else OFF)
    assert us("2026-12-21", False) == []
