"""把以前月份的月營收補齊：python -m twswing.web.revenue_fill

每日更新抓的公開資料只有最新一個月，網站開張以前的月份是從研究用的資料庫搬來的，那裡只有曾經常交易的一千多家。
公開資訊觀測站每個月有一份全部公司的檔案（上市、上櫃各一份），過了次月 15 日就去拿一次，缺的公司補進來：
- 最近 MONTHS 個月每個月只拿一次，拿到了記在 kv "revenue_filled"；沒拿到的下次再試，不擋別的月份。
- 只補沒有的公司，已經存著的數字不改（不一樣的只印出家數）。
- 之後每個月也會再對一次：10 日以後才補公布的、那幾天剛好沒抓到的，都在這裡補上。
掛在「重算市場儀表板」（平日 22:40）前面。印出來的只有月份和家數。"""
from __future__ import annotations

import csv
import io
import sys
import time
from datetime import date, datetime

import pandas as pd
import requests
from sqlalchemy import select

from twswing.web import db
from twswing.web.sources import parse_revenue
from twswing.web.trading_calendar import TAIPEI

URL = ("https://mopsov.twse.com.tw/server-java/FileDownLoad?step=9&functionName=show_file2"
       "&filePath=/t21/{market}/&fileName=t21sc03_{roc}_{month}.csv")
MARKETS = ("sii", "otc")  # 上市、上櫃
MONTHS = 36  # 個股頁的月營收圖畫 36 個月
SETTLED_DAY = 15  # 公司要在次月 10 日前公布，遇到假日會順延
MIN_ROWS = 500  # 一份少於這麼多家就是檔案不對
KEY = "revenue_filled"
PAUSE = 5.0  # 抓太快會被擋


def due_months(today: date, have: set[str]) -> list[tuple[int, int]]:
    """還沒對過的月份，新的在前。最新那個月過了次月 15 日才算。"""
    k = today.year * 12 + today.month - 1 - (1 if today.day >= SETTLED_DAY else 2)
    months = [((k - i) // 12, (k - i) % 12 + 1) for i in range(MONTHS)]
    return [(y, m) for y, m in months if f"{y}-{m:02d}" not in have]


def parse_file(raw: bytes, y: int, m: int) -> pd.DataFrame:
    """一份檔案。欄位名稱和每天抓的公開資料一樣，只差年月寫成 115/10。不是這個月的、家數太少的當成沒抓到。"""
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    def ym(x):  # 115/9、115/09 都認
        a, _, b = str(x.get("資料年月") or "").strip().partition("/")
        return f"{a.strip()}{b.strip():>02}"
    df = parse_revenue([{**x, "資料年月": ym(x)} for x in rows])
    if len(df) < MIN_ROWS or set(zip(df["revenue_year"], df["revenue_month"])) != {(y, m)}:
        raise ValueError(f"檔案不是 {y}-{m:02d} 的月營收（{len(df)} 家）")
    return df.drop_duplicates("stock_id", keep="last")


def download(url: str) -> bytes:
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(PAUSE * 4)
    raise AssertionError


def fill_month(engine, y: int, m: int, files: list[pd.DataFrame]) -> dict:
    """把這個月沒有的公司補進去。回傳 {n: 檔案裡幾家, had: 原本幾家, added: 補了幾家, differ: 營收和存著的差 1% 以上的}。"""
    df = pd.concat(files, ignore_index=True).drop_duplicates("stock_id", keep="last")
    t = db.month_revenue.c
    have = db.read_df(engine, select(t.stock_id, t.revenue).where(t.revenue_year == y).where(t.revenue_month == m))
    old = have.drop_duplicates("stock_id").set_index("stock_id")["revenue"]
    new = df[~df["stock_id"].isin(old.index)]
    if not new.empty:
        db.upsert(engine, db.month_revenue, new)
    both = df[df["stock_id"].isin(old.index)].set_index("stock_id")["revenue"]
    gap = (both - old.reindex(both.index)).abs() > both.abs() * 0.01 + 1000
    return {"n": len(df), "had": len(old), "added": len(new), "differ": int(gap.sum())}


def run(engine, today: date, fetch=download, pause: float = PAUSE) -> int:
    """回傳還有幾個月沒補到。"""
    done = db.get_kv(engine, KEY, {}) or {}
    left = bad = 0
    for y, m in due_months(today, set(done)):
        if bad >= 3:  # 連三個月都拿不到：被擋或網站壞了，下次再來
            left += 1
            continue
        try:
            files = []
            for market in MARKETS:
                files.append(parse_file(fetch(URL.format(market=market, roc=y - 1911, month=m)), y, m))
                time.sleep(pause)
            got = fill_month(engine, y, m, files)
        except Exception as err:  # noqa: BLE001
            print(f"{y}-{m:02d}：沒補到（{type(err).__name__}：{str(err)[:120]}）", flush=True)
            left, bad = left + 1, bad + 1
            continue
        bad = 0
        print(f"{y}-{m:02d}：原本 {got['had']} 家，補 {got['added']} 家，公開資料共 {got['n']} 家；兩邊營收不同 {got['differ']} 家", flush=True)
        done = {**done, f"{y}-{m:02d}": {"n": got["n"], "had": got["had"], "added": got["added"], "on": today.isoformat()}}
        db.set_kv(engine, KEY, {k: done[k] for k in sorted(done)[-MONTHS - 12:]})
    return left


def main() -> int:
    engine = db.get_engine()
    db.init_db(engine)
    left = run(engine, datetime.now(TAIPEI).date())
    if left:
        print(f"還有 {left} 個月沒補到，下次再試")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
