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


# 真實的上市「不比價」列（X／0.00）的樣子；價格是編的
def x_row(sid, name, close, mark="X"):
    return [sid, name, "9,386", "11", "320,457", close, close, close, close, mark, "0.00", close, "2", close, "2", "0.00"]


def halted_prev(**older):
    """上一個交易日完整、收盤都等於今天的參考價（沒有人除權息）；older 裡的幾檔最後一筆收盤是更早那天。"""
    q = pd.concat([s.parse_twse_quotes(ts.load("twse_quotes_rwd"), DAY), s.parse_tpex_quotes(ts.load("tpex_quotes"), DAY)])
    ref = q["ref_price"].fillna(q["close"])
    return {**{i: (PREV, float(v)) for i, v in zip(q["stock_id"], ref)},
            **{k: ("2026-12-14", v) for k, v in older.items()}}


@pytest.mark.parametrize("mark,last,close", [("X", 34.9, "34.00"), ("<p>X</p>", 34.9, "34.00"), ("<p> X </p>", 10.0, "11.00")])
def test_no_compare_row_after_untraded_day_is_not_an_event(mark, last, close):
    """前一天沒成交、今天不比價：漲跌是真的，不能把今天的收盤當成參考價、記成除權息。"""
    d = s.fetch_exchange(DAY, halted_prev(**{"2722": last}), Http([x_row("2722", "甲", close, mark)]), PREV)
    assert "2722" in set(d.prices["stock_id"])
    assert d.actions.to_dict("records") == [] and d.missing == [] and d.notes == []


def test_no_compare_row_with_big_gap_keeps_close_as_estimate():
    """恢復交易那天是分割：沒有參考價可用，先拿收盤近似（不然還原股價會多一段暴跌），並寫出來給人看。"""
    prev = halted_prev(**{"2722": 500.0})
    d = s.fetch_exchange(DAY, prev, Http([x_row("2722", "甲", "22.00")]), PREV)
    assert d.actions.to_dict("records") == [
        {"stock_id": "2722", "date": DAY, "kind": "reference", "before_price": 500.0, "after_price": 22.0}]
    assert d.notes == ["恢復交易、參考價未知，先用收盤近似：2722 500→22"]


@pytest.mark.parametrize("mark,change,close", [("+", "1.00", "41.00"), ("-", "1.00", "39.00"), ("", "0.00", "40.00")])
def test_signed_row_after_halt_still_uses_true_reference(mark, change, close):
    row = x_row("2722", "甲", close, mark)
    row[10] = change
    d = s.fetch_exchange(DAY, halted_prev(**{"2722": 20.0}), Http([row]), PREV)
    assert dict(zip(d.actions["stock_id"], d.actions["after_price"])) == {"2722": 40.0}
    assert d.notes == []


@pytest.mark.parametrize("url,bad,missing", [
    ("t187ap05_L", {"stat": "系統維護中"}, []),
    ("t187ap05_O", [{"公司代號": "1101", "資料年月": "115/11", "營業收入-當月營收": "1"}], []),
    ("MI_5MINS_HIST", [], []),
    ("afterTrading/otc", [], ["上櫃行情"]),
    ("T86", [], ["上市法人"]),
    ("insti/dailyTrade", [], ["上櫃法人"]),
    ("TWT49U", [], ["上市除權息"]),
    ("exDailyQ", [], ["上櫃除權息"]),
])
def test_wrong_shape_from_side_source_keeps_the_day(url, bad, missing):
    """旁邊的來源改了格式：只少那一份，不能整天丟掉改用 FinMind。"""
    d = s.fetch_exchange(DAY, {}, Http(over={url: bad}))
    assert d.source == "exchange" and d.missing == missing and len(d.notes) == 1
    p = d.prices.set_index("stock_id")
    assert p.loc["0050", "close"] == 86.5 and p.loc["TAIEX", "close"] == 36866.52


def test_wrong_shape_from_main_source_still_falls_back():
    with pytest.raises(Exception):
        s.fetch_exchange(DAY, {}, Http(over={"MI_INDEX": []}))


NEXT = "2026-12-17"  # 固定檔都是 12/16 的內容：問 12/17 卻回 12/16


def redated(name, ymd="20261217"):
    return {**ts.load(name), "date": ymd}


def test_quotes_of_another_day_are_not_stored():
    with pytest.raises(RuntimeError, match="20261216"):
        s.fetch_exchange(NEXT, {}, Http())


def test_side_sources_of_another_day_count_as_missing():
    d = s.fetch_exchange(NEXT, {}, Http(over={"MI_INDEX": redated("twse_quotes_rwd")}))
    assert d.missing == ["上櫃行情", "上市法人", "上櫃法人"]
    assert "3105" not in set(d.prices["stock_id"]) and d.institutional.empty
    good = {"MI_INDEX": "twse_quotes_rwd", "otc": "tpex_quotes", "T86": "twse_insti", "dailyTrade": "tpex_insti"}
    d = s.fetch_exchange(NEXT, {}, Http(over={k: redated(v) for k, v in good.items()}))
    assert d.missing == [] and set(d.prices["date"]) == {NEXT} == set(d.institutional["date"])


@pytest.mark.parametrize("date", [None, "", "115/12/17", "20261217~20261217"])
def test_other_date_formats_are_not_judged(date):
    over = {"MI_INDEX": redated("twse_quotes_rwd", date), "otc": redated("tpex_quotes", date),
            "T86": redated("twse_insti", date), "dailyTrade": redated("tpex_insti", date)}
    assert s.fetch_exchange(NEXT, {}, Http(over=over)).missing == []


def test_closed_day_with_another_date_is_still_no_data():
    """休市那天沒有行情、只有日期：照舊當成沒有資料，不能變成失敗去用 FinMind。"""
    d = s.fetch_exchange(NEXT, {}, Http(over={"MI_INDEX": {"stat": "很抱歉，沒有符合條件的資料!", "date": "20261216"}}))
    assert d.empty and d.source == "exchange"


# ---------- 股票清單 ----------

def with_stocks(*rows):
    d = day_data(ids=[r[0] for r in rows])
    d.stocks = pd.DataFrame(rows, columns=["stock_id", "name", "market"])
    return d


def stock_row(e, sid):
    df = db.read_df(e, select(db.stocks).where(db.stocks.c.stock_id == sid))
    r = df.iloc[0]
    return r["name"], r["market"], r["industry"], bool(r["is_common"])


def test_stock_list_follows_the_exchange(eng):
    """興櫃轉上市、上櫃轉上市、改名：照交易所的更新；產業別留著，普通股重新判斷。"""
    db.upsert(eng, db.stocks, [
        {"stock_id": "7777", "name": "舊名", "market": "emerging", "industry": "生技醫療業", "is_common": False},
        {"stock_id": "7765", "name": "轉板", "market": "tpex", "industry": "半導體業", "is_common": True},
        {"stock_id": "7001", "name": "甲", "market": "emerging", "industry": "創新板股票", "is_common": False},
        {"stock_id": "9101", "name": "乙", "market": "twse", "industry": "存託憑證", "is_common": False},
        {"stock_id": "0050", "name": "元大台灣50", "market": "twse", "industry": "ETF", "is_common": False},
        {"stock_id": "7002", "name": "丙", "market": "twse", "industry": "其他業", "is_common": True},
        {"stock_id": "7003", "name": "丁", "market": "twse", "industry": "其他業", "is_common": True},
        {"stock_id": "7004", "name": "今天沒成交", "market": "tpex", "industry": "其他業", "is_common": True}])
    daily.store_day(eng, with_stocks(
        ("7777", "新名", "twse"), ("7765", "轉板", "twse"), ("7001", "甲", "twse"), ("9101", "乙", "twse"),
        ("0050", "元大台灣50", "twse"), ("7002", "丙-創", "twse"), ("7003", "", "twse"), ("8888", "全新", "tpex"),
        ("8889", "全新-創", "twse")))
    assert stock_row(eng, "7777") == ("新名", "twse", "生技醫療業", True)
    assert stock_row(eng, "7765") == ("轉板", "twse", "半導體業", True)
    assert stock_row(eng, "7001")[3] is False and stock_row(eng, "9101")[3] is False
    assert stock_row(eng, "0050") == ("元大台灣50", "twse", "ETF", False)
    assert stock_row(eng, "7002") == ("丙-創", "twse", "其他業", False)
    assert stock_row(eng, "7003") == ("丁", "twse", "其他業", True)  # 交易所那列沒有名稱：不能清空
    assert stock_row(eng, "7004") == ("今天沒成交", "tpex", "其他業", True)
    assert stock_row(eng, "8888") == ("全新", "tpex", None, True)
    assert stock_row(eng, "8889") == ("全新-創", "twse", None, False)


def test_rerun_of_old_day_does_not_bring_back_old_market(eng):
    daily.store_day(eng, with_stocks(("7765", "新名", "twse")))
    old = with_stocks(("7765", "舊名", "tpex"), ("8888", "漏掉的", "tpex"))
    old.day, old.prices = PREV, old.prices.assign(date=PREV)
    daily.store_day(eng, old)
    assert stock_row(eng, "7765")[:2] == ("新名", "twse")
    assert stock_row(eng, "8888")[:2] == ("漏掉的", "tpex")


def test_unchanged_stock_rows_are_not_rewritten(eng, monkeypatch):
    d = with_stocks(("7777", "甲", "twse"), ("0050", "元大台灣50", "twse"))
    daily.store_day(eng, d)
    written = []
    real = db.upsert
    monkeypatch.setattr(db, "upsert", lambda e, t, rows, **k: (written.append(t.name), real(e, t, rows, **k))[1]
                        if len(rows) else 0)
    daily.store_day(eng, d)
    assert "stocks" not in written


def test_moved_stock_is_checked_against_its_new_market(eng):
    """上櫃轉上市後被列注意股：要查上市的名單，不能還查上櫃的就說沒有。"""
    db.upsert(eng, db.stocks, [{"stock_id": "7765", "name": "轉板", "market": "tpex", "industry": "半導體業",
                                "is_common": True}])
    daily.store_day(eng, with_stocks(("7765", "轉板", "twse")))
    at = f"{DAY}T22:00:00+08:00"
    saved = {"date": DAY, "got": {n: at for n in attention.LISTS}, "lists": {n: {} for n in attention.LISTS}}
    for n, v in attention.LISTS.items():
        if v[1] == "twse" and v[2] == "notice":
            saved["lists"][n] = {"7765": {"kind": "notice"}}
    assert attention.check(saved, "7765", stock_row(eng, "7765")[1], DAY, NEXT)[0] == "listed"
