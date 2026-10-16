import numpy as np
import pandas as pd
import pytest

from twswing.data.adjust import adjust_prices, adjustment_factors


def test_no_actions_leaves_prices_unchanged():
    dates = pd.Series(["2024-01-02", "2024-01-03"])
    assert adjustment_factors(dates, pd.DataFrame(columns=["date", "before_price", "after_price"])).tolist() == [1, 1]


def test_dividend_scales_only_dates_before_ex_date():
    dates = pd.Series(["2024-06-11", "2024-06-12", "2024-06-13"])
    actions = pd.DataFrame({"date": ["2024-06-12"], "before_price": [100.0], "after_price": [95.0]})
    assert adjustment_factors(dates, actions) == pytest.approx([0.95, 1.0, 1.0])


def test_multiple_events_compound_backwards():
    dates = pd.Series(["2024-01-02", "2024-03-01", "2024-09-01"])
    actions = pd.DataFrame(
        {"date": ["2024-02-01", "2024-06-01"], "before_price": [100.0, 50.0], "after_price": [90.0, 40.0]}
    )
    assert adjustment_factors(dates, actions) == pytest.approx([0.9 * 0.8, 0.8, 1.0])


def test_split_removes_artificial_crash():
    # 0050 於 2025-06-18 一拆四：前一日收盤 188.65，參考價 47.16
    prices = pd.DataFrame(
        {
            "stock_id": ["0050"] * 3,
            "date": ["2025-06-16", "2025-06-17", "2025-06-18"],
            "open": [187.0, 188.0, 47.2],
            "high": [189.0, 189.0, 47.8],
            "low": [186.0, 187.5, 47.1],
            "close": [188.0, 188.65, 47.57],
        }
    )
    actions = pd.DataFrame(
        {"stock_id": ["0050"], "date": ["2025-06-18"], "before_price": [188.65], "after_price": [47.16]}
    )
    adj = adjust_prices(prices, actions)
    daily_return = adj["adj_close"].pct_change().iloc[-1]
    assert daily_return == pytest.approx(47.57 / 47.16 - 1)
    assert adj["adj_close"].iloc[-1] == 47.57


def test_adjust_prices_keeps_stocks_separate():
    prices = pd.DataFrame(
        {
            "stock_id": ["A", "A", "B", "B"],
            "date": ["2024-01-02", "2024-01-03"] * 2,
            "open": [10.0, 9.0, 20.0, 20.0],
            "high": [10.0, 9.0, 20.0, 20.0],
            "low": [10.0, 9.0, 20.0, 20.0],
            "close": [10.0, 9.0, 20.0, 20.0],
        }
    )
    actions = pd.DataFrame({"stock_id": ["A"], "date": ["2024-01-03"], "before_price": [10.0], "after_price": [9.0]})
    adj = adjust_prices(prices, actions).set_index(["stock_id", "date"])
    assert adj.loc[("A", "2024-01-02"), "adj_close"] == pytest.approx(9.0)
    assert adj.loc[("B", "2024-01-02"), "adj_close"] == 20.0
