from datetime import datetime

import pandas as pd

from twswing.paper.d3 import COLOR_REMINDER, COLOR_WARNING, TAIPEI
from twswing.paper.premarket import (
    build_premarket_embeds, late_note, night_session, notification_text, us_summary, vix_label,
)
from twswing.data.us import US_SYMBOLS

STATE = {
    "date": "2026-10-16", "next_trading_day": "2026-10-19", "etf_close": 37.15, "ma_days": 40,
    "pending": {"exit": "", "buy_amount": 166666.67, "tranches_held": 0, "tranches_max": 3}, "position": None,
}


def frames(closes_by_date, sox_last=None):
    """每檔美股同樣的收盤序列；sox_last 可以改掉費半最後一天的收盤。"""
    out = {}
    for sid in US_SYMBOLS:
        s = dict(closes_by_date)
        if sid == "^SOX" and sox_last is not None:
            s[max(s)] = sox_last
        df = pd.DataFrame({"close": s, "adj_close": s})
        out[sid] = df.sort_index()
    return out


NIGHT = {"contract": "202610", "close": 47000.0, "base": 47242.0, "change": 47000 / 47242 - 1}

WEEK = {"2026-10-12": 100.0, "2026-10-13": 101.0, "2026-10-14": 100.0, "2026-10-15": 100.0, "2026-10-16": 99.0}


def test_monday_card_shows_friday_us_close_and_todays_d3_action():
    summary = us_summary(frames(WEEK), "2026-10-16", "2026-10-19")
    assert summary["status"] == "ok" and summary["sessions"] == ["2026-10-16"]
    assert round(summary["rows"][0]["change"], 4) == -0.01
    card = build_premarket_embeds("2026-10-19", summary, NIGHT, STATE)[0]
    assert card["title"] == "🌅 盤前｜10/19（一）" and card["color"] == COLOR_REMINDER
    assert "🟢 **正二分批**：買第 1 份，約 4,486 股（約 16.7 萬元）" in card["description"]
    assert "掛單：08:30–09:00 掛市價單" in card["description"]
    assert [f["name"] for f in card["fields"]] == ["台指期夜盤", *US_SYMBOLS.values()]
    assert "47,000" in card["fields"][0]["value"] and "▼ 0.5%" in card["fields"][0]["value"]
    assert "▼ 1.0%" in card["fields"][1]["value"]
    assert "⚠️" not in card["description"]


def test_big_semiconductor_drop_adds_gap_warning():
    summary = us_summary(frames(WEEK, sox_last=96.2), "2026-10-16", "2026-10-19")
    card = build_premarket_embeds("2026-10-19", summary, NIGHT, STATE)[0]
    assert card["color"] == COLOR_WARNING
    assert "費半跌 3.8%" in card["description"] and "照策略執行" in card["description"]
    assert "⚠️ 費半跌 3.8%" in notification_text("2026-10-19", summary, NIGHT, STATE)


def test_us_holiday_is_reported_as_closed():
    # 感恩節 11/26 美股休市，台股 11/27 照常開盤
    days = {"2026-11-23": 100.0, "2026-11-24": 101.0, "2026-11-25": 96.0}
    summary = us_summary(frames(days), "2026-11-26", "2026-11-27")
    assert summary["status"] == "closed"
    state = {**STATE, "date": "2026-11-26", "next_trading_day": "2026-11-27"}
    card = build_premarket_embeds("2026-11-27", summary, NIGHT, state)[0]
    assert "美股昨日休市" in card["description"] and "11/25（三）" in card["description"]
    assert "⚠️" not in card["description"]  # 休市時列出的漲跌已經反映過，不再提醒
    assert notification_text("2026-11-27", summary, NIGHT, state).endswith("美股昨日休市")


def test_missing_us_data_is_flagged():
    summary = us_summary(frames({d: v for d, v in WEEK.items() if d < "2026-10-16"}), "2026-10-16", "2026-10-19")
    assert summary["status"] == "missing" and summary["rows"] == []
    card = build_premarket_embeds("2026-10-19", summary, NIGHT, STATE)[0]
    assert "美股資料尚未更新" in card["description"] and card["color"] == COLOR_WARNING


def test_taiwan_holiday_accumulates_us_sessions():
    summary = us_summary(frames(WEEK), "2026-10-13", "2026-10-19")
    assert len(summary["sessions"]) == 4 and round(summary["rows"][0]["change"], 4) == -0.01  # 10/13 台股收盤時已反映 10/12 美股
    assert "4 個交易日的累計" in build_premarket_embeds("2026-10-19", summary, NIGHT, STATE)[0]["description"]


def test_stale_d3_state_is_flagged():
    stale = {**STATE, "next_trading_day": "2026-10-16"}
    summary = us_summary(frames(WEEK), "2026-10-16", "2026-10-19")
    card = build_premarket_embeds("2026-10-19", summary, NIGHT, stale)[0]
    assert "模擬帳戶狀態停在 2026-10-16" in card["description"] and card["color"] == COLOR_WARNING
    assert "模擬帳戶狀態未更新" in notification_text("2026-10-19", summary, NIGHT, stale)


def test_vix_label_uses_displayed_value():
    assert vix_label(19.97) == "緊張" and vix_label(19.9) == "平靜" and vix_label(31) == "恐慌"


def futures_rows(rows):
    return pd.DataFrame(rows, columns=["date", "contract_date", "trading_session", "close", "volume"])


def test_night_session_uses_most_traded_single_month_contract():
    df = futures_rows([
        ("2026-10-16", "202610", "position", 47242.0, 63312),
        ("2026-10-16", "202611", "position", 47300.0, 2000),
        ("2026-10-19", "202610", "after_market", 46140.0, 41046),
        ("2026-10-19", "202611", "after_market", 46200.0, 900),
        ("2026-10-19", "202610/202611", "after_market", 60.0, 50000),  # 價差契約不算
        ("2026-10-19", "202612", "after_market", 0.0, 0),
    ])
    night = night_session(df, "2026-10-16", "2026-10-19")
    assert night["contract"] == "202610" and night["base"] == 47242.0
    assert round(night["change"], 4) == round(46140 / 47242 - 1, 4)
    assert night_session(df[df["date"] < "2026-10-19"], "2026-10-16", "2026-10-19") is None


def test_night_futures_drop_warns_and_missing_night_is_flagged():
    summary = us_summary(frames(WEEK), "2026-10-16", "2026-10-19")
    drop = {**NIGHT, "close": 46140.0, "change": 46140 / 47242 - 1}
    card = build_premarket_embeds("2026-10-19", summary, drop, STATE)[0]
    assert "台指期夜盤跌 2.3%" in card["description"] and card["color"] == COLOR_WARNING
    card = build_premarket_embeds("2026-10-19", summary, None, STATE)[0]
    assert "台指期夜盤資料尚未更新" in card["description"] and card["fields"][0]["name"] == "費城半導體"
    assert notification_text("2026-10-19", summary, None, STATE).endswith("夜盤資料尚未更新")


def test_d6_action_is_listed_after_d3():
    d6 = {**STATE, "key": "D6", "pending": {"exit": "", "buy_amount": 500000.0, "tranches_held": 0, "tranches_max": 1}}
    state = {**STATE, "d6": d6}
    summary = us_summary(frames(WEEK), "2026-10-16", "2026-10-19")
    card = build_premarket_embeds("2026-10-19", summary, NIGHT, state)[0]
    assert card["description"].index("**正二分批**：買第 1 份") < card["description"].index("**正二滿倉**：全部資金買進")
    assert notification_text("2026-10-19", summary, NIGHT, state).startswith(
        "盤前｜10/19（一）：🟢 正二分批 買第 1 份｜🟢 正二滿倉 全部資金買進")


def test_d10_holding_is_listed_last():
    d6 = {**STATE, "key": "D6", "pending": {"exit": "跌破均線", "buy_amount": 0.0, "tranches_held": 1, "tranches_max": 1},
          "position": {"shares": 13832}}
    d10 = {**d6, "key": "D10", "fast_ma": 20, "pending": {"exit": "", "buy_amount": 0.0, "tranches_held": 1, "tranches_max": 1}}
    summary = us_summary(frames(WEEK), "2026-10-16", "2026-10-19")
    card = build_premarket_embeds("2026-10-19", summary, NIGHT, {**STATE, "d6": d6, "d10": d10})[0]
    assert card["description"].index("🔴 **正二滿倉**：全部賣出") < card["description"].index("⚪ **正二交叉**：不動作（續抱）")


def test_card_sent_after_open_says_schedule_was_late():
    assert late_note(datetime(2026, 10, 19, 8, 59, tzinfo=TAIPEI)) == ""
    late = late_note(datetime(2026, 10, 19, 9, 40, tzinfo=TAIPEI))
    assert late == "⏰ GitHub 排程延遲，09:40 才送出，今天已經開盤，僅供參考"
    summary = us_summary(frames(WEEK), "2026-10-16", "2026-10-19")
    card = build_premarket_embeds("2026-10-19", summary, NIGHT, STATE, late)[0]
    assert card["description"].startswith(late) and card["color"] == COLOR_WARNING
    assert "⏰ 排程延遲，已開盤" in notification_text("2026-10-19", summary, NIGHT, STATE, late)
