import json

import numpy as np
import pandas as pd
import pytest

from twswing.backtest.etf import Bars
from twswing.config import Config
from twswing.paper.d3 import (
    COLOR_BUY, COLOR_IDLE, COLOR_SELL, COLOR_WARNING, MarketData, build_embeds, build_report, combine_actions, format_message,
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


def report_for(index_close, start=None, expectations=None, d6_start=None, **kw):
    return build_report(market(index_close, **kw), start or DATES[-1], Config(), expectations, d6_start=d6_start,
                        d6_expectations=expectations)


def test_first_day_above_ma_buys_first_tranche():
    r = report_for(list(np.linspace(100, 130, N)))
    msg = format_message(r)
    assert "買進第 1 份" in msg and "約 166,667 元" in msg
    assert "空手" in msg


def test_holding_and_falling_below_ma_sells_everything():
    rising = list(np.linspace(100, 130, N - 1))
    r = report_for(rising + [100.0], start=DATES[60])
    assert r["position"] is not None
    assert "賣出全部" in format_message(r) and "跌破均線" in format_message(r)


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
    assert card["title"] == "🟢 正二分批：明天買進第 1 份 00631L" and card["color"] == COLOR_BUY
    assert "166,667" in card["description"] and "8,333" in card["description"]
    assert [f["name"] for f in card["fields"]] == ["🌡️ 大盤", "📋 持倉", "💰 模擬帳戶", "📊 同期 0050"]
    assert notification_text(r).endswith("🟢 正二分批：明天買進第 1 份 00631L")
    check_discord_limits(build_embeds(r))


def test_sell_and_idle_cards():
    sell = build_embeds(report_for(list(np.linspace(100, 130, N - 1)) + [100.0], start=DATES[60]))[0]
    assert sell["title"].startswith("🔴") and sell["color"] == COLOR_SELL and "跌破均線" in sell["description"]
    idle = build_embeds(report_for(list(np.linspace(100, 130, N)), start=DATES[60]))[0]
    assert idle["title"] == "⚪ 正二分批：明天不動作" and idle["color"] == COLOR_IDLE and "續抱" in idle["description"]
    assert "份" in idle["fields"][1]["value"]


def test_monthly_reminder_is_a_separate_card():
    cards = build_embeds(report_for(list(np.linspace(100, 130, N))))
    assert len(cards) == 2 and "定期定額" in cards[1]["description"]
    assert len(build_embeds(report_for(list(np.linspace(100, 130, N)), calendar_extra=()))) == 1


# ---------- E2 定期定額模擬帳戶與週報 ----------

RISING = list(np.linspace(100, 130, N))


def test_e2_starts_on_first_trading_day_of_next_month():
    r = report_for(RISING, start=DATES[60])
    e2 = r["e2"]
    assert e2["start"] == "2026-08-03"
    assert e2["installments_done"] == 2 and e2["invested"] == pytest.approx(2 * 500_000 / 3, rel=0.01)
    assert "e2_equity" in r["history"].columns
    # 月初提醒寫出下一期
    reminder = build_embeds(r)[-1]
    assert "開盤買第 3 期（共 3 期），約 166,667 元" in reminder["description"]


def test_e2_finishes_after_three_installments():
    r = report_for(RISING, start=DATES[0])  # 6、7、8 月各買一期
    assert r["e2"]["installments_done"] == 3
    assert "3 期已全部買完" in build_embeds(r)[-1]["description"]


def test_e2_not_started_yet():
    r = report_for(RISING)
    assert r["e2"]["start"] == "2026-10-01" and r["e2"]["installments_done"] == 0
    assert "開盤買第 1 期" in build_embeds(r)[-1]["description"]


EXPECT = pd.DataFrame([{"days": n, "ret_p10": -0.05, "ret_p50": 0.01, "ret_p90": 0.10,
                        "mdd_p10": -0.08, "mdd_p50": -0.03} for n in range(1, 200)])


def test_weekly_card_on_last_trading_day_of_week():
    # 9/30（三）之後的下一個交易日是 10/5（一）：本週最後一個交易日
    r = report_for(RISING, start=DATES[60], expectations=EXPECT, calendar_extra=("2026-10-05",))
    w = r["weekly"]
    assert w["week_start"] == "2026-09-28" and w["days"] == N - 61
    assert w["judgment"]["ret_status"] in ("normal", "high")
    cards = build_embeds(r)
    card = cards[-1]
    assert card["title"] == "📊 週報｜09/28～09/30"
    assert [f["name"] for f in card["fields"]] == ["📈 正二分批 報酬", "📉 正二分批 回撤", "🪙 0050 定期定額", "📊 同期 0050", "🔁 交易"]
    assert "回測同天數 -5.0% ～ +10.0%" in card["fields"][0]["value"]
    assert "已買 **2**/3 期" in card["fields"][2]["value"]
    check_discord_limits(cards)
    # 同一週還有交易日就沒有週報
    assert report_for(RISING, start=DATES[60], expectations=EXPECT)["weekly"] is None


def test_weekly_card_warns_when_worse_than_backtest():
    falling = list(np.linspace(100, 130, N - 5)) + [129.0, 128.0, 127.5, 127.0, 126.8]
    etf = list(np.linspace(20, 30, N - 5)) + [24.0, 23.0, 22.0, 21.0, 20.0]
    r = report_for(falling, start=DATES[60], expectations=EXPECT, etf_close=etf, calendar_extra=("2026-10-05",))
    card = build_embeds(r)[-1]
    assert r["weekly"]["max_drawdown"] < -0.08
    assert card["color"] == COLOR_WARNING and "⚠️" in card["description"]


# ---------- D6 一次買滿（候選）與 D3 並行 ----------

def test_d6_runs_alongside_d3_with_its_own_card():
    r = report_for(RISING, d6_start=DATES[-1])
    d6 = r["d6"]
    assert d6["key"] == "D6" and d6["pending"]["buy_amount"] == pytest.approx(500_000)
    cards = build_embeds(r)
    assert cards[1]["title"] == "🟢 正二滿倉：明天買進全部資金 00631L" and "500,000" in cards[1]["description"]
    assert [f["name"] for f in cards[1]["fields"]] == ["📋 持倉", "💰 模擬帳戶"]
    assert notification_text(r).endswith("🟢 正二分批：明天買進第 1 份 00631L｜🟢 正二滿倉：明天買進全部資金 00631L")
    assert "正二滿倉：明天買進全部資金" in format_message(r)


def test_d6_holding_shows_full_position_and_weekly_field(tmp_path):
    r = report_for(RISING, start=DATES[60], d6_start=DATES[60], expectations=EXPECT, calendar_extra=("2026-10-05",))
    assert build_embeds(r)[1]["title"] == "⚪ 正二滿倉：明天不動作"
    assert "全部資金" in build_embeds(r)[1]["fields"][0]["value"]
    weekly = build_embeds(r)[-1]
    assert "🚀 正二滿倉" in [f["name"] for f in weekly["fields"]]
    p1 = r["p1_weekly"]
    assert p1["return"] == pytest.approx((r["d6"]["equity"] / 500_000 - 1 + r["benchmark_equity"] / 500_000 - 1) / 2, abs=1e-4)
    assert "🧩 0050＋正二各半" in [f["name"] for f in weekly["fields"]]
    check_discord_limits(build_embeds(r))
    save_outputs(r, tmp_path / "state.json", tmp_path / "d3.csv", tmp_path / "d6.csv")
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["d6"]["start_date"] == DATES[60] and "history" not in state["d6"]
    assert len(pd.read_csv(tmp_path / "d6.csv")) == N - 60


def test_without_d6_start_there_is_no_d6():
    r = report_for(RISING)
    assert r["d6"] is None and len(build_embeds(r)) == 2
