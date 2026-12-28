"""前瞻檢查要的資料：台股（每週「下載資料」存的 FinMind 完整資料庫）、美股（Yahoo Finance）、DTB3、DEXTAUS（FRED）。

- 台股的正式價格只用 FinMind 那份：網站資料庫的價格先抓證交所，會和 etf 的第二來源同源（登記檔 sources）。
- 每一份都截到 through，之後的列一律不留；`content_sha` 是內容的檢查碼（和檔案格式、列的順序無關）。
- 執行紀錄是公開的：這裡不印任何價格。
"""

from __future__ import annotations

import hashlib
import io
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from twswing.data.us import nyse_open
from twswing.forward_replay import TwData
from twswing.universe import is_common_stock

US_START = "2004-01-01"
US_TICKERS = ("QQQ", "QLD")
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
PRICE_COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
ACTION_COLS = ["stock_id", "date", "kind", "before_price", "after_price"]


class DataProblem(RuntimeError):
    """資料不齊或自相矛盾：停下來，不算。"""


def content_sha(df: pd.DataFrame, cols: list[str], keys: list[str]) -> str:
    x = df[cols].sort_values(keys, kind="stable").reset_index(drop=True)
    h = hashlib.sha256()
    for c in cols:
        s = x[c]
        h.update(c.encode())
        v = s.map(lambda a: "" if pd.isna(a) else repr(float(a))) if pd.api.types.is_numeric_dtype(s) else s.astype(str)
        h.update("\n".join(v.tolist()).encode("utf-8"))
    return h.hexdigest()


# ---------------------------------------------------------------- 台股

def load_finmind(path: str | Path, through: str, since: str | None = None) -> TwData:
    """完整資料庫 → R 要的台股資料，截到 through（含）。除權息、下市日也一樣截。只留普通股和加權、0050、00631L。"""
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        q = lambda sql, *a: pd.read_sql_query(sql, conn, params=a)  # noqa: E731
        stocks = q("SELECT stock_id, name, market, industry, delisted_on FROM stocks")
        prices = q(f"SELECT {', '.join(PRICE_COLS)} FROM prices WHERE date <= ? AND date >= ?", through, since or "0000")
        actions = q(f"SELECT {', '.join(ACTION_COLS)} FROM corporate_actions WHERE date <= ?", through)
    finally:
        conn.close()
    return tw_data(prices, actions, stocks, through)


def tw_data(prices: pd.DataFrame, actions: pd.DataFrame, stocks: pd.DataFrame, through: str) -> TwData:
    stocks = stocks.copy()
    stocks["is_common"] = [is_common_stock(str(r.stock_id), r.industry, r.name) and r.market != "emerging"
                           for r in stocks.itertuples(index=False)]
    if "delisted_on" in stocks:  # 之後才公告的下市，那時還不知道
        stocks.loc[stocks["delisted_on"].astype(str).str[:10] > through, "delisted_on"] = None
    keep = set(stocks.loc[stocks["is_common"], "stock_id"].astype(str)) | {"TAIEX", "0050", "00631L"}
    prices = prices[prices["stock_id"].astype(str).isin(keep) & (prices["date"] <= through)].reset_index(drop=True)
    actions = one_action_a_day(actions[actions["stock_id"].astype(str).isin(keep) & (actions["date"] <= through)])
    check_tw(prices)
    return TwData(prices, actions, through, stocks=stocks)


def one_action_a_day(actions: pd.DataFrame) -> pd.DataFrame:
    """同一檔同一天有兩筆（例如減資和分割各記一次）而且比例一樣：是同一件事，只留一筆。比例不一樣的兩件都留。"""
    a = actions.assign(_r=(actions["after_price"] / actions["before_price"]).round(3))
    return a.drop_duplicates(["stock_id", "date", "_r"], keep="first").drop(columns="_r").reset_index(drop=True)


def check_tw(prices: pd.DataFrame) -> None:
    """加權有的日子，0050、00631L 都要有；每天的家數不能突然少掉一成以上（抓到一半的資料庫）。"""
    days = set(prices.loc[prices["stock_id"] == "TAIEX", "date"])
    if not days:
        raise DataProblem("台股資料沒有加權指數")
    n = prices[prices["date"].isin(days)].groupby("date")["stock_id"].nunique().sort_index()
    last = n.iloc[-1]
    if last < 0.9 * n.iloc[-21:-1].median():
        raise DataProblem(f"{n.index[-1]} 只有 {last} 檔，像是還沒抓完")
    for sid in ("0050", "00631L"):
        have = set(prices.loc[(prices["stock_id"] == sid), "date"])
        miss = sorted(d for d in days - have if d >= "2015-01-05")
        if miss and miss[-1] == max(days):
            raise DataProblem(f"{sid} 沒有 {miss[-1]}")


def tw_shas(d: TwData) -> dict[str, str]:
    st = d.stocks[["stock_id", "is_common", "delisted_on"]].astype({"is_common": str})
    return {"prices": content_sha(d.prices, PRICE_COLS, ["stock_id", "date"]),
            "actions": content_sha(d.actions, ACTION_COLS, ["stock_id", "date", "kind"]),
            "stocks": content_sha(st, ["stock_id", "is_common", "delisted_on"], ["stock_id"])}


# ---------------------------------------------------------------- 美股

def fetch_us(tickers=US_TICKERS, start: str = US_START) -> pd.DataFrame:
    """Yahoo 日K：開盤、收盤只還原分割，股利照除息日每股稅前（U1 同一種抓法）。"""
    import yfinance as yf

    raw = yf.download(list(tickers), start=start, auto_adjust=False, actions=True, progress=False, group_by="ticker",
                      threads=False)
    out = []
    for t in tickers:
        if t not in raw.columns.get_level_values(0):
            raise DataProblem(f"Yahoo 沒有 {t}")
        d = raw[t].dropna(subset=["Close"])
        out.append(pd.DataFrame({"stock_id": t, "date": [x.strftime("%Y-%m-%d") for x in d.index],
                                 "open": d["Open"].to_numpy(float), "close": d["Close"].to_numpy(float),
                                 "adj_close": d["Adj Close"].to_numpy(float),
                                 "dividend": d["Dividends"].fillna(0.0).to_numpy(float),
                                 "split": d["Stock Splits"].fillna(0.0).to_numpy(float)}))
    return pd.concat(out, ignore_index=True)


def us_through(px: pd.DataFrame, through: str) -> pd.DataFrame:
    """截到 through，核對每個紐約交易日都有、沒有多出來的日子。"""
    px = px[px["date"] <= through].reset_index(drop=True)
    for t, g in px.groupby("stock_id"):
        lack, extra = _us_days(g)
        if lack or extra:
            raise DataProblem(f"{t} 的日子和紐約行事曆對不上：少 {lack[:3]}、多 {extra[:3]}")
        if not (g["open"] > 0).all() or not (g["close"] > 0).all():
            raise DataProblem(f"{t} 有開盤或收盤是空的")
    return px


def _us_days(g: pd.DataFrame) -> tuple[list[str], list[str]]:
    """一檔的日子和紐約行事曆比：(少哪幾天, 多哪幾天)。"""
    have = sorted(g["date"])
    d, want = date.fromisoformat(have[0]), []
    while d.isoformat() <= have[-1]:
        if nyse_open(d.isoformat()):
            want.append(d.isoformat())
        d += timedelta(days=1)
    return sorted(set(want) - set(have) - EXTRA_CLOSED), sorted(set(have) - set(want))


def us_complete_until(px: pd.DataFrame) -> str:
    """每一檔都沒有缺、沒有空格的最後一天（中間有洞就到洞的前一個交易日）。只給期滿過了上限的定案用。"""
    end = min(g["date"].max() for _, g in px.groupby("stock_id"))
    bad = [d for _, g in px.groupby("stock_id") for d in (*sum(_us_days(g), []), *g.loc[~((g["open"] > 0) & (g["close"] > 0)), "date"])]
    return max(d for d in px["date"] if d <= end and (not bad or d < min(bad)))


def tw_complete_until(path: str | Path, through: str) -> str:
    """完整資料庫裡家數正常的最後一天。只給期滿過了上限的定案用。"""
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        n = pd.read_sql_query("SELECT date, COUNT(*) n, SUM(stock_id IN ('TAIEX', '0050', '00631L')) k FROM prices WHERE date <= ? "
                              "GROUP BY date ORDER BY date DESC LIMIT 60", conn, params=(through,))
    finally:
        conn.close()
    return n.loc[(n["k"] == 3) & (n["n"] >= 0.9 * n["n"].median()), "date"].iloc[0]


# 規則以外的臨時休市（颶風、國喪），2004 年起的都在這裡
EXTRA_CLOSED = frozenset({"2004-06-11", "2007-01-02", "2012-10-29", "2012-10-30"})


def fetch_fred(series: str, http_get=None) -> pd.Series:
    """FRED 的 csv：日期、數值；沒有值寫「.」或空白。回傳日期字串 index、缺值留 NaN。"""
    if http_get is None:
        import requests
        r = requests.get(FRED_URL.format(series=series), timeout=60)
        r.raise_for_status()
        text = r.text
    else:
        text = http_get(FRED_URL.format(series=series))
    df = pd.read_csv(io.StringIO(text))
    if df.shape[1] != 2 or df.empty:
        raise DataProblem(f"FRED {series} 格式不對")
    return pd.Series(pd.to_numeric(df.iloc[:, 1], errors="coerce").to_numpy(float), index=df.iloc[:, 0].astype(str).str[:10])
