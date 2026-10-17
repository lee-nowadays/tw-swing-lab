import numpy as np
import pandas as pd
import pytest

from twswing.backtest.panel import Panel
from twswing.backtest.rebalance import run_rebalance
from twswing.backtest.revenue import growth_scores, rebalance_days, revenue_targets
from twswing.config import Config

DATES = pd.Index(pd.bdate_range("2020-01-01", "2020-04-30").strftime("%Y-%m-%d"))
STOCKS = ["A", "B", "C"]


def panel(prices=None, one_line=()):
    """每檔價格固定 100；one_line 為 (日期, 股票, 漲跌幅) 的一字線漲停／跌停。"""
    close = pd.DataFrame(100.0, index=DATES, columns=STOCKS) if prices is None else prices
    high, low = close * 1.01, close * 0.99
    for day, sid, move in one_line:
        i = DATES.get_loc(day)
        close.iloc[i:, STOCKS.index(sid)] = 100 * (1 + move)
        high.loc[day, sid] = low.loc[day, sid] = close.loc[day, sid]
    return Panel(
        open=close.copy(), high=high, low=low, close=close, volume=pd.DataFrame(1000.0, index=DATES, columns=STOCKS),
        trust_net=pd.DataFrame(index=DATES, columns=STOCKS, dtype=float),
        in_universe=pd.DataFrame(True, index=DATES, columns=STOCKS),
        index_close=pd.Series(100.0, index=DATES), benchmark_close=pd.Series(100.0, index=DATES),
        names={s: s for s in STOCKS},
    )


def test_rebalance_on_first_trading_day_after_the_tenth():
    assert rebalance_days(DATES) == ["2020-01-13", "2020-02-11", "2020-03-11", "2020-04-13"]


def revenue_rows(rows):
    return pd.DataFrame(rows, columns=["stock_id", "date", "revenue"])


def test_growth_uses_only_published_months():
    revenue = revenue_rows([
        ("A", "2019-03-01", 100), ("A", "2020-03-01", 150), ("A", "2020-04-01", 10),   # 4 月的還沒公布
        ("B", "2019-03-01", 100), ("B", "2020-03-01", 120),
        ("C", "2019-03-01", 100),                                                      # 3 月還沒公布
    ])
    scores = growth_scores(revenue, "2020-03-11", months=1)
    assert scores.index.tolist() == ["A", "B"] and scores["A"] == pytest.approx(0.5)


def test_three_month_growth_needs_every_month():
    rows = [(s, f"2019-0{m}-01", 100) for s in "AB" for m in (1, 2, 3)]
    rows += [("A", f"2020-0{m}-01", 110) for m in (1, 2, 3)] + [("B", "2020-03-01", 300)]
    scores = growth_scores(revenue_rows(rows), "2020-03-11", months=3)
    assert scores.index.tolist() == ["A"] and scores["A"] == pytest.approx(0.1)


def test_targets_respect_universe():
    p = panel()
    p.in_universe.loc[:, "A"] = False
    revenue = revenue_rows([("A", "2019-02-01", 100), ("A", "2020-02-01", 200),
                            ("B", "2019-02-01", 100), ("B", "2020-02-01", 110)])
    targets = revenue_targets(p, revenue, top_n=1, months=1, start="2020-02-01", end="2020-02-28")
    assert targets == {"2020-02-11": ["B"]}


def test_swaps_only_names_that_drop_out():
    res = run_rebalance(panel(), {"2020-01-13": ["A", "B"], "2020-02-11": ["B", "C"]}, 2, Config(), DATES[0], DATES[-1])
    assert res.trades["stock_id"].tolist() == ["A"] and res.trades.iloc[0]["exit_reason"] == "換股"
    held = res.open_positions.set_index("stock_id")
    assert sorted(held.index) == ["B", "C"]
    assert held.loc["B", "entry_date"] == "2020-01-13"  # 留下的不重買
    assert held.loc["B", "shares"] * 100 == pytest.approx(250_000, rel=0.01)


def test_limit_down_delays_sale_and_limit_up_leaves_cash():
    # 2/11 A 跌停鎖死賣不掉，隔天才賣；C 漲停鎖死買不到，留現金
    p = panel(one_line=[("2020-02-11", "A", -0.10), ("2020-02-11", "C", 0.10)])
    res = run_rebalance(p, {"2020-01-13": ["A", "B"], "2020-02-11": ["B", "C"]}, 2, Config(), DATES[0], DATES[-1])
    assert res.trades.iloc[0]["exit_date"] == "2020-02-12"
    assert res.open_positions["stock_id"].tolist() == ["B"]
    assert res.positions["2020-03-02"] == 1
