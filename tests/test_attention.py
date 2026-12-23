"""注意股、處置股名單（web/attention）。樣本是 12/23 證交所、櫃買的公開資料（節錄）。"""

import json
from pathlib import Path

import pytest

from twswing.web import attention as a, db

FX = Path(__file__).parent / "fixtures" / "exchange"


def load(n):
    return json.loads((FX / f"{n}.json").read_text(encoding="utf-8"))


def test_parse_lists():
    n = a.parse_notice(load("twse_notice"))
    assert n["2330"]["kind"] == "notice" and "漲幅" in n["2330"]["text"]
    d = a.parse_disposal(load("twse_punish"))
    assert d["2454"] == {"kind": "disposal", "until": "2026-12-30", "text": "第一次處置"}
    tn = a.parse_notice(load("tpex_attention"))
    assert "3105" in tn
    td = a.parse_disposal(load("tpex_disposal"))
    assert td["3259"]["until"] == "2026-12-31"


class FakeHttp:
    def json(self, url):
        name = {a.TWSE_NOTICE: "twse_notice", a.TWSE_PUNISH: "twse_punish", a.TPEX_NOTICE: "tpex_attention"}.get(url)
        if name is None:
            raise RuntimeError("抓不到")
        return load(name)


def test_update_and_label(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'a.sqlite'}")
    db.init_db(e)
    msg = a.update(e, FakeHttp(), "2026-12-23")
    assert "處置股" in msg and "沒抓到一份" in msg
    f = a.flags(e)
    assert a.label(f["2454"], "2026-12-23").startswith("處置股到 12/30")
    assert a.label(f["2454"], "2027-01-05") is None  # 處置過了就不寫
    assert a.label(f["2330"]).startswith("注意股")
    assert a.label(None) is None


def test_failed_list_keeps_previous_and_old_notice_expires(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'b.sqlite'}")
    db.init_db(e)
    db.set_kv(e, a.KV_KEY, {"date": "2026-12-22", "items": {
        "3259": {"kind": "disposal", "until": "2026-12-31", "text": "再次處置"},
        "9999": {"kind": "disposal", "until": "2026-12-20", "text": "過期"}}})
    a.update(e, FakeHttp(), "2026-12-23")  # 櫃買處置名單沒抓到：沿用上次還沒過期的
    f = a.flags(e, "2026-12-23")
    assert "3259" in f and "9999" not in f and "2454" in f
    assert "2330" not in a.flags(e, "2026-12-24")  # 名單是前一天的：注意股不算
    assert "3259" in a.flags(e, "2026-12-24")
