"""整套回測（合成資料）：型態狀態（模擬實驗／移除）、移除的型態不再選、ETF 規則凍結、停損太遠的對照組、重驗。"""

import dataclasses

import pytest

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.research import backtest as bt
from twswing.sim.portfolios import StrategyConfig
from twswing.status import REMOVED_PATTERNS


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
    # 移除的五種型態不再選、不再報告，設定檔也拿掉；剩下的只有模擬實驗或移除兩種結果
    assert list(pats) == ["breakout"] and not set(cfg.patterns) & set(REMOVED_PATTERNS)
    assert all(p["status"] in ("paper", "removed") and p["status_reasons"] for p in pats.values())
    assert cfg.kept == ["breakout"] and pats["breakout"]["status"] == "paper"  # 設定檔凍結：沿用，標模擬實驗
    assert pats["breakout"]["experiment"] == {"since": "2026-12-18", "until": "2027-06-18", "months": 6}
    for p in pats.values():
        assert p["cost_stress"]["slippage"] == bt.STRESS_SLIPPAGE and "cagr" in p["out_of_sample_continuous"]
    assert res["known_biases"] and "out_of_sample_continuous" in res["bench_0050"]
    # 第五輪 F7：判定用的數字都帶不四捨五入的 raw
    best = pats["breakout"]["best"]
    assert "raw" in best["in_sample"] and "raw" in best["out_of_sample"] and "raw" in best["in_sample_halves"]["first"]
    assert "raw" in res["bench_0050"]["in_sample"] and "raw" in pats["breakout"]["out_of_sample_continuous"]
    assert "raw" in pats["breakout"]["cost_stress"]["in_sample"]


def test_portfolios_drop_removed_patterns(result):
    _, cfg, res = result
    port = {p["id"]: p for p in res["portfolios"]}
    assert set(port) == {"etf", "core_satellite", "breakout", "hold_0050", "old_d6"}
    assert port["etf"]["status"] == "live" and port["core_satellite"]["status"] == "paper"
    assert port["hold_0050"]["status"] == port["old_d6"]["status"] == "benchmark"
    assert port["breakout"]["status"] == "paper" and port["core_satellite"]["experiment"]["until"] == "2027-06-18"
    # 單一型態組合的說明：不看大盤燈號（設定檔預設），最大跌幅從這次回測讀
    b = port["breakout"]
    assert "最多 5 檔，看大盤燈號" not in b["description"] and "不看大盤燈號" in b["description"]
    assert f"單獨照做最大跌幅約 −{abs(b['all']['max_drawdown']):.0%}" in b["description"]
    assert set(res["removed_patterns"]) == set(REMOVED_PATTERNS) and "qld_vol" in res["experiments"]


def test_etf_rule_frozen(result):
    before, cfg, res = result
    assert cfg.etf_rule.to_dict() == before and res["etf_frozen"]
    assert res["selection"]["choices"]["etf_rule"].startswith("凍結")


def test_stop_capped_variants_reported(result):
    _, cfg, res = result
    rows = {(r["id"], r["skip_if_stop_capped"]): r for r in res["stop_capped_variants"]}
    assert set(rows) == {("core_satellite", False), ("core_satellite", True), ("breakout", False), ("breakout", True)}
    # 打開時在選股就跳過（格子讓給下一檔），所以不會出現「排了單又不買」
    assert all("buy_stop_too_far" not in r["fills_skipped"] for r in rows.values())
    assert cfg.skip_if_stop_capped is False
    # 關掉的那組和組合表裡的同一組數字一樣
    port = {p["id"]: p for p in res["portfolios"]}
    assert rows[("core_satellite", False)]["all"] == port["core_satellite"]["all"]


def test_no_paper_pattern_leaves_stock_sleeve_in_cash(monkeypatch):
    monkeypatch.setattr(bt, "pattern_status", lambda *a, **k: ("removed", ["測試：全部移除"]))
    cfg, res = bt.run(_panel(20), StrategyConfig.load(), log=lambda m: None, reselect_patterns=True)
    assert cfg.kept == [] and all(p["status"] == "removed" for p in res["patterns"].values())
    core = next(p for p in res["portfolios"] if p["id"] == "core_satellite")
    assert core["all"]["trades"] >= 0 and "light_compare" not in res


def test_patterns_frozen_by_default(monkeypatch):
    # 重跑判斷全部移除，但設定檔已有模擬實驗中的型態：沿用設定檔的型態和參數，只報告重跑後的判斷
    monkeypatch.setattr(bt, "pattern_status", lambda *a, **k: ("removed", ["測試：全部移除"]))
    before = StrategyConfig.load()
    assert before.kept
    cfg, res = bt.run(_panel(20), StrategyConfig.load(), log=lambda m: None)
    assert cfg.kept == before.kept and res["patterns_frozen"]
    assert {k: v.to_dict() for k, v in cfg.patterns.items()} == {k: v.to_dict() for k, v in before.patterns.items()}
    for k, p in res["patterns"].items():
        assert p["searched_status"] == "removed"
        assert p["status"] == ("paper" if k in before.kept else "removed") and p["kept"] == (k in before.kept)
        assert any("重跑後的判斷是「移除」" in r for r in p["status_reasons"])


def test_old_config_with_removed_patterns_is_cleaned(monkeypatch):
    # 舊設定檔還有移除的型態（甚至在 kept 裡）：回測不選它、不跑它，寫回去的設定檔也拿掉
    cfg = StrategyConfig.load()
    old = dataclasses.replace(cfg, patterns={**cfg.patterns, "revenue": bt.RECHECK_PARAMS["institutional"]},
                              kept=["breakout", "revenue"])
    new, res = bt.run(_panel(20), old, log=lambda m: None)
    assert new.kept == ["breakout"] and "revenue" not in new.patterns and "revenue" not in res["patterns"]
    assert "revenue" not in {p["id"] for p in res["portfolios"]}


def test_recheck_institutional_with_same_params():
    out = bt.recheck(_panel(20), StrategyConfig.load(), ["institutional"], log=lambda m: None)
    r = out["institutional"]
    assert r["best"]["params"] == bt.RECHECK_PARAMS["institutional"].to_dict()
    assert r["status"] in ("paper", "removed") and r["status_reasons"] and "cagr" in r["out_of_sample_continuous"]
    # 判準是共識版（E3a＋兩種樣本外 E6＋E4），手續費不打折；判定跟逐條檢查一致
    assert r["costs"]["commission_discount"] == 1.0
    assert {"e3a_pf", "e3a_sharpe", "e3a_trades", "e4_stress_pf"} <= set(r["checks"])
    assert (r["status"] == "paper") == all(c["pass"] for c in r["checks"].values())
    assert "raw" in r["best"]["in_sample"] and "raw" in r["bench_0050"]["in_sample"]
    assert r["cost_extra_report_only"]["slippage"] == 0.005
    with pytest.raises(ValueError):
        bt.recheck(_panel(20), StrategyConfig.load(), ["vcp"], log=lambda m: None)
