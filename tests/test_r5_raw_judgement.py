"""第五輪 F7：一般分流（pattern_status、is_good、樣本外否決）也用不四捨五入的數字判定。"""

import json
from pathlib import Path

from twswing.research import backtest as bt

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = json.loads((ROOT / "results" / "backtest.json").read_text(encoding="utf-8"))


def _stats(cagr, pf, trades=50, raw_cagr=None, raw_pf=None):
    out = {"cagr": cagr, "profit_factor": pf, "trades": trades, "sharpe": 1.0}
    if raw_cagr is not None or raw_pf is not None:
        out["raw"] = {"cagr": cagr if raw_cagr is None else raw_cagr, "sharpe": 1.0,
                      "profit_factor": pf if raw_pf is None else raw_pf}
    return out


BENCH = {"in_sample": _stats(0.10, None, 0), "out_of_sample": _stats(0.10, None, 0),
         "out_of_sample_continuous": _stats(0.10, None, 0),
         "in_sample_halves": {"first": _stats(0.05, None, 0), "second": _stats(0.05, None, 0)}}


def _row(first_pf=1.2, first_raw_pf=None, oos_pf=1.3, oos_raw_pf=None):
    return {"in_sample": _stats(0.2, 1.5, 100),
            "in_sample_halves": {"first": _stats(0.1, first_pf, 50, raw_pf=first_raw_pf), "second": _stats(0.2, 1.5, 50)},
            "out_of_sample": _stats(0.2, oos_pf, 50, raw_pf=oos_raw_pf)}


def test_published_numbers_give_the_same_judgement():
    # results/backtest.json 沒有 raw：退回印出來的數字，判定跟現在一樣
    p = PUBLISHED["patterns"]["breakout"]
    bench = PUBLISHED["bench_0050"]
    status, _ = bt.pattern_status("breakout", p["best"], p["out_of_sample_continuous"], p["cost_stress"]["in_sample"], bench)
    assert status == p["searched_status"] == "paper"
    assert bt.is_good(p["best"], bench) == p["in_sample_pass"]
    assert bt.oos_would_pass(p["best"], bench) == p["oos_would_pass"]


def test_in_sample_pf_just_above_threshold_passes_with_raw():
    # 1.054 印成 1.05：用印出來的數字會被當成沒高於 1.05，raw 才是對的
    row = _row(first_pf=1.05, first_raw_pf=1.054)
    assert bt.is_good(row, BENCH) and not bt.in_sample_reasons(row, BENCH)
    assert not bt.is_good(_row(first_pf=1.05), BENCH)


def test_oos_pf_just_below_threshold_fails_with_raw():
    # 1.0951 印成 1.10：用印出來的數字會過 ≥ 1.1，raw 沒過
    stress = _stats(0.2, 1.5, 100)
    ok = bt.pattern_status("breakout", _row(oos_pf=1.10), _stats(0.2, 1.3), stress, BENCH)
    bad = bt.pattern_status("breakout", _row(oos_pf=1.10, oos_raw_pf=1.0951), _stats(0.2, 1.3), stress, BENCH)
    assert ok[0] == "paper" and bad[0] == "removed" and "1.095" in bad[1][0]


def test_cost_stress_uses_raw():
    good = _stats(0.2, 1.05, 100, raw_pf=1.0501)
    bad = _stats(0.2, 1.05, 100, raw_pf=1.0499)
    assert bt.pattern_status("breakout", _row(), _stats(0.2, 1.3), good, BENCH)[0] == "paper"
    assert bt.pattern_status("breakout", _row(), _stats(0.2, 1.3), bad, BENCH)[0] == "removed"
