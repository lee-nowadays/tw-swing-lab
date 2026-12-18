"""交易日曆：台股休市日（每天更新時從證交所抓，存在資料庫）、美股休市日（照規則算），
用來判斷「現在應該要有哪一天的資料」和「下一個能下單的日子」。"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from twswing.data.us import nyse_holidays, nyse_open

TAIPEI = ZoneInfo("Asia/Taipei")
NY = ZoneInfo("America/New_York")
TW_READY = (20, 0)   # 台股每日更新 18:30 開始跑，20:00 以後應該要有當天的資料
US_READY = (19, 30)  # 美股更新台北清晨 6:30 跑（紐約 16:30～17:30 收盤後），紐約 19:30 以後應該要有

# 證交所休市日（https://www.twse.com.tw 的「市場開休市日期」），只取真的不交易的日子
TWSE_HOLIDAY_URLS = (
    "https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule",
    "https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?response=json&queryYear={roc}",
)
NOT_CLOSED = ("開始交易", "最後交易")  # 「春節前最後交易日」這類是有開市的日子


def to_iso(s: str) -> str | None:
    s = str(s).strip()
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{2,3})[-/年](\d{1,2})[-/月](\d{1,2})日?", s) or re.fullmatch(r"(\d{3})(\d{2})(\d{2})", s)
        if not m:
            return None
        y, mo, d = int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def parse_twse_holidays(payload) -> set[str]:
    """證交所兩種格式都吃：開放資料（[{Date, Name, ...}]）和網站查詢（{data: [[日期, 名稱, 說明], ...]}）。"""
    rows: list[tuple[str, str]] = []
    if isinstance(payload, list):
        for r in payload:
            if isinstance(r, dict):
                rows.append((str(r.get("Date") or r.get("date") or ""), str(r.get("Name") or r.get("name") or "")))
    elif isinstance(payload, dict):
        tables = [payload] + [t for t in payload.get("tables") or [] if isinstance(t, dict)]
        for t in tables:
            for r in t.get("data") or []:
                if isinstance(r, (list, tuple)) and r:
                    rows.append((str(r[0]), str(r[1]) if len(r) > 1 else ""))
    out = set()
    for d, name in rows:
        iso = to_iso(d)
        if iso and not any(k in name for k in NOT_CLOSED) and date.fromisoformat(iso).weekday() < 5:
            out.add(iso)
    return out


def fetch_tw_holidays(http, today: date) -> tuple[set[str], list[str]]:
    """抓今年和明年（12 月才有）的休市日。抓不到就回空集合和原因，不擋每日更新。"""
    days, notes = set(), []
    years = [today.year] + ([today.year + 1] if today.month == 12 else [])
    try:
        days |= parse_twse_holidays(http.json(TWSE_HOLIDAY_URLS[0]))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"休市日（開放資料）失敗：{exc}")
    for y in years:
        try:
            days |= parse_twse_holidays(http.json(TWSE_HOLIDAY_URLS[1].format(roc=y - 1911)))
        except Exception as exc:  # noqa: BLE001
            notes.append(f"{y} 年休市日失敗：{exc}")
    return days, notes


def tw_open(day: date, holidays: set[str]) -> bool:
    return day.weekday() < 5 and day.isoformat() not in holidays


def expected_tw_day(holidays: set[str], now: datetime | None = None) -> str:
    """照現在台北時間，網站最新應該要有哪一天的台股收盤。"""
    now = (now or datetime.now(timezone.utc)).astimezone(TAIPEI)
    d = now.date() if (now.hour, now.minute) >= TW_READY else now.date() - timedelta(days=1)
    while not tw_open(d, holidays):
        d -= timedelta(days=1)
    return d.isoformat()


def expected_us_day(now: datetime | None = None) -> str:
    """照現在紐約時間，網站最新應該要有哪一天的美股收盤。"""
    now = (now or datetime.now(timezone.utc)).astimezone(NY)
    d = now.date() if (now.hour, now.minute) >= US_READY else now.date() - timedelta(days=1)
    while not nyse_open(d.isoformat()):
        d -= timedelta(days=1)
    return d.isoformat()


def upcoming(holidays: set[str], start: date, days: int = 120) -> list[str]:
    end = start + timedelta(days=days)
    return sorted(h for h in holidays if start.isoformat() <= h <= end.isoformat())


def us_holidays_around(today: date) -> set[str]:
    return nyse_holidays(today.year) | nyse_holidays(today.year + 1)
