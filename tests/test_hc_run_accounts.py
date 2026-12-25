"""模擬帳戶和模擬組合：重算不越過沒收齊的日子；寫到一半失敗、再跑一次成交不會少也不會重複。行情是假的。"""

import pytest
from sqlalchemy import select

from test_web import FakeFetch, NOW, accounts, copy_engine, engine, full_sqlite  # noqa: F401
from twswing.web import daily, db


def test_recompute_does_not_step_over_an_incomplete_day(engine, tmp_path, monkeypatch):  # noqa: F811
    eng = copy_engine(engine, tmp_path)
    fetch = FakeFetch(missing={"2026-12-17": ["上櫃行情"]})
    assert daily.run("2026-12-17", engine=eng, fetch=fetch, side_jobs=False, now=NOW) == 0
    before = accounts(eng)
    monkeypatch.setattr(db, "get_engine", lambda url=None: eng)
    assert daily.main(["--recompute"]) == 0
    assert accounts(eng) == before
    db.set_kv(eng, "incomplete_days", {"days": {}})
    assert daily.main(["--recompute"]) == 0
    assert {u for u, _ in accounts(eng).values()} == {"2026-12-17"}


def trades(eng):
    t = db.portfolio_trades
    df = db.read_df(eng, select(t).where(t.c.date > "2026-12-16"))
    df = df[~df["portfolio_id"].str.startswith("paper")].drop(columns="id")
    return sorted(map(str, df.to_dict("records")))


def equity(eng):
    t = db.portfolio_equity
    df = db.read_df(eng, select(t).where(~t.c.portfolio_id.like("paper%")))
    return sorted(map(str, df.to_dict("records")))


def test_portfolio_day_is_saved_whole_or_not_at_all(engine, tmp_path, monkeypatch):  # noqa: F811
    from twswing.sim.engine import Trade
    real = daily.run_portfolio

    def with_trade(pid, *a, **k):  # 每一組那天都有一筆成交
        curve, ts = real(pid, *a, **k)
        return curve, [Trade("2026-12-17", "1101", "buy", 1000, 10.0, "測試", None, 20.0)]
    monkeypatch.setattr(daily, "run_portfolio", with_trade)

    def step(eng):
        errors = []
        daily.compute_and_store(eng, "2026-12-17", errors=errors)
        return errors

    def fresh(name):
        (tmp_path / name).mkdir()
        eng = copy_engine(engine, tmp_path / name)
        fetch = FakeFetch()
        daily.store_day(eng, fetch(eng, "2026-12-17", "auto", "2026-12-16"))
        return eng
    good = fresh("good")
    assert step(good) == []
    assert len(trades(good)) == 5

    from sqlalchemy import event
    eng, hit = fresh("bad"), []

    def boom(conn, cursor, sql, params, context, many):
        if "INSERT INTO portfolio_trades" in sql and not hit:
            hit.append(1)
            raise RuntimeError("連線斷了")
    event.listen(eng, "before_cursor_execute", boom)
    assert any("模擬組合沒更新" in x for x in step(eng))
    assert hit and "2026-12-16" in {u for p, (u, _) in accounts(eng).items() if not p.startswith("paper")}
    assert step(eng) == []
    assert trades(eng) == trades(good) and equity(eng) == equity(good)
    assert step(eng) == [] and trades(eng) == trades(good)  # 同一天再跑一次不重複
