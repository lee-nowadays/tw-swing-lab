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
# 證交所公告過、但休市日表上抓不到的日子：表每年 12 月就換成明年的，網站 2026-12-18 第一次抓時已經沒有這天。
# 2026-12-25 行憲紀念日（證交所公告）
KNOWN_CLOSED = frozenset({"2026-12-25"})
NOT_CLOSED = ("開始交易", "最後交易")  # 「春節前最後交易日」這類是有開市的日子
MAX_CATCHUP_DAYS = 10  # 每日更新一次最多補幾個漏掉的交易日，其餘下次再補
RETRY_TRADING_DAYS = 5  # 不完整的日子在最近 5 個交易日內會重抓；更早的就照現有資料往前算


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


def saved_holidays(saved) -> set[str]:
    """資料庫 kv "tw_holidays" 裡的休市日，加上表上抓不到的（KNOWN_CLOSED）。讀休市日一律走這裡。"""
    days = saved.get("days") if isinstance(saved, dict) else None
    return set(days or []) | KNOWN_CLOSED


LUNAR_BREAK = 5  # 春節一定連休 5 個平日以上；1、2 月的元旦、補假、二二八都沒這麼長


def settle_only(holidays: set[str]) -> set[str]:
    """不能買賣、但銀行照樣扣款入帳的日子：證交所每年春節休市那一段的前兩個平日「只辦理結算交割」。
    存著的休市日只有日期、沒有名稱，所以從日期推：1、2 月連續休 5 個平日以上的那一段就是春節。單獨放的假、颱風假不算。"""
    out, run = set(), []
    for day in sorted(d for d in holidays if d[5:7] in ("01", "02") and date.fromisoformat(d).weekday() < 5):
        run = [*run, day] if run and next_tw_day(run[-1], set()) == day else [day]
        if len(run) == LUNAR_BREAK:
            out |= set(run[:2])
    return out


def next_tw_day(day: str, holidays: set[str]) -> str:
    """day 的下一個台股交易日。"""
    d = date.fromisoformat(day) + timedelta(days=1)
    while not tw_open(d, holidays):
        d += timedelta(days=1)
    return d.isoformat()


def session_day(now: datetime | None = None) -> str:
    """晚上的排程在處理哪一天：GitHub 常常晚好幾個小時、過了午夜才跑，中午以前都還算前一天的。"""
    return ((now or datetime.now(timezone.utc)).astimezone(TAIPEI) - timedelta(hours=12)).date().isoformat()


def tw_open(day: date, holidays: set[str]) -> bool:
    return day.weekday() < 5 and day.isoformat() not in holidays


def prev_tw_day(day: str, holidays: set[str]) -> str:
    """day 的上一個台股交易日（照週末和休市日判斷）。"""
    d = date.fromisoformat(day) - timedelta(days=1)
    while not tw_open(d, holidays):
        d -= timedelta(days=1)
    return d.isoformat()


def tw_days_between(after: str, until: str, holidays: set[str]) -> list[str]:
    """after（不含）到 until（含）之間的台股交易日，由舊到新。"""
    d, end, out = date.fromisoformat(after) + timedelta(days=1), date.fromisoformat(until), []
    while d <= end:
        if tw_open(d, holidays):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def plan_days(last: str | None, target: str, holidays: set[str], pending: list[str],
              manual: bool = False) -> tuple[list[str], list[str], list[str]]:
    """這次要依序跑的日子。回傳（要跑的日子、放棄重抓的不完整日、說明）。

    last：資料庫加權指數最後一天；pending：之前標成不完整、還沒補齊的日子。
    要跑的＝ last 之後到 target 的交易日（最多 MAX_CATCHUP_DAYS 天）＋最近幾個交易日內的不完整日＋target。"""
    notes: list[str] = []
    gaps = tw_days_between(last, target, holidays) if last and last < target else []
    include_target = manual or tw_open(date.fromisoformat(target), holidays)
    if len(gaps) > MAX_CATCHUP_DAYS:
        notes.append(f"漏了 {len(gaps)} 個交易日（{gaps[0]} 起），這次先補到 {gaps[MAX_CATCHUP_DAYS - 1]}，其餘下次再補")
        gaps, include_target = gaps[:MAX_CATCHUP_DAYS], False
    elif gaps and gaps != [target]:
        notes.append(f"補跑漏掉的交易日：{'、'.join(d for d in gaps if d != target)}")
    cutoff = target if tw_open(date.fromisoformat(target), holidays) else prev_tw_day(target, holidays)
    for _ in range(RETRY_TRADING_DAYS - 1):
        cutoff = prev_tw_day(cutoff, holidays)
    retry = [d for d in pending if cutoff <= d <= target]
    dropped = [d for d in pending if d < cutoff]
    for d in dropped:
        notes.append(f"{d} 的資料一直補不齊，模擬帳戶照現有資料往前算")
    days = set(gaps) | set(retry) | ({target} if include_target else set())
    if not include_target:
        days = {d for d in days if not gaps or d <= gaps[-1]}
    return sorted(days), dropped, notes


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
