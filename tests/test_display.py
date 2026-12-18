"""頁面顯示用的計算：一般股票中位數、產業別、52 週新高口徑、融資券依日期算變化、Beta 的相關係數。
只用 pandas／numpy，不用資料庫。"""
import json

import numpy as np
import pandas as pd
import pytest

from synthetic import fake_stocks, market_prices
from twswing.web import chips, dashboard
from twswing.web.stockpage import _beta, _corr, credit_view, screener_rows


def _days(n, start="2025-01-01"):
    return [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, periods=n)]


# ---------- 加權指數 vs 一般股票 ----------

def test_median_of_holdings_not_compounded_daily_median():
    """每天隨機 40% 的股票漲 3%、60% 跌 1%：每天的中位數都是 -1%，連乘下去很慘；
    但每檔自己抱著其實是賺的。新算法要看到每檔自己的累積報酬。"""
    rng = np.random.default_rng(0)
    days, n, T = _days(121), 400, 120
    rets = np.where(rng.random((T, n)) < 0.4, 0.03, -0.01)
    px = np.vstack([np.ones(n), np.cumprod(1 + rets, axis=0)]) * 50
    C = pd.DataFrame(px, index=days, columns=[f"s{i}" for i in range(n)])
    TO = pd.DataFrame(1e8, index=days, columns=C.columns)
    mk = pd.Series(np.linspace(100, 110, len(days)), index=days)
    out = dashboard.equal_vs_index(C, TO, mk, 120)
    old = (1 + (C / C.shift(1) - 1).median(axis=1).fillna(0)).cumprod().iloc[-1] * 100
    expect = (C.iloc[-1] / C.iloc[0]).median() * 100
    assert old < 40  # 舊算法：每天中位數連乘，掉到 30 左右
    assert out["median"][-1] == pytest.approx(expect, rel=1e-4) and out["median"][-1] > 150
    assert out["median"][0] == out["mean"][0] == out["taiex"][0] == 100
    assert out["taiex"][-1] == pytest.approx(110)
    assert out["n"] == n and len(out["dates"]) == len(out["median"]) == 121 and out["start"] == days[0]
    # 等權平均＝每天所有股票平均報酬連乘：每天 0.4×3% − 0.6×1% 附近
    assert out["mean"][-1] == pytest.approx((1 + (C / C.shift(1) - 1).mean(axis=1).fillna(0)).cumprod().iloc[-1] * 100, abs=0.01)


def test_new_listing_and_delisting_do_not_drag():
    """基期後才上市的不算；中途下市的停在最後一個收盤，不會讓線突然跳。成交太少的不算。"""
    days = _days(61)
    C = pd.DataFrame({"a": np.linspace(100, 120, 61), "b": np.linspace(100, 120, 61), "c": np.linspace(100, 120, 61)},
                     index=days)
    C["new"] = np.nan
    C.loc[days[30]:, "new"] = np.linspace(100, 10, 31)  # 中途上市後一路跌 90%
    C.loc[days[40]:, "c"] = np.nan  # 中途下市
    C["thin"] = np.linspace(100, 10, 61)  # 一路跌，但基期前幾乎沒成交
    TO = pd.DataFrame(5e7, index=days, columns=C.columns)
    TO["thin"] = 1e6
    mk = pd.Series(100.0, index=days)
    out = dashboard.equal_vs_index(C, TO, mk, 60)
    assert out["n"] == 3  # a、b、c
    med = out["median"]
    assert all(b >= a - 1e-9 for a, b in zip(med, med[1:]))  # 一路往上，沒有被新上市、下市的拉下來
    assert med[-1] == pytest.approx(120)
    assert out["mean"][-1] == pytest.approx(120, rel=1e-3)


def test_dashboard_has_periods():
    mp = market_prices("2024-11-01")
    dates = sorted(mp.loc[mp.stock_id == "TAIEX", "date"].unique())
    fs = fake_stocks(dates, n=60)
    ids = fs.stock_id.unique()
    stocks = pd.DataFrame({"stock_id": ids, "name": ids, "market": "twse", "industry": "電子工業", "is_common": True})
    out = dashboard.clean(dashboard.compute(pd.concat([mp, fs], ignore_index=True),
                                            pd.DataFrame(columns=["stock_id", "date", "before_price", "after_price"]),
                                            None, None, stocks, None))
    ev = out["eq_vs_index"]
    assert set(ev["periods"]) == {"60", "120", "250"} and ev["min_turnover"] == 20_000_000
    p = ev["periods"]["120"]
    assert p["dates"][-1] == out["date"] and len(p["median"]) == 121 and p["n"] > 0
    assert "eq_median_index" not in out
    # 52 週新高：首頁的家數和選股表「距 52 週高＝0」的家數一樣
    rows = [x for x in screener_rows(out["_screener"]) if not x["etf"]]
    assert out["breadth"]["new_high"][-1] == sum(1 for x in rows if x["h52"] == 0)
    json.dumps(out, allow_nan=False)


def test_high_52w_needs_a_full_year():
    days = _days(300)
    C = pd.DataFrame({"old": np.linspace(10, 20, 300), "young": np.nan}, index=days)
    C.loc[days[100]:, "young"] = np.linspace(10, 30, 200)
    C.loc[days[150], "old"] = np.nan  # 停牌一天不影響
    h = dashboard.high_52w(C)
    assert h["old"].iloc[-1] == pytest.approx(20) and h["old"].iloc[248] != h["old"].iloc[248]  # 前 249 天沒有
    assert h["young"].isna().all()  # 上市不滿 250 天


# ---------- 產業別 ----------

def test_industry_from_public_csv():
    t = dashboard.industry_table()
    assert t["2382"] == "電腦及週邊設備業" and t["3037"] == "電子零組件業" and t["2327"] == "電子零組件業"
    assert "電子工業" not in set(t.values())
    stocks = pd.DataFrame({"stock_id": ["2382", "3037", "2327", "9999", "8888"], "market": "twse",
                           "industry": ["電子工業", "電子工業", "電子工業", "電子通路類", ""]})
    got = list(dashboard.display_industry(stocks))
    assert got[:3] == ["電腦及週邊設備業", "電子零組件業", "電子零組件業"]
    assert got[3] == "電子通路"  # 表裡沒有的才用資料庫的（照舊整理寫法）
    assert got[4] == "未分類"


def test_industry_used_for_sectors_and_screener():
    mp = market_prices("2025-06-01")
    dates = sorted(mp.loc[mp.stock_id == "TAIEX", "date"].unique())
    fs = fake_stocks(dates, n=20)
    real = ["2382", "3037", "2327", "2330", "2303", "2454"]
    fake = [f"77{k:04d}" for k in range(14)]  # 公開資料裡沒有的代號
    fs["stock_id"] = fs["stock_id"].map(dict(zip(fs.stock_id.unique(), real + fake)))
    ids = fs.stock_id.unique()
    stocks = pd.DataFrame({"stock_id": ids, "name": ids, "market": "twse", "industry": "電子工業", "is_common": True})
    out = dashboard.compute(pd.concat([mp, fs], ignore_index=True),
                            pd.DataFrame(columns=["stock_id", "date", "before_price", "after_price"]),
                            None, None, stocks, None)
    rows = {x["id"]: x for x in screener_rows(out["_screener"])}
    assert rows["2382"]["ind"] == "電腦及週邊設備業" and rows["3037"]["ind"] == "電子零組件業"
    assert rows["2330"]["ind"] == "半導體業"
    # 不在公開資料裡的假股票才退回資料庫的「電子工業」
    assert {rows[k]["ind"] for k in fake} == {"電子工業"}


# ---------- 融資券：依日期算 5 日變化、斷層斷線 ----------

def test_credit_view_by_date_with_gap():
    days = _days(200)
    old, new = days[100:120], days[195:]  # 中間斷了 75 個交易日，最近只有 5 天
    rows = [{"d": d, "m": 1000 + k, "s": 10, "l": 500, "mu": 1.0} for k, d in enumerate(old + new)]
    cv = credit_view(rows, days)
    assert cv["run"] == 5 and cv["chg5"] is None  # 5 個交易日前那天沒資料：不往回多數幾筆
    ser = cv["series"]
    assert [x["d"] for x in ser] == days[100:]  # 排到交易日上，從第一筆起（最多 120 天）
    gap = [x for x in ser if days[120] <= x["d"] < days[195]]
    assert gap and all(x["m"] is None for x in gap)  # 斷層那段是空的，圖會斷開
    rows += [{"d": days[194], "m": 900, "s": 10, "l": 400, "mu": 1.0}]
    cv = credit_view(rows, days)
    assert cv["run"] == 6 and cv["chg5"] == {"from": days[194], "m": 1024 - 900, "s": 0, "l": 100}
    assert credit_view([], days) == {"series": [], "chg5": None, "run": 0}


def test_stock_metrics_change_by_date():
    """選股表、首頁的融資券 5 日變化也照日期：5 個交易日前那天沒資料就是空的。"""
    mp = market_prices("2025-06-01")
    dates = sorted(mp.loc[mp.stock_id == "TAIEX", "date"].unique())
    fs = fake_stocks(dates, n=5)
    from twswing.analysis.panel import build_panel
    panel = build_panel(pd.concat([mp, fs], ignore_index=True),
                        pd.DataFrame(columns=["stock_id", "date", "before_price", "after_price"]))
    ids = list(fs.stock_id.unique())
    have = dates[-60:-40] + dates[-5:]
    credit = pd.DataFrame([{"stock_id": s, "date": d, "margin": 1000 + k, "margin_limit": 1e5, "short": 1, "sbl": 50}
                           for k, d in enumerate(have) for s in ids])
    m = chips.stock_metrics(credit, panel)
    assert m["md5"].isna().all() and m["mb"].notna().all()
    assert chips.credit_run(credit, panel) == 5
    credit = pd.concat([credit, credit[credit.date == dates[-5]].assign(date=dates[-6], margin=900)])
    m = chips.stock_metrics(credit, panel)
    assert (m["md5"] == 1000 + len(have) - 1 - 900).all()
    assert chips.credit_run(credit, panel) == 6
    mv = chips.market_view(credit, {}, panel, {}, {})
    assert mv["credit_run"] == 6
    v = mv["sbl_total"]["v"]
    assert v[-1] is not None and None in v  # 斷層那段是空的


# ---------- Beta 和相關係數 ----------

def test_corr_with_beta():
    rng = np.random.default_rng(5)
    days = _days(130)
    M = pd.Series(rng.normal(0, 0.01, 130), index=days)
    R = pd.DataFrame({"follow": 1.2 * M + rng.normal(0, 0.002, 130),
                      "own": 0.05 * M + rng.normal(0, 0.04, 130)}, index=days)
    b, c = _beta(R, M), _corr(R, M)
    assert c["follow"] > 0.9 and abs(c["own"]) < 0.3
    assert b["follow"] == pytest.approx(1.2, abs=0.05)
    np.testing.assert_allclose(c, R.iloc[-120:].corrwith(M.iloc[-120:]), atol=1e-9)


# ---------- 月營收收了幾家 ----------

def test_revenue_coverage():
    mp = market_prices("2025-06-01")
    dates = sorted(mp.loc[mp.stock_id == "TAIEX", "date"].unique())
    fs = fake_stocks(dates, n=40)
    ids = list(fs.stock_id.unique())
    rev = pd.DataFrame([{"stock_id": s, "date": f"2026-{m + 1:02d}-10", "revenue_year": 2026, "revenue_month": m,
                         "revenue": 1e9} for m in (9, 10) for s in ids]
                       + [{"stock_id": s, "date": "2026-12-10", "revenue_year": 2026, "revenue_month": 11,
                           "revenue": 1e9} for s in ids[:20]])
    stocks = pd.DataFrame({"stock_id": ids, "name": ids, "market": "twse", "industry": "半導體業", "is_common": True})
    out = dashboard.compute(pd.concat([mp, fs], ignore_index=True),
                            pd.DataFrame(columns=["stock_id", "date", "before_price", "after_price"]),
                            None, rev, stocks, None)
    r = out["revenue"]
    assert r["reported"] == 20 and r["prev_reported"] == 40 and r["complete"] is False
    cov = out["_screener"]["rev_coverage"]
    assert {k: cov[k] for k in ("reported", "prev_reported", "complete", "expected")} == \
        {"reported": 20, "prev_reported": 40, "complete": False, "expected": 40}  # 跟普通股家數比
