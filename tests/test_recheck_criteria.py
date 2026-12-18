"""法人連續買超重驗的判準（第三輪共識：E3a 事件型＋兩種樣本外 E6＋E4 成本壓力；手續費不打折）。

只用 pandas／numpy，不碰資料庫。"""

from types import SimpleNamespace

import pandas as pd
import pytest

from twswing.research import backtest as bt


def _s(cagr, pf=1.5, trades=200, sharpe=1.0):
    return {"cagr": cagr, "profit_factor": pf, "trades": trades, "sharpe": sharpe}


BENCH = {
    "in_sample": _s(0.10, sharpe=0.8), "in_sample_halves": {"first": _s(0.08, sharpe=0.6), "second": _s(0.12, sharpe=0.9)},
    "out_of_sample": _s(0.20, sharpe=1.0), "out_of_sample_continuous": _s(0.20, sharpe=1.0),
}


def _row(is_=None, first=None, second=None, oos=None):
    return {"in_sample": is_ or _s(0.15, pf=1.3, trades=150, sharpe=0.9),
            "in_sample_halves": {"first": first or _s(0.12, trades=60), "second": second or _s(0.18, trades=90)},
            "out_of_sample": oos or _s(0.12, pf=1.2, sharpe=0.6)}


def _judge(row=None, cont=None, stress=None, bench=BENCH):
    return bt.recheck_judgement(row or _row(), cont if cont is not None else _s(0.11, pf=1.15, sharpe=0.55),
                                stress if stress is not None else _s(0.10, pf=1.1), bench)


def test_all_pass_is_paper():
    st, why, checks = _judge()
    assert st == "paper" and all(c["pass"] for c in checks.values()), why


@pytest.mark.parametrize("row,word", [
    (_row(is_=_s(0.09, pf=1.3, trades=150, sharpe=0.9)), "樣本內（2015～2021）年化"),  # 全期輸 0050
    (_row(first=_s(0.08, trades=60)), "前半"),  # 前半只打平 0050，要「贏」
    (_row(second=_s(0.11, trades=90)), "後半"),
    (_row(is_=_s(0.15, pf=1.19, trades=150, sharpe=0.9)), "獲利因子"),  # PF 要 ≥ 1.2（舊判準 > 1.05 會過）
    (_row(is_=_s(0.15, pf=1.3, trades=150, sharpe=0.79)), "Sharpe"),  # Sharpe 要 ≥ 0050
    (_row(is_=_s(0.15, pf=1.3, trades=99, sharpe=0.9)), "99 筆"),  # 事件型 ≥ 100 筆（舊判準 30 筆）
    (_row(first=_s(0.12, trades=24)), "24 筆"),  # 每一半 ≥ 25 筆
])
def test_e3a_in_sample(row, word):
    st, why, _ = _judge(row)
    assert st == "removed" and any(word in w and w.startswith("E3a") for w in why), why


def test_e3a_boundaries_pass():
    row = _row(is_=_s(0.15, pf=1.2, trades=100, sharpe=0.8), first=_s(0.12, trades=25), second=_s(0.18, trades=25))
    st, why, _ = _judge(row)
    assert st == "paper", why


def test_e6_both_out_of_sample_methods():
    # 新資金重跑那種：Sharpe 不到 0050 一半（舊判準沒有這條）
    st, why, _ = _judge(_row(oos=_s(0.12, pf=1.2, sharpe=0.49)))
    assert st == "removed" and any("新資金" in w and "Sharpe" in w for w in why)
    # 一路跑那種：年化不到 0050 一半
    st, why, _ = _judge(cont=_s(0.09, pf=1.2, sharpe=0.6))
    assert st == "removed" and any("一路跑" in w and "年化" in w for w in why)
    # 一路跑那種：PF 1.05（< 1.1 沒過，但還不到淘汰線）
    st, why, _ = _judge(cont=_s(0.11, pf=1.05, sharpe=0.6))
    assert st == "removed" and any("一路跑" in w and "1.1" in w and "淘汰" not in w for w in why)
    # 邊界：剛好一半、PF 剛好 1.1 → 過
    st, why, _ = _judge(row=_row(oos=_s(0.10, pf=1.1, sharpe=0.5)), cont=_s(0.10, pf=1.1, sharpe=0.5))
    assert st == "paper", why


def test_e6_any_pf_below_one_is_eliminated_even_if_everything_else_passes():
    st, why, checks = _judge(row=_row(oos=_s(0.50, pf=0.99, sharpe=3.0)))
    assert st == "removed" and any("直接淘汰" in w for w in why)
    assert checks["e6_oos_fresh_pf"]["pass"] is False and checks["e6_oos_continuous_pf"]["pass"] is True


def test_e4_cost_stress():
    st, why, _ = _judge(stress=_s(0.05, pf=1.04))
    assert st == "removed" and any(w.startswith("E4") for w in why)
    st, why, _ = _judge(stress={})
    assert st == "removed" and any("沒有成本壓力" in w for w in why)


def test_missing_numbers_fail():
    st, why, _ = bt.recheck_judgement(_row(), None, _s(0.1, pf=1.1), BENCH)
    assert st == "removed" and any("沒有數字" in w for w in why)
    st, why, _ = bt.recheck_judgement(_row(), _s(0.11, pf=1.15, sharpe=0.55), _s(0.1, pf=1.1), None)
    assert st == "removed"


def test_raw_numbers_are_used_instead_of_rounded():
    # 印出來是 1.20，但沒四捨五入是 1.196 → 不算過
    a = {**_s(0.15, pf=1.2, trades=150, sharpe=0.9), "raw": {"cagr": 0.15, "sharpe": 0.9, "profit_factor": 1.196}}
    st, why, _ = _judge(_row(is_=a))
    assert st == "removed" and any("1.196" in w for w in why)


def test_pf_without_losses_counts_as_infinite_and_no_trades_as_zero():
    st, _, checks = _judge(stress=_s(0.1, pf=None, trades=10))
    assert checks["e4_stress_pf"]["pass"]
    st, _, checks = _judge(stress=_s(0.1, pf=None, trades=0))
    assert not checks["e4_stress_pf"]["pass"]


def test_raw_metrics_match_summarize_before_rounding():
    curve = pd.Series([100.0, 101, 99, 103, 104, 102, 108],
                      index=["2020-01-02", "2020-03-02", "2020-06-01", "2020-09-01", "2021-01-04", "2021-06-01", "2021-12-30"])
    tr = [SimpleNamespace(side="sell", pnl=x) for x in (30.0, -10.0, 5.0, -15.0)] + [SimpleNamespace(side="buy", pnl=None)]
    raw = bt.raw_metrics(curve, tr)
    s = bt.summarize(curve, tr)
    assert raw["profit_factor"] == pytest.approx(35 / 25)
    assert round(raw["cagr"], 4) == s["cagr"] and round(raw["sharpe"], 2) == s["sharpe"]
    assert bt.raw_metrics(curve, [SimpleNamespace(side="sell", pnl=3.0)])["profit_factor"] is None


def test_recheck_costs_are_not_discounted():
    assert bt.RECHECK_COSTS.commission_discount == 1.0
    assert bt.RECHECK_COSTS.commission(1_000_000) == pytest.approx(1425)
    assert bt.Costs().commission_discount == 0.6  # engine 預設照舊（其他回測不受影響）
