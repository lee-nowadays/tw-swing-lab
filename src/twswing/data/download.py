"""下載歷史資料到 SQLite。可隨時中斷，重跑會從斷點繼續；之後重跑則只抓新的日期。

用法：
    python -m twswing.data.download                  # 2015-01-01 到今天
    python -m twswing.data.download --stocks 2330,2317   # 只抓指定股票（開發測試用）
    python -m twswing.data.download --check          # 不下載，只看資料庫有沒有整套抓完（沒有就回傳 1）
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from dotenv import find_dotenv, load_dotenv

from twswing.config import Config
from twswing.data.finmind import FinMindClient
from twswing.data.store import Store
from twswing.data.us import US_SYMBOLS, to_us_prices
from twswing.universe import is_common_stock, monthly_universe

DEFAULT_DB = "data/twswing.sqlite"
MARKET_PRIORITY = {"twse": 0, "tpex": 1, "emerging": 2}
BENCHMARKS = ["TAIEX", "0050", "00631L"]
COMPLETE = "_complete"  # fetch_log 裡「整套抓完」那一筆的 dataset
# 每次往前多抓這麼多天，補上「加權指數已公布、個股還沒」時漏掉的那天，和事後更正的資料。請求數不變（一檔還是一次）
OVERLAP_DAYS = 30
# 減資一定伴隨停止交易換發新股，只需查詢曾停牌這麼多個交易日以上的股票
HALT_DAYS_FOR_CAPITAL_REDUCTION = 3


# ---------- FinMind 欄位轉成資料庫格式 ----------

def to_prices(df: pd.DataFrame) -> pd.DataFrame:
    """保留成交量為 0 的日子：FinMind 的加權指數有整月成交量為 0 但價格正確的資料。
    個股成交量為 0 的日子由回測視為無法成交。"""
    if df.empty:
        return df
    df = df[(df["close"] > 0) & (df["open"] > 0)]
    return df.rename(
        columns={"max": "high", "min": "low", "Trading_Volume": "volume", "Trading_money": "turnover"}
    )[["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]]


def to_institutional(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.assign(net=df["buy"] - df["sell"])
    wide = df.pivot_table(index=["stock_id", "date"], columns="name", values="net", aggfunc="sum", fill_value=0)

    def col(*names):
        return sum(wide[n] for n in names if n in wide.columns) if any(n in wide.columns for n in names) else 0

    out = pd.DataFrame(
        {
            "foreign_net": col("Foreign_Investor", "Foreign_Dealer_Self"),
            "trust_net": col("Investment_Trust"),
            "dealer_net": col("Dealer_self", "Dealer_Hedging"),
        },
        index=wide.index,
    ).reset_index()
    return out


def to_actions(df: pd.DataFrame, kind: str, before: str, after: str) -> pd.DataFrame:
    if df.empty:
        return df
    out = pd.DataFrame(
        {
            "stock_id": df["stock_id"],
            "date": df["date"],
            "kind": kind,
            "before_price": pd.to_numeric(df[before], errors="coerce"),
            "after_price": pd.to_numeric(df[after], errors="coerce"),
        }
    )
    return out[(out["before_price"] > 0) & (out["after_price"] > 0)].drop_duplicates(["stock_id", "date", "kind"])


def to_revenue(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["stock_id", "date", "revenue_year", "revenue_month", "revenue"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    df = df.assign(revenue=pd.to_numeric(df["revenue"], errors="coerce"))
    return df[df["revenue"].notna()][cols].drop_duplicates(["stock_id", "date"], keep="last")


def revenue_through(end: str) -> str:
    """月營收以公布月份的 1 日記錄，但要到 10 日才會全部公布。10 日以前只算到上個月底，下次會重抓這個月。"""
    d = date.fromisoformat(end)
    first = d.replace(day=1)
    return first.isoformat() if d.day > 10 else (first - timedelta(days=1)).isoformat()


# 逐檔下載的資料集：(FinMind 名稱, 轉換函式, 寫入的表)
PER_STOCK = {
    "TaiwanStockPrice": (to_prices, "prices"),
    "TaiwanStockInstitutionalInvestorsBuySell": (to_institutional, "institutional"),
    "TaiwanStockDividendResult": (
        lambda d: to_actions(d, "dividend", "before_price", "after_price"),
        "corporate_actions",
    ),
    "TaiwanStockCapitalReductionReferencePrice": (
        lambda d: to_actions(d, "capital_reduction", "ClosingPriceonTheLastTradingDay", "PostReductionReferencePrice"),
        "corporate_actions",
    ),
    "USStockPrice": (to_us_prices, "us_prices"),
    "TaiwanStockMonthRevenue": (to_revenue, "month_revenue"),
}


# ---------- 下載步驟 ----------

def download_reference(client: FinMindClient, store: Store, start: str) -> None:
    print("== 股票清單、交易日曆、分割／面額變更", flush=True)
    info = client.fetch("TaiwanStockInfo")
    info = (
        info.assign(rank=info["type"].map(MARKET_PRIORITY).fillna(9))
        .sort_values(["stock_id", "rank"])
        .drop_duplicates("stock_id")
    )
    stocks = pd.DataFrame(
        {
            "stock_id": info["stock_id"],
            "name": info["stock_name"],
            "market": info["type"],
            "industry": info["industry_category"],
            "delisted_on": None,
        }
    ).set_index("stock_id")

    delisted = client.fetch("TaiwanStockDelisting").sort_values("date").drop_duplicates("stock_id", keep="last")
    for row in delisted.itertuples(index=False):
        if row.stock_id in stocks.index:
            stocks.loc[row.stock_id, "delisted_on"] = row.date
        else:
            stocks.loc[row.stock_id] = {"name": row.stock_name, "market": None, "industry": None, "delisted_on": row.date}
    store.upsert("stocks", stocks.reset_index())

    days = client.fetch("TaiwanStockTradingDate", start_date=start)
    store.upsert("trading_days", days[["date"]])

    splits = pd.concat(
        [
            to_actions(client.fetch("TaiwanStockSplitPrice", start_date=start), "split", "before_price", "after_price"),
            to_actions(
                client.fetch("TaiwanStockParValueChange", start_date=start), "split", "before_close", "after_ref_close"
            ),
        ]
    ).drop_duplicates(["stock_id", "date", "kind"])
    store.upsert("corporate_actions", splits)
    print(f"   股票 {len(stocks)} 檔、交易日 {len(days)} 天、分割／面額變更 {len(splits)} 筆", flush=True)


def common_stock_ids(store: Store, start: str) -> list[str]:
    stocks = store.read("SELECT * FROM stocks")
    keep = stocks.apply(
        lambda r: is_common_stock(r.stock_id, r.industry, r["name"])
        and r.market != "emerging"
        and (pd.isna(r.delisted_on) or r.delisted_on >= start),
        axis=1,
    )
    return sorted(stocks.loc[keep, "stock_id"])


def latest_published(client: FinMindClient, dataset: str, probe_id: str, end: str) -> str:
    """FinMind 當天的資料是陸續公布的。用一檔每天都有交易的代號，查出這個資料集目前公布到哪一天。"""
    since = (date.fromisoformat(end) - timedelta(days=14)).isoformat()
    df = client.fetch(dataset, data_id=probe_id, start_date=since, end_date=end)
    if df.empty:
        raise RuntimeError(f"{dataset} 查不到 {probe_id} 在 {since}～{end} 的資料，無法判斷公布進度")
    return min(df["date"].max(), end)


def download_per_stock(
    client: FinMindClient, store: Store, dataset: str, stock_ids: list[str], start: str, through: str
) -> None:
    """through 必須是資料已公布的最後一天：每檔標記為「已抓到 through」，下次有新的一天才續抓。"""
    convert, table = PER_STOCK[dataset]
    delisted = dict(store.read("SELECT stock_id, delisted_on FROM stocks WHERE delisted_on IS NOT NULL").values)
    todo = []
    for sid in stock_ids:
        done = store.fetched_through(dataset, sid)
        since = (date.fromisoformat(done) + timedelta(days=1)).isoformat() if done else start
        if since > through or (sid in delisted and delisted[sid] < since):
            continue
        if done:
            since = max(start, (date.fromisoformat(done) - timedelta(days=OVERLAP_DAYS)).isoformat())
        todo.append((sid, since))

    print(f"== {dataset}：{len(todo)} 檔待下載（共 {len(stock_ids)} 檔）", flush=True)
    t0 = time.monotonic()
    for i, (sid, since) in enumerate(todo, 1):
        df = convert(client.fetch(dataset, data_id=sid, start_date=since, end_date=through))
        store.upsert(table, df)
        store.mark_fetched(dataset, sid, through)
        if i % 25 == 0 or i == len(todo):
            per = (time.monotonic() - t0) / i
            print(f"   {i}/{len(todo)}  剩餘約 {per * (len(todo) - i) / 60:.0f} 分鐘", flush=True)


def candidate_ids(store: Store, stock_ids: list[str], top_n: int, start: str, end: str) -> list[str]:
    placeholders = ",".join("?" * len(stock_ids))
    prices = store.read(
        f"SELECT stock_id, date, turnover FROM prices WHERE stock_id IN ({placeholders}) AND date BETWEEN ? AND ?",
        (*stock_ids, start, end),
    )
    universe = monthly_universe(prices, store.trading_days(start, end), top_n=top_n)
    return sorted({sid for ids in universe.values() for sid in ids})


def halted_ids(store: Store, stock_ids: list[str], start: str, end: str, min_days: int) -> list[str]:
    """曾連續停牌 min_days 個交易日以上的股票。"""
    days = store.trading_days(start, end).tolist()
    position = {d: i for i, d in enumerate(days)}
    marks = ",".join("?" * len(stock_ids))
    prices = store.read(f"SELECT stock_id, date FROM prices WHERE stock_id IN ({marks})", tuple(stock_ids))
    out = []
    for sid, g in prices.groupby("stock_id"):
        idx = sorted(position[d] for d in g["date"] if d in position)
        if any(b - a - 1 >= min_days for a, b in zip(idx, idx[1:])):
            out.append(sid)
    return sorted(out)


def set_complete(store: Store, through: str | None) -> None:
    """整套抓完才記一筆；開始新的一輪先拿掉（None）。中途停掉的資料庫有些資料集還停在上一輪，不能當成完整的用。"""
    if through:
        store.mark_fetched(COMPLETE, "", through)
    else:
        with store.conn:
            store.conn.execute("DELETE FROM fetch_log WHERE dataset = ?", (COMPLETE,))


def complete_through(path: str) -> str | None:
    """這個資料庫整套抓完到哪一天；沒抓完、沒有檔案、或 12/25 以前抓的（還沒有這個標記）回傳 None。"""
    try:
        conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.OperationalError:
        return None
    try:
        row = conn.execute("SELECT fetched_through FROM fetch_log WHERE dataset = ?", (COMPLETE,)).fetchone()
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()
    return row[0] if row else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="下載台股歷史資料到 SQLite")
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--start", default=Config().backtest.in_sample_start)
    parser.add_argument("--end", default=date.today().isoformat())
    parser.add_argument("--stocks", help="只下載這些股票（逗號分隔），開發測試用")
    parser.add_argument("--check", action="store_true", help="不下載，只看資料庫有沒有整套抓完")
    args = parser.parse_args(argv)
    if args.check:
        through = complete_through(args.db)
        print(f"資料庫整套抓完，到 {through}" if through else "資料庫還沒整套抓完")
        return 0 if through else 1

    load_dotenv(find_dotenv(usecwd=True))
    cfg = Config()
    client = FinMindClient(os.environ.get("FINMIND_TOKEN"))
    store = Store(args.db)
    client.count_recent(store.recent_fetches())
    try:
        if not args.stocks:
            set_complete(store, None)
        download_reference(client, store, args.start)
        if args.stocks:
            stock_ids = args.stocks.split(",")
        else:
            stock_ids = common_stock_ids(store, args.start)

        price_through = latest_published(client, "TaiwanStockPrice", "TAIEX", args.end)
        ids = BENCHMARKS + stock_ids + [s for s in cfg.universe.always_include if s not in stock_ids]
        download_per_stock(client, store, "TaiwanStockPrice", ids, args.start, price_through)

        if args.stocks:
            candidates = stock_ids
        else:
            top = cfg.universe.top_n_by_turnover
            candidates = candidate_ids(store, stock_ids, top, args.start, price_through)
            candidates = sorted(set(candidates) | set(cfg.universe.always_include))
            print(f"== 曾進入前 {top} 名的候選股：{len(candidates)} 檔", flush=True)

        download_per_stock(
            client, store, "TaiwanStockDividendResult", candidates + ["0050"], args.start, price_through
        )
        halted = halted_ids(store, candidates + ["0050"], args.start, price_through, HALT_DAYS_FOR_CAPITAL_REDUCTION)
        download_per_stock(
            client, store, "TaiwanStockCapitalReductionReferencePrice", halted, args.start, price_through
        )
        # 三大法人比股價晚公布，另外確認公布進度
        inst = "TaiwanStockInstitutionalInvestorsBuySell"
        download_per_stock(
            client, store, inst, candidates, args.start, latest_published(client, inst, "2330", args.end)
        )
        # 美股（策略 D4 的濾網）：從前一年開始抓，第一個台股交易日才算得出隔夜漲跌
        us_start = f"{int(args.start[:4]) - 1}-06-01"
        us_through = latest_published(client, "USStockPrice", "^GSPC", args.end)
        download_per_stock(client, store, "USStockPrice", list(US_SYMBOLS), us_start, us_through)
        # 月營收（策略 R1）：只抓候選股；從前一年開始，第一年才算得出年增率
        download_per_stock(client, store, "TaiwanStockMonthRevenue", candidates,
                           f"{int(args.start[:4]) - 1}-01-01", revenue_through(args.end))
        if not args.stocks:
            set_complete(store, price_through)
        print("完成", flush=True)
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
