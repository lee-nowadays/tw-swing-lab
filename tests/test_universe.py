import pandas as pd

from twswing.universe import is_common_stock, month_starts, monthly_universe


def test_common_stock_filter():
    assert is_common_stock("2330", "半導體業")
    assert not is_common_stock("0050", None)  # ETF
    assert not is_common_stock("00878", None)
    assert not is_common_stock("2881A", "金融保險")  # 特別股
    assert not is_common_stock("9105", "存託憑證")
    assert not is_common_stock("TAIEX", "Index")
    # 創新板：產業別是一般類別，但名稱帶「-創」
    assert not is_common_stock("6908", "電子通路業", "宏碁遊戲-創")
    assert is_common_stock("2330", "半導體業", "台積電")


def test_month_starts():
    days = pd.Series(["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02", "2024-03-01"])
    assert month_starts(days).tolist() == ["2024-01-30", "2024-02-01", "2024-03-01"]


def _prices(turnover_by_stock, days):
    rows = []
    for sid, values in turnover_by_stock.items():
        for d, t in zip(days, values):
            if t is not None:
                rows.append({"stock_id": sid, "date": d, "turnover": t})
    return pd.DataFrame(rows)


def test_ranks_by_average_turnover_known_before_month_start():
    days = [f"2024-01-{d:02d}" for d in range(2, 6)] + ["2024-02-01"]
    # B 在 2/1 當天爆量，但當天的量在開盤前不可能知道，不能影響 2/1 的排名
    prices = _prices({"A": [100, 100, 100, 100, 100], "B": [50, 50, 50, 50, 10_000]}, days)
    uni = monthly_universe(prices, pd.Series(days), top_n=1, lookback=2, min_periods=2)
    assert uni["2024-02-01"] == ["A"]


def test_requires_min_periods_of_history():
    days = [f"2024-01-{d:02d}" for d in range(2, 6)] + ["2024-02-01"]
    # C 是新上市股，只有一天資料，成交值再大也不能入選
    prices = _prices({"A": [1, 1, 1, 1, 1], "C": [None, None, None, 999, 999]}, days)
    uni = monthly_universe(prices, pd.Series(days), top_n=2, lookback=3, min_periods=3)
    assert uni["2024-02-01"] == ["A"]
