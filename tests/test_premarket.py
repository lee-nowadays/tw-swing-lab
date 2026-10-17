import pandas as pd

from twswing.paper.d3 import COLOR_REMINDER, COLOR_WARNING
from twswing.paper.premarket import build_premarket_embeds, notification_text, us_summary, vix_label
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


WEEK = {"2026-10-12": 100.0, "2026-10-13": 101.0, "2026-10-14": 100.0, "2026-10-15": 100.0, "2026-10-16": 99.0}


def test_monday_card_shows_friday_us_close_and_todays_d3_action():
    summary = us_summary(frames(WEEK), "2026-10-16", "2026-10-19")
    assert summary["status"] == "ok" and summary["sessions"] == ["2026-10-16"]
    assert round(summary["rows"][0]["change"], 4) == -0.01
    card = build_premarket_embeds("2026-10-19", summary, STATE)[0]
    assert card["title"] == "🌅 盤前｜10/19（一）" and card["color"] == COLOR_REMINDER
    assert "今天買進第 1 份 00631L" in card["description"] and "166,667" in card["description"]
    assert [f["name"] for f in card["fields"]] == list(US_SYMBOLS.values())
    assert "▼ 1.0%" in card["fields"][0]["value"]
    assert "⚠️" not in card["description"]


def test_big_semiconductor_drop_adds_gap_warning():
    summary = us_summary(frames(WEEK, sox_last=96.2), "2026-10-16", "2026-10-19")
    card = build_premarket_embeds("2026-10-19", summary, STATE)[0]
    assert card["color"] == COLOR_WARNING
    assert "費半跌 3.8%" in card["description"] and "照 D3 執行" in card["description"]
    assert "⚠️ 費半跌 3.8%" in notification_text("2026-10-19", summary, STATE)


def test_us_holiday_is_reported_as_closed():
    # 感恩節 11/26 美股休市，台股 11/27 照常開盤
    days = {"2026-11-23": 100.0, "2026-11-24": 101.0, "2026-11-25": 96.0}
    summary = us_summary(frames(days), "2026-11-26", "2026-11-27")
    assert summary["status"] == "closed"
    state = {**STATE, "date": "2026-11-26", "next_trading_day": "2026-11-27"}
    card = build_premarket_embeds("2026-11-27", summary, state)[0]
    assert "美股昨日休市" in card["description"] and "11/25（三）" in card["description"]
    assert "⚠️" not in card["description"]  # 休市時列出的漲跌已經反映過，不再提醒
    assert notification_text("2026-11-27", summary, state).endswith("美股昨日休市")


def test_missing_us_data_is_flagged():
    summary = us_summary(frames({d: v for d, v in WEEK.items() if d < "2026-10-16"}), "2026-10-16", "2026-10-19")
    assert summary["status"] == "missing" and summary["rows"] == []
    card = build_premarket_embeds("2026-10-19", summary, STATE)[0]
    assert "美股資料尚未更新" in card["description"] and card["color"] == COLOR_WARNING


def test_taiwan_holiday_accumulates_us_sessions():
    summary = us_summary(frames(WEEK), "2026-10-13", "2026-10-19")
    assert len(summary["sessions"]) == 4 and round(summary["rows"][0]["change"], 4) == -0.01  # 10/13 台股收盤時已反映 10/12 美股
    assert "4 個交易日的累計" in build_premarket_embeds("2026-10-19", summary, STATE)[0]["description"]


def test_stale_d3_state_is_flagged():
    stale = {**STATE, "next_trading_day": "2026-10-16"}
    summary = us_summary(frames(WEEK), "2026-10-16", "2026-10-19")
    card = build_premarket_embeds("2026-10-19", summary, stale)[0]
    assert "D3 狀態停在 2026-10-16" in card["description"] and card["color"] == COLOR_WARNING
    assert "D3 狀態未更新" in notification_text("2026-10-19", summary, stale)


def test_vix_label_uses_displayed_value():
    assert vix_label(19.97) == "緊張" and vix_label(19.9) == "平靜" and vix_label(31) == "恐慌"
