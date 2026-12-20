"""第五輪 1 月診斷（只寫，本機沒有資料庫不跑真資料）：合成資料上能跑完，輸出沒有任何績效欄位。"""

import pytest

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.research import r5_diagnostics as diag
from twswing.sim.portfolios import StrategyConfig


def test_runs_on_synthetic_data_without_performance_numbers():
    prices, inst, rev, info = fake_universe(15, start="2014-01-01")
    prices.loc[prices.sample(frac=0.003, random_state=2).index, "volume"] = 0  # 幾天零成交量
    info = info.assign(delisted_on=None)
    info.loc[info.index[3], "delisted_on"] = "2020-06-01"
    panel = build_panel(prices, None, inst, rev, info)
    out = diag.diagnostics(panel, StrategyConfig.load(), with_actions=set())
    assert set(out) >= {"f1", "f2", "f5", "odd_lot", "disposition"}
    assert out["f1"]["delisted_in_panel"] == 1 and set(out["f1"]) >= {"breakout", "core_satellite"}
    assert out["f2"]["zero_volume_stock_days"] > 0 and "entry_cells_breakout" in out["f2"]
    assert {"before", "after"} == set(out["odd_lot"]["breakout"])
    diag.check_no_performance(out)


def test_performance_fields_are_rejected():
    with pytest.raises(ValueError):
        diag.check_no_performance({"f1": [{"stock_id": "1234", "pnl": 3.0}]})
