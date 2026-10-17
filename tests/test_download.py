import pandas as pd

from twswing.data.download import (
    download_per_stock, halted_ids, latest_published, revenue_through, to_actions, to_institutional, to_prices, to_revenue,
)
from twswing.data.store import Store


def test_to_prices_drops_invalid_prices_and_renames():
    raw = pd.DataFrame(
        [
            {"date": "2024-01-02", "stock_id": "2330", "Trading_Volume": 1000, "Trading_money": 590000,
             "open": 590.0, "max": 593.0, "min": 589.0, "close": 593.0, "spread": 3.0, "Trading_turnover": 10},
            {"date": "2024-01-03", "stock_id": "2330", "Trading_Volume": 0, "Trading_money": 0,
             "open": 0.0, "max": 0.0, "min": 0.0, "close": 0.0, "spread": 0.0, "Trading_turnover": 0},
        ]
    )
    out = to_prices(raw)
    assert out.to_dict("records") == [
        {"stock_id": "2330", "date": "2024-01-02", "open": 590.0, "high": 593.0, "low": 589.0,
         "close": 593.0, "volume": 1000, "turnover": 590000}
    ]


def test_to_prices_keeps_zero_volume_rows_with_valid_prices():
    # FinMind 的加權指數 2017-12 整月成交量為 0，但價格正確
    raw = pd.DataFrame(
        [{"date": "2017-12-01", "stock_id": "TAIEX", "Trading_Volume": 0, "Trading_money": 0,
          "open": 10591.62, "max": 10665.92, "min": 10495.15, "close": 10600.37, "spread": 0.0,
          "Trading_turnover": 0}]
    )
    assert len(to_prices(raw)) == 1


def test_to_institutional_nets_and_groups_investor_types():
    raw = pd.DataFrame(
        [
            {"date": "2024-01-02", "stock_id": "2330", "name": "Foreign_Investor", "buy": 100, "sell": 30},
            {"date": "2024-01-02", "stock_id": "2330", "name": "Foreign_Dealer_Self", "buy": 5, "sell": 0},
            {"date": "2024-01-02", "stock_id": "2330", "name": "Investment_Trust", "buy": 20, "sell": 50},
            {"date": "2024-01-02", "stock_id": "2330", "name": "Dealer_self", "buy": 1, "sell": 2},
            {"date": "2024-01-02", "stock_id": "2330", "name": "Dealer_Hedging", "buy": 3, "sell": 0},
        ]
    )
    rec = to_institutional(raw).to_dict("records")[0]
    assert (rec["foreign_net"], rec["trust_net"], rec["dealer_net"]) == (75, -30, 2)


def test_to_actions_drops_invalid_prices():
    raw = pd.DataFrame(
        [
            {"stock_id": "2409", "date": "2022-10-11", "ClosingPriceonTheLastTradingDay": 14.7,
             "PostReductionReferencePrice": 15.87},
            {"stock_id": "2409", "date": "2023-01-01", "ClosingPriceonTheLastTradingDay": 0,
             "PostReductionReferencePrice": 15.87},
        ]
    )
    out = to_actions(raw, "capital_reduction", "ClosingPriceonTheLastTradingDay", "PostReductionReferencePrice")
    assert out[["date", "before_price", "after_price"]].to_dict("records") == [
        {"date": "2022-10-11", "before_price": 14.7, "after_price": 15.87}
    ]


def test_store_upsert_is_idempotent_and_tracks_progress(tmp_path):
    store = Store(tmp_path / "t.sqlite")
    row = pd.DataFrame([{"stock_id": "2330", "date": "2024-01-02", "open": 1.0, "high": 1.0, "low": 1.0,
                         "close": 1.0, "volume": 1, "turnover": 1}])
    store.upsert("prices", row)
    store.upsert("prices", row.assign(close=2.0))
    assert store.read("SELECT close FROM prices")["close"].tolist() == [2.0]

    assert store.fetched_through("TaiwanStockPrice", "2330") is None
    store.mark_fetched("TaiwanStockPrice", "2330", "2024-01-02")
    assert store.fetched_through("TaiwanStockPrice", "2330") == "2024-01-02"
    store.close()


class FakeClient:
    """模擬 FinMind：資料只公布到 published 這一天。"""

    def __init__(self, published):
        self.published = published
        self.calls = []

    def fetch(self, dataset, data_id=None, start_date=None, end_date=None):
        self.calls.append((data_id, start_date, end_date))
        days = [d for d in ("2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16")
                if start_date <= d <= min(end_date, self.published)]
        return pd.DataFrame([
            {"date": d, "stock_id": data_id, "Trading_Volume": 1, "Trading_money": 1,
             "open": 1.0, "max": 1.0, "min": 1.0, "close": 1.0, "spread": 0.0, "Trading_turnover": 1}
            for d in days
        ])


def test_latest_published_caps_at_end():
    assert latest_published(FakeClient("2026-10-15"), "TaiwanStockPrice", "TAIEX", "2026-10-16") == "2026-10-15"
    assert latest_published(FakeClient("2026-10-16"), "TaiwanStockPrice", "TAIEX", "2026-10-15") == "2026-10-15"


def test_resume_does_not_skip_days_published_later(tmp_path):
    # 盤後資料還沒公布就先跑：不能把當天標記成已下載，否則那天永遠缺資料
    store = Store(tmp_path / "t.sqlite")
    early = FakeClient("2026-10-15")
    download_per_stock(early, store, "TaiwanStockPrice", ["2330"], "2026-10-13",
                       latest_published(early, "TaiwanStockPrice", "TAIEX", "2026-10-16"))
    late = FakeClient("2026-10-16")
    download_per_stock(late, store, "TaiwanStockPrice", ["2330"], "2026-10-13",
                       latest_published(late, "TaiwanStockPrice", "TAIEX", "2026-10-16"))
    dates = store.read("SELECT date FROM prices ORDER BY date")["date"].tolist()
    assert dates == ["2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16"]
    store.close()


def test_halted_ids_finds_multi_day_suspensions(tmp_path):
    store = Store(tmp_path / "t.sqlite")
    days = [f"2024-01-{d:02d}" for d in range(2, 12)]
    rows = [{"stock_id": "TAIEX", "date": d} for d in days]
    rows += [{"stock_id": "A", "date": d} for d in days]                      # 每天都有
    rows += [{"stock_id": "B", "date": d} for d in days[:3] + days[6:]]      # 停 3 天
    rows += [{"stock_id": "C", "date": d} for d in days[:3] + days[5:]]      # 停 2 天
    store.upsert("prices", pd.DataFrame(rows).assign(open=1.0, high=1.0, low=1.0, close=1.0, volume=1, turnover=1))
    assert halted_ids(store, ["A", "B", "C"], days[0], days[-1], 3) == ["B"]
    store.close()


def test_revenue_is_refetched_until_the_tenth():
    assert revenue_through("2026-11-05") == "2026-10-31"  # 11 月的資料還沒公布完，下次重抓
    assert revenue_through("2026-11-11") == "2026-11-01"
    raw = pd.DataFrame([{"date": "2026-10-01", "stock_id": "2330", "country": "Taiwan", "revenue": "511857399000",
                         "revenue_month": 9, "revenue_year": 2026, "create_time": "2026-10-08"}])
    assert to_revenue(raw).to_dict("records") == [
        {"stock_id": "2330", "date": "2026-10-01", "revenue_year": 2026, "revenue_month": 9, "revenue": 511857399000.0}]
