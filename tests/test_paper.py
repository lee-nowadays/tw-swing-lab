import json

import numpy as np
import pandas as pd

from twswing.backtest.etf import Bars
from twswing.config import Config
from twswing.paper.d3 import (
    COLOR_BUY, COLOR_IDLE, COLOR_SELL, MarketData, build_embeds, build_report, combine_actions, format_message,
    notification_text, save_outputs,
)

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


def check_discord_limits(embeds):
    # Discord 限制：標題 256、說明 4096、欄位值 1024、整則 6000 字
    total = 0
    for e in embeds:
        assert len(e["title"]) <= 256 and len(e.get("description", "")) <= 4096
        for f in e.get("fields", []):
            assert len(f["name"]) <= 256 and len(f["value"]) <= 1024
            total += len(f["name"]) + len(f["value"])
        total += len(e["title"]) + len(e.get("description", "")) + len(e.get("footer", {}).get("text", ""))
    assert total <= 6000


def test_buy_card_leads_with_action_and_amount():
    r = report_for(list(np.linspace(100, 130, N)))
    card = build_embeds(r)[0]
    assert card["title"] == "🟢 明天買進第 1 份 00631L" and card["color"] == COLOR_BUY
    assert "166,667" in card["description"] and "8,333" in card["description"]
    assert [f["name"] for f in card["fields"]] == ["🌡️ 大盤", "📋 持倉", "💰 模擬帳戶", "📊 同期 0050"]
    assert notification_text(r).endswith("🟢 明天買進第 1 份 00631L")
    check_discord_limits(build_embeds(r))


def test_sell_and_idle_cards():
    sell = build_embeds(report_for(list(np.linspace(100, 130, N - 1)) + [100.0], start=DATES[60]))[0]
    assert sell["title"].startswith("🔴") and sell["color"] == COLOR_SELL and "跌破均線" in sell["description"]
    idle = build_embeds(report_for(list(np.linspace(100, 130, N)), start=DATES[60]))[0]
    assert idle["title"] == "⚪ 明天不動作" and idle["color"] == COLOR_IDLE and "續抱" in idle["description"]
    assert "份" in idle["fields"][1]["value"]


def test_monthly_reminder_is_a_separate_card():
    cards = build_embeds(report_for(list(np.linspace(100, 130, N))))
    assert len(cards) == 2 and "定期定額" in cards[1]["description"]
    assert len(build_embeds(report_for(list(np.linspace(100, 130, N)), calendar_extra=()))) == 1
