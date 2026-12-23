"""1 月重新驗證的比較表（scripts/compare_backtest.py）。"""

import copy
import json
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CMP = runpy.run_path(str(ROOT / "scripts" / "compare_backtest.py"))
REAL = json.loads((ROOT / "results" / "backtest.json").read_text(encoding="utf-8"))


def test_same_file_stands():
    text, ok = CMP["compare"](REAL, REAL)
    assert ok and "結論：站得住" in text and "ETF 新買點" in text and "0050 一直抱" in text


def test_worse_live_sharpe_or_changed_config_flags():
    new = copy.deepcopy(REAL)
    for p in new["portfolios"]:
        if p["status"] == "live":
            p["all"]["sharpe"] = 0.1
    new["config"]["max_positions"] = 99
    text, ok = CMP["compare"](REAL, new)
    assert not ok and "max_positions" in text and "低於一直拿 0050" in text
