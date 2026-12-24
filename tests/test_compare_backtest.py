"""1 月重新驗證的比較表（scripts/compare_backtest.py）：只看樣本外（2022 年以後）。"""

import copy
import json
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CMP = runpy.run_path(str(ROOT / "scripts" / "compare_backtest.py"))
REAL = json.loads((ROOT / "results" / "backtest.json").read_text(encoding="utf-8"))


def _live(d):
    return next(p for p in d["portfolios"] if p["status"] == "live")


def test_judged_on_out_of_sample_not_full_period():
    # 凍結的結果：ETF 新買點全期夏普 0.98 > 0050 的 0.94，但樣本外 0.90 < 0050 的 0.95 → 要人看
    text, ok = CMP["compare"](REAL, REAL)
    assert not ok and "樣本外夏普" in text and all(p["name"] in text for p in REAL["portfolios"] if p["id"] in ("etf", "hold_0050"))


def test_stands_when_out_of_sample_beats_0050_and_config_same():
    new = copy.deepcopy(REAL)
    _live(new)["out_of_sample"]["sharpe"] = 1.2
    text, ok = CMP["compare"](REAL, new)
    assert ok and "結論：站得住" in text


def test_changed_config_flags():
    new = copy.deepcopy(REAL)
    _live(new)["out_of_sample"]["sharpe"] = 1.2
    new["config"]["max_positions"] = 99
    text, ok = CMP["compare"](REAL, new)
    assert not ok and "max_positions" in text
