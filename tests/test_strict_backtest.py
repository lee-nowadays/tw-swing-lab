"""回測變嚴格：漲跌停、開盤低於停損、收盤停損、當天成交值前 N 名、年度再平衡、只用樣本內挑選。"""

import numpy as np
import pandas as pd

from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import Features, PatternParams, signals, top_turnover
from twswing.sim import engine as engine_mod
from twswing.sim.engine import Book, Engine, Order, State
from twswing.sim.portfolios import _run_rebalanced
from twswing.analysis.etf import EtfStrategy


def bars(sid, closes, start="2020-01-01", opens=None, highs=None, lows=None, turnover=None):
    dates = pd.bdate_range(start, periods=len(closes)).strftime("%Y-%m-%d")
    closes = np.asarray(closes, float)
    opens = closes if opens is None else np.asarray(opens, float)
    highs = np.maximum(opens, closes) if highs is None else np.asarray(highs, float)
    lows = np.minimum(opens, closes) if lows is None else np.asarray(lows, float)
    to = 1000 * closes if turnover is None else np.asarray(turnover, float)
    return pd.DataFrame({"stock_id": sid, "date": dates, "open": opens, "high": highs, "low": lows,
                         "close": closes, "volume": 1000, "turnover": to})


class Script:
    def __init__(self, orders):
        self.orders = orders

    def decide(self, i, book, state):
        return self.orders.get(i, [])


def test_no_buy_when_open_at_limit_up(monkeypatch):
    monkeypatch.setattr(engine_mod, "MAX_GAP_UP", None)  # 這裡只看漲停；跳空 4% 不追另外測
    stock = bars("1101", [10, 10, 11, 11, 11], opens=[10, 10, 10.98, 11, 11])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 5), stock])))
    eng = Engine(book, Script({1: [Order("1101", "buy", value=50_000, stop=9.0)]}))
    _, trades = eng.run(State(cash=100_000))
    assert trades == [] and eng.skipped["buy_open_limit_up"] == 1
    # 同一天不檢查漲跌停就會買到
    eng = Engine(book, Script({1: [Order("1101", "buy", value=50_000, stop=9.0)]}), price_limits=False)
    _, trades = eng.run(State(cash=100_000))
    assert [t.side for t in trades] == ["buy"]


def test_limit_was_7pct_before_june_2015(monkeypatch):
    monkeypatch.setattr(engine_mod, "MAX_GAP_UP", None)  # 這裡只看漲停；跳空 4% 不追另外測
    # 2015 年 5 月：開盤 +6.9% 就是漲停，不買；同樣漲幅在 2015 年 7 月可以買
    for start, bought in (("2015-05-04", False), ("2015-07-01", True)):
        stock = bars("1101", [10, 10, 10.69, 10.7], opens=[10, 10, 10.69, 10.7], start=start)
        book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4, start=start), stock])))
        _, trades = Engine(book, Script({1: [Order("1101", "buy", value=50_000)]})).run(State(cash=100_000))
        assert bool(trades) is bought


def test_stop_not_filled_while_locked_limit_down():
    # 第 3 天一整天鎖跌停（9.0）：停損賣不掉；第 4 天開盤 8.5 才賣掉
    stock = bars("1101", [10, 10, 10, 9.0, 8.6, 8.6],
                 opens=[10, 10, 10, 9.0, 8.5, 8.6], highs=[10, 10, 10, 9.0, 8.7, 8.6], lows=[10, 10, 10, 9.0, 8.4, 8.6])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 6), stock])))
    eng = Engine(book, Script({0: [Order("1101", "buy", value=50_000, stop=9.5)]}))
    _, trades = eng.run(State(cash=100_000))
    sell = trades[-1]
    assert sell.side == "sell" and sell.date == book.dates[4]
    assert abs(sell.price - 8.5 * 0.999) < 1e-9
    assert eng.skipped["stop_locked_limit_down"] == 1


def test_sell_at_open_waits_while_locked_limit_down():
    stock = bars("1101", [10, 10, 9.0, 8.6], opens=[10, 10, 9.0, 8.5], highs=[10, 10, 9.0, 8.7], lows=[10, 10, 9.0, 8.4])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), stock])))
    eng = Engine(book, Script({0: [Order("1101", "buy", value=50_000)], 1: [Order("1101", "sell", reason="出場")]}))
    _, trades = eng.run(State(cash=100_000))
    assert trades[-1].side == "sell" and trades[-1].date == book.dates[3]


def test_skip_buy_when_open_at_or_below_stop():
    stock = bars("1101", [10, 10, 9.4, 9.5], opens=[10, 10, 9.5, 9.5])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), stock])))
    eng = Engine(book, Script({1: [Order("1101", "buy", value=50_000, stop=9.5)]}))
    _, trades = eng.run(State(cash=100_000))
    assert trades == [] and eng.skipped["buy_open_below_stop"] == 1


def test_close_stop_mode_sells_next_open_only_after_close_below():
    # 第 2 天盤中碰到停損但收盤站回：intraday 會賣、close 不賣；第 3 天收盤跌破：close 在第 4 天開盤賣
    stock = bars("1101", [10, 10, 9.8, 9.3, 9.1, 9.1],
                 opens=[10, 10, 10, 9.7, 9.2, 9.1], lows=[10, 10, 9.4, 9.2, 9.0, 9.1])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 6), stock])))
    orders = {0: [Order("1101", "buy", value=50_000, stop=9.5)]}
    _, intraday = Engine(book, Script(orders)).run(State(cash=100_000))
    assert intraday[-1].reason == "停損" and intraday[-1].date == book.dates[2]
    st = State(cash=100_000)
    _, close = Engine(book, Script(orders), stop_mode="close").run(st)
    assert close[-1].reason == "收盤跌破停損價" and close[-1].date == book.dates[4]
    assert abs(close[-1].price - 9.2 * 0.999) < 1e-9 and st.positions == {}


def test_close_stop_pending_survives_state_roundtrip():
    stock = bars("1101", [10, 10, 9.3, 9.1], opens=[10, 10, 9.7, 9.2])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), stock])))
    orders = {0: [Order("1101", "buy", value=50_000, stop=9.5)]}
    st = State(cash=100_000)
    Engine(book, Script(orders), stop_mode="close").run(st, end=book.dates[2])
    st = State.from_dict(st.to_dict())
    _, trades = Engine(book, Script(orders), stop_mode="close").run(st)
    assert trades[-1].date == book.dates[3] and st.positions == {}


def test_point_in_time_top_turnover():
    # A 一開始成交值大、後來變小；B 相反。每天只看當天以前 40 個日曆天的平均
    n = 120
    a = bars("1101", [10] * n, turnover=[1e9] * 60 + [1e6] * 60)
    b = bars("1102", [10] * n, turnover=[1e6] * 60 + [1e9] * 60)
    panel = build_panel(pd.concat([bars("TAIEX", [100] * n), a, b]))
    top = top_turnover(panel, n=1)
    assert top["1101"].iloc[30] and not top["1102"].iloc[30]
    assert top["1102"].iloc[-1] and not top["1101"].iloc[-1]
    # 換手只看過去：第 60 天（B 剛變大）還是 A 的平均比較高
    assert top["1101"].iloc[60]
    assert (top.sum(axis=1) == 1).all()


def test_signals_restricted_to_universe():
    n = 300
    rng = np.random.default_rng(0)
    up = 50 * np.exp(np.cumsum(rng.normal(0.003, 0.01, n)))
    frames = [bars("TAIEX", [100] * n)]
    for k, to in enumerate([5e9, 1e9, 2e8]):
        frames.append(bars(str(1101 + k), up, turnover=np.full(n, to)))
    panel = build_panel(pd.concat(frames))
    p = PatternParams("momentum", opts=(("top", 0.0),))
    full = signals(Features(panel), p).entry
    top2 = signals(Features(panel, universe_top_n=2), p).entry
    assert full["1103"].any() and not top2["1103"].any()
    assert (top2["1101"] == full["1101"]).all()


def test_annual_rebalance_restores_weights():
    # 核心漲一倍、衛星不動：隔年第一個交易日開盤調回 70/30，總資產只少成本
    dates = pd.bdate_range("2020-12-21", "2021-01-08").strftime("%Y-%m-%d")
    n = len(dates)
    core = np.where(dates < "2020-12-28", 20.0, 40.0)
    frames = [bars("TAIEX", [100] * n, start="2020-12-21"), bars("0050", core, start="2020-12-21"),
              bars("1101", [10] * n, start="2020-12-21")]
    book = Book(build_panel(pd.concat(frames)))
    engines = [Engine(book, EtfStrategy(pd.Series("0050", index=range(n)))),
               Engine(book, Script({0: [Order("1101", "buy", value=None)]}))]
    states = [State(cash=70_000), State(cash=30_000)]
    curve, trades = _run_rebalanced(engines, [0.7, 0.3], states, None, None)
    jan = [i for i, d in enumerate(book.dates) if d.startswith("2021")][0]
    before, after = curve.iloc[jan - 1], curve.iloc[jan]
    assert 0.995 * before < after <= before
    core_v, sat_v = states[0].equity, states[1].equity
    assert abs(core_v / (core_v + sat_v) - 0.7) < 0.01
    assert any(t.reason == "年度再平衡" and t.sid == "0050" and t.side == "sell" for t in trades)
    assert "0050" in states[0].positions and states[0].cash < 1000


def test_no_chasing_gap_up_over_4pct():
    # 訊號日收盤 10：隔天開盤 10.45（+4.5%）不買、記原因；開盤 10.35（+3.5%）照買；ETF 不檢查
    for op, bought in ((10.45, False), (10.35, True)):
        stock = bars("1101", [10, 10, 10.5, 10.5], opens=[10, 10, op, 10.5])
        book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), stock])))
        eng = Engine(book, Script({1: [Order("1101", "buy", value=50_000, stop=9.0, signal_date=book.dates[1])]}))
        _, trades = eng.run(State(cash=100_000))
        assert bool(trades) is bought
        if not bought:
            assert eng.skipped["buy_gap_up"] == 1
            log = eng.skip_log[0]
            assert log["date"] == book.dates[2] and log["stock_id"] == "1101" and "4%" in log["reason"]
    etf = bars("0050", [10, 10, 10.5, 10.5], opens=[10, 10, 10.6, 10.5])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), etf])))
    _, trades = Engine(book, Script({1: [Order("0050", "buy", value=None)]})).run(State(cash=100_000))
    assert [t.side for t in trades] == ["buy"]


def test_skip_when_stop_was_capped_only_if_switched_on():
    stock = bars("1101", [10, 10, 10.2, 10.3])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), stock])))
    order = lambda: {1: [Order("1101", "buy", value=50_000, stop=9.0, stop_capped=True)]}  # noqa: E731
    _, trades = Engine(book, Script(order())).run(State(cash=100_000))
    assert [t.side for t in trades] == ["buy"]  # 預設關：照買
    eng = Engine(book, Script(order()), skip_capped=True)
    _, trades = eng.run(State(cash=100_000))
    assert trades == [] and eng.skipped["buy_stop_too_far"] == 1 and "停損" in eng.skip_log[0]["reason"]


def test_no_open_price_is_recorded():
    stock = bars("1101", [10, 10, 10, 10])
    stock.loc[2, "open"] = np.nan
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), stock])))
    eng = Engine(book, Script({1: [Order("1101", "buy", value=50_000)]}))
    _, trades = eng.run(State(cash=100_000))
    assert trades == [] and eng.skipped["buy_no_open"] == 1


def test_capped_flag_marks_stops_cut_to_max_stop():
    from twswing.analysis.patterns import Features
    closes = np.r_[np.full(30, 100.0), 100.0]
    lows = np.r_[np.full(30, 99.0), 99.0]
    lows[22] = 80.0  # 10 日內最低 80：離收盤 20%，比上限 10% 遠
    stock = bars("2330", closes, lows=lows, turnover=np.full(31, 1e8))
    info = pd.DataFrame({"stock_id": ["2330"], "name": ["測試"], "is_common": [True]})
    f = Features(build_panel(pd.concat([bars("TAIEX", closes), stock]), None, None, None, info))
    raw = f.l.rolling(10).min()
    assert bool(f.too_far(raw, 0.10)["2330"].iloc[-1]) and abs(f.cap_stop(raw, 0.10)["2330"].iloc[-1] - 90) < 1e-9
    assert not bool(f.too_far(raw, 0.25)["2330"].iloc[-1])
