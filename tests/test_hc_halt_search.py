"""回測的 ETF 規則搜尋和配法比較：換檔那天要賣的那檔停牌，恢復交易後錢要整筆換過去，不能擺在現金。價格都是編的。"""

import json
from pathlib import Path

import pandas as pd
import pytest

from twswing.analysis.etf import EtfRule
from twswing.analysis.panel import build_panel
from twswing.research import allocations
from twswing.research import backtest as bt

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
ACOLS = ["stock_id", "date", "kind", "before_price", "after_price"]
X = 300  # 這天收盤規則轉向
ROOT = Path(__file__).resolve().parents[1]


def _panel(old: str, new: str, halt: bool):
    """X 收盤後規則要從 old 換成 new；old 隔天起停牌 5 天，恢復那天一股拆四股。new 在恢復交易之後才從 30 漲到 60。"""
    days = pd.bdate_range("2021-06-01", periods=600).strftime("%Y-%m-%d").tolist()
    up = new == "00631L"
    rows = []
    for i, d in enumerate(days):
        m = 20000.0 if (i < X) == up or i < 30 else 21000.0  # 換回 0050 那組：先漲上去，X 再跌下來
        a = 200.0 if i < X + 6 else 50.0
        b = 30.0 + 30.0 * min(max(i - X - 10, 0) / 100, 1)
        rows.append(("TAIEX", d, m, m, m, m, 1, 1))
        if not (halt and X + 1 <= i <= X + 5):
            rows.append((old, d, a, a, a, a, 1e7, 1e9))
        rows.append((new, d, b, b, b, b, 1e7, 1e9))
    acts = pd.DataFrame([(old, days[X + 6], "split", 200.0, 50.0)], columns=ACOLS)
    return build_panel(pd.DataFrame(rows, columns=COLS), acts)


def _search(monkeypatch, panel, rule):
    monkeypatch.setattr(bt, "ETF_GRID", lambda: [rule])
    _, rows = bt.search_etf(panel, pd.DataFrame({"score": 50.0}, index=panel.dates))
    return next(r for r in rows if r["rule"] == rule.to_dict())


@pytest.mark.parametrize("old,new", [("0050", "00631L"), ("00631L", "0050")])
def test_search_row_moves_all_money_after_halt(monkeypatch, old, new):
    rule = EtfRule("ma", n=10, band=0.02, off="0050")
    halted = _search(monkeypatch, _panel(old, new, True), rule)["out_of_sample"]
    normal = _search(monkeypatch, _panel(old, new, False), rule)["out_of_sample"]
    # 停牌那幾天兩檔的價格都沒動，晚幾天換結果要一樣：新的那檔漲一倍
    assert halted == normal and halted["total_return"] == pytest.approx(1.0, abs=0.02)


@pytest.mark.parametrize("pid", ["all", "half", "seventy"])
def test_plan_curve_moves_all_money_after_halt(pid):
    rule, plan = EtfRule("ma", n=10, band=0.02, off="0050"), allocations.PLANS[pid]
    halted, normal = (allocations.plan_curve(_panel("0050", "00631L", h), rule, plan["parts"], plan["rebalance"])
                      for h in (True, False))
    assert halted.iloc[-1] == pytest.approx(normal.iloc[-1], rel=1e-9)


def test_published_etf_group_never_met_a_halted_sell():
    """組合表的 ETF 換檔規則（和模擬組合）沒開「賣不掉就先不買」。公布的這份從來沒有一次賣單碰到停牌，開不開都一樣。
    換上新的回測結果後這裡變紅＝那段期間碰到了，run_portfolio 也要跟著打開，數字才對。"""
    pub = json.loads((ROOT / "results" / "backtest.json").read_text(encoding="utf-8"))
    etf = next(p for p in pub["portfolios"] if p["id"] == "etf")
    assert "sell_no_open" not in etf["fills_skipped"]
