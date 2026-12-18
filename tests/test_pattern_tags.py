"""出場規則用型態名稱對應：同一份設定下，回測結果要和改之前逐位相同。

tests/fixtures/backtest_baseline.json 是改之前（commit addecee）用同一段程式跑出來的：
每組的最後淨值、成交筆數和整份淨值曲線＋成交紀錄的 hash。拉回型態這輪改了定義、追高限制是新加的，
所以這裡不放拉回、並把追高限制關掉，只驗證「改成用名稱對應」本身沒有改變行為。
重新產生（只有在刻意改變行為時）：python tests/test_pattern_tags.py
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from synthetic import fake_universe  # noqa: E402

from twswing.analysis.panel import build_panel  # noqa: E402
from twswing.sim import engine as engine_mod  # noqa: E402
from twswing.sim.portfolios import Context, StrategyConfig, new_state, run_portfolio  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "backtest_baseline.json"
# 兩種順序：清單順序不同時，同一天符合好幾種型態的股票取第一個，出場均線跟著不同
KEPT = {"a": ["breakout", "revenue", "institutional", "momentum"],
        "b": ["momentum", "institutional", "revenue", "breakout"]}
PIDS = ["core_satellite", "breakout", "revenue"]


def _digest(curve, trades) -> str:
    rows = [[repr(float(v)) for v in curve.to_numpy()],
            [[t.date, t.sid, t.side, t.shares, repr(t.price), None if t.pnl is None else repr(t.pnl), repr(t.fee)]
             for t in trades]]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def scenario() -> dict:
    prices, inst, rev, info = fake_universe(40, start="2016-01-01")
    panel = build_panel(prices, None, inst, rev, info)
    base = StrategyConfig.load(Path(__file__).resolve().parents[1] / "config" / "strategy.json")
    out = {}
    for name, kept in KEPT.items():
        ctx = Context(panel, dataclasses.replace(base, kept=list(kept)))
        for pid in PIDS:
            for sm in ("close", "intraday"):
                curve, trades = run_portfolio(pid, ctx, new_state(pid, ctx), None, None, stop_mode=sm)
                out[f"{name}/{pid}/{sm}"] = {"final": repr(float(curve.iloc[-1])), "trades": len(trades),
                                             "sha": _digest(curve, trades)}
    return out


def test_same_results_as_before(monkeypatch):
    monkeypatch.setattr(engine_mod, "MAX_GAP_UP", None, raising=False)
    want = json.loads(FIXTURE.read_text(encoding="utf-8"))
    got = scenario()
    assert got.keys() == want.keys()
    for k in want:
        assert got[k] == want[k], k


if __name__ == "__main__":
    engine_mod.MAX_GAP_UP = None
    FIXTURE.write_text(json.dumps(scenario(), indent=1) + "\n", encoding="utf-8")
    print("寫入", FIXTURE)
