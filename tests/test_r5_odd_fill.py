"""第五輪 F3b：成交選項 odd_fill（預設關）。2020-10-26 以前零股只能盤後：零股部分改在成交日收盤成交。"""

import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.sim.engine import Book, Costs, Engine, Order, Position, State

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
B = "after_hours_before_2020"


class Script:
    def __init__(self, orders):
        self.orders = orders

    def decide(self, i, book, state):
        return self.orders.get(i, [])


def book_of(start, bars):
    """bars：[(開, 收)]，第 0 天是訊號日。"""
    dates = pd.bdate_range(start, periods=len(bars)).strftime("%Y-%m-%d")
    rows = [("TAIEX", d, 1, 1, 1, 1, 1, 1) for d in dates]
    rows += [("1234", d, o, max(o, c), min(o, c), c, 1e6, c * 1e6) for d, (o, c) in zip(dates, bars)]
    return Book(build_panel(pd.DataFrame(rows, columns=COLS)))


def buy(book, value, odd_fill=B, stop=None, cash=1_000_000):
    eng = Engine(book, Script({0: [Order("1234", "buy", value=value, stop=stop)]}), Costs(), stop_mode="close",
                 odd_fill=odd_fill)
    st = State(cash=cash)
    _, trades = eng.run(st, end=book.dates[1])
    return eng, st, [t for t in trades if t.side == "buy"]


def test_mixed_order_board_at_open_odd_at_close_before_2020():
    book = book_of("2019-03-01", [(50, 50), (50, 52)])
    eng, st, (t,) = buy(book, 120_000)
    n = t.shares  # 2,397 股：2 張開盤 50.05、397 股收盤 52.052
    assert n % 1000 and n // 1000 == 2
    assert t.price == pytest.approx((2000 * 50 * 1.001 + (n - 2000) * 52 * 1.001) / n)
    assert st.cash == pytest.approx(1_000_000 - n * t.price - t.fee)


def test_all_odd_lot_order_fills_at_close_and_open_after_2020():
    book = book_of("2019-03-01", [(500, 500), (500, 510)])
    _, _, (t,) = buy(book, 100_000)
    assert t.shares < 1000 and t.price == pytest.approx(510 * 1.001)
    book = book_of("2021-03-01", [(500, 500), (500, 510)])  # 盤中零股開始以後：照開盤
    _, _, (t,) = buy(book, 100_000)
    assert t.price == pytest.approx(500 * 1.001)


def test_default_is_open():
    book = book_of("2019-03-01", [(50, 50), (50, 52)])
    _, _, (t,) = buy(book, 120_000, odd_fill="open")
    assert t.price == pytest.approx(50 * 1.001)
    with pytest.raises(ValueError):
        Engine(book, Script({}), odd_fill="close")


def test_odd_part_skipped_when_close_limit_up_or_below_stop():
    book = book_of("2019-03-01", [(50, 50), (51, 55)])  # 收盤漲停
    eng, st, (t,) = buy(book, 120_000)
    assert t.shares == 2000 and t.price == pytest.approx(51 * 1.001)
    assert eng.skipped["buy_odd_after_hours_skip"] == 1 and st.cash == pytest.approx(1_000_000 - 2000 * t.price - t.fee)
    book = book_of("2019-03-01", [(50, 50), (50, 46)])  # 收盤 46 ≤ 停損 47
    eng, _, (t,) = buy(book, 120_000, stop=47.0)
    assert t.shares == 2000 and eng.skipped["buy_odd_after_hours_skip"] == 1
    book = book_of("2019-03-01", [(500, 500), (500, 450)])  # 整筆都是零股又跌破停損：整筆沒買
    eng, st, trades = buy(book, 100_000, stop=470.0)
    assert not trades and not st.positions and st.cash == 1_000_000
    assert dict(eng.skipped) == {"buy_odd_after_hours_skip": 1}


def test_sell_odd_part_at_close_before_2020():
    book = book_of("2019-03-01", [(50, 50), (50, 48)])
    st = State(cash=0.0, positions={"1234": Position("1234", 1500, 50.0, "2019-02-01")})
    eng = Engine(book, Script({0: [Order("1234", "sell")]}), Costs(), stop_mode="close", odd_fill=B)
    _, trades = eng.run(st, end=book.dates[1])
    (t,) = trades
    assert t.price == pytest.approx((1000 * 50 * 0.999 + 500 * 48 * 0.999) / 1500)


def test_sell_odd_part_on_close_limit_down_still_fills_but_is_counted():
    # 建議 4：成交日收盤鎖跌停，盤後零股不一定賣得掉；照登記仍算成交，只報告次數
    book = book_of("2019-03-01", [(50, 50), (49, 45)])  # 收盤 45 = 跌停
    st = State(cash=0.0, positions={"1234": Position("1234", 1500, 50.0, "2019-02-01")})
    eng = Engine(book, Script({0: [Order("1234", "sell")]}), Costs(), stop_mode="close", odd_fill=B)
    _, trades = eng.run(st, end=book.dates[1])
    (t,) = trades
    assert t.price == pytest.approx((1000 * 49 * 0.999 + 500 * 45 * 0.999) / 1500)
    assert eng.report_counts["sell_odd_after_hours_close_limit_down"] == 1 and not eng.skipped
    book = book_of("2019-03-01", [(50, 50), (50, 48)])  # 沒跌停：不記
    st = State(cash=0.0, positions={"1234": Position("1234", 1500, 50.0, "2019-02-01")})
    eng = Engine(book, Script({0: [Order("1234", "sell")]}), Costs(), stop_mode="close", odd_fill=B)
    eng.run(st, end=book.dates[1])
    assert not eng.report_counts
