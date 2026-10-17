"""美股資料：FinMind USStockPrice 轉換、紐約證交所休市日，以及「台股開盤前的美股漲跌」。

時差：美股日期 d 的交易在台灣時間 d 晚上 21:30（冬令 22:30）開盤、隔天 04:00（冬令 05:00）收盤，
所以台股交易日 d 開盤前，看得到的是美股日期 < d 的收盤。
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

# 依卡片顯示順序：與台股連動最緊的放前面
US_SYMBOLS = {
    "^SOX": "費城半導體",
    "TSM": "台積電 ADR",
    "^IXIC": "那斯達克",
    "^GSPC": "標普 500",
    "^VIX": "VIX 恐慌指數",
}

# 規則以外的臨時休市（國殤日等）
NYSE_SPECIAL_CLOSURES = {"2018-12-05", "2025-01-09"}


def to_us_prices(df: pd.DataFrame) -> pd.DataFrame:
    """漲跌一律用 Adj_Close 計算（除息日不會被誤判成下跌），顯示用 Close。"""
    if df.empty:
        return pd.DataFrame(columns=["stock_id", "date", "open", "high", "low", "close", "adj_close"])
    df = df[(df["Close"] > 0) & (df["Adj_Close"] > 0)]
    return df.rename(columns={"Open": "open", "High": "high", "Low": "low", "Close": "close", "Adj_Close": "adj_close"})[
        ["stock_id", "date", "open", "high", "low", "close", "adj_close"]
    ].drop_duplicates(["stock_id", "date"], keep="last")


def _easter(year: int) -> date:
    """西曆復活節（Meeus/Jones/Butcher 演算法）。"""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """當月第 n 個星期幾（weekday：週一為 0）；n = -1 為最後一個。"""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    """週六的假日提前到週五、週日的延到週一。"""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def nyse_holidays(year: int) -> set[str]:
    days = [
        _nth_weekday(year, 1, 0, 3),               # 馬丁路德金恩紀念日
        _nth_weekday(year, 2, 0, 3),               # 總統日
        _easter(year) - timedelta(days=2),         # 耶穌受難日
        _nth_weekday(year, 5, 0, -1),              # 陣亡將士紀念日
        _observed(date(year, 7, 4)),               # 獨立紀念日
        _nth_weekday(year, 9, 0, 1),               # 勞動節
        _nth_weekday(year, 11, 3, 4),              # 感恩節
        _observed(date(year, 12, 25)),             # 聖誕節
    ]
    # 元旦落在週六時，紐約證交所不會提前到前一年 12/31 休市
    new_year = date(year, 1, 1)
    if new_year.weekday() != 5:
        days.append(_observed(new_year))
    if year >= 2022:
        days.append(_observed(date(year, 6, 19)))  # 六月節
    out = {d.isoformat() for d in days if d.year == year}
    return out | {d for d in NYSE_SPECIAL_CLOSURES if d.startswith(str(year))}


def nyse_open(day: str) -> bool:
    d = date.fromisoformat(day)
    return d.weekday() < 5 and day not in nyse_holidays(d.year)


def expected_sessions(prev_tw_day: str, tw_day: str) -> list[str]:
    """台股從 prev_tw_day 收盤到 tw_day 開盤之間，照行事曆應該要有的美股交易日（美股日期）。"""
    d, end, out = date.fromisoformat(prev_tw_day), date.fromisoformat(tw_day), []
    while d < end:
        if nyse_open(d.isoformat()):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def overnight_return(adj_close: pd.Series, tw_days: pd.Index) -> pd.Series:
    """每個台股交易日開盤前，美股新增的累計漲跌幅。

    台股前一個交易日收盤時，已經反映了美股日期早於那天的收盤；新的資訊是美股日期落在
    [前一個台股交易日, 今天) 之間的交易。平常是一個美股交易日，台股連假後會累計好幾天，
    美股休市時為 0。第一個台股交易日沒有前一天，為 NaN。
    """
    us = adj_close.dropna().sort_index()
    us_dates = us.index.to_numpy()

    def close_before(day: str) -> float:
        i = us_dates.searchsorted(day, side="left") - 1
        return float(us.iloc[i]) if i >= 0 else float("nan")

    out = [float("nan")]
    for prev, today in zip(tw_days[:-1], tw_days[1:]):
        out.append(close_before(today) / close_before(prev) - 1)
    return pd.Series(out, index=tw_days)


def load_us_close(store, stock_id: str) -> pd.Series:
    """資料庫中的美股還原收盤價。只留紐約證交所有開盤的日子：VIX 偶有美股休市日的資料。"""
    df = store.read("SELECT date, adj_close FROM us_prices WHERE stock_id = ? ORDER BY date", (stock_id,))
    s = df.set_index("date")["adj_close"]
    return s[[nyse_open(d) for d in s.index]]
