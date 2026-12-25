"""你登記的持股那幾句：收盤剛好等於停損價、收盤價停在比較早的那天。"""
from datetime import date, timedelta

import pandas as pd

from twswing import siteinfo
from twswing.web import api, db


def test_close_equal_to_stop_is_not_called_below():
    up, same, down = (siteinfo.stock_rule_lines(c, stop=92)[0] for c in (92.05, 92.00, 91.95))
    assert "沒碰到" in up and "還在停損價之上" in up
    assert "已碰到" in same and "剛好在停損價" in same and "之下" not in same
    assert "已碰到" in down and "在停損價之下" in down


def test_old_close_says_which_day():
    stop, ma = siteinfo.stock_rule_lines(80, stop=40, ma_n=20, ma=79, as_of="2026-10-05")
    assert stop == "你設的停損價 40：規則目前是沒碰到（10/5 收盤 80 還在停損價之上）。"
    assert ma == "20 日線（79.00）：規則目前是 10/5 收盤還在線上。"
    assert siteinfo.stock_rule_lines(80, stop=40)[0] == "你設的停損價 40：規則目前是沒碰到（收盤 80 還在停損價之上）。"


def test_holding_rules_name_the_day_only_when_behind_taiex(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'x.sqlite'}")
    db.init_db(e)
    days = [d.date().isoformat() for d in pd.bdate_range(end=date.today() - timedelta(days=1), periods=60)]
    bar = lambda sid, d, px: {"stock_id": sid, "date": d, "open": px, "high": px, "low": px, "close": px, "volume": 1000, "turnover": 1000}  # noqa: E731
    rows = [bar("TAIEX", d, 20000.0) for d in days] + [bar("2998", d, 50.0) for d in days] + [bar("2999", d, 80.0) for d in days[:30]]
    with e.begin() as conn:
        conn.execute(db.prices.insert(), rows)
        conn.execute(db.holdings.insert(), [{"stock_id": s, "shares": 1000, "cost": 10.0, "stop": 40.0} for s in ("2998", "2999")])
    got = {r["stock_id"]: r["lines"] for r in api.holding_rules(e)}
    m, d = (int(x) for x in days[29].split("-")[1:])
    assert all(f"{m}/{d} 收盤" in line for line in got["2999"])
    assert "（收盤 50 還在停損價之上）" in got["2998"][0]
