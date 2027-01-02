"""市場頁：類股加權、排行、一般股票不含息、月營收新高不知道、剛上市的日均和波動（1/2 整站檢查）。資料都是編的，不用資料庫。"""
import numpy as np
import pandas as pd
import pytest

from twswing.web import dashboard
from twswing.web.dashboard import compute, equal_vs_index, no_dividend_close, revenue_metrics, top_moves
from twswing.web.stockpage import screener_rows

DATES = [d.date().isoformat() for d in pd.bdate_range("2025-10-29", periods=300)]
IDS = [str(9700 + k) for k in range(1, 31)]  # 產業對照表裡沒有的代號
NO_ACTS = pd.DataFrame(columns=["stock_id", "date", "kind", "before_price", "after_price"])


def bars(sid, close, to=1e8, dates=DATES):
    close = np.broadcast_to(np.asarray(close, float), len(dates))
    to = np.broadcast_to(np.asarray(to, float), len(dates))
    return pd.DataFrame({"stock_id": sid, "date": dates, "open": close, "high": close, "low": close, "close": close, "volume": to / close, "turnover": to})


def last(changes, base=100.0, n=len(DATES)):
    """平平的，最後幾天才動：changes 是最後那幾天的收盤。"""
    return np.r_[np.full(n - len(changes), base), changes]


def run(stocks, actions=NO_ACTS, revenue=None, market=20000.0, industry="半導體業"):
    """stocks：{代號: (收盤, 成交值)}，其他補成不動的。"""
    have = {**{s: (100.0, 1e8) for s in IDS}, **stocks}
    prices = pd.concat([bars("TAIEX", market), *(v if isinstance(v, pd.DataFrame) else bars(s, *v) for s, v in have.items())], ignore_index=True)
    info = pd.DataFrame({"stock_id": list(have), "name": [f"測{s}" for s in have], "market": "twse", "industry": industry,
                         "is_common": [not s.startswith("00") for s in have]})
    out = compute(prices, actions, None, revenue, info, None)
    assert not [k for k in out if k.endswith("_error") or k == "screener_error"], out.get("screener_error")
    return dashboard.clean(out)


def test_sector_weight_is_from_before_the_move():
    """平常成交很少、今天爆量漲停的一檔：不能靠今天的量把整個類股拉上去。"""
    hot = np.full(len(DATES), 1e7)
    hot[-1] = 1e11
    [s] = run({IDS[0]: (last([110.0]), hot)})["sectors"]
    assert s["r1"][0] == 0 and s["r1"][1] == pytest.approx(10 * 1e7 / (29e8 + 1e7), abs=0.01)
    hot[-5:] = 1e11  # 5 天前開始爆量：5 日那欄的權重也要看爆量之前
    [s] = run({IDS[0]: (last([110.0, 120, 130, 140, 150]), hot)})["sectors"]
    assert s["r5"][1] == pytest.approx(50 * 1e7 / (29e8 + 1e7), abs=0.02)


def test_one_big_stock_leads_its_sector():
    """一檔平常就占大半成交：它漲，類股就是漲，就算多數小的在跌。"""
    small = {s: (last([99.0]), 1e7) for s in IDS[1:]}
    [s] = run({IDS[0]: (last([103.0]), 1e9), **small})["sectors"]
    assert s["r1"] == [-1.0, pytest.approx((3 * 1e9 - 29 * 1e7) / (1e9 + 29 * 1e7), abs=0.01)] and s["r1"][1] > 1.5


def test_turnover_rank_has_etfs_and_every_field():
    m = run({"0050": (last([100.0, 100, 100, 100, 100, 102]), 5e9), "00631L": (50.0, 4e9), IDS[0]: (100.0, 6e9)})["movers"]
    top = m["turnover_top"]
    assert [x["id"] for x in top[:3]] == [IDS[0], "0050", "00631L"] and len(top) == 15
    assert top[1] == {"id": "0050", "name": "測0050", "ind": "ETF", "close": 102.0, "ret": 2.0, "to": 50.0, "spike": 1.0, "ret5": 2.0}
    assert all(v is not None for x in top for v in x.values())
    assert not any(x["id"].startswith("00") for k in ("up", "down", "limit_up") for x in m[k])


def test_limit_up_ties_are_ordered_by_turnover():
    ups = {IDS[k]: (last([109.6 + k / 50]), (20 - k) * 1e8) for k in range(12)}  # 12 檔漲停，% 最小的成交最多
    downs = {IDS[k]: (last([90.4 - (k - 15) / 50]), (30 - k) * 1e8) for k in range(15, 27)}
    m = run({**ups, **downs, IDS[28]: (last([108.0]), 9e10), IDS[29]: (last([92.0]), 9e10)})["movers"]
    assert [x["id"] for x in m["up"]] == IDS[:10] and [x["id"] for x in m["down"]] == IDS[15:25]
    r = pd.Series({"a": 0.05, "b": 0.099, "c": 0.0951, "d": 0.03})
    assert list(top_moves(r, pd.Series({"a": 9.0, "b": 1.0, "c": 2.0, "d": 5.0}), up=True)) == ["c", "b", "a", "d"]  # 沒漲停的照漲幅
    new = pd.Series({"a": False, "b": True, "c": False, "d": False})  # 剛上市沒有漲跌幅限制：漲 50% 排第一，不當成漲停
    assert list(top_moves(r.replace(0.099, 0.5), pd.Series({"a": 9.0, "b": 1.0, "c": 2.0, "d": 5.0}), up=True, free=new)) == ["b", "c", "a", "d"]
    assert list(top_moves(-r.replace(0.099, 0.5), pd.Series({"a": 9.0, "b": 1.0, "c": 2.0, "d": 5.0}), up=False, free=new)) == ["b", "c", "a", "d"]


def test_everyday_stocks_exclude_dividends_like_the_index():
    """大盤和每一檔同一天因為除息掉 4%：兩條線要一樣。分割的照樣還原。"""
    drop = np.r_[np.full(280, 100.0), np.full(20, 96.0)]
    day = DATES[280]
    acts = pd.DataFrame([{"stock_id": s, "date": day, "kind": "dividend", "before_price": 100.0, "after_price": 96.0} for s in IDS[1:]]
                        + [{"stock_id": IDS[0], "date": day, "kind": "split", "before_price": 100.0, "after_price": 25.0}])
    out = run({**{s: (drop, 1e8) for s in IDS}, IDS[0]: (np.r_[np.full(280, 100.0), np.full(20, 24.0)], 1e8)}, acts, market=drop * 200)
    for p in out["eq_vs_index"]["periods"].values():
        assert p["taiex"][-1] == p["median"][-1] == p["mean"][-1] == 96.0
    [s] = out["sectors"]
    assert s["r20"] == [0.0, pytest.approx(-4 / 30, abs=0.01)]  # 其他地方照舊用含息的還原價


def test_no_dividend_close_same_as_stock_page():
    raw = pd.DataFrame({"A": [100.0, 96.0, 24.0]}, index=DATES[:3])
    acts = pd.DataFrame([{"stock_id": "A", "date": DATES[1], "kind": "dividend", "before_price": 100.0, "after_price": 96.0},
                         {"stock_id": "A", "date": DATES[2], "kind": "split", "before_price": 96.0, "after_price": 24.0}])
    assert list(no_dividend_close(raw, acts)["A"]) == [25.0, 24.0, 24.0] and list(raw["A"]) == [100.0, 96.0, 24.0]
    assert no_dividend_close(raw, NO_ACTS).equals(raw) and no_dividend_close(raw, None).equals(raw)
    assert equal_vs_index(raw.iloc[:1], raw.iloc[:1] * 1e9, raw["A"].iloc[:1], 0)["median"] == [100.0]


def revenue(months):
    """months：{代號: 最近幾個月的營收，新的在後面}，最後一個月是 2026-11。"""
    rows = []
    for s, v in months.items():
        for k, x in enumerate(reversed(v)):
            t = 2026 * 12 + 10 - k
            rows.append({"stock_id": s, "date": f"{(t + 1) // 12}-{(t + 1) % 12 + 1:02d}-01", "revenue_year": t // 12, "revenue_month": t % 12 + 1, "revenue": x})
    return pd.DataFrame(rows)


def test_record_revenue_is_unknown_under_12_months():
    up, flat = [1e9 + k * 1e7 for k in range(24)], [2e9, *[1e9] * 22, 9e8]
    rev = revenue({IDS[0]: up, IDS[1]: flat, IDS[2]: up[-1:], IDS[3]: up[-11:], IDS[4]: up[-12:]})
    high = revenue_metrics(rev)[2]["high12"]
    assert [None if pd.isna(high[s]) else bool(high[s]) for s in IDS[:5]] == [True, False, None, None, True]
    out = run({}, revenue=rev)
    rows = {x["id"]: x for x in screener_rows(out["_screener"])}
    assert [rows[s]["rh"] for s in IDS[:5]] == [True, False, None, None, True]
    assert out["revenue"]["high12_count"] == 2 and {x["id"] for x in out["revenue"]["highs"]} == {IDS[0], IDS[4]}


def test_new_listing_average_and_volatility():
    """上市 16 天的：日均只平均上市之後的日子；不滿 15 天的兩個都留空。停牌的日子照舊算 0。"""
    wave = lambda n: 100 + np.arange(n) % 2  # noqa: E731
    old = bars(IDS[2], 100.0, 1e9).drop(index=[len(DATES) - 3, len(DATES) - 4])
    rows = {x["id"]: x for x in screener_rows(run({IDS[0]: bars(IDS[0], wave(16), 1e9, DATES[-16:]), IDS[1]: bars(IDS[1], wave(5), 1e9, DATES[-5:]), IDS[2]: old})["_screener"])}
    assert rows[IDS[0]]["to"] == 10.0 and rows[IDS[0]]["vol"] > 0
    assert rows[IDS[1]]["to"] is None and rows[IDS[1]]["vol"] is None and rows[IDS[1]]["r1"] is not None
    assert rows[IDS[2]]["to"] == 9.0
