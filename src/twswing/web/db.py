"""網站用的資料庫（正式環境是 Neon Postgres，測試用 SQLite）。

只放網頁要用的：近兩年的日K（算訊號要用）、每天算出的燈號與名單、你的持倉、10 組模擬組合。
2015 年起的完整歷史留在 data/twswing.sqlite，只有回測才用。

連線字串放在環境變數 DATABASE_URL，例如
    postgresql://user:pass@ep-xxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, DateTime, Float, Integer, MetaData, Table, Text,
    create_engine, delete, func, inspect, select,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Engine

metadata = MetaData()

stocks = Table(
    "stocks", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("name", Text),
    Column("market", Text),
    Column("industry", Text),
    Column("is_common", Boolean, default=True),
)

prices = Table(
    "prices", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("date", Text, primary_key=True),
    Column("open", Float), Column("high", Float), Column("low", Float), Column("close", Float),
    Column("volume", BigInteger), Column("turnover", BigInteger),
)

corporate_actions = Table(
    "corporate_actions", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("date", Text, primary_key=True),
    Column("kind", Text, primary_key=True),
    Column("before_price", Float), Column("after_price", Float),
)

institutional = Table(
    "institutional", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("date", Text, primary_key=True),
    Column("foreign_net", BigInteger), Column("trust_net", BigInteger), Column("dealer_net", BigInteger),
)

month_revenue = Table(
    "month_revenue", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("date", Text, primary_key=True),
    Column("revenue_year", Integer), Column("revenue_month", Integer), Column("revenue", Float),
    Column("revenue_last_year", Float),  # 交易所公布的去年同月營收，算年增率用（比自己往回找準，也不受資料缺月影響）
)

index_daily = Table(  # 證交所每天公布的各種指數（類股指數、台灣50等），市場儀表板看類股用
    "index_daily", metadata,
    Column("date", Text, primary_key=True),
    Column("name", Text, primary_key=True),
    Column("close", Float),
    Column("change_pct", Float),
)

credit = Table(  # 每檔每天的融資、融券、借券賣出餘額（張），證交所、櫃買每天晚上公布
    "credit", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("date", Text, primary_key=True),
    Column("margin", Float), Column("margin_limit", Float), Column("short", Float), Column("sbl", Float),
)

market_chips = Table(  # 每天一列：台指期和台指選擇權的法人部位、買賣權比、上市融資合計
    "market_chips", metadata,
    Column("date", Text, primary_key=True),
    Column("detail", JSON),
)

# 每天收盤後算出的結果
market_daily = Table(
    "market_daily", metadata,
    Column("date", Text, primary_key=True),
    Column("light", Text),
    Column("score", Float),
    Column("exposure", Float),
    Column("stock_exposure", Float),
    Column("etf_on", Boolean),
    Column("detail", JSON),  # 各分項、ETF 目標、說明文字
)

picks = Table(
    "picks", metadata,
    Column("date", Text, primary_key=True),
    Column("stock_id", Text, primary_key=True),
    Column("rank", Integer),
    Column("kind", Text),  # etf / stock
    Column("pattern", Text),
    Column("reason", Text),
    Column("close", Float),
    Column("stop", Float),
)

candidates = Table(  # 每天照規則算出的全部個股候選（12/23 審查：以前只存前 5 檔，1 月沒辦法檢討訊號）
    "candidates", metadata,
    Column("date", Text, primary_key=True),
    Column("stock_id", Text, primary_key=True),
    Column("rank", Integer),
    Column("pattern", Text),
    Column("close", Float),
    Column("stop", Float),
    Column("listed", Boolean),  # 有沒有列在網站上（前 n 檔）
    Column("reason", Text),
)

holdings = Table(
    "holdings", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("stock_id", Text, nullable=False),
    Column("shares", Integer, nullable=False),
    Column("cost", Float),  # 每股成本
    Column("bought_on", Text),
    Column("stop", Float),  # 自己設的停損價（空白就用系統建議）
    Column("note", Text),
    Column("created_at", DateTime(timezone=True)),
)

holding_entries = Table(  # 持倉明細（ledger.py）：買進、轉入、調整成本、配股、分割、配息、賣出
    "holding_entries", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("holding_id", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("date", Text, nullable=False),
    Column("shares", Integer),
    Column("price", Float),  # 每股價格（買進、轉入、開帳）或調整後的每股成本（調整成本）
    Column("fee", Float),
    Column("amount", Float),  # 配息金額
    Column("trade_id", Integer),  # 賣出：對應 trades 那一筆（刪掉賣出紀錄時一起刪）
    Column("note", Text),
    Column("created_at", DateTime(timezone=True)),
)

portfolios = Table(
    "portfolios", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text),
    Column("description", Text),
    Column("started_on", Text),
    Column("state", JSON),
    Column("updated_on", Text),
)

portfolio_equity = Table(
    "portfolio_equity", metadata,
    Column("portfolio_id", Text, primary_key=True),
    Column("date", Text, primary_key=True),
    Column("equity", Float),
)

portfolio_trades = Table(
    "portfolio_trades", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("portfolio_id", Text, index=True),
    Column("date", Text),
    Column("stock_id", Text),
    Column("side", Text),
    Column("shares", Integer),
    Column("price", Float),
    Column("reason", Text),
    Column("pnl", Float),  # 賣出：扣費用後賺賠；除權息：股利金額
    Column("fee", Float),  # 手續費加證交稅
    Column("sleeve", Text),  # 模擬帳戶：哪一份資金（跟規則、固定 0050、個股）
)

trades = Table(  # 你自己的賣出紀錄：按「我賣了」時寫入，算實際賺賠
    "trades", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("stock_id", Text, nullable=False),
    Column("shares", Integer, nullable=False),
    Column("cost", Float),  # 每股買進成本
    Column("price", Float, nullable=False),  # 每股賣出價
    Column("bought_on", Text),
    Column("sold_on", Text),
    Column("fees", Float),  # 買進和賣出的手續費加證交稅（估算）
    Column("pnl", Float),  # 扣掉費用後的賺賠
    Column("note", Text),
    Column("stop", Float),  # 賣出時這筆持倉的停損價：刪掉紀錄放回持倉時一起放回去
    Column("snapshot", JSON(none_as_null=True)),  # 只有全部賣掉的才有：賣掉之前的備註和明細，刪掉紀錄時放回去
    Column("created_at", DateTime(timezone=True)),
)

def _overnight_table(name: str) -> Table:
    """隔日沖紙上記錄（overnight.py）：每種做法每個交易日一列，存了就不改，只補賣出那幾欄。"""
    return Table(
        name, metadata,
        Column("variant", Text, primary_key=True),  # main／at1324／close_info
        Column("date", Text, primary_key=True),
        Column("status", Text, nullable=False),  # none 不買／bought／not_filled 鎖漲停買不到／held 上一檔還沒賣掉／missed 漏記
        Column("stock_id", Text),
        Column("pred", Float),
        Column("price_1324", Float),
        Column("buy", Float),
        Column("n_over", Integer),  # 幾檔超過門檻
        Column("reason", Text),
        Column("flag", Text),  # 注意股／處置股：名單晚上才收齊，收齊後會補
        Column("sell_date", Text),
        Column("sell", Float),
        Column("sell_at", Text),  # open／close（開盤跌停賣不掉）
        Column("gross", Float),
        Column("net", Float),  # 三種成本
        Column("net_slip2", Float),
        Column("net_full_fee", Float),
        Column("sha", Text),  # 挑選那幾欄的檢查碼，執行紀錄也印了一份
        Column("settle_sha", Text),  # 賣出那幾欄的檢查碼（接在 sha 後面算）
        Column("model_sha", Text),
        Column("code_sha", Text),
        Column("recorded_at", DateTime(timezone=True)),
        Column("settled_at", DateTime(timezone=True)),
    )


overnight_days = _overnight_table("overnight_days")  # docs/overnight.md
overnight_vote_days = _overnight_table("overnight_vote_days")  # 投票版，docs/overnight-vote.md
overnight_ai_days = _overnight_table("overnight_ai_days")  # AI 版晚上的帳，docs/overnight-ai.md

overnight_ai_picks = Table(  # AI 版中午的決定：13:25 以前存，只新增、不更新
    "overnight_ai_picks", metadata,
    Column("date", Text, primary_key=True),
    Column("status", Text, nullable=False),  # pick 有挑／none 不買
    Column("stock_id", Text),
    Column("price", Float),  # 決定時看到的價
    Column("why", Text),
    Column("detail", JSON(none_as_null=True)),  # 候選、幾次的回答、看了哪些新聞、題目的檢查碼、型號
    Column("prev_sha", Text),
    Column("sha", Text),  # 接著前一筆的檢查碼算，執行紀錄也印了一份
    Column("recorded_at", Text),  # UTC、到秒
)

attention_days = Table(  # 每個交易日的注意股、處置股名單（attention.py 的 kv 只有最新一天）
    "attention_days", metadata,
    Column("date", Text, primary_key=True),
    Column("list", Text, primary_key=True),
    Column("items", JSON),
    Column("got_at", DateTime(timezone=True)),
    Column("final", Boolean),  # 那天晚上 9 點以後抓的
)

kv = Table(  # 回測結果、上次更新時間等
    "kv", metadata,
    Column("key", Text, primary_key=True),
    Column("value", JSON),
    Column("updated_at", DateTime(timezone=True)),
)

# ---------- 美股（每天美股收盤後另外跑 twswing.web.us_daily） ----------

us_prices = Table(
    "us_prices", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("date", Text, primary_key=True),  # 美股日期（美東）
    Column("open", Float), Column("high", Float), Column("low", Float), Column("close", Float),
    Column("adj_close", Float),  # 還原股息的收盤，算漲跌和 20 日線用
    Column("volume", BigInteger),
)

us_symbols = Table(
    "us_symbols", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("name", Text),
    Column("en", Text),  # 英文公司名，搜尋用
)

us_series = Table(  # 美股市場頁追蹤的每一檔：一檔一列，整段日K放在 data（每天整段換掉，分割後不會一半新一半舊）
    "us_series", metadata,
    Column("stock_id", Text, primary_key=True),
    Column("date", Text),  # 最後一天
    Column("close", Float),
    Column("data", JSON),  # { d: 日期, c: 收盤, v: 成交量 }
)

us_daily = Table(  # 每天的美股燈號：QQQ 對 200 日線
    "us_daily", metadata,
    Column("date", Text, primary_key=True),
    Column("on", Boolean),
    Column("exposure", Float),
    Column("detail", JSON),
)


def is_us(stock_id: str) -> bool:
    """美股代號以英文字母開頭（QQQ、BRK-B），台股代號一律以數字開頭（2330、00631L）。
    只認 ASCII：isalpha() 對中文也是 True，「台積電」會變成美股。"""
    return bool(stock_id) and stock_id[0].isascii() and stock_id[0].isalpha()


DATA_TABLES = {"prices": prices, "corporate_actions": corporate_actions, "institutional": institutional,
               "month_revenue": month_revenue, "stocks": stocks}


def get_engine(url: str | None = None) -> Engine:
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("沒有設定 DATABASE_URL")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    # hide_parameters：錯誤訊息短一點，不帶寫進去的那一大批值
    if "postgresql" not in url:
        return create_engine(url, hide_parameters=True)
    # 連線沒有回應時最多等 10 秒就算失敗：不設的話會一直等，網站第一次連線卡住，後面的請求全部跟著卡
    return create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2, hide_parameters=True,
                         connect_args={"connect_timeout": 10})


def init_db(engine: Engine) -> None:
    metadata.create_all(engine)
    add_missing_columns(engine)
    if engine.dialect.name == "postgresql":
        # 舊版用 VARCHAR(n) 建的表（資料裡有超過長度的名稱），一律改成 TEXT
        with engine.begin() as conn:
            rows = conn.exec_driver_sql(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND data_type = 'character varying'"
            ).all()
            for table, column in rows:
                if table in metadata.tables:
                    conn.exec_driver_sql(f'ALTER TABLE "{table}" ALTER COLUMN "{column}" TYPE TEXT')


def add_missing_columns(engine: Engine) -> None:
    """表已經存在時 create_all 不會加新欄位，這裡補上（只加可以是空值的新欄位，不改舊資料）。"""
    insp = inspect(engine)
    have_tables = set(insp.get_table_names())
    once = "IF NOT EXISTS " if engine.dialect.name == "postgresql" else ""  # 網站和每日更新同時啟動，兩邊都會來加
    with engine.begin() as conn:
        for table in metadata.sorted_tables:
            if table.name not in have_tables:
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have and not col.primary_key:
                    kind = col.type.compile(dialect=engine.dialect)
                    conn.exec_driver_sql(f'ALTER TABLE "{table.name}" ADD COLUMN {once}"{col.name}" {kind}')


def _insert(engine: Engine, table: Table):
    return (postgresql.insert(table) if engine.dialect.name == "postgresql" else sqlite.insert(table))


def upsert(engine: Engine, table: Table, rows: list[dict] | pd.DataFrame, chunk: int = 2000) -> int:
    if isinstance(rows, pd.DataFrame):
        cols = [c for c in rows.columns if c in table.c]
        rows = [{k: (None if pd.isna(v) else (v.item() if hasattr(v, "item") else v)) for k, v in r.items()}
                for r in rows[cols].to_dict("records")]
    if not rows:
        return 0
    pk = [c.name for c in table.primary_key.columns]
    with engine.begin() as conn:
        for i in range(0, len(rows), chunk):
            part = rows[i:i + chunk]
            stmt = _insert(engine, table).values(part)
            update = {c: stmt.excluded[c] for c in part[0] if c not in pk}
            stmt = stmt.on_conflict_do_update(index_elements=pk, set_=update) if update \
                else stmt.on_conflict_do_nothing(index_elements=pk)
            conn.execute(stmt)
    return len(rows)


def read_df(engine: Engine, stmt) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(stmt, conn)


def set_kv(engine: Engine, key: str, value) -> None:
    upsert(engine, kv, [{"key": key, "value": value, "updated_at": datetime.now(timezone.utc)}])


def get_kv(engine: Engine, key: str, default=None):
    with engine.connect() as conn:
        row = conn.execute(select(kv.c.value).where(kv.c.key == key)).first()
    if row is None:
        return default
    v = row[0]
    return json.loads(v) if isinstance(v, str) else v


def prune(engine: Engine, before: str) -> None:
    """刪掉 before 之前的日K等資料，資料庫才不會超過 Neon 免費版的 1 GB。"""
    with engine.begin() as conn:
        for t in (prices, institutional, corporate_actions, index_daily):
            conn.execute(delete(t).where(t.c.date < before))
        conn.execute(delete(month_revenue).where(month_revenue.c.date < str(int(before[:4]) - 2) + before[4:]))


def prune_us(engine: Engine, before: str) -> None:
    with engine.begin() as conn:
        conn.execute(delete(us_prices).where(us_prices.c.date < before))
        conn.execute(delete(us_daily).where(us_daily.c.date < before))


def _rows_by_date(engine: Engine, t: Table, since: str) -> dict[str, int]:
    with engine.connect() as conn:
        return {d: n for d, n in conn.execute(select(t.c.date, func.count()).where(t.c.date >= since).group_by(t.c.date))}


def sync_mirror(src: Engine, mirror: Engine, since: str, refetch_since: str | None = None) -> None:
    """把 src（Neon）裡 since 之後的行情等資料補進本機 SQLite 鏡像，只抓鏡像還沒有的日子。

    每天算訊號要讀近兩年全部個股；直接從 Neon 讀一次約一百多 MB，免費方案每月只有 5 GB 傳輸，
    所以 GitHub Actions 把鏡像存在快取裡，每天只從 Neon 拿新的一兩天。
    refetch_since：這次重抓過的最早一天（補齊之前不完整的日子），從那天起重新同步。
    """
    init_db(mirror)
    for t in (prices, institutional, corporate_actions, month_revenue):
        have = read_df(mirror, select(func.max(t.c.date).label("d")))["d"].iloc[0]
        # 重抓鏡像最後一天，那天的資料可能被補跑改過
        start = since if have is None or (t is not month_revenue and have < since) else have
        if refetch_since and t is not month_revenue and refetch_since < start:
            start = max(refetch_since, since)
        if t is month_revenue:  # 以前的月份後來補過公司（revenue_fill.py）：從家數變多的那個月起重抓
            floor = str(int(since[:4]) - 2) + since[4:]
            full, mine = _rows_by_date(src, t, floor), _rows_by_date(mirror, t, floor)
            start = min([start if have else floor, *(d for d, n in full.items() if n > mine.get(d, 0))])
        if t is corporate_actions:
            # 除權息會被換掉或拿掉（補抓後 reference 換成 dividend、人工刪掉記錯的），鏡像只補新的會一直留著舊的。
            # 兩年也才幾千筆，每次整張重抓
            start = since
        df = read_df(src, select(t).where(t.c.date >= start))
        if t is corporate_actions:
            with mirror.begin() as conn:
                conn.execute(delete(t))
        upsert(mirror, t, df)
    upsert(mirror, stocks, read_df(src, select(stocks)))
    prune(mirror, since)
