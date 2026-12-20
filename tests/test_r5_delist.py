"""第五輪 F1：正式下市的持股在下市日出場、釋出格子（稽核腳本 t1 改寫成測試），加上診斷函式。"""

import numpy as np
import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import Features, PatternParams
from twswing.sim.diagnostics import halted_holdings, stuck_positions
from twswing.sim.engine import LEGACY_FIXES, Book, Costs, Engine, Fixes, State
from twswing.sim.stock_strategy import StockStrategy

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
P = [PatternParams("breakout", trail_ma=50, max_stop=0.10, opts=(("n", 60), ("vol", 1.5)))]
N = 460
D = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2018-01-01", periods=N)]


def make(paths, vols, drop=None, delisted=None):
    rows = [("TAIEX", d, 10000, 10000, 10000, 10000, 1e9, 1e12) for d in D]
    for sid, c in paths.items():
        for i, d in enumerate(D):
            if drop and i in drop.get(sid, set()):
                continue
            v = vols.get(sid, {}).get(i, 1_000_000)
            rows.append((sid, d, c[i], c[i] * 1.005, c[i] * 0.995, c[i], v, c[i] * max(v, 1)))
    stocks = pd.DataFrame({"stock_id": list(paths), "name": list(paths), "is_common": True,
                           "delisted_on": [(delisted or {}).get(s) for s in paths]})
    return build_panel(pd.DataFrame(rows, columns=COLS), stocks=stocks)


def run(panel, fixes=None, delist_value="last_close"):
    book = Book(panel)
    strat = StockStrategy(book, Features(panel, universe_top_n=0), P, pd.Series(1.0, index=panel.dates), 1)
    eng = Engine(book, strat, Costs(), stop_mode="close", fixes=fixes, delist_value=delist_value)
    st = State(cash=500_000)
    curve, trades = eng.run(st)
    return eng, st, curve, trades


A = np.full(N, 100.0)
A[300:] = 112.0
B = np.full(N, 100.0)
B[380:] = 112.0
VOLS = {"A": {300: 3_000_000}, "B": {380: 3_000_000}}
GONE = {"A": set(range(320, N))}  # A 從第 320 天起沒有價格


def test_legacy_engine_keeps_delisted_stock_forever():
    eng, st, _, trades = run(make({"A": A, "B": B}, VOLS, GONE, {"A": D[330]}), fixes=LEGACY_FIXES)
    assert list(st.positions) == ["A"] and not [t for t in trades if t.sid == "B"]
    stuck = stuck_positions(eng.book, st)
    assert stuck[0]["stock_id"] == "A" and stuck[0]["last_price_date"] == D[319] and stuck[0]["delisted_on"] == D[330]
    assert stuck[0]["stuck_days"] == N - 1 - 319
    halted = halted_holdings([eng])
    assert halted[0]["stock_id"] == "A" and halted[0]["halted_days"] == N - 320


def test_delisted_position_exits_on_delisting_day_and_frees_the_slot():
    eng, st, _, trades = run(make({"A": A, "B": B}, VOLS, GONE, {"A": D[330]}))
    out = [t for t in trades if t.sid == "A" and t.side == "sell"]
    assert len(out) == 1 and out[0].date == D[330] and out[0].price == pytest.approx(112.0)  # 最後收盤，不加滑價
    assert "下市" in out[0].reason and out[0].fee > 0
    assert any(t.sid == "B" and t.side == "buy" for t in trades) and "A" not in st.positions


def test_long_halt_without_delisting_is_not_forced_out():
    # 長期停牌（之後恢復）沒有 delisted_on：照舊佔格子，停牌時真的賣不掉
    halt = {"A": set(range(320, 400))}
    eng, st, _, trades = run(make({"A": A, "B": B}, VOLS, halt))
    assert not [t for t in trades if t.sid == "A" and t.side == "sell" and t.date < D[400]]
    assert not [t for t in trades if t.sid == "B" and t.side == "buy" and t.date < D[400]]


def test_zero_value_sensitivity():
    _, _, _, trades = run(make({"A": A, "B": B}, VOLS, GONE, {"A": D[330]}), delist_value="zero")
    (out,) = [t for t in trades if t.sid == "A" and t.side == "sell"]
    buy = next(t for t in trades if t.sid == "A" and t.side == "buy")
    assert out.price == 0 and out.fee == 0 and out.pnl == pytest.approx(-(buy.shares * buy.price + buy.fee))


def test_still_trading_on_delisting_day_sells_at_open():
    gone = {"A": set(range(331, N))}
    _, _, _, trades = run(make({"A": A, "B": B}, VOLS, gone, {"A": D[330]}))
    (out,) = [t for t in trades if t.sid == "A" and t.side == "sell"]
    assert out.date == D[330] and out.price == pytest.approx(112.0 * 0.999)


def test_fixes_default_on():
    assert Fixes().delist_exit and not LEGACY_FIXES.delist_exit
