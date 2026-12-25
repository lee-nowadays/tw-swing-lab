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
        if "t187ap05_L" in url:
            return load("twse_revenue")
        if "t187ap05_O" in url:
            return load("tpex_revenue")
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
    assert sum("openapi" in u for u in http.urls) == 2  # 月營收每天都抓（16 日以後也抓）
    assert not data.revenue.empty and set(data.revenue["revenue_month"]) == {11}
    assert data.missing == [] and s.incomplete_reasons(data, len(data.prices)) == []


def test_actions_from_ref_only_against_previous_trading_day():
    q = pd.DataFrame([
        {"stock_id": "1101", "date": DAY, "close": 23.0, "ref_price": 23.0},
        {"stock_id": "2222", "date": DAY, "close": 9.5, "ref_price": 10.0},
        {"stock_id": "3333", "date": DAY, "close": 52.0, "ref_price": 50.0},
    ])
    prev = {"1101": ("2026-12-15", 23.0), "2222": ("2026-12-15", 20.0), "3333": ("2026-12-14", 48.0)}
    # 3333 的前一筆收盤是兩天前（漏了 12/15）：正常漲跌，不能記成除權息
    a = s.actions_from_ref(q, prev, "2026-12-15")
    assert list(a["stock_id"]) == ["2222"]
    # 整天都漏了：一筆都不記
    assert s.actions_from_ref(q, prev, "2026-12-16").empty


class BrokenTpex(FakeHttp):
    def json(self, url):
        if "tpex.org.tw/www" in url:
            raise RuntimeError(f"抓不到 {url}")
        return super().json(url)


def test_tpex_failure_marks_day_incomplete():
    data = s.fetch_exchange(DAY, {}, BrokenTpex())
    assert not data.empty and "3105" not in set(data.prices["stock_id"])
    assert data.missing == ["上櫃行情", "上櫃法人", "上櫃除權息"]
    assert s.incomplete_reasons(data, None) == ["上櫃行情沒抓到", "上櫃法人沒抓到", "上櫃除權息沒抓到"]


def test_incomplete_reasons_rows_and_finmind():
    prices = pd.DataFrame({"stock_id": ["TAIEX"] + [str(1000 + i) for i in range(89)]})
    ok = s.DayData(DAY, prices, source="exchange")
    assert s.incomplete_reasons(ok, 98) == []  # 90 檔 ≥ 98 × 0.9
    assert s.incomplete_reasons(ok, 101) == ["只有 90 檔，上一個交易日有 101 檔"]
    fm = s.DayData(DAY, prices, source="finmind")
    assert "FinMind" in s.incomplete_reasons(fm, None)[0]


def test_revenue_coverage():
    assert s.revenue_coverage({}) is None
    c = s.revenue_coverage({(2026, 10): 1900, (2026, 11): 1064})
    assert c["reported"] == 1064 and c["prev_reported"] == 1900 and c["complete"] is False  # 沒有分母時跟上個月比
    assert s.revenue_coverage({(2026, 12): 1900, (2027, 1): 1810})["complete"] is True  # 跨年、95% 以上
    assert s.revenue_coverage({(2026, 11): 5})["complete"] is True  # 沒有上個月可比
    # 跟普通股家數比：上個月也只有一半時，只跟上個月比會誤判成收齊
    half = {(2026, 10): 1065, (2026, 11): 1064}
    assert s.revenue_coverage(half)["complete"] is True
    c = s.revenue_coverage(half, expected=1950, today="2026-12-18")
    assert c["complete"] is False and c["status"] == "incomplete" and c["expected"] == 1950
    # 次月 10 日前還在公布：不算沒收齊
    c = s.revenue_coverage({(2026, 11): 800}, expected=1950, today="2026-12-10")
    assert c["status"] == "publishing" and c["complete"] is None and c["deadline"] == "2026-12-10"
    c = s.revenue_coverage({(2026, 12): 1900}, expected=1950, today="2027-01-11")
    assert c["status"] == "complete" and c["complete"] is True and c["deadline"] == "2027-01-10"

def test_too_many_reference_events_is_treated_as_bad_data(monkeypatch):
    # 上一個交易日算錯時，參考價比對會把幾乎每一檔都記成除權息：當資料異常，不記、標不完整
    base = s.fetch_exchange(DAY, {}, FakeHttp())
    prev = {r.stock_id: float(r.close) * 1.5 for r in base.prices.itertuples(index=False) if r.close}
    monkeypatch.setattr(s, "REF_EVENT_MIN", 1)
    data = s.fetch_exchange(DAY, prev, FakeHttp())
    assert data.actions.empty
    assert "除權息（參考價比對異常）" in data.missing and s.incomplete_reasons(data, None)
    # 少數幾檔是正常的除權息，照記
    few = dict(list(prev.items())[:2])
    ok = s.fetch_exchange(DAY, few, FakeHttp())
    assert "除權息（參考價比對異常）" not in ok.missing


def test_actions_after_halt_and_price_jumps():
    """12/23：停牌（前一筆收盤比上一個交易日舊）期間減資，恢復交易那天參考價和舊收盤不同 → 要記；
    資料庫的上一個交易日不完整時照舊不記。單日漲跌超過 10% 列出來。"""
    q = pd.DataFrame([{"stock_id": f"{i:04d}", "date": DAY, "close": 10.0, "ref_price": 10.0} for i in range(1000, 1018)]
                     + [{"stock_id": "5555", "date": DAY, "close": 41.0, "ref_price": 40.0}])
    prev = {f"{i:04d}": ("2026-12-15", 10.0) for i in range(1000, 1018)}
    prev["5555"] = ("2026-11-20", 20.0)  # 11/20 後停牌，期間減資一半
    a = s.actions_from_ref(q, prev, "2026-12-15")
    assert list(a["stock_id"]) == ["5555"] and float(a["after_price"].iloc[0]) == 40.0
    few = {k: v for k, v in list(prev.items())[:5]}
    few["5555"] = prev["5555"]
    assert s.actions_from_ref(q, few, "2026-12-15").empty  # 上一個交易日只有幾檔：不完整，不比
    assert s.price_jumps(q, prev, a) == []  # 有記到減資，比的是事件後的參考價
    j = s.price_jumps(q, prev)
    assert [x["stock_id"] for x in j] == ["5555"] and j[0]["change"] > 1


def test_small_gap_after_a_day_without_trades_is_not_an_event():
    """12/25：冷門股前一天沒成交，參考價是交易所照最後報價定的，和舊收盤差一點不是除權息；前一天有成交的照樣記。"""
    q = pd.DataFrame([{"stock_id": f"{i:04d}", "date": DAY, "close": 10.3, "ref_price": 10.3 if i < 1002 else 10.0}
                      for i in range(1000, 1040)])
    prev = {x: ("2026-12-15", 10.0) for x in q["stock_id"]} | {"1000": ("2026-12-11", 10.0)}
    assert list(s.actions_from_ref(q, prev, "2026-12-15")["stock_id"]) == ["1001"]
