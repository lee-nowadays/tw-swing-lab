"""第五輪 F4／N2：模擬帳戶（每天往前跑）的除權息和成本。

稽核重現腳本 t3（掛單停損沒跟著除息）、t4（一次補跑好幾天用了往下還原的價格）、t5（減資當成股利）改寫成測試。
"""

import json

import numpy as np
import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.sim import paper
from twswing.sim.engine import Book, CatchUpError, Costs, Engine, Order, Position, State
from twswing.sim.portfolios import Context, StrategyConfig

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
ACOLS = ["stock_id", "date", "kind", "before_price", "after_price"]


class Hold:
    def decide(self, i, book, state):
        return []


def panel_of(rows, acts=None):
    actions = pd.DataFrame(acts, columns=ACOLS) if acts else None
    return build_panel(pd.DataFrame(rows, columns=COLS), actions)


def taiex(dates):
    return [("TAIEX", d, 1, 1, 1, 1, 1, 1) for d in dates]


# ---------- F4a：掛單的停損跟著除權息還原（t3） ----------

T3_DATES = ["2024-07-01", "2024-07-02", "2024-07-03"]
T3_ROWS = taiex(T3_DATES) + [("1234", "2024-07-01", 99, 100, 98, 99, 1e6, 1e8),
                             ("1234", "2024-07-02", 99, 100.5, 99, 100, 1e6, 1e8),
                             ("1234", "2024-07-03", 95.5, 96, 93.5, 93.9, 1e6, 1e8)]
T3_ACT = [("1234", "2024-07-03", "dividend", 100.0, 95.0)]


@pytest.mark.parametrize("signal_stop", [94.0, 96.0])
def test_pending_buy_stop_follows_dividend_on_fill_day(signal_stop):
    # 7/2 收盤排買單（停損是 7/2 的實際價），7/3 除息 5 元：Book 是 7/3 收盤後重建的（含 7/3 除息）
    book = Book(panel_of(T3_ROWS, T3_ACT))
    st = State(cash=100_000, last_date="2024-07-02")
    st.pending = [Order("1234", "buy", value=50_000, stop=signal_stop, tag="breakout", signal_date="2024-07-02")]
    eng = Engine(book, Hold(), Costs(), stop_mode="close", actions={"2024-07-03": [("1234", "dividend", 100.0, 95.0)]})
    _, trades = eng.run(st)
    # 停損 94 → 89.30、96 → 91.20：開盤 95.5 都在停損之上，要買；收盤 93.9 也沒跌破，明天不該掛賣單
    assert [t.side for t in trades] == ["buy"] and "buy_open_below_stop" not in eng.skipped
    assert st.positions["1234"].stop == pytest.approx(signal_stop * 0.95)
    assert not [o for o in st.pending if o.side == "sell"]


# ---------- F4b：一次補好幾天要逐日重建（t4） ----------

T4_ROWS = taiex(["2024-06-28", "2024-07-01", "2024-07-02"]) + [
    ("1234", "2024-06-28", 100, 101, 99, 100, 1e6, 1e8), ("1234", "2024-07-01", 100, 101, 99.5, 100, 1e6, 1e8),
    ("1234", "2024-07-02", 95.2, 96, 95, 95.5, 1e6, 1e8)]
T4_ACT = [("1234", "2024-07-02", "dividend", 100.0, 95.0)]
T4_ACTIONS = {"2024-07-02": [("1234", "dividend", 100.0, 95.0)]}


def t4_state():
    return State(cash=0.0, positions={"1234": Position("1234", 1000, 100.0, "2024-06-28", stop=96.0)},
                 last_date="2024-06-28")


def test_catch_up_over_applied_dividend_raises():
    # 7/1、7/2 一起補，Book 用到 7/2 為止還原：7/1 的價格被往下乘了 0.95，持倉停損是當時的 96 → 要報錯，不能默默誤停損
    book = Book(panel_of(T4_ROWS, T4_ACT))
    eng = Engine(book, Hold(), Costs(), stop_mode="close", actions=T4_ACTIONS)
    with pytest.raises(CatchUpError):
        eng.run(t4_state())


def test_catch_up_day_by_day_is_right():
    st = t4_state()
    curve, trades = [], []
    for d in ("2024-07-01", "2024-07-02"):  # 每天用「到那天為止」的資料重建
        rows = [r for r in T4_ROWS if r[1] <= d]
        acts = [a for a in T4_ACT if a[1] <= d]
        eng = Engine(Book(panel_of(rows, acts)), Hold(), Costs(), stop_mode="close", actions=T4_ACTIONS)
        c, t = eng.run(st)
        curve += c
        trades += t
    assert curve[0] == ("2024-07-01", 100_000.0)  # 原始收盤 100 × 1000 股
    assert curve[1][1] == pytest.approx(95.5 * 1000 + 5 * 1000)  # 除息 5 元入帳
    assert [t.side for t in trades] == ["dividend"] and not st.pending  # 沒有誤觸停損
    assert st.positions["1234"].stop == pytest.approx(96 * 0.95)


def test_dividend_on_first_catch_up_day_is_fine():
    # 只有第一天有除權息：開盤前 apply_actions 就把持倉調成跟 Book 一樣，不用報錯
    rows = T4_ROWS + taiex(["2024-07-03"]) + [("1234", "2024-07-03", 95.5, 96, 95, 95.6, 1e6, 1e8)]
    book = Book(panel_of(rows, T4_ACT))
    st = t4_state()
    st.last_date = "2024-07-01"
    st.positions["1234"].stop = 96.0
    curve, _ = Engine(book, Hold(), Costs(), stop_mode="close", actions=T4_ACTIONS).run(st)
    assert [d for d, _ in curve] == ["2024-07-02", "2024-07-03"]


def _etf_rows(n=320, div_day=300):
    dates = pd.bdate_range("2023-01-02", periods=n).strftime("%Y-%m-%d")
    rows = taiex(dates)
    rows = [(s, d, 100 + i * 0.1, 101 + i * 0.1, 99 + i * 0.1, 100 + i * 0.1, 1e9, 1e11)
            for i, (s, d, *_) in enumerate(rows)]
    px = 50 + np.arange(n) * 0.05
    px[div_day:] -= 2.0  # 第 div_day 天除息 2 元
    rows += [("0050", d, p, p * 1.01, p * 0.99, p, 1e6, p * 1e6) for d, p in zip(dates, px)]
    act = [("0050", dates[div_day], "dividend", float(px[div_day - 1]), float(px[div_day - 1] - 2.0))]
    return list(dates), rows, act


def test_run_account_daily_matches_one_day_at_a_time():
    dates, rows, act = _etf_rows()
    cfg = StrategyConfig.load()
    actions = paper.actions_by_date(pd.DataFrame(act, columns=ACOLS))

    def ctx_for(d):
        return Context(panel_of([r for r in rows if r[1] <= d], [a for a in act if a[1] <= d]), cfg)

    plan = paper.plans(cfg.core_weight)["hold0050"]
    first, last = dates[290], dates[310]
    # 每天更新的做法：每天只跑一天，存進資料庫再讀出來
    a = paper.new_states(plan, 1_000_000)
    curve_a, trades_a = [], []
    for d in [x for x in dates if first <= x <= last]:
        a = [State.from_dict(json.loads(json.dumps(s.to_dict()))) for s in a]
        c, t = paper.run_account(plan, ctx_for(d), a, start=first, end=d, actions=actions)
        curve_a.append(c)
        trades_a += t
    curve_a = pd.concat(curve_a)
    # 先跑到 first，後面 20 天一次補：逐日重建要跟上面一樣
    b = paper.new_states(plan, 1_000_000)
    paper.run_account(plan, ctx_for(first), b, start=first, end=first, actions=actions)
    days = [x for x in dates if first < x <= last]
    curve_b, trades_b = paper.run_account_daily(plan, ctx_for, b, days, start=first, actions=actions)
    assert np.allclose(curve_a.iloc[1:].to_numpy(), curve_b.to_numpy())
    assert [(t.date, t.side, t.shares) for t in trades_a if t.date > first] == [(t.date, t.side, t.shares) for t in trades_b]
    assert any(t.side == "dividend" for t in trades_b)
    # 不逐日重建、直接用最後一天的資料一次補：報錯
    c = paper.new_states(plan, 1_000_000)
    paper.run_account(plan, ctx_for(first), c, start=first, end=first, actions=actions)
    with pytest.raises(CatchUpError):
        paper.run_account(plan, ctx_for(last), c, start=first, end=last, actions=actions)
    # ctx_for 回傳的資料不是到那天為止：報錯
    with pytest.raises(ValueError):
        paper.run_account_daily(plan, lambda d: ctx_for(last), paper.new_states(plan, 1_000_000), days[:2],
                                start=first, actions=actions)


# ---------- F4c：減資只調股數（t5） ----------

def test_capital_reduction_adjusts_shares_not_cash():
    rows = taiex(["2024-07-01", "2024-07-02"]) + [("1234", "2024-07-01", 20, 20.5, 19.5, 20, 1e6, 2e7),
                                                  ("1234", "2024-07-02", 40, 41, 39, 40, 1e6, 4e7)]
    act = [("1234", "2024-07-02", "capital_reduction", 20.0, 40.0)]
    book = Book(panel_of(rows, act))
    st = State(cash=1000.0, positions={"1234": Position("1234", 1000, 20.0, "2024-06-28", stop=18.0)},
               last_date="2024-07-01")
    eng = Engine(book, Hold(), Costs(), stop_mode="close", actions={"2024-07-02": [("1234", "capital_reduction", 20.0, 40.0)]})
    curve, trades = eng.run(st)
    pos = st.positions["1234"]
    assert st.cash == 1000.0 and pos.shares == 500 and pos.stop == pytest.approx(36.0)
    assert pos.entry_price == pytest.approx(40.0) and curve[0][1] == pytest.approx(21_000.0)
    assert [t.side for t in trades] == ["split"] and "股利" not in trades[0].reason


# ---------- N2：模擬帳戶用共識成本 ----------

def test_paper_account_uses_consensus_costs():
    c = paper.PAPER_COSTS
    assert c.commission_discount == 1.0 and c.odd_lot_extra == 0.002 and c.odd_lot_separate_order
    dates, rows, act = _etf_rows(40, div_day=39)
    cfg = StrategyConfig.load()
    ctx = Context(panel_of(rows), cfg)
    plan = paper.plans(cfg.core_weight)["hold0050"]
    _, trades = paper.run_account(plan, ctx, paper.new_states(plan, 1_000_000), start=dates[5])
    buy = next(t for t in trades if t.side == "buy")
    value = buy.shares * buy.price
    odd = buy.shares % 1000
    expected = max(20, (value - odd * buy.price) * 0.001425) + max(20, odd * buy.price * 0.001425) + odd * buy.price * 0.002
    assert buy.shares % 1000 and buy.fee == pytest.approx(expected)
