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
