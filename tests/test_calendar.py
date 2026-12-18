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
