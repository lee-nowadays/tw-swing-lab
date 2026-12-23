"""每天更新現在策略用得到的市場資料，存成 CSV（data/market/；repo 裡只放加密版，更新後用 scripts/market_data.sh seal 加密再 commit）。

完整的個股資料庫（data/twswing.sqlite，約 420 MB）一次更新要約 4,100 次查詢、7 小時，只在做個股研究時手動更新。
現在的策略（正二分批、正二滿倉、0050＋正二各半、0050 定期定額）只需要加權指數、0050、00631L，
加上美股，每天整段重抓一次約 12 次查詢，FinMind 事後修正的資料也會跟著更新。

    python -m twswing.data.market                         # 更新 data/market/*.csv
    python -m twswing.data.market --build-db data/market.sqlite   # 轉成回測用的 SQLite（與完整資料庫同樣的表）
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from dotenv import find_dotenv, load_dotenv

from twswing.data.download import to_actions, to_prices
from twswing.data.finmind import FinMindClient
from twswing.data.store import Store
from twswing.data.us import US_SYMBOLS, to_us_prices

MARKET_DIR = Path("data/market")
TW_IDS = ("TAIEX", "0050", "00631L")
ETF_IDS = ("0050", "00631L")
START, US_START = "2015-01-01", "2014-06-01"
TABLES = {  # 檔名 → (資料表, 排序鍵)
    "prices": ("prices", ["stock_id", "date"]),
    "corporate_actions": ("corporate_actions", ["stock_id", "date", "kind"]),
    "us_prices": ("us_prices", ["stock_id", "date"]),
}


def nonempty(frames: list[pd.DataFrame]) -> pd.DataFrame:
    frames = [f for f in frames if not f.empty]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def fetch_market(client: FinMindClient, end: str) -> dict[str, pd.DataFrame]:
    prices = nonempty([to_prices(client.fetch("TaiwanStockPrice", data_id=sid, start_date=START, end_date=end))
                       for sid in TW_IDS])
    dividends = [to_actions(client.fetch("TaiwanStockDividendResult", data_id=sid, start_date=START),
                            "dividend", "before_price", "after_price") for sid in ETF_IDS]
    splits = [to_actions(client.fetch("TaiwanStockSplitPrice", start_date=START), "split", "before_price", "after_price"),
              to_actions(client.fetch("TaiwanStockParValueChange", start_date=START), "split", "before_close", "after_ref_close")]
    actions = nonempty(dividends + splits)
    if not actions.empty:
        actions = actions[actions["stock_id"].isin(ETF_IDS) & (actions["date"] <= end)]
        actions = actions.drop_duplicates(["stock_id", "date", "kind"])
    us = nonempty([to_us_prices(client.fetch("USStockPrice", data_id=sid, start_date=US_START, end_date=end))
                   for sid in US_SYMBOLS])
    return {"prices": prices, "corporate_actions": actions, "us_prices": us}


def save_market(frames: dict[str, pd.DataFrame], directory: Path = MARKET_DIR) -> dict[str, tuple[int, int]]:
    """寫入 CSV，回傳每個檔案（舊筆數, 新筆數）。新資料比舊的少時不覆蓋：多半是 API 暫時出錯。"""
    directory.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name, df in frames.items():
        path = directory / f"{name}.csv"
        old = len(pd.read_csv(path)) if path.exists() else 0
        if len(df) < old:
            raise RuntimeError(f"{name} 新抓到 {len(df)} 筆，比原本的 {old} 筆少，不覆蓋")
        _, keys = TABLES[name]
        df.sort_values(keys).to_csv(path, index=False)
        counts[name] = (old, len(df))
    return counts


def build_db(db_path: str | Path, directory: Path = MARKET_DIR) -> Store:
    """把 CSV 轉成和完整資料庫同樣結構的 SQLite，回測程式（load_bars、run.py）可以直接使用。"""
    store = Store(db_path)
    for name, (table, _) in TABLES.items():
        path = directory / f"{name}.csv"
        if path.exists():
            store.upsert(table, pd.read_csv(path, dtype={"stock_id": str}))
    return store


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="更新現在策略用得到的市場資料（data/market/*.csv）")
    parser.add_argument("--build-db", help="把 CSV 轉成這個路徑的 SQLite，不重新下載")
    args = parser.parse_args(argv)
    if args.build_db:
        build_db(args.build_db).close()
        print(f"寫入 {args.build_db}")
        return

    load_dotenv(find_dotenv(usecwd=True))
    today = datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat()
    frames = fetch_market(FinMindClient(os.environ.get("FINMIND_TOKEN")), today)
    for name, (old, new) in save_market(frames).items():
        print(f"{name}：{old} → {new} 筆")
    latest = frames["prices"]
    print("加權指數資料到", latest[latest["stock_id"] == "TAIEX"]["date"].max())


if __name__ == "__main__":
    main()
