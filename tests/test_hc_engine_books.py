"""模擬引擎逐筆對帳：自己用分數從實際價格重算現金、股數、費用、損益，每天跟引擎比。價格都是編的。"""

import json
import random
from fractions import Fraction as F

import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.sim import paper
from twswing.sim.engine import R5_FIXES, Book, Costs, Engine, Order, State

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
ACOLS = ["stock_id", "date", "kind", "before_price", "after_price"]


def _fee(sid, shares, price, sell, disc, two_orders, odd_extra):
    """手續費 0.1425% × 折扣、每張委託最低 20 元；整張和零股可分兩張；零股加收；賣出加證交稅。不用引擎的算法。"""
    lots, odd = divmod(shares, 1000)
    parts = [lots * 1000 * price, odd * price]
    rate = F(1425, 1_000_000) * disc
    orders = [v for v in parts if v > 0] if two_orders else [sum(parts)]
    fee = sum(max(F(20), v * rate) for v in orders) + parts[1] * odd_extra
    return fee + (shares * price * (F(1, 1000) if sid.startswith("00") else F(3, 1000)) if sell else 0)


def _world(seed, n=45):
    """五檔的假行情：隨機停牌、除息、分割、減資。"""
    r = random.Random(seed)
    days = pd.bdate_range("2026-01-05", periods=n).strftime("%Y-%m-%d").tolist()
    rows, acts, px = [("TAIEX", d, 100, 100, 100, 100, 1, 1) for d in days], [], {}
    for sid in ("0050", "2330", "1101", "6601", "00631L"):
        first, prev = round(10 ** r.uniform(1, 3), 2), None
        for d in days:
            if prev is not None and r.random() < .07:
                continue  # 停牌
            base = prev or first
            if prev and r.random() < .10:
                kind = r.choice(["dividend", "dividend", "dividend", "split", "capital_reduction"])
                ref = round({"dividend": prev * r.uniform(.9, .995), "split": prev / r.choice([2, 4, 7, 22]),
                             "capital_reduction": prev / r.uniform(.3, .9)}[kind], 2)
                acts.append((sid, d, kind, prev, ref))
                base = ref
            op, cl = (round(base * (1 + r.uniform(-w, w)), 2) for w in (.035, .08))
            px[sid, d] = (op, cl)
            rows.append((sid, d, op, round(max(op, cl) * 1.01, 2), round(min(op, cl) * .99, 2), cl, 1e6, 1e6 * cl))
            prev = cl
    return days, pd.DataFrame(rows, columns=COLS), pd.DataFrame(acts, columns=ACOLS), px


class RandomOrders:
    def __init__(self, r, sids):
        self.r, self.sids = r, sids

    def decide(self, i, book, state):
        selling = {o.sid for o in state.pending if o.side == "sell"}
        out = [Order(x, "sell") for x in state.positions if self.r.random() < .15 and x not in selling]
        return out + [Order(x, "buy", value=self.r.choice([None, state.equity / 5, state.equity / 3, 5000.0, 900.0]))
                      for x in self.sids if x not in state.positions and self.r.random() < .3]


COST_SETS = {"paper": (paper.PAPER_COSTS, (F(1), True, F(2, 1000))), "default": (Costs(), (F(6, 10), False, F(0)))}


@pytest.mark.parametrize("costs", list(COST_SETS))
@pytest.mark.parametrize("seed", (1, 2, 3, 4, 5, 6))
def test_books_balance(seed, costs):
    """每天重建行情、狀態存成 JSON 再讀回來（跟網站一樣），每天比現金、股數、均價、費用、損益、淨值。"""
    cost, fee_args = COST_SETS[costs]
    days, prices, acts, px = _world(seed)
    r = random.Random(seed + 99)
    capital = r.choice([30_000, 300_000, 1_000_000, 20_000_000])
    st = State(cash=capital, equity=capital)
    by_day = paper.actions_by_date(acts)
    strat = RandomOrders(r, sorted({s for s, _ in px}))
    cash, held, last = F(capital), {}, {}  # held：股票 → [股數, 總成本]
    realised, dividends, n = F(0), F(0), 0
    for d in days:
        st = State.from_dict(json.loads(json.dumps(st.to_dict())))
        panel = build_panel(prices[prices.date <= d], acts[acts.date <= d])
        eng = Engine(Book(panel), strat, cost, stop_mode="close", actions=by_day, fixes=R5_FIXES)
        curve, trades = eng.run(st, start=d, end=d)
        for sid, kind, before, ref in by_day.get(d, []):
            if sid not in held:
                continue
            shares, spent = held[sid]
            if kind == "dividend":
                cash += shares * (F(before) - F(ref))
                dividends += shares * (F(before) - F(ref))
            else:
                left = int(round(shares * before / ref))
                if left:
                    held[sid][0] = left
                else:  # 剩不到一股：折成現金
                    cash += shares * F(before)
                    realised += shares * F(before) - spent
                    del held[sid]
                    trades = [t for t in trades if not (t.sid == sid and t.side == "sell")]
            last[sid] = ref
        for t in trades:
            if t.side not in ("buy", "sell"):
                continue
            n += 1
            sell = t.side == "sell"
            price = F(px[t.sid, d][0]) * F(999 if sell else 1001, 1000)
            fee = _fee(t.sid, t.shares, price, sell, *fee_args)
            assert float(fee) == pytest.approx(t.fee, abs=1e-4)
            if sell:
                shares, spent = held.pop(t.sid)
                assert shares == t.shares
                gain = shares * price - fee - spent
                assert float(gain) == pytest.approx(t.pnl, abs=1e-3)
                cash, realised = cash + shares * price - fee, realised + gain
            else:
                assert t.sid not in held
                held[t.sid] = [t.shares, t.shares * price + fee]
                cash -= t.shares * price + fee
                assert cash > -F(1, 10 ** 6)
        last.update({s: px[s, d][1] for s in strat.sids if (s, d) in px})
        value = sum(q * F(last[s]) for s, (q, _) in held.items())
        cost_open = sum(c for _, c in held.values())
        assert {s: q for s, (q, _) in held.items()} == {s: p.shares for s, p in st.positions.items()}
        assert float(cash) == pytest.approx(st.cash, abs=1e-3)
        assert float(cash + value) == pytest.approx(curve[0][1], abs=1e-3)
        assert all(float(c / q) == pytest.approx(st.positions[s].entry_price, rel=1e-6) for s, (q, c) in held.items())
        assert capital + realised + dividends + value - cost_open == cash + value  # 本金＋已實現＋股利＋未實現＝淨值
    assert n > 10
