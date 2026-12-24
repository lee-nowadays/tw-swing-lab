"""注意股、處置股（12/23 審查）：證交所、櫃買中心每天公布的名單。

處置股要分盤撮合（例如每 5 分鐘撮合一次）、有的要先收款券，跟回測假設的「開盤成交」不一樣；
新高突破最容易碰到。網站在個股候選和個股頁標出來，只是提醒，不改規則、不改模擬帳戶。

「查過、沒有列入」和「不知道」分開（12/24）：四份名單各自記有沒有收到，沒收到的那一份就是 unknown，不當成沒有。
查詢一律帶日期：不帶日期時交易所給的是「現在」這天的，過了午夜才跑就會拿到隔天的空名單。
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from twswing.web import db

# 注意股只查那一天；處置股查「那天到下一個交易日」有在處置的（隔天才開始處置的也要）
TWSE_NOTICE = "https://www.twse.com.tw/rwd/zh/announcement/notice?response=json&startDate={d}&endDate={d}"
TWSE_PUNISH = "https://www.twse.com.tw/rwd/zh/announcement/punish?response=json&startDate={d}&endDate={n}"
TPEX_NOTICE = "https://www.tpex.org.tw/www/zh-tw/bulletin/attention?startDate={ds}&endDate={ds}&response=json"
TPEX_PUNISH = "https://www.tpex.org.tw/www/zh-tw/bulletin/disposal?startDate={ds}&endDate={ns}&response=json"
LISTS = {  # 名單 → (網址, 市場, 種類)
    "twse_notice": (TWSE_NOTICE, "twse", "notice"), "tpex_notice": (TPEX_NOTICE, "tpex", "notice"),
    "twse_disposal": (TWSE_PUNISH, "twse", "disposal"), "tpex_disposal": (TPEX_PUNISH, "tpex", "disposal"),
}
LIST_NAMES = {"twse_notice": "上市注意股", "tpex_notice": "上櫃注意股", "twse_disposal": "上市處置股",
              "tpex_disposal": "上櫃處置股"}
TAIPEI = timezone(timedelta(hours=8))
FINAL_HOUR = 21  # 那天晚上 9 點以後抓到的才當最後版本；更早抓的，之後的執行會再抓一次，在那之前沒列入的都算 unknown
UNKNOWN_TEXT = "注意股、處置股名單還沒收齊，不確定這檔有沒有被列入"
KV_KEY = "attention"


def _roc(s: str) -> str | None:
    m = re.match(r"\s*(\d{2,3})[./](\d{1,2})[./](\d{1,2})", str(s))
    if not m:
        return None
    return date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))).isoformat()


def _table(payload: dict) -> tuple[list[str], list[list]]:
    if "tables" in payload:  # 櫃買
        t = (payload.get("tables") or [{}])[0]
        return t.get("fields") or [], t.get("data") or []
    return payload.get("fields") or [], payload.get("data") or []


def _col(fields: list[str], *names: str) -> int | None:
    for n in names:
        for i, f in enumerate(fields):
            if n in str(f):
                return i
    return None


def parse_notice(payload: dict, day: str | None = None) -> dict[str, dict]:
    """注意股：{代號: {"kind": "notice", "until": None, "text": 原因}}。給 day 就只收那天公布的。"""
    fields, rows = _table(payload)
    ci, ri, di = _col(fields, "證券代號"), _col(fields, "注意交易資訊"), _col(fields, "公告日期", "日期")
    out = {}
    for r in rows:
        if ci is None or ci >= len(r):
            continue
        if day and di is not None and _roc(r[di]) != day:
            continue
        sid = str(r[ci]).strip()
        if sid:
            out[sid] = {"kind": "notice", "until": None, "text": str(r[ri]).strip() if ri is not None else ""}
    return out


def parse_disposal(payload: dict) -> dict[str, dict]:
    """處置股：{代號: {"kind": "disposal", "until": 處置最後一天, "text": 處置措施}}。"""
    fields, rows = _table(payload)
    ci, pi, mi = _col(fields, "證券代號"), _col(fields, "處置起迄", "處置起訖"), _col(fields, "處置措施")
    out = {}
    for r in rows:
        if ci is None or ci >= len(r):
            continue
        sid = str(r[ci]).strip()
        period = str(r[pi]) if pi is not None else ""
        parts = re.split(r"[～~]", period)
        until = _roc(parts[-1]) if len(parts) > 1 else None
        if sid and (sid not in out or (until or "") > (out[sid]["until"] or "")):  # 連續處置會有兩列，留最晚結束的
            out[sid] = {"kind": "disposal", "until": until, "text": str(r[mi]).strip() if mi is not None else ""}
    return out


def fetch(http, day: str, next_day: str) -> tuple[dict[str, dict[str, dict]], list[str]]:
    """抓四份名單。回傳（{名單: {代號: 內容}}，只有收到的；沒收到的說明）。

    注意股名單是空的當成還沒公布：交易日連權證一起算，每天都有好幾檔。處置股可以真的沒有。"""
    got, notes = {}, []
    ds, ns = day.replace("-", "/"), next_day.replace("-", "/")
    for name, (url, _, kind) in LISTS.items():
        try:
            payload = http.json(url.format(d=day.replace("-", ""), n=next_day.replace("-", ""), ds=ds, ns=ns))
            fields, _rows = _table(payload)
            if _col(fields, "證券代號") is None:
                raise ValueError("格式不對")
            items = parse_notice(payload, day) if kind == "notice" else parse_disposal(payload)
            if kind == "notice" and not items:
                raise ValueError("還沒公布")
            got[name] = items
        except Exception as err:  # noqa: BLE001
            notes.append(f"{LIST_NAMES[name]}名單沒有收到：{err}")
    return got, notes


def load(engine) -> dict:
    v = db.get_kv(engine, KV_KEY, {}) or {}
    # 12/23 的舊格式沒記有沒有收齊，不用（當成沒查到）
    return v if isinstance(v, dict) and isinstance(v.get("lists"), dict) and isinstance(v.get("got"), dict) else {}


def final_lists(saved: dict) -> set[str]:
    """哪幾份是最後版本：那個交易日晚上 9 點以後收到的（更早收到的，交易所之後可能還會加）。"""
    if not saved.get("date"):
        return set()
    cut = datetime.fromisoformat(saved["date"]).replace(tzinfo=TAIPEI) + timedelta(hours=FINAL_HOUR)
    return {n for n, at in saved["got"].items() if datetime.fromisoformat(at) >= cut}


def refresh(engine, http, day: str, next_day: str, now: datetime | None = None) -> str:
    """更新 day 這個交易日的名單，四份都是最後版本就不重抓。這次沒收到的那份：同一天先前收到的照用；
    換了一天就只沿用還沒過期的處置股（got 沒有它，所以其他股票仍算沒查到）。"""
    now = (now or datetime.now(timezone.utc)).astimezone(TAIPEI)
    old = load(engine)
    if old.get("date", "") > day:
        return f"注意股、處置股已有 {old['date']} 的名單"
    same = old.get("date") == day
    if same and final_lists(old) == set(LISTS):
        return f"{day} 的注意股、處置股名單已收齊"
    lists, notes = fetch(http, day, next_day)
    got = {n: now.isoformat(timespec="seconds") for n in lists}
    for name, prev in (old.get("lists") or {}).items():
        if name in lists or name not in LISTS:
            continue
        if same:
            lists[name] = prev
            if name in old["got"]:
                got[name] = old["got"][name]
        elif LISTS[name][2] == "disposal":
            lists[name] = {k: v for k, v in prev.items() if not v.get("until") or v["until"] >= next_day}
    saved = {"date": day, "got": got, "lists": lists}
    db.set_kv(engine, KV_KEY, saved)
    n = {k: sum(len(v) for name, v in lists.items() if LISTS[name][2] == k) for k in ("notice", "disposal")}
    return (f"{day} 注意股 {n['notice']} 檔、處置股 {n['disposal']} 檔，收到 {len(got)}/{len(LISTS)} 份、"
            f"最後版本 {len(final_lists(saved))} 份" + (f"（{'；'.join(notes)}）" if notes else ""))


def check(saved: dict, sid: str, market: str | None, day: str | None, next_day: str | None) -> tuple[str, str | None]:
    """一檔股票在 day 收盤後、下一個交易日 next_day 的狀態：
    ("listed", 一句話)、("clear", None)＝該查的名單都是最後版本、沒有列入、("unknown", 一句話)＝名單沒收齊。"""
    if not saved or not day or not next_day:
        return "unknown", UNKNOWN_TEXT
    names = [n for n in LISTS if market not in ("twse", "tpex") or LISTS[n][1] == market]
    lists = saved["lists"]
    for n in names:  # 處置股照自己的結束日，名單是前幾天的也算
        item = lists.get(n, {}).get(sid) if LISTS[n][2] == "disposal" else None
        if item and (not item.get("until") or item["until"] >= next_day):
            u = item.get("until")
            until = f"到 {int(u[5:7])}/{int(u[8:10])}" if u else ""
            return "listed", f"處置股{until}：分盤撮合、可能要先收款，成交方式和平常不同"
    if saved["date"] != day:
        return "unknown", UNKNOWN_TEXT
    if any(sid in lists.get(n, {}) for n in names if LISTS[n][2] == "notice"):
        return "listed", "注意股：最近漲跌或成交量異常，交易所列入注意"
    return ("clear", None) if set(names) <= final_lists(saved) else ("unknown", UNKNOWN_TEXT)
