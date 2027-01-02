"""補以前月份的月營收（web/revenue_fill.py）：只補缺的公司、每個月只拿一次、拿錯檔案不存。公司和金額都是編的。"""
from datetime import date

import pytest
from sqlalchemy import select

from twswing.web import db
from twswing.web import revenue_fill as rf

HEAD = "出表日期,資料年月,公司代號,公司名稱,產業別,營業收入-當月營收,營業收入-上月營收,營業收入-去年當月營收"


def sheet(y, m, first, n=600, rev=lambda k: 1000 + k):
    rows = [f'116/01/02,{y - 1911}/{m},{first + k},"測試{k}",某業,"{rev(k)}","1","{rev(k) // 2}"' for k in range(n)]
    return ("\ufeff" + "\r\n".join([HEAD, *rows])).encode()


@pytest.fixture
def e(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 't.sqlite'}")
    db.init_db(e)
    return e


def rows(e, y, m):
    t = db.month_revenue.c
    with e.connect() as c:
        return {r.stock_id: r for r in c.execute(select(db.month_revenue).where(t.revenue_year == y, t.revenue_month == m))}


def test_which_months_are_due():
    got = rf.due_months(date(2027, 1, 2), {"2026-10"})
    assert got[:3] == [(2026, 11), (2026, 9), (2026, 8)] and got[-1] == (2023, 12) and len(got) == 35
    assert rf.due_months(date(2027, 1, 14), set())[0] == (2026, 11)
    assert rf.due_months(date(2027, 1, 15), set())[0] == (2026, 12)


@pytest.mark.parametrize("text", ["115/9", "115/09", " 115 / 9 "])
def test_single_digit_month(text):
    raw = sheet(2026, 9, 1000).replace(b"115/9", text.encode())
    assert set(rf.parse_file(raw, 2026, 9)["date"]) == {"2026-10-01"}


def test_only_missing_companies_are_added(e, capsys, monkeypatch):
    monkeypatch.setattr(rf, "MONTHS", 2)
    db.upsert(e, db.month_revenue, [{"stock_id": str(1000 + k), "date": "2026-11-01", "revenue_year": 2026, "revenue_month": 10,
                                     "revenue": 7.0 if k == 0 else (1000 + k) * 1000.0} for k in range(100)])
    asked = []

    def fetch(url):
        asked.append(url)
        y, m = (2026, 11) if "115_11" in url else (2026, 10)
        return sheet(y, m, 1000 if "/sii/" in url else 5000)
    assert rf.run(e, date(2027, 1, 2), fetch, pause=0) == 0
    got = rows(e, 2026, 10)
    assert len(got) == 1200 and got["1000"].revenue == 7.0  # 已經存著的不改
    assert (got["5599"].revenue, got["5599"].revenue_last_year, got["5599"].date) == (1_599_000, 799_000, "2026-11-01")
    assert "2026-10：原本 100 家，補 1100 家，公開資料共 1200 家；兩邊營收不同 1 家" in capsys.readouterr().out
    assert len(asked) == 4 and rf.run(e, date(2027, 1, 3), fetch, pause=0) == 0 and len(asked) == 4  # 補過的不再拿


def test_wrong_or_broken_files_are_not_saved_and_tried_again(e, monkeypatch):
    monkeypatch.setattr(rf, "MONTHS", 5)
    tries = []

    def bad(url):
        tries.append(url)
        if "115_11" in url:
            return sheet(2026, 10, 1000)  # 給錯月份
        if "115_10" in url:
            return sheet(2026, 10, 1000, n=30)  # 只有幾家
        raise OSError("被擋")
    assert rf.run(e, date(2027, 1, 2), bad, pause=0) == 5
    assert len(tries) == 3 and not db.get_kv(e, rf.KEY) and not rows(e, 2026, 10)  # 連三個月失敗就先停


def test_mirror_picks_up_companies_added_later(e, tmp_path):
    """本機那份平常只抓最新的月份；以前的月份後來補了公司，也要跟著補到。"""
    mirror = db.get_engine(f"sqlite:///{tmp_path / 'm.sqlite'}")
    add = lambda sid, day, m: db.upsert(e, db.month_revenue, [{"stock_id": sid, "date": day, "revenue_year": 2026, "revenue_month": m, "revenue": 1.0}])  # noqa: E731
    add("1", "2026-11-01", 10), add("1", "2026-12-01", 11)
    db.sync_mirror(e, mirror, "2025-01-01")
    add("2", "2026-11-01", 10)
    db.sync_mirror(e, mirror, "2025-01-01")
    assert set(rows(mirror, 2026, 10)) == {"1", "2"}
