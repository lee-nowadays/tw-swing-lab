"""分析師第二次程式審查必改：法人重驗（backtest --recheck）明確用 R5_FIXES，不走 DEFAULT_FIXES；
建議 3：另跑一次 LEGACY_FIXES 只報告，跟移除時的數字放在一起。"""

import pytest

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.research import backtest as bt
from twswing.sim import engine
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES
from twswing.sim.portfolios import StrategyConfig


@pytest.fixture(scope="module")
def panel():
    prices, inst, rev, info = fake_universe(12, start="2014-01-01")
    return build_panel(prices, None, inst, rev, info)


def _spy(monkeypatch):
    seen = {"ctx": [], "bench": [], "engine": [], "engine_costs": [], "portfolio": [], "portfolio_costs": []}
    real_ctx, real_bench, real_eng, real_port = bt.Context, bt.bench_0050, bt.engine_for, bt.run_portfolio

    def spy_ctx(panel, cfg, fixes=None):
        seen["ctx"].append(fixes)
        return real_ctx(panel, cfg, fixes)

    def spy_bench(*a, **k):
        seen["bench"].append(k.get("fixes"))
        return real_bench(*a, **k)

    def spy_eng(ctx, strat, costs=None, **kw):
        seen["engine"].append((ctx.fixes, costs.slippage if costs else None))
        seen["engine_costs"].append((ctx.fixes, costs))
        return real_eng(ctx, strat, costs=costs, **kw)

    def spy_port(pid, ctx, *a, **k):
        seen["portfolio"].append(ctx.fixes)
        seen["portfolio_costs"].append(k.get("costs"))
        return real_port(pid, ctx, *a, **k)
    monkeypatch.setattr(bt, "Context", spy_ctx)
    monkeypatch.setattr(bt, "bench_0050", spy_bench)
    monkeypatch.setattr(bt, "engine_for", spy_eng)
    monkeypatch.setattr(bt, "run_portfolio", spy_port)
    return seen


@pytest.mark.parametrize("default", [LEGACY_FIXES, R5_FIXES], ids=["default_legacy", "default_r5"])
def test_recheck_uses_r5_fixes_whatever_the_default(panel, monkeypatch, default):
    # r5 判定前（DEFAULT = LEGACY）和判定後（DEFAULT = R5）跑，判定用的引擎都一樣是 R5_FIXES
    monkeypatch.setattr(engine, "DEFAULT_FIXES", default)
    seen = _spy(monkeypatch)
    out = bt.recheck(panel, StrategyConfig.load(), ["institutional"], log=lambda m: None, legacy_report=False)
    assert seen["ctx"] and all(f is R5_FIXES for f in seen["ctx"])  # 明確拿常數，不是 None、也不是另外 new 一個
    assert seen["bench"] and all(f is R5_FIXES for f in seen["bench"])
    assert seen["engine"] and all(f is R5_FIXES for f, _ in seen["engine"])  # 含壓力測試和只報告的 0.5%
    assert {s for _, s in seen["engine"]} >= {bt.STRESS_SLIPPAGE, bt.RECHECK_EXTRA_SLIPPAGE}
    assert seen["portfolio"] and all(f is R5_FIXES for f in seen["portfolio"])
    r = out["institutional"]
    assert r["engine_fixes"] == R5_FIXES.to_dict() and "legacy_engine_report_only" not in r


@pytest.mark.parametrize("default", [LEGACY_FIXES, R5_FIXES], ids=["default_legacy", "default_r5"])
def test_legacy_report_only_runs_beside_the_judgement(panel, monkeypatch, default):
    monkeypatch.setattr(engine, "DEFAULT_FIXES", default)
    seen = _spy(monkeypatch)
    out = bt.recheck(panel, StrategyConfig.load(), ["institutional"], log=lambda m: None)
    assert seen["ctx"] == [R5_FIXES, LEGACY_FIXES] and all(f is R5_FIXES for f in seen["bench"])
    # 壓力測試、只報告的 0.5% 只用判定的引擎；LEGACY 只跑基本成本的那幾段
    assert all(f is R5_FIXES for f, s in seen["engine"] if s != bt.RECHECK_COSTS.slippage)
    assert sum(f is LEGACY_FIXES for f, _ in seen["engine"]) == 2 and seen["portfolio"] == [R5_FIXES, LEGACY_FIXES]
    # LEGACY 只換引擎開關：成本跟判定同一套 RECHECK_COSTS（差異只來自引擎）
    assert all(c == bt.RECHECK_COSTS for f, c in seen["engine_costs"] if f is LEGACY_FIXES)
    assert seen["portfolio_costs"] == [bt.RECHECK_COSTS, bt.RECHECK_COSTS]
    r = out["institutional"]
    assert r["engine_fixes"] == R5_FIXES.to_dict()
    leg = r["legacy_engine_report_only"]
    assert leg["engine_fixes"] == LEGACY_FIXES.to_dict() and leg["costs"] == r["costs"]
    assert {"in_sample", "in_sample_halves", "out_of_sample", "out_of_sample_continuous"} <= set(leg)
    assert "只報告" in leg["note"] and "status" not in leg and "checks" not in leg  # 不參與判定
    snap = r["removal_snapshot"]
    assert snap == bt.RECHECK_REMOVAL_SNAPSHOT["institutional"] and "71f37e7" in snap["source"]


def test_legacy_report_does_not_change_the_judgement(panel):
    cfg = StrategyConfig.load()
    a = bt.recheck(panel, cfg, ["institutional"], log=lambda m: None)["institutional"]
    b = bt.recheck(panel, cfg, ["institutional"], log=lambda m: None, legacy_report=False)["institutional"]
    for k in ("status", "status_reasons", "checks", "best", "out_of_sample_continuous", "cost_stress", "bench_0050"):
        assert a[k] == b[k]


def test_recheck_engine_constants():
    assert bt.RECHECK_FIXES is R5_FIXES and bt.RECHECK_LEGACY_REPORT_FIXES is LEGACY_FIXES
    assert bt.RECHECK_REMOVAL_SNAPSHOT["institutional"]["in_sample"]["trades"] == 261


def test_legacy_report_fields_come_from_the_legacy_run(panel, monkeypatch):
    # 分析師第三次審查建議 1：LEGACY 只報告那組的四個欄位真的取自 LEGACY 那次 _recheck_runs，不是抄 R5 那組。
    # LEGACY 那次回傳記號值（合成資料上兩組可能剛好一樣，比數字分不出來）；判定那組照常跑
    real = bt._recheck_runs
    mark = {"in_sample": "L-is", "in_sample_halves": "L-halves", "out_of_sample": "L-oos"}
    calls = []

    def spy(ctx, key, p, costs):
        calls.append(ctx.fixes)
        if ctx.fixes is LEGACY_FIXES:
            return dict(mark, params=p.to_dict()), "L-continuous"
        return real(ctx, key, p, costs)
    monkeypatch.setattr(bt, "_recheck_runs", spy)
    r = bt.recheck(panel, StrategyConfig.load(), ["institutional"], log=lambda m: None)["institutional"]
    assert calls == [R5_FIXES, LEGACY_FIXES]
    leg = r["legacy_engine_report_only"]
    assert {k: leg[k] for k in mark} == mark and leg["out_of_sample_continuous"] == "L-continuous"
    # 判定那組沒被記號值碰到
    assert all(r["best"][k] != v for k, v in mark.items()) and r["out_of_sample_continuous"] != "L-continuous"
