import math

import numpy as np
import pandas as pd
import pytest

from twswing.backtest.engine import run_backtest
from twswing.backtest.panel import Panel
from twswing.config import AccountConfig, Config, RiskConfig
from twswing.strategies import Signals

DATES = [f"2024-01-{d:02d}" for d in range(2, 14)]  # 12 個交易日
CFG = Config(risk=RiskConfig(stop_loss_pct=0.07, max_holding_days=10, market_ma_days=2))


def make_panel(closes: dict[str, list[float]], index_up: bool = True, one_line: dict | None = None) -> Panel:
    close = pd.DataFrame(closes, index=DATES, dtype=float)
    high, low = close * 1.01, close * 0.99
    for (sid, day) in (one_line or {}):
        high.loc[day, sid] = low.loc[day, sid] = close.loc[day, sid]
    index = pd.Series(np.arange(len(DATES), dtype=float) * (1 if index_up else -1) + 100, index=DATES)
    return Panel(
        open=close.copy(),
        high=high,
        low=low,
        close=close,
        volume=pd.DataFrame(1000.0, index=DATES, columns=close.columns),
        trust_net=pd.DataFrame(0.0, index=DATES, columns=close.columns),
        in_universe=pd.DataFrame(True, index=DATES, columns=close.columns),
        index_close=index,
        benchmark_close=index,
        names={},
    )


def signal_on(panel: Panel, entries: dict[str, str], scores: dict[str, float] | None = None) -> Signals:
    entry = pd.DataFrame(False, index=DATES, columns=panel.stocks)
    for sid, day in entries.items():
        entry.loc[day, sid] = True
    score = pd.DataFrame(0.0, index=DATES, columns=panel.stocks)
    for sid, s in (scores or {}).items():
        score[sid] = s
    return Signals(entry=entry, score=score)


def run(panel, signals, cfg=CFG):
    return run_backtest(panel, signals, cfg, DATES[0], DATES[-1], "T")


def test_buys_next_open_with_risk_based_size_and_costs():
    p = make_panel({"X": [100.0] * 12})
    res = run(p, signal_on(p, {"X": DATES[2]}))
    pos = res.open_positions.iloc[0]
    price = 100 * 1.001
    expected_shares = math.floor((500_000 * 0.01 / 0.07) / (price * (1 + 0.001425 * 0.6)))
    assert pos["entry_date"] == DATES[3]
    assert pos["entry_price"] == pytest.approx(price)
    assert pos["shares"] == expected_shares
    # 買進成本 = 股數 × 價格 + 手續費
    cost = expected_shares * price
    assert res.equity.iloc[3] == pytest.approx(500_000 - cost - cost * 0.001425 * 0.6 + expected_shares * 100)


def test_stop_loss_on_close_exits_next_open():
    closes = [100.0, 100, 100, 100, 92, 92, 92, 92, 92, 92, 92, 92]
    p = make_panel({"X": closes})
    res = run(p, signal_on(p, {"X": DATES[2]}))
    t = res.trades.iloc[0]
    assert (t["exit_reason"], t["exit_date"]) == ("停損", DATES[5])
    assert t["exit_price"] == pytest.approx(92 * 0.999)
    proceeds = t["shares"] * t["exit_price"]
    entry_cost = t["shares"] * 100.1 * (1 + 0.001425 * 0.6)
    assert t["pnl"] == pytest.approx(proceeds * (1 - 0.001425 * 0.6 - 0.003) - entry_cost)


def test_time_stop_after_max_holding_days():
    cfg = Config(risk=RiskConfig(max_holding_days=3, market_ma_days=2))
    p = make_panel({"X": [100.0] * 12})
    res = run(p, signal_on(p, {"X": DATES[2]}), cfg)
    t = res.trades.iloc[0]
    assert (t["entry_date"], t["exit_date"], t["exit_reason"], t["holding_days"]) == (
        DATES[3], DATES[6], "持有期滿", 3,
    )


def test_limit_up_locked_open_cannot_buy():
    closes = [100.0, 100, 100, 110, 110, 110, 110, 110, 110, 110, 110, 110]
    p = make_panel({"X": closes}, one_line={("X", DATES[3]): True})
    res = run(p, signal_on(p, {"X": DATES[2]}))
    assert res.trades.empty and res.open_positions.empty


def test_limit_down_locked_delays_sell():
    closes = [100.0, 100, 100, 100, 92, 82.8, 82.8, 82.8, 82.8, 82.8, 82.8, 82.8]
    p = make_panel({"X": closes}, one_line={("X", DATES[5]): True})
    res = run(p, signal_on(p, {"X": DATES[2]}))
    t = res.trades.iloc[0]
    assert (t["exit_reason"], t["exit_date"]) == ("停損", DATES[6])


def test_market_filter_blocks_new_entries():
    p = make_panel({"X": [100.0] * 12}, index_up=False)
    res = run(p, signal_on(p, {"X": DATES[2]}))
    assert res.trades.empty and res.open_positions.empty


def test_max_positions_keeps_highest_scores():
    cfg = Config(account=AccountConfig(max_positions=2), risk=RiskConfig(market_ma_days=2))
    p = make_panel({"A": [100.0] * 12, "B": [100.0] * 12, "C": [100.0] * 12})
    sig = signal_on(p, {"A": DATES[2], "B": DATES[2], "C": DATES[2]}, scores={"A": 1, "B": 3, "C": 2})
    res = run(p, sig, cfg)
    assert sorted(res.open_positions["stock_id"]) == ["B", "C"]


def test_strategy_exit_signal():
    p = make_panel({"X": [100.0] * 12})
    sig = signal_on(p, {"X": DATES[2]})
    sig.exit = pd.DataFrame(False, index=DATES, columns=p.stocks)
    sig.exit.loc[DATES[4], "X"] = True
    t = run(p, sig).trades.iloc[0]
    assert (t["exit_reason"], t["exit_date"]) == ("策略出場", DATES[5])


def test_delisted_position_is_closed_at_last_price():
    closes = [100.0] * 6 + [np.nan] * 6
    p = make_panel({"X": closes})
    p.delisted_on = {"X": DATES[5]}
    t = run(p, signal_on(p, {"X": DATES[2]})).trades.iloc[0]
    assert (t["exit_reason"], t["exit_date"], t["exit_price"]) == ("下市", DATES[6], 100.0)


def test_halted_stock_without_delisting_stays_held():
    # 停牌不代表下市：不能因為「之後沒有價格」就提前用停牌前價格出場
    closes = [100.0] * 6 + [np.nan] * 6
    p = make_panel({"X": closes})
    res = run(p, signal_on(p, {"X": DATES[2]}))
    assert res.trades.empty
    assert res.open_positions["stock_id"].tolist() == ["X"]


def test_limit_down_lock_detected_on_first_day_after_halt():
    closes = [100.0, 100, 100, 100, 92, np.nan, np.nan, 82.8, 82.8, 82.8, 82.8, 82.8]
    p = make_panel({"X": closes}, one_line={("X", DATES[7]): True})
    t = run(p, signal_on(p, {"X": DATES[2]})).trades.iloc[0]
    # 停損訊號在 DATES[4]；DATES[7] 復牌即跌停鎖死賣不掉，順延到 DATES[8]
    assert (t["exit_reason"], t["exit_date"]) == ("停損", DATES[8])


def test_strategy_without_time_stop_keeps_holding():
    cfg = Config(risk=RiskConfig(max_holding_days=3, market_ma_days=2))
    p = make_panel({"X": [100.0] * 12})
    sig = signal_on(p, {"X": DATES[2]})
    sig.use_time_stop = False
    res = run(p, sig, cfg)
    assert res.trades.empty
    assert res.open_positions["holding_days"].iloc[0] == 9
