"""策略狀態（第三輪）：四種狀態、模擬實驗期限、移除清單、舊結果的狀態換算。"""

from twswing.analysis.patterns import PATTERNS, active_patterns
from twswing.sim.paper import plans
from twswing.sim.portfolios import portfolio_defs, with_drawdown
from twswing.status import (
    REMOVED_PATTERNS, STATUS_NAMES, add_months, experiment, normalize_pattern_status, portfolio_status,
)


def test_four_statuses_no_watch():
    assert STATUS_NAMES == {"live": "實際下單", "paper": "模擬實驗", "benchmark": "基準", "removed": "移除"}


def test_experiment_deadline_is_six_months():
    for k in ("breakout", "core_satellite", "qld_vol"):
        assert experiment(k) == {"since": "2026-12-18", "until": "2027-06-18", "months": 6}
    assert experiment("etf") is None and experiment("") is None
    assert add_months("2026-08-31", 6) == "2027-02-28" and add_months("2026-12-18", 1) == "2027-01-18"


def test_removed_patterns_not_computed():
    assert set(REMOVED_PATTERNS) == {"vcp", "pullback", "momentum", "revenue", "institutional"}
    assert set(REMOVED_PATTERNS) <= set(PATTERNS)  # 程式留著給重驗
    assert active_patterns() == ["breakout"]
    ids = [d.id for d in portfolio_defs()]
    assert ids == ["etf", "core_satellite", "breakout", "hold_0050", "old_d6"]
    assert "seventy" not in plans() and set(plans()) == {"stocks", "half", "all", "hold0050"}


def test_old_statuses_are_mapped():
    assert normalize_pattern_status("breakout", "live") == "paper"  # 登記成模擬實驗
    assert normalize_pattern_status("breakout", None, kept=True) == "paper"
    assert normalize_pattern_status("revenue", "live") == "removed"  # 移除清單
    assert normalize_pattern_status("x", "watch") == normalize_pattern_status("x", "out") == "removed"
    assert normalize_pattern_status("x", None, kept=True) == "live"
    assert portfolio_status("hold_0050") == "benchmark" and portfolio_status("etf") == "live"
    assert portfolio_status("breakout", {"breakout": "paper"}) == "paper"


def test_description_light_and_drawdown():
    d = next(x for x in portfolio_defs() if x.id == "breakout").description
    assert "不看大盤燈號" in d and "最多 5 檔，看大盤燈號" not in d
    assert "照大盤燈號" in next(x for x in portfolio_defs(True) if x.id == "breakout").description
    assert with_drawdown(d, {"max_drawdown": -0.6568}).endswith("單獨照做最大跌幅約 −66%")
    once = with_drawdown(d, {"max_drawdown": -0.5})
    assert with_drawdown(d, None) == d and with_drawdown(once, {"max_drawdown": -0.6}) == once


def test_removed_params_kept_for_recheck_and_held_stocks():
    from twswing.status import REMOVED_PATTERN_PARAMS
    assert set(REMOVED_PATTERN_PARAMS) == set(REMOVED_PATTERNS)
    assert REMOVED_PATTERN_PARAMS["institutional"]["opts"] == {"days": 3, "who": "trust"}
    assert REMOVED_PATTERN_PARAMS["revenue"]["trail_ma"] == 20 and REMOVED_PATTERN_PARAMS["vcp"]["trail_ma"] == 50
