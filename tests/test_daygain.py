"""持倉「那一天賺賠多少」（daygain.py）：只測算法，不用資料庫。代號、股數、價格都是編的。"""
from datetime import datetime, timezone

import pandas as pd
import pytest

from twswing.web import daygain

PREV, DAY = "2026-07-01", "2026-07-02"
OLD = datetime(2026, 1, 5, 3, tzinfo=timezone.utc)
NOW = datetime(2026, 7, 2, 6, tzinfo=timezone.utc)  # 台北 7/2 下午


def act(before, after, kind="dividend", day=DAY, sid="9991"):
    return {"stock_id": sid, "date": day, "kind": kind, "before_price": before, "after_price": after}


def one(px=(100.0, 103.0), acts=(), entries=(), trades=(), changed=(), us=False, close=None, newest=DAY, unsure=False, splits=(), twin=False, adj=None, **h):
    """一列持倉在 DAY 的（賺賠, 分母）；算不出來是 None。px：PREV、DAY 的收盤，少一天就是沒有。"""
    sid, m = ("AAAA", "us") if us else ("9991", "tw")
    held = [{"id": 1, "stock_id": sid, "market": m, "shares": 1000, "cost": 90.0, "bought_on": "2026-01-05", "created_at": OLD, **h}]
    if twin:
        held.append({**held[0], "id": 2})
    days = [d for d, p in zip((PREV, DAY), px) if p]
    bars = [{"stock_id": sid, "date": d, "close": p, **({"adj_close": a} if us else {})} for d, p, a in zip((PREV, DAY), px, adj or px) if p]
    rows = [{"id": i, "holding_id": 1, "trade_id": None, "price": None, **x} for i, x in enumerate(entries, 1)]
    sold = [{"id": i, "stock_id": sid, "bought_on": "2026-01-05", "whole": False, **x} for i, x in enumerate(trades, 1)]
    got = daygain.day_gains(held, {sid: close or (days[-1], bars[-1]["close"])}, {sid: bars}, pd.DataFrame(list(acts), columns=list(act(1, 1))),
                            {sid: list(splits)}, rows, sold, [{"hid": 1, "day": d} for d in changed], {m: newest}, unsure)
    return got.get(1)


OPEN = {"kind": "open", "date": "2026-01-05", "shares": 1000, "price": 90.0}


def test_plain_day():
    assert one() == (3000, 100000)
    assert one(bought_on=None) == (3000, 100000)  # 沒填買進日，但早就登記了


def test_ex_dividend_day_is_not_a_loss():
    """除息 4 元、收盤只跌 3 元：那天是賺 1 元，不是賠 3 元。"""
    assert one(px=(100.0, 97.0), acts=[act(100.0, 96.0)]) == (1000, 96000)
    assert one(px=(100.0, 97.0)) == (-3000, 100000)  # 沒有除息紀錄才是真的跌


def test_registered_split_day():
    """一股變四股，那天漲 1 元：登記好的照分割後的股數算；看不出登記過的不猜。"""
    kw = dict(px=(200.0, 51.0), acts=[act(200.0, 50.0, "split")], splits=[DAY], shares=4000)
    extra = {"kind": "split", "date": DAY, "shares": 3000}
    assert one(entries=[OPEN, extra], **kw) == (4000, 200000)
    assert one(entries=[OPEN, {**extra, "date": "2026-06-25"}], **kw) == (4000, 200000)  # 記在停止買賣那幾天
    assert one(entries=[OPEN, {"kind": "match", "date": DAY, "shares": 4000, "price": 22.5}], **kw) == (4000, 200000)
    assert one(created_at=NOW, **kw) == (4000, 200000)  # 那天才照券商登記，已經是分割後的
    assert one(**kw) is None
    assert one(entries=[OPEN, {"kind": "match", "date": "2026-07-04", "shares": 4000, "price": 22.5}], **kw) is None  # 週末才照券商改：那天的明細還是舊股數


def test_bought_that_day_counts_from_the_price_paid():
    assert one(bought_on=DAY, cost=101.0) == (2000, 101000)
    assert one(bought_on=DAY, cost=101.0, px=(None, 103.0)) == (2000, 101000)  # 第一天上市、沒有前一天也算得出來
    assert one(bought_on=DAY, cost=None) is None
    buy = {"kind": "buy", "date": DAY, "shares": 500, "price": 102.0, "fee": 20}
    assert one(entries=[OPEN, buy]) == (3000 + 500, 100000 + 51000)
    assert one(entries=[OPEN, {**buy, "price": None}]) is None
    assert one(entries=[OPEN, {**buy, "date": "2026-07-03"}]) == (3000, 100000)  # 今天才買的，資料還停在前一天
    assert one(bought_on="2026-07-03") == (0, 0)
    assert one(bought_on=None, created_at=NOW) is None  # 沒填買進日、那天才登記：不知道是不是那天買的


def test_moved_in_or_stock_dividend_is_not_a_purchase():
    for kind in ("transfer_in", "stock_dividend"):
        assert one(entries=[OPEN, {"kind": kind, "date": DAY, "shares": 100}]) == (3300, 110000)


def test_sold_part_that_day():
    """賣掉的那 400 股算到賣出價。有沒有明細都一樣。"""
    want = (600 * 3 + 400 * 1, 100000)
    assert one(shares=600, trades=[{"shares": 400, "price": 101.0, "sold_on": DAY}]) == want
    sell = {"kind": "sell", "date": DAY, "shares": 400, "price": 101.0, "trade_id": 1}
    assert one(shares=600, entries=[OPEN, sell], trades=[{"shares": 400, "price": 101.0, "sold_on": DAY}]) == want
    assert one(shares=600, trades=[{"shares": 400, "price": 105.0, "sold_on": "2026-07-03"}]) == (3000, 100000)  # 收盤後隔天才賣
    assert one(shares=600, trades=[{"shares": 400, "price": 101.0, "sold_on": "2026-06-30"}]) == (1800, 60000)
    assert one(shares=600, trades=[{"shares": 400, "price": 101.0, "sold_on": DAY, "whole": True}]) == (1800, 60000)  # 另一批整批賣掉的
    assert one(shares=600, twin=True, trades=[{"shares": 400, "price": 101.0, "sold_on": DAY}]) is None  # 分不出是哪一列賣的


def test_share_count_changed_without_a_price():
    """照券商改了股數：那天的不知道是買是賣、多少錢；之後的日子照常。"""
    assert one(changed=[DAY]) is None and one(changed=["2026-07-03"]) is None
    assert one(changed=[PREV]) == (3000, 100000)
    match = {"kind": "match", "shares": 1500, "price": 95.0}
    assert one(entries=[OPEN, {**match, "date": DAY}], changed=[DAY]) is None
    assert one(entries=[OPEN, {**match, "date": PREV}], changed=[PREV]) == (4500, 150000)
    assert one(entries=[OPEN, {**match, "date": DAY, "shares": 1000}]) == (3000, 100000)  # 只改均價


def test_no_trade_that_day_is_zero():
    """停牌、沒人買賣：大盤有開、這檔沒有新的收盤，就是 0。那天的資料還沒收齊就不知道。"""
    assert one(px=(103.0, None)) == (0, 103000)
    assert one(px=(103.0, None), unsure=True) is None
    assert one(unsure=True) is None  # 有新收盤、但可能漏了除息：不能寫成大賠
    assert one(unsure=True, bought_on=DAY, cost=101.0) == (2000, 101000)
    assert one(px=(103.0, None), us=True) is None  # 美股多半是沒抓到


def test_no_previous_close():
    assert one(px=(None, 103.0)) is None


def test_us_uses_adjusted_close():
    assert one(us=True) == (3000, 100000)
    assert one(us=True, px=(100.0, 99.0), adj=(98.0, 99.0)) == (1000, 98000)  # 配息 2 元那天
    assert one(us=True, adj=(None, None)) is None
    assert one(us=True, splits=[DAY]) is None and one(us=True, splits=[PREV]) == (3000, 100000)
    assert one(us=True, px=(100.0, None), close=(DAY, 103.0)) is None  # 收盤是另一張表的，沒有還原價
    assert one(us=True, px=(100.0, None), close=(DAY, 103.0), bought_on=DAY, cost=101.0) == (2000, 101000)


def test_parts_add_up():
    """買一些、賣一些：賺賠＝收盤市值＋賣出拿到的－前一天市值－買進付的。"""
    rows = [OPEN, {"kind": "sell", "date": PREV, "shares": 200, "price": 99.0}, {"kind": "buy", "date": DAY, "shares": 300, "price": 104.0},
            {"kind": "sell", "date": DAY, "shares": 100, "price": 105.0}]
    assert one(entries=rows) == (pytest.approx(1000 * 103 + 100 * 105 - 800 * 100 - 300 * 104), 800 * 100 + 300 * 104)
