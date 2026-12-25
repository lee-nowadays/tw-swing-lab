"""月營收公布期間（次月 10 日前）：還沒公布的公司先列上個月的、標出月份；比例、排行、創高名單只用同一個月。資料都是假的。"""

import pandas as pd
import pytest

from test_dashboard import fake_stocks, market_prices
from twswing.analysis.panel import build_panel
from twswing.web import dashboard

NEW = 5  # 已經公布 11 月的家數


def _frames(day: str, n_new: int = NEW):
    mp = market_prices("2025-06-01")
    dates = sorted(mp.loc[mp.stock_id == "TAIEX", "date"].unique())
    fs = fake_stocks(dates, n=40)
    ids = list(fs.stock_id.unique())
    rows = []
    for m in range(1, 24):  # 2025-01～2026-11
        y, mth = 2025 + (m - 1) // 12, (m - 1) % 12 + 1
        for k, s in enumerate(ids[:n_new] if (y, mth) == (2026, 11) else ids):
            up = 2.0 if (y, mth) == (2026, 11) else 1.5 if k % 2 else 0.8  # 11 月年增 100%；10 月一半 +50%、一半 −20%
            rows.append({"stock_id": s, "date": f"{y + (mth == 12)}-{mth % 12 + 1:02d}-01", "revenue_year": y,
                         "revenue_month": mth, "revenue": 1e9 * (up if y == 2026 else 1.0)})
    stocks = pd.DataFrame({"stock_id": ids, "name": ids, "market": "twse", "industry": "半導體業", "is_common": True})
    prices = pd.concat([mp, fs], ignore_index=True)
    return ids, dict(prices=prices[prices["date"] <= day], stocks=stocks, revenue=pd.DataFrame(rows), inst=None, us=None,
                     actions=pd.DataFrame(columns=["stock_id", "date", "kind", "before_price", "after_price"]))


def _out(day, n_new=NEW):
    ids, fr = _frames(day, n_new)
    out = dashboard.clean(dashboard.compute(**fr))
    scr = out.pop("_screener")
    return ids, out["revenue"], scr, {r["id"]: r for r in (dict(zip(scr["cols"], v)) for v in scr["data"])}


@pytest.fixture(scope="module")
def publishing():
    return _out("2026-12-04")


def test_companies_not_out_yet_show_last_month_with_its_month(publishing):
    ids, _, scr, rows = publishing
    assert (scr["rev_month"], scr["rev_coverage"]["status"], scr["rev_coverage"]["complete"]) == (202611, "publishing", None)
    assert scr["rev_coverage"]["prior_month"] == 202610 and scr["rev_coverage"]["reported"] == NEW
    new, old = rows[ids[0]], rows[ids[NEW + 1]]
    assert (new["rv"], new["ry"], new.get("rvm")) == (20.0, 100.0, None)
    assert (old["rv"], old["rvm"]) == ((8.0, 202610) if (NEW + 1) % 2 == 0 else (15.0, 202610))
    assert old["ry"] == (-20.0 if (NEW + 1) % 2 == 0 else 50.0) and old["rm"] == 0.0
    assert all(rows[i]["rvm"] == 202610 for i in ids[NEW:])


def test_market_statistics_stay_on_one_month(publishing):
    _, rv, _, _ = publishing
    assert rv["latest_month"] == 202610 and rv["reported_common"] == 40 and rv["complete"] is True
    assert rv["pos_yoy_pct"] == 50.0 and rv["with_yoy"] == 40  # 全是 10 月；混進 11 月的會變高
    assert {x["yoy"] for x in rv["accel_top"]} <= {50.0, -20.0}
    p = rv["pending"]
    assert (p["latest_month"], p["reported_common"], p["prev_reported"], p["expected"]) == (202611, NEW, 40, 40)
    assert (p["status"], p["complete"], p["deadline"]) == ("publishing", None, "2026-12-10")


@pytest.mark.parametrize("day,n_new,complete", [("2026-12-14", NEW, False), ("2026-12-04", 40, True), ("2026-12-14", 40, True)])
def test_after_deadline_or_complete_is_as_before(day, n_new, complete):
    ids, rv, scr, rows = _out(day, n_new)
    assert "rvm" not in scr["cols"] and "prior_month" not in scr["rev_coverage"]
    assert "pending" not in rv and "tsmc_month" not in rv
    assert rv["latest_month"] == 202611 and rv["complete"] is complete and rv["reported_common"] == n_new
    if n_new < 40:
        assert rows[ids[-1]].get("rv") is None  # 過了 10 日還沒公布的，照舊是空的


def test_tsmc_shows_its_own_month():
    ids, fr = _frames("2026-12-04")
    for sid, want in ((ids[0], 202611), (ids[-1], 202610)):  # 已經公布／還沒公布
        f = {k: (v.replace({"stock_id": {sid: "2330"}}) if isinstance(v, pd.DataFrame) else v) for k, v in fr.items()}
        rv = dashboard.compute(**f)["revenue"]
        assert rv["tsmc_month"] == want and rv["tsmc"][0]["yoy"] == (100.0 if want == 202611 else 50.0)


def test_first_month_ever_has_nothing_to_fall_back_to():
    ids, fr = _frames("2026-12-04")
    fr["revenue"] = fr["revenue"].query("revenue_year == 2026 and revenue_month == 11")
    out = dashboard.compute(**fr)
    assert "pending" not in out["revenue"] and "prior_month" not in out["_screener"]["rev_coverage"]


def test_trading_signals_do_not_move(monkeypatch):
    """個股候選和模擬帳戶讀的是 build_panel 的 revenue_high／revenue_yoy，和這裡的顯示無關。"""
    _, fr = _frames("2026-12-04")
    args = (fr["prices"], fr["actions"], None, fr["revenue"], fr["stocks"])
    before, raw = build_panel(*args), fr["revenue"].copy()
    dashboard.compute(**fr)
    pd.testing.assert_frame_equal(fr["revenue"], raw)
    after = build_panel(*args)
    pd.testing.assert_frame_equal(before.revenue_high, after.revenue_high)
    pd.testing.assert_frame_equal(before.revenue_yoy, after.revenue_yoy)
