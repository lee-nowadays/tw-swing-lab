import pandas as pd
import pytest

from twswing.data.market import build_db, save_market


def frames(n_days):
    days = pd.bdate_range("2015-01-01", periods=n_days).strftime("%Y-%m-%d")
    prices = pd.DataFrame([{"stock_id": sid, "date": d, "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0,
                            "volume": 1, "turnover": 10} for sid in ("TAIEX", "0050") for d in days])
    actions = pd.DataFrame([{"stock_id": "0050", "date": days[1], "kind": "dividend", "before_price": 10.0,
                             "after_price": 9.0}])
    return {"prices": prices, "corporate_actions": actions, "us_prices": pd.DataFrame(
        columns=["stock_id", "date", "open", "high", "low", "close", "adj_close"])}


def test_save_refuses_to_shrink_and_builds_db(tmp_path):
    save_market(frames(5), tmp_path)
    with pytest.raises(RuntimeError, match="比原本"):
        save_market(frames(3), tmp_path)  # API 出錯只回傳部分資料時不覆蓋
    assert len(pd.read_csv(tmp_path / "prices.csv")) == 10
    store = build_db(tmp_path / "m.sqlite", tmp_path)
    assert len(store.read("select * from prices where stock_id = '0050'")) == 5
    store.close()
