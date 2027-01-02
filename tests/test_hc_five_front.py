"""持倉有分割、減資還沒登記時，/api/holdings 帶 split 給畫面提醒。代號、價格、股數都是編的。

設了 TEST_PG_URL 就改用測試用的 Postgres（hc_holdings_helper.py）。
"""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from hc_holdings_helper import fresh_url
from twswing.web import api, db

TODAY = datetime.now(timezone(timedelta(hours=8))).date()
ago = lambda n: (TODAY - timedelta(days=n)).isoformat()  # noqa: E731
D = ago(40)  # 分割那天
SID = "1199"


class Site:
    def __init__(self, url):
        self.eng = db.get_engine(url)
        db.init_db(self.eng)
        self.c = TestClient(api.app)
        self.bars({ago(100): 200.0, ago(41): 200.0, D: 50.5, ago(1): 48.0})
        self.act("split", 200.0, 50.0)

    def bars(self, days, sid=SID):
        db.upsert(self.eng, db.prices, [dict(stock_id=sid, date=d, open=p, high=p, low=p, close=p, volume=1, turnover=1)
                                        for d, p in days.items()])

    def act(self, kind, before, after, day=D, sid=SID):
        db.upsert(self.eng, db.corporate_actions,
                  [dict(stock_id=sid, date=day, kind=kind, before_price=before, after_price=after)])

    def clear_acts(self):
        with self.eng.begin() as conn:
            conn.execute(db.corporate_actions.delete())

    def hold(self, registered=60, bought=ago(100), shares=1000, cost=180.0, stop=None, sid=SID):
        """registered：幾天前登記的"""
        with self.eng.begin() as conn:
            at = datetime.now(timezone.utc) - timedelta(days=registered)
            return conn.execute(db.holdings.insert().values(
                stock_id=sid, shares=shares, cost=cost, bought_on=bought, stop=stop, created_at=at)).inserted_primary_key[0]

    def row(self, hid):
        return next(h for h in self.c.get("/api/holdings").json() if h["id"] == hid)

    def split(self, hid):
        return self.row(hid).get("split")

    def entry(self, hid, kind, day, **kw):
        kw = {"fee": 0, **kw} if kind == "buy" else kw  # 這裡測的不是手續費
        r = self.c.post(f"/api/holdings/{hid}/entries", json={"kind": kind, "date": day, **kw})
        assert r.status_code == 200, r.text
        return r.json()

    def sell_before_we_know(self, hid, day=ago(10)):
        """白天就記了賣出，網站晚上才有那天分割的資料"""
        self.clear_acts()
        r = self.c.post(f"/api/holdings/{hid}/sell", json={"shares": 400, "price": 48, "sold_on": day})
        assert r.status_code == 200, r.text
        self.act("split", 200.0, 50.0)

    def match(self, hid, **kw):
        r = self.c.put(f"/api/holdings/{hid}/match", json=kw)
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def s(tmp_path, monkeypatch):
    with fresh_url(tmp_path) as url:
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setattr(api, "_engine", None)
        site = Site(url)
        yield site
        site.eng.dispose()


# ---------- 要提醒的 ----------

def test_split_after_registering_gives_the_new_count(s):
    x = s.split(s.hold())
    assert (x["date"], x["up"], x["shares"]) == (D, 4, 4000)


def test_no_purchase_date_uses_the_day_it_was_registered(s):
    assert s.split(s.hold(bought=None))["shares"] == 4000
    assert s.split(s.hold(bought=None, registered=5)) is None


def test_buys_before_and_after_the_split(s):
    """分割前加買的也要乘；分割那天和之後買的已經是新的股數"""
    hid = s.hold()
    s.entry(hid, "buy", ago(50), shares=100, price=200)
    s.entry(hid, "buy", D, shares=30, price=50)
    s.entry(hid, "buy", ago(10), shares=7, price=48)
    assert s.split(hid)["shares"] == 1100 * 4 + 30


def test_recording_what_we_suggest_makes_it_right_and_stops(s):
    hid = s.hold()
    s.entry(hid, "buy", D, shares=30, price=50)
    s.entry(hid, "split", D, shares=s.split(hid)["shares"] - 1030)
    assert s.split(hid) is None
    assert s.row(hid)["shares"] == 4030
    assert s.row(hid)["cost"] == pytest.approx((180 * 1000 + 50 * 30) / 4030, abs=1e-3)


def test_two_splits_one_after_the_other(s):
    s.act("split", 50.0, 25.0, day=ago(20))
    hid = s.hold()
    assert (s.split(hid)["date"], s.split(hid)["shares"]) == (D, 4000)
    s.entry(hid, "split", D, shares=3000)
    assert (s.split(hid)["date"], s.split(hid)["shares"]) == (ago(20), 8000)
    s.entry(hid, "split", ago(20), shares=4000)
    assert s.split(hid) is None


def test_only_the_split_after_buying(s):
    s.act("split", 50.0, 25.0, day=ago(20))
    assert s.split(s.hold(registered=30, bought=ago(30), cost=50))["date"] == ago(20)


def test_an_old_buy_typed_in_after_the_split_at_the_old_price(s):
    """分割之後才補登分割前的買進：均價就是那天分割前的價位，看得出股數也是分割前的"""
    assert s.split(s.hold(registered=0, cost=199.0))["shares"] == 4000


# ---------- 不能亂提醒的 ----------

@pytest.mark.parametrize("bought", [D, ago(37)])
def test_bought_on_the_split_day_or_later(s, bought):
    assert s.split(s.hold(registered=30, bought=bought, cost=50.0)) is None
    assert s.split(s.hold(registered=60, bought=bought, cost=50.0)) is None


def test_registered_after_the_split_with_the_broker_numbers(s):
    assert s.split(s.hold(registered=30, shares=4000, cost=45.0)) is None
    assert s.split(s.hold(registered=30, cost=None)) is None


def test_dividends_and_small_reference_moves(s):
    s.clear_acts()
    s.act("dividend", 200.0, 150.0)
    s.act("reference", 200.0, 150.0)  # 同一天已經有除權息的
    s.act("reference", 48.0, 43.5, day=ago(20))  # 漲跌幅限制內
    assert s.split(s.hold()) is None


def test_us_stock_and_a_split_we_have_no_price_for_yet(s):
    s.act("split", 200.0, 50.0, sid="QQQ")
    assert s.split(s.hold(sid="QQQ")) is None
    s.bars({ago(41): 200.0}, sid="1198")
    s.act("split", 200.0, 50.0, sid="1198")
    assert s.split(s.hold(sid="1198")) is None  # 收盤還是分割前的，畫面沒有不對


@pytest.mark.parametrize("day,kind", [(D, "split"), (ago(45), "split"), (ago(0), "split"), (D, "stock_dividend")])
def test_already_recorded_on_a_nearby_day_or_as_stock_dividend(s, day, kind):
    hid = s.hold()
    s.entry(hid, kind, day, shares=3000)
    assert s.split(hid) is None


def test_small_stock_dividend_is_not_the_split(s):
    hid = s.hold()
    s.entry(hid, "stock_dividend", ago(20), shares=50)
    assert s.split(hid)["shares"] == 4000


# ---------- 照券商改 ----------

def test_match_after_the_split_leaves_a_trace_even_without_entries(s):
    hid = s.hold()
    r = s.match(hid, shares=4000, cost=45.0, bought_on=ago(100))
    assert s.split(hid) is None
    assert [(e["kind"], e["shares"], e["price"]) for e in r["entries"]] == [("open", 1000, 180.0), ("match", 4000, 45.0)]
    assert (s.row(hid)["shares"], s.row(hid)["cost"], s.row(hid)["bought_on"]) == (4000, 45.0, ago(100))
    # 復原（刪掉那筆）：回到原本的數字，提醒也回來
    s.c.delete(f"/api/holdings/{hid}/entries/{r['entries'][-1]['id']}")
    assert (s.row(hid)["shares"], s.row(hid)["cost"]) == (1000, 180.0)
    assert s.split(hid)["shares"] == 4000


@pytest.mark.parametrize("with_entries", [False, True])
def test_match_with_the_same_numbers_means_checked(s, with_entries):
    hid = s.hold()
    if with_entries:
        s.entry(hid, "cash_dividend", ago(50), amount=10)
    s.match(hid, shares=1000, cost=180.0)
    assert s.split(hid) is None
    n = len(s.c.get(f"/api/holdings/{hid}/entries").json()["entries"])
    s.match(hid, shares=1000, cost=180.0)  # 沒有要登記的分割了：照舊不多記一筆
    assert len(s.c.get(f"/api/holdings/{hid}/entries").json()["entries"]) == n


@pytest.mark.parametrize("body", [{"shares": 4000, "cost": None}, {"shares": 4000, "cost": 45.0, "bought_on": ago(90)}])
def test_match_that_stays_without_entries(s, body):
    hid = s.hold()
    assert s.match(hid, **body)["entries"] == []
    assert s.split(hid) is None


def test_match_without_a_split_still_edits_in_place(s):
    s.clear_acts()
    hid = s.hold()
    assert s.match(hid, shares=900, cost=170.0)["entries"] == []


def test_match_before_the_split_does_not_count(s):
    hid = s.hold()
    s.entry(hid, "cost_adjust", ago(45), price=170)
    assert s.split(hid)["shares"] == 4000


# ---------- 算不準股數的 ----------

@pytest.mark.parametrize("kind,before,after,up,down", [
    ("capital_reduction", 10.0, 14.3, None, None),  # 可能有退現金
    ("capital_reduction", 10.0, 20.0, None, None),
    ("split", 10.0, 100.0, None, 10),  # 十股併一股：零頭換現金
    ("split", 100.0, 66.7, None, None),
    ("reference", 200.0, 160.0, None, None),
    ("reference", 20.0, 40.0, None, None),
    ("reference", 200.0, 50.5, None, None),  # 沒有參考價、拿那天的收盤當的
])
def test_do_not_guess(s, kind, before, after, up, down):
    s.clear_acts()
    s.act(kind, before, after)
    x = s.split(s.hold())
    assert (x["kind"], x["up"], x["down"], x["shares"]) == (kind, up, down, None)


def test_reference_with_a_whole_ratio_is_a_split(s):
    s.clear_acts()
    s.act("reference", 188.65, 47.16)
    assert s.split(s.hold())["shares"] == 4000


def test_sold_after_the_split_without_entries(s):
    """沒有明細、分割之後又賣過：分割前有幾股只能用猜的"""
    hid = s.hold()
    s.sell_before_we_know(hid)
    assert (s.split(hid)["sold"], s.split(hid)["shares"], s.split(hid)["sale"]) == (True, None, ago(10))


@pytest.mark.parametrize("with_entry", [True, False])
@pytest.mark.parametrize("day", [D, ago(10)])
def test_sold_first_then_the_site_notices_the_split(s, with_entry, day):
    """最容易碰到的：分割後先記了賣出，晚上網站才提醒。直接記分割會擋（均價、賺賠會錯，12/26）；照說的刪掉、記分割、再記賣出就對。"""
    hid = s.hold(cost=200.0)
    if with_entry:
        s.entry(hid, "cash_dividend", ago(50), amount=10)
    s.sell_before_we_know(hid, day)
    was = s.row(hid)
    assert was["split"]["sale"] == day
    r = s.c.post(f"/api/holdings/{hid}/entries", json={"kind": "split", "date": D, "shares": 3000})
    assert r.status_code == 422 and "先到賣出紀錄刪掉那筆" in r.json()["detail"] and s.row(hid) == was
    s.c.delete(f"/api/trades/{s.c.get('/api/trades').json()[0]['id']}")
    assert (s.split(hid)["shares"], s.split(hid)["sale"]) == (4000, None)
    s.entry(hid, "split", D, shares=3000)
    r = s.c.post(f"/api/holdings/{hid}/sell", json={"shares": 400, "price": 48, "sold_on": day}).json()
    assert (s.split(hid), s.row(hid)["shares"], s.row(hid)["cost"]) == (None, 3600, 50) and r["pnl"] + r["fees"] == pytest.approx(-800)


# ---------- 其他 ----------

def test_holdings_still_open_when_the_check_breaks(s, monkeypatch):
    hid = s.hold()
    monkeypatch.setattr("twswing.web.splits.events", lambda *a: 1 / 0)
    assert s.row(hid)["shares"] == 1000


def test_same_limit_as_the_daily_update():
    from twswing.web import sources, splits
    assert splits.JUMP_LIMIT == sources.JUMP_LIMIT


def test_reading_changes_nothing(s):
    s.hold()
    dump = lambda: [db.read_df(s.eng, t.select()).to_dict("records") for t in (db.holdings, db.holding_entries)]  # noqa: E731
    before = dump()
    s.c.get("/api/holdings")
    assert dump() == before


def test_rule_line_does_not_say_the_old_stop_was_hit(s):
    s.bars({ago(41): 20000.0, ago(1): 20000.0}, sid="TAIEX")
    hid = s.hold(stop=160.0)
    text = str([r for r in api.holding_rules(api.engine()) if r["holding_id"] == hid])
    assert "已碰到" not in text
    s.clear_acts()
    assert "已碰到" in str(api.holding_rules(api.engine()))


# ---------- 審查時找到的錯誤提醒 ----------

def test_match_on_the_split_day_before_our_update(s):
    """分割當天、晚上更新前就照券商改好了：更新後不能又叫人記一次（會變成 16 倍）。"""
    s.clear_acts()
    hid = s.hold()
    s.match(hid, shares=4000, cost=45.0)
    s.act("split", 48.0, 12.0, day=ago(0))
    s.bars({ago(0): 12.0})
    assert s.split(hid) is None


def test_broker_average_that_happens_to_equal_the_first_price(s):
    """分批買很久、分割後才照券商登記：均價剛好接近第一次買的舊價位，不能當成分割前的股數。"""
    s.bars({ago(900): 60.0, ago(500): 120.0, ago(41): 188.0, D: 47.5, ago(1): 90.0}, sid="1197")
    s.act("split", 188.0, 47.0, sid="1197")
    assert s.split(s.hold(registered=1, bought=ago(900), cost=42.0, shares=10000, sid="1197")) is None
