"""第五輪 F1：正式下市的持股在下市日出場、釋出格子（稽核腳本 t1 改寫成測試），加上診斷函式。"""

import numpy as np
import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import Features, PatternParams
from twswing.sim.diagnostics import halted_holdings, stuck_positions
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES, Book, Costs, Engine, Fixes, Position, State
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


def run(panel, fixes=R5_FIXES, delist_value="last_close"):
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


def test_still_trading_on_delisting_day_is_not_forced_out():
    # 下市日當天還有開盤價：不算正式下市（登記 F1 補句），不強制出場、記進診斷；之後才沒價格也不再判斷
    gone = {"A": set(range(331, N))}
    eng, st, _, trades = run(make({"A": A, "B": B}, VOLS, gone, {"A": D[330]}))
    assert not [t for t in trades if t.sid == "A" and t.side == "sell"]
    assert "A" in st.positions
    (rec,) = eng.delist_still_trading
    assert rec["stock_id"] == "A" and rec["date"] == D[330] and rec["delisted_on"] == D[330]


def test_zero_value_sensitivity_leaves_still_trading_holdings_alone():
    # 第二次審查建議 2：0 元敏感度只套在正式下市；下市日當天還有開盤價的不當 0 元、不出場，照樣記診斷
    gone = {"A": set(range(331, N))}
    eng, st, _, trades = run(make({"A": A, "B": B}, VOLS, gone, {"A": D[330]}), delist_value="zero")
    assert not [t for t in trades if t.sid == "A" and t.side == "sell"]
    assert "A" in st.positions and [r["date"] for r in eng.delist_still_trading] == [D[330]]


def test_still_trading_after_delisting_date_is_never_forced_out():
    # 分析師的合成案例：有 delisted_on，但之後照常有價格（上櫃轉上市、代號重用）。
    # 舊程式：下市日開盤賣、之後每次買進隔天又被「下市」賣掉
    a = np.full(N, 100.0)
    a[300:] = 112.0
    a[340:360] = 100.0  # 跌破均線出場
    a[400:] = 125.0  # 下市日以後再突破、再買
    vols = {"A": {300: 3_000_000, 400: 3_000_000}}
    eng, st, _, trades = run(make({"A": a}, vols, None, {"A": D[330]}))
    buys = [t for t in trades if t.sid == "A" and t.side == "buy"]
    assert any(t.date < D[330] for t in buys) and any(t.date > D[330] for t in buys)
    assert not [t for t in trades if "下市" in (t.reason or "")]
    assert [r["date"] for r in eng.delist_still_trading] == [D[330]]  # 只在第一個 ≥ 下市日的交易日判斷一次


def test_bought_on_or_after_delisting_date_is_not_handled():
    # 只處理下市日以前買的：進場日 ≥ 下市日的部位（例如接續的帳戶狀態）不強制出場
    panel = make({"A": A, "B": B}, VOLS, GONE, {"A": D[330]})
    book = Book(panel)
    eng = Engine(book, None, Costs(), stop_mode="close")
    st = State(cash=0)
    st.positions["A"] = Position("A", 1000, 112.0, D[330])
    trades = []
    eng.exit_delisted(330, st, trades)
    assert not trades and "A" in st.positions
    st.positions["A"] = Position("A", 1000, 112.0, D[329])
    eng.exit_delisted(330, st, trades)
    assert len(trades) == 1 and "A" not in st.positions


def test_fixes_default_on():
    assert Fixes().delist_exit and not LEGACY_FIXES.delist_exit
