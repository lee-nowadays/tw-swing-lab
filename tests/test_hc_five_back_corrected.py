"""1 月重新驗證用的 --corrected：整套回測改用修正後的算法，換檔碰到停牌也等賣掉再買。沒給就和以前一字不差。
價格都是編的。"""

import dataclasses
import json
import runpy
from pathlib import Path

import pandas as pd
import pytest
import yaml

from synthetic import fake_universe
from test_hc_halt_search import _panel as etf_panel
from twswing import siteinfo
from twswing.analysis.etf import EtfRule, EtfStrategy
from twswing.analysis.panel import build_panel
from twswing.research import allocations
from twswing.research import backtest as bt
from twswing.sim import engine as eng_mod
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES, Engine
from twswing.sim.portfolios import Context, StrategyConfig, new_state, run_portfolio

ROOT = Path(__file__).resolve().parents[1]
quiet = lambda m: None  # noqa: E731


@pytest.fixture(scope="module")
def stocks_panel():
    """12 檔個股，其中一半到 2019～2020 年下市：修正前的算法會把買到的一直抱著、占住格子。"""
    prices, inst, rev, info = fake_universe(12, start="2014-06-01")
    ids = list(info["stock_id"])
    info["delisted_on"] = None
    for k, sid in enumerate(ids[::2]):
        gone = f"{2019 + k % 2}-{k + 3:02d}-02"
        prices = prices[(prices["stock_id"] != sid) | (prices["date"] < gone)]
        info.loc[info["stock_id"] == sid, "delisted_on"] = gone
    return build_panel(prices, None, inst, rev, info)


def _run(panel, **kw):
    """整套跑一次；順便記下每一個真的跑過的 Engine 用哪些開關。參數只試一組，跑得快。"""
    seen, mp = [], pytest.MonkeyPatch()
    real = {n: getattr(Engine, n) for n in ("open_phase",)}

    def open_phase(self, *a, **k):
        if not seen or seen[-1] is not self:
            seen.append(self)
        return real["open_phase"](self, *a, **k)
    mp.setattr(Engine, "open_phase", open_phase)
    mp.setattr(bt, "ETF_GRID", lambda: [EtfRule("ma", n=200, band=0.02, off="0050")])
    mp.setattr(bt, "grid", lambda k: [StrategyConfig.load().patterns[k]])
    try:
        _, res = bt.run(panel, StrategyConfig.load(), log=quiet, **kw)
    finally:
        mp.undo()
    return res, seen


@pytest.fixture(scope="module")
def runs(stocks_panel):
    return {"old": _run(stocks_panel), "new": _run(stocks_panel, corrected=True)}


def _rows(res):
    return {p["id"]: p for p in res["portfolios"]}


def _alone(pid, ctx):
    return bt.period_stats(*run_portfolio(pid, ctx, new_state(pid, ctx), bt.IS_START, None))


def test_option_runs_everything_on_the_corrected_engine(runs, stocks_panel):
    res, seen = runs["new"]
    assert res["engine_fixes"] == R5_FIXES.to_dict() and res["hold_buy_when_sell_blocked"] is True
    assert siteinfo.backtest_engine(res) == "fixed"
    assert seen and all(e.fixes == R5_FIXES for e in seen)  # 主表、對照表、基準、搜尋一個都沒漏
    # 會換檔的 ETF 部位都開了「賣不掉就先不買」；只有一直拿 0050 的基準不需要
    assert all(e.hold_buy_when_sell_blocked or set(e.strategy.targets) == {"0050"}
               for e in seen if isinstance(e.strategy, EtfStrategy))
    ctx = Context(stocks_panel, StrategyConfig.load(), R5_FIXES)
    for pid in ("core_satellite", "breakout", "etf", "hold_0050"):
        want = _alone(pid, ctx)
        assert {k: _rows(res)[pid][k] for k in want} == want, pid


def test_stock_numbers_change_but_the_etf_rule_does_not(runs):
    old, new = _rows(runs["old"][0]), _rows(runs["new"][0])
    keys = ("in_sample", "out_of_sample", "all", "monthly", "fills_skipped")
    for pid in ("etf", "hold_0050", "old_d6"):
        assert {k: old[pid][k] for k in keys} == {k: new[pid][k] for k in keys}, pid
    for pid in ("breakout", "core_satellite"):
        assert old[pid]["all"] != new[pid]["all"], pid


def test_without_the_option_nothing_changes(runs, stocks_panel):
    res, seen = runs["old"]
    assert res["engine_fixes"] == LEGACY_FIXES.to_dict() and "hold_buy_when_sell_blocked" not in res
    assert siteinfo.backtest_engine(res) == "legacy" and eng_mod.DEFAULT_FIXES is LEGACY_FIXES
    assert all(e.fixes == LEGACY_FIXES for e in seen)
    ctx = Context(stocks_panel, StrategyConfig.load())
    for pid in ("core_satellite", "breakout", "etf"):
        want = _alone(pid, ctx)
        assert {k: _rows(res)[pid][k] for k in want} == want, pid


@pytest.mark.parametrize("old,new", [("0050", "00631L"), ("00631L", "0050")])
def test_halted_switch_moves_all_money(old, new):
    """換檔那天舊的停牌 5 天：開了選項，錢整筆換過去；沒開和以前一樣，大部分擺在現金。"""
    cfg = dataclasses.replace(StrategyConfig.load(), etf_rule=EtfRule("ma", n=10, band=0.02, off="0050"))

    def total(halt, **kw):
        _, res = bt.run(etf_panel(old, new, halt), cfg, search=False, log=quiet, **kw)
        return _rows(res)["etf"]["out_of_sample"]["total_return"]
    assert total(True, corrected=True) == total(False, corrected=True) == pytest.approx(1.0, abs=0.02)
    assert total(True) < 0.1 and total(False) == total(False, corrected=True)


def test_command_line_option(stocks_panel, monkeypatch, tmp_path):
    got = {}
    monkeypatch.setattr(bt, "load_sqlite", lambda p: stocks_panel)
    monkeypatch.setattr(bt, "check_etf_days", lambda p: None)
    monkeypatch.setattr(bt, "run", lambda panel, cfg, **kw: got.update(kw) or (cfg, {"has_stocks": True}))
    paths = ["--out", str(tmp_path / "bt.json"), "--config", str(tmp_path / "cfg.json")]
    (tmp_path / "cfg.json").write_text((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"), encoding="utf-8")
    bt.main(["--db", "x", *paths])
    assert got["corrected"] is False
    bt.main(["--db", "x", "--corrected", *paths])
    assert got["corrected"] is True
    with pytest.raises(SystemExit):  # 只有大盤資料時個股沿用舊結果，不能標成修正後
        bt.main(["--market-only", "--corrected", *paths])


def test_allocations_option(monkeypatch):
    seen, real = [], allocations.Engine
    monkeypatch.setattr(allocations, "Engine", lambda *a, **k: seen.append(real(*a, **k)) or seen[-1])
    panel, rule = etf_panel("0050", "00631L", True), EtfRule("ma", n=10, band=0.02, off="0050")
    a = allocations.plan_curve(panel, rule, allocations.PLANS["half"]["parts"], True)
    b = allocations.plan_curve(panel, rule, allocations.PLANS["half"]["parts"], True, fixes=R5_FIXES)
    assert [e.fixes for e in seen] == [LEGACY_FIXES] * 2 + [R5_FIXES] * 2
    pd.testing.assert_series_equal(a, b)


def test_only_the_revalidation_branch_uses_it():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "backtest.yml").read_text(encoding="utf-8"))["jobs"]["backtest"]
    assert wf["env"]["CORRECTED"] == "${{ startsWith(github.ref_name, 'revalidate-') && '--corrected' || '' }}"
    runs_ = [s["run"] for s in wf["steps"] if "twswing.research." in s.get("run", "")]
    assert len(runs_) == 2 and all("$CORRECTED" in r for r in runs_)
    assert "revalidate-2027-01" in (ROOT / "docs" / "revalidate-2027-01.md").read_text(encoding="utf-8")


def test_comparison_says_which_algorithm():
    compare = runpy.run_path(str(ROOT / "scripts" / "compare_backtest.py"))["compare"]
    old = json.loads((ROOT / "results" / "backtest.json").read_text(encoding="utf-8"))
    old.pop("engine_fixes", None)
    text, ok = compare(old, {**old, "engine_fixes": R5_FIXES.to_dict()})
    assert "算法：修正前 → 修正後" in text and "個股" in text.split("算法：")[1].split("\n")[0]
    same, ok2 = compare(old, {**old, "engine_fixes": LEGACY_FIXES.to_dict()})
    assert "算法：修正前 → 修正前" in same and ok == ok2  # 結論的判法沒變


