"""美股模擬帳戶：成交、費用、股息、分割、設定。假資料，不連網路。"""

import pytest

from twswing.sim import us_paper as sim
from twswing.web import db, us_paper

D = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21"]


def rows(on=(1, 1, 0, 0, 1, 1), o=(100, 101, 102, 90, 91, 95), c=(100, 102, 98, 91, 94, 96)):
    return [{"d": d, "o": float(a), "c": float(b), "on": bool(s), "x": 0.012 if s else -0.02} for d, a, b, s in zip(D, o, c, on)]


def test_trades_at_the_next_open_with_costs():
    r = sim.replay(rows(), {}, D[0], 10_000, True)
    buy2, sell, buy = r["trades"]
    assert (buy["date"], sell["date"], buy2["date"]) == (D[1], D[3], D[5])  # 收盤看燈號，隔天開盤做
    assert buy["price"] == pytest.approx(101 * 1.0005) and sell["price"] == pytest.approx(90 * 0.9995)
    n = buy["shares"]
    assert n == int(10_000 / (101 * 1.0005 * 1.0025)) and buy["fee"] == pytest.approx(n * buy["price"] * 0.0025)
    cash = 10_000 - n * buy["price"] - buy["fee"]
    assert r["curve"][0] == {"date": D[0], "equity": 10_000} and r["curve"][1]["equity"] == pytest.approx(cash + n * 102)
    cash += n * sell["price"] - sell["fee"]
    assert r["curve"][3]["equity"] == r["curve"][4]["equity"] == pytest.approx(cash)
    assert sell["pnl"] == pytest.approx(cash - 10_000)
    assert r["equity"] == pytest.approx(r["cash"] + r["position"]["shares"] * 96) and r["order"] is None


def test_minimum_fee_and_never_negative_cash():
    r = sim.replay(rows(on=(1,) * 6), {}, D[0], 5_000, True)
    assert r["trades"][0]["fee"] == 15 and 0 <= r["cash"] < 102
    assert sim.replay(rows(), {}, D[0], 50, True)["trades"] == []  # 買不起一股


def test_hold_buys_once_and_rule_waits():
    off = rows(on=(0,) * 6)
    assert sim.replay(off, {}, D[0], 10_000, True)["equity"] == 10_000
    h = sim.replay(off, {}, D[0], 10_000, False)
    assert len(h["trades"]) == 1 and h["trades"][0]["date"] == D[1] and h["mdd"] < -0.08


def test_pending_order_on_the_last_day():
    r = sim.replay(rows(on=(1, 1, 1, 1, 1, 0)), {}, D[0], 10_000, True)
    assert r["order"]["side"] == "sell" and "放現金" in r["order"]["reason"]
    assert sim.replay(rows(), {}, "2026-12-22", 10_000, True) is None  # 還沒到開始日


def test_dividend_needs_shares_the_night_before_and_pays_70_percent():
    r = sim.replay(rows(), {D[1]: 1.0, D[3]: 1.0, D[4]: 1.0}, D[0], 10_000, True)
    got = [t for t in r["trades"] if t["side"] == "dividend"]
    assert [t["date"] for t in got] == [D[3]]  # 買進當天不算、賣出當天還算、空手不算
    assert got[0]["pnl"] == pytest.approx(got[0]["shares"] * 0.7) == pytest.approx(r["dividends_total"])


def test_split_rescales_the_old_rows():
    old = {"rows": rows(), "divs": {D[0]: 2.0}}
    new = [{**r, "o": r["o"] / 2, "c": r["c"] / 2} for r in rows()[2:]]
    m = sim.merge(old, new, {D[3]: 0.5})
    assert [x["c"] for x in m["rows"]] == [r["c"] / 2 for r in rows()] and m["divs"] == {D[0]: 1.0, D[3]: 0.5}
    a, b = (sim.replay(x["rows"], {}, D[0], 100_000, True)["return"] for x in (old, m))
    assert a == pytest.approx(b, abs=0.002)
    assert sim.merge(old, [], {}) == old and sim.merge(None, rows(), {})["rows"] == rows()


@pytest.fixture
def site(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path}/x.sqlite")
    db.init_db(e)
    db.upsert(e, db.us_prices, [{"stock_id": "QQQ", "date": r["d"], "open": r["o"], "high": r["o"], "low": r["o"], "close": r["c"],
                                 "adj_close": r["c"], "volume": 1} for r in rows()])
    db.upsert(e, db.us_daily, [{"date": r["d"], "on": r["on"], "exposure": 1.0, "detail": {"dist": r["x"]}} for r in rows()[1:]])
    return e


def account(v, key):
    return next(a for a in v["accounts"] if a["id"] == key)


def test_first_run_starts_on_the_latest_day(site):
    assert us_paper.view(site) is None
    us_paper.step(site)
    v = us_paper.view(site)
    assert v["config"]["start_on"] == v["data_date"] == D[-1] and v["config"]["earliest_start"] == D[1]
    assert v["next_session"] == "2026-12-22" and len(account(v, "rule")["curve"]) == 1
    db.set_kv(site, "us_dividends", {"QQQ": {D[3]: 1.0}})
    us_paper.set_config(site, 20_000, D[1])
    us_paper.step(site)  # 再跑不會改設定
    v = us_paper.view(site)
    assert v["config"]["capital"] == 20_000 and account(v, "rule")["started_on"] == D[1]
    assert account(v, "qqq")["dividends_total"] > 0


def test_old_rows_survive_the_two_year_cleanup(site):
    us_paper.step(site)
    db.prune_us(site, D[3])
    us_paper.step(site)
    assert [r["d"] for r in db.get_kv(site, "us_paper_bars")["rows"]] == D[1:]


def test_config_limits(site):
    with pytest.raises(ValueError):
        us_paper.set_config(site, 30_000, None)  # 還沒有資料
    us_paper.step(site)
    for cap, day in ((100, None), (30_000, "2026-12-14"), (30_000, "2027-01-04"), (30_000, "abc")):
        with pytest.raises(ValueError):
            us_paper.set_config(site, cap, day)
    assert us_paper.set_config(site, 30_000, None)["start_on"] == "2026-12-22"
    assert "equity" not in account(us_paper.view(site), "rule")
