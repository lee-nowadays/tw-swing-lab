"""網站教的掛單方式：隔天限價＝訊號收盤價×1.02，盤中碰到就成交；沒成交再隔天開盤直接買。"""

import pandas as pd

from twswing.analysis.panel import build_panel
from twswing.research.allocations import describe, fill_rule_curve
from twswing.sim.engine import Costs

def bars(sid, closes, opens=None, highs=None, lows=None):
    dates = pd.bdate_range("2020-01-01", periods=len(closes)).strftime("%Y-%m-%d")
    opens = closes if opens is None else opens
    highs = [max(o, c) for o, c in zip(opens, closes)] if highs is None else highs
    lows = [min(o, c) for o, c in zip(opens, closes)] if lows is None else lows
    return pd.DataFrame({"stock_id": sid, "date": dates, "open": opens, "high": highs, "low": lows,
                         "close": closes, "volume": 1000, "turnover": [1000 * c for c in closes]})


FREE = Costs(commission_rate=0, min_commission=0, etf_tax=0, slippage=0)


def panel(lev_opens, lev_lows):
    n = len(lev_opens)
    lev = bars("00631L", [10.0] * n, opens=lev_opens, lows=lev_lows,
               highs=[max(o, 10.0) for o in lev_opens])
    return build_panel(pd.concat([bars("TAIEX", [100] * n), bars("0050", [50.0] * n), lev]))


def run(lev_opens, lev_lows):
    p = panel(lev_opens, lev_lows)
    targets = pd.Series(["0050", "0050", "00631L", "00631L", "00631L", "00631L"], index=p.dates)
    return fill_rule_curve(p, targets, cap=0.02, costs=FREE, capital=10_000)


def test_open_below_limit_buys_next_day_at_open():
    curve, late = run([10, 10, 10, 10.1, 10, 10], [10, 10, 10, 10.1, 10, 10])
    assert late == [0, 0]  # 第一次買 0050、換 00631L 都是隔天就買到
    assert curve.iloc[-1] < 10_000  # 開盤 10.1 買、收 10


def test_gap_up_but_low_touches_limit_fills_at_limit():
    # 開盤 10.5 超過限價 10.2，盤中最低 10.1 碰到 → 用 10.2 成交
    curve, late = run([10, 10, 10, 10.5, 10, 10], [10, 10, 10, 10.1, 10, 10])
    assert late == [0, 0]
    shares = int(10_000 / 10.2)
    assert round(curve.iloc[-1], 2) == round(shares * 10 + 10_000 - shares * 10.2, 2)


def test_no_fill_then_buy_at_next_open():
    # 開盤 10.5、最低 10.4 都在限價上面 → 當天沒買到，再隔天開盤 10 直接買
    curve, late = run([10, 10, 10, 10.5, 10, 10], [10, 10, 10, 10.4, 10, 10])
    assert late == [0, 1]
    assert round(curve.iloc[-1]) == 10_000


def test_describe_reports_worst_year_and_underwater():
    s = pd.Series([100, 120, 90, 95, 130.0], index=pd.to_datetime(
        ["2021-01-04", "2021-06-01", "2022-03-01", "2022-12-30", "2023-06-01"]))
    d = describe(s)
    assert d["worst_year"] == {"year": 2022, "return": round(95 / 120 - 1, 4)}
    assert d["longest_underwater_days"] == (pd.Timestamp("2022-12-30") - pd.Timestamp("2021-06-01")).days
