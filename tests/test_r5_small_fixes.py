"""第五輪 F6（現金不變負）、F8（ETF 停牌時不重複掛賣單、search_pattern／重驗帶 skip_if_stop_capped）。"""

import pandas as pd
import pytest

from twswing.analysis.etf import EtfStrategy
from twswing.analysis.panel import build_panel
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES, Book, Costs, Engine, Order, Position, State

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]


class Script:
    def __init__(self, orders):
        self.orders = orders

    def decide(self, i, book, state):
        return self.orders.get(i, [])


def book_of(sid, closes, missing=()):
    dates = pd.bdate_range("2024-01-01", periods=len(closes)).strftime("%Y-%m-%d")
    rows = [("TAIEX", d, 1, 1, 1, 1, 1, 1) for d in dates]
    rows += [(sid, d, c, c, c, c, 1e6, c * 1e6) for k, (d, c) in enumerate(zip(dates, closes)) if k not in missing]
    return Book(build_panel(pd.DataFrame(rows, columns=COLS)))


@pytest.mark.parametrize("fixes,negative", [(R5_FIXES, False), (LEGACY_FIXES, True), (None, True)])
def test_cash_never_goes_negative(fixes, negative):
    # 現金 2,000、股價 5.03：最低手續費 20 元比預留的多，舊做法只扣一股，現金 −8.8 元
    book = book_of("1234", [5.03] * 3)
    st = State(cash=2000.0)
    eng = Engine(book, Script({0: [Order("1234", "buy", value=5000)]}), Costs(), price_limits=False, fixes=fixes)
    eng.run(st)
    assert (st.cash < 0) == negative and st.positions["1234"].shares > 0
    if not negative:
        assert st.cash < 5.04 * 1.001  # 只少買必要的股數


def test_etf_halt_does_not_repeat_sell_orders():
    # 第 1 天收盤目標改成現金，0050 第 2～4 天停牌：每天只記一次「停牌明天再賣」，第 5 天賣掉
    book = book_of("0050", [100.0] * 6, missing={2, 3, 4})
    targets = pd.Series(["0050", ""] + [""] * 4, index=book.dates)
    st = State(cash=0.0, positions={"0050": Position("0050", 1000, 100.0, "2023-12-29")}, last_date="2023-12-29")
    eng = Engine(book, EtfStrategy(targets), Costs())
    _, trades = eng.run(st)
    assert eng.skipped["sell_no_open"] == 3 and len(eng.skip_log) == 3
    assert [(t.date, t.side) for t in trades] == [(book.dates[5], "sell")]
