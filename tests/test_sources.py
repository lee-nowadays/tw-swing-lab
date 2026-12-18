"""用交易所真實回應（tests/fixtures/exchange，2026-12-16 抓的精簡版）測解析。"""

import json
from pathlib import Path

import pandas as pd

from twswing.web import sources as s

FIX = Path(__file__).parent / "fixtures" / "exchange"
DAY = "2026-12-16"


def load(name):
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


def test_twse_quotes_and_taiex():
    df = s.parse_twse_quotes(load("twse_quotes_rwd"), DAY).set_index("stock_id")
    assert df.loc["TAIEX", "close"] == 36866.52
    r = df.loc["0050"]
    assert (r.open, r.high, r.low, r.close) == (84.10, 86.50, 82.05, 86.50)
    assert r.volume == 279_012_288 and r.turnover == 23_462_720_669
    assert r.ref_price == 85.0
    assert df.loc["1101", "ref_price"] == 23.0  # 平盤
    assert df.loc["0050", "name"] == "元大台灣50"


def test_twse_index_ohlc():
    o = s.parse_twse_ohlc_index(load("twse_index_ohlc"), "2026-12-03")
    assert o == {"open": 41212.15, "high": 42212.98, "low": 41034.21, "close": 42043.09}


def test_tpex_quotes():
    df = s.parse_tpex_quotes(load("tpex_quotes"), DAY).set_index("stock_id")
    r = df.loc["3105"]
    assert (r.close, r.open, r.high, r.low) == (532.0, 492.5, 550.0, 451.5)
    assert r.volume == 46_376_000 and r.turnover == 23_056_334_000
    assert r.ref_price == 501.0
    assert r["name"] == "穩懋"


def test_institutional():
    tw = s.parse_twse_institutional(load("twse_insti"), DAY).set_index("stock_id")
    assert tw.loc["2330", "foreign_net"] == -3_229_661
    assert tw.loc["2330", "trust_net"] == 493_112
    assert tw.loc["2330", "dealer_net"] == 2_623_353
    tp = s.parse_tpex_institutional(load("tpex_insti"), DAY)
    assert not tp.empty
    row = load("tpex_insti")["tables"][0]["data"][0]
    got = tp.set_index("stock_id").loc[row[0].strip()]
    assert got.foreign_net + got.trust_net + got.dealer_net == s.num(row[23])


def test_exright():
    tw = s.parse_exright(load("twse_exright"), "2026-07-01").set_index("stock_id")
    assert (tw.loc["1101", "before_price"], tw.loc["1101", "after_price"]) == (24.05, 23.25)
    tp = s.parse_exright(load("tpex_exright"), "2026-07-01").set_index("stock_id")
    assert (tp.loc["2230", "before_price"], tp.loc["2230", "after_price"]) == (25.55, 24.94)
    assert s.parse_exright(load("twse_exright"), "2026-07-02").empty or "1101" not in set(
        s.parse_exright(load("twse_exright"), "2026-07-02")["stock_id"])


def test_revenue():
    df = s.parse_revenue(load("twse_revenue") + load("tpex_revenue")).set_index("stock_id")
    r = df.loc["2317"]
    assert (r.date, r.revenue_year, r.revenue_month) == ("2026-12-01", 2026, 11)
    assert r.revenue == 1_260_797_140 * 1000
    assert df.loc["1101", "revenue_last_year"] == 13_121_753 * 1000


def test_twse_indices():
    df = s.parse_twse_indices(load("twse_quotes_rwd"), DAY).set_index("name")
    assert df.loc["發行量加權股價指數", "close"] == 36866.52
    assert df.loc["發行量加權股價指數", "change_pct"] == 2.12
    assert df.loc["金融類日報酬反向一倍指數", "change_pct"] == -0.30
    assert "發行量加權股價報酬指數" not in df.index  # 報酬指數不存
    assert (df["date"] == DAY).all() and len(df) == 15


def test_actions_from_reference_price():
    q = pd.DataFrame([
        {"stock_id": "1101", "date": DAY, "close": 23.0, "ref_price": 23.0},
        {"stock_id": "2222", "date": DAY, "close": 9.5, "ref_price": 10.0},
    ])
    a = s.actions_from_ref(q, {"1101": 23.0, "2222": 20.0})
    assert list(a["stock_id"]) == ["2222"]
    assert (a.iloc[0].before_price, a.iloc[0].after_price) == (20.0, 10.0)


class FakeHttp:
    def __init__(self):
        self.urls = []

    def json(self, url):
        self.urls.append(url)
        if "MI_INDEX" in url:
            return load("twse_quotes_rwd")
        if "afterTrading/otc" in url:
            return load("tpex_quotes")
        if "T86" in url:
            return load("twse_insti")
        if "insti/dailyTrade" in url:
            return load("tpex_insti")
        if "TWT49U" in url or "exDailyQ" in url:
            return {"stat": "OK", "fields": [], "data": []}
        if "MI_5MINS_HIST" in url:
            return {"fields": ["日期", "開盤指數", "最高指數", "最低指數", "收盤指數"],
                    "data": [["115/12/16", "36,500.00", "36,900.00", "36,400.00", "36,866.52"]]}
        raise RuntimeError(url)


def test_fetch_exchange_combines_markets():
    http = FakeHttp()
    data = s.fetch_exchange(DAY, {"0050": 85.0, "3105": 501.0}, http)
    assert not data.empty
    p = data.prices.set_index("stock_id")
    assert p.loc["TAIEX", "high"] == 36900.0
    assert {"0050", "00631L", "3105", "2330"} <= set(p.index)
    assert data.actions.empty
    assert not data.institutional.empty
    assert not any("openapi" in u for u in http.urls)  # 16 日以後不抓月營收
