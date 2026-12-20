"""第五輪 F3a：零股用實際股數算（引擎的股數是「金額 ÷ 還原價」，還原價比實際價低時零股被算錯）；
整張和零股是兩張委託時各收最低手續費（選項，r5 判定成本和模擬帳戶打開）。稽核腳本 t6 改寫成測試。"""

import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.research import backtest as bt
from twswing.sim.engine import Book, Costs, Engine, Order, State

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]


class Script:
    def __init__(self, orders):
        self.orders = orders

    def decide(self, i, book, state):
        return self.orders.get(i, [])


@pytest.fixture(scope="module")
def market_book():
    return Book(bt.load_market_only())


@pytest.mark.parametrize("sid,day,odd,extra", [
    # 0050 2015-01-05：還原價 11.67、實際 66.55；10 萬元引擎記 8,567 股（還原），實際約 1,503 股、零股 503 股。
    # t6 用「10 萬 ÷ 實際價」無條件捨去是 1,502 股、加收 66.8；這裡照分析師的定義 round(成交金額 ÷ 實際價)，差 1 股。
    ("0050", "2015-01-05", 503, 66.95),
    ("00631L", "2019-01-02", 282, 17.19),  # 實際 30.47 元、3,282 股；舊算法零股 213 股（還原價 1.385）、加收 0.59 元
])
def test_t6_odd_lot_uses_real_shares(market_book, sid, day, odd, extra):
    b = market_book
    i = b.index[day]
    adj = b.px(b.close, i, sid)
    f = b.real_factor(i, sid)
    shares = int(100_000 / adj)
    assert f > 1 and Costs().real_odd(shares, adj, f)[0] == odd
    assert bt.RECHECK_COSTS.odd_lot(shares, adj, f) == pytest.approx(extra, abs=0.01)
    assert bt.RECHECK_COSTS.odd_lot(shares, adj) < extra / 3  # 舊算法（還原價股數）明顯低估


def test_engine_charges_odd_lot_on_real_shares():
    # 第 3 天除息一半（100 → 50）：第 1 天的還原價是 50，引擎股數放大一倍；零股要照實際價 100 算
    dates = pd.bdate_range("2024-01-01", periods=4).strftime("%Y-%m-%d")
    raw = [100, 100, 100, 50]
    rows = [("TAIEX", d, 1, 1, 1, 1, 1, 1) for d in dates]
    rows += [("1234", d, p, p, p, p, 1e6, p * 1e6) for d, p in zip(dates, raw)]
    acts = pd.DataFrame([("1234", dates[3], "dividend", 100.0, 50.0)],
                        columns=["stock_id", "date", "kind", "before_price", "after_price"])
    book = Book(build_panel(pd.DataFrame(rows, columns=COLS), acts))
    costs = Costs(commission_discount=1.0, odd_lot_extra=0.002)
    eng = Engine(book, Script({0: [Order("1234", "buy", value=120_000)]}), costs, price_limits=False)
    _, trades = eng.run(State(cash=200_000), end=dates[1])
    buy = trades[0]
    real_shares = round(buy.shares * buy.price / (buy.price * 2))
    assert book.real_factor(1, "1234") == pytest.approx(2.0)
    odd = real_shares % 1000
    assert buy.fee == pytest.approx(max(20, buy.shares * buy.price * 0.001425) + odd * buy.price * 2 * 0.002)
    assert odd != buy.shares % 1000


def test_separate_order_min_commission():
    c = Costs(commission_discount=1.0, odd_lot_extra=0.002, odd_lot_separate_order=True)
    one = Costs(commission_discount=1.0, odd_lot_extra=0.002)
    # 1 張又 5 股：整張 1000 股 × 100 = 10 萬（142.5 元）、零股 500 元（最低 20 元）
    assert c.trade_commission(1005, 100.0) == pytest.approx(142.5 + 20)
    assert one.trade_commission(1005, 100.0) == pytest.approx(1005 * 100 * 0.001425)
    assert c.trade_commission(500, 100.0) == one.trade_commission(500, 100.0) == 71.25  # 全是零股：一張委託
    assert c.trade_commission(2000, 100.0) == one.trade_commission(2000, 100.0)  # 全是整張
    # 還原過的價格：零股照實際股數判斷（實際 1,005 股 ← 引擎記 2,010 股 × 50 元）
    assert c.trade_commission(2010, 50.0, factor=2.0) == pytest.approx(142.5 + 20)


def test_defaults_unchanged():
    c = Costs()
    assert c.odd_lot(1234, 10.0, factor=3.0) == 0 and isinstance(c.odd_lot(1234, 10.0), int)
    assert c.trade_commission(1234, 10.0, factor=3.0) == c.commission(12340.0)
