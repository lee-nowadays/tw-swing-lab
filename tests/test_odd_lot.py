"""零股加收（Costs.odd_lot_extra）：整張不加、零股那部分每邊加，預設 0 時跟加這個功能之前一模一樣。"""
import numpy as np
import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.research import backtest as bt
from twswing.sim.engine import Book, Costs, Engine, Order, State

from test_sim import Script, bars

ODD = Costs(odd_lot_extra=0.002)


def _book(n=6, price=10.0):
    return Book(build_panel(pd.concat([bars("TAIEX", [100] * n), bars("1101", [price] * n)])))


def _value_for(shares, price, costs):
    """讓 engine 剛好買到 shares 股的預算（engine 估股數時把加收當全部零股算）。"""
    fill = price * (1 + costs.slippage)
    return shares * fill * (1 + costs.commission_rate * costs.commission_discount + costs.odd_lot_extra) + 1


def _buy_then_sell(shares, costs, price=10.0):
    book = _book(price=price)
    orders = {0: [Order("1101", "buy", value=_value_for(shares, price, costs))], 2: [Order("1101", "sell", reason="x")]}
    _, trades = Engine(book, Script(orders), costs).run(State(cash=1_000_000))
    buy, sell = trades
    assert buy.shares == sell.shares == shares
    return buy, sell


def test_odd_lot_only_charges_the_remainder():
    assert ODD.odd_lot(3000, 50.0) == 0
    assert ODD.odd_lot(1500, 50.0) == pytest.approx(500 * 50.0 * 0.002)
    assert ODD.odd_lot(999, 50.0) == pytest.approx(999 * 50.0 * 0.002)
    assert Costs().odd_lot(1500, 50.0) == 0  # 預設不加


def test_whole_lots_pay_nothing_extra():
    buy, sell = _buy_then_sell(2000, ODD)
    c = ODD
    assert buy.fee == pytest.approx(c.commission(2000 * buy.price))
    assert sell.fee == pytest.approx(c.commission(2000 * sell.price) + c.tax("1101", 2000 * sell.price))


def test_odd_part_pays_extra_each_side():
    buy, sell = _buy_then_sell(1500, ODD)
    c = ODD
    assert buy.fee == pytest.approx(c.commission(1500 * buy.price) + 500 * buy.price * 0.002)
    assert sell.fee == pytest.approx(c.commission(1500 * sell.price) + c.tax("1101", 1500 * sell.price)
                                     + 500 * sell.price * 0.002)
    # 同樣 1500 股、不加收：差額剛好是零股那 500 股兩邊各 0.2%
    b0, s0 = _buy_then_sell(1500, Costs())
    assert buy.fee - b0.fee == pytest.approx(500 * buy.price * 0.002)
    assert sell.fee - s0.fee == pytest.approx(500 * sell.price * 0.002)


def test_partial_trim_charges_odd_part():
    book = _book()
    eng = Engine(book, Script({0: [Order("1101", "buy", value=_value_for(2000, 10.0, ODD))]}), ODD)
    st, trades = State(cash=1_000_000), []
    eng.step(0, st, trades)
    eng.step(1, st, trades)
    eng.trim(2, st, 0.3, "trim", trades)  # 600 股，全部是零股
    t = trades[-1]
    assert t.shares == 600
    assert t.fee == pytest.approx(ODD.commission(600 * t.price) + ODD.tax("1101", 600 * t.price) + 600 * t.price * 0.002)


@pytest.mark.parametrize("price", [7.9, 37.3, 583.0, 1085.0])
def test_buy_all_cash_never_overspends(price):
    book = _book(price=price)
    for cash in (9_999.0, 100_000.0, 123_457.0, 500_000.0):
        eng = Engine(book, Script({0: [Order("1101", "buy", value=None)]}), ODD)
        st = State(cash=cash)
        _, trades = eng.run(st, end=book.dates[1])
        assert st.cash >= -1e-9
        if trades:
            t = trades[0]
            assert t.fee == pytest.approx(ODD.commission(t.shares * t.price) + ODD.odd_lot(t.shares, t.price))
            assert t.shares * t.price + t.fee <= cash + 1e-9


# ---- 預設 0：跟加零股加收之前的 engine（HEAD 1a40baf）跑出來的數字一模一樣 ----

def _scenario(costs):
    rng = np.random.default_rng(7)
    n = 40
    frames = [bars("TAIEX", [100] * n)]
    for sid, base in (("2330", 583.0), ("1101", 37.3), ("0050", 151.2), ("2603", 7.9)):
        c = base * np.cumprod(1 + rng.normal(0, 0.02, n))
        o = c * (1 + rng.normal(0, 0.005, n))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, n)))
        frames.append(bars(sid, c, opens=o, lows=lo))
    book = Book(build_panel(pd.concat(frames)))
    orders = {0: [Order("2330", "buy", value=180_000, stop=500.0), Order("1101", "buy", value=123_456),
                  Order("2603", "buy", value=7_777)],
              3: [Order("0050", "buy", value=None)],
              10: [Order("1101", "sell", reason="x"), Order("0050", "buy", value=50_000, add=True)],
              20: [Order("2330", "sell", reason="y"), Order("2603", "buy", value=1_000_000, add=True)],
              25: [Order("1101", "buy", value=None, stop=30.0)]}
    eng = Engine(book, Script(orders), costs)
    st, curve, trades = State(cash=500_000), [], []
    for i in range(n):
        eng.open_phase(i, st, trades)
        if i in (15, 30):
            eng.trim(i, st, {15: 0.37, 30: 0.5}[i], "trim", trades)
        curve.append(eng.close_phase(i, st, trades))
    return st, curve, trades


# 用改之前的 engine.py 跑同一個情境記下來的數字
BEFORE = [("2330", "buy", 306, 153.64784946534596), ("1101", "buy", 3331, 105.44508943125741),
          ("2603", "buy", 935, 20), ("0050", "buy", 1239, 161.22844322058958),
          ("1101", "sell", 3331, 426.307250898216), ("0050", "buy", 382, 42.668439292394844),
          ("2330", "sell", 114, 249.74372723854856), ("2603", "sell", 346, 28.09420856660141),
          ("0050", "sell", 600, 141.8518113788865), ("2330", "sell", 192, 365.2077171109255),
          ("2603", "buy", 40739, 254.8328607421915), ("2603", "sell", 20664, 606.5414259085709),
          ("0050", "sell", 511, 123.85102489856538)]


@pytest.mark.parametrize("costs", [Costs(), Costs(odd_lot_extra=0.0)])
def test_default_zero_matches_engine_before_change(costs):
    st, curve, trades = _scenario(costs)
    assert [(t.sid, t.side, t.shares) for t in trades] == [b[:3] for b in BEFORE]
    for t, b in zip(trades, BEFORE):
        assert t.fee == pytest.approx(b[3], rel=1e-12, abs=0)
        assert type(t.fee) is type(b[3])  # 最低手續費還是整數 20，存成 JSON 不會變成 20.0
    assert st.cash == pytest.approx(223377.91332735855, rel=1e-12)
    assert sum(curve) == pytest.approx(18211835.000733573, rel=1e-12)


def test_odd_lot_scenario_costs_more_and_cash_stays_positive():
    st0, _, _ = _scenario(Costs())
    st, _, trades = _scenario(ODD)
    assert 0 <= st.cash < st0.cash
    assert any(t.shares % 1000 for t in trades)


# ---- 法人重驗：基本成本、壓力測試、只報告的 0.5% 都有零股加收 ----

def test_recheck_costs_include_odd_lot():
    assert bt.RECHECK_COSTS.odd_lot_extra == 0.002 == bt.RECHECK_ODD_LOT_EXTRA
    assert bt.RECHECK_COSTS.commission_discount == 1.0
    assert Costs().odd_lot_extra == 0  # engine 預設不加，其他回測不受影響


def test_recheck_stress_runs_stack_odd_lot(monkeypatch):
    seen = []
    real = bt.engine_for

    def spy(ctx, strat, costs=None, **kw):
        seen.append(costs)
        return real(ctx, strat, costs=costs, **kw)
    monkeypatch.setattr(bt, "engine_for", spy)
    from twswing.sim.portfolios import StrategyConfig
    from test_backtest_run import _panel
    out = bt.recheck(_panel(20), StrategyConfig.load(), ["institutional"], log=lambda m: None)
    slips = {c.slippage for c in seen if c is not None}
    assert {0.001, bt.STRESS_SLIPPAGE, bt.RECHECK_EXTRA_SLIPPAGE} <= slips
    assert all(c.odd_lot_extra == 0.002 and c.commission_discount == 1.0 for c in seen if c is not None)
    r = out["institutional"]
    assert r["costs"]["odd_lot_extra"] == 0.002
    assert r["cost_stress"]["odd_lot_extra"] == 0.002 and r["cost_extra_report_only"]["odd_lot_extra"] == 0.002
    assert "零股" in r["criteria"] and "零股" in r["checks"]["e4_stress_pf"]["text"]
    assert any("法人重驗有算" in b for b in bt.known_biases())
