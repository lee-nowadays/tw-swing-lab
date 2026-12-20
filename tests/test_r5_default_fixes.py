"""分析師程式審查第 3 點：r5_recheck 判定前，一般回測和網站模擬組合預設 LEGACY_FIXES；
模擬帳戶和每天候選用修正後的引擎（FORWARD_FIXES）；Fixes() 的預設值不改。"""

import ast
import inspect
import textwrap
from pathlib import Path

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.research import backtest as bt
from twswing.sim import engine
from twswing.sim.engine import Book, Costs, Engine
from twswing.sim.portfolios import Context, StrategyConfig

ROOT = Path(__file__).resolve().parents[1]


def _panel():
    prices, inst, rev, info = fake_universe(6, start="2019-01-01")
    return build_panel(prices, None, inst, rev, info)


def test_context_and_engine_without_fixes_use_general_default(monkeypatch):
    panel = _panel()
    ctx = Context(panel, StrategyConfig.load())
    assert ctx.fixes is engine.LEGACY_FIXES and not ctx.features.ma_traded_days
    assert Engine(Book(panel), None, Costs()).fixes is engine.LEGACY_FIXES
    monkeypatch.setattr(engine, "DEFAULT_FIXES", engine.R5_FIXES)  # 判定後切換：改這一個常數就好
    assert Context(panel, StrategyConfig.load()).fixes is engine.R5_FIXES
    assert Engine(Book(panel), None, Costs()).fixes is engine.R5_FIXES


def test_backtest_result_records_engine_fixes():
    _, res = bt.run(_panel(), StrategyConfig.load(), search=False, log=lambda m: None)
    assert res["engine_fixes"] == engine.LEGACY_FIXES.to_dict()


def _calls(fn_src: str) -> dict[str, list[ast.Call]]:
    out: dict[str, list[ast.Call]] = {}
    for node in ast.walk(ast.parse(fn_src)):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            out.setdefault(name, []).append(node)
    return out


def test_daily_wires_forward_fixes_for_candidates_and_paper_and_default_for_portfolios():
    # web/daily.py 要 sqlalchemy（本機沒有），這裡讀原始碼檢查接線
    tree = ast.parse((ROOT / "src" / "twswing" / "web" / "daily.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "compute_and_store")
    src = ast.unparse(fn)
    assert "ctx = Context(panel, cfg, FORWARD_FIXES)" in src
    assert "pctx = ctx if default_fixes() == FORWARD_FIXES else Context(panel, cfg)" in src
    calls = _calls(src)
    assert [ast.unparse(c.args[0]) for c in calls["build_today"]] == ["ctx"]
    assert [ast.unparse(c.args[1]) for c in calls["step"]] == ["ctx"]  # paper_account.step：模擬帳戶
    assert [ast.unparse(c) for c in calls["step"]][0].endswith("ctx_for=ctx_for)")
    assert [ast.unparse(c.args[1]) + "," + ast.unparse(c.args[3]) for c in calls["step_portfolios"]] == ["pctx,pctx_for"]
    assert "Context(panel_for(d), cfg, FORWARD_FIXES)" in src and "Context(panel_for(d), cfg, pctx.fixes)" in src


def test_general_default_is_legacy_until_r5_recheck():
    # r5_recheck 照登記判定前，一般回測和網站模擬組合預設 LEGACY_FIXES；模擬帳戶和每天候選用修正後的引擎。
    # 判定後用一個 commit 把 DEFAULT_FIXES 改成 R5_FIXES（改這個測試）並重跑公布
    assert engine.DEFAULT_FIXES is engine.LEGACY_FIXES and engine.default_fixes() is engine.LEGACY_FIXES
    assert engine.FORWARD_FIXES is engine.R5_FIXES
    assert engine.Fixes() == engine.R5_FIXES  # Fixes() 的預設值不改（重驗、歸因表、測試把它當全開）
