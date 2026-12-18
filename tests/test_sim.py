import numpy as np
import pandas as pd

from twswing.analysis.etf import EtfRule, EtfStrategy, on_signal, target_assets
from twswing.analysis.panel import build_panel
from twswing.analysis.regime import RegimeParams, combine_with_etf, compute_regime
from twswing.sim.engine import Book, Engine, Order, State


def bars(sid, closes, start="2020-01-01", opens=None, lows=None):
    dates = pd.bdate_range(start, periods=len(closes)).strftime("%Y-%m-%d")
    closes = np.asarray(closes, float)
    opens = closes if opens is None else np.asarray(opens, float)
    lows = np.minimum(opens, closes) if lows is None else np.asarray(lows, float)
    return pd.DataFrame({"stock_id": sid, "date": dates, "open": opens, "high": np.maximum(opens, closes),
                         "low": lows, "close": closes, "volume": 1000, "turnover": 1000 * closes})


class Script:
    def __init__(self, orders):
        self.orders = orders

    def decide(self, i, book, state):
        return self.orders.get(i, [])


def test_buy_next_open_and_stop_loss():
    taiex = bars("TAIEX", [100] * 6)
    stock = bars("1101", [10, 10, 11, 10, 9, 9], opens=[10, 10, 10.5, 10, 9.5, 9], lows=[10, 10, 10.4, 9.7, 8.9, 9])
    book = Book(build_panel(pd.concat([taiex, stock])))
    eng = Engine(book, Script({0: [Order("1101", "buy", value=100_000, stop=9.0)]}))
    st = State(cash=100_000)
    curve, trades = eng.run(st)
    buy, sell = trades
    assert buy.date == book.dates[1] and abs(buy.price - 10 * 1.001) < 1e-9
    assert sell.reason == "停損" and sell.date == book.dates[4] and abs(sell.price - 9.0 * 0.999) < 1e-9
    assert st.positions == {} and st.cash < 100_000 * 0.9
    assert len(curve) == 6


def test_state_roundtrip_continues():
    taiex = bars("TAIEX", [100] * 6)
    stock = bars("1101", [10, 10, 11, 12, 13, 14])
    book = Book(build_panel(pd.concat([taiex, stock])))
    strat = Script({0: [Order("1101", "buy", value=None)]})
    a = State(cash=100_000)
    Engine(book, strat).run(a)
    b = State(cash=100_000)
    Engine(book, strat).run(b, end=book.dates[2])
    b = State.from_dict(b.to_dict())
    Engine(book, strat).run(b)
    assert abs(a.equity - b.equity) < 1e-6


def test_etf_ma_rule_with_band():
    m = pd.Series([100.0] * 10 + [110, 101, 99, 97, 104])
    on = on_signal(EtfRule("ma", n=5, band=0.02), m)
    assert not on.iloc[9] and on.iloc[10] and on.iloc[11] and not on.iloc[13]
    t = target_assets(EtfRule("ma", n=5, off="0050"), m)
    assert t.iloc[10] == "00631L" and t.iloc[13] == "0050"


def test_etf_strategy_switches():
    taiex = bars("TAIEX", [100] * 8)
    etf = pd.concat([bars("00631L", [20] * 8), bars("0050", [50] * 8)])
    book = Book(build_panel(pd.concat([taiex, etf])))
    targets = pd.Series(["00631L", "00631L", "0050", "0050", "", "", "00631L", "00631L"])
    curve, trades = Engine(book, EtfStrategy(targets)).run(State(cash=100_000))
    assert [(t.sid, t.side) for t in trades] == [("00631L", "buy"), ("00631L", "sell"), ("0050", "buy"),
                                                 ("0050", "sell"), ("00631L", "buy")]


def test_light_red_when_etf_off():
    m = pd.Series(np.linspace(100, 200, 300))
    taiex = bars("TAIEX", m)
    panel = build_panel(taiex)
    reg = compute_regime(panel)
    on = pd.Series(False, index=reg.index)
    on.iloc[-1] = True
    out = combine_with_etf(reg, on, RegimeParams())
    assert out["light"].iloc[-2] == "red" and out["exposure"].iloc[-2] == 0
    assert out["light"].iloc[-1] == "green" and out["exposure"].iloc[-1] == 1.0


def test_stocks_ignore_light():
    m = pd.Series(np.linspace(100, 200, 300))
    panel = build_panel(bars("TAIEX", m))
    reg = compute_regime(panel)
    on = pd.Series(False, index=reg.index)
    out = combine_with_etf(reg, on, RegimeParams(), stocks_follow_light=False)
    assert out["light"].iloc[-1] == "red"  # 燈號照樣管 ETF
    assert out["stock_exposure"].iloc[-1] == 1.0  # 個股格子不受燈號影響
    assert abs(out["exposure"].iloc[-1] - 0.3) < 1e-9
