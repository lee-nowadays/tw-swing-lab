"""美股季營收、每股盈餘：整理規則、抓不到時留舊的、API。全部用假資料，不連網路。"""

from twswing.data import us_fin
from twswing.web import db, us_pages
from twswing.web import us_fin as job

ENDS = ["2025-10-31", "2026-01-31", "2026-04-30", "2026-07-31", "2026-10-31"]


def raw(revs=(100, 110, 120, 130, 150), eps=(1.0, 1.1, 1.2, 1.3, 1.5), sh=100.0, ends=ENDS, ccy="USD"):
    shs = sh if isinstance(sh, (list, tuple)) else [sh] * len(ends)
    return {"ccy": ccy, "q": [{"end": e, "rev": r, "eps": p, "ni": None if p is None else p * 100.0, "sh": s}
                              for e, r, p, s in zip(ends, revs, eps, shs)][::-1]}


def test_year_over_year():
    s = us_fin.summarize(raw())
    assert [x["end"] for x in s["q"]] == ENDS
    assert s["yoy"] == 50.0 and s["eps_ly"] == 1.0


def test_52_week_year_still_matches_and_missing_quarter_does_not():
    ends = ["2025-11-01", "2026-01-31", "2026-05-02", "2026-08-01", "2026-10-31"]
    assert us_fin.summarize(raw(ends=ends))["yoy"] == 50.0
    s = us_fin.summarize(raw(revs=(None, 110, 120, 130, 150), eps=(None, 1.1, 1.2, 1.3, 1.5)))  # 缺去年同季：不拿別季比
    assert len(s["q"]) == 4 and s["yoy"] is None and s["eps_ly"] is None


def test_missing_middle_quarter_shows_as_an_empty_row():
    r = raw()
    del r["q"][1]  # 少了 2026-07-31
    s = us_fin.summarize(r)
    assert [x["end"] for x in s["q"]] == ENDS and s["q"][3] == {"end": "2026-07-31", "rev": None, "eps": None} and s["yoy"] == 50.0
    late = raw(ends=["2025-08-31", "2025-11-30", "2026-02-28", "2026-05-31", "2026-09-30"])  # 改會計年度，隔四個月：不是漏掉
    assert len(us_fin.summarize(late)["q"]) == 5


def test_eps_before_a_split_is_left_blank():
    r = raw(eps=(10.0, 11.0, 12.0, 1.3, 1.5), sh=(10, 10, 10, 100, 100))
    s = us_fin.summarize(r)
    assert [x["eps"] for x in s["q"]] == [None, None, None, 1.3, 1.5]
    assert s["yoy"] == 50.0 and s["eps_ly"] is None


def test_eps_that_does_not_match_net_income_is_left_blank():
    r = raw()
    r["q"][0]["eps"] = 15.0  # 淨利 ÷ 股數是 1.5
    assert us_fin.summarize(r)["q"][-1]["eps"] is None


def test_foreign_currency_gives_revenue_only():
    s = us_fin.summarize(raw(ccy="TWD"))
    assert s["ccy"] == "TWD" and s["yoy"] == 50.0 and all(x["eps"] is None for x in s["q"]) and s["eps_ly"] is None
    assert us_fin.summarize(raw(ccy=None)) is None


def test_loss_last_year_or_zero_revenue_has_no_growth():
    assert us_fin.summarize(raw(revs=(0, 1, 1, 1, 2)))["yoy"] is None
    assert us_fin.summarize({"ccy": "USD", "q": []}) is None


def test_fetch_retries_and_hides_errors(capsys):
    tries = []

    def fetch(t, currency):
        tries.append((t, currency))
        if t == "BAD" or (t == "SLOW" and tries.count((t, currency)) == 1):
            raise RuntimeError(f"no data for {t}")
        return raw()
    got = us_fin.fetch_all(["AAA", "SLOW", "BAD"], {"AAA"}, fetch, lambda s: None)
    assert set(got) == {"AAA", "SLOW"} and ("AAA", False) in tries and ("SLOW", True) in tries
    assert "BAD" not in "".join(capsys.readouterr())


def test_job_keeps_the_old_numbers(tmp_path, capsys):
    e = db.get_engine(f"sqlite:///{tmp_path}/x.sqlite")
    db.init_db(e)
    db.set_kv(e, "us_universe", [{"id": t, "en": t, "ind": "資訊科技", "sp": True, "nd": False} for t in ("AAA", "BBB")])
    assert job.run(e, lambda t, c: raw(), lambda s: None) == 0
    older = raw(revs=(90, 100, 110, 120), eps=(1, 1, 1, 1), ends=["2025-07-31", *ENDS[:3]])
    assert job.run(e, lambda t, c: older if t == "AAA" else None, lambda s: None) == 1  # 幾乎都抓不到：變紅，但舊的留著
    by = us_pages.fins(e)
    assert by["AAA"]["q"][-1]["end"] == by["BBB"]["q"][-1]["end"] == ENDS[-1]
    assert "AAA" not in capsys.readouterr().out


def test_screener_gets_the_latest_quarter(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path}/x.sqlite")
    db.init_db(e)
    db.set_kv(e, "us_screener", {"date": "2026-12-24", "cols": ["id", "c"], "data": [["AAA", 1.0], ["OLD", 2.0], ["ETF", 3.0]]})
    s = us_fin.summarize(raw())
    old = us_fin.summarize(raw(ends=["2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30"]))
    assert us_pages.screener(e)["data"][0] == ["AAA", 1.0, None, None, None]  # 還沒抓過季報也打得開
    db.set_kv(e, "us_fin", {"at": "x", "by": {"AAA": s, "OLD": old}})
    r = us_pages.screener(e)
    assert r["cols"] == ["id", "c", "ry", "eps", "qe"]
    assert r["data"] == [["AAA", 1.0, 50.0, 1.5, "2026-10-31"], ["OLD", 2.0, None, None, None], ["ETF", 3.0, None, None, None]]
