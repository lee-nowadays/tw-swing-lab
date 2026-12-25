"""抓資料、存資料這一段的回歸測試（12/25）：除權息同一天只留一筆、不比價列、來源壞掉、股票清單更新。
數字都是編的。"""

import copy

import pandas as pd
import pytest
from sqlalchemy import select

import test_sources as ts
from twswing.web import attention, daily, db
from twswing.web import sources as s

DAY, PREV = ts.DAY, "2026-12-15"


@pytest.fixture
def eng(tmp_path):
    e = db.get_engine(f"sqlite:///{tmp_path / 'main.sqlite'}")
    db.init_db(e)
    return e


# ---------- 除權息、減資：一檔一天只留一筆 ----------

def act(kind, after, sid="1101", before=35.8):
    return {"stock_id": sid, "date": DAY, "kind": kind, "before_price": before, "after_price": after}


def day_data(actions=(), missing=(), source="exchange", ids=("1101", "2330")):
    p = pd.DataFrame([{"stock_id": i, "date": DAY, "open": 34.0, "high": 34.0, "low": 34.0, "close": 34.0,
                       "volume": 1000, "turnover": 34000} for i in ("TAIEX", *ids)])
    return s.DayData(DAY, p, actions=pd.DataFrame(list(actions)), source=source, missing=list(missing))


def saved_actions(e) -> list[tuple]:
    df = db.read_df(e, select(db.corporate_actions)).sort_values(["stock_id", "date", "kind"])
    return [(r.stock_id, r.kind, r.after_price) for r in df.itertuples(index=False)]


@pytest.mark.parametrize("first,second,want", [
    (act("reference", 34.0), act("dividend", 34.8), ("1101", "dividend", 34.8)),
    (act("dividend", 34.8), act("reference", 34.0), ("1101", "dividend", 34.8)),
    (act("split", 1.6), act("reference", 1.5), ("1101", "split", 1.6)),
    (act("reference", 34.0), act("reference", 34.5), ("1101", "reference", 34.5)),
])
def test_one_event_per_stock_and_day(eng, tmp_path, first, second, want):
    mirror = db.get_engine(f"sqlite:///{tmp_path / 'mirror.sqlite'}")
    other = {**act("dividend", 9.0, "2330"), "date": PREV}  # 別天、別檔的不能動
    db.upsert(eng, db.corporate_actions, [other])
    daily.store_day(eng, day_data([first], missing=["上市法人"]))
    db.sync_mirror(eng, mirror, "2026-01-01")
    daily.store_day(eng, day_data([second], missing=["上市法人"]))
    db.sync_mirror(eng, mirror, "2026-01-01", DAY)
    assert saved_actions(eng) == [want, ("2330", "dividend", 9.0)]
    assert saved_actions(mirror) == saved_actions(eng)


def test_rerun_drops_reference_that_is_no_longer_derived(eng):
    """重抓那天、資料齊了：這次沒再推出來的 reference 拿掉。沒抓齊、或那檔這次沒有行情時不動。"""
    db.upsert(eng, db.corporate_actions, [act("reference", 34.0), act("reference", 50.0, "3105"),
                                          act("dividend", 9.0, "2330")])
    both = [("1101", "reference", 34.0), ("2330", "dividend", 9.0), ("3105", "reference", 50.0)]
    daily.store_day(eng, day_data(missing=["上市除權息"]))
    assert saved_actions(eng) == both
    daily.store_day(eng, day_data(source="finmind"))
    assert saved_actions(eng) == both
    daily.store_day(eng, day_data())
    assert saved_actions(eng) == both[1:]


def test_mirror_follows_rows_removed_from_main(eng, tmp_path):
    """主資料庫裡手動刪掉的舊除權息，鏡像（Actions 快取裡那份）也要跟著沒有。"""
    mirror = db.get_engine(f"sqlite:///{tmp_path / 'mirror.sqlite'}")
    old = {**act("reference", 34.0), "date": "2026-12-01"}
    db.upsert(eng, db.corporate_actions, [old, act("dividend", 9.0, "2330")])
    db.sync_mirror(eng, mirror, "2026-01-01")
    assert len(saved_actions(mirror)) == 2
    with eng.begin() as conn:
        conn.execute(db.corporate_actions.delete().where(db.corporate_actions.c.date == "2026-12-01"))
    db.sync_mirror(eng, mirror, "2026-01-01")
    assert saved_actions(mirror) == [("2330", "dividend", 9.0)]


# ---------- 抓資料 ----------

class Http(ts.FakeHttp):
    """rows：上市行情多加幾列；fail：網址含這些字就抓不到；over：{網址片段: 回傳內容}。"""

    def __init__(self, rows=(), fail=(), over=None):
        super().__init__()
        self.rows, self.fail, self.over = rows, fail, over or {}

    def json(self, url):
        if any(f in url for f in self.fail):
            raise RuntimeError(f"抓不到 {url}")
        for k, v in self.over.items():
            if k in url:
                return v
        p = copy.deepcopy(super().json(url))
        if "MI_INDEX" in url:
            for t in p["tables"]:
                if "證券代號" in (t.get("fields") or []):
                    t["data"] += [list(r) for r in self.rows]
        return p


@pytest.mark.parametrize("url,label", [("TWT49U", "上市除權息"), ("exDailyQ", "上櫃除權息")])
def test_exright_table_down_marks_day_incomplete(url, label):
    d = s.fetch_exchange(DAY, {}, Http(fail=[url]))
    assert d.missing == [label] and s.incomplete_reasons(d, None) == [f"{label}沒抓到"]
    assert any("除權息資料失敗" in n for n in d.notes)


def test_empty_exright_table_is_fine():
    assert s.fetch_exchange(DAY, {}, Http()).missing == []  # 大部分日子沒有人除權息
