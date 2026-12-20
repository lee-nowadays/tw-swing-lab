"""第五輪引擎修正的回歸檢查：用 data/market 重跑 ETF 新買點、0050 一直抱、舊正二，還有 0050 基準，
跟 results/backtest.json 一字不差（預設行為下，引擎修正不能動到它們）。

results/backtest.json 是用完整資料庫跑的，資料到 2026-12-17；data/market 的 CSV 只到 12-16。
那一天這三組的淨值跟 12-16 一樣（已核對：補一天後整列一字不差），所以這裡補一列只有加權指數的 12-17
（ETF 沒有價格 → 淨值往前補），讓年化的天數對得上。12-17 收盤排的單沒有隔天，不影響任何數字。
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from twswing.analysis.panel import build_panel
from twswing.research import backtest as bt
from twswing.sim import engine
from twswing.sim.portfolios import Context, StrategyConfig, new_state, run_portfolio

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = json.loads((ROOT / "results" / "backtest.json").read_text(encoding="utf-8"))
ETF_GROUPS = ("etf", "hold_0050", "old_d6")


def market_panel():
    prices, actions = bt.load_market_csv()
    extra = prices[prices["stock_id"] == "TAIEX"].iloc[[-1]].copy()
    assert extra["date"].iloc[0] < PUBLISHED["data_through"]
    extra["date"] = PUBLISHED["data_through"]
    return build_panel(pd.concat([prices, extra], ignore_index=True), actions)


@pytest.fixture(scope="module")
def panel():
    return market_panel()


# 一般路徑的預設（engine.DEFAULT_FIXES）兩種都跑：現在的 LEGACY_FIXES（r5_recheck 判定前）和之後要切的 R5_FIXES。
# Context、bench_0050 都不給 fixes，走預設那條路（分析師程式審查第 3 點）
@pytest.fixture(scope="module", params=["LEGACY_FIXES", "R5_FIXES"])
def ctx(request, panel):
    mp = pytest.MonkeyPatch()
    mp.setattr(engine, "DEFAULT_FIXES", getattr(engine, request.param))
    c = Context(panel, StrategyConfig.load(ROOT / "config" / "strategy.json"))
    assert c.fixes is getattr(engine, request.param)
    yield c
    mp.undo()


def rerun(pid: str, ctx: Context) -> dict:
    skipped: dict = {}
    curve, trades = run_portfolio(pid, ctx, new_state(pid, ctx), bt.IS_START, None, stats=skipped)
    return {**bt.period_stats(curve, trades), "monthly": bt.monthly(curve), "fills_skipped": skipped}


@pytest.mark.parametrize("pid", ETF_GROUPS)
def test_etf_groups_match_published_exactly(pid, ctx):
    pub = next(p for p in PUBLISHED["portfolios"] if p["id"] == pid)
    got = rerun(pid, ctx)
    for key, value in got.items():
        assert value == pub[key], (pid, key)


def test_bench_0050_matches_published_exactly(ctx):
    assert bt.bench_0050(ctx.panel) == PUBLISHED["bench_0050"]

