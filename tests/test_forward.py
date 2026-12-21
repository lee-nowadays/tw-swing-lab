"""第六輪前瞻監控 forward.py 的測試（全部合成資料；spec-v3 6.1、6.2 第 1～17 項、增補 M3）。"""

from __future__ import annotations

import ast
import copy
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:  # 讓 `python -m pytest tests/test_forward.py -q` 不用另設 PYTHONPATH
    sys.path.insert(0, str(SRC))

from twswing import forward as fw  # noqa: E402

FWD_PATH = SRC / "twswing" / "forward.py"
T0 = "2026-12-18"
SHA = "a" * 64


# ================================================================ 合成資料


def bdays(start: str, end: str, holidays=()) -> list[str]:
    return [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, end) if d.strftime("%Y-%m-%d") not in set(holidays)]


TW_CAL = bdays("2026-12-01", "2028-01-31", holidays=["2027-01-01", "2027-02-15", "2027-02-16"])
US_CAL = bdays("2026-12-01", "2028-01-31", holidays=["2027-01-01", "2027-06-18"])


def make_reg(**over) -> dict:
    reg = {
        "experiments": {
            "breakout": {"market": "tw", "etf_type": False, "e9_type": "non_etf", "kind": "paper",
                         "t0": T0, "t_end": "2027-06-18", "benchmarks": ["0050"]},
            "core_satellite": {"market": "tw", "etf_type": False, "e9_type": "non_etf", "kind": "paper",
                               "t0": T0, "t_end": "2027-06-18", "benchmarks": ["0050", "comp"],
                               "linked_to": "breakout", "core_weight": 0.7},
            "qld_vol": {"market": "us", "etf_type": False, "e9_type": "etf", "kind": "paper",
                        "t0": T0, "t_end": "2027-06-18", "benchmarks": ["QQQ"]},
            "etf": {"market": "tw", "etf_type": True, "e9_type": "etf", "kind": "live", "single_live": True,
                    "t0": T0, "t_end": "2027-06-18", "benchmarks": ["0050"]},
            "qqq_200ma": {"market": "us", "etf_type": False, "e9_type": "etf", "kind": "live", "single_live": True,
                          "t0": T0, "t_end": "2027-06-18", "benchmarks": ["QQQ"]},
        },
        "thresholds": {
            "c3_min_trades": 30, "c5_min_pf": 1.1, "c6_mult": 0.5, "c6_rule": "u1_ratio",
            "c4_tol": 0.001, "c4_rule": "d12", "c4_ci_level": 0.90,
            "dd_mult": 1.5, "pf_min": 1.0, "min_trades": 5, "pf_window_months": 12,
            "lag_pp": 0.15, "lag_months": 6, "roll_months": 6,
            "live_ratio": 0.95, "live_streak": 60, "undetermined_grace_days": 20,
        },
        "distribution": {"method": "A", "step": 21, "q": 10, "percentile_method": "linear",
                         "cutoff": {"tw": T0, "us": T0}, "dist_sha": SHA},
        "oc": {"seed_trade": 20261218, "seed_boot": 20261219, "n_paths": 20000, "b": 2000,
               "pf_targets": [1.0, 1.1, 1.3, "backtest"], "min_trades_grid": [1, 5, 10, 15],
               "shift_tol": 1e-6, "ci_level": 0.90, "oc_sha": SHA},
        "r_lock": {"commit": "abc", "files": {"src/twswing/sim/engine.py": "1" * 64}, "ref_ledger_sha": SHA},
        "web_lock": {"commit": "abc", "files": {}}, "judge_lock": {"commit": "abc", "files": {}},
        "sources": {"qld_vol": {"official_open": "somevendor"}},
        "amendments": [], "known_biases": [], "deviations": [],
    }
    for k, v in over.items():
        reg[k] = v
    return reg


def nav_series(days, daily: float, start: float = 1.0) -> pd.Series:
    return pd.Series([start * (1 + daily) ** i for i in range(len(days))], index=list(days), dtype=float)


def rt(pnl: float, closed: bool = True, cost: float = 100.0, sid: str = "X") -> fw.RoundTrip:
    return fw.RoundTrip(sid, "2027-01-04", "2027-03-01" if closed else None, cost, pnl, closed, False, not closed)


def ok_exec() -> fw.ExecCheck:
    return fw.ExecCheck("pass", 10, 10, 0.0, 0.0002, (-0.0001, 0.0001), 0, 0, "")


def e9_inputs(reg, exp_id="breakout", **over):
    cal = US_CAL if reg["experiments"][exp_id]["market"] == "us" else TW_CAL
    win = fw.window(exp_id, reg, cal)
    nav = nav_series(win.days, 0.002)
    bench = {b: nav_series(win.days, 0.0005) for b in reg["experiments"][exp_id]["benchmarks"]}
    inp = {
        "exp_id": exp_id, "asof": win.end, "window": win, "nav": nav, "bench_nav": bench,
        "trades": [rt(10.0) for _ in range(28)] + [rt(-5.0) for _ in range(4)],
        "exec": ok_exec(), "c2": fw.C2Result("same"), "e10_triggers": [],
        "p10": {"R": -0.10, "excess": {b: -0.20 for b in bench}}, "days_since_end": 1, "track": "new",
        "c10_ok": True, "c11_unresolved": [],
    }
    inp.update(over)
    return inp


def no_cost(sid, value):
    return 0.0


# ================================================================ 1：純函式、不 import 資料庫／網站／網路


FORBIDDEN = ("sqlalchemy", "twswing.web", "web", "requests", "urllib", "http", "socket", "yfinance", "psycopg",
             "fastapi", "httpx", "aiohttp", "finmind")


def test_static_imports_have_no_db_web_or_network():
    tree = ast.parse(FWD_PATH.read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add(("." * node.level) + (node.module or ""))
    for m in mods:
        assert not any(m == f or m.startswith(f + ".") for f in FORBIDDEN), m
        assert not m.startswith("."), "不准相對 import 其他 twswing 模組"
        assert not m.startswith("twswing"), m
    assert mods <= {"__future__", "hashlib", "json", "math", "dataclasses", "datetime", "fractions", "pathlib",
                    "typing", "numpy", "pandas"}


# 執行期擋第三方資料庫、網站、網路套件（標準庫 urllib／http 是 pandas 自己用的，只做靜態檢查）
RUNTIME_BLOCK = ("sqlalchemy", "twswing.web", "requests", "yfinance", "psycopg", "fastapi", "httpx", "aiohttp",
                 "urllib3", "FinMind")


def test_runtime_import_with_forbidden_modules_blocked():
    code = (
        "import sys, importlib.abc\n"
        f"BAD={RUNTIME_BLOCK!r}\n"
        "class F(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path, target=None):\n"
        "        if any(name == b or name.startswith(b + '.') for b in BAD) or name.startswith('twswing.web'):\n"
        "            raise ImportError('blocked ' + name)\n"
        "sys.meta_path.insert(0, F())\n"
        "import twswing.forward\n"
        "bad=[m for m in sys.modules if any(m == b or m.startswith(b + '.') for b in BAD)]\n"
        "assert not bad, bad\n"
        "print('ok')\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={"PYTHONPATH": str(SRC)})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ok"


def test_module_never_writes_files_or_status():
    tree = ast.parse(FWD_PATH.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            assert name not in ("write_text", "write_bytes", "open", "unlink", "mkdir"), name


def test_judgement_numbers_not_hardcoded():
    """判定邏輯裡不能出現門檻數字（30、1.1、0.5、0.001、1.5、0.15、0.95、60、20、0.9…）。"""
    src = FWD_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src)
    bad = {30, 1.1, 0.5, 0.001, 1.5, 0.15, 0.95, 60, 20, 0.9, 0.90, 12, 6, 5, 0.7, 0.0005}
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value in bad:
            hits.append((node.lineno, node.value))
    # 允許的：t 分配數值計算（_betacf 等）裡的 0.5、2 等不是門檻 → 只檢查不在數值函式內
    num_funcs = {"_betacf", "_betai", "t_cdf", "t_quantile", "_ym", "_shift_ym", "_md"}  # 數值計算、日期字串
    allowed_lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in num_funcs:
            allowed_lines |= set(range(node.lineno, node.end_lineno + 1))
    slice_consts = {id(n) for s_ in ast.walk(tree) if isinstance(s_, ast.Slice) for n in ast.walk(s_)}
    hits = [h for h in hits if h[0] not in allowed_lines]
    hits = [h for h in hits if not any(id(n) in slice_consts for n in ast.walk(tree)
                                       if isinstance(n, ast.Constant) and n.lineno == h[0] and n.value == h[1])]
    assert not hits, hits


def test_thresholds_read_from_reg_no_default():
    reg = make_reg()
    del reg["thresholds"]["c3_min_trades"]
    with pytest.raises(fw.RegistrationError):
        fw.e9_verdict(e9_inputs(make_reg() | {"thresholds": reg["thresholds"]}), reg)


def test_threshold_change_in_reg_changes_verdict():
    reg = make_reg()
    assert fw.e9_verdict(e9_inputs(reg), reg).state == "pass"
    reg2 = make_reg()
    reg2["thresholds"]["c3_min_trades"] = 33
    assert fw.e9_verdict(e9_inputs(reg2), reg2).state == "fail"


# ================================================================ 2：期間


def test_window_tw_6_months():
    w = fw.window("breakout", make_reg(), TW_CAL)
    assert (w.start, w.end, w.first_fill) == (T0, "2027-06-18", "2026-12-21")
    assert w.days[0] == T0 and w.days[-1] == "2027-06-18"


def test_window_us_juneteenth_moves_to_0617():
    w = fw.window("qld_vol", make_reg(), US_CAL)
    assert w.end == "2027-06-17"


def test_window_tw_holiday_moves_back():
    reg = make_reg()
    reg["experiments"]["breakout"]["t_end"] = "2027-02-16"
    assert fw.window("breakout", reg, TW_CAL).end == "2027-02-12"


def test_window_12_month_version():
    reg = make_reg()
    reg["experiments"]["breakout"]["t_end"] = "2027-12-17"
    assert fw.window("breakout", reg, TW_CAL).end == "2027-12-17"


def test_window_errors():
    reg = make_reg()
    with pytest.raises(fw.DataMissing):
        fw.window("breakout", reg, bdays("2026-12-01", "2027-03-01"))
    reg["experiments"]["breakout"]["t0"] = "2026-12-19"  # 週六
    with pytest.raises(fw.ForwardError):
        fw.window("breakout", reg, TW_CAL)


def test_window_progress():
    w = fw.window("breakout", make_reg(), TW_CAL)
    done, left = w.progress("2026-12-22")
    assert done == 2 and left == w.n_days - 2


# ================================================================ 3：淨值、跌幅、年化、百分位


def test_unit_nav_transfer_invariant():
    days = ["d1", "d2", "d3", "d4"]
    eq = pd.Series([100.0, 110.0, 160.0, 176.0], index=days)
    flow = pd.Series([0.0, 0.0, 50.0, 0.0], index=days)
    u = fw.unit_nav(eq, flow)
    assert u.tolist() == pytest.approx([1.0, 1.1, 1.1, 1.21])


def test_drawdown_and_line():
    nav = pd.Series([1.0, 1.2, 0.9, 1.3, 1.17], index=list("abcde"))
    dd, mdd = fw.drawdown(nav)
    assert mdd == pytest.approx(-0.25)
    assert dd.iloc[-1] == pytest.approx(-0.1)
    assert fw.dd_line(-0.66, 1.5).impossible is False
    assert fw.dd_line(-0.667, 1.5).impossible is True
    assert fw.dd_line(-2 / 3, 1.5).impossible is True  # 剛好 −100% 也不可能（dd 不會 < −100%）
    assert fw.dd_line(-0.5, 1.5).limit == pytest.approx(-0.75)


def test_deepest_mdd():
    assert fw.deepest_mdd({"is": -0.3, "oos1": -0.45, "oos2": -0.2, "full": -0.4}) == -0.45
    with pytest.raises(fw.ForwardError):
        fw.deepest_mdd({"x": 0.1})


def test_cagr_and_percentile():
    nav = pd.Series({"2026-01-01": 1.0, "2027-01-01": 1.21})
    assert fw.cagr(nav, "2026-01-01", "2027-01-01") == pytest.approx(1.21 ** (365.25 / 365) - 1)
    assert fw.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], 10, "linear") == pytest.approx(2.0)
    with pytest.raises(fw.ForwardError):
        fw.percentile([], 10, "linear")
    with pytest.raises(fw.DataMissing):
        fw.cagr(nav, "2026-01-01", "2027-01-02")


# ================================================================ 4：交易、PF


def test_round_trip_simple_and_fees():
    fills = [{"date": "2027-01-04", "sid": "A", "side": "buy", "shares": 1000, "price": 10.0, "fee": 20},
             {"date": "2027-02-01", "sid": "A", "side": "sell", "shares": 1000, "price": 11.0, "fee": 50}]
    (t,) = fw.round_trips(fills, [], {}, T0, "2027-06-18", no_cost)
    assert t.closed and t.pnl == pytest.approx(11000 - 50 - 10020) and t.cost == pytest.approx(10020)


def test_round_trip_held_at_start_and_open_at_end():
    fills = [{"date": "2026-11-02", "sid": "A", "side": "buy", "shares": 100, "price": 10.0, "fee": 0},
             {"date": "2027-01-05", "sid": "A", "side": "sell", "shares": 100, "price": 12.0, "fee": 0},
             {"date": "2027-03-01", "sid": "B", "side": "buy", "shares": 10, "price": 50.0, "fee": 1}]
    marks = {"A": {T0: 11.0}, "B": {"2027-06-18": 60.0}}
    out = fw.round_trips(fills, [], marks, T0, "2027-06-18", lambda s, v: v * 0.01)
    a, b = out
    assert a.held_at_start and a.closed and a.pnl == pytest.approx(100 * (12 - 11))
    assert b.open_at_end and not b.closed and b.pnl == pytest.approx(600 - 6 - 501)
    assert fw.n_closed(out) == 1


def test_qld_zero_to_positive_to_zero_is_one_trade():
    f = [("2027-01-04", "buy", 100, 50.0), ("2027-02-01", "buy", 50, 52.0), ("2027-03-01", "sell", 120, 55.0),
         ("2027-04-01", "sell", 30, 51.0), ("2027-05-03", "buy", 10, 49.0), ("2027-05-20", "sell", 10, 50.0)]
    fills = [{"date": d, "sid": "QLD", "side": s, "shares": n, "price": p, "fee": 0} for d, s, n, p in f]
    out = fw.round_trips(fills, [{"date": "2027-02-10", "sid": "QLD", "amount": 7.0}], {}, T0, "2027-06-18", no_cost)
    assert len(out) == 2 and all(t.closed for t in out)
    assert out[0].pnl == pytest.approx(-(5000 + 2600) + 120 * 55 + 30 * 51 + 7.0)


def test_round_trip_dividend_only_inside_holding():
    fills = [{"date": "2027-01-04", "sid": "A", "side": "buy", "shares": 1, "price": 10.0, "fee": 0},
             {"date": "2027-02-01", "sid": "A", "side": "sell", "shares": 1, "price": 10.0, "fee": 0}]
    divs = [{"date": "2027-01-20", "sid": "A", "amount": 1.0}, {"date": "2027-03-01", "sid": "A", "amount": 9.0}]
    (t,) = fw.round_trips(fills, divs, {}, T0, "2027-06-18", no_cost)
    assert t.pnl == pytest.approx(1.0)


def test_round_trip_errors():
    with pytest.raises(fw.ForwardError):
        fw.round_trips([{"date": "2027-01-04", "sid": "A", "side": "sell", "shares": 1, "price": 1.0}],
                       [], {}, T0, "2027-06-18", no_cost)
    with pytest.raises(fw.DataMissing):  # 窗末未平倉缺收盤
        fw.round_trips([{"date": "2027-01-04", "sid": "A", "side": "buy", "shares": 1, "price": 1.0}],
                       [], {"A": {}}, T0, "2027-06-18", no_cost)


def test_profit_factor_edges():
    assert fw.profit_factor([]) is None  # 0 筆 → 無值
    assert fw.profit_factor([rt(0.0), rt(0.0)]) is None  # 全 0 → 無值
    assert fw.profit_factor([rt(5.0)]) == math.inf
    assert fw.profit_factor([rt(6.0), rt(-3.0)]) == pytest.approx(2.0)
    assert fw.profit_factor([rt(6.0, closed=False), rt(-3.0)]) == pytest.approx(2.0)  # 含未平倉


# ================================================================ 5：一半


def test_half_rule_versions_differ_when_bench_negative():
    assert fw.half_rule(-0.08, -0.10, "literal", 0.5) is False
    assert fw.half_rule(-0.08, -0.10, "u1_ratio", 0.5) is True
    assert fw.half_rule(0.05, 0.10, "literal", 0.5) is True and fw.half_rule(0.049, 0.10, "u1_ratio", 0.5) is False
    with pytest.raises(fw.RegistrationError):
        fw.half_rule(0.1, 0.1, "other", 0.5)


# ================================================================ 6：滾動 PF


def _loss_fills(n: int, first_month: int = 1):
    out = []
    for k in range(n):
        m = first_month + k
        out.append({"date": f"2027-{m:02d}-04", "sid": f"S{k}", "side": "buy", "shares": 1, "price": 10.0, "fee": 0})
        out.append({"date": f"2027-{m:02d}-20", "sid": f"S{k}", "side": "sell", "shares": 1, "price": 9.0, "fee": 0})
    return out


MES_TW = fw.month_ends(TW_CAL)


def test_rolling_pf_min_trades_5():
    pc4 = fw.rolling_pf(_loss_fills(4), [], {}, "2027-06-30", T0, 12, 5, 1.0, MES_TW, no_cost)
    assert pc4.n_closed == 4 and not pc4.judged and not pc4.triggered
    pc5 = fw.rolling_pf(_loss_fills(5), [], {}, "2027-06-30", T0, 12, 5, 1.0, MES_TW, no_cost)
    assert pc5.judged and pc5.triggered and pc5.pf == 0.0


def test_rolling_pf_min_trades_1_single_loss_triggers():
    pc = fw.rolling_pf(_loss_fills(1), [], {}, "2027-01-29", T0, 12, 1, 1.0, MES_TW, no_cost)
    assert pc.triggered


def test_rolling_pf_window_starts_12_months_back_not_before_t0():
    pc = fw.rolling_pf(_loss_fills(1), [], {}, "2027-12-31", T0, 12, 1, 1.0, MES_TW, no_cost)
    assert pc.start == "2026-12-31"
    pc2 = fw.rolling_pf(_loss_fills(1), [], {}, "2027-06-30", T0, 12, 1, 1.0, MES_TW, no_cost)
    assert pc2.start == T0


def test_rolling_pf_etf_one_trade_a_year_not_judged():
    pc = fw.rolling_pf(_loss_fills(1), [], {}, "2027-12-31", T0, 12, 5, 1.0, MES_TW, no_cost)
    assert not pc.judged and not pc.triggered


def test_rolling_pf_none_value_not_triggered():
    fills = []
    for k in range(5):
        fills += [{"date": f"2027-0{k + 1}-04", "sid": f"S{k}", "side": "buy", "shares": 1, "price": 10.0, "fee": 0},
                  {"date": f"2027-0{k + 1}-20", "sid": f"S{k}", "side": "sell", "shares": 1, "price": 10.0, "fee": 0}]
    pc = fw.rolling_pf(fills, [], {}, "2027-06-30", T0, 12, 5, 1.0, MES_TW, no_cost)
    assert pc.judged and pc.pf is None and not pc.triggered


# ================================================================ 7：落後


def _month_navs(points: dict) -> pd.Series:
    return pd.Series(points, dtype=float)


def test_excess_roll6_uses_nav_ratio_not_sum_of_monthly_returns():
    mes = ["2026-12-31", "2027-01-29", "2027-02-26", "2027-03-31", "2027-04-30", "2027-05-31", "2027-06-30"]
    s = _month_navs(dict(zip(mes, [1.0, 1.5, 0.75, 1.125, 0.5625, 0.84375, 0.421875])))
    b = _month_navs(dict(zip(mes, [1.0] * 7)))
    v = fw.excess_roll6(s, b, "2027-06-30", mes, 6, floor=T0)
    assert v == pytest.approx(0.421875 - 1)
    summed = float((s / s.shift(1) - 1).iloc[1:].sum())
    assert abs(summed - v) > 0.3  # 兩者真的不同


def test_excess_roll6_not_judged_before_t0_window_full():
    mes = MES_TW
    s = nav_series(TW_CAL, 0.0)
    assert fw.excess_roll6(s, s, "2027-05-31", mes, 6, floor=T0) is None
    assert fw.excess_roll6(s, s, "2027-06-30", mes, 6, floor=T0) == pytest.approx(0.0)
    with pytest.raises(fw.DataMissing):  # 實際下單（沒有 floor）缺歷史 → 報錯，不當成不判
        fw.excess_roll6(s, s, "2027-03-31", ["2027-03-31"], 6, floor=None)


def _lag_navs(excess_by_month: list[float]):
    mes = ["2026-12-31", "2027-01-29", "2027-02-26", "2027-03-31", "2027-04-30", "2027-05-31", "2027-06-30"]
    idx = [T0] + mes[: len(excess_by_month)]
    b = pd.Series(1.0, index=idx)
    s = pd.Series([1.0] + [1.0 + x for x in excess_by_month], index=idx)
    return s, b, mes


def test_lag_a_5_months_no_6_months_yes():
    s, b, mes = _lag_navs([-0.2] * 5)
    lc = fw.lag_checks(s, b, mes, T0, 0.15, 6, 6, "2027-04-30", T0)
    assert lc.a_streak == 5 and lc.a_first is None and not lc.triggered
    s, b, mes = _lag_navs([-0.2] * 6)
    lc = fw.lag_checks(s, b, mes, T0, 0.15, 6, 6, "2027-05-31", T0)
    assert lc.a_first == "2027-05-31" and lc.triggered  # 6 個月版 (a) 只有 5/31 一次機會


def test_lag_a_break_resets_and_exact_threshold_not_trigger():
    s, b, mes = _lag_navs([-0.2, -0.2, -0.1, -0.2, -0.2, -0.2, -0.2])
    lc = fw.lag_checks(s, b, mes, T0, 0.15, 6, 6, "2027-06-30", T0)
    assert lc.a_streak == 4 and lc.a_first is None
    # 剛好等於門檻不觸發（用二進位能精確表示的 0.125 當門檻，避開浮點誤差）
    s, b, mes = _lag_navs([-0.125] * 7)
    lc = fw.lag_checks(s, b, mes, T0, 0.125, 6, 6, "2027-06-30", T0)
    assert lc.rows[-1]["excess_cum"] == -0.125 and lc.a_streak == 0 and lc.b_first is None
    s, b, mes = _lag_navs([-0.125 - 2 ** -20] * 7)
    lc = fw.lag_checks(s, b, mes, T0, 0.125, 6, 6, "2027-06-30", T0)
    assert lc.a_first == "2027-05-31"


def test_lag_b_window_not_full_in_6_month_experiment():
    s, b, mes = _lag_navs([-0.5] * 6)
    lc = fw.lag_checks(s, b, mes, T0, 0.15, 6, 6, "2027-05-31", T0)
    assert lc.b_first is None and all(r["excess_roll"] is None for r in lc.rows)


# ================================================================ 8：C4 執行檢查


def _fills(ds, odd=None, side="buy"):
    out = []
    for i, d in enumerate(ds):
        out.append({"side": side, "sim_price": 100 * (1 + d) * 1.001, "slip_model": 0.001,
                    "odd_lot": bool(odd and i in odd)})
    return out


def test_exec_zero_fills_new_fail_recovery_pass():
    assert fw.exec_check([], [], 0.001, "d12", True, 0.9, True).state == "fail"
    assert fw.exec_check([], [], 0.001, "d12", False, 0.9, True).state == "pass"


def test_exec_unverified_when_less_than_half_verified():
    f = _fills([0.0] * 10)
    opens = [100.0] * 4 + [None] * 6
    r = fw.exec_check(f, opens, 0.001, "d12", True, 0.9, True)
    assert r.state == "unverified" and r.n == 10 and r.n_v == 4 and "資料供應" in r.reason
    opens5 = [100.0] * 5 + [None] * 5
    assert fw.exec_check(f, opens5, 0.001, "d12", True, 0.9, True).state == "pass"


def test_exec_d_exec_formula():
    assert fw.d_exec("buy", 101.1, 0.001, 100.0) == pytest.approx(101.1 / 1.001 / 100 - 1)
    assert fw.d_exec("sell", 99.9, 0.001, 100.0) == pytest.approx(99.9 / 0.999 / 100 - 1)


def test_exec_odd_lot_not_mixed():
    f = _fills([0.0, 0.0, 0.05, 0.05], odd={2, 3})
    r = fw.exec_check(f, [100.0, 100.0, 100.0, None], 0.001, "d12", True, 0.9, True)
    assert r.n == 2 and r.odd_lot == 2 and r.odd_lot_unverified == 1 and r.state == "pass"


def test_exec_rules_differ_and_small_n():
    # 平均 0、分散大：u1（區間含 0）過，d12（區間要在 ±0.1% 內、平均絕對差 ≤ 0.1%）不過
    ds = [0.01, -0.01, 0.01, -0.01]
    f = _fills(ds)
    opens = [100.0] * 4
    assert fw.exec_check(f, opens, 0.001, "u1", True, 0.9, True).state == "pass"
    assert fw.exec_check(f, opens, 0.001, "d12", True, 0.9, True).state == "fail"
    # n＝2 寬區間 → 不過；n_v＝1 → 只看平均絕對差（L2）
    assert fw.exec_check(_fills([0.002, 0.0035]), [100.0, 100.0], 0.001, "d12", True, 0.9, True).state == "fail"
    r1 = fw.exec_check(_fills([0.0005]), [100.0], 0.001, "d12", True, 0.9, True)
    assert r1.state == "pass" and r1.ci is None


def test_exec_unverifiable_source():
    r = fw.exec_check(_fills([0.0] * 4), [100.0] * 4, 0.001, "d12", True, 0.9, False)
    assert r.state == "unverified"
    assert fw.exec_check([], [], 0.001, "d12", True, 0.9, False).state == "fail"


# ================================================================ 9：comp


def test_composite_nav_equals_no_rebalance_replay():
    days = bdays("2027-01-04", "2027-12-31")[:50]
    rng = np.random.default_rng(1)
    a = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, 50)), index=days) * 3
    b = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, 50)), index=days) * 7
    cap = 1_000_000
    sh_a, sh_b = 0.7 * cap / a.iloc[0], 0.3 * cap / b.iloc[0]
    replay = (sh_a * a + sh_b * b) / cap
    assert np.allclose(fw.composite_nav(a, b, 0.7).to_numpy(), replay.to_numpy())


# ================================================================ 10：作業特性


def _pool(n=200, seed=3):
    rng = np.random.default_rng(seed)
    return [{"r": float(x), "w": 0.06} for x in rng.normal(0.02, 0.1, n)]


def _oc_windows(k=8):
    out = []
    for j in range(k):
        n_w = 15 + j
        out.append({"start": f"2020-01-{j + 1:02d}", "end": "2020-07-01", "n_w": n_w, "o_w": 3,
                    "exit_offsets": sorted(int(x) for x in np.linspace(5, 120, n_w)),
                    "month_end_offsets": [21, 42, 63, 84, 105, 126], "n_days": 126})
    return out


def test_shift_for_pf_hits_target():
    pool = _pool()
    r, w = [p["r"] for p in pool], [p["w"] for p in pool]
    for target in (1.0, 1.1, 1.3):
        c = fw.shift_for_pf(r, w, target, 1e-6)
        x = np.array(w) * (np.array(r) - c)
        assert x[x > 0].sum() / -x[x < 0].sum() == pytest.approx(target, abs=1e-6)


def test_oc_trade_level_same_seed_same_result_and_shared_draws():
    reg = make_reg()
    pool, po, wins = _pool(), _pool(30, seed=9), _oc_windows()
    a = fw.oc_trade_level(pool, po, wins, reg, 7, 400, T0)
    b = fw.oc_trade_level(pool, po, wins, reg, 7, 400, T0)
    pd.testing.assert_frame_equal(a, b)
    # C3 只看抽到的窗 → 各 p 共用同一組隨機數時必然相同
    assert a["p_c3"].nunique() == 1
    assert list(a["p"]) == [1.0, 1.1, 1.3, "backtest"]
    assert a.loc[a.p == 1.3, "p_c5"].iloc[0] >= a.loc[a.p == 1.0, "p_c5"].iloc[0]
    assert {"p_e10pf_1", "p_e10pf_5", "p_e10pf_10", "p_e10pf_15"} <= set(a.columns)
    assert (a["p_e10pf_1"] >= a["p_e10pf_15"]).all()


def test_oc_trade_level_draws_open_from_pool_open():
    reg = make_reg()
    pool, wins = _pool(), _oc_windows()
    good = [{"r": 0.0, "w": 0.06}]
    bad = [{"r": -50.0, "w": 0.06}]  # 未平倉巨虧 → 只要真的從 pool_open 抽，C5 幾乎全不過
    a = fw.oc_trade_level(pool, good, wins, reg, 7, 200, T0)
    b = fw.oc_trade_level(pool, bad, wins, reg, 7, 200, T0)
    assert b["p_c5"].max() < a["p_c5"].min()
    with pytest.raises(fw.ForwardError):
        fw.oc_trade_level(pool, [], wins, reg, 7, 10, T0)


def test_oc_h0_pf_about_one():
    pool = _pool(500)
    r, w = np.array([p["r"] for p in pool]), np.array([p["w"] for p in pool])
    c = fw.shift_for_pf(r, w, 1.0, 1e-6)
    rng = np.random.default_rng(0)
    pfs = []
    for _ in range(2000):
        i = rng.integers(len(r), size=60)
        x = w[i] * (r[i] - c)
        pfs.append(x[x > 0].sum() / -x[x < 0].sum())
    assert 0.9 < float(np.median(pfs)) < 1.1


def _window_obj(days, daily, trades, bench_daily=0.0005, cal=None):
    mes = [m for m in fw.month_ends(cal or days) if days[0] <= m <= days[-1]]
    return {"nav": nav_series(days, daily), "bench": {"0050": nav_series(days, bench_daily)},
            "trades": trades, "month_ends": mes}


def test_oc_window_level_h0_not_better_than_h1():
    reg = make_reg()
    cal = bdays("2019-01-01", "2020-12-31")
    wins = []
    for j in range(6):
        days = cal[j * 21: j * 21 + 127]
        tr = [{"pnl": 0.01, "amount": 0.06, "exit": days[10 + 3 * k]} for k in range(32)]
        tr += [{"pnl": -0.004, "amount": 0.06, "exit": days[12 + 3 * k]} for k in range(4)]
        tr.append({"pnl": 0.002, "amount": 0.06, "exit": None})
        wins.append(_window_obj(days, 0.001, tr, cal=cal))
    out = fw.oc_window_level(wins, reg, "breakout", 0.05, 11, 200, {"R": 0.0, "excess": {"0050": 0.0}}, -0.3, T0)
    assert out["h1"]["pass_rate"] >= out["h0"]["pass_rate"]
    assert out["h1"]["pass_rate"] == 1.0
    lo, hi = out["h1"]["ci"]
    assert lo <= out["h1"]["pass_rate"] <= hi
    assert out["excluded"] == ["C4", "live_run"] and out["eff_n"] == pytest.approx(6 / (126 / 21))


# ================================================================ 11：拒收截止日後資料


def test_window_starts_end_le_cutoff():
    cal = bdays("2025-01-01", "2027-03-31")
    st = fw.window_starts(cal, "2025-01-01", 21, 126, T0)
    for s in st:
        assert cal[cal.index(s) + 126] <= T0
    assert len(st) > 0


def _run_fn_factory(cal, leak=False):
    def run(s, e):
        days = [d for d in cal if s <= d <= e]
        if leak:
            days = days + ["2026-12-21"]
        nav = nav_series(days, 0.001)
        return {"nav": nav, "bench": {"0050": nav_series(days, 0.0005)},
                "closed": [{"r": 0.1, "w": 0.06, "exit": days[5]}], "open": [{"r": 0.0, "w": 0.06}]}
    return run


def test_fresh_start_windows_ok_and_rejects_after_cutoff():
    cal = bdays("2026-01-01", "2027-03-31")
    st = fw.window_starts(cal, "2026-01-01", 21, 63, T0)
    df = fw.fresh_start_windows(_run_fn_factory(cal), st, 63, T0, cal)
    assert (df["end"] <= T0).all() and set(df["n_w"]) == {1} and set(df["o_w"]) == {1}
    assert "excess_0050" in df.columns
    late = cal[cal.index(T0) - 62]  # 終點會落在 T0 之後
    with pytest.raises(fw.LookAheadError):
        fw.fresh_start_windows(_run_fn_factory(cal), [late], 63, T0, cal)
    with pytest.raises(fw.LookAheadError):
        fw.fresh_start_windows(_run_fn_factory(cal, leak=True), st[:1], 63, T0, cal)


def test_u1_style_windows_rejects_after_cutoff():
    cal = bdays("2025-01-01", "2026-12-18")
    nav = nav_series(cal, 0.0005)
    mes = fw.month_ends(cal)
    df = fw.u1_style_windows(nav, mes, 6, T0, {"0050": nav_series(cal, 0.0002)})
    assert len(df) == len(mes) - 6 and (df["end"] <= T0).all()
    nav2 = nav_series(cal + ["2026-12-21"], 0.0005)
    with pytest.raises(fw.LookAheadError):
        fw.u1_style_windows(nav2, mes, 6, T0)
    with pytest.raises(fw.LookAheadError):
        fw.u1_style_windows(nav, mes + ["2026-12-31"], 6, T0)


def test_oc_rejects_pool_after_cutoff():
    reg = make_reg()
    pool = _pool(20) + [{"r": 0.1, "w": 0.06, "exit_date": "2026-12-21"}]
    with pytest.raises(fw.LookAheadError):
        fw.oc_trade_level(pool, _pool(5), _oc_windows(), reg, 1, 10, T0)
    wins = _oc_windows()
    wins[0]["end"] = "2027-01-05"
    with pytest.raises(fw.LookAheadError):
        fw.oc_trade_level(_pool(20), _pool(5), wins, reg, 1, 10, T0)


def test_oc_window_level_rejects_after_cutoff():
    reg = make_reg()
    days = bdays("2026-10-01", "2027-01-29")
    w = _window_obj(days, 0.001, [{"pnl": 0.01, "amount": 0.06, "exit": days[5]}])
    with pytest.raises(fw.LookAheadError):
        fw.oc_window_level([w], reg, "breakout", 0.01, 1, 10, {"R": 0.0, "excess": {"0050": 0.0}}, -0.3, T0)


# ================================================================ 12：指紋、帳本 sha、C2、較嚴


def test_fingerprint():
    a = fw.fingerprint({"x": 1, "y": [1, 2], "z": 3}, ["x", "y"])
    b = fw.fingerprint({"y": [1, 2], "x": 1, "z": 99}, ["y", "x"])
    assert a == b
    assert a != fw.fingerprint({"x": 2, "y": [1, 2]}, ["x", "y"])
    with pytest.raises(fw.ForwardError):
        fw.fingerprint({"x": 1}, ["x", "y"])


def test_file_shas(tmp_path):
    p = tmp_path / "a.py"
    p.write_text("x=1\n", encoding="utf-8")
    import hashlib
    assert fw.file_shas([p]) == {str(p): hashlib.sha256(b"x=1\n").hexdigest()}


def test_ledger_sha_normalization():
    rows = [{"date": "2027-01-04", "sleeve": "s", "equity": 1000.004, "cash": 5.0},
            {"date": "2027-01-05", "sleeve": "s", "equity": 1001.0, "cash": 4.0}]
    fills = [{"fill_date": "2027-01-04", "sid": "2330", "side": "buy", "shares": 1000, "sim_price": 500.00001,
              "fee": 71.25}]
    base = fw.ledger_sha(rows, fills)
    shuffled = [{"cash": 4.0, "equity": 1001.0, "sleeve": "s", "date": "2027-01-05"},
                {"cash": 5.0 + 1e-9, "sleeve": "s", "date": "2027-01-04", "equity": 1000.0 - 1e-9}]
    f2 = [{"fee": 71.25, "sim_price": 500.0, "shares": 1000.0, "side": "buy", "sid": "2330", "fill_date": "2027-01-04"}]
    assert fw.ledger_sha(shuffled, f2) == base
    rows3 = copy.deepcopy(rows)
    rows3[1]["equity"] = 1001.02
    assert fw.ledger_sha(rows3, fills) != base
    with pytest.raises(fw.ForwardError):
        fw.ledger_sha([{"date": "d", "sleeve": "s", "mystery": 1.5}], [])


def test_c2_check():
    assert fw.c2_check("a", "a", "f", "f").state == "same"
    r = fw.c2_check("a", "b", "f", "f")
    assert r.state == "two_versions" and not r.same_ledger
    assert fw.c2_check("a", "a", "f", "g").state == "broken"


def test_c2_two_versions_does_not_fail_c2():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, c2=fw.C2Result("two_versions")), reg)
    assert v.checks["C2"]["pass"] is True and v.state == "pass"


def test_stricter():
    assert fw.stricter("pass", "fail") == "fail"
    assert fw.stricter("fail", "pass") == "fail"
    assert fw.stricter("pass", "undetermined") == "undetermined"
    assert fw.stricter("ok", "triggered") == "triggered"
    with pytest.raises(fw.ForwardError):
        fw.stricter("pass", "triggered")


def test_e9_two_versions_flip_takes_stricter():
    reg = make_reg()
    a = e9_inputs(reg)
    b = e9_inputs(reg, trades=[rt(10.0)] * 5)
    v, ev = fw.e9_two_versions(a, b, reg)
    assert v.state == "fail" and ev["kind"] == "two_version_verdict"
    v2, ev2 = fw.e9_two_versions(a, a, reg)
    assert v2.state == "pass" and ev2 is None


# ================================================================ M3：修 R 的錯


TZ = "+08:00"


def test_r_fix_ok_cases():
    ok = fw.r_fix_ok(False, True, f"2027-02-01T10:00:00{TZ}", f"2027-03-01T10:00:00{TZ}", None, T0)
    assert ok is True
    assert fw.r_fix_ok(False, True, f"2027-02-01T10:00:00{TZ}", None, "2026-12-17", T0) is True
    assert fw.r_fix_ok(True, True, f"2027-02-01T10:00:00{TZ}", None, None, T0) is False  # 舊版也過 → 沒證明是錯
    assert fw.r_fix_ok(False, False, f"2027-02-01T10:00:00{TZ}", None, None, T0) is False
    assert fw.r_fix_ok(False, True, f"2027-03-02T10:00:00{TZ}", f"2027-03-01T10:00:00{TZ}", None, T0) is False
    assert fw.r_fix_ok(False, True, f"2027-02-01T10:00:00{TZ}", None, "2027-01-15", T0) is False  # 用了前瞻資料
    with pytest.raises(fw.ForwardError):
        fw.r_fix_ok(False, True, "2027-02-01T10:00:00", "2027-03-01T10:00:00", None, T0)


def test_resolve_r_fix():
    old = fw.Verdict("fail", {}, ("x",), True)
    new = fw.Verdict("pass", {}, (), True)
    assert fw.resolve_r_fix(old, None, True, False).state == "undetermined"
    v = fw.resolve_r_fix(old, new, True, True)
    assert v.state == "pass" and "程式修正後才判" in v.notes
    assert fw.resolve_r_fix(old, new, False, True).state == "fail"
    assert fw.resolve_r_fix(new, old, False, True).state == "fail"


def test_r_fix_pending_makes_e9_undetermined():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, r_fix_pending=True), reg)
    assert v.state == "undetermined"


# ================================================================ 13：即時運行


def _run_log(days, live_mask, backfilled=()):
    out = []
    for d, ok in zip(days, live_mask):
        out.append({"date": d, "run_at": f"{d}T21:00:00+08:00" if ok else f"{d}T21:00:00+08:00",
                    "deadline": f"{d}T23:00:00+08:00" if ok else f"{d}T20:00:00+08:00",
                    "backfilled": d in backfilled})
    return out


def test_live_run_ratio_94_vs_95():
    days = bdays("2027-01-04", "2027-12-31")[:100]
    l94 = _run_log(days, [i >= 6 for i in range(100)])
    r = fw.live_run_check(l94, days[0], days[-1], 0.95, 60, [], days, None)
    assert r.live_days == 94 and not r.met
    l95 = _run_log(days, [i >= 5 for i in range(100)])
    r = fw.live_run_check(l95, days[0], days[-1], 0.95, 60, [], days, None)
    assert r.live_days == 95 and r.streak == 95 and r.met


def test_live_run_recon_breaks_streak_and_backfill_not_live():
    days = bdays("2027-01-04", "2027-12-31")[:100]
    log = _run_log(days, [True] * 100)
    r = fw.live_run_check(log, days[0], days[-1], 0.95, 60, [days[50]], days, None)
    assert r.streak == 50 and not r.met
    log2 = _run_log(days, [True] * 100, backfilled=set(days[:10]))
    r2 = fw.live_run_check(log2, days[0], days[-1], 0.95, 60, [], days, None)
    assert r2.live_days == 90 and r2.backfilled_days == 10 and not r2.met
    assert fw.live_run_check(log, None, days[-1], 0.95, 60, [], days, None).met is False


def test_live_run_streak_only_after_fixed_engine_m2():
    days = bdays("2027-01-04", "2027-12-31")[:100]
    log = _run_log(days, [True] * 100)
    r = fw.live_run_check(log, days[0], days[-1], 0.95, 60, [], days, fixed_from=days[45])
    assert r.live_days == 100 and r.streak == 55 and not r.met  # 條件 1 照算，條件 2 從修正版那天起算


def test_e9_not_affected_by_live_run():
    reg = make_reg()
    a = fw.e9_verdict(e9_inputs(reg), reg)
    b = fw.e9_verdict(e9_inputs(reg, live_run=fw.LiveRun("2027-01-04", 100, 0, 0, 0.0, 0, False)), reg)
    assert a.state == b.state == "pass"


# ================================================================ 14：對帳


def test_reconcile_only_events_and_m2_cause():
    days = ["2027-01-04", "2027-01-05", "2027-01-06", "2027-01-07"]
    web = pd.Series([1.0, 1.01, 1.03, 1.03], index=days)
    rep = pd.Series([1.0, 1.01, 1.02, 1.04], index=days)
    wf = [{"date": "2027-01-05", "sid": "A", "side": "buy", "shares": 2000},
          {"date": "2027-01-06", "sid": "B", "side": "buy", "shares": 30, "odd_lot": True}]
    rf = [{"date": "2027-01-05", "sid": "A", "side": "buy", "shares": 1000},
          {"date": "2027-01-06", "sid": "B", "side": "buy", "shares": 32, "odd_lot": True}]
    rc = fw.reconcile(wf, web, rf, rep, 0.0005, {"board": 1000, "odd": 1},
                      {"2027-01-06": "dividend_late", "2027-01-07": "engine_unfixed"})
    kinds = sorted((m["date"], m["kind"]) for m in rc.mismatches)
    assert kinds == [("2027-01-06", "shares"), ("2027-01-07", "daily_return")]
    assert [x["date"] for x in rc.excluded] == ["2027-01-06"]
    assert all(e["kind"] == "reconcile_mismatch" for e in rc.events)
    assert rc.unresolved_dates == {"2027-01-06", "2027-01-07"}


# ================================================================ 15：E9


def test_e9_breakout_pass_and_c3_fail():
    reg = make_reg()
    assert fw.e9_verdict(e9_inputs(reg), reg).state == "pass"
    v = fw.e9_verdict(e9_inputs(reg, trades=[rt(10.0)] * 20 + [rt(-1.0, closed=False)]), reg)
    assert v.state == "fail" and "C3" in v.reason


def test_e9_pending_before_end_and_frozen_required():
    reg = make_reg()
    inp = e9_inputs(reg)
    inp["asof"] = "2027-03-01"
    assert fw.e9_verdict(inp, reg).state == "pending"
    reg2 = make_reg()
    reg2["distribution"]["dist_sha"] = None
    with pytest.raises(fw.RegistrationError):
        fw.e9_verdict(e9_inputs(reg2), reg2)
    reg3 = make_reg()
    reg3["r_lock"]["ref_ledger_sha"] = None
    with pytest.raises(fw.RegistrationError):
        fw.e10_check({"exp_id": "breakout"}, reg3, "2027-01-29")


def test_e9_zero_trades_pf_none_fails_c5():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, trades=[]), reg)
    assert v.state == "fail" and v.checks["C5"]["pass"] is False and v.checks["C3"]["pass"] is False


def test_e9_type_etf_c3_not_applicable_c4_required():
    reg = make_reg()
    inp = e9_inputs(reg, "qld_vol", trades=[rt(10.0)] * 3 + [rt(-2.0)])
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C3"]["applies"] is False and v.checks["C4"]["required"] is True and v.state == "pass"
    bad = fw.ExecCheck("fail", 5, 5, 0.01, 0.01, (0.005, 0.015), 0, 0, "x")
    assert fw.e9_verdict(e9_inputs(reg, "qld_vol", trades=inp["trades"], exec=bad), reg).state == "fail"
    # 非 ETF 型 C4 只報告
    assert fw.e9_verdict(e9_inputs(reg, exec=bad), reg).state == "pass"


def test_e9_c4_unverified_undetermined_reason_data_supply():
    reg = make_reg()
    f = _fills([0.0] * 10)
    ex = fw.exec_check(f, [100.0] * 4 + [None] * 6, 0.001, "d12", True, 0.9, True)
    v = fw.e9_verdict(e9_inputs(reg, "qld_vol", trades=[rt(10.0)] * 3 + [rt(-2.0)], exec=ex), reg)
    assert v.state == "undetermined" and "資料供應" in v.reason
    # 其他必要條件沒過 → 不過（較嚴）
    v2 = fw.e9_verdict(e9_inputs(reg, "qld_vol", trades=[rt(-2.0)], exec=ex), reg)
    assert v2.state == "fail"


def test_e9_qld_unverifiable_source_at_most_undetermined():
    reg = make_reg()
    reg["sources"]["qld_vol"]["official_open"] = "unverifiable"
    v = fw.e9_verdict(e9_inputs(reg, "qld_vol", trades=[rt(10.0)] * 3 + [rt(-2.0)]), reg)
    assert v.state == "undetermined"


def test_e9_d8_unsigned_falls_back_to_etf_type():
    reg = make_reg()
    del reg["experiments"]["qld_vol"]["e9_type"]
    v = fw.e9_verdict(e9_inputs(reg, "qld_vol", trades=[rt(10.0)] * 3 + [rt(-2.0)]), reg)
    assert v.checks["C3"]["applies"] is True and v.state == "fail"


def test_e9_missing_nav_undetermined_and_final_after_grace():
    reg = make_reg()
    inp = e9_inputs(reg)
    inp["nav"] = inp["nav"].drop(inp["window"].days[10])
    v = fw.e9_verdict(inp, reg)
    assert v.state == "undetermined" and not v.final
    inp["days_since_end"] = 19
    assert not fw.e9_verdict(inp, reg).final
    inp["days_since_end"] = 20
    v2 = fw.e9_verdict(inp, reg)
    assert v2.final and "建議移除" in v2.reason and "不是策略本身" in v2.reason and "由你決定" in v2.reason
    inp["c2"] = fw.C2Result("broken")
    inp["nav"] = e9_inputs(reg)["nav"]
    assert fw.e9_verdict(inp, reg).state == "undetermined"


def test_e9_core_satellite_link_and_d11_reason():
    reg = make_reg()
    good_b = fw.Verdict("pass", {}, (), True)
    inp = e9_inputs(reg, "core_satellite", linked=good_b)
    assert fw.e9_verdict(inp, reg).state == "pass"
    bad_b = fw.Verdict("fail", {}, ("C3",), True)
    assert fw.e9_verdict(e9_inputs(reg, "core_satellite", linked=bad_b), reg).state == "fail"
    # 對 comp 過、只對 0050 不過
    win = inp["window"]
    bench = {"0050": nav_series(win.days, 0.004), "comp": nav_series(win.days, 0.0005)}
    v = fw.e9_verdict(e9_inputs(reg, "core_satellite", linked=good_b, bench_nav=bench,
                                p10={"R": -0.1, "excess": {"0050": 0.0, "comp": -0.2}}), reg)
    assert v.state == "fail" and fw.CS_REASON in v.reason
    with pytest.raises(fw.ForwardError):
        fw.e9_verdict(e9_inputs(reg, "core_satellite"), reg)


def test_e9_etf_recovery_vs_qqq200_full_e9():
    reg = make_reg()
    inp = e9_inputs(reg, "etf", track="etf_recovery", trades=[], p10={"R": 9.9, "excess": {"0050": 9.9}},
                    exec=fw.exec_check([], [], 0.001, "d12", False, 0.9, True))
    v = fw.e9_verdict(inp, reg)
    assert v.state == "pass" and "C5" not in v.checks  # 不看 PF、不比 0050
    v_bad = fw.e9_verdict(dict(inp, c10_ok=False), reg)
    assert v_bad.state == "fail"  # 退回後恢復：C10 要過
    inp2 = e9_inputs(reg, "qqq_200ma", track="etf_recovery", trades=[], p10={"R": 9.9, "excess": {"QQQ": 9.9}})
    v2 = fw.e9_verdict(inp2, reg)
    assert v2.state == "fail" and "C5" in v2.checks and v2.notes


def test_e9_recon_and_c10_c11_report_only_for_new():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, c10_ok=False, c11_unresolved=["x"]), reg)
    assert v.state == "pass" and v.checks["C10"]["required"] is False


def test_e9_c9_e10_trigger_fails():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, e10_triggers=[fw.Trigger("pf12", "2027-03-31", 0.5, 1.0)]), reg)
    assert v.state == "fail" and v.checks["C9"]["pass"] is False


def test_e9_c6_half_rule_from_reg():
    reg = make_reg()
    win = fw.window("breakout", reg, TW_CAL)
    inp = e9_inputs(reg, nav=nav_series(win.days, -0.0005), bench_nav={"0050": nav_series(win.days, -0.001)},
                    p10={"R": -0.5, "excess": {"0050": -0.5}})
    assert fw.e9_verdict(inp, reg).checks["C6:0050"]["pass"] is True
    reg["thresholds"]["c6_rule"] = "literal"
    assert fw.e9_verdict(inp, reg).checks["C6:0050"]["pass"] is False


# ================================================================ 15：E10


def _e10_inputs(reg, exp_id="breakout", nav=None, bench=None, fills=(), mdd_bt=-0.3, start="2026-12-18"):
    days = [d for d in TW_CAL if d >= start]
    return {"exp_id": exp_id, "nav": nav if nav is not None else nav_series(days, 0.001),
            "bench_nav": bench or {b: nav_series(days, 0.0005) for b in reg["experiments"][exp_id]["benchmarks"]},
            "fills": list(fills), "divs": [], "marks": {}, "exit_cost": no_cost, "month_ends": MES_TW,
            "mdd_bt": mdd_bt}


def test_e10_dd_triggers_and_impossible_never():
    reg = make_reg()
    days = [d for d in TW_CAL if d >= T0]
    nav = pd.Series(1.0, index=days)
    nav[days[30]:] = 0.5
    r = fw.e10_check(_e10_inputs(reg, nav=nav, mdd_bt=-0.3), reg, "2027-06-30")
    assert r.state == "triggered" and r.triggers[0].kind == "dd" and r.triggers[0].date == days[30]
    nav2 = pd.Series(1.0, index=days)
    nav2[days[30]:] = 0.05  # −95%，但線 ≤ −100%
    r2 = fw.e10_check(_e10_inputs(reg, nav=nav2, mdd_bt=-0.7), reg, "2027-01-29")
    assert not any(t.kind == "dd" for t in r2.triggers) and r2.checks["dd"]["impossible"] is True


def test_e10_pf_and_min_trades_from_reg():
    reg = make_reg()
    r = fw.e10_check(_e10_inputs(reg, fills=_loss_fills(4)), reg, "2027-06-30")
    assert not any(t.kind == "pf12" for t in r.triggers)
    reg["thresholds"]["min_trades"] = 1
    r = fw.e10_check(_e10_inputs(reg, fills=_loss_fills(4)), reg, "2027-06-30")
    pf = [t for t in r.triggers if t.kind == "pf12"]
    assert pf and pf[0].date == "2027-01-29"


def test_e10_core_satellite_any_bench_lag():
    reg = make_reg()
    days = [d for d in TW_CAL if d >= T0]
    bench = {"0050": nav_series(days, 0.0), "comp": nav_series(days, 0.004)}
    r = fw.e10_check(_e10_inputs(reg, "core_satellite", bench=bench), reg, "2027-12-31")
    benches = {t.bench for t in r.triggers if t.kind.startswith("lag")}
    assert benches == {"comp"} and r.state == "triggered"


def test_e10_live_etf_no_dd_line_and_roll_uses_history():
    reg = make_reg()
    days = [d for d in TW_CAL if d >= "2026-12-01"]
    hist_days = bdays("2026-05-01", "2026-11-30")
    all_days = hist_days + days
    nav = pd.Series(1.0, index=all_days)
    bench = pd.Series(1.0, index=all_days)
    bench[hist_days[0]:] = np.linspace(0.8, 1.0, len(hist_days)).tolist() + [1.0] * len(days)
    nav.iloc[:] = 1.0
    nav[days[2]:] = 0.2  # 跌很深，但單一實際下單不設跌幅線
    mes = fw.month_ends(all_days + [d for d in TW_CAL if d > days[-1]])
    inp = {"exp_id": "etf", "nav": nav, "bench_nav": {"0050": bench}, "fills": [], "divs": [], "marks": {},
           "exit_cost": no_cost, "month_ends": mes}
    r = fw.e10_check(inp, reg, "2026-12-31")
    assert not any(t.kind == "dd" for t in r.triggers)
    lb = [t for t in r.triggers if t.kind == "lag_b"]
    assert lb and lb[0].date == "2026-12-31"  # 第一次檢查 12/31，(b) 用 T0 前歷史


# ================================================================ 16：修訂、登記 sha、凍結順序


def test_amendment_stricter_ok_looser_fails():
    old = make_reg()
    new = copy.deepcopy(old)
    new["thresholds"]["c3_min_trades"] = 31
    new["thresholds"]["lag_pp"] = 0.10
    new["amendments"].append({"what": "c3", "old": 30, "new": 31, "why": "x", "known_market_cutoff": "2027-01-05"})
    ok, errs = fw.amendment_ok(old, new, fw.DIRECTION_TABLE)
    assert ok, errs
    loose = copy.deepcopy(new)
    loose["thresholds"]["c5_min_pf"] = 1.05
    assert not fw.amendment_ok(old, loose, fw.DIRECTION_TABLE)[0]


@pytest.mark.parametrize("path,val", [
    (("experiments", "breakout", "t_end"), "2027-12-17"),
    (("experiments", "breakout", "t0"), "2026-12-21"),
    (("experiments", "qld_vol", "e9_type"), "non_etf"),
    (("experiments", "etf", "etf_type"), False),
    (("oc", "seed_trade"), 1),
    (("distribution", "method"), "B"),
    (("r_lock", "commit"), "zzz"),
    (("web_lock", "commit"), "zzz"),
    (("judge_lock", "commit"), "zzz"),
    (("thresholds", "c6_rule"), "literal"),
    (("thresholds", "undetermined_grace_days"), 40),
])
def test_amendment_forbidden_changes(path, val):
    old = make_reg()
    new = copy.deepcopy(old)
    node = new
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = val
    new["amendments"].append({"what": "x", "old": 1, "new": 2, "why": "x", "known_market_cutoff": "2027-01-05"})
    assert not fw.amendment_ok(old, new, fw.DIRECTION_TABLE)[0]


def test_amendment_benchmarks_only_add():
    old = make_reg()
    new = copy.deepcopy(old)
    new["experiments"]["breakout"]["benchmarks"].append("comp")
    new["amendments"].append({"what": "x", "old": 1, "new": 2, "why": "x", "known_market_cutoff": "2027-01-05"})
    assert fw.amendment_ok(old, new, fw.DIRECTION_TABLE)[0]
    swap = copy.deepcopy(new)
    swap["experiments"]["breakout"]["benchmarks"] = ["TAIEX"]
    assert not fw.amendment_ok(old, swap, fw.DIRECTION_TABLE)[0]


def test_amendment_fill_once():
    old = make_reg()
    old["distribution"]["dist_sha"] = None
    old["oc"]["oc_sha"] = None
    old["r_lock"]["ref_ledger_sha"] = None
    first = copy.deepcopy(old)
    for sec, key in fw.FILL_ONCE_PATHS:
        first[sec][key] = "b" * 64
    first["amendments"].append({"what": "fill", "old": None, "new": "b", "why": "4.3", "known_market_cutoff": "x"})
    assert fw.amendment_ok(old, first, fw.DIRECTION_TABLE)[0]
    for sec, key in fw.FILL_ONCE_PATHS:
        second = copy.deepcopy(first)
        second[sec][key] = "c" * 64
        second["amendments"].append({"what": "fill", "old": "b", "new": "c", "why": "x", "known_market_cutoff": "x"})
        assert not fw.amendment_ok(first, second, fw.DIRECTION_TABLE)[0]


def test_amendment_needs_exactly_one_record():
    old = make_reg()
    new = copy.deepcopy(old)
    new["thresholds"]["c3_min_trades"] = 31
    assert not fw.amendment_ok(old, new, fw.DIRECTION_TABLE)[0]


def test_reg_sha_ok_and_forward_py_independent():
    import hashlib
    reg_bytes = json.dumps(make_reg(), ensure_ascii=False, sort_keys=True).encode("utf-8")
    sha = hashlib.sha256(reg_bytes).hexdigest()
    assert fw.reg_sha_ok(reg_bytes, sha + "\n")
    assert not fw.reg_sha_ok(reg_bytes, "0" * 64)
    assert not fw.reg_sha_ok(reg_bytes, sha[:-1])
    assert fw.load_registration(reg_bytes, sha)["thresholds"]["c3_min_trades"] == 30
    with pytest.raises(fw.RegistrationError):
        fw.load_registration(reg_bytes + b" ", sha)
    # forward.py 不寫死任何 sha：原始碼裡沒有 64 位 hex
    import re
    assert not re.search(r"[0-9a-f]{64}", FWD_PATH.read_text(encoding="utf-8"))


def test_freeze_order_ok():
    assert fw.freeze_order_ok(["results/r6_forward_dist.json", "config/r6_forward_registration.json"])
    assert not fw.freeze_order_ok(["results/forward_status.json"])
    assert not fw.freeze_order_ok(["./results/forward_events.jsonl"])


# ================================================================ 17：網站列、白話、事件


def _meta(reg, exp_id="breakout", **over):
    win = fw.window(exp_id, reg, TW_CAL if reg["experiments"][exp_id]["market"] == "tw" else US_CAL)
    m = {"id": exp_id, "name": "新高突破", "kind": reg["experiments"][exp_id]["kind"], "status": "paper",
         "window": win, "asof": "2027-02-01", "n_closed": 4, "c3_limit": 30, "pace_note": "，照過去速度 6 個月約 15～21 筆",
         "exec": ok_exec(), "c2": fw.C2Result("same"), "live_streak_need": 60, "registration_sha": SHA}
    m.update(over)
    return m


def _e10_ok(impossible=True):
    return fw.E10Result((), {"dd": {"value": -0.05, "limit": -1.2, "impossible": impossible},
                             "pf12": {"value": None, "n": 0, "min_trades": 5}, "lag_a": [], "lag_b": []})


def test_status_row_mid_period():
    reg = make_reg()
    row = fw.status_row(None, _e10_ok(), _meta(reg))
    assert row["proposed_status"] is None and not row["needs_user"] and row["status"] == "paper"
    assert row["e9"]["state"] == "pending" and row["ledger"] == "replay"
    assert "跑了" in row["plain"] and "實際上不會碰到" in row["plain"] and "期滿要 30 筆" in row["plain"]
    json.dumps(row, ensure_ascii=False)


def test_status_row_triggers_and_verdicts():
    reg = make_reg()
    trig = fw.E10Result((fw.Trigger("pf12", "2027-03-31", 0.6, 1.0),), _e10_ok().checks)
    row = fw.status_row(None, trig, _meta(reg, oc={"pass_if_edge": 0.4, "pass_if_no_edge": 0.2, "e10_false_kill": 0.15}))
    assert row["proposed_status"] == "removed" and row["needs_user"]
    assert "3/31" in row["plain"] and "15%" in row["plain"]
    v = fw.Verdict("fail", {"C6:0050": {"required": True, "pass": False}}, ("沒過：C6:0050", fw.CS_REASON), True)
    row2 = fw.status_row(v, _e10_ok(), _meta(reg, "core_satellite", name="核心加衛星"))
    assert row2["proposed_status"] == "removed" and "ETF 換檔規則" in row2["plain"]
    vp = fw.Verdict("pass", {}, (), True)
    row3 = fw.status_row(vp, _e10_ok(), _meta(reg, "qld_vol", name="QLD 版"))
    assert row3["proposed_status"] == "promotion_review" and "60 個交易日" in row3["plain"]
    ex = fw.ExecCheck("unverified", 10, 4, 0.0, 0.0, None, 0, 0, "資料供應")
    vu = fw.Verdict("undetermined", {}, ("C4 未驗",), True)
    row4 = fw.status_row(vu, _e10_ok(), _meta(reg, "qld_vol", name="QLD 版", exec=ex))
    assert "10 筆成交" in row4["plain"] and "4 筆" in row4["plain"] and "由你決定" in row4["plain"]


def test_status_row_live_trigger_proposes_paper():
    reg = make_reg()
    trig = fw.E10Result((fw.Trigger("lag_b", "2026-12-31", -0.2, -0.15, "0050"),), _e10_ok().checks)
    row = fw.status_row(None, trig, _meta(reg, "etf", name="ETF 換檔規則", status="live", c3_limit=None))
    assert row["proposed_status"] == "paper" and "12/31" in row["plain"] and "你同意前什麼都不動" in row["plain"]


def test_plain_text_disclosure_and_backfill():
    reg = make_reg()
    row = fw.status_row(None, _e10_ok(), _meta(reg, disclosure={"show": True, "d1_extended": False},
                                                backfilled_dates=["2026-12-21"]))
    assert "6/18 幾乎一定" in row["plain"] and "1 月算出" in row["plain"] and "事後補算" in row["plain"]
    reg["experiments"]["breakout"]["t_end"] = "2027-12-17"
    row2 = fw.status_row(None, _e10_ok(), _meta(reg, disclosure={"show": True, "d1_extended": True}))
    assert "2027/12/17" in row2["plain"]


def test_new_events_dedup_supersede_and_after_the_fact():
    reg = make_reg()
    trig = fw.E10Result((fw.Trigger("dd", "2026-12-22", -0.5, -0.45),), _e10_ok().checks)
    row = fw.status_row(None, trig, _meta(reg, backfilled_dates=["2026-12-22"]))
    ev = fw.new_events([], row, "2027-01-05", "L" * 64)
    assert len(ev) == 1 and ev[0]["after_the_fact"] and ev[0]["detected_on"] == "2027-01-05"
    assert ev[0]["dedup_key"] == ["breakout", "e10_trigger", "2026-12-22"]
    assert fw.new_events(ev, row, "2027-01-06", "L" * 64) == []  # 重跑不重複
    trig2 = fw.E10Result((fw.Trigger("dd", "2026-12-22", -0.55, -0.45),), _e10_ok().checks)
    row2 = fw.status_row(None, trig2, _meta(reg))
    ev2 = fw.new_events(ev, row2, "2027-01-07", "L" * 64)
    assert len(ev2) == 1 and ev2[0]["supersedes"] == ev[0]["event_id"] and not ev2[0]["after_the_fact"]
    assert ev2[0]["event_id"] != ev[0]["event_id"]


def test_new_events_e9_and_exec_unverified():
    reg = make_reg()
    ex = fw.ExecCheck("unverified", 10, 4, 0.0, 0.0, None, 0, 0, "資料供應")
    vu = fw.Verdict("undetermined", {}, ("C4 未驗",), True)
    row = fw.status_row(vu, _e10_ok(), _meta(reg, "qld_vol", name="QLD 版", exec=ex))
    kinds = sorted(e["kind"] for e in fw.new_events([], row, "2027-06-21"))
    assert kinds == ["e9_verdict", "exec_unverified"]


# ================================================================ 補充邊界


def test_e10_dd_equal_to_line_not_trigger():
    reg = make_reg()
    days = [d for d in TW_CAL if d >= T0]
    nav = pd.Series(1.0, index=days)
    nav[days[30]:] = 0.25  # 跌 −75%，線＝−1.5×0.5＝−75%：相等不觸發
    r = fw.e10_check(_e10_inputs(reg, nav=nav, mdd_bt=-0.5), reg, "2027-02-26")
    assert not any(t.kind == "dd" for t in r.triggers)


def test_fill_after_t_end_not_counted():
    reg = make_reg()
    win = fw.window("breakout", reg, TW_CAL)
    after = TW_CAL[TW_CAL.index(win.end) + 1]  # T_end 收盤決定的單，隔天才成交
    fills = [{"date": after, "sid": "A", "side": "buy", "shares": 1, "price": 10.0, "fee": 0},
             {"date": TW_CAL[TW_CAL.index(after) + 3], "sid": "A", "side": "sell", "shares": 1, "price": 9.0}]
    assert fw.round_trips(fills, [], {}, win.start, win.end, no_cost) == []


def test_e9_ignores_reconcile_results():
    """對帳差異只產生作業事件；undetermined 只來自 R 本身或 C4 第二來源。"""
    reg = make_reg()
    rc = fw.ReconCheck(({"date": "2027-01-05", "kind": "shares"},), (), ())
    v = fw.e9_verdict(e9_inputs(reg, recon=rc), reg)
    assert v.state == "pass"
