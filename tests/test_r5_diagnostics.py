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


def test_delisted_but_priced_lists_stocks_still_trading_after_delisting_date():
    prices, inst, rev, info = fake_universe(6, start="2019-01-01")
    info = info.assign(delisted_on=None)
    last = str(prices["date"].max())[:10]
    info.loc[info.index[1], "delisted_on"] = "2020-06-01"  # 之後還有價格
    info.loc[info.index[2], "delisted_on"] = "2099-01-01"  # 之後沒有價格
    panel = build_panel(prices, None, inst, rev, info)
    rows = diag.delisted_but_priced(panel)
    assert [r["delisted_on"] for r in rows] == ["2020-06-01"]
    assert rows[0]["first_priced_on_or_after"] >= "2020-06-01" and rows[0]["last_priced"] <= last
    assert rows[0]["priced_days_on_or_after"] > 0
    diag.check_no_performance(rows)


def test_delisted_but_priced_counts_the_delisting_day_itself():
    # 第二次審查建議 2：只在下市日當天還有價格（之後沒有）的股票也要列出來（F1 對它不強制出場）
    prices, inst, rev, info = fake_universe(6, start="2019-01-01")
    sid = sorted(info["stock_id"])[1]
    day = "2020-06-01"
    d = sorted(prices.loc[(prices["stock_id"] == sid) & (prices["date"].astype(str).str[:10] >= day), "date"])[0]
    d = str(d)[:10]
    prices = prices[~((prices["stock_id"] == sid) & (prices["date"].astype(str).str[:10] > d))]
    info = info.assign(delisted_on=None)
    info.loc[info["stock_id"] == sid, "delisted_on"] = d  # 下市日當天有價格、之後沒有
    rows = diag.delisted_but_priced(build_panel(prices, None, inst, rev, info))
    assert [(r["stock_id"], r["delisted_on"], r["priced_days_on_or_after"]) for r in rows] == [(sid, d, 1)]
    assert rows[0]["first_priced_on_or_after"] == rows[0]["last_priced"] == d


def test_diagnostics_pass_fixes_explicitly(monkeypatch):
    # 分析師程式審查必改 3：診斷的「修正前／修正後」都明確用 LEGACY_FIXES／R5_FIXES，不靠 Fixes() 的預設值
    from twswing.sim.engine import LEGACY_FIXES, R5_FIXES
    seen = []
    real = diag.Context

    def spy(panel, cfg, fixes=None):
        seen.append(fixes)
        return real(panel, cfg, fixes)
    monkeypatch.setattr(diag, "Context", spy)
    prices, inst, rev, info = fake_universe(8, start="2014-01-01")
    panel = build_panel(prices, None, inst, rev, info.assign(delisted_on=None))
    out = diag.diagnostics(panel, StrategyConfig.load(), with_actions=set())
    assert seen and all(f is LEGACY_FIXES or f is R5_FIXES for f in seen) and any(f is R5_FIXES for f in seen)
    assert out["engine_fixes"] == {"legacy": LEGACY_FIXES.to_dict(), "fixed": R5_FIXES.to_dict()}


def test_f5_filter_counts_only_dividends_and_capital_reductions():
    # 建議 5：只有分割紀錄、沒有股利資料的股票不能被當成「有除權息資料」而漏掉
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE corporate_actions (stock_id TEXT, date TEXT, kind TEXT, before_price REAL, after_price REAL)")
    conn.executemany("INSERT INTO corporate_actions VALUES (?, ?, ?, 1, 1)",
                     [("1101", "2020-07-01", "dividend"), ("2002", "2020-07-01", "capital_reduction"),
                      ("3003", "2020-07-01", "split")])
    assert diag.actions_stocks(conn) == {"1101", "2002"}
