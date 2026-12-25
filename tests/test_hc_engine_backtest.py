"""整套回測重跑：型態參數凍結時，組合表那一列要用設定檔凍結的參數，不是這次搜尋挑到的（合成資料）。"""

import dataclasses

import pytest

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import PatternParams
from twswing.research import backtest as bt
from twswing.sim.portfolios import Context, StrategyConfig, new_state, run_portfolio


@pytest.fixture(scope="module")
def panel():
    prices, inst, rev, info = fake_universe(16, start="2014-06-01")
    return build_panel(prices, None, inst, rev, info)


def _with_n(params, n):
    d = params.to_dict()
    return PatternParams.from_dict({**d, "opts": {**d["opts"], "n": n}})


def _run(panel, monkeypatch, n, cfg=None):
    """搜尋只剩一組參數（n 日新高），其他跟這個測試無關的表不跑。"""
    cfg = cfg or StrategyConfig.load()
    only = _with_n(StrategyConfig.load().patterns["breakout"], n)
    monkeypatch.setattr(bt, "grid", lambda pattern: [only])
    monkeypatch.setattr(bt, "search_etf", lambda p, r: (cfg.etf_rule, []))
    for name in ("core_satellite_variants", "stop_capped_variants", "light_compare"):
        monkeypatch.setattr(bt, name, lambda *a, **k: [])
    out, res = bt.run(panel, cfg, log=lambda m: None)
    return out, res, next(p for p in res["portfolios"] if p["id"] == "breakout")


def _alone(panel, params):
    ctx = Context(panel, dataclasses.replace(StrategyConfig.load(), patterns={"breakout": params}))
    return bt.period_stats(*run_portfolio("breakout", ctx, new_state("breakout", ctx), bt.IS_START, None))


def test_frozen_pattern_row_uses_frozen_params(panel, monkeypatch):
    frozen = StrategyConfig.load().patterns["breakout"]
    n = 120 if frozen.to_dict()["opts"]["n"] != 120 else 60
    cfg, res, row = _run(panel, monkeypatch, n)
    assert cfg.patterns["breakout"].to_dict() == frozen.to_dict()
    want = _alone(panel, frozen)
    assert {k: row[k] for k in want} == want
    assert f"單獨照做最大跌幅約 −{abs(want['all']['max_drawdown']):.0%}" in row["description"]
    # 型態表照樣報告這次搜尋挑到的那組，兩組不同時另外列出凍結的參數
    best = res["patterns"]["breakout"]
    assert best["best"]["params"]["opts"]["n"] == n and best["frozen_params"] == frozen.to_dict()
    assert _alone(panel, _with_n(frozen, n)) != want  # 兩組的數字真的不同


def test_pattern_removed_by_recheck_still_reports(panel, monkeypatch):
    # 重驗移除的型態設定檔裡沒有參數可用：那一列照舊用搜尋的那組，不能壞掉
    cfg = dataclasses.replace(StrategyConfig.load(), removed_by_recheck={"breakout": {"reason": "測試"}})
    out, res, row = _run(panel, monkeypatch, 120, cfg)
    assert "breakout" not in out.patterns and row["status"] == "removed" and row["all"]["trades"] >= 0
