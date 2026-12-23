"""你自己輸入的資料備份、還原（web/backup）。"""

import pytest
from sqlalchemy import insert

from twswing.web import backup, db


@pytest.fixture()
def eng(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'b.sqlite'}")
    db.init_db(e)
    return e


def test_export_then_restore_into_empty_db(eng, tmp_path):
    with eng.begin() as c:
        c.execute(insert(db.holdings).values(stock_id="0050", shares=1000, cost=150.0, bought_on="2026-01-05", stop=140.0,
                                             note="假資料"))
    db.set_kv(eng, "settings", {"fee_discount": 0.28})
    db.set_kv(eng, "backtest", {"x": "y" * 300_000})  # 大的算出來的資料不備份
    data = backup.export(eng)
    assert len(data["tables"]["holdings"]) == 1 and data["tables"]["holdings"][0]["stop"] == 140.0
    assert "settings" in data["kv"] and "backtest" not in data["kv"]
    e2 = db.get_engine(f"sqlite:///{tmp_path / 'c.sqlite'}")
    db.init_db(e2)
    assert backup.restore(e2, data)["holdings"] == 1
    assert backup.export(e2)["tables"]["holdings"][0]["stock_id"] == "0050"
    with pytest.raises(RuntimeError):
        backup.restore(e2, data)  # 已經有資料：不蓋掉
