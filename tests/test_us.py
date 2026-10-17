import pandas as pd

from twswing.data.us import expected_sessions, nyse_holidays, nyse_open, overnight_return, to_us_prices


def test_nyse_holidays_2026():
    assert nyse_holidays(2026) == {
        "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
        "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    }


def test_weekend_holidays_and_special_closures():
    # 2022 元旦是週六，前一天 2021-12-31 照常交易；2021 聖誕節是週六，提前到 12/24 休市
    assert nyse_open("2021-12-31") and not nyse_open("2021-12-24")
    assert "2021-06-18" not in nyse_holidays(2021)  # 六月節 2022 年才開始休市
    assert not nyse_open("2025-01-09")              # 卡特國葬
    assert not nyse_open("2026-10-17")              # 週六


def test_expected_sessions_between_taiwan_trading_days():
    assert expected_sessions("2026-10-16", "2026-10-19") == ["2026-10-16"]  # 週一看到的是週五美股
    assert expected_sessions("2026-10-19", "2026-10-20") == ["2026-10-19"]
    assert expected_sessions("2026-11-26", "2026-11-27") == []              # 感恩節美股休市


def test_overnight_return_covers_us_sessions_since_previous_taiwan_day():
    us = pd.Series({"2026-01-05": 100.0, "2026-01-06": 97.0, "2026-01-07": 98.94, "2026-01-08": 100.0,
                    "2026-01-09": 101.0, "2026-01-12": 99.99})
    tw = pd.Index(["2026-01-06", "2026-01-07", "2026-01-12", "2026-01-13"])
    r = overnight_return(us, tw)
    assert pd.isna(r.iloc[0])
    assert round(r["2026-01-07"], 4) == -0.03                 # 1/6 美股 −3%
    assert round(r["2026-01-12"], 4) == round(101 / 97 - 1, 4)  # 台股休 1/8、1/9：累計 1/7～1/9 三天
    assert round(r["2026-01-13"], 4) == -0.01
    # 美股休市：兩個台股交易日之間沒有新的美股收盤
    assert overnight_return(us, pd.Index(["2026-01-10", "2026-01-11"])).iloc[1] == 0


def test_to_us_prices_renames_and_drops_bad_rows():
    raw = pd.DataFrame([
        {"date": "2026-10-16", "stock_id": "TSM", "Adj_Close": 290.0, "Close": 291.0, "High": 295.0,
         "Low": 289.0, "Open": 294.0, "Volume": 100},
        {"date": "2026-10-15", "stock_id": "^VIX", "Adj_Close": 0.0, "Close": 0.0, "High": 0.0,
         "Low": 0.0, "Open": 0.0, "Volume": 0},
    ])
    assert to_us_prices(raw).to_dict("records") == [
        {"stock_id": "TSM", "date": "2026-10-16", "open": 294.0, "high": 295.0, "low": 289.0,
         "close": 291.0, "adj_close": 290.0}
    ]
    assert list(to_us_prices(pd.DataFrame()).columns)[:2] == ["stock_id", "date"]
