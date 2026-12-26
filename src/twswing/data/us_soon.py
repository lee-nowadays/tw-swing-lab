"""美股的下次財報日期和放空餘額。

- 財報日期：Yahoo（yfinance，非官方）。多數是照往年推的，公司公布之後才會標成已確認；之後還是可能改。
- 放空餘額：FINRA（美國證券業的自律機構）的官方檔，全部股票一個檔，每月結算兩次，結算後一個多星期才公布。
  Yahoo 也有放空股數，但 2026-12-26 對過，有幾家差到一百多倍（例如 ALL），所以不用它的。
- 占流通股多少要除以流通股數，只有 Yahoo 有；算出來不合理（超過 100%）就空著。
"""

from __future__ import annotations

import contextlib
import csv
import io
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

FINRA = "https://cdn.finra.org/equity/otcmarket/biweekly/shrt{day}.csv"
WORKERS = 4
MAX_SECONDS = 240
LOOK_BACK = 45
NY = ZoneInfo("America/New_York")


def fetch_info(ticker: str) -> dict:
    """一檔的下次財報日（美國時間）、是不是估計的、流通股數。"""
    import yfinance as yf
    i = yf.Ticker(ticker).info or {}
    t = i.get("earningsTimestampStart") or i.get("earningsTimestamp")
    f = i.get("floatShares")
    return {"day": datetime.fromtimestamp(t, NY).date().isoformat() if t else None,
            "est": i.get("isEarningsDateEstimate") is not False, "float": float(f) if f and f > 0 else None}


def fetch_all(tickers: list[str], fetch=fetch_info) -> dict[str, dict]:
    """沒抓到的就沒有那一檔。錯誤訊息裡可能有代號，不印。"""
    t0 = time.monotonic()

    def one(t):
        if time.monotonic() - t0 > MAX_SECONDS:
            return t, None
        try:
            return t, fetch(t)
        except Exception:  # noqa: BLE001
            return t, None
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), ThreadPoolExecutor(WORKERS) as ex:
        return {t: r for t, r in ex.map(one, tickers) if r}


def get_file(url: str) -> str | None:
    """那天沒有檔案就是 None。"""
    import requests
    r = requests.get(url, headers={"User-Agent": "daily-market-page/1.0"}, timeout=60)
    return r.text if r.ok else None


def latest_short(today: str, have: str | None, get=get_file, pause=time.sleep) -> dict | None:
    """從今天往回找最新的一份，找到存著的那天就停（沒有更新的回 None）。"""
    d = date.fromisoformat(today)
    for back in range(LOOK_BACK):
        day = (d - timedelta(days=back)).isoformat()
        if have and day <= have:
            return None
        if date.fromisoformat(day).weekday() < 5:
            text = get(FINRA.format(day=day.replace("-", "")))
            if text and (rows := parse_short(text)):
                return {"date": day, "rows": rows}
            pause(0.2)
    return None


def key(symbol: str) -> str:
    return "".join(c for c in symbol.upper() if c.isalnum())


def parse_short(text: str) -> dict[str, dict]:
    """{ 代號（只留英數字，BRK.B 是 BRKB）: { n 放空股數, was 上一次, days 照平均成交量要幾天才買得回來 } }"""
    out = {}
    for r in csv.DictReader(io.StringIO(text), delimiter="|"):
        try:
            n, was = float(r["currentShortPositionQuantity"]), float(r["previousShortPositionQuantity"] or 0)
            days = float(r["daysToCoverQuantity"] or 0)
        except (KeyError, TypeError, ValueError):
            continue
        out[key(r["symbolCode"])] = {"n": n, "was": was, "days": days, "split": bool((r.get("stockSplitFlag") or "").strip())}
    return out


def short_view(row: dict | None, floating: float | None) -> dict | None:
    if not row or row["n"] <= 0:
        return None
    pct = row["n"] / floating * 100 if floating else None
    chg = (row["n"] / row["was"] - 1) * 100 if row["was"] > 0 and not row["split"] else None
    return {"n": int(row["n"]), "pct": round(pct, 1) if pct is not None and pct <= 100 else None,
            "chg": None if chg is None else round(chg, 1), "days": round(row["days"], 1)}
