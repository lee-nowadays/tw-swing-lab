"""第四輪 R4-U1：模擬帳戶每天跑用的 NYSE 交易日曆（規格 v5 第 2.3 節，登記 calendar_live）。

回測不用這個（回測的交易日＝SPY 有資料的日子）；每天跑時不能靠「明天有沒有資料」判斷今天是不是月底，
所以自建假日表。不加套件。

假日：元旦、MLK（1 月第三個週一）、總統日（2 月第三個週一）、耶穌受難日、陣亡將士（5 月最後一個週一）、
六月節（6-19，2022 起）、獨立紀念日、勞動節（9 月第一個週一）、感恩節（11 月第四個週四）、聖誕節。
週末順延：週日的假日改週一休；週六的假日改前一個週五休，例外：那個週五是月底（會計期間結束）就不休
（元旦落週六時 12-31 照常開：2010-12-31、2021-12-31、2027-12-31）。
另加臨時停市清單（事前公告的停市在公告當天加進來；規格 2.3 (2)）。
"""

from __future__ import annotations

from datetime import date, timedelta

SPECIAL_CLOSURES = ("2007-01-02", "2012-10-29", "2012-10-30", "2018-12-05", "2025-01-09")


def easter(year: int) -> date:
    """西曆復活節（Anonymous Gregorian algorithm）。"""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _is_month_end_weekday(d: date) -> bool:
    """d 之後的下一個平日在下個月（會計期間結束）。"""
    n = d + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n.month != d.month


def _observed(d: date) -> date | None:
    """固定日期的假日照週末順延規則實際休哪一天；週六的假日遇月底週五不休 → None。"""
    if d.weekday() == 6:
        return d + timedelta(days=1)
    if d.weekday() == 5:
        fri = d - timedelta(days=1)
        return None if _is_month_end_weekday(fri) else fri
    return d


def holidays(year: int, closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> set[str]:
    """year 年 NYSE 休市的平日（含臨時停市清單）。"""
    fixed = [date(year, 1, 1), date(year, 7, 4), date(year, 12, 25)]
    if year >= 2022:
        fixed.append(date(year, 6, 19))
    days = [_observed(d) for d in fixed]
    # 下一年的元旦落週六 → 今年 12-31 是週五、月底 → 照常開（_observed 已處理）；不會跑到別年
    days += [_nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3), easter(year) - timedelta(days=2),
             _last_weekday(year, 5, 0), _nth_weekday(year, 9, 0, 1), _nth_weekday(year, 11, 3, 4)]
    out = {d.isoformat() for d in days if d is not None and d.year == year}
    return out | {c for c in closures if c.startswith(f"{year}-")}


def is_open(day: str, closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> bool:
    d = date.fromisoformat(day)
    return d.weekday() < 5 and day not in holidays(d.year, closures)


def trading_days(start: str, end: str, closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> list[str]:
    d, e, out = date.fromisoformat(start), date.fromisoformat(end), []
    cache: dict[int, set[str]] = {}
    while d <= e:
        if d.weekday() < 5:
            hs = cache.setdefault(d.year, holidays(d.year, closures))
            if d.isoformat() not in hs:
                out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def next_open(day: str, closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> str:
    d = date.fromisoformat(day) + timedelta(days=1)
    while not is_open(d.isoformat(), closures):
        d += timedelta(days=1)
    return d.isoformat()


def prev_open(day: str, closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> str:
    d = date.fromisoformat(day) - timedelta(days=1)
    while not is_open(d.isoformat(), closures):
        d -= timedelta(days=1)
    return d.isoformat()


def is_month_end(day: str, closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> bool:
    """d 是交易日，且照假日表 d 之後的下一個交易日在下個月。"""
    return is_open(day, closures) and next_open(day, closures)[:7] != day[:7]


def live_check(day: str, spy_dates: set[str], closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> dict:
    """每天跑的第一步（規格 2.3「臨時停市」）：假日表說 d 有開、但 SPY 沒有 d → 中止、不出訊號。

    回傳 {"ok": bool, "signal": bool, "message": str}；ok＝False 時當天不出訊號。
    確認停市後，呼叫端把 d 加進 closures 重跑：d 不再是交易日，月底自然變成 d 之前最後一個交易日。"""
    if not is_open(day, closures):
        return {"ok": True, "signal": False, "message": f"{day} 休市"}
    if day not in spy_dates:
        return {"ok": False, "signal": False, "message": f"{day} 假日表說有開、SPY 沒有資料：可能臨時停市或資料延遲，當天中止"}
    return {"ok": True, "signal": is_month_end(day, closures), "message": ""}


def rerun_delay(day: str, rerun_on: str, closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> dict:
    """停市（或資料延遲）後重跑的時效（規格 2.3 (1)(3)）：重跑日 rerun_on 晚於 d 之後第一個交易日 T1 的開盤
    → 那天的單照「沒成交隔天重下」處理，記「停市延誤」。rerun_on 是重跑發生在美股開盤前的日期
    （同一天開盤前重跑不算延誤）；回傳延誤交易日數（0＝沒延誤）。"""
    t1 = next_open(day, closures)
    if rerun_on <= t1:
        return {"t1": t1, "delayed": False, "delay_days": 0}
    n, d = 0, t1
    while d < rerun_on:
        n += 1
        d = next_open(d, closures)
    return {"t1": t1, "delayed": True, "delay_days": n}


def compare_with_data(spy_dates: list[str], start: str = "2006-01-01",
                      closures: tuple[str, ...] | list[str] = SPECIAL_CLOSURES) -> dict:
    """CI 用真資料驗證：假日表推的交易日 vs SPY 有資料的日子（start～SPY 最後一天）。"""
    have = sorted(d for d in spy_dates if d >= start)
    if not have:
        return {"ok": False, "missing_in_data": [], "extra_in_data": [], "message": "SPY 沒有資料"}
    want = trading_days(have[0], have[-1], closures)
    miss = sorted(set(want) - set(have))
    extra = sorted(set(have) - set(want))
    return {"ok": not miss and not extra, "missing_in_data": miss, "extra_in_data": extra,
            "message": "" if not miss and not extra else f"假日表有開、SPY 沒資料 {miss[:20]}；SPY 有、假日表說休 {extra[:20]}"}
