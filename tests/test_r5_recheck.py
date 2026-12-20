"""第五輪 N1：照 config/r5_recheck_registration.json 用凍結參數重驗新高突破，(A)(B) 兩種都過才留，沒過就移除（不延期）。"""

import dataclasses
import json
import shutil
from pathlib import Path

import pytest

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.research import backtest as bt
from twswing.research import r5_recheck as r5
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES, Fixes
from twswing.sim.portfolios import StrategyConfig

ROOT = Path(__file__).resolve().parents[1]


def _panel(n):
    prices, inst, rev, info = fake_universe(n, start="2014-01-01")
    return build_panel(prices, None, inst, rev, info)


@pytest.fixture(scope="module")
def reg():
    return r5.load_registration()


@pytest.fixture(scope="module")
def result(reg):
    return r5.r5_recheck(_panel(15), StrategyConfig.load(), *reg, with_attribution=True, log=lambda m: None)


def test_registration_matches_program_and_config(reg):
    data, sha = reg
    p = r5.check_registration(data, StrategyConfig.load())
    assert p.to_dict() == StrategyConfig.load().patterns["breakout"].to_dict()
    c = r5.judge_costs(data)
    # 共識基本成本（跟法人重驗同一套）＋兩張委託各收最低手續費
    assert dataclasses.replace(c, odd_lot_separate_order=False) == bt.RECHECK_COSTS and c.odd_lot_separate_order
    assert len(sha) == 64


def test_registration_mismatch_refuses(reg, monkeypatch):
    data, _ = reg
    cfg = StrategyConfig.load()
    other = dataclasses.replace(cfg, patterns={"breakout": bt.PatternParams("breakout", 20, 0.1, (("n", 120), ("vol", 1.5)))})
    with pytest.raises(ValueError, match="參數"):
        r5.check_registration(data, other)
    with pytest.raises(ValueError, match="max_positions"):
        r5.check_registration(data, dataclasses.replace(cfg, max_positions=4))
    monkeypatch.setattr(bt, "OOS_MIN_PF", 1.0)
    with pytest.raises(ValueError, match="門檻"):
        r5.check_registration(data, cfg)


def test_decide_needs_both_fills():
    ok, bad = {"status": "paper", "reasons": ["過"]}, {"status": "removed", "reasons": ["前半獲利因子 1.04"]}
    assert r5.decide({"A": ok, "B": ok})[0] == "paper"
    status, why = r5.decide({"A": ok, "B": bad})
    assert status == "removed" and "成交 (B) 沒過" in why[0] and "不延期" in why[-1]


def test_result_shape(result, reg):
    assert result["registration"]["sha256"] == reg[1] and result["params"] == reg[0]["target"]["params"]
    assert set(result["fills"]) == {"A", "B"} and result["costs"]["commission_discount"] == 1.0
    for f in result["fills"].values():
        assert f["status"] in ("paper", "removed") and f["reasons"]
        assert "raw" in f["best"]["in_sample"] and "raw" in f["bench_0050"]["in_sample"]
    assert result["status"] == r5.decide(result["fills"])[0] == result["core_satellite"]
    assert {"delist_zero_A", "odd_lot_0.5%_B", "discount_0.6_A"} <= set(result["report_only"])
    names = [r["name"] for r in result["attribution"]]
    assert names[0] == "修正前" and names[-2:] == ["全部打開 (A)", "全部打開 (B)"] and len(names) == 8
    # 歸因表的「全部打開」跟判定用的是同一次跑法
    assert result["attribution"][-2]["in_sample"] == result["fills"]["A"]["best"]["in_sample"]
    assert result["attribution"][-1]["out_of_sample"] == result["fills"]["B"]["best"]["out_of_sample"]


def test_removal_is_written_to_config_and_never_reselected(tmp_path, monkeypatch):
    path = tmp_path / "strategy.json"
    shutil.copy(ROOT / "config" / "strategy.json", path)
    before = StrategyConfig.load(path)
    assert "removed_by_recheck" not in before.to_dict()  # 空的時候不寫：指紋不變
    fake = {"status": "removed", "pattern": "breakout", "generated_at": "2027-01-20T00:00:00+00:00",
            "registration": {"sha256": "x" * 64}}
    r5.apply_decision(fake, path)
    cfg = StrategyConfig.load(path)
    assert cfg.kept == [] and "breakout" not in cfg.patterns and "breakout" in cfg.removed_by_recheck
    assert "breakout" in json.loads(path.read_text(encoding="utf-8"))["removed_by_recheck"]
    assert cfg.fingerprint() != before.fingerprint()
    # 一般回測就算重新挑型態、重跑過關，也不能選回來
    monkeypatch.setattr(bt, "pattern_status", lambda *a, **k: ("paper", ["測試：過關"]))
    new, res = bt.run(_panel(15), cfg, log=lambda m: None, reselect_patterns=True)
    assert new.kept == [] and res["patterns"]["breakout"]["status"] == "removed"
    assert "重驗移除" in res["patterns"]["breakout"]["status_reasons"][0]
    with pytest.raises(ValueError):  # 移除後不能再拿同一份登記重驗
        r5.check_registration(r5.load_registration()[0], cfg)


def test_kept_decision_leaves_config_alone(tmp_path):
    path = tmp_path / "strategy.json"
    shutil.copy(ROOT / "config" / "strategy.json", path)
    text = path.read_text(encoding="utf-8")
    r5.apply_decision({"status": "paper", "pattern": "breakout"}, path)
    assert path.read_text(encoding="utf-8") == text


def test_freeze(tmp_path):
    out = tmp_path / "r5.json"
    assert r5.freeze_check(out, "a" * 64, False) is None
    out.write_text(json.dumps({"registration": {"sha256": "a" * 64}}), encoding="utf-8")
    assert "--force" in r5.freeze_check(out, "a" * 64, False) and r5.freeze_check(out, "a" * 64, True) is None
    assert "拒絕" in r5.freeze_check(out, "b" * 64, True)
    assert r5.main(["--db", str(tmp_path / "none.sqlite"), "--out", str(out)]) == 1  # 登記不同：還沒讀資料庫就拒絕


# ---------- 分析師程式審查必改 3：重驗明確用登記的修正開關（R5_FIXES），不靠 Fixes() 的預設值 ----------

def test_registered_fixes_must_match_r5_fixes(reg):
    data, _ = reg
    cfg = StrategyConfig.load()
    assert r5.check_fixes(data) == []
    assert R5_FIXES == Fixes(delist_exit=True, ma_traded_days=True, cash_floor=True)
    with pytest.raises(ValueError, match="F1"):
        r5.check_registration(data, cfg, fixes=LEGACY_FIXES)
    with pytest.raises(ValueError, match="F2"):
        r5.check_registration(data, cfg, fixes=dataclasses.replace(R5_FIXES, ma_traded_days=False))
    edited = json.loads(json.dumps(data))
    del edited["engine"]["fixes"]["F6"]  # 登記沒列 F6、程式卻打開 → 拒絕
    with pytest.raises(ValueError, match="F6"):
        r5.check_registration(edited, cfg)


def test_recheck_passes_registered_fixes_explicitly(reg, monkeypatch):
    seen_ctx, seen_bench = [], []
    real_ctx, real_bench = r5.Context, bt.bench_0050

    def spy_ctx(panel, cfg, fixes=None):
        seen_ctx.append(fixes)
        return real_ctx(panel, cfg, fixes)

    def spy_bench(*a, **k):
        seen_bench.append(k.get("fixes"))
        return real_bench(*a, **k)
    monkeypatch.setattr(r5, "Context", spy_ctx)
    monkeypatch.setattr(bt, "bench_0050", spy_bench)
    out = r5.r5_recheck(_panel(8), StrategyConfig.load(), *reg, with_attribution=False, log=lambda m: None)
    # 判定和只報告的部分：每一次都明確拿 R5_FIXES 這個常數（不是 None、也不是另外 new 一個 Fixes()）
    assert seen_ctx and all(f is R5_FIXES for f in seen_ctx)
    assert seen_bench and all(f is R5_FIXES for f in seen_bench)
    assert out["engine_fixes"] == R5_FIXES.to_dict()


def test_check_fixes_catches_switches_without_a_registered_code(reg, monkeypatch):
    # 第二次審查建議 2：引擎有開關但沒對到登記的修正代號（例如加了新開關、REG_FIX_FLAGS 沒補）要被抓到
    data, _ = reg
    monkeypatch.setattr(r5, "REG_FIX_FLAGS", {"F1": "delist_exit", "F2": "ma_traded_days"})
    problems = r5.check_fixes(data)
    assert any("cash_floor" in x and "沒有對到" in x for x in problems)
    with pytest.raises(ValueError, match="cash_floor"):
        r5.check_registration(data, StrategyConfig.load())


@pytest.mark.parametrize("fixes", [R5_FIXES, LEGACY_FIXES], ids=["r5", "legacy"])
def test_run_fill_fallback_bench_uses_ctx_fixes(reg, monkeypatch, fixes):
    # 第二次審查建議 2：run_fill 沒給 bench 時，0050 基準用 ctx.fixes（不靠 DEFAULT_FIXES／Fixes() 的預設）
    data, _ = reg
    seen = []
    real = bt.bench_0050

    def spy(*a, **k):
        seen.append(k.get("fixes"))
        return real(*a, **k)
    monkeypatch.setattr(bt, "bench_0050", spy)
    cfg = StrategyConfig.load()
    p = r5.check_registration(data, cfg)
    ctx = r5.Context(_panel(6), dataclasses.replace(cfg, kept=["breakout"]), fixes)
    r5.run_fill(ctx, p, r5.judge_costs(data), "open")
    assert seen == [fixes] and seen[0] is fixes


def test_attribution_all_on_rows_use_r5_fixes(result):
    for row in result["attribution"][-2:]:
        assert row["fixes"] == R5_FIXES.to_dict()
    assert result["attribution"][0]["fixes"] == LEGACY_FIXES.to_dict()


def test_fills_skipped_reported_per_fill(result):
    # 建議 6：每種成交選項報沒成交和只報告的次數（(B) 有幾次零股沒買）
    for k, f in result["fills"].items():
        fs = f["fills_skipped"]
        assert set(fs) == {"in_sample", "from_2015"}
        assert set(fs["in_sample"]) == {"skipped", "report_counts"} and set(fs["from_2015"]) == {"skipped", "report_counts"}
        assert all(isinstance(v, int) for v in fs["from_2015"]["skipped"].values())
    assert "buy_odd_after_hours_skip" not in result["fills"]["A"]["fills_skipped"]["from_2015"]["skipped"]
    assert "fills_skipped" in result["report_only"]["delist_zero_B"]
    assert len(result["known_biases"]) == 3 and "盤後零股" in result["known_biases"][0]


def test_load_excludes_removed_even_if_added_back_by_hand(tmp_path):
    # 建議 1：removed_by_recheck 有 breakout，但 kept／patterns 被人手動加回來：讀設定檔時還是排除
    # （網站每天的候選和模擬帳戶靠的就是這一層）
    d = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))
    assert "breakout" in d["kept"] and "breakout" in d["patterns"]
    d["removed_by_recheck"] = {"breakout": {"reason": "測試", "date": "2027-01-20"}}
    path = tmp_path / "strategy.json"
    path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    cfg = StrategyConfig.load(path)
    assert "breakout" not in cfg.kept and "breakout" not in cfg.patterns and "breakout" in cfg.removed_by_recheck


def test_status_registry_consistent_with_removed_by_recheck():
    # 建議 2：設定檔移除的型態，status.py 不能還登記成模擬實驗（核心加衛星跟著新高突破走）
    from twswing import status
    d = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))
    removed = d.get("removed_by_recheck") or {}
    assert r5.status_conflicts(removed, status.EXPERIMENTS, status.PORTFOLIO_STATUS) == []
    # 檢查本身：移除了卻沒改 status.py 會被抓到
    bad = r5.status_conflicts({"breakout": {}}, status.EXPERIMENTS, status.PORTFOLIO_STATUS)
    assert any("breakout" in x for x in bad) and any("core_satellite" in x for x in bad)
    ok = {k: v for k, v in status.EXPERIMENTS.items() if k not in ("breakout", "core_satellite")}
    assert r5.status_conflicts({"breakout": {}}, ok, {**status.PORTFOLIO_STATUS, "core_satellite": "removed"}) == []
