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
    assert "seventy" not in plans() and set(plans()) == {"stocks", "half", "all", "early", "hold0050"}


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


def test_every_status_id_has_bucket():
    """帳戶架構 M1：每個有狀態的 id 都歸長期或量化；分類看規則本身。"""
    from twswing.status import BUCKET, BUCKET_NAMES, EXPERIMENTS, PORTFOLIO_STATUS, REMOVED_REFERENCE, bucket
    assert BUCKET_NAMES == {"long": "長期", "quant": "量化"}
    ids = set(PORTFOLIO_STATUS) | set(EXPERIMENTS) | set(REMOVED_PATTERNS) | set(REMOVED_REFERENCE)
    ids |= {d.id for d in portfolio_defs()} | {d.id for d in portfolio_defs(True)}
    ids |= {"qqq_200ma", "spy_bh", "qqq_bh", "s4", "u1"}  # 美股回測的 id、1 月的研究
    missing = sorted(i for i in ids if bucket(i) is None)
    assert missing == []
    assert set(BUCKET.values()) <= set(BUCKET_NAMES)
    # 擇時（依價格／指標改變曝險）一律量化；固定持有是長期
    for k in ("etf", "qqq_200ma", "core_satellite", "breakout", "qld_vol", "old_d6", "u1"):
        assert bucket(k) == "quant", k
    for k in ("hold_0050", "spy_bh", "qqq_bh"):
        assert bucket(k) == "long", k


def test_us_backtest_ids_have_bucket():
    import json
    from pathlib import Path
    from twswing.status import bucket
    p = Path(__file__).resolve().parents[1] / "results" / "us_backtest.json"
    if not p.exists():
        return
    ids = [s["id"] for s in json.loads(p.read_text())["strategies"]]
    assert ids and all(bucket(i) for i in ids)
