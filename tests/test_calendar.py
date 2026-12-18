from datetime import date, datetime, timezone

from twswing.web.trading_calendar import (expected_tw_day, expected_us_day, parse_twse_holidays, to_iso,
                                          upcoming)


def test_to_iso_formats():
    assert to_iso("1160101") == "2027-01-01"
    assert to_iso("116/02/05") == "2027-02-05"
    assert to_iso("2027-02-08") == "2027-02-08"
    assert to_iso("abc") is None


def test_parse_twse_both_formats():
    open_data = [{"Name": "中華民國開國紀念日", "Date": "1160101"},
                 {"Name": "國曆新年開始交易日", "Date": "1160104"},
                 {"Name": "農曆春節前最後交易日", "Date": "1160203"},
                 {"Name": "農曆除夕", "Date": "1160205"}]
    assert parse_twse_holidays(open_data) == {"2027-01-01", "2027-02-05"}
    site = {"stat": "ok", "data": [["2027-02-08", "春節", "放假"], ["2027-02-06", "週六補班?", ""]]}
    assert parse_twse_holidays(site) == {"2027-02-08"}  # 週末不算


def test_expected_tw_day_skips_weekend_holiday_and_waits_for_update():
    hol = {"2026-12-25"}
    # 週五 12/25 休市，週六早上看：應該要有 12/24（四）
    sat = datetime(2026, 12, 26, 2, 0, tzinfo=timezone.utc)
    assert expected_tw_day(hol, sat) == "2026-12-24"
    # 週一 12/28 台北 19:00（更新還沒跑完）：還是 12/24；21:00：要有 12/28
    assert expected_tw_day(hol, datetime(2026, 12, 28, 11, 0, tzinfo=timezone.utc)) == "2026-12-24"
    assert expected_tw_day(hol, datetime(2026, 12, 28, 13, 0, tzinfo=timezone.utc)) == "2026-12-28"


def test_expected_us_day_knows_nyse_holidays():
    # 2026-12-25 聖誕節休市；台北 12/26（六）早上 8 點＝紐約 12/25 晚上
    assert expected_us_day(datetime(2026, 12, 26, 0, 0, tzinfo=timezone.utc)) == "2026-12-24"


def test_upcoming_window():
    assert upcoming({"2026-12-01", "2027-01-01", "2028-01-01"}, date(2026, 12, 18)) == ["2027-01-01"]


# ---------- 漏跑保護：找缺的交易日 ----------

from twswing.web.trading_calendar import MAX_CATCHUP_DAYS, plan_days, prev_tw_day, tw_days_between  # noqa: E402


def test_prev_trading_day_skips_weekend_and_holiday():
    hol = {"2026-12-25"}
    assert prev_tw_day("2026-12-28", hol) == "2026-12-24"  # 週一 → 跳過週末和 12/25
    assert prev_tw_day("2026-12-17", hol) == "2026-12-16"
    assert tw_days_between("2026-12-23", "2026-12-29", hol) == ["2026-12-24", "2026-12-28", "2026-12-29"]
    assert tw_days_between("2026-12-29", "2026-12-29", hol) == []


def test_plan_fills_missing_days_in_order():
    hol = {"2026-12-25"}
    days, dropped, notes = plan_days("2026-12-23", "2026-12-29", hol, [])
    assert days == ["2026-12-24", "2026-12-28", "2026-12-29"] and not dropped
    assert notes and "2026-12-24" in notes[0]
    # 沒漏：只跑今天
    assert plan_days("2026-12-28", "2026-12-29", hol, [])[0] == ["2026-12-29"]
    # 今天已經在資料庫（同一天重跑）
    assert plan_days("2026-12-29", "2026-12-29", hol, [])[0] == ["2026-12-29"]
    # 休市日排程：不抓當天，只補前面漏的
    assert plan_days("2026-12-23", "2026-12-25", hol, [])[0] == ["2026-12-24"]
    assert plan_days("2026-12-24", "2026-12-26", hol, [])[0] == []
    # 手動指定休市日照跑
    assert plan_days("2026-12-24", "2026-12-25", hol, [], manual=True)[0] == ["2026-12-25"]
    # 手動補跑以前的某一天：只跑那天
    assert plan_days("2026-12-29", "2026-12-17", hol, [], manual=True)[0] == ["2026-12-17"]


def test_plan_caps_catchup_and_retries_incomplete_days():
    days, _, notes = plan_days("2026-11-01", "2026-12-18", set(), [])
    assert len(days) == MAX_CATCHUP_DAYS and days[0] == "2026-11-02" and "2026-12-18" not in days
    assert "下次再補" in notes[0]
    # 最近 5 個交易日內的不完整日重抓；更早的放棄（照現有資料往前算）
    days, dropped, notes = plan_days("2026-12-17", "2026-12-18", set(), ["2026-12-04", "2026-12-14", "2026-12-16"])
    assert days == ["2026-12-14", "2026-12-16", "2026-12-18"]
    assert dropped == ["2026-12-04"] and any("2026-12-04" in n for n in notes)
