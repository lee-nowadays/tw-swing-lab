import json

import numpy as np
import pandas as pd

from twswing.backtest.etf import Bars
from twswing.config import Config
from twswing.paper.d3 import MarketData, build_report, combine_actions, format_message, save_outputs

DATES = pd.Index(pd.bdate_range("2026-05-01", "2026-09-30").strftime("%Y-%m-%d"))
N = len(DATES)


def bars(close):
    c = pd.Series(close, index=DATES, dtype=float)
    return Bars(c.copy(), c * 1.01, c * 0.99, c, pd.Series(1000.0, index=DATES))


def market(index_close, etf_close=None, calendar_extra=("2026-10-01",)):
    return MarketData(
        index=bars(index_close),
        etf=bars(etf_close or [20.0] * N),
        benchmark=bars([100.0] * N),
        trading_calendar=list(DATES) + list(calendar_extra),
    )


def report_for(index_close, start=None, **kw):
    return build_report(market(index_close, **kw), start or DATES[-1], Config())


def test_first_day_above_ma_buys_first_tranche():
    r = report_for(list(np.linspace(100, 130, N)))
    msg = format_message(r)
    assert "買進第 1 份" in msg and "約 166,667 元" in msg
    assert "目前空手" in msg


def test_holding_and_falling_below_ma_sells_everything():
    rising = list(np.linspace(100, 130, N - 1))
    r = report_for(rising + [100.0], start=DATES[60])
    assert r["position"] is not None
    assert "全部賣出" in format_message(r) and "跌破均線" in format_message(r)


def test_new_oversold_day_adds_a_tranche():
    # 連跌兩天：RSI(2) 由 22 跌到 9（新一次超賣），收盤仍在 40 日均線之上
    rising = list(np.linspace(100, 130, N - 2))
    r = report_for(rising + [129.0, 128.0], start=DATES[60])
    msg = format_message(r)
    assert "加碼第 2 份" in msg


def test_no_action_when_holding_in_uptrend():
    r = report_for(list(np.linspace(100, 130, N)), start=DATES[60])
    assert "明天不動作" in format_message(r)
    assert r["equity"] > 0 and r["benchmark_equity"] == 500_000


def test_monthly_reminder_before_first_trading_day_of_month():
    r = report_for(list(np.linspace(100, 130, N)))
    assert r["next_trading_day"] == "2026-10-01"
    assert "0050 定期定額日" in format_message(r)
    r2 = report_for(list(np.linspace(100, 130, N)), calendar_extra=())
    assert "定期定額" not in format_message(r2)


def test_save_outputs_writes_plain_json_and_history(tmp_path):
    r = report_for(list(np.linspace(100, 130, N)), start=DATES[60])
    save_outputs(r, tmp_path / "state.json", tmp_path / "history.csv")
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["start_date"] == DATES[60]
    history = pd.read_csv(tmp_path / "history.csv")
    assert len(history) == N - 60


def test_combine_actions_handles_empty_results():
    assert combine_actions([pd.DataFrame(), pd.DataFrame()]).empty
