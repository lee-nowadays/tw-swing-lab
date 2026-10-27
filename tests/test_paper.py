import json
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from twswing.backtest.etf import Bars
from twswing.config import Config
from twswing.paper.d3 import (
    COLOR_BUY, COLOR_IDLE, COLOR_SELL, COLOR_WARNING, TAIPEI, MarketData, already_done, build_embeds, build_report, combine_actions, format_message,
    notification_text, save_outputs, target_day,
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


def report_for(index_close, start=None, expectations=None, d6_start=None, prev_state=None, d10_start=None, **kw):
    return build_report(market(index_close, **kw), start or DATES[-1], Config(), expectations, d6_start=d6_start,
                        d6_expectations=expectations, prev_state=prev_state, d10_start=d10_start,
                        d10_expectations=expectations)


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


RISING = list(np.linspace(100, 130, N))


# ---------- 每日卡片：一張卡講完明天每個策略要做的事 ----------

def test_card_lists_every_strategy_with_shares_and_amount():
    r = report_for(RISING, d6_start=DATES[-1])  # 9/30 剛站上均線；10/1 是月初
    card = build_embeds(r)[0]
    assert card["title"] == "📮 明天（10/01）開盤要做的事" and card["color"] == COLOR_BUY
    lines = card["description"].splitlines()
    assert lines == [
        "🟢 **正二分批**：買第 1 份，約 8,333 股（約 16.7 萬元）",
        "🟢 **正二滿倉**：全部資金買進，約 25,000 股（約 50 萬元）",
        "🟢 **0050 定期定額**：買第 1 期（共 3 期），約 16.7 萬元",
        "掛單：08:30–09:00 掛市價單（股數以 09/30 收盤 20.00 估算）",
    ]
    assert [f["name"] for f in card["fields"]] == ["🔍 今日複盤", "📋 持倉", "💰 模擬帳戶（自 09/30 起）"]
    assert card["fields"][0]["value"].startswith("加權 130（+0.2%）｜站上 40 日均線")
    account = card["fields"][2]["value"]
    assert account.startswith("```") and "正二滿倉" in account and "0050＋正二各半" in account and "0050 一直抱" in account
    assert notification_text(r) == "09/30 收盤｜明天：🟢 正二分批 買第 1 份｜🟢 正二滿倉 全部資金買進｜🟢 0050 定期定額 第 1 期"
    assert "D3" not in card["description"] + account and "D6" not in notification_text(r)
    check_discord_limits(build_embeds(r))


def test_sell_and_add_lines():
    sell = report_for(RISING[:-1] + [100.0], start=DATES[60])
    card = build_embeds(sell)[0]
    assert card["description"].startswith("🔴 **正二分批**：全部賣出（跌破均線）") and card["color"] == COLOR_SELL
    assert "全部賣出（跌破均線）" in format_message(sell)
    # 連跌兩天：RSI(2) 由 22 跌到 9（新一次超賣），收盤仍在 40 日均線之上
    add = report_for(list(np.linspace(100, 130, N - 2)) + [129.0, 128.0], start=DATES[60])
    assert "加碼第 2 份" in build_embeds(add)[0]["description"]


def test_idle_card_when_nothing_to_do():
    r = report_for(RISING, start=DATES[0])  # 持有中，0050 定期定額 3 期已買完
    card = build_embeds(r)[0]
    assert card["title"] == "⚪ 明天（10/01）不用動作" and card["color"] == COLOR_IDLE
    assert card["description"] == "⚪ **正二分批**：不動作（續抱）"
    assert card["fields"][1]["value"].startswith("正二分批：") and "/3 份" in card["fields"][1]["value"]
    assert notification_text(r) == "09/30 收盤｜明天不用動作"


def test_no_month_start_line_without_calendar():
    card = build_embeds(report_for(RISING, calendar_extra=()))[0]
    assert card["title"] == "📮 明天開盤要做的事" and "定期定額" not in card["description"]


# ---------- 0050 定期定額（模擬 3 期） ----------

def test_e2_starts_on_first_trading_day_of_next_month():
    r = report_for(RISING, start=DATES[60])
    e2 = r["e2"]
    assert e2["start"] == "2026-08-03"
    assert e2["installments_done"] == 2 and e2["invested"] == pytest.approx(2 * 500_000 / 3, rel=0.01)
    assert "e2_equity" in r["history"].columns
    assert "買第 3 期（共 3 期），約 16.7 萬元" in build_embeds(r)[0]["description"]


def test_e2_not_started_yet():
    r = report_for(RISING)
    assert r["e2"]["start"] == "2026-10-01" and r["e2"]["installments_done"] == 0
    assert "買第 1 期" in build_embeds(r)[0]["description"]


# ---------- 週報 ----------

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
    assert [f["name"] for f in card["fields"]] == [
        "💰 累計報酬｜本週", "📉 最慘時從高點跌多少", "🧭 正常範圍（過去同樣天數，8 成落在）", "🪙 0050 定期定額", "🔁 本週賣出"]
    assert "-5% ~ +10%  正二分批" in card["fields"][2]["value"]
    assert card["fields"][3]["value"].startswith("已買 2/3 期")
    check_discord_limits(cards)
    # 同一週還有交易日就沒有週報
    assert report_for(RISING, start=DATES[60], expectations=EXPECT)["weekly"] is None


def test_weekly_card_warns_when_worse_than_backtest():
    falling = list(np.linspace(100, 130, N - 5)) + [129.0, 128.0, 127.5, 127.0, 126.8]
    etf = list(np.linspace(20, 30, N - 5)) + [24.0, 23.0, 22.0, 21.0, 20.0]
    r = report_for(falling, start=DATES[60], expectations=EXPECT, etf_close=etf, calendar_extra=("2026-10-05",))
    card = build_embeds(r)[-1]
    assert r["weekly"]["max_drawdown"] < -0.08
    assert card["color"] == COLOR_WARNING and "⚠️ 正二分批" in card["description"]


def test_weekly_card_is_sent_late_when_last_day_of_week_was_closed():
    # 上週（09/21～09/25）的週報沒送出（例如週五颱風假，週四以為週五要開盤）：本週第一次產生卡片時補上
    r = report_for(RISING, start=DATES[60], d6_start=DATES[60], expectations=EXPECT,
                   prev_state={"date": "2026-09-29", "weekly_through": "2026-09-18"})
    w = r["weekly"]
    assert w["week_start"] == "2026-09-21" and w["week_end"] == "2026-09-25" and w["days"] == N - 64
    assert r["weekly_through"] == "2026-09-25"
    assert r["p1_weekly"]["return"] == pytest.approx(
        (r["d6"]["history"].loc["2026-09-25", ["equity", "benchmark_0050"]].sum() / 2) / 500_000 - 1, abs=1e-6)
    card = build_embeds(r)[-1]
    assert card["title"] == "📊 週報｜09/21～09/25"
    assert card["description"].startswith("⏰ 09/25 之後臨時休市，上週的週報現在補上")
    check_discord_limits(build_embeds(r))
    # 已經送過、或舊的狀態檔沒有記錄時，不補送
    assert report_for(RISING, start=DATES[60], prev_state={"weekly_through": "2026-09-25"})["weekly"] is None
    assert report_for(RISING, start=DATES[60], prev_state={"date": "2026-09-29"})["weekly"] is None


def test_weekly_through_is_recorded_on_last_trading_day_of_week():
    r = report_for(RISING, start=DATES[60], prev_state={"weekly_through": "2026-09-25"}, calendar_extra=("2026-10-05",))
    assert r["weekly"]["week_end"] == "2026-09-30" and r["weekly_through"] == "2026-09-30"
    assert report_for(RISING, start=DATES[60], prev_state={"weekly_through": "2026-09-25"})["weekly_through"] == "2026-09-25"


# ---------- 正二滿倉（D6）與正二分批並行 ----------

def test_d6_holding_and_weekly(tmp_path):
    r = report_for(RISING, start=DATES[60], d6_start=DATES[60], expectations=EXPECT, calendar_extra=("2026-10-05",))
    main = build_embeds(r)[0]
    assert "⚪ **正二滿倉**：不動作（續抱）" in main["description"]
    assert "正二滿倉：全部資金｜成本" in main["fields"][1]["value"]
    weekly = build_embeds(r)[-1]
    assert "正二滿倉" in weekly["fields"][0]["value"] and "0050＋正二各半" in weekly["fields"][0]["value"]
    p1 = r["p1_weekly"]
    assert p1["return"] == pytest.approx((r["d6"]["equity"] / 500_000 - 1 + r["benchmark_equity"] / 500_000 - 1) / 2, abs=1e-4)
    check_discord_limits(build_embeds(r))
    save_outputs(r, tmp_path / "state.json", tmp_path / "d3.csv", tmp_path / "d6.csv")
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["d6"]["start_date"] == DATES[60] and "history" not in state["d6"]
    assert len(pd.read_csv(tmp_path / "d6.csv")) == N - 60


def test_without_d6_start_there_is_no_d6():
    r = report_for(RISING)
    assert r["d6"] is None and len(build_embeds(r)) == 1
    assert "正二滿倉" not in build_embeds(r)[0]["fields"][2]["value"]


def test_d10_crossover_account_is_listed_after_d6(tmp_path):
    r = report_for(RISING, start=DATES[-1], d6_start=DATES[-1], d10_start=DATES[-1])
    card = build_embeds(r)[0]
    assert card["description"].splitlines()[2] == "🟢 **正二交叉**：全部資金買進，約 25,000 股（約 50 萬元）"
    review = card["fields"][0]["value"]
    assert review.splitlines()[1].startswith("月線高於季線 +")
    assert "正二交叉" in card["fields"][2]["value"]
    check_discord_limits(build_embeds(r))
    save_outputs(r, tmp_path / "s.json", tmp_path / "d3.csv", tmp_path / "d6.csv", tmp_path / "d10.csv")
    state = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    assert state["d10"]["fast_ma"] == 20 and (tmp_path / "d10.csv").exists()


def test_d10_waits_for_crossover_when_flat():
    falling = list(np.linspace(130, 100, N))
    r = report_for(falling, d10_start=DATES[-1])
    assert "⚪ **正二交叉**：不動作（空手，等月線站上季線）" in build_embeds(r)[0]["description"]
    assert "月線低於季線" in build_embeds(r)[0]["fields"][0]["value"]


# ---------- 今日複盤：核對昨天的計畫今天有沒有照做 ----------

def yesterday(plan, position=None, **extra):
    return {"next_trading_day": DATES[-1], "pending": plan, "position": position, **extra}


BUY_PLAN = {"exit": "", "buy_amount": 166_666.0, "tranches_held": 0, "tranches_max": 3}


def test_review_confirms_planned_buy_was_filled_at_open():
    r = report_for(RISING, start=DATES[-2], prev_state=yesterday(BUY_PLAN))
    assert r["executions"] == ["✅ 正二分批：買進 8,317 股，成交 20.02（開盤 20.00）"]
    review = build_embeds(r)[0]["fields"][0]["value"]
    assert "✅ 正二分批：買進" in review and "```" in review  # 今日損益表


def test_review_flags_planned_buy_that_did_not_happen():
    r = report_for(RISING, prev_state=yesterday(BUY_PLAN))  # 今天才開始模擬，帳戶沒有買進
    assert r["executions"] == ["⚠️ 正二分批：計畫買進但沒有成交（可能漲停鎖死）"]


def test_review_confirms_sale_with_trade_return():
    falling = RISING[:-2] + [100.0, 100.0]
    held = report_for(RISING[:-1] + [129.9], start=DATES[60])["position"]
    r = report_for(falling, start=DATES[60], prev_state=yesterday(
        {"exit": "跌破均線", "buy_amount": 0.0, "tranches_held": 1, "tranches_max": 3}, held))
    assert len(r["executions"]) == 1 and r["executions"][0].startswith("✅ 正二分批：已全部賣出，這筆 ")
    assert r["executions"][0].endswith("（跌破均線）")


def test_review_skips_check_when_state_is_not_from_previous_trading_day():
    stale = {**yesterday(BUY_PLAN), "next_trading_day": DATES[-2]}
    assert report_for(RISING, start=DATES[-2], prev_state=stale)["executions"] == []


def test_same_day_rerun_is_skipped():
    assert already_done({"date": "2026-10-19"}, "2026-10-19")
    assert not already_done({"date": "2026-10-16"}, "2026-10-19")
    assert not already_done({}, "2026-10-19")


def test_target_day_is_previous_trading_day_until_two_pm():
    cal = ["2026-10-16", "2026-10-19", "2026-10-20"]
    at = lambda d, h: datetime.fromisoformat(f"{d}T{h:02d}:00").replace(tzinfo=TAIPEI)
    assert target_day(cal, at("2026-10-19", 19)) == "2026-10-19"   # 晚上：今天
    assert target_day(cal, at("2026-10-20", 6)) == "2026-10-19"    # 隔天早上補送：昨天
    assert target_day(cal, at("2026-10-18", 19)) == "2026-10-16"   # 週末：上週五
    assert already_done({"date": "2026-10-19"}, "2026-10-16")      # 狀態比要處理的日子新，也略過


def test_card_sent_next_morning_says_it_is_late():
    r = report_for(RISING, d6_start=DATES[-1])
    r["sent_on"] = "2026-10-01"
    card = build_embeds(r)[0]
    assert card["title"] == "📮 10/01 開盤要做的事"
    assert card["description"].startswith("⏰ GitHub 排程延遲，09/30 收盤的卡片現在才送出")
    assert notification_text(r).startswith("09/30 收盤｜10/01：🟢 正二分批")


def test_missing_close_is_warned_once(tmp_path, monkeypatch):
    # 交易日曆把颱風假列成交易日：隔天早上第一次排程警告一次，之後的排程不再重複推送
    import twswing.paper.d3 as d3

    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 2, 7, 10, tzinfo=TAIPEI)

    sent = []
    monkeypatch.setattr(d3, "datetime", Now)
    monkeypatch.setattr(d3, "fetch_market_data", lambda *a: market(RISING, calendar_extra=("2026-10-01", "2026-10-02")))
    monkeypatch.setattr(d3, "post_discord", lambda url, text, embeds: sent.append(embeds))
    monkeypatch.setenv("DISCORD_INVESTOR_WEBHOOK_URL", "https://example.invalid/webhook")
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"date": "2026-09-30", "start_date": DATES[60]}), encoding="utf-8")
    args = ["--notify", "--state", str(state), "--history", str(tmp_path / "h.csv"),
            "--d6-history", str(tmp_path / "d6.csv"), "--d10-history", str(tmp_path / "d10.csv")]
    d3.main(args)
    assert len(sent) == 1 and "颱風假" in sent[0][0]["description"]
    assert json.loads(state.read_text(encoding="utf-8"))["missing_warned"] == "2026-10-01"
    d3.main(args)
    assert len(sent) == 1
    state.write_text(json.dumps({"date": "2026-09-30", "start_date": DATES[60]}), encoding="utf-8")
    with pytest.raises(SystemExit):  # 沒有 --notify（本機）時照舊以失敗結束
        d3.main(args[1:])
