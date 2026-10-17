import numpy as np
import pandas as pd
import pytest

from twswing.backtest.panel import Panel
from twswing.indicators import above, consecutive_positive, rsi, sma
from twswing.strategies import breakout, breakout_ma_exit, pullback, pullback_hold, trust_buying, trust_until_selling

N = 80
DATES = pd.Index([f"d{i:03d}" for i in range(N)])


def panel(close: list[float], volume: list[float] | None = None, trust: list[float] | None = None) -> Panel:
    c = pd.DataFrame({"X": close}, index=DATES, dtype=float)
    v = pd.DataFrame({"X": volume or [1000.0] * N}, index=DATES, dtype=float)
    t = pd.DataFrame({"X": trust or [0.0] * N}, index=DATES, dtype=float)
    return Panel(c, c, c, c, v, t, c.notna(), c["X"], c["X"], {})


def test_rsi_extremes_and_known_value():
    up = pd.DataFrame({"X": np.arange(10, dtype=float)})
    assert rsi(up, 2)["X"].iloc[-1] == 100
    # 漲 1、跌 2：Wilder 平滑起始值 avg_gain=0.5、avg_loss=1 → RSI = 100 - 100/1.5
    seq = pd.DataFrame({"X": [10.0, 11.0, 9.0]})
    assert rsi(seq, 2)["X"].iloc[-1] == pytest.approx(100 - 100 / 1.5)


def test_consecutive_positive():
    df = pd.DataFrame({"X": [1, 1, -1, 1, 1, 1]})
    assert consecutive_positive(df, 3)["X"].tolist() == [False, False, False, False, False, True]


def test_breakout_needs_new_high_volume_spike_and_uptrend():
    close = list(np.linspace(100, 130, N - 1)) + [131.0]
    vol = [1000.0] * (N - 1) + [2000.0]
    sig = breakout(panel(close, vol))
    assert sig.entry["X"].iloc[-1]
    # 同樣創高但沒有量
    assert not breakout(panel(close)).entry["X"].iloc[-1]


def test_trust_buying_three_days_in_uptrend():
    close = list(np.linspace(100, 130, N))
    trust = [0.0] * (N - 3) + [10.0, 20.0, 30.0]
    sig = trust_buying(panel(close, trust=trust))
    assert sig.entry["X"].iloc[-1] and not sig.entry["X"].iloc[-2]
    assert sig.score["X"].iloc[-1] == pytest.approx(60 / 1000)


def test_pullback_in_uptrend_and_exit_above_ma5():
    close = list(np.linspace(100, 160, N - 2)) + [150.0, 140.0]
    sig = pullback(panel(close))
    assert sig.entry["X"].iloc[-1]
    assert not sig.exit["X"].iloc[-1]


def test_sma_tolerates_isolated_missing_day():
    values = pd.DataFrame({"X": [float(i) for i in range(80)]})
    values.iloc[70] = np.nan
    ma = sma(values, 60)["X"]
    assert ma.iloc[70:].notna().all()


def test_above_ignores_floating_point_noise():
    a = pd.DataFrame({"X": [139.0]})
    b = pd.DataFrame({"X": [139.0 - 1.4e-14]})
    assert not above(a, b)["X"].iloc[0]


def test_breakout_variant_exits_below_20ma_without_time_stop():
    close = list(np.linspace(100, 130, N - 2)) + [131.0, 100.0]
    sig = breakout_ma_exit(panel(close))
    assert not sig.use_time_stop
    assert sig.exit["X"].iloc[-1] and not sig.exit["X"].iloc[-2]


def test_trust_variant_exits_after_two_days_of_net_selling():
    close = list(np.linspace(100, 130, N))
    trust = [10.0] * (N - 3) + [-5.0, 3.0, -1.0]
    sig = trust_until_selling(panel(close, trust=trust))
    assert not sig.exit["X"].iloc[-1]          # 賣超、買超、賣超：不連續
    trust2 = [10.0] * (N - 2) + [-5.0, -1.0]
    assert trust_until_selling(panel(close, trust=trust2)).exit["X"].iloc[-1]


def test_pullback_variant_has_no_early_exit():
    close = list(np.linspace(100, 160, N - 2)) + [150.0, 140.0]
    sig = pullback_hold(panel(close))
    assert sig.entry["X"].iloc[-1] and sig.exit is None and sig.use_time_stop
