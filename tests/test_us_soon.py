"""美股下次財報日期、放空餘額、美元匯率。假資料，不連網路。"""

from datetime import datetime, timezone

from twswing.data import us_soon as data
from twswing.web import db, us_pages
from twswing.web import us_soon as job

HEAD = "accountingYearMonthNumber|symbolCode|issueName|currentShortPositionQuantity|previousShortPositionQuantity|stockSplitFlag|daysToCoverQuantity|settlementDate\n"
FILE = HEAD + "20261130|AAA|A Corp|1500000|1000000||2.44|2026-11-30\n20261130|BRK.B|Berkshire|300|0||1|2026-11-30\n20261130|SPL|Split|800|100|S|3|2026-11-30\n20261130|BAD|Bad||||x|2026-11-30\n"
NOW = datetime(2026, 12, 26, 3, tzinfo=timezone.utc)


def test_parse_and_view():
    rows = data.parse_short(FILE)
    assert set(rows) == {"AAA", "BRKB", "SPL"}
    assert data.short_view(rows["AAA"], 10e6) == {"n": 1500000, "pct": 15.0, "chg": 50.0, "days": 2.4}
    assert data.short_view(rows["AAA"], 1e6)["pct"] is None  # 流通股數不對
    assert data.short_view(rows["BRKB"], None) == {"n": 300, "pct": None, "chg": None, "days": 1.0}
    assert data.short_view(rows["SPL"], None)["chg"] is None  # 分割前後不能比
    assert data.short_view(None, 1) is None


def test_finds_the_newest_file_and_stops_at_the_saved_one():
    asked = []

    def get(url):
        asked.append(url[-12:-4])
        return FILE if "20261130" in url else None
    r = data.latest_short("2026-12-26", None, get, lambda s: None)
    assert r["date"] == "2026-11-30" and asked[0] == "20261225" and "20261226" not in asked  # 週末不問
    asked.clear()
    assert data.latest_short("2026-12-26", "2026-11-30", get, lambda s: None) is None and "20261130" not in asked


def engine(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path}/x.sqlite")
    db.init_db(e)
    db.set_kv(e, "us_universe", [{"id": t, "en": t, "ind": "金融", "sp": True, "nd": False} for t in ("AAA", "BRK-B")])
    return e


def test_job_and_pages(tmp_path, capsys):
    e = engine(tmp_path)
    info = {"AAA": {"day": "2027-01-21", "est": False, "float": 10e6}, "BRK-B": {"day": "2026-12-20", "est": True, "float": None}}
    assert job.run(e, lambda t: info.get(t) or {"day": None, "est": True, "float": None}, lambda u: FILE if "20261130" in u else None, lambda s: None, NOW) == 0
    s = us_pages.soon(e, "2026-12-24")
    assert s["AAA"] == {"next": {"day": "2027-01-21", "est": False}, "short": {"n": 1500000, "pct": 15.0, "chg": 50.0, "days": 2.4, "date": "2026-11-30"}}
    assert s["BRK-B"]["next"] is None and s["BRK-B"]["short"]["n"] == 300  # 日期過了不顯示

    def broken(url):
        raise OSError("AAA")
    assert job.run(e, lambda t: 1 / 0, broken, lambda s: None, NOW) == 1  # 都抓不到：變紅，舊的留著
    assert us_pages.soon(e, "2026-12-24") == s
    assert "AAA" not in capsys.readouterr().out


def test_screener_columns(tmp_path):
    e = engine(tmp_path)
    db.set_kv(e, "us_screener", {"date": "2026-12-24", "cols": ["id", "c"], "data": [["AAA", 1.0], ["SPY", 2.0]]})
    r = us_pages.screener(e)
    assert r["cols"][-3:] == ["nd_day", "nd_est", "sp"] and r["data"][0][-3:] == [None, None, None]
    db.set_kv(e, "us_soon", {"info": {"AAA": {"day": "2027-01-21", "est": True, "float": 10e6}}, "short": {"date": "2026-11-30", "rows": data.parse_short(FILE)}})
    assert us_pages.screener(e)["data"][0][-3:] == ["2027-01-21", True, 15.0]
    row = data.parse_short(FILE)["AAA"]
    db.set_kv(e, "us_soon", {"info": {"TSM": {"day": None, "est": True, "float": 10e6}}, "short": {"date": "2026-11-30", "rows": {"TSM": row}}})
    assert us_pages.soon(e, "2026-12-24")["TSM"]["short"]["pct"] is None  # ADR 不算占比


def test_fx(tmp_path):
    e = engine(tmp_path)
    assert us_pages.fx(e) is None
    db.set_kv(e, "us_dashboard", {"date": "2026-12-24", "indexes": {"TWD=X": {"date": "2026-12-24", "close": 31.25}}})
    assert us_pages.fx(e) == {"rate": 31.25, "date": "2026-12-24"}
