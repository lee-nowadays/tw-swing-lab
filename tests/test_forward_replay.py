"""第六輪 R 重放包裝 forward_replay.py 的測試（spec-v3 2.1、2.3、6；增補 M1；A-review3 6.2 A、C、D）。

台股：本機 data/market/prices.csv（只到 2026-12-16，只有 TAIEX、0050、00631L）＋合成個股（本機沒有個股資料）。
美股：合成 QQQ、QLD、DTB3、DEXTAUS（本機 us_prices.csv 沒有 QQQ／QLD）。
"""

from __future__ import annotations

import ast
import copy
import math
import runpy
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from twswing import forward as fw  # noqa: E402
from twswing import forward_replay as fr  # noqa: E402
from twswing import status  # noqa: E402
from twswing.sim import paper as sim_paper  # noqa: E402
from twswing.sim.portfolios import StrategyConfig  # noqa: E402

import r4_u1_exposure_ref as u1  # noqa: E402

PROBE = runpy.run_path(str(ROOT / "scripts" / "r6_closure_probe.py"))
REPLAY_PATH = SRC / "twswing" / "forward_replay.py"
LOCAL_THROUGH = PROBE["LOCAL_THROUGH"]


# ================================================================ 共用資料


@pytest.fixture(scope="module")
def tw_data():
    return PROBE["local_tw"](n_stocks=30)


@pytest.fixture(scope="module")
def tw_values():
    return fr.snapshot_from_config(StrategyConfig.load(ROOT / "config" / "strategy.json"), status.REMOVED_PATTERNS)


@pytest.fixture(scope="module")
def us_data():
    return PROBE["synthetic_us"](start="2022-01-03", end="2026-06-30", seed=5)


def tw_reg(values, t0, t0_us="2026-01-02"):
    return PROBE["replay_parts"](values, t0, t0_us)


def tw_run(tw_data, values, days, reg=None, **kw):
    prices, acts, stocks, _ = tw_data
    reg = reg or tw_reg(values, days[0])
    return fr.run_tw_replay(reg, fr.TwData(prices, acts, LOCAL_THROUGH, stocks=stocks), days, **kw)


@pytest.fixture(scope="module")
def tw_window(tw_data):
    """含 0050 除息（2026-07-21）的一段：T0＝2026-06-30。"""
    dates = tw_data[3]
    i0 = dates.index("2026-06-30")
    return dates[i0:i0 + 40]


@pytest.fixture(scope="module")
def tw_ledgers(tw_data, tw_values, tw_window):
    return tw_run(tw_data, tw_values, tw_window)


def us_reg(t0, units="whole", **snap):
    """只有 qld_vol 的登記檔（成本照 U1 base、整股）；snap 覆寫 QLD 快照的值（sha 跟著重算）。"""
    values = dict(PROBE["QLD_SNAPSHOT"], **snap)
    return {"experiments": {"qld_vol": {"t0": t0, "capital_twd": 1_000_000, "costs": dict(PROBE["US_COSTS"]),
                                        "units": units, "rf_max_gap_trading_days": PROBE["RF_MAX_GAP"]}},
            "config_snapshot": {"qld_vol": PROBE["us_snapshot_entry"](values)}}


# ================================================================ 靜態：R 不碰判定程式、網站、資料庫


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add(("." * node.level) + (node.module or ""))
    return mods


@pytest.mark.parametrize("path", [REPLAY_PATH, ROOT / "scripts" / "r6_closure_probe.py"])
def test_replay_does_not_import_judge_web_or_db(path):
    for m in _imports(path):
        assert not m.startswith("."), m
        assert m != "twswing.forward" and not m.startswith("twswing.forward."), m
        assert not m.startswith("twswing.web"), m
        assert not m.startswith("sqlalchemy"), m
        assert m.split(".")[0] not in ("requests", "urllib", "http", "socket", "yfinance", "psycopg", "fastapi")


def test_import_closure_is_union_of_three_paths_and_excludes_web_and_judge():
    files = fr.import_closure("scripts/r6_closure_probe.py:probe", ROOT, ["3"])
    must = ["src/twswing/forward_replay.py", "src/twswing/status.py", "src/twswing/sim/paper.py",
            "src/twswing/sim/engine.py", "src/twswing/sim/portfolios.py", "src/twswing/sim/stock_strategy.py",
            "src/twswing/analysis/etf.py", "src/twswing/analysis/panel.py", "src/twswing/analysis/patterns.py",
            "src/twswing/analysis/regime.py", "src/twswing/data/adjust.py"]
    for f in must:
        assert f in files, f
    assert "src/twswing/forward.py" not in files
    assert not [f for f in files if f.startswith("src/twswing/web/")]
    assert all(f.startswith("src/twswing/") for f in files)


def test_import_closure_refuses_entry_that_does_not_run_replay(tmp_path):
    p = tmp_path / "noop.py"
    p.write_text("def go():\n    import twswing.status\n", encoding="utf-8")
    with pytest.raises(fr.ReplayError, match="forward_replay"):
        fr.import_closure(f"{p}:go", ROOT)


# ================================================================ 美股訊號：和 us_daily 同一份程式碼


def _fn_dump(path: Path, name: str) -> str:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.dump(node, include_attributes=False)
    raise AssertionError(f"{path} 沒有 {name}")


def _const(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(name)


def test_signal_functions_identical_to_us_daily():
    """us_daily 的預設值寫成常數 BAND／TARGET_VOL；換成它們的值後，兩個函式的 AST（含 docstring）要一模一樣。"""
    us_daily = SRC / "twswing" / "web" / "us_daily.py"
    src = us_daily.read_text(encoding="utf-8")
    band, tv = _const(us_daily, "BAND"), _const(us_daily, "TARGET_VOL")
    assert band == PROBE["QLD_SNAPSHOT"]["BAND"] and tv == PROBE["QLD_SNAPSHOT"]["TARGET_VOL"]
    tree = ast.parse(src)

    class Sub(ast.NodeTransformer):
        def visit_Name(self, node):
            if node.id == "BAND":
                return ast.copy_location(ast.Constant(band), node)
            if node.id == "TARGET_VOL":
                return ast.copy_location(ast.Constant(tv), node)
            return node
    tree = Sub().visit(tree)
    ours = {n.name: ast.dump(n) for n in ast.parse(REPLAY_PATH.read_text(encoding="utf-8")).body
            if isinstance(n, ast.FunctionDef)}
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name in ("band_trend", "vol_target"):
            assert ast.dump(n) == ours[n.name], n.name


# ================================================================ A：和 U1 exposure_sim 對照（同一份合成資料）


def _u1_frames(us_data):
    px, rf, fx, cal = us_data
    frames = fr.us_frames(px)
    return frames, rf, fx, cal


def test_reference_copy_is_verbatim_wt_r4us():
    src = Path(u1.SOURCE_PATH)
    if not src.exists():
        pytest.skip("沒有 wt-r4us 工作區")
    here = Path(u1.__file__)
    for name in ("exposure_sim", "_rf_before"):
        assert _fn_dump(here, name) == _fn_dump(src, name), name


@pytest.mark.parametrize("asset", ["QLD", "QQQ"])
def test_fractional_mode_matches_u1_exposure_sim_exactly(us_data, asset):
    frames, rf, fx, cal = _u1_frames(us_data)
    rf = rf.ffill()  # U1 遇到缺值當天不計息、這裡取前一筆有值的；對照用不含缺值的利率
    qqq = frames["QQQ"]["close"]
    expo = fr.vol_target(qqq, 2) if asset == "QLD" else fr.band_trend(qqq, 200, 0.01)
    start, end = cal[300], cal[-1]
    mkt = u1.Market(frames, cal)
    ref = u1.exposure_sim(mkt, asset, expo, rf, start, end, 31_000.0, 0.0005, 0.3, 0.7)
    days = cal[cal.index(start):]
    df = frames[asset].reindex(days)
    costs = fr.UsCosts(0.0005, 0.0, 0.0, 0.0, 0.3, 0.7)
    mine = fr.exposure_replay(days, df["open"].to_numpy(float), df["close"].to_numpy(float),
                              df["dividend"].to_numpy(float), list(expo.reindex(days).fillna(0.0)), rf, 31_000.0,
                              costs, "fractional", asset, asset)
    curve = pd.Series({r["date"]: r["equity"] for r in mine["rows"]})
    assert list(curve.index) == list(ref["curve"].index)
    assert np.allclose(curve.to_numpy(), ref["curve"].to_numpy(), rtol=1e-12, atol=1e-7)
    assert len(ref["trades"]) >= 3, "合成資料要有好幾筆進出才有對照意義"
    assert [(e["buy"], e["sell"]) for e in mine["episodes"] if e["sell"]] == \
        [(t["buy"], t["sell"]) for t in ref["trades"]]
    pn = fr.episode_pnls(mine, end, float(df["close"].iloc[-1]))
    assert np.allclose(pn, ref["pnls"], rtol=1e-12, atol=1e-7)


def test_rf_missing_value_uses_last_valid_not_skip(us_data):
    """登記選的做法：DTB3 缺值那天用前一筆有值的（U1 exposure_sim 是那天不計息）。"""
    rf = pd.Series([4.0, np.nan], index=["2026-01-02", "2026-01-05"])
    assert fr.asof(rf, "2026-01-06", strict=True) == 4.0
    assert math.isnan(u1._rf_before(rf, "2026-01-06"))


def test_whole_share_u1_base_vs_u1_exposure_sim_difference_is_small(us_data):
    """整股＋U1 base（0.25%、最低 15、滑價 0.05%）和 U1 exposure_sim（可分割、每邊 0.05%）在同一份資料上的差距：
    只是成本和取整，方向一樣、差距有上限（這裡只驗「不是兩回事」，數字在回報裡）。"""
    frames, rf, fx, cal = _u1_frames(us_data)
    rf = rf.ffill()
    qqq = frames["QQQ"]["close"]
    expo = fr.vol_target(qqq, 2)
    start = cal[300]
    days = cal[cal.index(start):]
    mkt = u1.Market(frames, cal)
    ref = u1.exposure_sim(mkt, "QLD", expo, rf, start, cal[-1], 31_000.0, 0.0005, 0.3, 0.7)
    df = frames["QLD"].reindex(days)
    base = fr.UsCosts(0.0025, 15.0, 0.0005, 0.0, 0.3, 0.7)
    mine = fr.exposure_replay(days, df["open"].to_numpy(float), df["close"].to_numpy(float),
                              df["dividend"].to_numpy(float), list(expo.reindex(days).fillna(0.0)), rf, 31_000.0,
                              base, "whole", "QLD", "qld_vol")
    a = mine["rows"][-1]["equity"] / 31_000.0
    b = float(ref["curve"].iloc[-1]) / 31_000.0
    n_adj = len(mine["fills"])
    assert a < b  # 成本較高
    assert b - a < n_adj * 0.004 * max(a, b)  # 每次調整多付的成本 < 0.4%（費率差＋滑價＋取整）
    assert [(e["buy"], e["sell"]) for e in mine["episodes"]] == [(t["buy"], t["sell"]) for t in ref["trades"]] + \
        ([(mine["episodes"][-1]["buy"], None)] if mine["episodes"] and mine["episodes"][-1]["sell"] is None else [])


# ================================================================ A：U1 base 各條規則


def flat_rf(cal, rate=0.0):
    """每個交易日都有值的 DTB3（含 cal[0] 前一天）：測試不在意利息時用。"""
    before = (pd.Timestamp(cal[0]) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    return pd.Series(rate, index=[before] + list(cal), dtype=float)


def _toy_market(opens, closes, divs=None, start="2026-03-02"):
    cal = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, periods=len(opens))]
    return cal, np.array(opens, float), np.array(closes, float), np.array(divs or [0.0] * len(opens), float)


def test_t_plus_1_open_fill_and_min_commission_and_slippage():
    cal, o, c, dv = _toy_market([100, 101, 102, 103, 104], [100, 101, 102, 103, 104])
    want = [1.0, 1.0, 0.0, 0.0, 0.0]
    costs = fr.UsCosts(0.0025, 15.0, 0.0005, 0.001, 0.3, 0.7)
    res = fr.exposure_replay(cal, o, c, dv, want, flat_rf(cal), 5_000.0, costs, "whole", "QLD", "q")
    buy, sell = res["fills"]
    assert buy["date"] == cal[1] and buy["signal_date"] == cal[0]  # T0 收盤決定、隔天開盤成交
    assert buy["price"] == pytest.approx(101 * 1.0005) and buy["data_open"] == 101
    assert buy["fee"] == 15.0  # 49 股 × 101 ≈ 4,950 × 0.25% < 15 → 最低 15
    assert buy["shares"] * buy["price"] + buy["fee"] <= 5_000.0
    assert (buy["shares"] + 1) * buy["price"] + 15.0 > 5_000.0
    assert sell["date"] == cal[3] and sell["price"] == pytest.approx(103 * 0.9995)
    assert res["episodes"][0]["sell"] == cal[3]
    assert min(r["cash"] for r in res["rows"]) >= 0


def test_dividend_withheld_30pct_only_if_held_previous_close():
    cal, o, c, dv = _toy_market([100] * 6, [100] * 6, [0, 1.0, 0, 2.0, 0, 3.0])
    want = [1.0, 1.0, 1.0, 0.0, 0.0, 0.0]  # cal[1] 開盤買（cal[1] 除息不拿）、cal[4] 開盤賣（cal[3] 除息拿）
    costs = fr.UsCosts(0.0, 0.0, 0.0, 0.0, 0.3, 0.7)
    res = fr.exposure_replay(cal, o, c, dv, want, flat_rf(cal), 10_000.0, costs, "whole", "X", "x")
    assert [d["date"] for d in res["divs"]] == [cal[3]]
    d = res["divs"][0]
    assert d["dividend"] == pytest.approx(100 * 2.0) and d["amount"] == pytest.approx(140.0)
    assert d["tax"] == pytest.approx(60.0)
    assert res["rows"][-1]["equity"] == pytest.approx(10_000 + 140)


def test_cash_interest_dtb3_70pct_calendar_days():
    cal, o, c, dv = _toy_market([100] * 4, [100] * 4, start="2026-03-05")  # 週四、五、一、二
    rf = pd.Series([5.0], index=["2026-03-01"])
    costs = fr.UsCosts(0.0, 0.0, 0.0, 0.0, 0.3, 0.7)
    res = fr.exposure_replay(cal, o, c, dv, [0.0] * 4, rf, 1_000.0, costs, "whole", "X", "x")
    days = (pd.Timestamp(cal[-1]) - pd.Timestamp(cal[0])).days
    assert res["rows"][-1]["equity"] == pytest.approx(1_000 * (1 + 0.7 * 5 / 100) ** (days / 365))


def test_capital_conversion_dextaus_on_or_before_t0_minus_fx():
    fx = pd.Series([32.0, 31.0, 30.0], index=["2026-12-16", "2026-12-18", "2026-12-21"])
    assert fr.capital_usd(1_000_000, fx, "2026-12-18", 0.001) == pytest.approx(1_000_000 / 31.0 * 0.999)
    assert fr.capital_usd(1_000_000, fx, "2026-12-17", 0.001) == pytest.approx(1_000_000 / 32.0 * 0.999)
    with pytest.raises(fr.ReplayError):
        fr.capital_usd(1_000_000, fx, "2026-01-01", 0.001)


def test_round_trips_from_whole_share_ledger_match_episode_flows(us_data):
    """forward.round_trips（判定用）吃 R 的成交、股利，算出的每筆損益＝重放器自己記的 0→>0→0 現金流。"""
    px, rf, fx, cal = us_data
    t0 = cal[400]
    days = cal[400:]
    out = fr.run_us_replay(us_reg(t0, signal_window_days=None), fr.us_data_for(fr.us_frames(px), cal[-1]), days,
                           rf, fx)
    led = out["qld_vol"]
    eps = led.meta["episodes"]
    assert len([e for e in eps if e["sell"]]) >= 2
    marks = {"QLD": {d: float(v) for d, v in fr.us_frames(px)["QLD"]["close"].items()}}
    rts = fw.round_trips(led.trade_fills(), [{"date": a["date"], "sid": a["sid"], "amount": a["amount"]}
                                             for a in led.actions], marks, t0, days[-1], lambda s, v: 0.0)
    closed = [r for r in rts if r.closed]
    assert [r.entry_date for r in closed] == [e["buy"] for e in eps if e["sell"]]
    assert np.allclose([r.pnl for r in closed], [e["flows"] for e in eps if e["sell"]], atol=1e-6)


def test_us_replay_end_to_end_and_no_look_ahead(us_data):
    px, rf, fx, cal = us_data
    t0 = cal[-120]
    days = cal[-120:]
    frames = fr.us_frames(px)
    reg = us_reg(t0)
    full = fr.run_us_replay(reg, fr.us_data_for(frames, cal[-1]), days, rf, fx)
    q, b = full["qld_vol"], full["bench:QQQ"]
    assert [r["date"] for r in q.rows] == days and q.rows[0]["equity"] == pytest.approx(q.meta["capital_usd"])
    assert q.meta["capital_usd"] == pytest.approx(1_000_000 / fr.asof(fx, t0, False) * 0.999)
    assert b.fills[0]["date"] == days[1] and len(b.fills) == 1  # 基準：T0 後第一個開盤全買、一直抱
    assert b.actions, "合成 QQQ 期間內有除息，基準要拿到股利"
    assert q.meta["dividend_check"] == []
    # 前 60 天只用到那天為止的資料：把之後的資料整段改掉，前 60 天的帳本不變
    k = 60
    cut = days[k - 1]
    trunc = {t: df[df.index <= cut] for t, df in frames.items()}
    part = fr.run_us_replay(reg, fr.us_data_for(trunc, cut), days[:k], rf, fx)
    assert part["qld_vol"].rows == q.rows[:k]
    assert part["qld_vol"].fills == [f for f in q.fills if f["date"] <= cut]
    # 截止日後的資料、要截止日後的日子 → 拒收
    with pytest.raises(fr.LookAhead):
        fr.us_data_for(frames, cut)
    with pytest.raises(fr.LookAhead):
        fr.run_us_replay(reg, fr.us_data_for(trunc, cut), days[:k + 1], rf, fx)
    # 帳本 sha 可算（每個數值欄位都在正規化表裡）、可重現
    s1 = fw.ledger_sha(*q.sha_inputs())
    again = fr.run_us_replay(copy.deepcopy(reg), fr.us_data_for(frames, cal[-1]), days, rf, fx)
    assert fw.ledger_sha(*again["qld_vol"].sha_inputs()) == s1


def test_us_replay_refuses_missing_dividend_column_and_bad_snapshot(us_data):
    px, rf, fx, cal = us_data
    with pytest.raises(fr.ReplayError, match="dividend"):
        fr.us_frames(px.drop(columns=["dividend"]))
    reg = us_reg(cal[-50])
    reg["config_snapshot"]["qld_vol"]["values"]["TARGET_VOL"] = 0.35  # 改了值、sha 沒跟著改
    with pytest.raises(fr.ReplayError, match="sha256"):
        fr.run_us_replay(reg, fr.us_data_for(fr.us_frames(px), cal[-1]), cal[-50:], rf, fx)
    bad = us_reg(cal[-50], BAND=0.02)  # 快照和程式寫死的 BAND 不同
    with pytest.raises(fr.ReplayError, match="BAND"):
        fr.run_us_replay(bad, fr.us_data_for(fr.us_frames(px), cal[-1]), cal[-50:], rf, fx)
    bad = us_reg(cal[-50], steps=[0.0, 0.5, 1.0])
    with pytest.raises(fr.ReplayError, match="檔位"):
        fr.run_us_replay(bad, fr.us_data_for(fr.us_frames(px), cal[-1]), cal[-50:], rf, fx)


def test_qqq_200ma_replay_uses_band_trend_and_full_in_or_out(us_data):
    """實際下單 qqq_200ma 用同一支重放器：部位只有 0 或 1，等於 us_daily.band_trend（n＝200、BAND＝0.01）。"""
    px, rf, fx, cal = us_data
    days = cal[-200:]
    reg = us_reg(days[0])
    reg["experiments"]["qqq_200ma"] = dict(reg["experiments"]["qld_vol"])
    reg["config_snapshot"]["qqq_200ma"] = PROBE["us_snapshot_entry"](PROBE["QQQ200_SNAPSHOT"])
    frames = fr.us_frames(px)
    out = fr.run_us_replay(reg, fr.us_data_for(frames, cal[-1]), days, rf, fx, exp_ids=("qld_vol", "qqq_200ma"))
    want = out["qqq_200ma"].meta["want"]
    q = frames["QQQ"]["close"]
    full = fr.band_trend(q[q.index >= (pd.Timestamp(days[-1]) - pd.Timedelta(days=760)).strftime("%Y-%m-%d")])
    assert set(want) <= {0.0, 1.0} and len(set(want)) == 2
    assert want[-1] == full.iloc[-1]
    assert out["qld_vol"].meta["capital_usd"] == out["qqq_200ma"].meta["capital_usd"]
    assert set(out) == {"qld_vol", "qqq_200ma", "bench:QQQ"}


def test_dividend_check_flags_inconsistent_adj_close(us_data):
    px = us_data[0]
    df = fr.us_frames(px)["QQQ"].copy()
    assert fr.dividend_check(df) == []
    ex = df.index[df["dividend"] > 0][0]
    df.loc[ex, "dividend"] = df.loc[ex, "dividend"] * 5
    assert [x["date"] for x in fr.dividend_check(df)] == [ex]


# ================================================================ C：台股重放整合（本機資料＋合成個股）


def test_tw_replay_shapes_and_accounts(tw_ledgers, tw_window):
    days = tw_window
    bo, cs, etf, b0050 = (tw_ledgers[k] for k in ("breakout", "core_satellite", "etf", "bench:0050"))
    assert cs.sleeves() == [fr.ACCOUNT, "rule", "stocks"]
    assert bo.sleeves() == ["stocks"] and etf.sleeves() == ["rule"] and b0050.sleeves() == ["0050"]
    for led in (bo, cs, etf, b0050):
        assert list(led.equity().index) == days
    assert cs.equity().iloc[0] == pytest.approx(1_000_000) and bo.equity().iloc[0] == pytest.approx(300_000)
    acct = cs.equity()
    assert np.allclose(acct.to_numpy(), (cs.equity("rule") + cs.equity("stocks")).to_numpy())
    assert np.allclose(bo.equity().to_numpy(), cs.equity("stocks").to_numpy())
    assert bo.fills, "合成個股要讓新高突破有成交"
    assert all(f["date"] > days[0] for f in cs.fills)  # T0 收盤現金，第一次成交在 T0 之後
    assert all(f["signal_date"] == days[days.index(f["date"]) - 1] for f in cs.fills if f["side"] == "buy")
    assert {f["sleeve"] for f in bo.fills} == {"stocks"}


def test_tw_replay_dividend_is_credited_on_ex_date(tw_ledgers):
    b = tw_ledgers["bench:0050"]
    divs = [a for a in b.actions if a["side"] == "dividend"]
    assert [a["date"] for a in divs] == ["2026-07-21"]
    assert divs[0]["amount"] == pytest.approx(divs[0]["shares"] * (99.2 - 98.6))


def test_tw_replay_equals_one_run_account_daily(tw_data, tw_values, tw_window, tw_ledgers):
    """逐日一天一天叫 run_account_daily＝一次叫它跑完整段（網站 F4b 的做法）：帳本一樣。"""
    prices, acts, stocks, _ = tw_data
    cfg = fr.config_from_snapshot(tw_values)
    from twswing.sim.engine import R5_FIXES
    get = fr.tw_ctx_for(prices, acts, cfg, R5_FIXES, 600, LOCAL_THROUGH, stocks=stocks)
    plan = sim_paper.plans(cfg.core_weight)["stocks"]
    states = sim_paper.new_states(plan, 1_000_000)
    curve, trades = sim_paper.run_account_daily(plan, get, states, list(tw_window), start=tw_window[0],
                                                actions=fr.actions_upto(acts, tw_window[0], tw_window[-1]))
    assert np.allclose(curve.to_numpy(), tw_ledgers["core_satellite"].equity().to_numpy())
    assert len([t for t in trades if t.side in ("buy", "sell")]) == len(tw_ledgers["core_satellite"].fills)


def test_tw_ctx_for_refuses_data_after_cutoff(tw_data, tw_values):
    prices, acts, stocks, dates = tw_data
    from twswing.sim.engine import R5_FIXES
    cfg = fr.config_from_snapshot(tw_values)
    with pytest.raises(fr.LookAhead):
        fr.tw_ctx_for(prices, acts, cfg, R5_FIXES, 600, "2026-12-10", stocks=stocks)
    get = fr.tw_ctx_for(prices[prices["date"] <= "2026-12-10"], acts, cfg, R5_FIXES, 600, "2026-12-10",
                        stocks=stocks)
    assert str(get("2026-12-10").book.dates[-1]) == "2026-12-10"
    assert str(get("2026-12-01").book.dates[-1]) == "2026-12-01"  # 只看得到那天為止
    with pytest.raises(fr.LookAhead):
        get("2026-12-11")
    assert max(prices["date"]) == LOCAL_THROUGH  # 本機資料只到 12-16，沒有 T0 之後


def test_tw_ledger_sha_computable_and_reproducible(tw_ledgers, tw_data, tw_values, tw_window):
    shas = {k: fw.ledger_sha(*v.sha_inputs()) for k, v in tw_ledgers.items()}
    assert len(set(shas.values())) == len(shas)
    again = tw_run(tw_data, tw_values, tw_window[:15], exp_ids=("breakout",), benchmarks=())
    first = tw_run(tw_data, tw_values, tw_window[:15], exp_ids=("breakout",), benchmarks=())
    assert fw.ledger_sha(*again["breakout"].sha_inputs()) == fw.ledger_sha(*first["breakout"].sha_inputs())


def test_tw_replay_refuses_costs_or_t0_mismatch(tw_data, tw_values, tw_window):
    reg = tw_reg(tw_values, tw_window[0])
    reg["experiments"]["breakout"]["costs"]["odd_lot_extra"] = 0.0
    with pytest.raises(fr.ReplayError, match="PAPER_COSTS"):
        tw_run(tw_data, tw_values, tw_window[:3], reg=reg)
    reg = tw_reg(tw_values, tw_window[1])
    with pytest.raises(fr.ReplayError, match="T0"):
        tw_run(tw_data, tw_values, tw_window[:3], reg=reg)


# ================================================================ D：M1 快照直建


def test_config_from_snapshot_equals_load_today(tw_values):
    loaded = StrategyConfig.load(ROOT / "config" / "strategy.json").to_dict()
    built = fr.config_from_snapshot(tw_values).to_dict()
    loaded.pop("meta"), built.pop("meta")
    assert built == loaded
    assert tw_values["removed_patterns_t0"] == sorted(status.REMOVED_PATTERNS)


def test_snapshot_sha_equals_forward_fingerprint(tw_values):
    keys = PROBE["TW_SNAPSHOT_KEYS"]
    assert fr.snapshot_sha(tw_values, keys) == fw.fingerprint(tw_values, keys)
    q = PROBE["us_snapshot_entry"](PROBE["QLD_SNAPSHOT"])
    assert q["sha256"] == fw.fingerprint(q["values"], q["lock_keys"])


def test_snapshot_inconsistent_kept_refused(tw_values):
    bad = copy.deepcopy(tw_values)
    bad["removed_patterns_t0"] = sorted(set(bad["removed_patterns_t0"]) | {"breakout"})
    with pytest.raises(fr.ReplayError, match="kept"):
        fr.config_from_snapshot(bad)
    bad = copy.deepcopy(tw_values)
    bad["kept"] = ["breakout", "vcp"]
    with pytest.raises(fr.ReplayError, match="kept"):
        fr.config_from_snapshot(bad)


def test_removing_breakout_in_status_does_not_change_ledger(monkeypatch, tw_data, tw_values, tw_window):
    """增補 M1／2.3：把 breakout 加進 status.py 的 REMOVED_PATTERNS 後重跑 R，ledger_sha 不變。
    （對照：StrategyConfig.load 這時會把 breakout 濾掉——證明測試真的改到了移除清單。）"""
    days = tw_window[:20]
    before = tw_run(tw_data, tw_values, days, exp_ids=("breakout", "core_satellite"), benchmarks=())
    monkeypatch.setitem(status.REMOVED_PATTERNS, "breakout", "測試：假裝使用者同意移除")
    assert "breakout" not in StrategyConfig.load(ROOT / "config" / "strategy.json").kept
    after = tw_run(tw_data, tw_values, days, exp_ids=("breakout", "core_satellite"), benchmarks=())
    assert before["breakout"].fills, "要有個股成交，比對才有意義"
    for k in ("breakout", "core_satellite"):
        assert fw.ledger_sha(*after[k].sha_inputs()) == fw.ledger_sha(*before[k].sha_inputs()), k


# ================================================================ A-codereview2：S3、S4、B4、B11、DTB3 上限、E4／site


def test_s3_board_odd_uses_real_shares():
    """S3：一筆成交拆成整張、零股（實際股數）：4,800 股 → 4,000＋800；還原過（factor）照實際股數算。"""
    assert fr.board_odd(4800, 30.0, 1.0) == (4000, 800)
    assert fr.board_odd(3000, 30.0, 1.0) == (3000, 0)
    assert fr.board_odd(800, 30.0, 1.0) == (0, 800)
    assert fr.board_odd(4800, 30.0, 0.5) == (9000, 600)  # 實際 9,600 股
    odd, _ = sim_paper.PAPER_COSTS.real_odd(4800, 30.0, 0.5)
    assert odd == 600


def test_s3_mixed_fill_board_part_goes_into_c4():
    """S3：00631L 一筆 4,800 股 → 4,000 股整張進 C4 平均（n＝1、已驗）、800 股零股另報（零股未驗 1）。"""
    f = {"date": "2027-01-05", "sid": "00631L", "side": "buy", "shares": 4800, "board_shares": 4000,
         "odd_shares": 800, "price": 30.03, "sim_price": 30.03, "slip_model": 0.001}
    ex = fw.exec_check([f], [30.0], 0.001, "d12", True, 0.9, True)
    assert ex.state == "pass" and ex.n == 1 and ex.n_v == 1 and ex.odd_lot == 1 and ex.odd_lot_unverified == 1
    ex2 = fw.exec_check([dict(f, official_open_odd=30.05)], [30.0], 0.001, "d12", True, 0.9, True)
    assert ex2.odd_lot_unverified == 0
    # 舊的錯格式：odd_lot＝股數 % 1000（整數）→ 拒收，不再把混合單整筆當零股
    with pytest.raises(fw.ForwardError, match="board_shares"):
        fw.exec_check([{**{k: v for k, v in f.items() if k not in ("board_shares", "odd_shares")},
                        "odd_lot": 800}], [30.0], 0.001, "d12", True, 0.9, True)


@pytest.fixture(scope="module")
def etf_account_ledger():
    """S3 原情境：本機資料跑「全部跟規則」帳戶（00631L、0050 換檔；分析師用 2024-01-02 起）。"""
    prices, acts, stocks, dates = PROBE["local_tw"](n_stocks=1)
    values = fr.snapshot_from_config(StrategyConfig.load(ROOT / "config" / "strategy.json"), status.REMOVED_PATTERNS)
    days = [d for d in dates if d >= "2024-01-02"]
    reg = tw_reg(values, days[0])
    return fr.run_tw_replay(reg, fr.TwData(prices, acts, LOCAL_THROUGH, stocks=stocks), days, exp_ids=("etf",),
                            benchmarks=())["etf"]


def test_s3_local_etf_account_c4_not_unverified(etf_account_ledger):
    """S3：本機資料 2024-01-02～2026-12-16，11 筆換檔成交股數都不是 1000 的倍數（整張加零股混合）。
    修正前全被標零股 → C4 未驗（M-b）→ etf 恢復欄最終建議移除；修正後整張部分照常進 C4。"""
    led = etf_account_ledger
    fills = [dict(f, slip_model=led.meta["slip_model"]) for f in led.fills]
    assert len(fills) == 11 and all(f["shares"] % 1000 != 0 for f in fills)
    assert all(f["board_shares"] > 0 and f["odd_shares"] > 0 for f in fills)
    assert all(f["board_shares"] + f["odd_shares"] == f["shares"] for f in fills)  # 當天沒還原：引擎股數＝實際股數
    opens = [f["data_open"] for f in fills]  # 當作證交所開盤價（第二來源）
    for is_new in (True, False):
        ex = fw.exec_check(fills, opens, 0.001, "d12", is_new, 0.9, True)
        assert ex.state == "pass" and ex.n == 11 and ex.n_v == 11 and ex.odd_lot == 11
    fw.ledger_sha(*led.sha_inputs())  # board_shares、odd_shares 在正規化表裡


# ---------------------------------------------------------------- S4：重放器自己決定設定、修正、歷史長度


def test_s4_refuses_callback(tw_data, tw_values, tw_window):
    """S4：分析師的繞過寫法（回呼裡換成 max_positions＝1、core_weight＝0.5、修正全關）→ 直接拒收回呼。"""
    prices, acts, stocks, _ = tw_data
    reg = tw_reg(tw_values, tw_window[0])

    def evil(c, f):
        import dataclasses
        from twswing.sim.engine import LEGACY_FIXES
        c2 = dataclasses.replace(c, core_weight=0.5, max_positions=1)
        return fr.tw_ctx_for(prices, acts, c2, LEGACY_FIXES, 600, LOCAL_THROUGH, stocks=stocks)
    with pytest.raises(fr.ReplayError, match="不收回呼"):
        fr.run_tw_replay(reg, evil, tw_window[:5])


@pytest.mark.parametrize("what", ["cfg", "fixes", "window"])
def test_s4_context_with_other_settings_refused(monkeypatch, tw_data, tw_values, tw_window, what):
    """S4：就算有人把建 Context 的地方換掉（換設定、換引擎修正、換歷史長度），每天的 Context 也會被核 → ReplayError。"""
    import dataclasses
    from twswing.sim.engine import LEGACY_FIXES
    real = fr.tw_ctx_for

    def sneaky(prices, actions, cfg, fixes, window_days, cutoff, **kw):
        if what == "cfg":
            cfg = dataclasses.replace(cfg, core_weight=0.5, max_positions=1)
        elif what == "fixes":
            fixes = LEGACY_FIXES  # 修正全關（注意：Fixes() 是全開，分析師探測用的 Fixes() 其實沒關修正）
        else:
            window_days = window_days + 200
        return real(prices, actions, cfg, fixes, window_days, cutoff, **kw)
    monkeypatch.setattr(fr, "tw_ctx_for", sneaky)
    with pytest.raises(fr.ReplayError):
        tw_run(tw_data, tw_values, tw_window[:5], exp_ids=("breakout", "core_satellite"), benchmarks=())


def test_s4_window_days_and_fixes_from_registration(monkeypatch, tw_data, tw_values, tw_window):
    """S4：歷史長度從登記 replay.tw_window_days 讀（缺 → 拒絕）；引擎修正從登記讀、記在帳本 meta。"""
    reg = tw_reg(tw_values, tw_window[0])
    seen = []
    real = fr.tw_ctx_for

    def spy(prices, actions, cfg, fixes, window_days, cutoff, **kw):
        seen.append((window_days, fixes))
        return real(prices, actions, cfg, fixes, window_days, cutoff, **kw)
    monkeypatch.setattr(fr, "tw_ctx_for", spy)
    reg["replay"]["tw_window_days"] = 300
    out = tw_run(tw_data, tw_values, tw_window[:3], reg=reg, exp_ids=("breakout",), benchmarks=())
    from twswing.sim.engine import R5_FIXES
    assert seen == [(300, R5_FIXES)] and out["breakout"].meta["window_days"] == 300
    for bad in (None, 0, "600", True):
        r2 = tw_reg(tw_values, tw_window[0])
        r2["replay"]["tw_window_days"] = bad
        with pytest.raises(fr.ReplayError, match="tw_window_days"):
            tw_run(tw_data, tw_values, tw_window[:3], reg=r2, exp_ids=("breakout",), benchmarks=())
    r3 = tw_reg(tw_values, tw_window[0])
    del r3["replay"]
    with pytest.raises(fr.ReplayError, match="replay"):
        tw_run(tw_data, tw_values, tw_window[:3], reg=r3, exp_ids=("breakout",), benchmarks=())


def test_s4_engine_fixes_change_changes_ledger_through_registration_only(tw_data, tw_values, tw_window):
    """引擎修正只能從登記改（改了帳本會變，C2 抓得到）；呼叫端沒有地方給。"""
    from twswing.sim.engine import LEGACY_FIXES
    import dataclasses
    days = tw_window[:25]
    base = tw_run(tw_data, tw_values, days, exp_ids=("breakout",), benchmarks=())
    reg = tw_reg(tw_values, days[0])
    reg["experiments"]["breakout"]["engine_fixes"] = dataclasses.asdict(LEGACY_FIXES)
    off = tw_run(tw_data, tw_values, days, reg=reg, exp_ids=("breakout",), benchmarks=())
    assert off["breakout"].meta["engine_fixes"] == dataclasses.asdict(LEGACY_FIXES)
    assert base["breakout"].meta["engine_fixes"] != off["breakout"].meta["engine_fixes"]


# ---------------------------------------------------------------- B4：美股訊號不能提早一天


def test_b4_us_signal_uses_only_close_up_to_that_day(us_data):
    """改壞 B4（訊號整串提早一天＝用明天收盤決定明天開盤）：want[i] 一定要等於「只用到 days[i] 收盤」的 vol_target，
    而且 days[i+1] 的成交對應 want[i]（signal_date＝days[i]、比例＝want[i]）。"""
    px, rf, fx, cal = us_data
    days = cal[-250:]
    frames = fr.us_frames(px)
    out = fr.run_us_replay(us_reg(days[0]), fr.us_data_for(frames, cal[-1]), days, rf, fx)
    want = out["qld_vol"].meta["want"]
    q = frames["QQQ"]["close"].astype(float)
    indep = []
    for d in days:
        qd = q[(q.index <= d) & (q.index >= (pd.Timestamp(d) - pd.Timedelta(days=760)).strftime("%Y-%m-%d"))]
        indep.append(float(fr.vol_target(qd, 2, 0.30).iloc[-1]))
    assert len(set(indep)) >= 3, "合成資料要有幾次比例變化，這個測試才有意義"
    assert want == indep
    fills = out["qld_vol"].fills
    assert fills
    level = 0.0
    expect = []
    for j in range(1, len(days)):
        if indep[j - 1] != level:
            level = indep[j - 1]
            expect.append((days[j], days[j - 1], f"部位比例 {level:.2f}"))
    got = [(f["date"], f["signal_date"], f["reason"]) for f in fills]
    assert set(got) <= set(expect) and got == [e for e in expect if e[0] in {g[0] for g in got}]


# ---------------------------------------------------------------- B11：整股買進付不起往下減


def test_b11_whole_share_buy_reduces_until_affordable():
    """改壞 B11：floor(10,015 ÷ 100.05)＝100 股，加手續費 25.01 付不起 → 往下減成 99 股；現金不能變負。"""
    cal, o, c, dv = _toy_market([100, 100, 100], [100, 100, 100])
    costs = fr.UsCosts(0.0025, 15.0, 0.0005, 0.0, 0.3, 0.7)
    res = fr.exposure_replay(cal, o, c, dv, [1.0, 1.0, 1.0], flat_rf(cal), 10_015.0, costs, "whole", "QLD", "q")
    buy = res["fills"][0]
    assert buy["shares"] == 99
    assert buy["shares"] * buy["price"] + buy["fee"] <= 10_015.0
    assert min(r["cash"] for r in res["rows"]) >= 0


# ---------------------------------------------------------------- 判斷點 3：DTB3 缺值上限、整條空要報錯


def test_rf_gap_at_most_5_trading_days_and_empty_refused():
    cal = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-03-02", periods=12)]
    o = c = np.full(len(cal), 100.0)
    dv = np.zeros(len(cal))
    costs = fr.UsCosts(0.0, 0.0, 0.0, 0.0, 0.3, 0.7)
    rf = pd.Series(4.0, index=["2026-02-27"] + cal)
    rf.iloc[3:8] = np.nan  # cal[2]～cal[6] 缺 5 天：cal[7] 用 cal[1] 的值，中間缺 5 個交易日 → 准
    fr.exposure_replay(cal, o, c, dv, [0.0] * len(cal), rf, 1_000.0, costs, "whole", "X", "x", rf_max_gap=5)
    rf.iloc[8] = np.nan  # 缺 6 天
    with pytest.raises(fr.RfGap, match="超過登記上限 5"):
        fr.exposure_replay(cal, o, c, dv, [0.0] * len(cal), rf, 1_000.0, costs, "whole", "X", "x", rf_max_gap=5)
    for empty in (pd.Series(dtype=float), pd.Series(np.nan, index=cal)):
        with pytest.raises(fr.RfGap, match="整條沒有值"):
            fr.exposure_replay(cal, o, c, dv, [0.0] * len(cal), empty, 1_000.0, costs, "whole", "X", "x",
                               rf_max_gap=5)


def test_us_replay_reads_rf_gap_from_registration(us_data):
    px, rf, fx, cal = us_data
    days = cal[-30:]
    reg = us_reg(days[0])
    del reg["experiments"]["qld_vol"]["rf_max_gap_trading_days"]
    with pytest.raises(fr.ReplayError, match="rf_max_gap_trading_days"):
        fr.run_us_replay(reg, fr.us_data_for(fr.us_frames(px), cal[-1]), days, rf, fx)
    reg = us_reg(days[0])
    rf2 = rf.copy()
    rf2[(rf2.index >= days[5]) & (rf2.index < days[15])] = np.nan
    with pytest.raises(fr.RfGap):
        fr.run_us_replay(reg, fr.us_data_for(fr.us_frames(px), cal[-1]), days, rf2, fx)


def test_us_report_costs_e4_site():
    exp = {"costs": dict(PROBE["US_COSTS"]), "costs_report_only": copy.deepcopy(PROBE["US_COSTS_REPORT"])}
    rc = fr.us_report_costs(exp)
    assert rc["e4"].commission_rate == 0.002 and rc["e4"].commission(10_000) == pytest.approx(20.0)
    assert rc["site"].commission(10_000) == pytest.approx(5.0)
    bad = copy.deepcopy(exp)
    bad["costs_report_only"]["stress"] = dict(PROBE["US_COSTS"])
    with pytest.raises(fr.ReplayError, match="只准"):
        fr.us_report_costs(bad)
    with pytest.raises(fr.ReplayError):
        fr.us_report_costs({"costs": exp["costs"]})


# ================================================================ M-k（A-codereview3）：交易日曆、歷史長度由資料決定


def test_mk_days_must_equal_data_trading_days(tw_data, tw_values, tw_window):
    """days 少一天、多一個週六、順序不對 → 拒絕；tw_replay_days 從資料產生的就是要的那串。"""
    prices, acts, stocks, _ = tw_data
    data = fr.TwData(prices, acts, LOCAL_THROUGH, stocks=stocks)
    days = tw_window[:12]
    assert fr.tw_replay_days(data, days[0], days[-1]) == list(days)
    reg = tw_reg(tw_values, days[0])
    for bad, why in ((days[:5] + days[6:], "少"), (days[:5] + ["2026-07-04"] + days[5:], "多"),
                     (days[:3] + [days[4], days[3]] + days[5:], "順序")):
        with pytest.raises(fr.ReplayError, match="M-k") as e:
            fr.run_tw_replay(reg, data, bad, exp_ids=("breakout",), benchmarks=())
        assert why in str(e.value)
    no_taiex = fr.TwData(prices[prices["stock_id"] != "TAIEX"], acts, LOCAL_THROUGH, stocks=stocks)
    with pytest.raises(fr.ReplayError, match="TAIEX"):
        fr.run_tw_replay(reg, no_taiex, days, exp_ids=("breakout",), benchmarks=())


def test_mk_calendar_is_taiex_days_only(tw_data, tw_window):
    """交易日曆只看 TAIEX：別的股票多一列（例如週六的錯資料）不會變成交易日；TAIEX 沒有的日子也不是。"""
    prices, acts, stocks, _ = tw_data
    days = list(tw_window[:12])
    stray = prices[(prices["stock_id"] == "0050") & (prices["date"] == days[3])].copy()
    stray["date"] = "2026-07-04"  # 週六
    px = pd.concat([prices, stray], ignore_index=True)
    data = fr.TwData(px, acts, LOCAL_THROUGH, stocks=stocks)
    assert fr.tw_replay_days(data, days[0], days[-1]) == days
    fr.check_tw_days_and_history(data, days, 600)
    no_day = fr.TwData(px[~((px["stock_id"] == "TAIEX") & (px["date"] == days[5]))], acts, LOCAL_THROUGH,
                       stocks=stocks)
    assert days[5] not in fr.tw_replay_days(no_day, days[0], days[-1])
    with pytest.raises(fr.ReplayError, match="M-k"):
        fr.check_tw_days_and_history(no_day, days, 600)


def test_mk_history_must_cover_window_days(tw_data, tw_values, tw_window):
    """日K要涵蓋 T0−tw_window_days（600 日曆天）；只給 T0 前 40 天 → 拒絕；剛好從那天（或之後只隔週末）起 → 過。"""
    prices, acts, stocks, dates = tw_data
    days = tw_window[:3]
    reg = tw_reg(tw_values, days[0])
    i0 = dates.index(days[0])
    short = fr.TwData(prices[prices["date"] >= dates[i0 - 40]], acts, LOCAL_THROUGH, stocks=stocks)
    with pytest.raises(fr.ReplayError, match="歷史不足"):
        fr.run_tw_replay(reg, short, days, exp_ids=("breakout",), benchmarks=())
    from datetime import date as _d, timedelta as _td
    since = (_d.fromisoformat(days[0]) - _td(days=600)).isoformat()
    first_ok = min(d for d in dates if d >= since)
    later = min(d for d in dates if d > first_ok)
    at_edge = fr.TwData(prices[prices["date"] >= first_ok], acts, LOCAL_THROUGH, stocks=stocks)
    fr.check_tw_days_and_history(at_edge, days, 600)  # 容第一個交易日
    one_late = fr.TwData(prices[prices["date"] >= later], acts, LOCAL_THROUGH, stocks=stocks)
    gap_has_weekday = any((_d.fromisoformat(since) + _td(days=k)).weekday() < 5
                          for k in range((_d.fromisoformat(later) - _d.fromisoformat(since)).days))
    assert gap_has_weekday
    with pytest.raises(fr.ReplayError, match="歷史不足"):
        fr.check_tw_days_and_history(one_late, days, 600)
    # 登記的長度變長，同一份資料也要跟著夠
    r2 = tw_reg(tw_values, days[0])
    r2["replay"]["tw_window_days"] = (_d.fromisoformat(days[0]) - _d.fromisoformat(dates[0])).days + 30
    with pytest.raises(fr.ReplayError, match="歷史不足"):
        tw_run(tw_data, tw_values, days, reg=r2, exp_ids=("breakout",), benchmarks=())


def test_ml_ledger_account_constant_matches_replayer():
    assert fw.LEDGER_ACCOUNT == fr.ACCOUNT
    assert fw.E9_FILL_SLEEVE["core_satellite"] == fr.TW_EXPERIMENTS["breakout"][1]
