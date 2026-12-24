"""注意股、處置股名單（web/attention）。樣本是 12/23 證交所、櫃買的公開資料（節錄）。"""

import json
from datetime import datetime
from pathlib import Path

import pytest

from twswing.web import attention as a, db

FX = Path(__file__).parent / "fixtures" / "exchange"
FILES = {"announcement/notice": "twse_notice", "announcement/punish": "twse_punish",
         "bulletin/attention": "tpex_attention", "bulletin/disposal": "tpex_disposal"}
D, N = "2026-12-23", "2026-12-24"  # 資料日、下一個交易日


def load(n):
    return json.loads((FX / f"{n}.json").read_text(encoding="utf-8"))


def at(s):
    return datetime.fromisoformat(f"{s}+08:00")


class FakeHttp:
    """照網址回樣本；fail＝哪幾份抓不到，empty＝哪幾份回空名單（還沒公布）。"""

    def __init__(self, fail=(), empty=()):
        self.urls, self.fail, self.empty = [], set(fail), set(empty)

    def json(self, url):
        self.urls.append(url)
        name = next(v for k, v in FILES.items() if k in url)
        if name in self.fail:
            raise RuntimeError("抓不到")
        d = load(name)
        if name in self.empty:
            (d["tables"][0] if "tables" in d else d)["data"] = []
        return d


@pytest.fixture()
def eng(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'a.sqlite'}")
    db.init_db(e)
    return e


def status(e, sid, market, day=D, nxt=N):
    return a.check(a.load(e), sid, market, day, nxt)


def test_parse_lists():
    n = a.parse_notice(load("twse_notice"))
    assert n["2330"]["kind"] == "notice" and "漲幅" in n["2330"]["text"]
    d = a.parse_disposal(load("twse_punish"))
    assert d["2454"] == {"kind": "disposal", "until": "2026-12-30", "text": "第一次處置"}
    tn = a.parse_notice(load("tpex_attention"), D)
    assert "3105" in tn and "8234" not in tn  # 前一天公布的不算
    td = a.parse_disposal(load("tpex_disposal"))
    assert td["3259"]["until"] == "2026-12-31"


def test_picks_of_1223(eng):
    """12/24 發現：7765（上市）、6690（上櫃）12/23 都在注意股名單上，網站卻沒標。"""
    http = FakeHttp()
    a.refresh(eng, http, D, N, at("2026-12-24T01:28:00"))  # GitHub 晚到，過了午夜才跑
    assert any("startDate=20261223&endDate=20261223" in u for u in http.urls)  # 要查 12/23，不是「今天」
    assert any("startDate=2026/12/23&endDate=2026/12/24" in u for u in http.urls)  # 處置股含隔天開始的
    for sid, m in (("7765", "twse"), ("6690", "tpex")):
        s, text = status(eng, sid, m)
        assert s == "listed" and text.startswith("注意股")
    assert status(eng, "2471", "twse") == ("clear", None)
    assert status(eng, "2454", "twse")[1].startswith("處置股到 12/30")
    assert status(eng, "3259", "tpex")[1].startswith("處置股到 12/31")  # 12/24 才開始處置
    assert status(eng, "6423", "tpex") == ("clear", None)  # 處置只到 12/23，下一個交易日已經結束


def test_unknown_is_not_clear(eng):
    assert status(eng, "2471", "twse") == ("unknown", a.UNKNOWN_TEXT)  # 從來沒抓過
    db.set_kv(eng, a.KV_KEY, {"date": D, "items": {}})  # 12/23 的舊格式
    assert status(eng, "2471", "twse")[0] == "unknown"
    # 上市注意股還沒公布（空的）、上櫃處置股抓不到
    msg = a.refresh(eng, FakeHttp(fail=["tpex_disposal"], empty=["twse_notice"]), D, N, at("2026-12-23T22:00:00"))
    assert "上市注意股" in msg and "上櫃處置股" in msg and "2/4" in msg
    assert status(eng, "2471", "twse")[0] == "unknown"
    assert status(eng, "5483", "tpex")[0] == "unknown"
    assert status(eng, "6690", "tpex")[0] == "listed"  # 已經看到有列入的照標
    assert status(eng, "2454", "twse")[0] == "listed"
    assert status(eng, "9999", None)[0] == "unknown"  # 不知道是上市還上櫃：四份都要收到


def test_refetch_until_final(eng):
    a.refresh(eng, FakeHttp(), D, N, at("2026-12-23T18:40:00"))
    assert status(eng, "7765", "twse")[0] == "listed"
    assert status(eng, "2471", "twse")[0] == "unknown"  # 太早抓的：交易所之後可能還會加
    # 之後那次有一份抓不到：先前收到的不丟
    a.refresh(eng, FakeHttp(fail=["twse_notice"]), D, N, at("2026-12-23T21:30:00"))
    assert status(eng, "7765", "twse")[0] == "listed" and status(eng, "2471", "twse")[0] == "unknown"
    assert status(eng, "5483", "tpex")[0] == "clear"
    a.refresh(eng, FakeHttp(), D, N, at("2026-12-23T23:40:00"))
    assert status(eng, "2471", "twse")[0] == "clear"
    http = FakeHttp()
    assert "已收齊" in a.refresh(eng, http, D, N, at("2026-12-24T03:00:00")) and not http.urls  # 收齊就不重抓


def test_next_day_without_lists(eng):
    a.refresh(eng, FakeHttp(), D, N, at("2026-12-23T22:00:00"))
    # 隔天的名單全部抓不到：注意股不沿用，還沒結束的處置股沿用，其他是不知道
    a.refresh(eng, FakeHttp(fail=FILES.values()), N, "2026-12-28", at("2026-12-24T22:00:00"))
    assert status(eng, "7765", "twse", N, "2026-12-28")[0] == "unknown"
    assert status(eng, "2454", "twse", N, "2026-12-28")[0] == "listed"
    assert status(eng, "2471", "twse", N, "2026-12-28")[0] == "unknown"
    a.refresh(eng, FakeHttp(), D, N, at("2026-12-24T23:00:00"))  # 舊日子的重跑不蓋掉新的
    assert a.load(eng)["date"] == N
