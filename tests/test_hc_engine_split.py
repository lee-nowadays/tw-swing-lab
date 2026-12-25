"""模擬帳戶：分割或減資後剩不到 1 股時折成現金，帳戶照常往前跑。價格都是編的。"""

import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.sim import paper
from twswing.sim.engine import R5_FIXES, Book, Engine, State

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
ACOLS = ["stock_id", "date", "kind", "before_price", "after_price"]


class NoOrders:
    def decide(self, i, book, state):
        return []


def _reduction(shares, before, after, pending=()):
    days = ["2026-01-05", "2026-01-06", "2026-01-07"]
    rows = [("TAIEX", d, 100, 100, 100, 100, 1, 1) for d in days]
    rows += [("1101", d, p, p, p, p, 1e6, 1e7) for d, p in zip(days, (before, after, after))]
    px = pd.DataFrame(rows, columns=COLS)
    acts = pd.DataFrame([("1101", days[1], "capital_reduction", before, after)], columns=ACOLS)
    st = State.from_dict({"cash": 1000.0, "last_date": days[0], "equity": 1000.0 + shares * before,
                          "positions": {"1101": {"sid": "1101", "shares": shares, "entry_price": 8.0,
                                                 "entry_date": days[0], "stop": 5.0}},
                          "pending": list(pending)})
    out = []
    for d in days[1:]:
        eng = Engine(Book(build_panel(px[px.date <= d], acts[acts.date <= d])), NoOrders(), stop_mode="close",
                     actions=paper.actions_by_date(acts), fixes=R5_FIXES)
        out.append(eng.run(st, start=d, end=d))
    return days, st, out


@pytest.mark.parametrize("shares,before,after", [(1, 10.0, 25.0), (2, 10.0, 45.0)])
def test_reduction_below_one_share_pays_out_cash(shares, before, after):
    days, st, out = _reduction(shares, before, after, pending=[{"sid": "1101", "side": "sell", "reason": "出場"}])
    (curve, trades), (curve2, trades2) = out
    assert curve == [(days[1], 1000.0 + shares * before)]  # 淨值不變，隔天也照常往前跑
    assert curve2 == [(days[2], 1000.0 + shares * before)] and trades2 == []
    assert st.positions == {} and st.pending == [] and st.cash == 1000.0 + shares * before
    (t,) = trades
    assert (t.side, t.shares, t.price, t.fee) == ("sell", shares, before, 0.0)
    assert t.pnl == pytest.approx(shares * (before - 8.0)) and "不到 1 股" in t.reason


def test_reduction_that_leaves_one_share_is_unchanged():
    _, st, out = _reduction(5, 10.0, 25.0)
    assert st.positions["1101"].shares == 2 and st.positions["1101"].entry_price == pytest.approx(20.0)
    assert [t.side for t in out[0][1]] == ["split"] and st.cash == 1000.0
