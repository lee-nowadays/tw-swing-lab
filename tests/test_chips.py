"""籌碼：解析交易所、期交所的表，存進資料庫，再算成首頁、選股表、個股頁要的數字。"""
import numpy as np
import pandas as pd
import pytest

from synthetic import fake_stocks, market_prices
from twswing.web import chips, dashboard, db
from twswing.web.stockpage import screener_rows

TWSE_MARGIN = {"stat": "OK", "tables": [
    {"title": "115年12月17日 信用交易統計", "fields": ["項目", "買進", "賣出", "現金(券)償還", "前日餘額", "今日餘額"],
     "data": [["融資(交易單位)", "335,689", "294,903", "5,746", "8,496,830", "8,531,870"],
              ["融券(交易單位)", "20,294", "38,281", "851", "169,445", "186,581"],
              ["融資金額(仟元)", "22,048,291", "16,905,768", "263,240", "419,647,247", "424,526,530"]]},
    {"title": "115年12月17日 融資融券彙總 (全部)",
     "fields": ["代號", "名稱", "買進", "賣出", "現金償還", "前日餘額", "今日餘額", "次一營業日限額", "買進", "賣出",
                "現券償還", "前日餘額", "今日餘額", "次一營業日限額", "資券互抵", "註記"],
     "data": [["2330", "台積電", "1,167", "197", "30", "27,303", "28,243", "6,483,091", "3", "0", "0", "32", "29", "6,483,091", "0", " "],
              ["合計", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""]]},
]}
TPEX_MARGIN = {"tables": [{"title": "上櫃股票融資融券餘額", "fields": [
    "代號", "名稱", "前資餘額(張)", "資買", "資賣", "現償", "資餘額", "資屬證金", "資使用率(%)", "資限額", "前券餘額(張)",
    "券賣", "券買", "券償", "券餘額", "券屬證金", "券使用率(%)", "券限額", "資券相抵(張)", "備註"],
    "data": [["3105", "穩懋", "9,000", "500", "300", "0", "9,200", "0", "10.1", "91,000", "800", "50", "20", "0", "830", "0", "0.9", "91,000", "0", ""]]}]}
SBL = {"stat": "OK", "fields": ["代號", "名稱", "前日餘額", "賣出", "買進", "現券", "今日餘額", "次一營業日限額", "前日餘額",
                                "當日賣出", "當日還券", "當日調整", "當日餘額", "次一營業日可限額", "備註"],
       "data": [["2330", "台積電", "32,000", "0", "3,000", "0", "29,000", "6,483,091,242", "15,643,514", "0", "0", "0",
                 "15,643,514", "461,842", " "]]}


def test_parse_margin_and_sbl():
    df, total = chips.parse_twse_margin(TWSE_MARGIN, "2026-12-17")
    assert list(df["stock_id"]) == ["2330"]  # 「合計」那列不算
    x = df.iloc[0]
    assert (x["margin"], x["margin_limit"], x["short"]) == (28243, 6483091, 29)
    assert total == {"lots": 8531870, "short": 186581, "amt": 4245.3}
    tp = chips.parse_tpex_margin(TPEX_MARGIN, "2026-12-17").iloc[0]
    assert (tp["stock_id"], tp["margin"], tp["margin_limit"], tp["short"]) == ("3105", 9200, 91000, 830)
    s = chips.parse_sbl(SBL, "2026-12-17").iloc[0]
    assert s["stock_id"] == "2330" and s["sbl"] == pytest.approx(15643.514)


def test_parse_taifex():
    fut = [{"Date": "20261217", "ContractCode": "臺股期貨", "Item": "外資及陸資", "OpenInterest(Net)": "-25,000",
            "TradingVolume(Net)": "-1,200", "ContractValueofOpenInterest(Net)(Thousands)": "-190,000,000"},
           {"Date": "20261217", "ContractCode": "臺股期貨", "Item": "投信", "OpenInterest(Net)": "40000",
            "TradingVolume(Net)": "4950", "ContractValueofOpenInterest(Net)(Thousands)": "300000000"},
           {"Date": "20261217", "ContractCode": "小型臺指期貨", "Item": "投信", "OpenInterest(Net)": "1"}]
    f = chips.parse_taifex_futures(fut, "2026-12-17")
    assert f["f"] == {"oi": -25000, "trade": -1200, "oi_amt": -1900.0}
    assert f["t"]["oi"] == 40000 and set(f) == {"f", "t"}
    opt = [{"Date": "20261217", "ContractCode": "臺指選擇權", "CallPut": "CALL", "Item": "外資及陸資",
            "OpenInterest(Net)": "5000", "ContractValueofOpenInterest(Net)(Thousands)": "876,508"},
           {"Date": "20261217", "ContractCode": "臺指選擇權", "CallPut": "PUT", "Item": "外資及陸資",
            "OpenInterest(Net)": "-3000", "ContractValueofOpenInterest(Net)(Thousands)": "-120,000"}]
    o = chips.parse_taifex_options(opt, "2026-12-17")
    assert o["f"] == {"call_oi": 5000, "call_amt": 8.77, "put_oi": -3000, "put_amt": -1.2}
    p = chips.parse_pcr([{"Date": "20261217", "PutCallOIRatio%": "56.87", "PutCallVolumeRatio%": "100.21"}])
    assert p == {"2026-12-17": {"oi": 56.87, "vol": 100.21}}


def test_finmind_history():
    fut = pd.DataFrame([{"date": "2026-12-15", "institutional_investors": "外資及陸資", "long_deal_volume": 10,
                         "short_deal_volume": 30, "long_open_interest_balance_volume": 100,
                         "short_open_interest_balance_volume": 400, "long_open_interest_balance_amount": 1e6,
                         "short_open_interest_balance_amount": 4e6}])
    assert chips.finmind_futures(fut) == {"2026-12-15": {"f": {"oi": -300.0, "trade": -20.0, "oi_amt": -30.0}}}
    opt = pd.DataFrame([{"date": "2026-12-15", "institutional_investors": "外資", "call_put": "買權",
                         "long_open_interest_balance_volume": 50, "short_open_interest_balance_volume": 20,
                         "long_open_interest_balance_amount": 3e5, "short_open_interest_balance_amount": 1e5}])
    assert chips.finmind_options(opt)["2026-12-15"]["f"] == {"call_oi": 30.0, "call_amt": 2.0}


class FakeHttp:
    """依網址回傳假資料；融資融券最新一天還沒公布（回傳空表）。"""
    def __init__(self, days):
        self.days, self.calls = days, []

    def json(self, url):
        self.calls.append(url)
        if "openapi.taifex" in url:
            d = self.days[-1].replace("-", "")
            if "Futures" in url:
                return [{"Date": d, "ContractCode": "臺股期貨", "Item": "外資及陸資", "OpenInterest(Net)": "-100",
                         "TradingVolume(Net)": "5", "ContractValueofOpenInterest(Net)(Thousands)": "-100000"}]
            if "CallsAndPuts" in url:
                return []
            return [{"Date": x.replace("-", ""), "PutCallOIRatio%": "80", "PutCallVolumeRatio%": "90"} for x in self.days]
        day = next(d for d in self.days if d.replace("-", "") in url or d.replace("-", "/") in url)
        if day == self.days[-1]:
            return {"stat": "很抱歉，沒有符合條件的資料!"}
        k = self.days.index(day)
        if "MI_MARGN" in url:
            p = {"tables": [dict(t) for t in TWSE_MARGIN["tables"]]}
            p["tables"][1] = dict(p["tables"][1], data=[[f"{i:04d}", "x", "", "", "", "", str(1000 + k * 10 + i), "50000", "",
                                                          "", "", "", str(100 + k), "50000", "0", ""] for i in range(1000, 1600)])
            return p
        if "TWT93U" in url:
            return dict(SBL, data=[[f"{i:04d}", "x"] + ["0"] * 10 + [str(500000 + k * 20000), "0", ""] for i in range(1000, 1600)])
        return {"tables": []}


@pytest.fixture()
def store(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'c.sqlite'}")
    db.init_db(e)
    return e


def test_update_fills_missing_days(store):
    days = ["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"]
    http = FakeHttp(days)
    chips.update(store, days, http, verbose=False)
    credit, mc = chips.load(store, "2026-12-17")
    assert sorted(credit["date"].unique()) == days[:-1]  # 最後一天還沒公布
    assert credit.loc[(credit.stock_id == "1000") & (credit.date == "2026-12-16"), "sbl"].iloc[0] == 560
    assert mc["2026-12-17"]["fut"]["f"]["oi"] == -100 and mc["2026-12-17"]["pcr"]["oi"] == 80
    assert mc["2026-12-16"]["margin"]["amt"] == 4245.3
    n = len(http.calls)
    chips.update(store, days, http, verbose=False)
    # 已經有的日子不重抓，只重試還沒公布的那天（4 個網址）加期交所 3 個
    assert len(http.calls) - n == 7


def test_night_run_updates_freshness_dates(store, monkeypatch):
    """12/28：晚上 22:40 籌碼進來了，但「資料到哪天」是傍晚每日更新記的，還寫停在前一個交易日。"""
    days = ["2026-12-24", "2026-12-28", "2026-12-29"]  # 假資料的最後一天融資券還沒公布
    db.upsert(store, db.prices, [{"stock_id": "TAIEX", "date": d, "close": 1.0} for d in days])
    day = days[1]
    old = {"expected": day, "complete": True, "last_run": {"date": day}, "notes": ["x"],
           "datasets": {"prices": {"date": day, "rows": 9}, "dashboard": {"date": day}, "us": None,
                        "credit": {"date": "2026-01-02", "days": 1}, "chips": None}}
    monkeypatch.setattr(db, "get_engine", lambda *a: store)
    monkeypatch.setattr(chips, "Http", lambda **k: FakeHttp(days))
    db.set_kv(store, "freshness", old)
    assert chips.main(["update", "--days", "3"]) == 0
    f = db.get_kv(store, "freshness")
    assert f["datasets"]["credit"] == {"date": day, "days": 2} and f["datasets"]["chips"]["date"] == days[-1]
    same = lambda x: {**x, "datasets": {k: v for k, v in x["datasets"].items() if k not in ("credit", "chips")}}  # noqa: E731
    assert same(f) == same(old)  # 其他照每日更新記的
    # 每日更新從來沒記過：不要寫半份
    db.set_kv(store, "freshness", None)
    chips.note_freshness(store)
    assert not db.get_kv(store, "freshness", None)


def test_views_from_credit():
    mp = market_prices("2025-06-01")
    dates = sorted(mp.loc[mp.stock_id == "TAIEX", "date"].unique())
    fs = fake_stocks(dates, n=40)
    ids = list(fs.stock_id.unique())
    stocks = pd.DataFrame({"stock_id": ids, "name": [f"S{i}" for i in ids], "market": "twse",
                           "industry": "半導體業", "is_common": True})
    rng = np.random.default_rng(3)
    rows = []
    for k, d in enumerate(dates[-30:]):
        for j, sid in enumerate(ids):
            rows.append({"stock_id": sid, "date": d, "margin": 5000 + (j - 20) * k * 10, "margin_limit": 100000,
                         "short": 300 + k, "sbl": 2000 + (j * 50 if j % 2 else -j * 30) * k / 10})
    credit = pd.DataFrame(rows)
    mc = {d: {"fut": {"f": {"oi": -20000 + i * 100, "oi_amt": -1500.0}, "t": {"oi": 30000}, "d": {"oi": -500}},
              "opt": {"f": {"call_amt": 5.0, "put_amt": -2.0}}, "pcr": {"oi": 90 + rng.normal(), "vol": 100},
              "margin": {"amt": 4000 + i, "lots": 8.5e6, "short": 1.8e5}} for i, d in enumerate(dates[-40:])}
    out = dashboard.compute(pd.concat([mp, fs], ignore_index=True),
                            pd.DataFrame(columns=["stock_id", "date", "before_price", "after_price"]),
                            None, None, stocks, None, credit=credit, chips=mc)
    assert "chips_error" not in out, out.get("chips_error")
    c = out["chips"]
    assert len(c["dates"]) == 40 and c["fut_f"][-1] == -20000 + 39 * 100 and c["taiex"][-1] is not None
    assert c["sbl_up"] and all(x["v"] > 0 for x in c["sbl_up"])
    assert c["margin_down"] and all(x["v"] < 0 for x in c["margin_down"])
    assert len(c["sbl_total"]["v"]) == 30
    rows = {x["id"]: x for x in screener_rows(out["_screener"])}
    x = rows[ids[5]]
    assert x["mb"] == 5000 + (5 - 20) * 29 * 10 and x["mu"] == pytest.approx(x["mb"] / 1000, abs=0.1)
    assert x["md5"] == (5 - 20) * 10 * 5 and x["lb"] is not None and x["lcov"] is not None
    assert out["_screener"]["credit_date"] == dates[-1]
