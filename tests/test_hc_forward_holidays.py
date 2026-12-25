"""期限頁的國定假日：12 月才登記的那一年不用整年的休市表；過了年底，今年的休市日也不能被洗掉。"""

from datetime import date

import pytest

from twswing import forwardsite as fw

Y27 = {"2027-01-01", "2027-02-04", "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10", "2027-03-01"}


def test_registration_in_december_does_not_need_that_years_table():
    assert fw.holidays_known("tw", Y27 | {"2026-12-25"}, "2026-12-18", "2027-12-17") is True
    assert fw.holidays_known("tw", {"2026-12-25"}, "2026-12-18", "2027-12-17") is False
    # 不是 12 月登記的照舊每一年都要有；同一年內的 12 月也照舊要那一年的表
    assert fw.holidays_known("tw", Y27, "2026-06-18", "2027-06-17") is False
    assert fw.holidays_known("tw", {"2026-12-25"}, "2026-12-01", "2026-12-31") is False


def test_this_years_holidays_survive_next_years_table():
    pytest.importorskip("sqlalchemy")
    from twswing.web import daily, db

    class OnlyNextYear:
        def json(self, url):
            return [{"Name": "春節", "Date": "1170131"}]

    e = db.get_engine("sqlite://")
    db.init_db(e)
    db.set_kv(e, "tw_holidays", {"days": sorted(Y27), "fetched": "2027-12-01"})
    daily.update_holidays(e, date(2027, 12, 15), OnlyNextYear())
    days = set(db.get_kv(e, "tw_holidays")["days"])
    assert Y27 <= days and "2028-01-31" in days
