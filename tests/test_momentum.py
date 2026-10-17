import numpy as np
import pandas as pd

from twswing.backtest.momentum import industry_targets, market_risk_off, momentum_targets, past_returns
from twswing.backtest.panel import Panel
from twswing.backtest.rebalance import run_rebalance
from twswing.config import Config

DATES = pd.Index(pd.bdate_range("2020-01-01", "2020-06-30").strftime("%Y-%m-%d"))
STOCKS = ["A", "B", "C", "D", "E", "F"]
N = len(DATES)


def panel(growth, index=None):
    """每檔每天固定成長 growth[股票]。"""
    close = pd.DataFrame({s: 100 * (1 + g) ** np.arange(N) for s, g in growth.items()}, index=DATES)
    return Panel(
        open=close.copy(), high=close * 1.01, low=close * 0.99, close=close,
        volume=pd.DataFrame(1000.0, index=DATES, columns=close.columns),
        trust_net=pd.DataFrame(index=DATES, columns=close.columns, dtype=float),
        in_universe=pd.DataFrame(True, index=DATES, columns=close.columns),
        index_close=pd.Series(100.0, index=DATES) if index is None else index,
        benchmark_close=pd.Series(100.0, index=DATES), names={s: s for s in close.columns},
    )


GROWTH = {"A": 0.004, "B": 0.003, "C": 0.002, "D": 0.001, "E": -0.001, "F": 0.0}


def test_past_returns_use_previous_close_only():
    p = panel(GROWTH)
    p.close.loc["2020-03-02", "E"] = 1_000.0  # 換股日當天的收盤不能用
    r = past_returns(p, "2020-03-02", 20)
    assert r.index[:2].tolist() == ["A", "B"] and r["E"] < 0


def test_momentum_picks_strongest_each_month():
    targets = momentum_targets(panel(GROWTH), 2, 20, "2020-02-01", "2020-04-30")
    assert list(targets) == ["2020-02-03", "2020-03-02", "2020-04-01"]
    assert all(v == ["A", "B"] for v in targets.values())


def test_industry_rotation_picks_best_industry_by_median():
    industries = {"A": "光電", "D": "光電", "F": "光電", "B": "半導體", "C": "半導體", "E": "半導體"}
    # 光電中位數 0.1%／天（D），半導體 0.2%／天（C）：選半導體，產業內取最強的 2 檔
    targets = industry_targets(panel(GROWTH), industries, 1, 2, 20, "2020-03-01", "2020-03-31")
    assert targets == {"2020-03-02": ["B", "C"]}
    # 不到 3 檔的產業不列入
    industries["E"] = "其他"
    targets = industry_targets(panel(GROWTH), industries, 1, 2, 20, "2020-03-01", "2020-03-31")
    assert targets == {"2020-03-02": ["A", "D"]}


def test_market_filter_sells_everything_and_waits_for_next_rebalance():
    # 加權指數 3/16 起跌破 60 日均線、4/10 站回：3/17 全部賣出，4 月第一個換股日（4/1）仍在均線下不買，5/1 才買回
    level = [100.0] * DATES.get_loc("2020-03-16") + [80.0] * (DATES.get_loc("2020-04-10") - DATES.get_loc("2020-03-16"))
    level += [120.0] * (N - len(level))
    index = pd.Series(level, index=DATES)
    p = panel(GROWTH, index)
    off = market_risk_off(p)
    assert off["2020-03-16"] and not off["2020-03-13"]
    targets = momentum_targets(p, 2, 20, "2020-02-01", "2020-06-30")
    res = run_rebalance(p, targets, 2, Config(), "2020-02-03", DATES[-1], risk_off=off)
    sold = res.trades[res.trades["exit_reason"] == "大盤濾網"]
    assert set(sold["exit_date"]) == {"2020-03-17"}
    assert res.positions["2020-04-15"] == 0 and res.positions["2020-05-04"] == 2
