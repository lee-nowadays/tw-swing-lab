"""整套回測（合成資料）：型態狀態、kept 只放實際下單的、ETF 規則凍結、停損太遠的對照組。"""

import dataclasses

import pytest

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.research import backtest as bt
from twswing.sim.portfolios import StrategyConfig


def _panel(n):
    prices, inst, rev, info = fake_universe(n, start="2014-01-01")
    return build_panel(prices, None, inst, rev, info)


@pytest.fixture(scope="module")
def result():
    cfg = StrategyConfig.load()
    cfg = dataclasses.replace(cfg, etf_rule=dataclasses.replace(cfg.etf_rule, n=150))  # 刻意不是樣本內最好的那條
    before = cfg.etf_rule.to_dict()
    cfg, res = bt.run(_panel(40), cfg, log=lambda m: None)
    return before, cfg, res


def test_status_and_kept(result):
    _, cfg, res = result
    pats = res["patterns"]
    assert all(p["status"] in ("live", "watch", "out") and p["status_reasons"] for p in pats.values())
    assert cfg.kept == [k for k, p in pats.items() if p["status"] == "live"]
    assert pats["pullback"]["status"] == "watch"
    for p in pats.values():
        assert p["cost_stress"]["slippage"] == bt.STRESS_SLIPPAGE and "cagr" in p["out_of_sample_continuous"]
    assert res["known_biases"] and "out_of_sample_continuous" in res["bench_0050"]


def test_etf_rule_frozen(result):
    before, cfg, res = result
    assert cfg.etf_rule.to_dict() == before and res["etf_frozen"]
    assert res["selection"]["choices"]["etf_rule"].startswith("凍結")


def test_stop_capped_variants_reported(result):
    _, cfg, res = result
    rows = {(r["id"], r["skip_if_stop_capped"]): r for r in res["stop_capped_variants"]}
    assert set(rows) == {("core_satellite", False), ("core_satellite", True), ("revenue", False), ("revenue", True)}
    assert rows[("revenue", True)]["fills_skipped"].get("buy_stop_too_far", 0) > 0
    assert "buy_stop_too_far" not in rows[("revenue", False)]["fills_skipped"]
    assert cfg.skip_if_stop_capped is False
    # 關掉的那組和組合表裡的同一組數字一樣
    port = {p["id"]: p for p in res["portfolios"]}
    assert rows[("core_satellite", False)]["all"] == port["core_satellite"]["all"]


def test_no_live_pattern_leaves_stock_sleeve_in_cash(monkeypatch):
    monkeypatch.setattr(bt, "pattern_status", lambda *a, **k: ("watch", ["測試：全部觀察"]))
    cfg, res = bt.run(_panel(20), StrategyConfig.load(), log=lambda m: None)
    assert cfg.kept == [] and all(p["status"] == "watch" for p in res["patterns"].values())
    core = next(p for p in res["portfolios"] if p["id"] == "core_satellite")
    assert core["all"]["trades"] >= 0 and "light_compare" not in res
