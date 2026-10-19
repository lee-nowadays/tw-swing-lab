import pandas as pd
import pytest

from twswing.backtest.etf import load_bars
from twswing.data.market import build_db, save_market
from twswing.paper.monthly import period_return, report_cutoff


def frames(n_days):
    days = pd.bdate_range("2015-01-01", periods=n_days).strftime("%Y-%m-%d")
    prices = pd.DataFrame([{"stock_id": sid, "date": d, "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0,
                            "volume": 1, "turnover": 10} for sid in ("TAIEX", "0050") for d in days])
    actions = pd.DataFrame([{"stock_id": "0050", "date": days[1], "kind": "dividend", "before_price": 10.0,
                             "after_price": 9.0}])
    return {"prices": prices, "corporate_actions": actions, "us_prices": pd.DataFrame(
        columns=["stock_id", "date", "open", "high", "low", "close", "adj_close"])}


def test_save_refuses_to_shrink_and_builds_backtest_db(tmp_path):
    save_market(frames(5), tmp_path)
    with pytest.raises(RuntimeError, match="比原本"):
        save_market(frames(3), tmp_path)  # API 出錯只回傳部分資料時不覆蓋
    assert len(pd.read_csv(tmp_path / "prices.csv")) == 10
    store = build_db(tmp_path / "m.sqlite", tmp_path)
    bars = load_bars(store, "0050", "2015-01-01", "2015-12-31")
    assert len(bars.close) == 5 and bars.close.iloc[0] == pytest.approx(9.0)  # 除息前的價格往前還原


def test_monthly_report_is_sent_once_per_month():
    dates = pd.Index(["2026-09-30", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03"])
    assert report_cutoff(dates[:4], False, "2026-09-30") == "2026-10-30"   # 11/2 有資料：結算到 10/30
    assert report_cutoff(dates, False, "2026-09-30") == "2026-10-30"       # 月初排程全漏掉，11/3 補推
    assert report_cutoff(dates, False, "2026-10-30") is None               # 已經推過
    assert report_cutoff(dates[:3], False, "2026-09-30") is None           # 還在 10 月：9 月的已經推過
    assert report_cutoff(dates[:3], True) == "2026-10-30"


def test_period_return_uses_close_before_period():
    eq = pd.Series([100.0, 110.0, 121.0], index=["2026-09-30", "2026-10-01", "2026-10-30"])
    assert period_return(eq, "2026-10-01") == pytest.approx(0.21)
    assert pd.isna(period_return(eq, "2026-01-01"))
