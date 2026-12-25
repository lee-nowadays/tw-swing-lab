"""本機 SQLite 資料庫。價格一律存原始（未還原）值，還原在讀取時計算。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS stocks (
    stock_id    TEXT PRIMARY KEY,
    name        TEXT,
    market      TEXT,          -- twse / tpex，已下市且查無資料時為 NULL
    industry    TEXT,
    delisted_on TEXT
);
CREATE TABLE IF NOT EXISTS prices (
    stock_id TEXT NOT NULL,
    date     TEXT NOT NULL,
    open     REAL, high REAL, low REAL, close REAL,
    volume   INTEGER,          -- 股
    turnover INTEGER,          -- 成交金額（元）
    PRIMARY KEY (stock_id, date)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS institutional (
    stock_id    TEXT NOT NULL,
    date        TEXT NOT NULL,
    foreign_net INTEGER,       -- 外資買賣超（股）
    trust_net   INTEGER,       -- 投信買賣超（股）
    dealer_net  INTEGER,       -- 自營商買賣超（股）
    PRIMARY KEY (stock_id, date)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS corporate_actions (
    stock_id     TEXT NOT NULL,
    date         TEXT NOT NULL,  -- 生效（恢復交易）日
    kind         TEXT NOT NULL,  -- dividend / capital_reduction / split
    before_price REAL NOT NULL,  -- 前一交易日收盤
    after_price  REAL NOT NULL,  -- 參考價
    PRIMARY KEY (stock_id, date, kind)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS us_prices (
    stock_id  TEXT NOT NULL,   -- ^SOX、TSM 等，日期為美股當地日期
    date      TEXT NOT NULL,
    open      REAL, high REAL, low REAL, close REAL,
    adj_close REAL,            -- 含息還原，計算漲跌用
    PRIMARY KEY (stock_id, date)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS month_revenue (
    stock_id      TEXT NOT NULL,
    date          TEXT NOT NULL,   -- 公布月份的 1 日（法定在該月 10 日前公布）
    revenue_year  INTEGER,         -- 營收所屬年月，通常是公布月份的前一個月
    revenue_month INTEGER,
    revenue       REAL,            -- 元
    PRIMARY KEY (stock_id, date)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS trading_days (
    date TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS fetch_log (
    dataset         TEXT NOT NULL,
    stock_id        TEXT NOT NULL,
    fetched_through TEXT NOT NULL,
    fetched_at      TEXT NOT NULL,
    PRIMARY KEY (dataset, stock_id)
);
"""


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def upsert(self, table: str, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        cols = list(df.columns)
        sql = f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
        rows = [tuple(None if pd.isna(v) else v for v in row) for row in df.itertuples(index=False)]
        with self.conn:
            self.conn.executemany(sql, rows)
        return len(rows)

    def read(self, sql: str, params: tuple = ()) -> pd.DataFrame:
        return pd.read_sql_query(sql, self.conn, params=params)

    def trading_days(self, start: str, end: str) -> pd.Series:
        """加權指數實際有資料的日子。FinMind 的交易日曆含未來日期，事後取消的颱風假也不會從本機刪除。"""
        return self.read(
            "SELECT date FROM prices WHERE stock_id = 'TAIEX' AND date BETWEEN ? AND ? ORDER BY date", (start, end)
        )["date"]

    def fetched_through(self, dataset: str, stock_id: str) -> str | None:
        row = self.conn.execute(
            "SELECT fetched_through FROM fetch_log WHERE dataset=? AND stock_id=?", (dataset, stock_id)
        ).fetchone()
        return row[0] if row else None

    def recent_fetches(self, seconds: int = 3600) -> list[float]:
        """最近一小時抓過的，各是幾秒以前（一檔一次請求）。"""
        now = datetime.now()
        since = (now - timedelta(seconds=seconds)).isoformat(timespec="seconds")
        rows = self.conn.execute("SELECT fetched_at FROM fetch_log WHERE fetched_at BETWEEN ? AND ?",
                                 (since, now.isoformat(timespec="seconds"))).fetchall()
        return [(now - datetime.fromisoformat(t)).total_seconds() for (t,) in rows]

    def mark_fetched(self, dataset: str, stock_id: str, through: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO fetch_log VALUES (?,?,?,?)",
                (dataset, stock_id, through, datetime.now().isoformat(timespec="seconds")),
            )
