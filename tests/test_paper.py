"""模擬帳戶：每天往前跑一天要和一口氣跑完一樣；除權息、分割、手續費、理由都要記對。"""

import json

import numpy as np
import pandas as pd

from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import PATTERNS
from twswing.sim import paper
from twswing.sim.engine import Book, Engine, Order, State
from twswing.sim.portfolios import Context, StrategyConfig

from synthetic import fake_universe


def bars(sid, closes, start="2020-01-01", opens=None):
    dates = pd.bdate_range(start, periods=len(closes)).strftime("%Y-%m-%d")
    closes = np.asarray(closes, float)
    opens = closes if opens is None else np.asarray(opens, float)
    return pd.DataFrame({"stock_id": sid, "date": dates, "open": opens, "high": np.maximum(opens, closes),
                         "low": np.minimum(opens, closes), "close": closes, "volume": 1000, "turnover": 1000 * closes})


class Script:
    def __init__(self, orders):
        self.orders = orders

    def decide(self, i, book, state):
        return self.orders.get(i, [])


def test_dividend_goes_to_cash_and_stop_follows():
    # 第 3 天除息 2 元：開盤 98（前一天收盤 100，參考價 98）
    stock = bars("2330", [100, 100, 100, 98, 98], opens=[100, 100, 100, 98, 98])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 5), stock])))
    acts = {book.dates[3]: [("2330", "dividend", 100.0, 98.0)]}
    eng = Engine(book, Script({0: [Order("2330", "buy", value=50_000, stop=90.0)]}), stop_mode="close", actions=acts)
    st = State(cash=100_000)
    curve, trades = eng.run(st)
    div = [t for t in trades if t.side == "dividend"]
    shares = st.positions["2330"].shares
    assert len(div) == 1 and div[0].pnl == shares * 2.0 and div[0].fee == 0
    assert abs(st.positions["2330"].stop - 90 * 0.98) < 1e-9
    # 除息前後淨值不變（股利進現金、股價少 2 元）
    assert abs(curve[3][1] - curve[2][1]) < 1e-6


def test_split_changes_shares_not_value():
    etf = bars("0050", [200, 200, 50, 50], opens=[200, 200, 50, 50])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), etf])))
    acts = {book.dates[2]: [("0050", "split", 200.0, 50.0)]}
    eng = Engine(book, Script({0: [Order("0050", "buy", value=None)]}), actions=acts)
    st = State(cash=100_000)
    curve, trades = eng.run(st)
    before = [t for t in trades if t.side == "buy"][0].shares
    assert st.positions["0050"].shares == before * 4
    assert abs(curve[2][1] - curve[1][1]) < 1e-6
    assert [t.side for t in trades] == ["buy", "split"]


def test_fees_and_sleeve_on_trades():
    stock = bars("1101", [10, 10, 11, 12], opens=[10, 10, 11, 12])
    book = Book(build_panel(pd.concat([bars("TAIEX", [100] * 4), stock])))
    eng = Engine(book, Script({0: [Order("1101", "buy", value=50_000)], 2: [Order("1101", "sell")]}), label="個股")
    _, trades = eng.run(State(cash=100_000))
    buy, sell = trades
    assert buy.fee == max(20, buy.shares * buy.price * 0.001425 * 0.6)
    assert abs(sell.fee - (max(20, sell.shares * sell.price * 0.001425 * 0.6) + sell.shares * sell.price * 0.003)) < 1e-6
    assert buy.sleeve == sell.sleeve == "個股"


def _ctx(start="2023-06-01"):
    prices, inst, rev, info = fake_universe(40, start=start)
    panel = build_panel(prices, None, inst, rev, info)
    return Context(panel, StrategyConfig.load())


def test_daily_steps_match_one_run_for_every_plan():
    ctx = _ctx()
    dates = ctx.book.dates
    first = dates[-260]
    for plan in paper.plans(ctx.cfg.core_weight).values():
        a = paper.new_states(plan, 1_000_000)
        curve_a, trades_a = paper.run_account(plan, ctx, a, start=first)
        b = paper.new_states(plan, 1_000_000)
        curve_b, trades_b = [], []
        for d in dates[dates.index(first):]:
            b = [State.from_dict(json.loads(json.dumps(s.to_dict()))) for s in b]  # 每天存進資料庫再讀出來
            c, t = paper.run_account(plan, ctx, b, start=first, end=d)
            curve_b.append(c)
            trades_b += t
        curve_b = pd.concat(curve_b)
        assert np.allclose(curve_a.to_numpy(), curve_b.to_numpy()), plan.id
        assert [(t.date, t.sid, t.side, t.shares) for t in trades_a] == [(t.date, t.sid, t.side, t.shares) for t in trades_b]
        assert all(t.reason and t.sleeve for t in trades_a), plan.id
        assert all(t.fee > 0 for t in trades_a if t.side in ("buy", "sell"))


def test_plans_start_with_capital_and_explain_etf_trades():
    ctx = _ctx()
    plans = paper.plans(ctx.cfg.core_weight)
    first = ctx.book.dates[-60]
    st = paper.new_states(plans["half"], 1_000_000)
    assert sum(s.cash for s in st) == 1_000_000
    curve, trades = paper.run_account(plans["half"], ctx, st, start=first)
    buys = [t for t in trades if t.side == "buy"]
    assert {t.sleeve for t in buys} >= {"跟規則", "固定 0050"}
    assert any(t.reason.startswith("ETF 規則：加權") for t in buys)
    pos = paper.merged_positions(st, plans["half"])
    assert sum(p["shares"] for p in pos) > 0 and all(p["cost"] > 0 for p in pos)
    # 個股那份：最多 5 檔、每檔有停損
    st = paper.new_states(plans["stocks"], 1_000_000)
    paper.run_account(plans["stocks"], ctx, st, start=ctx.book.dates[-200])
    stocks = [p for p in paper.merged_positions(st, plans["stocks"]) if "個股" in p["sleeves"]]
    assert len(stocks) <= 5 and all(p["stop"] for p in stocks)


def test_pending_orders_describe_tomorrow():
    ctx = _ctx()
    plan = paper.plans()["all"]
    st = paper.new_states(plan, 1_000_000)
    paper.run_account(plan, ctx, st, start=ctx.book.dates[-1])  # 第一天收盤：排好明天開盤買
    orders = paper.pending_orders(st, plan)
    assert len(orders) == 1 and orders[0]["side"] == "buy" and orders[0]["value"] == 1_000_000
    assert orders[0]["stock_id"] in ("0050", "00631L") and orders[0]["reason"].startswith("ETF 規則")


def test_actions_by_date():
    df = pd.DataFrame([{"stock_id": "0050", "date": "2026-07-01", "kind": "dividend", "before_price": 60.0,
                        "after_price": 59.0}])
    assert paper.actions_by_date(df) == {"2026-07-01": [("0050", "dividend", 60.0, 59.0)]}
    assert paper.actions_by_date(df.iloc[0:0]) == {}


def test_default_main_is_half():
    assert paper.DEFAULT_MAIN == "half" and paper.DEFAULT_MAIN in paper.plans()


def test_same_as_points_to_benchmark_first():
    w = {"stocks": {"2330": 0.3, "0050": 0.7, "現金": 0.0}, "half": {"0050": 0.995, "現金": 0.005},
         "seventy": {"0050": 1.0, "現金": 0.0}, "all": {"00631L": 0.99, "現金": 0.01},
         "hold0050": {"0050": 0.999, "現金": 0.001}}
    assert paper.same_as(w) == {"stocks": None, "half": "hold0050", "seventy": "hold0050", "all": None,
                                "hold0050": None}
    # 沒有比較基準時，指向排前面的；沒資料的帳戶是 None
    w2 = {"a": {"0050": 1.0, "現金": 0.0}, "b": {"0050": 0.995, "現金": 0.005}, "c": None}
    assert paper.same_as(w2, benchmark="x") == {"a": None, "b": "a", "c": None}
    assert paper.same_as({"a": {"0050": 0.5, "現金": 0.5}, "b": {"0050": 0.52, "現金": 0.48}}, "x") == {"a": None, "b": None}


def test_weights_from_positions():
    w = paper.weights([{"stock_id": "0050", "value": 75.0}, {"stock_id": "2330", "value": 0}], 25.0)
    assert w == {"0050": 0.75, "現金": 0.25}
    assert paper.weights([], 0.0) is None


def test_weights_count_pending_orders():
    # 剛開始全是現金：明天要買 0050 的帳戶和要買個股的帳戶，不能算成一樣
    only_0050 = paper.weights([], 100.0, [{"stock_id": "0050", "side": "buy", "value": 100.0}])
    half = paper.weights([], 100.0, [{"stock_id": "0050", "side": "buy", "value": 50.0},
                                     {"stock_id": "0050", "side": "buy", "value": 50.0}])
    stocks = paper.weights([], 100.0, [{"stock_id": "0050", "side": "buy", "value": 70.0},
                                       {"stock_id": "2330", "side": "buy", "value": 6.0}])
    assert only_0050 == half == {"0050": 1.0, "現金": 0.0}
    same = paper.same_as({"hold0050": only_0050, "half": half, "stocks": stocks})
    assert same == {"hold0050": None, "half": "hold0050", "stocks": None}
    # 賣單：成交後那檔變現金
    assert paper.weights([{"stock_id": "2330", "value": 40.0}], 60.0,
                         [{"stock_id": "2330", "side": "sell", "value": None}]) == {"現金": 1.0}


def test_stock_trades_carry_pattern_and_signal_date_and_skips_are_listed():
    ctx = _ctx()
    plan = paper.plans(ctx.cfg.core_weight)["stocks"]
    st = paper.new_states(plan, 1_000_000)
    skipped: list = []
    _, trades = paper.run_account(plan, ctx, st, start=ctx.book.dates[-250], skipped=skipped)
    buys = [t for t in trades if t.side == "buy" and t.sleeve == "個股"]
    assert buys
    names = [name for _, name in PATTERNS.values()]
    for t in buys:
        assert any(n in t.reason for n in names) and "訊號日 " in t.reason
        sig = t.reason.split("訊號日 ")[1][:10]
        assert sig < t.date  # 訊號日收盤決定，之後的交易日開盤成交
    held = [p for s in st for p in s.positions.values() if not p.sid.startswith("00")]
    assert all(p.tag in ctx.cfg.patterns and p.trail_ma for p in held)
    assert all({"date", "stock_id", "reason", "sleeve"} <= set(x) for x in skipped)
    assert [x["date"] for x in skipped] == sorted(x["date"] for x in skipped)


def test_fingerprint_changes_with_rules_not_meta():
    import dataclasses
    cfg = StrategyConfig.load()
    a = cfg.fingerprint()
    assert len(a) == 12 and a == dataclasses.replace(cfg, meta={"backtest_at": "x"}).fingerprint()
    assert a != dataclasses.replace(cfg, kept=["revenue"]).fingerprint()


def test_early_flags_follow_research_t3():
    """跌深收復（研究 T3，12/23 加進模擬帳戶）：跌超過 20% 準備、站回 50 日線提早持有、跌破 50 日線退、規則翻多交給規則。"""
    from types import SimpleNamespace
    import numpy as np
    from twswing.analysis.etf import EtfRule
    n = 400
    dates = pd.date_range("2020-01-01", periods=n, freq="B").strftime("%Y-%m-%d")
    # 先漲到 150，再跌到 100（-33%），再慢慢回升
    up = np.linspace(100, 150, 200)
    down = np.linspace(150, 100, 60)
    rec = np.linspace(100, 140, n - 260)
    m = pd.Series(np.concatenate([up, down, rec]), index=dates)
    rule = EtfRule("ma", n=200, band=0.02, on="00631L", off="0050")
    site = pd.Series(np.where(m > m.rolling(200).mean() * 1.02, "00631L", "0050"), index=dates)
    ctx = SimpleNamespace(panel=SimpleNamespace(market=m), etf_targets=site, cfg=SimpleNamespace(etf_rule=rule))
    f = paper.early_flags(ctx)
    m50 = m.rolling(50).mean()
    first = f[f].index[0]
    assert m[first] > m50[first]  # 站回 50 日線那天才開始
    assert m[:first].min() <= m.rolling(250, min_periods=120).max()[:first].max() * 0.8  # 之前跌超過 20%
    assert not (f & (site == "00631L")).any()  # 規則自己翻多就交給規則
    t = paper.early_targets(ctx)
    assert (t[f] == "00631L").all() and (t[~f] == site[~f]).all()
