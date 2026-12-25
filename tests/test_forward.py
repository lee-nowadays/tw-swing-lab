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
SRC_OK = "vendor"  # 登記指名、非同源的第二來源
SRC_FALLBACK = "same_feed"  # 和模擬價同源（e9_type＝etf 時不算）
SNAP_SHA = "c" * 64  # 合成登記檔的設定快照 sha（C2 用）
EXP_IDS = ("breakout", "core_satellite", "qld_vol", "etf", "qqq_200ma")
C11_KINDS = ["data_gap", "missing_action_suspect", "replay_error"]  # S5：對帳差異、資料修正不進 C11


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
        "sources": {k: {"official_open": [SRC_OK, SRC_FALLBACK], "same_source": [SRC_FALLBACK]}
                    for k in ("breakout", "core_satellite", "qld_vol", "etf", "qqq_200ma")},
        "reconcile": {"tol_daily": 0.0005, "share_tol": {"board": 1000, "odd": 1},
                      "known_causes": ["dividend_late", "data_source", "capital_change"]},
        "config_snapshot": {k: {"sha256": SNAP_SHA} for k in EXP_IDS},
        "c11": {"error_kinds": list(C11_KINDS), "action_sources": ["twse", "finmind"]},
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


SLIP = 0.001


def _open_for(side: str, price: float, d: float = 0.0) -> float:
    """讓 d_exec＝d 的第二來源開盤價。"""
    base = price / (1 + SLIP) if side == "buy" else price / (1 - SLIP)
    return base / (1 + d)


def make_fill(date, sid, side, price, shares=1, d=0.0, source=SRC_OK, odd_lot=False, verified=True):
    return {"date": date, "sid": sid, "side": side, "shares": shares, "price": price, "fee": 0.0,
            "sim_price": price, "slip_model": SLIP, "odd_lot": odd_lot,
            "official_open": _open_for(side, price, d) if verified else None,
            "open_source": source if verified else None}


def trade_fills(win, closed=(), open_=(), start_k=1):
    """合成 R 的原始成交：closed 每個 pnl＝一筆買 1 股 100、隔天賣 100+pnl（窗內出場）；open_ 每個 pnl＝窗內買、
    窗末沒賣，T_end 收盤 100+pnl。回傳 (fills, marks)。"""
    days = list(win.days)
    fills, marks = [], {}
    k = start_k
    for i, pnl in enumerate(closed):
        b, sday = days[k], days[k + 1]
        fills += [make_fill(b, f"C{i}", "buy", 100.0), make_fill(sday, f"C{i}", "sell", 100.0 + pnl)]
        marks[f"C{i}"] = {d: 100.0 for d in days}  # 月底估值用（E10 滾動 PF 跨月底時要）
        k = k + 1 if k + 2 < len(days) - 1 else start_k
    for i, pnl in enumerate(open_):
        fills.append(make_fill(days[-3], f"O{i}", "buy", 100.0))
        marks[f"O{i}"] = {win.end: 100.0 + pnl}
    return fills, marks


def dist_file(reg, p10s: dict, mdd_bt: float = -0.30) -> bytes:
    """合成分布結果檔（M-h：e9_verdict 核 dist_sha 後讀 p10、mdd_bt），並把登記檔的 dist_sha 設成它的 sha。"""
    exps = {}
    for k, e in reg["experiments"].items():
        exps[k] = {"p10": p10s.get(k) or {"R": -0.10, "excess": {b: -0.20 for b in e["benchmarks"]}},
                   "mdd_bt": mdd_bt}
    raw = json.dumps({"experiments": exps}, sort_keys=True).encode("utf-8")
    reg["distribution"]["dist_sha"] = fw._sha(raw)
    return raw


LEDGER_FILL_KEYS = ("date", "sid", "side", "shares", "price", "fee", "sim_price", "board_shares", "odd_shares")


def ledger_pair(nav, c2: str = "same", fills=(), skipped=(), actions=()) -> dict:
    """C2 用的兩版 R 帳本：same／two_versions（帳本不同）／broken（快照 sha 變了）。
    M-l：鎖定版帳本的淨值、成交、沒成交的單就是判定用的那些（fills 只留帳本會有的欄位）。"""
    rows = [{"date": d, "sleeve": "x", "equity": float(v)} for d, v in nav.items() if not pd.isna(v)]
    rest = [{k: f[k] for k in LEDGER_FILL_KEYS if k in f} for f in fills]
    rest += [{"date": x["date"], "sid": x["sid"], "side": "skip", "code": x.get("code")} for x in skipped]
    rest += [dict(a) for a in actions]
    locked = {"rows": rows, "fills": rest, "snapshot_sha256": SNAP_SHA}
    cur = {"rows": [dict(r) for r in rows], "fills": [dict(x) for x in rest], "snapshot_sha256": SNAP_SHA}
    if c2 == "two_versions":
        cur["rows"][-1]["equity"] += 1.0
    elif c2 == "broken":
        cur["snapshot_sha256"] = "d" * 64
    return {"locked": locked, "current": cur}


def e9_inputs(reg, exp_id="breakout", **over):
    """E9 的合成輸入。舊寫法 trades=[rt(...)] 會轉成原始成交（e9_verdict 不收算好的交易，S2）。
    M-h：e9_verdict 自己算的東西給原始資料（日曆、分布結果檔、兩版帳本、網站成交、事件檔）；舊寫法的
    p10＝… 寫進分布結果檔、days_since_end＝n 換成 asof＝T_end 後第 n 個交易日、c2＝… 換成兩版帳本、
    c10_ok＝False 換成網站少一筆成交、c11_unresolved＝[…] 換成事件檔裡未解決的錯誤事件（也照樣傳進去給它核對）。"""
    cal = US_CAL if reg["experiments"][exp_id]["market"] == "us" else TW_CAL
    win = over.get("window") or fw.window(exp_id, reg, cal)
    nav = over.get("nav", nav_series(win.days, 0.002))
    bench = {b: nav_series(win.days, 0.0005) for b in reg["experiments"][exp_id]["benchmarks"]}
    trades = over.pop("trades", None)
    if trades is None:
        trades = [rt(10.0) for _ in range(28)] + [rt(-5.0) for _ in range(4)]
    fills, marks = trade_fills(win, [t.pnl for t in trades if t.closed], [t.pnl for t in trades if not t.closed])
    fills = over.get("fills", fills)
    after = [d for d in cal if d > win.end]
    asof = win.end
    if "days_since_end" in over and "asof" not in over:
        n = over["days_since_end"]
        asof = after[n - 1] if n > 0 else win.end
    p10 = over.pop("p10", None)
    c2 = over.pop("c2", fw.C2Result("same"))
    c10_ok = over.pop("c10_ok", True)
    c11 = over.pop("c11_unresolved", [])
    web_fills = [dict(f) for f in fills if win.start < f["date"] <= win.end]
    r_skipped = []
    if not c10_ok:
        if web_fills:
            web_fills = web_fills[1:]
        else:
            r_skipped = [{"date": win.days[3], "sid": "S", "code": "buy_no_cash"}]
    events = [{"event_id": str(x), "kind": "data_gap", "strategy": exp_id, "trigger_date": win.days[5],
               "detected_on": win.days[5]} for x in c11]
    inp = {
        "exp_id": exp_id, "asof": asof, "calendar": cal, "window": win, "nav": nav, "bench_nav": bench,
        "fills": fills, "divs": [], "marks": marks, "exit_cost": no_cost, "track": "new",
        "dist_bytes": dist_file(reg, {exp_id: p10} if p10 is not None else {}),
        "c2": c2,
        "web": {"fills": web_fills, "skipped": []}, "r_skipped": r_skipped, "c10_ok": c10_ok,
        "events": events, "c11_unresolved": list(c11),
    }
    if p10 is not None:
        inp["p10"] = p10
    inp.update(over)
    if "ledgers" not in over:  # M-l：鎖定版帳本照最後的 nav、fills、r_skipped 建
        inp["ledgers"] = ledger_pair(inp["nav"], c2.state, inp["fills"], inp.get("r_skipped") or ())
    return inp


def relock(inp, **over):
    """改了判定用的 nav／fills／r_skipped 之後，鎖定版帳本跟著換（模擬 R 本身就是那樣），C2 狀態照舊。"""
    out = dict(inp, **over)
    st = out.get("c2", fw.C2Result("same")).state
    out["ledgers"] = ledger_pair(out["nav"], st, out["fills"], out.get("r_skipped") or ())
    return out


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
    assert mods <= {"__future__", "hashlib", "json", "math", "dataclasses", "datetime", "decimal", "fractions",
                    "pathlib", "types", "typing", "numpy", "pandas"}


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


def _pool(n=200, seed=3, key="exit_date"):
    rng = np.random.default_rng(seed)
    return [{"r": float(x), "w": 0.06, key: "2020-06-30"} for x in rng.normal(0.02, 0.1, n)]


def _pool_open(n=30, seed=9):
    return _pool(n, seed, key="mark_date")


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
    pool, po, wins = _pool(), _pool_open(), _oc_windows()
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
    good = [{"r": 0.0, "w": 0.06, "mark_date": "2020-06-30"}]
    bad = [{"r": -50.0, "w": 0.06, "mark_date": "2020-06-30"}]  # 未平倉巨虧 → 只要真的從 pool_open 抽，C5 幾乎全不過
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
        fw.oc_trade_level(pool, _pool_open(5), _oc_windows(), reg, 1, 10, T0)
    wins = _oc_windows()
    wins[0]["end"] = "2027-01-05"
    with pytest.raises(fw.LookAheadError):
        fw.oc_trade_level(_pool(20), _pool_open(5), wins, reg, 1, 10, T0)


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


def _two_version_inputs(a, b):
    """同一對帳本：locked＝a 的 R、current＝b 的 R（M-l：兩次判定各綁自己那一版）。"""
    la = ledger_pair(a["nav"], "same", a["fills"], a.get("r_skipped") or ())["locked"]
    lb = ledger_pair(b["nav"], "same", b["fills"], b.get("r_skipped") or ())["locked"]
    led = {"locked": la, "current": lb}
    strip = lambda x: {k: v for k, v in x.items() if k != "c2"}  # noqa: E731
    return dict(strip(a), ledgers=led), dict(strip(b), ledgers=led)


def test_e9_two_versions_flip_takes_stricter():
    reg = make_reg()
    a = e9_inputs(reg)
    b = e9_inputs(reg, trades=[rt(10.0)] * 5)
    a2, b2 = _two_version_inputs(a, b)
    v, ev = fw.e9_two_versions(a2, b2, reg)
    assert v.state == "fail" and ev["kind"] == "two_version_verdict"
    v2, ev2 = fw.e9_two_versions(a, a, reg)
    assert v2.state == "pass" and ev2 is None
    # M-l：現行版那次判定用的成交不是現行版帳本的 → 拒絕；兩次用不同對帳本 → 拒絕
    with pytest.raises(fw.ForwardError, match="M-l"):
        fw.e9_two_versions(a2, dict(b2, fills=a["fills"]), reg)
    with pytest.raises(fw.ForwardError, match="同一對"):
        fw.e9_two_versions(a2, b, reg)
    with pytest.raises(fw.ForwardError, match="ledger_version"):
        fw.e9_two_versions(dict(a2, ledger_version="current"), b2, reg)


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
    r = fw.live_run_check(l94, days[0], days[-1], 0.95, 60, [], days, None, asof=days[-1])
    assert r.live_days == 94 and not r.met
    l95 = _run_log(days, [i >= 5 for i in range(100)])
    r = fw.live_run_check(l95, days[0], days[-1], 0.95, 60, [], days, None, asof=days[-1])
    assert r.live_days == 95 and r.streak == 95 and r.met


def test_live_run_recon_breaks_streak_and_backfill_not_live():
    days = bdays("2027-01-04", "2027-12-31")[:100]
    log = _run_log(days, [True] * 100)
    r = fw.live_run_check(log, days[0], days[-1], 0.95, 60, [days[50]], days, None, asof=days[-1])
    assert r.streak == 50 and not r.met
    log2 = _run_log(days, [True] * 100, backfilled=set(days[:10]))
    r2 = fw.live_run_check(log2, days[0], days[-1], 0.95, 60, [], days, None, asof=days[-1])
    assert r2.live_days == 90 and r2.backfilled_days == 10 and not r2.met
    assert fw.live_run_check(log, None, days[-1], 0.95, 60, [], days, None, asof=days[-1]).met is False


def test_live_run_streak_only_after_fixed_engine_m2():
    days = bdays("2027-01-04", "2027-12-31")[:100]
    log = _run_log(days, [True] * 100)
    r = fw.live_run_check(log, days[0], days[-1], 0.95, 60, [], days, fixed_from=days[45], asof=days[-1])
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
    rc = fw.reconcile(wf, web, rf, rep, make_reg(),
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
    inp2 = e9_inputs(reg2)
    reg2["distribution"]["dist_sha"] = None
    with pytest.raises(fw.RegistrationError):
        fw.e9_verdict(inp2, reg2)
    reg3 = make_reg()
    reg3["r_lock"]["ref_ledger_sha"] = None
    with pytest.raises(fw.RegistrationError):
        fw.e10_check({"exp_id": "breakout"}, reg3, "2027-01-29")


def test_e9_zero_trades_pf_none_fails_c5():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, trades=[]), reg)
    assert v.state == "fail" and v.checks["C5"]["pass"] is False and v.checks["C3"]["pass"] is False


def _with_opens(inp, d=None, unverified=(), source=None):
    """把 inp 的成交改成：d_exec＝d（None 不改）、第 i 筆沒有第二來源（unverified）、來源換成 source。"""
    out = []
    for i, f in enumerate(inp["fills"]):
        g = dict(f)
        if i in set(unverified):
            g["official_open"], g["open_source"] = None, None
        else:
            if d is not None:
                g["official_open"] = _open_for(g["side"], g["sim_price"], d)
            if source is not None:
                g["open_source"] = source
        out.append(g)
    return dict(inp, fills=out)


def test_e9_type_etf_c3_not_applicable_c4_required():
    reg = make_reg()
    inp = e9_inputs(reg, "qld_vol", trades=[rt(10.0)] * 3 + [rt(-2.0)])
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C3"]["applies"] is False and v.checks["C4"]["required"] is True and v.state == "pass"
    assert v.exec.n == 8 and v.exec.n_v == 8
    bad = _with_opens(inp, d=0.01)
    assert fw.e9_verdict(bad, reg).state == "fail"
    # 非 ETF 型 C4 只報告
    assert fw.e9_verdict(_with_opens(e9_inputs(reg), d=0.01), reg).state == "pass"


def test_e9_c4_unverified_undetermined_reason_data_supply():
    reg = make_reg()
    inp = e9_inputs(reg, "qld_vol", trades=[rt(10.0)] * 4 + [rt(-2.0)])  # 10 筆整股成交
    v = fw.e9_verdict(_with_opens(inp, unverified=range(6)), reg)
    assert v.exec.n == 10 and v.exec.n_v == 4
    assert v.state == "undetermined" and "資料供應" in v.reason
    # 其他必要條件沒過 → 不過（較嚴）
    inp2 = e9_inputs(reg, "qld_vol", trades=[rt(-2.0)] * 5)
    v2 = fw.e9_verdict(_with_opens(inp2, unverified=range(6)), reg)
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
    inp = relock(inp, nav=inp["nav"].drop(inp["window"].days[10]))  # R 本身就缺那天（M-l：帳本跟著）
    v = fw.e9_verdict(inp, reg)
    assert v.state == "undetermined" and not v.final
    after = [d for d in TW_CAL if d > inp["window"].end]
    inp["asof"] = after[18]  # T_end 後第 19 個交易日（M-h：天數由日曆算，不收呼叫端的數）
    assert not fw.e9_verdict(inp, reg).final
    inp["asof"] = after[19]
    v2 = fw.e9_verdict(inp, reg)
    assert v2.final and "建議移除" in v2.reason and "不是策略本身" in v2.reason and "由你決定" in v2.reason
    with pytest.raises(fw.ForwardError, match="days_since_end"):
        fw.e9_verdict(dict(inp, days_since_end=19), reg)
    inp2 = e9_inputs(reg, c2=fw.C2Result("broken"))
    assert fw.e9_verdict(inp2, reg).state == "undetermined"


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
    v_bad = fw.e9_verdict(e9_inputs(reg, "etf", track="etf_recovery", trades=[], c10_ok=False,
                                    exec=fw.exec_check([], [], 0.001, "d12", False, 0.9, True)), reg)
    assert v_bad.state == "fail"  # 退回後恢復：C10 要過
    inp2 = e9_inputs(reg, "qqq_200ma", track="etf_recovery", trades=[], p10={"R": 9.9, "excess": {"QQQ": 9.9}})
    with pytest.raises(fw.ForwardError, match="T0 前歷史"):  # 實際下單走完整 E9：E10 落後 (b) 要 T0 前歷史
        fw.e9_verdict(inp2, reg)
    hist = nav_series(bdays("2026-05-01", T0), 0.0005)
    inp2 = dict(inp2, nav_history=hist, bench_history={"QQQ": hist})
    v2 = fw.e9_verdict(inp2, reg)
    assert v2.state == "fail" and "C5" in v2.checks and v2.notes


def test_e9_recon_and_c10_c11_report_only_for_new():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, c10_ok=False, c11_unresolved=["x"]), reg)
    assert v.state == "pass" and v.checks["C10"]["required"] is False


def test_e9_c9_e10_trigger_fails():
    """M-h：C9 由 e9_verdict 自己呼叫 e10_check 算：窗內跌幅超過 1.5×|MDD_bt|（分布結果檔的 −30% → −45%）→ C9 不過；
    呼叫端給空清單蓋不掉；給了重算不出來的觸發 → 拒收。"""
    reg = make_reg()
    win = fw.window("breakout", reg, TW_CAL)
    nav = nav_series(win.days, 0.002)
    nav.iloc[60:] = nav.iloc[60:] * 0.5  # 第 60 天跌一半
    v = fw.e9_verdict(e9_inputs(reg, nav=nav), reg)
    assert v.state == "fail" and v.checks["C9"]["pass"] is False and "dd" in v.checks["C9"]["note"]
    with pytest.raises(fw.ForwardError, match="E10"):
        fw.e9_verdict(e9_inputs(reg, nav=nav, e10_triggers=[]), reg)
    with pytest.raises(fw.ForwardError, match="E10"):
        fw.e9_verdict(e9_inputs(reg, e10_triggers=[fw.Trigger("pf12", "2027-03-31", 0.5, 1.0)]), reg)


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
    ok, errs = fw.amendment_ok(old, new)
    assert ok, errs
    loose = copy.deepcopy(new)
    loose["thresholds"]["c5_min_pf"] = 1.05
    assert not fw.amendment_ok(old, loose)[0]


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
    assert not fw.amendment_ok(old, new)[0]


def test_amendment_benchmarks_only_add():
    old = make_reg()
    new = copy.deepcopy(old)
    new["experiments"]["breakout"]["benchmarks"].append("comp")
    new["amendments"].append({"what": "x", "old": 1, "new": 2, "why": "x", "known_market_cutoff": "2027-01-05"})
    assert fw.amendment_ok(old, new)[0]
    swap = copy.deepcopy(new)
    swap["experiments"]["breakout"]["benchmarks"] = ["TAIEX"]
    assert not fw.amendment_ok(old, swap)[0]


def test_amendment_fill_once():
    old = make_reg()
    old["distribution"]["dist_sha"] = None
    old["oc"]["oc_sha"] = None
    old["r_lock"]["ref_ledger_sha"] = None
    first = copy.deepcopy(old)
    for sec, key in fw.FILL_ONCE_PATHS:
        first[sec][key] = "b" * 64
    first["amendments"].append({"what": "fill", "old": None, "new": "b", "why": "4.3", "known_market_cutoff": "x"})
    assert fw.amendment_ok(old, first)[0]
    for sec, key in fw.FILL_ONCE_PATHS:
        second = copy.deepcopy(first)
        second[sec][key] = "c" * 64
        second["amendments"].append({"what": "fill", "old": "b", "new": "c", "why": "x", "known_market_cutoff": "x"})
        assert not fw.amendment_ok(first, second)[0]


def test_amendment_needs_exactly_one_record():
    old = make_reg()
    new = copy.deepcopy(old)
    new["thresholds"]["c3_min_trades"] = 31
    assert not fw.amendment_ok(old, new)[0]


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
         "exec": ok_exec(), "c2": fw.C2Result("same"), "live_streak_need": 60, "registration_sha": SHA,
         "window_months": 6, "pf_window_months": 12, "thresholds": reg["thresholds"]}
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
    assert row3["proposed_status"] == "live" and row3["proposal"] == "promotion_review" and "60 個交易日" in row3["plain"]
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


# ================================================================ A-codereview1：S1、S2、中問題、沒抓到的改壞（每個都對應一個改壞 id）


def _per_fill_opens(inp, ds):
    """第 i 筆成交的 d_exec＝ds[i]（循環用）。"""
    out = []
    for i, f in enumerate(inp["fills"]):
        g = dict(f)
        g["official_open"] = _open_for(g["side"], g["sim_price"], ds[i % len(ds)])
        out.append(g)
    return dict(inp, fills=out)


def _qld(reg, n_win=3, n_loss=1, **over):
    return e9_inputs(reg, "qld_vol", trades=[rt(10.0)] * n_win + [rt(-2.0)] * n_loss, **over)


# ---------------------------------------------------------------- S1：C4 綁登記檔


def test_s1_c4_tol_from_reg_not_from_caller():
    """S1：平均絕對差 0.4%、登記 0.1% → QLD C4 不過；呼叫端拿 tol＝1% 算的 ExecCheck 塞進來 → 拒收。"""
    reg = make_reg()
    inp = _with_opens(_qld(reg), d=0.004)
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C4"]["pass"] is False and v.state == "fail"
    assert v.exec.tol == reg["thresholds"]["c4_tol"] and v.exec.mean_abs_d == pytest.approx(0.004)
    loose = fw.exec_check(inp["fills"], [f["official_open"] for f in inp["fills"]], 0.01, "d12", True, 0.9, True)
    assert loose.state == "pass"
    with pytest.raises(fw.ForwardError, match="ExecCheck"):
        fw.e9_verdict(dict(inp, exec=loose), reg)
    # 和登記檔參數一樣算出來的 → 收（只核對、結果一樣）
    same = fw.exec_check(inp["fills"], [f["official_open"] for f in inp["fills"]], 0.001, "d12", True, 0.9, True)
    assert fw.e9_verdict(dict(inp, exec=same), reg).state == "fail"
    # 登記檔改嚴／改鬆 → 結果跟著登記檔走
    reg2 = make_reg()
    reg2["thresholds"]["c4_tol"] = 0.005
    reg2["distribution"]["dist_sha"] = reg["distribution"]["dist_sha"]
    assert fw.e9_verdict(inp, reg2).checks["C4"]["pass"] is True


def test_s1_is_new_from_track_not_caller():
    """S1／D7：新進 QLD 0 筆整股成交 → C4 不過；呼叫端給 is_new＝False 的 ExecCheck → 拒收。"""
    reg = make_reg()
    inp = e9_inputs(reg, "qld_vol", trades=[])
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C4"]["pass"] is False and v.exec.is_new is True
    fake = fw.exec_check([], [], 0.001, "d12", False, 0.9, True)
    assert fake.state == "pass"
    with pytest.raises(fw.ForwardError):
        fw.e9_verdict(dict(inp, exec=fake), reg)
    # etf 退回後恢復（etf_type true）→ is_new＝False → 0 筆過
    rec = e9_inputs(reg, "etf", trades=[], track="etf_recovery")
    assert fw.e9_verdict(rec, reg).exec.is_new is False
    with pytest.raises(fw.ForwardError):
        fw.e9_verdict(dict(inp, track="whatever"), reg)


def test_s1_rule_from_reg():
    reg = make_reg()
    inp = _per_fill_opens(_qld(reg), [0.01, -0.01])  # 平均 0、分散大：u1 過、d12 不過
    assert fw.e9_verdict(inp, reg).checks["C4"]["pass"] is False
    reg["thresholds"]["c4_rule"] = "u1"
    assert fw.e9_verdict(inp, reg).checks["C4"]["pass"] is True


def test_s1_ci_level_from_reg():
    """平均絕對差 0.15%（> 0.1%），但平均 0、20 筆：90% 區間在 ±0.1% 內 → 過；99.99% 區間太寬 → 不過。"""
    reg = make_reg()
    inp = _per_fill_opens(_qld(reg, n_win=8, n_loss=2), [0.0015, -0.0015])
    v = fw.e9_verdict(inp, reg)
    assert v.exec.n == 20 and v.exec.mean_abs_d > reg["thresholds"]["c4_tol"]
    assert v.checks["C4"]["pass"] is True
    reg["thresholds"]["c4_ci_level"] = 0.9999
    assert fw.e9_verdict(inp, reg).checks["C4"]["pass"] is False


@pytest.mark.parametrize("break_it", ["no_section", "no_exp", "no_official_open", "unverifiable", "no_same_source",
                                      "all_same_source"])
def test_s1_sources_missing_at_most_undetermined(break_it):
    """S1／D8：登記檔指不出（非同源）來源 → QLD C4 未驗 → 最多 undetermined，不會 pass。"""
    reg = make_reg()
    if break_it == "no_section":
        del reg["sources"]
    elif break_it == "no_exp":
        del reg["sources"]["qld_vol"]
    elif break_it == "no_official_open":
        del reg["sources"]["qld_vol"]["official_open"]
    elif break_it == "unverifiable":
        reg["sources"]["qld_vol"]["official_open"] = "unverifiable"
    elif break_it == "no_same_source":
        del reg["sources"]["qld_vol"]["same_source"]
    else:
        reg["sources"]["qld_vol"]["same_source"] = [SRC_OK, SRC_FALLBACK]
    v = fw.e9_verdict(_qld(reg), reg)
    assert v.state == "undetermined" and v.checks["C4"]["pass"] is None and v.exec.source_verifiable is False
    ok = make_reg()
    assert fw.e9_verdict(_qld(ok), ok).state == "pass"  # 對照：來源齊 → 過


def test_s1_open_from_unnamed_or_same_source_is_unverified():
    reg = make_reg()
    for src in (SRC_FALLBACK, "yfinance"):
        v = fw.e9_verdict(_with_opens(_qld(reg), source=src), reg)
        assert v.state == "undetermined" and v.exec.n_v == 0 and "不是登記指名" in v.checks["C4"]["note"]
    # 非 ETF 型（C4 只報告）：備援來源照 2.4 可用
    vb = fw.e9_verdict(_with_opens(e9_inputs(reg), source=SRC_FALLBACK), reg)
    assert vb.exec.n_v == vb.exec.n and vb.state == "pass"
    bad = _qld(reg)
    bad["fills"][0] = dict(bad["fills"][0], open_source=None)
    with pytest.raises(fw.ForwardError, match="open_source"):
        fw.e9_verdict(bad, reg)


def test_s1_breakout_without_sources_c4_unverified_report_only():
    reg = make_reg()
    del reg["sources"]
    v = fw.e9_verdict(e9_inputs(reg), reg)
    assert v.checks["C4"]["pass"] is None and v.checks["C4"]["required"] is False and v.state == "pass"


def test_s1_s2_refuses_precomputed_trades():
    reg = make_reg()
    inp = e9_inputs(reg)
    inp["trades"] = [rt(10.0)] * 40
    with pytest.raises(fw.ForwardError, match="trades"):
        fw.e9_verdict(inp, reg)


# ---------------------------------------------------------------- S2：交易、E10 觸發限在窗內


def test_s2_trades_after_t_end_not_counted_and_recorded():
    """S2：25 筆窗內出場＋7 筆窗內買、T_end 後才賣＋5 筆 T_end 後才買 → C3 只數 25（不過）；窗外成交記下來。"""
    reg = make_reg()
    win = fw.window("breakout", reg, TW_CAL)
    fills, marks = trade_fills(win, [10.0] * 25)
    after = [d for d in TW_CAL if d > win.end]
    for i in range(7):  # 窗內買、窗後賣：窗末未平倉，照 T_end 收盤估值、不算筆數
        fills += [make_fill(win.days[-2], f"X{i}", "buy", 100.0), make_fill(after[3], f"X{i}", "sell", 200.0)]
        marks[f"X{i}"] = {win.end: 90.0}
    for i in range(5):  # 整筆在窗後
        fills += [make_fill(after[1], f"Y{i}", "buy", 100.0), make_fill(after[2], f"Y{i}", "sell", 150.0)]
    inp = e9_inputs(reg, fills=fills, marks=marks, asof=after[10], days_since_end=11)
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C3"]["value"] == 25 and v.checks["C3"]["pass"] is False and v.state == "fail"
    assert v.dropped["fills"]["n"] == 17 and any("T_end" in n for n in v.notes)
    # PF 用 T_end 收盤估值（每筆 −10），不是窗後的賣價（+100）
    assert v.checks["C5"]["value"] == pytest.approx(250.0 / 70.0)


def test_s2_e10_trigger_after_t_end_ignored():
    reg = make_reg()
    win = fw.window("breakout", reg, TW_CAL)
    after = [d for d in TW_CAL if d > win.end]
    late = fw.Trigger("lag_a", after[5], -0.3, -0.15, "0050")
    v = fw.e9_verdict(e9_inputs(reg, e10_triggers=[late]), reg)
    assert v.checks["C9"]["pass"] is True and v.state == "pass" and v.dropped["e10_triggers"]["n"] == 1
    inside = fw.Trigger("lag_a", win.days[-1], -0.3, -0.15, "0050")
    with pytest.raises(fw.ForwardError, match="E10"):  # M-h：重算不出來的窗內觸發 → 拒收（不採用）
        fw.e9_verdict(e9_inputs(reg, e10_triggers=[late, inside]), reg)


def test_s2_c4_only_window_fills():
    reg = make_reg()
    inp = _qld(reg)
    after = [d for d in US_CAL if d > inp["window"].end]
    bad = [make_fill(after[1], "Z", "buy", 100.0, d=0.05), make_fill(after[2], "Z", "sell", 100.0, d=0.05)]
    v = fw.e9_verdict(relock(inp, fills=inp["fills"] + bad), reg)
    assert v.state == "pass" and v.exec.n == 8


def test_la9_round_trips_ignore_fills_after_end():
    """LA9：end 之後的賣出不算平倉（照 end 收盤估值）；end 之後才買的整筆不算。"""
    end = "2027-06-18"
    fills = [{"date": "2027-06-01", "sid": "A", "side": "buy", "shares": 1, "price": 10.0, "fee": 0},
             {"date": "2027-06-25", "sid": "A", "side": "sell", "shares": 1, "price": 20.0, "fee": 0},
             {"date": "2027-06-22", "sid": "B", "side": "buy", "shares": 1, "price": 10.0, "fee": 0},
             {"date": "2027-06-23", "sid": "B", "side": "sell", "shares": 1, "price": 30.0, "fee": 0}]
    out = fw.round_trips(fills, [], {"A": {end: 12.0}}, T0, end, no_cost)
    assert len(out) == 1
    (a,) = out
    assert a.sid == "A" and not a.closed and a.open_at_end and a.exit_date is None and a.pnl == pytest.approx(2.0)


# ---------------------------------------------------------------- 中問題


def test_ma_c10_no_data_fails_recovery():
    """M-a：etf 退回後恢復，C10 沒資料 → 不過（D7），不是無法判定。"""
    reg = make_reg()
    inp = e9_inputs(reg, "etf", track="etf_recovery", trades=[])
    assert fw.e9_verdict(inp, reg).state == "pass"
    no_web = {k: x for k, x in inp.items() if k not in ("web", "c10_ok")}
    v = fw.e9_verdict(no_web, reg)
    assert v.state == "fail" and v.checks["C10"]["pass"] is False and "C10" in v.reason
    # 新進的 C10 只報告：沒資料不影響
    new = {k: x for k, x in e9_inputs(reg).items() if k not in ("web", "c10_ok")}
    assert fw.e9_verdict(new, reg).state == "pass"


def test_mb_odd_lot_only_is_unverified_not_zero_fills():
    """M-b：只有零股成交 → 未驗（不是「沒有成交」）。"""
    f = _fills([0.0, 0.0], odd={0, 1})
    for is_new in (True, False):
        r = fw.exec_check(f, [100.0, None], 0.001, "d12", is_new, 0.9, True)
        assert r.state == "unverified" and r.n == 0 and r.odd_lot == 2 and "零股" in r.reason
    reg = make_reg()
    win = fw.window("etf", reg, TW_CAL)
    odd = [make_fill(win.days[3], "E", "buy", 100.0, odd_lot=True), make_fill(win.days[5], "E", "sell", 100.0,
                                                                              odd_lot=True)]
    v = fw.e9_verdict(e9_inputs(reg, "etf", track="etf_recovery", trades=[], fills=odd), reg)
    assert v.state == "undetermined" and v.checks["C4"]["pass"] is None


def test_mc_live_run_streak_can_extend_past_window_end():
    """M-c：條件 2 的連續天數可以延伸到窗後（修正版 5/1 才上線的情境）；條件 1 照窗內算。"""
    days = bdays("2027-01-04", "2027-12-31")
    w_end = "2027-06-18"
    log = _run_log(days, [True] * len(days))
    fixed = "2027-05-03"
    r_end = fw.live_run_check(log, days[0], w_end, 0.95, 60, [], days, fixed, asof=w_end)
    assert r_end.streak < 60 and not r_end.met
    later = days[days.index(fixed) + 59]
    r = fw.live_run_check(log, days[0], w_end, 0.95, 60, [], days, fixed, asof=later)
    assert r.streak == 60 and r.met and r.eligible_days == len([d for d in days if d <= w_end])
    # QLD：窗後才有美股模擬帳戶 → 條件 1 不適用，只看連續 60 日
    l0 = days[days.index(w_end) + 5]
    q = fw.live_run_check(log, l0, w_end, 0.95, 60, [], days, None, asof=days[days.index(l0) + 59])
    assert q.met and q.eligible_days == 0
    q2 = fw.live_run_check(log, l0, w_end, 0.95, 60, [], days, None, asof=days[days.index(l0) + 58])
    assert not q2.met


def test_md_reconcile_known_causes_whitelist_from_reg():
    days = ["2027-01-04", "2027-01-05", "2027-01-06"]
    web = pd.Series([1.0, 1.02, 1.04], index=days)
    rep = pd.Series([1.0, 1.01, 1.02], index=days)
    reg = make_reg()
    rc = fw.reconcile([], web, [], rep, reg, {"2027-01-05": "capital_change", "2027-01-06": "whatever"})
    assert [x["date"] for x in rc.excluded] == ["2027-01-05"] and rc.unresolved_dates == {"2027-01-06"}
    reg["reconcile"]["known_causes"] = ["dividend_late"]  # 登記只准一種 → 其他的不排除
    rc2 = fw.reconcile([], web, [], rep, reg, {"2027-01-05": "capital_change"})
    assert rc2.excluded == () and "2027-01-05" in rc2.unresolved_dates
    for bad in (["engine_unfixed"], ["dividend_late", "my_excuse"]):
        reg["reconcile"]["known_causes"] = bad
        with pytest.raises(fw.RegistrationError):
            fw.reconcile([], web, [], rep, reg, {})
    del reg["reconcile"]
    with pytest.raises(fw.RegistrationError):
        fw.reconcile([], web, [], rep, reg, {})


def test_me_ledger_sha_ratio_fields_and_half_up():
    """M-e：2.4 的比率欄位可算 sha（1e-8），雜訊不影響、超過 1e-8 的差會改；四捨五入是 HALF_UP。"""
    base_row = {"date": "2027-01-04", "sleeve": "s", "equity": 1000.0, "unit_nav": 1.0123456789, "peak": 1.02,
                "dd": -0.0075, "exposure": 0.3, "bench_nav[0050]": 1.01, "excess_cum[0050]": 0.0023456789}
    a = fw.ledger_sha([base_row], [])
    assert fw.ledger_sha([dict(base_row, unit_nav=1.0123456789 + 1e-12)], []) == a
    assert fw.ledger_sha([dict(base_row, unit_nav=1.0123457789)], []) != a
    assert fw.ledger_sha([dict(base_row, **{"excess_cum[0050]": 0.0023457789})], []) != a
    f = {"fill_date": "2027-01-04", "sid": "A", "side": "buy", "shares": 1, "fee": 0.125}
    assert fw.ledger_sha([], [f]) == fw.ledger_sha([], [dict(f, fee=0.13)])  # 0.125 → 0.13（不是銀行家 0.12）
    assert fw._norm_value("fee", 0.125) == "0.13" and fw._norm_value("fee", -0.001) == "0.00"


def test_mg_amendment_ok_has_no_caller_table():
    import inspect
    assert list(inspect.signature(fw.amendment_ok).parameters) == ["old_reg", "new_reg"]
    old = make_reg()
    new = copy.deepcopy(old)
    new["thresholds"]["lag_pp"] = 0.30
    new["amendments"].append({"what": "x", "old": 1, "new": 2, "why": "x", "known_market_cutoff": "x"})
    with pytest.raises(TypeError):
        fw.amendment_ok(old, new, {"lag_pp": "up"})
    with pytest.raises(TypeError):
        fw.DIRECTION_TABLE["lag_pp"] = "up"  # 唯讀
    assert not fw.amendment_ok(old, new)[0]


# ---------------------------------------------------------------- 只准改嚴（STR1、STR3、STR7、STR8）


SPEC_DIRECTIONS = {"c3_min_trades": "up", "c5_min_pf": "up", "c6_mult": "up", "c4_tol": "down", "dd_mult": "down",
                   "pf_min": "up", "min_trades": "down", "lag_pp": "down", "lag_months": "down", "live_ratio": "up",
                   "live_streak": "up"}


def test_direction_table_is_spec_4_2():
    assert dict(fw.DIRECTION_TABLE) == SPEC_DIRECTIONS


def _amend(**changes):
    old = make_reg()
    new = copy.deepcopy(old)
    for k, v in changes.items():
        new["thresholds"][k] = v
    new["amendments"].append({"what": "x", "old": 1, "new": 2, "why": "x", "known_market_cutoff": "x"})
    return old, new


@pytest.mark.parametrize("key,looser,stricter", [
    ("lag_pp", 0.20, 0.10), ("dd_mult", 2.0, 1.2), ("min_trades", 6, 4), ("c4_tol", 0.002, 0.0005),
    ("lag_months", 7, 5),
    ("c3_min_trades", 29, 31), ("c5_min_pf", 1.05, 1.2), ("c6_mult", 0.4, 0.6), ("pf_min", 0.9, 1.1),
    ("live_ratio", 0.9, 0.97), ("live_streak", 59, 61),
])
def test_amendment_each_direction(key, looser, stricter):
    """STR1／STR3／STR8：每個門檻往鬆的方向改 → 不准；往嚴的方向 → 准。down 的門檻調高一律不准。"""
    old, new = _amend(**{key: looser})
    ok, errs = fw.amendment_ok(old, new)
    assert not ok and any(key in e for e in errs)
    old, new = _amend(**{key: stricter})
    assert fw.amendment_ok(old, new)[0]


def test_amendment_threshold_field_delete_or_add_rejected():
    """STR7：門檻欄位刪掉（等於沒有門檻）或新增 → 不准。"""
    old = make_reg()
    for mutate in ("del", "add"):
        new = copy.deepcopy(old)
        if mutate == "del":
            del new["thresholds"]["min_trades"]
        else:
            new["thresholds"]["new_gate"] = 1
        new["amendments"].append({"what": "x", "old": 1, "new": 2, "why": "x", "known_market_cutoff": "x"})
        ok, errs = fw.amendment_ok(old, new)
        assert not ok and any("增減" in e for e in errs)


# ---------------------------------------------------------------- 拒收 T0 後資料（LA1～LA3）


def test_la1_fresh_start_rejects_exit_after_cutoff():
    cal = bdays("2026-01-01", "2027-03-31")
    st = fw.window_starts(cal, "2026-01-01", 21, 63, T0)

    def run(s, e):
        days = [d for d in cal if s <= d <= e]
        return {"nav": nav_series(days, 0.001), "bench": {"0050": nav_series(days, 0.0005)},
                "closed": [{"r": 0.1, "w": 0.06, "exit": "2026-12-21"}], "open": []}
    with pytest.raises(fw.LookAheadError):
        fw.fresh_start_windows(run, st[:1], 63, T0, cal)

    def run_none(s, e):
        out = run(s, e)
        out["closed"] = [{"r": 0.1, "w": 0.06, "exit": None}]
        return out
    with pytest.raises(fw.ForwardError):
        fw.fresh_start_windows(run_none, st[:1], 63, T0, cal)


def test_la2_fresh_start_rejects_bench_after_cutoff():
    cal = bdays("2026-01-01", "2027-03-31")
    st = fw.window_starts(cal, "2026-01-01", 21, 63, T0)

    def run(s, e):
        days = [d for d in cal if s <= d <= e]
        return {"nav": nav_series(days, 0.001), "bench": {"0050": nav_series(days + ["2026-12-21"], 0.0005)},
                "closed": [{"r": 0.1, "w": 0.06, "exit": days[5]}], "open": []}
    with pytest.raises(fw.LookAheadError):
        fw.fresh_start_windows(run, st[:1], 63, T0, cal)


def test_la3_u1_style_rejects_bench_after_cutoff():
    cal = bdays("2025-01-01", "2026-12-18")
    with pytest.raises(fw.LookAheadError):
        fw.u1_style_windows(nav_series(cal, 0.0005), fw.month_ends(cal), 6, T0,
                            {"0050": nav_series(cal + ["2026-12-21"], 0.0002)})


def test_l4_oc_missing_dates_error():
    reg = make_reg()
    with pytest.raises(fw.ForwardError):
        fw.oc_trade_level([{"r": 0.1, "w": 0.06}], _pool_open(5), _oc_windows(), reg, 1, 10, T0)
    with pytest.raises(fw.ForwardError):
        fw.oc_trade_level(_pool(20), [{"r": 0.0, "w": 0.06}], _oc_windows(), reg, 1, 10, T0)
    wins = _oc_windows()
    del wins[0]["end"]
    with pytest.raises(fw.ForwardError):
        fw.oc_trade_level(_pool(20), _pool_open(5), wins, reg, 1, 10, T0)
    with pytest.raises(fw.LookAheadError):
        fw.oc_trade_level(_pool(20), [{"r": 0.0, "w": 0.06, "mark_date": "2026-12-21"}], _oc_windows(), reg, 1, 10,
                          T0)


# ---------------------------------------------------------------- ledger_sha、登記 sha、凍結、較嚴


def test_sha1_fills_enter_ledger_sha():
    rows = [{"date": "2027-01-04", "sleeve": "s", "equity": 1000.0}]
    f = [{"fill_date": "2027-01-04", "sid": "2330", "side": "buy", "shares": 1000, "sim_price": 500.0, "fee": 71.25}]
    base = fw.ledger_sha(rows, f)
    assert fw.ledger_sha(rows, []) != base
    assert fw.ledger_sha(rows, [dict(f[0], shares=2000)]) != base
    assert fw.ledger_sha(rows, [dict(f[0], sid="2317")]) != base


def test_sha4_price_rounded_to_1e_4_not_cents():
    f = {"fill_date": "2027-01-04", "sid": "2330", "side": "buy", "shares": 1000, "sim_price": 500.0, "fee": 71.25}
    base = fw.ledger_sha([], [f])
    assert fw.ledger_sha([], [dict(f, sim_price=500.003)]) != base
    assert fw.ledger_sha([], [dict(f, sim_price=500.00004)]) == base


def test_reg1_registration_sha_full_compare():
    import hashlib
    reg_bytes = b'{"x": 1}'
    sha = hashlib.sha256(reg_bytes).hexdigest()
    forged = sha[:16] + ("0" if sha[16] != "0" else "1") + sha[17:]
    assert fw.reg_sha_ok(reg_bytes, sha)
    assert not fw.reg_sha_ok(reg_bytes, forged)
    forged_tail = sha[:-1] + ("0" if sha[-1] != "0" else "1")
    assert not fw.reg_sha_ok(reg_bytes, forged_tail)


@pytest.mark.parametrize("path", [("distribution", "dist_sha"), ("oc", "oc_sha"), ("r_lock", "ref_ledger_sha")])
def test_reg2_require_frozen_each_sha(path):
    reg = make_reg()
    reg[path[0]][path[1]] = None
    with pytest.raises(fw.RegistrationError):
        fw.require_frozen(reg)
    with pytest.raises(fw.RegistrationError):
        fw.e9_verdict(e9_inputs(make_reg()), reg)
    del reg[path[0]][path[1]]
    with pytest.raises(fw.RegistrationError):
        fw.require_frozen(reg)


def test_c2b_undetermined_is_less_strict_than_fail():
    assert fw.stricter("undetermined", "fail") == "fail"
    assert fw.stricter("fail", "undetermined") == "fail"
    a = fw.Verdict("undetermined", {}, ("u",), True)
    b = fw.Verdict("fail", {}, ("f",), True)
    assert fw.stricter(a, b) is b and fw.stricter(b, a) is b
    assert fw.resolve_r_fix(a, b, False, True).state == "fail"


def test_rf2_commit_at_first_use_is_not_earlier():
    t = f"2027-03-01T10:00:00{TZ}"
    assert fw.r_fix_ok(False, True, t, t, None, T0) is False
    assert fw.r_fix_ok(False, True, f"2027-03-01T09:59:59{TZ}", t, None, T0) is True


def test_live4_run_at_equal_deadline_not_live():
    days = bdays("2027-01-04", "2027-12-31")[:61]
    log = [{"date": d, "run_at": f"{d}T23:00:00+08:00", "deadline": f"{d}T23:00:00+08:00", "backfilled": False}
           for d in days]
    r = fw.live_run_check(log, days[0], days[-1], 0.95, 60, [], days, None, asof=days[-1])
    assert r.live_days == 0 and r.streak == 0 and not r.met


# ---------------------------------------------------------------- C4、交易、作業特性


def test_ex1_d12_interval_must_be_fully_inside():
    """EX1：平均絕對差 > 0.1%、區間下端在 ±0.1% 內、上端在外 → d12 不過。"""
    ds = [0.0035, -0.0015] * 10
    r = fw.exec_check(_fills(ds), [100.0] * len(ds), 0.001, "d12", True, 0.9, True)
    assert r.mean_abs_d > 0.001 and -0.001 <= r.ci[0] <= 0.001 and r.ci[1] > 0.001
    assert r.state == "fail"


def test_rt1_buy_on_ex_date_gets_no_dividend():
    fills = [{"date": "2027-01-20", "sid": "A", "side": "buy", "shares": 1, "price": 10.0, "fee": 0},
             {"date": "2027-02-01", "sid": "A", "side": "sell", "shares": 1, "price": 10.0, "fee": 0}]
    (t,) = fw.round_trips(fills, [{"date": "2027-01-20", "sid": "A", "amount": 1.0}], {}, T0, "2027-06-18", no_cost)
    assert t.pnl == pytest.approx(0.0)
    (t2,) = fw.round_trips(fills, [{"date": "2027-01-21", "sid": "A", "amount": 1.0}], {}, T0, "2027-06-18", no_cost)
    assert t2.pnl == pytest.approx(1.0)


def test_oc1_each_target_reseeds():
    """OC1：每個 p 重設同一種子 → 同一個 p 的結果和它在清單裡的位置無關。"""
    reg_a, reg_b = make_reg(), make_reg()
    reg_b["oc"]["pf_targets"] = ["backtest"]
    pool, po, wins = _pool(), _pool_open(), _oc_windows()
    a = fw.oc_trade_level(pool, po, wins, reg_a, 7, 300, T0)
    b = fw.oc_trade_level(pool, po, wins, reg_b, 7, 300, T0)
    ra = a[a.p == "backtest"].drop(columns="p").reset_index(drop=True)
    pd.testing.assert_frame_equal(ra, b.drop(columns="p").reset_index(drop=True))


def test_oc2_h0_subtracts_edge():
    """OC2：H0 每筆扣 c0 → 獲利全變虧損時 H0 通過率 0，H1 仍 1。"""
    reg = make_reg()
    cal = bdays("2019-01-01", "2020-12-31")
    wins = []
    for j in range(4):
        days = cal[j * 21: j * 21 + 127]
        tr = [{"pnl": 0.01, "amount": 0.06, "exit": days[10 + 3 * k]} for k in range(32)]
        wins.append(_window_obj(days, 0.001, tr, cal=cal))
    out = fw.oc_window_level(wins, reg, "breakout", 0.5, 11, 50, {"R": -0.9, "excess": {"0050": -0.9}}, -0.3, T0)
    assert out["h1"]["pass_rate"] == 1.0 and out["h0"]["pass_rate"] == 0.0
    assert out["h0"]["checks"]["C5"] == 0.0


# ---------------------------------------------------------------- PF、跌幅、落後的邊界（PF2、PF5、DD4、LAG4）


def test_pf2_c5_exactly_threshold_passes():
    reg = make_reg()
    inp = e9_inputs(reg, "qld_vol", trades=[rt(11.0), rt(-10.0)])
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C5"]["value"] == 1.1 and v.checks["C5"]["pass"] is True


def test_pf5_rolling_pf_exactly_pf_min_not_triggered():
    fills = []
    for k, (b, sl) in enumerate([(10, 12), (10, 9), (10, 9), (10, 10), (10, 10)]):
        fills += [{"date": f"2027-0{k + 1}-04", "sid": f"S{k}", "side": "buy", "shares": 1, "price": float(b), "fee": 0},
                  {"date": f"2027-0{k + 1}-20", "sid": f"S{k}", "side": "sell", "shares": 1, "price": float(sl),
                   "fee": 0}]
    pc = fw.rolling_pf(fills, [], {}, "2027-06-30", T0, 12, 5, 1.0, MES_TW, no_cost)
    assert pc.judged and pc.pf == 1.0 and not pc.triggered


def test_dd4_peak_only_from_t0():
    """DD4：跌幅的高點從 T0 起算，T0 前的歷史高點不算。"""
    reg = make_reg()
    hist = bdays("2026-11-02", "2026-12-17")
    days = [d for d in TW_CAL if d >= T0]
    nav = pd.Series([2.0] * len(hist) + [1.0] * 5 + [0.9] * (len(days) - 5), index=hist + days)
    inp = _e10_inputs(reg, nav=nav, mdd_bt=-0.3)
    inp["month_ends"] = fw.month_ends(hist + TW_CAL)
    r = fw.e10_check(inp, reg, "2027-01-29")
    assert not any(t.kind == "dd" for t in r.triggers) and r.checks["dd"]["value"] == pytest.approx(-0.1)


def test_lag4_roll_exactly_minus_pp_not_triggered():
    s, b, mes = _lag_navs([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -0.25])
    lc = fw.lag_checks(s, b, mes, T0, 0.25, 6, 6, "2027-06-30", T0)
    assert lc.rows[-1]["excess_roll"] == -0.25 and lc.b_first is None
    s, b, mes = _lag_navs([0.0] * 6 + [-0.25 - 2 ** -20])
    assert fw.lag_checks(s, b, mes, T0, 0.25, 6, 6, "2027-06-30", T0).b_first == "2027-06-30"


def test_half2_bench_zero_branch_is_equivalent():
    """HALF2（等價改壞）：基準＝0 時兩個分支都是 CAGR_s ≥ 0，結果一樣；這裡只釘住行為。"""
    assert fw.half_rule(0.0, 0.0, "u1_ratio", 0.5) is True
    assert fw.half_rule(-1e-9, 0.0, "u1_ratio", 0.5) is False


# ---------------------------------------------------------------- E9 各條（E9a～d、i、n）


def test_e9a_c3_exactly_30_passes():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, trades=[rt(10.0)] * 30), reg)
    assert v.checks["C3"]["value"] == 30 and v.checks["C3"]["pass"] is True and v.state == "pass"


def test_e9b_c3_does_not_count_open_at_end():
    reg = make_reg()
    v = fw.e9_verdict(e9_inputs(reg, trades=[rt(10.0)] * 29 + [rt(10.0, closed=False)]), reg)
    assert v.checks["C3"]["value"] == 29 and v.checks["C3"]["pass"] is False and v.state == "fail"


def test_e9c_c7_exactly_p10_passes():
    reg = make_reg()
    inp = e9_inputs(reg)
    nav = inp["nav"]
    r = float(nav[inp["window"].end] / nav[inp["window"].start] - 1)
    v = fw.e9_verdict(e9_inputs(reg, p10={"R": r, "excess": {"0050": -0.2}}), reg)
    assert v.checks["C7"]["value"] == r and v.checks["C7"]["pass"] is True


def test_e9d_c8_every_benchmark():
    """E9d：core_satellite 對 0050 過、對 comp 不過 → 不過（C8 每個基準都要過）。"""
    reg = make_reg()
    good_b = fw.Verdict("pass", {}, (), True)
    inp = e9_inputs(reg, "core_satellite", linked=good_b, p10={"R": -0.1, "excess": {"0050": -0.2, "comp": 0.9}})
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C8:0050"]["pass"] is True and v.checks["C8:comp"]["pass"] is False
    assert v.state == "fail" and "C8:comp" in v.reason and fw.CS_REASON not in v.reason


def test_e9i_linked_undetermined_caps_core_satellite():
    reg = make_reg()
    for st in ("undetermined", "pending"):
        v = fw.e9_verdict(e9_inputs(reg, "core_satellite", linked=fw.Verdict(st, {}, (), False)), reg)
        assert v.state == "undetermined" and "連動的 breakout 無法判定" in v.reason
    # core_satellite 自己的不過仍優先
    v = fw.e9_verdict(e9_inputs(reg, "core_satellite", linked=fw.Verdict("undetermined", {}, (), False),
                                c2=fw.C2Result("same"), trades=[rt(10.0)] * 3), reg)
    assert v.state == "fail"


def test_e9n_d11_reason_only_when_only_0050_fails():
    reg = make_reg()
    good_b = fw.Verdict("pass", {}, (), True)
    win = fw.window("core_satellite", reg, TW_CAL)
    bench = {"0050": nav_series(win.days, 0.004), "comp": nav_series(win.days, 0.004)}
    # 兩個基準都沒過 → 不寫「只輸 0050」的原因句
    v = fw.e9_verdict(e9_inputs(reg, "core_satellite", linked=good_b, bench_nav=bench,
                                p10={"R": -0.1, "excess": {"0050": 0.0, "comp": 0.0}}), reg)
    assert v.state == "fail" and fw.CS_REASON not in v.reason
    # 只輸 0050，但 C5 也沒過 → 不寫
    bench2 = {"0050": nav_series(win.days, 0.004), "comp": nav_series(win.days, 0.0005)}
    v2 = fw.e9_verdict(e9_inputs(reg, "core_satellite", linked=good_b, bench_nav=bench2,
                                 trades=[rt(1.0)] * 30 + [rt(-10.0)] * 3,
                                 p10={"R": -0.1, "excess": {"0050": 0.0, "comp": -0.2}}), reg)
    assert v2.state == "fail" and "C5" in v2.reason and fw.CS_REASON not in v2.reason


# ---------------------------------------------------------------- 輸出（PROP1、L1～L3）


def test_prop1_no_proposal_until_final():
    reg = make_reg()
    vu = fw.Verdict("undetermined", {}, ("等資料",), False)
    row = fw.status_row(vu, _e10_ok(), _meta(reg, asof="2027-06-25"))
    assert row["proposed_status"] is None and row["proposal"] is None and not row["needs_user"]
    vf = fw.Verdict("undetermined", {}, ("無法判定",), True)
    row2 = fw.status_row(vf, _e10_ok(), _meta(reg, asof="2027-07-20"))
    assert row2["proposed_status"] == "removed" and row2["proposal"] == "e9_remove"


def test_l1_proposed_status_values_are_status_py():
    from twswing import status as st
    assert set(fw.STATUS_VALUES) == set(st.STATUS_NAMES)
    reg = make_reg()
    trig = fw.E10Result((fw.Trigger("pf12", "2027-03-31", 0.6, 1.0),), _e10_ok().checks)
    vals = set()
    for e9, e10, kw in [
        (None, trig, {}), (None, trig, {"exp": "etf"}),
        (fw.Verdict("pass", {}, (), True), _e10_ok(), {}),
        (fw.Verdict("pass", {}, (), True), _e10_ok(), {"exp": "etf", "recovery": True}),
        (fw.Verdict("fail", {}, (), True), _e10_ok(), {}),
    ]:
        exp = kw.pop("exp", "breakout")
        row = fw.status_row(e9, e10, _meta(reg, exp, status="live" if exp == "etf" else "paper", **kw))
        vals.add(row["proposed_status"])
    assert vals <= set(fw.STATUS_VALUES) and vals == {"removed", "paper", "live"}


def test_l2_plain_text_months_from_reg():
    reg = make_reg()
    v = fw.Verdict("fail", {"C3": {"required": True, "pass": False}}, ("沒過：C3",), True)
    row = fw.status_row(v, _e10_ok(), _meta(reg, window_months=12))
    assert "新的 12 個月資料" in row["plain"]
    trig = fw.E10Result((fw.Trigger("pf12", "2027-03-31", 0.6, 1.0),), _e10_ok().checks)
    row2 = fw.status_row(None, trig, _meta(reg, pf_window_months=9))
    assert "最近 9 個月" in row2["plain"]


def test_l3_events_carry_thresholds():
    reg = make_reg()
    trig = fw.E10Result((fw.Trigger("dd", "2026-12-22", -0.5, -0.45),), _e10_ok().checks)
    ev = fw.new_events([], fw.status_row(None, trig, _meta(reg)), "2027-01-05")
    assert ev[0]["thresholds"] == reg["thresholds"]


def test_l5_c6_mult_up_only_under_u1_ratio():
    old, new = _amend(c6_mult=0.6)
    assert fw.amendment_ok(old, new)[0]
    old["thresholds"]["c6_rule"] = new["thresholds"]["c6_rule"] = "literal"
    assert not fw.amendment_ok(old, new)[0]
    # literal 下基準為負：倍數調高反而更容易過（這就是不准的理由）
    assert fw.half_rule(-0.055, -0.10, "literal", 0.6) and not fw.half_rule(-0.055, -0.10, "literal", 0.5)


# ================================================================ A-codereview2：A2、A4、A10、S3、M-h、白話


def test_a2_fill_on_t_end_counts():
    """改壞 A2：T_end 當天的成交（< 取代 <=）不能被丟：最後一筆在 T_end 賣 → 已平倉 30 筆、C3 過。"""
    reg = make_reg()
    win = fw.window("breakout", reg, TW_CAL)
    fills, marks = trade_fills(win, [10.0] * 29)
    fills += [make_fill(win.days[-2], "LAST", "buy", 100.0), make_fill(win.end, "LAST", "sell", 110.0)]
    marks["LAST"] = {d: 100.0 for d in win.days}
    v = fw.e9_verdict(e9_inputs(reg, fills=fills, marks=marks), reg)
    assert v.checks["C3"]["value"] == 30 and v.checks["C3"]["pass"] is True and "fills" not in v.dropped
    assert v.exec.n == 60


def test_a4_exactly_one_odd_fill_only_is_unverified():
    """改壞 A4（odd > 1）：剛好 1 筆零股、0 筆整張 → 也是未驗，不是「沒有成交」。"""
    for is_new in (True, False):
        r = fw.exec_check(_fills([0.0], odd={0}), [None], 0.001, "d12", is_new, 0.9, True)
        assert r.state == "unverified" and r.n == 0 and r.odd_lot == 1


def test_a10_window_of_other_experiment_refused():
    """改壞 A10：拿別的實驗的 window 來判 → 拒收（M-h 另外也用日曆重算 window 核對）。"""
    reg = make_reg()
    other = fw.window("core_satellite", reg, TW_CAL)
    with pytest.raises(fw.ForwardError, match="window 是 core_satellite 的"):
        fw.e9_verdict(e9_inputs(reg, "breakout", window=other), reg)
    short = fw.Window("breakout", "tw", T0, "2027-03-01", None, tuple(d for d in TW_CAL if T0 <= d <= "2027-03-01"))
    with pytest.raises(fw.ForwardError, match="重算的"):
        fw.e9_verdict(dict(e9_inputs(reg), window=short), reg)


def test_s3_lot_split_formats():
    assert fw.lot_split({"shares": 4800, "board_shares": 4000, "odd_shares": 800}) == (4000.0, 800.0)
    assert fw.lot_split({"shares": 5, "odd_lot": True}) == (0.0, 5.0)
    assert fw.lot_split({"shares": 5, "odd_lot": False}) == (5.0, 0.0)
    assert fw.lot_split({"shares": 7}) == (7.0, 0.0)
    for bad in ({"shares": 4800, "odd_lot": 800}, {"board_shares": -1, "odd_shares": 0},
                {"board_shares": 0, "odd_shares": 0}, {"board_shares": True, "odd_shares": 0}):
        with pytest.raises(fw.ForwardError):
            fw.lot_split(bad)


def test_s3_mixed_fills_in_e9_etf_recovery():
    """S3 原情境縮小版：etf 退回後恢復欄，換檔都是整張＋零股混合單 → C4 照整張部分驗、過（修正前全當零股 → 未驗）。"""
    reg = make_reg()
    win = fw.window("etf", reg, TW_CAL)
    fills = []
    for i, (d, side) in enumerate([(win.days[3], "buy"), (win.days[40], "sell"), (win.days[41], "buy")]):
        f = make_fill(d, "00631L" if i != 2 else "0050", side, 100.0, shares=4800)
        f.pop("odd_lot")
        f.update(board_shares=4000, odd_shares=800)
        fills.append(f)
    marks = {"0050": {win.end: 100.0}}
    v = fw.e9_verdict(e9_inputs(reg, "etf", track="etf_recovery", trades=[], fills=fills, marks=marks), reg)
    assert v.checks["C4"]["pass"] is True and v.exec.n == 3 and v.exec.odd_lot == 3 and v.state == "pass"


def test_reconcile_mixed_fill_uses_odd_tolerance():
    reg = make_reg()
    days = ["2027-01-04", "2027-01-05"]
    nav = pd.Series([1.0, 1.0], index=days)
    w = [{"date": days[1], "sid": "0050", "side": "buy", "shares": 4800, "board_shares": 4000, "odd_shares": 800}]
    r = [dict(w[0], shares=4802, odd_shares=802)]
    assert [m["kind"] for m in fw.reconcile(w, nav, r, nav, reg, {}).mismatches] == ["shares"]  # 差 2 股 > 零股 1 股


# ---------------------------------------------------------------- M-h：e9_verdict 自己重算


def test_mh_dist_sha_checked_and_p10_from_file():
    reg = make_reg()
    inp = e9_inputs(reg)
    bad = inp["dist_bytes"].replace(b"-0.1", b"-0.9")
    with pytest.raises(fw.ForwardError, match="dist_sha"):
        fw.e9_verdict(dict(inp, dist_bytes=bad), reg)
    with pytest.raises(fw.ForwardError, match="p10"):  # 呼叫端給的 p10 只核對
        fw.e9_verdict(dict(inp, p10={"R": -9.9, "excess": {"0050": -9.9}}), reg)
    with pytest.raises(fw.ForwardError, match="dist_bytes"):
        fw.e9_verdict({k: v for k, v in inp.items() if k != "dist_bytes"}, reg)
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C7"]["limit"] == -0.10 and v.checks["C8:0050"]["limit"] == -0.20


def test_mh_c2_from_ledgers():
    reg = make_reg()
    for st in ("same", "two_versions", "broken"):
        inp = e9_inputs(reg, c2=fw.C2Result(st))
        v = fw.e9_verdict({k: x for k, x in inp.items() if k != "c2"}, reg)
        assert v.checks["C2"]["value"] == st
    inp = e9_inputs(reg, c2=fw.C2Result("two_versions"))
    with pytest.raises(fw.ForwardError, match="C2"):
        fw.e9_verdict(dict(inp, c2=fw.C2Result("same")), reg)  # 呼叫端說 same、帳本不同 → 拒收
    with pytest.raises(fw.ForwardError, match="ledgers"):
        fw.e9_verdict({k: x for k, x in inp.items() if k != "ledgers"}, reg)
    # locked 那版用的快照不是登記的 → broken
    inp = e9_inputs(reg)
    led = copy.deepcopy(inp["ledgers"])
    led["locked"]["snapshot_sha256"] = "e" * 64
    v = fw.e9_verdict({**{k: x for k, x in inp.items() if k != "c2"}, "ledgers": led}, reg)
    assert v.checks["C2"]["value"] == "broken" and v.state == "undetermined"


def test_mh_days_since_end_from_calendar():
    reg = make_reg()
    inp = e9_inputs(reg, days_since_end=20)
    assert fw.days_after(TW_CAL, inp["window"].end, inp["asof"]) == 20
    with pytest.raises(fw.DataMissing):
        fw.days_after(TW_CAL[:50], "2026-12-20", "2027-06-30")
    with pytest.raises(fw.ForwardError, match="calendar"):
        fw.e9_verdict({k: x for k, x in inp.items() if k != "calendar"}, reg)


def test_mh_c10_recomputed_from_web_and_given_value_only_checked():
    reg = make_reg()
    inp = e9_inputs(reg, "etf", track="etf_recovery", trades=[])
    win = inp["window"]
    fills = [make_fill(win.days[3], "0050", "buy", 100.0)]
    ok = e9_inputs(reg, "etf", track="etf_recovery", trades=[], fills=fills, marks={"0050": {win.end: 100.0}})
    assert fw.e9_verdict(ok, reg).checks["C10"]["pass"] is True
    # 網站那天沒單、但有引擎原因碼 → 也算有對應
    web = {"fills": [], "skipped": [{"date": win.days[3], "sid": "0050", "code": "buy_no_cash"}]}
    v = fw.e9_verdict(dict(ok, web=web, c10_ok=True), reg)
    assert v.checks["C10"]["pass"] is True
    # 網站沒有對應 → C10 不過；呼叫端硬說 True → 拒收
    with pytest.raises(fw.ForwardError, match="c10_ok"):
        fw.e9_verdict(dict(ok, web={"fills": [], "skipped": []}, c10_ok=True), reg)
    v = fw.e9_verdict(dict(ok, web={"fills": [], "skipped": []}, c10_ok=False), reg)
    assert v.checks["C10"]["pass"] is False and v.state == "fail"
    # 沒給網站資料卻給 c10_ok → 拒收（不收單獨一個布林）
    with pytest.raises(fw.ForwardError, match="不收單獨一個 c10_ok"):
        fw.e9_verdict({k: x for k, x in ok.items() if k != "web"}, reg)
    # R 沒成交的單：網站要有原因碼或那天同股有單
    sk = [{"date": win.days[7], "sid": "00631L", "code": "buy_no_cash"}]
    v = fw.e9_verdict(relock({k: x for k, x in ok.items() if k != "c10_ok"}, r_skipped=sk), reg)
    assert v.checks["C10"]["pass"] is False


def test_mh_c11_from_events_and_reg_kinds():
    reg = make_reg()
    win = fw.window("etf", reg, TW_CAL)
    d4 = win.days[4]
    ev = [{"event_id": "e1", "kind": "data_gap", "strategy": "etf", "trigger_date": d4, "detected_on": d4},
          {"event_id": "e2", "kind": "code_change", "strategy": "etf", "trigger_date": d4},  # 不是錯誤
          {"event_id": "e3", "kind": "missing_action_suspect", "strategy": "breakout",
           "trigger_date": d4, "detected_on": d4},  # 別人的
          {"event_id": "e4", "kind": "missing_action_suspect", "strategy": "all",
           "trigger_date": [d for d in TW_CAL if d > win.end][2], "detected_on": d4}]  # 窗外
    assert fw.c11_unresolved_events(ev, reg, "etf", win, cutoff=win.end) == ["e1"]
    fixed = ev + [{"event_id": "e5", "kind": "data_gap", "strategy": "etf", "trigger_date": win.days[9],
                   "detected_on": win.days[9], "supersedes": "e1"}]
    assert fw.c11_unresolved_events(fixed, reg, "etf", win, cutoff=win.end) == ["e5"]
    base = e9_inputs(reg, "etf", track="etf_recovery", trades=[])
    v = fw.e9_verdict({**{k: x for k, x in base.items() if k != "c11_unresolved"}, "events": ev}, reg)
    # S5：未解決的錯誤事件是 R 本身的問題 → C11 無法判定（不是不過），原因寫「不是策略本身」
    assert v.checks["C11"]["pass"] is None and v.state == "undetermined"
    assert any("C11" in r and "不是策略本身" in r for r in v.reasons)
    with pytest.raises(fw.ForwardError, match="c11_unresolved"):  # 呼叫端說沒有、事件檔有 → 拒收
        fw.e9_verdict(dict(base, events=ev, c11_unresolved=[]), reg)
    with pytest.raises(fw.ForwardError, match="c11_unresolved"):  # 沒給事件檔 → 不收單獨的清單
        fw.e9_verdict({k: x for k, x in base.items() if k != "events"}, reg)
    v = fw.e9_verdict({k: x for k, x in base.items() if k not in ("events", "c11_unresolved")}, reg)
    assert v.checks["C11"]["pass"] is False and "沒有事件檔" in v.checks["C11"]["note"]
    bad = make_reg()
    del bad["c11"]
    with pytest.raises(fw.RegistrationError):
        fw.c11_unresolved_events(ev, bad, "etf", win, cutoff=win.end)


# ---------------------------------------------------------------- S5（A-codereview3）：C11 的錯誤種類、已解決


def _etf_row(extra):
    return {"id": "etf", "e10": {"triggers": []}, "e9": {"state": "pending"}, "execution": {},
            "extra_events": extra}


def test_s5_c11_kinds_must_be_exact_and_exclude_reconcile_and_revised():
    """2.2／D10：對帳差異不進 E9；2.3：data_revised 走兩版取較嚴。登記檔列了它們、或少列 → 拒絕。"""
    win = fw.window("etf", make_reg(), TW_CAL)
    for kinds in (["data_gap", "missing_action_suspect", "replay_error", "reconcile_mismatch"],
                  ["data_gap", "missing_action_suspect", "replay_error", "data_revised"],
                  ["data_gap", "missing_action_suspect"],
                  ["data_gap", "missing_action_suspect", "replay_error", "replay_error"]):
        reg = make_reg()
        reg["c11"]["error_kinds"] = kinds
        with pytest.raises(fw.RegistrationError, match="c11.error_kinds"):
            fw.c11_unresolved_events([], reg, "etf", win, cutoff=win.end)
    assert set(fw.C11_ERROR_KINDS) == set(C11_KINDS)


def test_s5_reconcile_mismatch_and_data_revised_do_not_affect_c11():
    """分析師探測 c11_probe 的情境加上對帳差異：都不進 C11，etf 恢復欄 C11 照過。"""
    reg = make_reg()
    base = e9_inputs(reg, "etf", track="etf_recovery", trades=[])
    win = base["window"]
    d = win.days[10]
    ev = fw.new_events([], _etf_row([
        {"kind": "data_revised", "trigger_date": d, "values": {"month": d[:7], "old": "aaa", "new": "bbb"}},
        {"kind": "reconcile_mismatch", "trigger_date": win.days[12],
         "values": {"date": win.days[12], "kind": "daily_return", "gap": 0.003}}]), d)
    assert fw.c11_unresolved_events(ev, reg, "etf", win, cutoff=win.end) == []
    inp = {**{k: x for k, x in base.items() if k != "c11_unresolved"}, "events": ev}
    v = fw.e9_verdict(inp, reg)
    assert v.checks["C11"]["pass"] is True and v.state == "pass"


def test_s5_same_key_correction_is_not_resolution():
    """c11_probe：同鍵更正（values 加「追查是 FinMind 補資料，R 無誤」）只是換成新版，新版仍未解決。"""
    reg = make_reg()
    win = fw.window("etf", reg, TW_CAL)
    d = win.days[10]
    ev1 = fw.new_events([], _etf_row([{"kind": "data_gap", "trigger_date": d, "values": {"date": d}}]), d)
    ev2 = fw.new_events(ev1, _etf_row([{"kind": "data_gap", "trigger_date": d,
                                         "values": {"date": d, "resolved": "追查是 FinMind 補資料，R 無誤"}}]),
                        win.days[20])
    assert ev2 and ev2[0]["supersedes"] == ev1[0]["event_id"]
    assert fw.c11_unresolved_events(ev1 + ev2, reg, "etf", win, cutoff=win.end) == [ev2[0]["event_id"]]


def test_s5_error_resolved_only_by_program_condition():
    """error_resolved 只能由 resolution_event 依條件產生；手動寫、條件不成立、指向不存在的事件 → 拒絕。"""
    reg = make_reg()
    base = e9_inputs(reg, "etf", track="etf_recovery", trades=[])
    win, nav = base["window"], base["nav"]
    d = win.days[10]
    gap = fw.new_events([], _etf_row([{"kind": "data_gap", "trigger_date": d, "values": {"date": d}}]), d)
    gid = gap[0]["event_id"]
    # 手動標：new_events 不收 error_resolved、replay_error
    for k in ("error_resolved", "replay_error"):
        with pytest.raises(fw.ForwardError, match="只能由"):
            fw.new_events(gap, _etf_row([{"kind": k, "trigger_date": d, "values": {"resolves": gid}}]), d)
    # 條件不成立：淨值那天還缺
    with pytest.raises(fw.ForwardError, match="不能標已解決"):
        fw.resolution_event(gap, gid, "nav_filled", {}, reg, d, nav=nav.drop(d))
    with pytest.raises(fw.ForwardError, match="只准"):  # 種類配錯的解決條件
        fw.resolution_event(gap, gid, "confirmed_none", {}, reg, d, nav=nav)
    res = fw.resolution_event(gap, gid, "nav_filled", {}, reg, win.days[11], nav=nav)
    assert res["kind"] == "error_resolved" and res["values"]["resolves"] == gid and res["supersedes"] is None
    assert fw.c11_unresolved_events(gap + [res], reg, "etf", win, nav=nav, cutoff=win.end) == []
    v = fw.e9_verdict({**{k: x for k, x in base.items() if k != "c11_unresolved"}, "events": gap + [res]}, reg)
    assert v.checks["C11"]["pass"] is True and v.state == "pass"
    # 判定時重核：用這次判定的淨值（M-l 綁的那本帳）那天還缺 → 這筆解決事件不成立 → 拒絕
    with pytest.raises(fw.ForwardError, match="重核不成立"):
        fw.c11_unresolved_events(gap + [res], reg, "etf", win, nav=nav.drop(d), cutoff=win.end)
    # 沒給淨值就核不了 → 拒絕（不默默當已解決）
    with pytest.raises(fw.ForwardError, match="重核不成立"):
        fw.c11_unresolved_events(gap + [res], reg, "etf", win, cutoff=win.end)
    forged = dict(res, values=dict(res["values"], resolves="nope"))
    with pytest.raises(fw.ForwardError, match="不是事件檔裡的錯誤事件"):
        fw.c11_unresolved_events(gap + [forged], reg, "etf", win, nav=nav, cutoff=win.end)
    # 解決的是舊版，新版（同鍵更正）照樣要自己解決
    gap2 = fw.new_events(gap, _etf_row([{"kind": "data_gap", "trigger_date": d, "values": {"date": d, "n": 2}}]), d)
    assert fw.c11_unresolved_events(gap + [res] + gap2, reg, "etf", win, nav=nav,
                                    cutoff=win.end) == [gap2[0]["event_id"]]


def test_s5_missing_action_suspect_resolution():
    reg = make_reg()
    win = fw.window("etf", reg, TW_CAL)
    d = win.days[10]
    ev = fw.new_events([], _etf_row([{"kind": "missing_action_suspect", "trigger_date": d,
                                       "values": {"sid": "0050", "gap": -0.031}}]), d)
    eid = ev[0]["event_id"]
    acts = [{"date": d, "sid": "0050", "side": "div", "shares": 1000, "price": 1.0}]
    with pytest.raises(fw.ForwardError, match="除權息沒有"):
        fw.resolution_event(ev, eid, "action_present", {}, reg, d, actions=[dict(acts[0], sid="00631L")])
    r1 = fw.resolution_event(ev, eid, "action_present", {}, reg, d, actions=acts)
    assert fw.c11_unresolved_events(ev + [r1], reg, "etf", win, actions=acts, cutoff=win.end) == []
    # 兩個「不同」的登記來源都確認沒有才算；同一來源兩次、未登記的來源都不算
    resp = {f"{x}.json": f'{{"src": "{x}", "date": "{d}", "rows": []}}'.encode() for x in ("twse", "finmind", "blog")}
    for checks in ([_chk_none("twse", d, resp), _chk_none("twse", d, resp)],
                   [_chk_none("twse", d, resp), _chk_none("blog", d, resp)],
                   [_chk_none("twse", d, resp), dict(_chk_none("finmind", d, resp), result="found")]):
        with pytest.raises(fw.ForwardError, match="2 個不同的登記來源"):
            fw.resolution_event(ev, eid, "confirmed_none", {"checks": checks}, reg, d, responses=resp)
    two = {"checks": [_chk_none("twse", d, resp), _chk_none("finmind", d, resp)]}
    r2 = fw.resolution_event(ev, eid, "confirmed_none", two, reg, d, responses=resp)
    assert fw.c11_unresolved_events(ev + [r2], reg, "etf", win, cutoff=win.end, responses=resp) == []


def _chk_none(src, d, resp, t="T15:00:00+08:00"):
    """M-m：confirmed_none 的一筆查詢：來源、結果 none、查詢時間、存下來的回應檔和它的 sha256。"""
    f = f"{src}.json"
    return {"source": src, "result": "none", "queried_at": d + t, "response_file": f,
            "response_sha256": fw._sha(resp[f])}


def test_s5_reconcile_counts_only_after_traced_to_replay():
    """2.2：對帳差異只有追查出是 R 本身錯（附在鎖定版失敗的測試）才變成 C11 的錯誤事件；
    合格修正（M3 r_fix_ok）才算解決，不合格 → 不算（判定照 M3 兩版取較嚴）。"""
    reg = make_reg()
    win = fw.window("etf", reg, TW_CAL)
    d = win.days[12]
    recon = fw.new_events([], _etf_row([{"kind": "reconcile_mismatch", "trigger_date": d,
                                          "values": {"date": d, "kind": "shares"}}]), d)
    assert fw.c11_unresolved_events(recon, reg, "etf", win, cutoff=win.end) == []
    with pytest.raises(fw.ForwardError, match="鎖定版失敗的測試"):
        fw.replay_error_event(recon[0], "tests/test_x.py::t", True, d)
    with pytest.raises(fw.ForwardError, match="reconcile_mismatch"):
        fw.replay_error_event(dict(recon[0], kind="data_gap"), "tests/test_x.py::t", False, d)
    rerr = fw.replay_error_event(recon[0], "tests/test_x.py::t", False, d)
    evs = recon + [rerr]
    assert fw.c11_unresolved_events(evs, reg, "etf", win, cutoff=win.end) == [rerr["event_id"]]
    good = {"test_result_old": False, "test_result_new": True, "commit_time": "2027-02-01T10:00:00+08:00",
            "first_use_time": None, "test_data_through": None}
    fd = "2027-02-01"  # 修正 commit 當天才能記解決（commit 不能晚於解決日）
    with pytest.raises(fw.ForwardError, match="不合格"):
        fw.resolution_event(evs, rerr["event_id"], "r_fixed", dict(good, test_data_through="2027-01-05"), reg, fd)
    with pytest.raises(fw.ForwardError, match="不完整"):
        fw.resolution_event(evs, rerr["event_id"], "r_fixed", {"test_result_old": False}, reg, fd)
    with pytest.raises(fw.ForwardError, match="晚於解決日"):
        fw.resolution_event(evs, rerr["event_id"], "r_fixed", good, reg, d)
    res = fw.resolution_event(evs, rerr["event_id"], "r_fixed", good, reg, fd)
    assert fw.c11_unresolved_events(evs + [res], reg, "etf", win, cutoff=win.end) == []


# ---------------------------------------------------------------- S6（A-codereview4）：C11 的時間上限


def _s6_case(reg):
    """分析師探測 P1：etf 恢復欄，窗內一筆 missing_action_suspect（窗內第 10 天偵測）。"""
    base = e9_inputs(reg, "etf", track="etf_recovery", trades=[])
    win = base["window"]
    d = win.days[10]
    mas = fw.new_events([], _etf_row([{"kind": "missing_action_suspect", "trigger_date": d,
                                        "values": {"sid": "0050", "gap": -0.03}}]), d)
    after = [x for x in TW_CAL if x > win.end]
    resp = {f"{x}.json": f'{{"src": "{x}", "rows": []}}'.encode() for x in ("twse", "finmind")}
    return win, d, mas, after, resp


def _s6_verdict(reg, events, resp, n):
    b = e9_inputs(reg, "etf", track="etf_recovery", trades=[], days_since_end=n)
    inp = {**{k: x for k, x in b.items() if k != "c11_unresolved"}, "events": events, "c11_responses": resp}
    return fw.e9_verdict(inp, reg)


def _s6_resolve(mas, reg, resp, when):
    two = {"checks": [_chk_none("twse", when, resp), _chk_none("finmind", when, resp)]}
    return fw.resolution_event(mas, mas[0]["event_id"], "confirmed_none", two, reg, when, responses=resp)


def test_s6_resolution_after_asof_not_used():
    """P1：asof＝T_end＋20（＝F）重判，T_end 後第 41 個交易日才產生的解決事件不算（不偷看未來）；asof＝T_end 也一樣。"""
    reg = make_reg()
    win, d, mas, after, resp = _s6_case(reg)
    res = _s6_resolve(mas, reg, resp, after[40])
    for n, final in ((0, False), (5, False), (20, True)):
        v = _s6_verdict(reg, mas + [res], resp, n)
        assert v.state == "undetermined" and v.final is final and v.checks["C11"]["pass"] is None, n
    # cutoff＝min(asof, F)
    assert fw.c11_cutoff(TW_CAL, win.end, after[4], 20) == (after[4], after[19])
    assert fw.c11_cutoff(TW_CAL, win.end, after[44], 20) == (after[19], after[19])
    # 解決日早於錯誤偵測日 → 拒絕
    with pytest.raises(fw.ForwardError, match="S6"):
        fw.resolution_event(mas, mas[0]["event_id"], "action_present", {}, reg, win.days[9],
                            actions=[{"date": d, "sid": "0050"}])


def test_s6_judgement_refuses_resolution_before_detection():
    """L-j（A-codereview5 A4）：解決事件直接寫進事件檔、解決日早於錯誤的偵測日 → 判定時也要拒絕，不只產生那一步。"""
    reg = make_reg()
    win, d, mas, after, resp = _s6_case(reg)
    ok = _s6_resolve(mas, reg, resp, after[10])
    i = win.days.index(mas[0]["detected_on"])
    with pytest.raises(fw.ForwardError, match="早於錯誤的偵測日"):
        _s6_verdict(reg, mas + [dict(ok, detected_on=win.days[i - 1])], resp, 45)


def test_s6_resolution_after_f_stays_final_undetermined():
    """3.3：T_end 後第 20 個交易日（F）仍未解決 → 最終無法判定、建議移除；之後才解決，asof＝T_end＋45 也不翻成 pass，
    只在 notes／dropped 列出提醒。F 以前解決的照算（對照組 → pass）。"""
    reg = make_reg()
    win, d, mas, after, resp = _s6_case(reg)
    late = _s6_resolve(mas, reg, resp, after[40])
    v = _s6_verdict(reg, mas + [late], resp, 45)
    assert v.state == "undetermined" and v.final and v.checks["C11"]["pass"] is None
    assert fw._proposed("paper", v, fw.E10Result((), {}), True) == ("removed", "e9_remove")
    assert v.dropped["c11_events"]["n"] == 1 and v.dropped["c11_events"]["ids"] == [late["event_id"]]
    assert any("S6" in x and after[19] in x for x in v.notes)
    # 判定事件不因為之後補的解決事件改版（e9_verdict 事件只記 state、reason）
    v20 = _s6_verdict(reg, mas, resp, 20)
    assert (v.state, v.reason) == (v20.state, v20.reason)
    # 對照：F 當天（含）以前解決 → pass、final
    for when in (after[10], after[19]):
        ok = _s6_resolve(mas, reg, resp, when)
        v = _s6_verdict(reg, mas + [ok], resp, 45)
        assert v.state == "pass" and v.final and "c11_events" not in v.dropped, when


def test_s6_error_detected_after_asof_or_f_not_used():
    """asof 之後才偵測到的錯誤事件不算；F 之後才偵測到的錯誤不改已定案的 pass，只列提醒；
    F 之後的同鍵更正也不改 F 那天的狀態。"""
    reg = make_reg()
    win, d, mas, after, resp = _s6_case(reg)
    later = fw.new_events([], _etf_row([{"kind": "data_gap", "trigger_date": win.days[30],
                                          "values": {"date": win.days[30]}}]), after[5])
    assert _s6_verdict(reg, later, resp, 0).state == "pass"  # asof＝T_end，after[5] 才偵測到
    v = _s6_verdict(reg, later, resp, 5)  # asof＝after[4]：還沒偵測到
    assert v.state == "pass"
    v = _s6_verdict(reg, later, resp, 6)  # asof＝after[5]：偵測到了、還沒到 F → 等
    assert v.state == "undetermined" and not v.final
    after_f = fw.new_events([], _etf_row([{"kind": "data_gap", "trigger_date": win.days[30],
                                            "values": {"date": win.days[30]}}]), after[30])
    v = _s6_verdict(reg, after_f, resp, 45)
    assert v.state == "pass" and v.final and v.dropped["c11_events"]["n"] == 1
    # F 之後的同鍵更正（supersedes）不讓 F 那天就有的錯誤消失
    fix = fw.new_events(mas, _etf_row([{"kind": "missing_action_suspect", "trigger_date": d,
                                         "values": {"sid": "0050", "gap": -0.02}}]), after[30])
    assert fix[0]["supersedes"] == mas[0]["event_id"]
    cut = fw.c11_cutoff(TW_CAL, win.end, after[44], 20)[0]
    assert fw.c11_unresolved_events(mas + fix, reg, "etf", win, cutoff=cut) == [mas[0]["event_id"]]
    # 事件沒有 detected_on → 拒絕（判不了判定當天知不知道）
    with pytest.raises(fw.ForwardError, match="detected_on"):
        fw.c11_unresolved_events([{k: x for k, x in mas[0].items() if k != "detected_on"}], reg, "etf", win,
                                 cutoff=win.end)


# ---------------------------------------------------------------- M-m、M-n（A-codereview4）


def test_mm_confirmed_none_needs_query_time_and_response_sha():
    reg = make_reg()
    win, d, mas, after, resp = _s6_case(reg)
    eid = mas[0]["event_id"]
    when = win.days[15]
    good = [_chk_none("twse", when, resp), _chk_none("finmind", when, resp)]

    def bad(i, **kw):
        c = [dict(x) for x in good]
        c[i].update(kw)
        return {"checks": c}

    # 分析師 P2：只有兩行文字（沒有查詢時間、回應檔）→ 不成立
    two_text = {"checks": [{"source": "twse", "result": "none"}, {"source": "finmind", "result": "none"}]}
    with pytest.raises(fw.ForwardError, match="queried_at"):
        fw.resolution_event(mas, eid, "confirmed_none", two_text, reg, when, responses=resp)
    for ev, msg in ((bad(0, queried_at=win.days[9] + "T23:00:00+08:00"), "查詢時間"),  # 偵測日以前查的
                    (bad(1, queried_at=win.days[16] + "T09:00:00+08:00"), "查詢時間"),  # 解決日以後
                    (bad(0, queried_at=when + "T15:00:00"), "時區"),
                    (bad(0, response_sha256="0" * 64), "對不上"),
                    (bad(1, response_file="nope.json"), "回應檔"),
                    (bad(1, response_file="twse.json", response_sha256=fw._sha(resp["twse.json"])), "同一份")):
        with pytest.raises(fw.ForwardError, match=msg):
            fw.resolution_event(mas, eid, "confirmed_none", ev, reg, when, responses=resp)
    with pytest.raises(fw.ForwardError, match="回應檔"):  # 沒給回應檔
        fw.resolution_event(mas, eid, "confirmed_none", {"checks": good}, reg, when)
    res = fw.resolution_event(mas, eid, "confirmed_none", {"checks": good}, reg, when, responses=resp)
    assert fw.c11_unresolved_events(mas + [res], reg, "etf", win, cutoff=win.end, responses=resp) == []
    # 判定時重算：回應檔換掉、或沒給 → 重核不成立 → 拒絕
    for r2 in (dict(resp, **{"twse.json": b"{}"}), None):
        with pytest.raises(fw.ForwardError, match="重核不成立"):
            fw.c11_unresolved_events(mas + [res], reg, "etf", win, cutoff=win.end, responses=r2)
    # P2：手寫 error_resolved（純文字證據）直接放進事件檔 → 判定拒絕
    hand = dict(res, values=dict(res["values"], evidence=two_text))
    with pytest.raises(fw.ForwardError, match="重核不成立"):
        fw.c11_unresolved_events(mas + [hand], reg, "etf", win, cutoff=win.end, responses=resp)
    v = _s6_verdict(reg, mas + [res], resp, 0)
    assert v.state == "pass"


def test_mn_first_use_time_from_event_file():
    """M-n：第一次用到那段帳本的判定時間由事件檔算（該策略最早的 e9_verdict／two_version_verdict），給的只核對。
    分析師 P4：給 None 但事件檔已有 e9_verdict → 不成立。"""
    reg = make_reg()
    win = fw.window("etf", reg, TW_CAL)
    d = win.days[12]
    after = [x for x in TW_CAL if x > win.end]
    recon = fw.new_events([], _etf_row([{"kind": "reconcile_mismatch", "trigger_date": d, "values": {"date": d}}]), d)
    rerr = fw.replay_error_event(recon[0], "tests/x.py::t", False, d)
    used = after[5]
    e9ev = {"event_id": "v1", "kind": "e9_verdict", "strategy": "etf", "trigger_date": win.end, "detected_on": used,
            "values": {"state": "undetermined"}}
    other = dict(e9ev, event_id="v0", strategy="breakout", detected_on=win.days[20])  # 別的策略的判定不算
    evs = recon + [rerr, other, e9ev]
    assert fw.first_use_date(evs, "etf") == used and fw.first_use_date(evs, "all") == win.days[20]
    tv = dict(e9ev, event_id="v2", kind="two_version_verdict", detected_on=after[2])
    assert fw.first_use_date(evs + [tv], "etf") == after[2]

    def fix(commit, **kw):
        return dict({"test_result_old": False, "test_result_new": True, "commit_time": commit + "T10:00:00+08:00",
                     "test_data_through": None}, **kw)

    late = after[30]
    with pytest.raises(fw.ForwardError, match="M-n"):  # P4
        fw.resolution_event(evs, rerr["event_id"], "r_fixed", fix(after[30], first_use_time=None), reg, late)
    with pytest.raises(fw.ForwardError, match="M-n"):  # 給的日期和事件檔不同
        fw.resolution_event(evs, rerr["event_id"], "r_fixed", fix(after[1], first_use_time=after[9] + "T09:00:00+08:00"),
                            reg, late)
    with pytest.raises(fw.ForwardError, match="不合格"):  # 修正晚於第一次判定
        fw.resolution_event(evs, rerr["event_id"], "r_fixed", fix(after[30]), reg, late)
    with pytest.raises(fw.ForwardError, match="不合格"):  # 判定當天才修，也算晚（detected_on 只有日期，取 00:00）
        fw.resolution_event(evs, rerr["event_id"], "r_fixed", fix(used), reg, late)
    ok = fw.resolution_event(evs, rerr["event_id"], "r_fixed", fix(after[1], first_use_time=used + "T16:00:00+08:00"),
                             reg, late)
    assert fw.c11_unresolved_events(evs + [ok], reg, "etf", win, cutoff=late) == []
    # 呼叫端只給沒有判定事件的子集 → resolution_event 過得了，但判定時用整份事件檔重核 → 拒絕
    sneaky = fw.resolution_event(recon + [rerr], rerr["event_id"], "r_fixed", fix(after[30], first_use_time=None),
                                 reg, late)
    with pytest.raises(fw.ForwardError, match="重核不成立"):
        fw.c11_unresolved_events(evs + [sneaky], reg, "etf", win, cutoff=late)


def test_complete_month_ends_drops_unfinished_tail():
    cal = bdays("2027-01-01", "2027-03-17")
    assert fw.complete_month_ends(cal) == ["2027-01-29", "2027-02-26"]


def test_ledger_sha_accepts_fill_ratio_fields():
    """L-a：每筆成交的 slip_model、d_exec、gap（浮點）在正規化表裡（1e-8）；board_shares、odd_shares 是股數。"""
    f = [{"date": "2027-01-04", "sid": "0050", "side": "buy", "shares": 4800, "board_shares": 4000, "odd_shares": 800,
          "slip_model": 0.001, "d_exec": 0.000123456789, "gap": -0.0213}]
    a = fw.ledger_sha([], f)
    b = fw.ledger_sha([], [dict(f[0], d_exec=0.0001234567891)])
    assert a == b


def test_plain_recovery_removed_keeps_0050_until_january():
    reg = make_reg()
    v = fw.Verdict("fail", {"C10": {"required": True, "pass": False}}, ("沒過：C10",), True)
    row = fw.status_row(v, _e10_ok(), _meta(reg, "etf", name="ETF 換檔規則", status="paper", recovery=True))
    assert row["proposed_status"] == "removed" and fw.RECOVERY_REMOVED_MONEY in row["plain"]
    assert "1 月檢討" in row["plain"] and "不在移除當天賣" in row["plain"]
    vu = fw.Verdict("undetermined", {}, ("C4 未驗",), True)
    ex = fw.ExecCheck("unverified", 3, 0, None, None, None, 0, 0, "資料供應")
    row2 = fw.status_row(vu, _e10_ok(), _meta(reg, "etf", name="ETF 換檔規則", status="paper", recovery=True,
                                              exec=ex))
    assert "不是策略" in row2["plain"] and "由你決定" in row2["plain"] and fw.RECOVERY_REMOVED_MONEY in row2["plain"]
    row3 = fw.status_row(v, _e10_ok(), _meta(reg))  # 不是恢復欄：沒有那句
    assert fw.RECOVERY_REMOVED_MONEY not in row3["plain"]


# ---------------------------------------------------------------- M-l（A-codereview3）：判定用的淨值、成交綁鎖定版帳本


def test_ml_bind_probe_ledgers_differ_from_nav_refused():
    """分析師 bind_probe：兩版帳本淨值砍半、判定用的 nav／fills 不變 → 以前 pass、C2＝same；現在拒絕。"""
    reg = make_reg()
    inp = e9_inputs(reg)
    assert fw.e9_verdict(inp, reg).state == "pass"
    led = copy.deepcopy(inp["ledgers"])
    for side in ("locked", "current"):
        for r in led[side]["rows"]:
            r["equity"] = r["equity"] * 0.5
    inp2 = {k: v for k, v in dict(inp, ledgers=led).items() if k != "c2"}
    with pytest.raises(fw.ForwardError, match="M-l"):
        fw.e9_verdict(inp2, reg)


def test_ml_nav_fills_skipped_must_equal_locked():
    reg = make_reg()
    inp = e9_inputs(reg)
    win = inp["window"]
    nav = inp["nav"].copy()
    nav[win.days[30]] *= 1.01
    with pytest.raises(fw.ForwardError, match="nav 和核過 C2"):
        fw.e9_verdict(dict(inp, nav=nav), reg)
    with pytest.raises(fw.ForwardError, match="nav 日子"):
        fw.e9_verdict(dict(inp, nav=inp["nav"].drop(win.days[30])), reg)
    f2 = [dict(f) for f in inp["fills"]]
    f2[0]["price"] *= 1.01
    with pytest.raises(fw.ForwardError, match="M-l"):
        fw.e9_verdict(dict(inp, fills=f2), reg)
    with pytest.raises(fw.ForwardError, match="M-l"):  # 少一筆
        fw.e9_verdict(dict(inp, fills=inp["fills"][1:]), reg)
    f3 = [dict(f) for f in inp["fills"]]
    f3[0]["shares"] = 2
    with pytest.raises(fw.ForwardError, match="M-l"):
        fw.e9_verdict(dict(inp, fills=f3), reg)
    with pytest.raises(fw.ForwardError, match="r_skipped"):
        fw.e9_verdict(dict(inp, r_skipped=[{"date": win.days[3], "sid": "S", "code": "buy_no_cash"}]), reg)
    # 沒給 nav、fills、r_skipped → 直接用鎖定版帳本的
    bare = {k: v for k, v in inp.items() if k not in ("nav", "fills", "r_skipped")}
    v = fw.e9_verdict(bare, reg)
    assert v.checks["C1"]["pass"] is True and v.checks["C3"]["value"] == fw.e9_verdict(inp, reg).checks["C3"]["value"]
    # 帳本記的 slip_model 和成交上的不同 → 拒絕
    led = copy.deepcopy(inp["ledgers"])
    led["locked"]["slip_model"] = SLIP * 2
    with pytest.raises(fw.ForwardError, match="slip_model"):
        fw.e9_verdict({k: v for k, v in dict(inp, ledgers=led).items() if k != "c2"}, reg)


def test_ml_locked_parts_core_satellite_and_flows():
    rows = [{"date": "2026-12-18", "sleeve": "stocks", "equity": 300.0, "flow": 0.0},
            {"date": "2026-12-18", "sleeve": "etf", "equity": 700.0, "flow": 0.0},
            {"date": "2026-12-18", "sleeve": fw.LEDGER_ACCOUNT, "equity": 1000.0, "flow": 0.0},
            {"date": "2026-12-21", "sleeve": "stocks", "equity": 310.0, "flow": 0.0},
            {"date": "2026-12-21", "sleeve": "etf", "equity": 700.0, "flow": 0.0},
            {"date": "2026-12-21", "sleeve": fw.LEDGER_ACCOUNT, "equity": 1010.0, "flow": 0.0}]
    fills = [{"date": "2026-12-21", "sid": "2330", "side": "buy", "shares": 1, "price": 1.0, "sleeve": "stocks"},
             {"date": "2026-12-21", "sid": "0050", "side": "buy", "shares": 1, "price": 1.0, "sleeve": "etf"},
             {"date": "2026-12-21", "sid": "0050", "side": "div", "shares": 1, "price": 1.0, "sleeve": "etf"},
             {"date": "2026-12-21", "sid": "2317", "side": "skip", "code": "buy_no_cash", "sleeve": "stocks"}]
    led = {"rows": rows, "fills": fills, "snapshot_sha256": SNAP_SHA}
    lk = fw.locked_parts(led, "core_satellite")
    assert list(lk["nav"]) == [1000.0, 1010.0]  # 淨值看整個帳戶
    assert [f["sid"] for f in lk["fills"]] == ["2330"] and [x["sid"] for x in lk["skipped"]] == ["2317"]
    assert [a["side"] for a in lk["actions"]] == ["div"]
    assert len(fw.locked_parts(led, "etf")["fills"]) == 2
    bad = copy.deepcopy(led)
    bad["rows"][2]["flow"] = 5.0
    with pytest.raises(fw.ForwardError, match="資金進出"):
        fw.locked_parts(bad, "core_satellite")


# ---------------------------------------------------------------- N6、N11（A-codereview3 改壞沒抓到的）


def test_n6_c10_side_must_match():
    """N6：R 買、網站同日同股是賣 → 不算對應（C10 要比方向）。"""
    reg = make_reg()
    win = fw.window("etf", reg, TW_CAL)
    d = win.days[3]
    r_fills = [{"date": d, "sid": "0050", "side": "buy"}]
    ok, miss = fw.c10_signals_followed(r_fills, [], {"fills": [{"date": d, "sid": "0050", "side": "sell"}]}, win)
    assert ok is False and miss == [{"date": d, "sid": "0050", "side": "buy"}]
    ok, _ = fw.c10_signals_followed(r_fills, [], {"fills": [{"date": d, "sid": "0050", "side": "buy"}]}, win)
    assert ok is True
    fills = [make_fill(d, "0050", "buy", 100.0)]
    inp = e9_inputs(reg, "etf", track="etf_recovery", trades=[], fills=fills, marks={"0050": {win.end: 100.0}})
    rev = {"fills": [dict(fills[0], side="sell")], "skipped": []}
    v = fw.e9_verdict(dict({k: x for k, x in inp.items() if k != "c10_ok"}, web=rev), reg)
    assert v.checks["C10"]["pass"] is False and v.state == "fail"


def test_n11_nav_history_only_up_to_t0():
    """N11：實際下單 E10 落後 (b) 用的 T0 前歷史淨值不能過 T0（擋偷看）。"""
    reg = make_reg()
    inp = e9_inputs(reg, "qqq_200ma", track="etf_recovery", trades=[], p10={"R": 9.9, "excess": {"QQQ": 9.9}})
    hist = nav_series(bdays("2026-05-01", T0), 0.0005)
    assert fw.e9_verdict(dict(inp, nav_history=hist, bench_history={"QQQ": hist}), reg).state in ("pass", "fail")
    peek = nav_series(bdays("2026-05-01", "2026-12-21"), 0.0005)  # 多到 T0 後一天
    with pytest.raises(fw.ForwardError, match="只能是 T0"):
        fw.e9_verdict(dict(inp, nav_history=peek, bench_history={"QQQ": hist}), reg)
