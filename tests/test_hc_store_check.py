"""scripts/check_corporate_actions.py：列出重複和可疑的除權息紀錄，而且不改資料。數字都是編的。"""

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select

from twswing.web import db

spec = importlib.util.spec_from_file_location(
    "check_corporate_actions", Path(__file__).parents[1] / "scripts" / "check_corporate_actions.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def a(sid, day, kind, before, after):
    return {"stock_id": sid, "date": day, "kind": kind, "before_price": before, "after_price": after}


@pytest.fixture
def eng(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'c.sqlite'}")
    db.init_db(e)
    db.upsert(e, db.corporate_actions, [
        a("1001", "2026-07-01", "dividend", 50.0, 48.0), a("1001", "2026-07-01", "reference", 50.0, 47.5),  # 重複
        a("1002", "2026-07-01", "dividend", 50.0, 48.0), a("1002", "2026-07-02", "reference", 48.0, 48.5),
        a("1003", "2026-12-23", "reference", 34.9, 34.0),  # 參考價＝收盤
        a("1004", "2026-12-24", "reference", 500.0, 22.0),  # 參考價＝收盤，差很多
        a("1005", "2026-12-24", "reference", 20.0, 40.0),  # 收盤 41：真的參考價
        a("1006", "2026-12-22", "reference", 34.9, 34.0)])  # 比 12/23 早
    db.upsert(e, db.prices, [{"stock_id": s, "date": d, "open": c, "high": c, "low": c, "close": c, "volume": 1,
                              "turnover": 1} for s, d, c in (
        ("1003", "2026-12-23", 34.0), ("1004", "2026-12-24", 22.0), ("1005", "2026-12-24", 41.0),
        ("1006", "2026-12-22", 34.0))])
    return e


def test_lists_duplicates_and_suspicious_rows_without_changing(eng, monkeypatch, capsys):
    before = db.read_df(eng, select(db.corporate_actions)).to_dict("records")
    assert set(check.duplicates(eng)["stock_id"]) == {"1001"}
    s = check.suspicious(eng)
    assert dict(zip(s["stock_id"], s["big"])) == {"1003": False, "1004": True}
    monkeypatch.setattr(db, "get_engine", lambda url=None: eng)
    assert check.main([]) == 0
    text = capsys.readouterr().out
    assert "1 組" in text and "2 筆" in text and "1005" not in text and "1006" not in text
    assert db.read_df(eng, select(db.corporate_actions)).to_dict("records") == before


def test_connection_is_read_only(eng):
    with pytest.raises(Exception, match="readonly"):
        check.read_only(eng, db.corporate_actions.delete().returning(db.corporate_actions.c.stock_id))
    assert len(db.read_df(eng, select(db.corporate_actions))) == 8


def test_nothing_to_report(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'empty.sqlite'}")
    db.init_db(e)
    assert check.report(e).splitlines() == ["1. 同一檔同一天有兩筆以上：0 組",
                                            "2. 2026-12-23 起，參考價等於當天收盤的 reference：0 筆"]
