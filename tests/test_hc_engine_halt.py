"""模擬帳戶換檔遇到停牌：要賣的那檔還沒賣掉，就先不拿零頭去買要換上的那檔。價格都是編的。"""

import json

import numpy as np
import pandas as pd
import pytest

from twswing.analysis.etf import EtfStrategy
from twswing.analysis.panel import build_panel
from twswing.sim import paper
from twswing.sim.engine import FORWARD_FIXES, Book, Engine, State
from twswing.sim.portfolios import Context, StrategyConfig

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
ACOLS = ["stock_id", "date", "kind", "before_price", "after_price"]
X = 230  # 這天收盤規則轉成 00631L


def _switch_market(halt: bool):
    days = pd.bdate_range("2025-01-01", periods=300).strftime("%Y-%m-%d").tolist()
    rows = []
    for i, d in enumerate(days):
        m = 20000.0 if i < X else 20600.0
        p = 200.0 if i < X + 6 else 50.0  # 0050 一股拆四股，前五天停牌
        rows.append(("TAIEX", d, m, m, m, m, 1, 1))
        if not (halt and X + 1 <= i <= X + 5):
            rows.append(("0050", d, p, p, p, p, 1e7, 1e9))
        rows.append(("00631L", d, 30.0, 30.0, 30.0, 30.0, 1e7, 1e9))
    acts = pd.DataFrame([("0050", days[X + 6], "split", 200.0, 50.0)], columns=ACOLS)
    return days, pd.DataFrame(rows, columns=COLS), acts


def _run_plan(plan_id, halt):
    days, px, acts = _switch_market(halt)
    cfg = StrategyConfig.load()
    plan = paper.plans()[plan_id]
    states, skipped, trades = paper.new_states(plan, 1_000_000), [], []
    for d in days[X - 5:X + 25]:
        ctx = Context(build_panel(px[px.date <= d], acts[acts.date <= d]), cfg, FORWARD_FIXES)
        states = [State.from_dict(json.loads(json.dumps(s.to_dict()))) for s in states]
        _, t = paper.run_account(plan, ctx, states, start=days[X - 5], end=d, actions=paper.actions_by_date(acts),
                                 skipped=skipped)
        trades += t
    return days, states, trades, skipped


@pytest.mark.parametrize("plan_id", ["all", "half", "early"])
def test_paper_switch_waits_for_blocked_sell(plan_id):
    days, states, trades, skipped = _run_plan(plan_id, halt=True)
    rule = states[0]
    assert set(rule.positions) == {"00631L"} and rule.pending == []
    assert rule.cash / rule.equity < 0.01  # 晚賣掉的錢也換過去了，不會擺在現金
    buys = [t for t in trades if t.sid == "00631L" and t.side == "buy"]
    assert [t.date for t in buys] == [days[X + 6]]  # 0050 恢復交易那天開盤賣掉，同一個開盤一次換足
    waits = [x for x in skipped if x["kind"] == "buy_wait_sell"]
    assert [x["date"] for x in waits] == days[X + 1:X + 6] and "還沒賣掉" in waits[0]["reason"]


def test_paper_switch_without_halt_is_unchanged():
    days, states, trades, skipped = _run_plan("all", halt=False)
    assert [(t.date, t.side, t.sid) for t in trades if t.side != "split"] == [
        (days[X - 4], "buy", "0050"), (days[X + 1], "sell", "0050"), (days[X + 1], "buy", "00631L")]
    assert skipped == [] and states[0].cash / states[0].equity < 0.01


def _engine_trades(halt, **kw):
    days, px, _ = _switch_market(halt)
    targets = pd.Series(np.where(np.arange(300) < X, "0050", "00631L"), index=days)
    eng = Engine(Book(build_panel(px)), EtfStrategy(targets), paper.PAPER_COSTS, stop_mode="close", **kw)
    st = State(cash=1_000_000)
    return eng.run(st, start=days[X - 5]), st


def test_engine_default_keeps_published_behaviour():
    # 回測和模擬組合不傳這個開關：停牌時照舊先用零頭買；沒停牌時開不開都一樣
    (_, old), st = _engine_trades(True)
    assert [t.shares for t in old if t.sid == "00631L"][0] < 100 and st.cash / st.equity > 0.9
    a, b = _engine_trades(False)[0], _engine_trades(False, hold_buy_when_sell_blocked=True)[0]
    assert a == b


def test_ledger_parts_record_the_switch():
    _, px, _ = _switch_market(False)
    ctx = Context(build_panel(px), StrategyConfig.load(), FORWARD_FIXES)
    assert paper.ledger_parts(ctx)["hold_buy_when_sell_blocked"] is True
    assert "hold_buy_when_sell_blocked" not in FORWARD_FIXES.to_dict()
