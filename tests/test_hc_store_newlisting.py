"""剛上市的股票：成交量「是平常的幾倍」只能和上市以後的日子比（12/25）。數字都是編的。"""

import pandas as pd
import pytest

from synthetic import fake_stocks
from twswing.web import dashboard
from twswing.web.stockpage import screener_rows

DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2025-09-01", "2026-12-16")]


def bars(sid, days, closes, turnover, volume=10**6):
    return pd.DataFrame({"stock_id": sid, "date": days, "open": closes, "high": closes, "low": closes, "close": closes,
                         "volume": volume, "turnover": turnover})


def view(n_days, last_turnover=4 * 10**8):
    fs = fake_stocks(DAYS, n=12)
    fs["turnover"] = 10**9
    old = bars("9002", DAYS, 50.0, 10**8)
    old.loc[old.index[-6:-1], ["volume", "turnover"]] = 0  # 老股票中間停牌 5 天：照舊算 0
    closes = [100.0] * (n_days - 1) + [109.0]
    new = bars("9001", DAYS[-n_days:], closes, [4 * 10**8] * (n_days - 1) + [last_turnover])
    prices = pd.concat([bars("TAIEX", DAYS, 20000.0, 0), fs, old, new], ignore_index=True)
    stocks = pd.DataFrame({"stock_id": [*fs["stock_id"].unique(), "9001", "9002"], "name": "甲", "market": "twse",
                           "industry": "其他業", "is_common": True})
    out = dashboard.compute(prices, pd.DataFrame(columns=["stock_id", "date", "before_price", "after_price"]),
                            None, None, stocks, None)
    vr = {x["id"]: x["vr"] for x in screener_rows(out["_screener"])}
    return {x["id"]: x["spike"] for x in out["movers"]["spikes"]}, vr


def test_new_listing_with_steady_turnover_is_not_a_spike():
    spikes, vr = view(4)
    assert "9001" not in spikes and vr["9001"] is None


@pytest.mark.parametrize("n_days,want", [(15, None), (16, 5.0), (19, 5.0)])
def test_multiple_appears_after_15_days(n_days, want):
    spikes, vr = view(n_days, last_turnover=20 * 10**8)
    assert vr["9001"] == want and spikes.get("9001") == want


def test_old_stock_with_halt_unchanged():
    _, vr = view(4)
    assert vr["9002"] == 1.3  # 20 天裡 15 天 1 億、5 天停牌算 0 → 平均 0.75 億
