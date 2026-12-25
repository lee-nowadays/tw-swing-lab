"""美股市場頁、選股表、個股頁：名單、計算、抓不齊時不更新、API。全部用假資料，不連網路。"""

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from twswing.analysis import us_board
from twswing.data import us_universe as uni
from twswing.data.us import nyse_open

DAY = "2026-12-16"
NOW = datetime(2026, 12, 16, 23, 0, tzinfo=timezone.utc)  # 美東 18:00
DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-10-01", DAY) if nyse_open(d.strftime("%Y-%m-%d"))]
SECTORS = list(uni.SECTORS.values())


def universe(n_sp=500, n_nd=20):
    code = lambda i: "Y" + chr(65 + i // 26) + chr(65 + i % 26)  # noqa: E731
    sp = [{"id": code(i), "en": f"Company {i}", "ind": SECTORS[i % 11], "sp": True, "nd": i < 80} for i in range(n_sp)]
    return sp + [{"id": "Z" + chr(65 + i), "en": f"Nasdaq only {i}", "ind": "資訊科技", "sp": False, "nd": True} for i in range(n_nd)]


def series(t, seed, drift=0.0005):
    c = 100 * np.cumprod(1 + np.random.default_rng(seed).normal(drift, 0.012, len(DAYS)))
    return pd.DataFrame({"stock_id": t, "date": DAYS, "close": c, "adj_close": c, "volume": 2e6})


def bars(ids):
    return pd.concat([series(t, i) for i, t in enumerate(ids)], ignore_index=True)


@pytest.fixture(scope="module")
def market():
    u = universe()
    return u, bars([*uni.INDEXES, *(x["id"] for x in u), *uni.ETFS, *uni.ADRS])


def result(u, b):
    return us_board.compute(b, u, DAY, {x["id"]: x["en"] for x in u})


def rows(res):
    s = res["screener"]
    return {r["id"]: r for r in (dict(zip(s["cols"], x)) for x in s["data"])}


# ---------- 名單 ----------

WIKI = """<table id="other"><tr><th>Symbol</th></tr></table><table class="wikitable"><tbody>
<tr><th>Symbol</th><th>Security</th><th>GICS Sector</th><th>GICS Sub-Industry</th></tr>
<tr><td><a>BRK.B</a></td><td>Berkshire Hathaway<sup>[1]</sup></td><td>Financials</td><td>Multi-Sector</td></tr>
<tr><td>NVDA</td><td>Nvidia</td><td>Technology</td><td>Semis</td></tr></tbody></table>"""


def test_parse_constituents():
    assert uni.parse_table(WIKI) == [{"id": "BRK-B", "en": "Berkshire Hathaway", "ind": "金融"},
                                     {"id": "NVDA", "en": "Nvidia", "ind": "資訊科技"}]


def test_nasdaq_table_uses_the_big_group():
    html = ("<table><tr><th>Ticker</th><th>Company</th><th>ISIN</th><th>ICB Industry</th><th>ICB Subsector</th></tr>"
            "<tr><td>ASML</td><td>ASML Holding</td><td>X</td><td>Technology</td><td>Production Technology Equipment</td></tr></table>")
    assert uni.parse_table(html) == [{"id": "ASML", "en": "ASML Holding", "ind": "資訊科技"}]


def test_broken_list_keeps_the_last_one():
    before = universe()
    assert uni.fetch(lambda url: WIKI, before) == (before, "成分股名單看起來不對，用上次的")

    def down(url):
        raise OSError("no network")

    assert uni.fetch(down, before)[0] is before
    swapped = [{**x, "id": f"Q{x['id'][1:]}"} for x in before]  # 整份被換掉
    assert not uni.sane(swapped, before)
    assert uni.sane(before, before)


def test_committed_list_is_complete():
    now = uni.read_csv()
    assert uni.sane(now, [])
    assert {"AAPL", "NVDA", "BRK-B"} <= {x["id"] for x in now}
    assert len({x["id"] for x in now}) == len(now)
    assert not {x["id"] for x in now} & (set(uni.ETFS) | set(uni.ADRS))


# ---------- 計算 ----------

def test_numbers_match_a_hand_calculation(market):
    u, b = market
    res = result(u, b)
    one = b[b["stock_id"] == "YAB"].set_index("date")["close"]
    got = rows(res)["YAB"]
    assert got["c"] == round(one.iloc[-1], 2)
    assert got["r1"] == round((one.iloc[-1] / one.iloc[-2] - 1) * 100, 2)
    assert got["r20"] == round((one.iloc[-1] / one.iloc[-21] - 1) * 100, 1)
    assert got["d200"] == round((one.iloc[-1] / one.iloc[-200:].mean() - 1) * 100, 1)
    assert got["h52"] == round((one.iloc[-1] / one.iloc[-250:].max() - 1) * 100, 1)
    assert got["to"] == round((one.iloc[-20:] * 2e6).mean() / 1e8, 2)  # 億美元
    d = res["dashboard"]
    assert d["n_sp"] == 500 and d["n_stocks"] == 520
    sp = [x["id"] for x in u if x["sp"]]
    wide = b[b["stock_id"].isin(sp)].pivot(index="date", columns="stock_id", values="close")
    assert d["breadth"]["above50"][-1] == round((wide.iloc[-1] > wide.iloc[-50:].mean()).mean() * 100, 1)
    assert d["breadth"]["adv"][-1] + d["breadth"]["dec"][-1] <= 500
    assert len(d["sectors"]) == 11 and abs(sum(s["share"] for s in d["sectors"]) - 100) < 1


def test_returns_include_dividends_but_averages_do_not(market):
    u, b = market
    b = b.copy()
    me = (b["stock_id"] == "YAC") & (b["date"] < DAYS[-10])
    b.loc[me, "adj_close"] *= 0.9  # 十天前配了一成股息
    a, was = rows(result(u, b))["YAC"], rows(result(u, market[1]))["YAC"]
    assert a["r20"] > was["r20"] + 9 and a["d200"] == was["d200"] and a["h52"] == was["h52"] and a["r5"] == was["r5"]


def test_stock_without_todays_close_is_left_out(market):
    u, b = market
    res = result(u, b[~((b["stock_id"] == "YAD") & (b["date"] == DAY))])
    assert res["missing"] == ["YAD"] and "YAD" not in rows(res)
    assert res["dashboard"]["n_sp"] == 499


def test_unadjusted_split_is_not_a_crash(market):
    u, b = market
    b = b.copy()
    b.loc[(b["stock_id"] == "YAE") & (b["date"] >= DAYS[-2]), ["close", "adj_close"]] /= 4
    res = result(u, b)
    assert res["suspect"] == ["YAE"] and "YAE" not in rows(res)
    assert all(x["id"] != "YAE" for x in res["dashboard"]["movers"]["down"])
    b.loc[(b["stock_id"] == "SPY") & (b["date"] >= DAYS[-2]), ["close", "adj_close"]] /= 4
    with pytest.raises(ValueError):
        result(u, b)


@pytest.mark.parametrize("fault", ["3:2 今天分割，以前的沒改", "六天前分割，以前的沒改", "只有還原價錯"])
def test_half_applied_splits_are_held_back(market, fault):
    u, b = market
    b = b.assign(split=0.0)
    me = b["stock_id"] == "YAE"
    if fault == "只有還原價錯":
        b.loc[me & (b["date"] < DAY), "adj_close"] *= 4
    else:
        k, day = (1.5, DAYS[-1]) if fault.startswith("3:2") else (4, DAYS[-7])
        b.loc[me & (b["date"] >= day), ["close", "adj_close"]] /= k
        b.loc[me & (b["date"] == day), "split"] = k
    assert result(u, b)["suspect"] == ["YAE"]


def test_a_finished_split_and_a_special_dividend_are_fine(market):
    u, b = market
    b = b.assign(split=0.0)
    me = b["stock_id"] == "YAE"
    b.loc[me & (b["date"] == DAYS[-3]), "split"] = 4.0  # 以前的價格都改好了
    b.loc[me & (b["date"] < DAYS[-2]), "adj_close"] *= 0.92  # 配一次 8% 的股息
    assert result(u, b)["suspect"] == []


def test_one_day_change_is_the_price_change(market):
    """除息日：最近一天的漲跌照收盤價，和旁邊的價格、券商一樣；5 日以上才含股息。"""
    u, b = market
    b = b.copy()
    b.loc[(b["stock_id"] == "YAG") & (b["date"] < DAY), "adj_close"] *= 0.98
    r, c = rows(result(u, b))["YAG"], b[b["stock_id"] == "YAG"]["close"].to_numpy()
    assert r["r1"] == pytest.approx((c[-1] / c[-2] - 1) * 100, abs=0.006)
    assert r["r5"] == pytest.approx((c[-1] / c[-6] / 0.98 - 1) * 100, abs=0.06)


def test_a_few_days_is_not_enough_for_volume_and_volatility(market):
    u, b = market
    r = rows(result(u, b[(b["stock_id"] != "YAF") | (b["date"] >= DAYS[-4])]))["YAF"]
    assert r["to"] is None and r["vol"] is None
    r = rows(result(u, b[(b["stock_id"] != "YAF") | (b["date"] >= DAYS[-16])]))["YAF"]
    c = b[b["stock_id"] == "YAF"]["close"].to_numpy()[-16:]
    assert r["to"] == pytest.approx(c.mean() * 2e6 / 1e8, abs=0.006)  # 只平均上市之後的


def test_new_listing_has_no_200_day_average_and_no_year_high(market):
    u, b = market
    r = rows(result(u, b[(b["stock_id"] != "YAF") | (b["date"] >= DAYS[-60])]))["YAF"]
    assert r["d50"] is not None and r["d200"] is None and r["h52"] is None and r["rs"] is None and r["r120"] is None


def test_adr_premium():
    got = us_board.adr_view(pd.Series({"TSM": 300.0, "UMC": 8.0}), 32.0, {"2330": ("2026-12-16", 1600.0)})
    assert got[0]["twd"] == 1920.0 and got[0]["premium"] == 20.0  # 300 × 32 ÷ 5 ＝ 1920
    assert got[1]["premium"] is None and len(got) == 2
    assert us_board.adr_view(pd.Series({"TSM": 300.0}), None, {})[0]["twd"] is None


# ---------- 抓、存、API ----------

RATES = "Date,\"1 Mo\",\"3 Mo\",\"2 Yr\",\"10 Yr\",\"30 Yr\"\n12/17/2026,4,4,4,4,4\n12/16/2026,3.9,3.8,3.5,4.1,4.7\n12/15/2026,3.9,3.8,,4.0,4.6\n"


def test_treasury_rates_stop_at_the_session():
    from twswing.web import us_market
    got = us_market.fetch_rates(DAY, lambda url: RATES)
    assert got["dates"] == ["2026-12-15", "2026-12-16"] and got["y2"] == [None, 3.5] and got["y10"][-1] == 4.1


def test_old_treasury_file_is_not_used():
    """今年那份回了維護頁：只剩比較早的日子，不能蓋掉上次存的。"""
    from twswing.web import us_market
    with pytest.raises(ValueError):
        us_market.fetch_rates("2027-03-10", lambda url: RATES if "/2026/" in url else "<html>維護中</html>")
    with pytest.raises(ValueError):
        us_market.fetch_rates("2026-12-18", lambda url: RATES, {"dates": ["2026-12-18"]})


def test_cut_off_history_counts_as_missing():
    from twswing.web import us_market
    full = bars(["AAA", "BBB"])
    cut = full[(full["stock_id"] != "AAA") | (full["date"] >= DAYS[-3])]
    got = us_market.fetch_bars(["AAA", "BBB"], DAYS[0], DAY, lambda ids, s: cut[cut["stock_id"].isin(ids)], lambda s: None,
                               {"AAA": len(DAYS), "BBB": len(DAYS)})
    assert set(got["stock_id"]) == {"BBB"}


def test_list_changes_that_look_wrong_are_refused():
    u = universe()
    assert uni.sane(u, u)
    swap = {"能源": "公用事業", "公用事業": "能源"}
    assert not uni.sane([{**x, "ind": swap.get(x["ind"], x["ind"])} for x in u], u)


def test_missing_tickers_are_asked_again():
    from twswing.web import us_market
    asked = []

    def flaky(ids, start):
        asked.append(list(ids))
        if len(asked) == 1:
            raise RuntimeError("429")
        return bars(ids)

    got = us_market.fetch_bars(["AAA", "BBB"], DAYS[0], DAY, flaky, pause=lambda s: None)
    assert len(asked) == 2 and set(got["stock_id"]) == {"AAA", "BBB"}


@pytest.fixture()
def site(tmp_path, monkeypatch, market):
    pytest.importorskip("sqlalchemy")
    from fastapi.testclient import TestClient

    from twswing.web import api, db, us_market
    u, b = market
    e = db.get_engine(f"sqlite:///{tmp_path / 'web.sqlite'}")
    db.init_db(e)
    db.set_kv(e, "us_universe", u)
    db.upsert(e, db.prices, [{"stock_id": "2330", "date": DAYS[-1], "close": 1000.0}])
    with e.begin() as c:
        c.execute(db.holdings.insert().values(stock_id="HELD", shares=3, cost=50.0))
    db.set_kv(e, "watchlists", {"lists": [{"name": "我", "ids": ["2330", "WTCH"]}]})
    extra = pd.concat([b, bars(["HELD", "WTCH"])], ignore_index=True)

    def run(data=extra, now=NOW):
        def get(url):
            if "treasury" in url:
                return RATES
            raise OSError
        return us_market.run(e, now, lambda ids, start: data[data["stock_id"].isin(ids)], get, lambda s: None)

    monkeypatch.setattr(api, "_engine", e)
    monkeypatch.setattr("twswing.web.us_pages.expected_us_day", lambda: DAY)
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    return e, run, TestClient(api.app), extra


def db_counts(e):
    from twswing.web import db
    return db.get_kv(e, "us_market_bars", {})


def test_late_index_is_said(site):
    e, run, web, data = site
    assert run(data[(data["stock_id"] != "^GSPC") | (data["date"] < DAY)]) == 0
    d = web.get("/api/us/dashboard").json()
    assert d["indexes"]["^GSPC"]["date"] < DAY and any("標普 500" in n for n in d["fresh"]["notes"])


def test_run_and_pages(site, capsys):
    e, run, web, _ = site
    assert web.get("/api/us/dashboard").status_code == 404
    assert run() == 0
    said = capsys.readouterr()
    assert "HELD" not in said.out + said.err and "WTCH" not in said.out + said.err  # 公開的執行紀錄

    d = web.get("/api/us/dashboard").json()
    assert d["date"] == DAY and not d["fresh"]["stale"] and d["rates"]["y10"][-1] == 4.1
    assert d["adr"][0]["tw_close"] == 1000.0 and d["indexes"]["^VIX"]["close"]
    s = web.get("/api/us/screener").json()
    assert len(s["data"]) == 520 + len(uni.ETFS) + len(uni.ADRS)
    assert "HELD" not in {x[0] for x in s["data"]}  # 自己登記的不混進名單

    p = web.get("/api/us/stock/yab").json()
    assert p["date"] == DAY and len(p["bars"]) == 250 and p["metrics"]["id"] == "YAB" and p["bars"][0]["rel"] == 100
    assert p["bars"][-1]["ma200"] and {x["ind"] for x in p["peers"]} == {p["ind"]}
    mine = web.get("/api/us/stock/HELD").json()
    assert mine["metrics"] is None and mine["bars"][-1]["c"]
    assert web.get("/api/us/stock/NOPE").status_code == 404
    assert web.get("/api/stock/YAB").status_code == 404

    h = web.get("/api/holdings").json()[0]
    assert db_counts(e)["YAB"] > 400
    assert h["market"] == "us" and h["close_date"] == DAY and h["close"] > 0


def test_too_few_prices_keeps_yesterday(site):
    e, run, web, data = site
    assert run() == 0
    was = web.get("/api/us/dashboard").json()
    later = datetime(2026, 12, 17, 23, 0, tzinfo=timezone.utc)
    half = [x for x in data["stock_id"].unique() if x.startswith("YA") or x in ("SPY", "QQQ")]
    new = data[(data["date"] == DAY) & data["stock_id"].isin(half)].assign(date="2026-12-17")
    assert run(pd.concat([data, new]), later) == 1
    now = web.get("/api/us/dashboard").json()
    assert now["date"] == DAY and now["computed_at"] == was["computed_at"] and now["fresh"]["failed_at"]


def test_search_both_markets(site):
    from twswing.web import db
    e, run, web, _ = site
    run()
    db.upsert(e, db.stocks, [{"stock_id": "6456", "name": "GIS-KY"}, {"stock_id": "2330", "name": "台積電"}])
    db.upsert(e, db.us_symbols, [{"stock_id": "GIS", "name": "General Mills", "en": "General Mills"}, {"stock_id": "NVDA", "name": "輝達", "en": "Nvidia"}])
    ids = lambda q, m="": [x["stock_id"] for x in web.get("/api/stocks", params={"q": q, "market": m}).json()]  # noqa: E731
    assert ids("gis") == ["GIS", "6456"]
    assert ids("GIS", "tw") == ["6456"] and ids("GIS", "us") == ["GIS"]
    assert ids("輝達", "us") == ["NVDA"] and ids("nvidia", "us") == ["NVDA"] and ids("輝達") == ["NVDA"]
    assert ids("台積電", "tw") == ["2330"] and ids("%", "us") == []
