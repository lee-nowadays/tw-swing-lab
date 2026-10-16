import pandas as pd

from twswing.backtest.metrics import check_criteria, summarize
from twswing.backtest.report import period_returns

DAYS = ["2020-01-02", "2020-06-30", "2021-01-04", "2021-12-30"]
BENCH = summarize(pd.Series([100.0, 90, 120, 130], index=DAYS))


def _trades(n):
    return pd.DataFrame({"pnl": [1.0] * n, "return": [0.01] * n, "holding_days": [5] * n})


def test_zero_trade_strategy_fails_every_criterion_that_matters():
    flat = summarize(pd.Series([100.0] * 4, index=DAYS), _trades(0))
    results = check_criteria(flat, {"0050": BENCH})
    assert not results[0].passed and not results[2].passed


def test_negative_return_cannot_pass_ratio_criterion():
    # 年化為負時，回撤大反而讓比值接近 0；不能因此「優於 0050」
    losing = summarize(pd.Series([100.0, 60, 50, 95], index=DAYS), _trades(150))
    bench_losing = summarize(pd.Series([100.0, 98, 90, 92], index=DAYS))
    assert losing["return_over_drawdown"] > bench_losing["return_over_drawdown"]
    assert not check_criteria(losing, {"0050": bench_losing})[0].passed


def test_period_returns_chain_from_previous_period_end():
    eq = pd.Series([100.0, 110, 99, 120], index=["2020-01-02", "2020-01-31", "2020-02-03", "2020-02-28"])
    monthly = period_returns(eq, 7)
    assert abs(monthly["2020-01"] - 0.10) < 1e-12
    assert abs(monthly["2020-02"] - (120 / 110 - 1)) < 1e-12


def test_ratio_must_beat_every_benchmark():
    good = summarize(pd.Series([100.0, 98, 120, 140], index=DAYS), _trades(150))
    weak = summarize(pd.Series([100.0, 99, 101, 102], index=DAYS))
    strong = summarize(pd.Series([100.0, 95, 150, 300], index=DAYS))
    assert check_criteria(good, {"0050": weak})[0].passed
    assert not check_criteria(good, {"0050": weak, "00631L": strong})[0].passed
