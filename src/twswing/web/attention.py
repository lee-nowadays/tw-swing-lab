"""注意股、處置股（12/23 審查）：證交所、櫃買中心每天公布的名單。

處置股要分盤撮合（例如每 5 分鐘撮合一次）、有的要先收款券，跟回測假設的「開盤成交」不一樣；
新高突破最容易碰到。網站在個股候選和個股頁標出來，只是提醒，不改規則、不改模擬帳戶。
"""

from __future__ import annotations

import re
from datetime import date

from twswing.web import db

TWSE_NOTICE = "https://www.twse.com.tw/rwd/zh/announcement/notice?response=json"
TWSE_PUNISH = "https://www.twse.com.tw/rwd/zh/announcement/punish?response=json"
TPEX_NOTICE = "https://www.tpex.org.tw/www/zh-tw/bulletin/attention?response=json"
TPEX_PUNISH = "https://www.tpex.org.tw/www/zh-tw/bulletin/disposal?response=json"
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


def parse_notice(payload: dict) -> dict[str, dict]:
    """注意股：{代號: {"kind": "notice", "until": None, "text": 原因}}。"""
    fields, rows = _table(payload)
    ci, ri = _col(fields, "證券代號"), _col(fields, "注意交易資訊")
    out = {}
    for r in rows:
        if ci is None or ci >= len(r):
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
        if sid:
            out[sid] = {"kind": "disposal", "until": until, "text": str(r[mi]).strip() if mi is not None else ""}
    return out


def fetch(http) -> tuple[dict[str, dict], list[str], set[str]]:
    """抓四份名單；處置蓋過注意。回傳 (名單, 抓不到的說明, 抓不到的是哪幾種 {"notice","disposal"})。"""
    items: dict[str, dict] = {}
    notes, failed = [], set()
    for url, parse, kind in ((TWSE_NOTICE, parse_notice, "notice"), (TPEX_NOTICE, parse_notice, "notice"),
                             (TWSE_PUNISH, parse_disposal, "disposal"), (TPEX_PUNISH, parse_disposal, "disposal")):
        try:
            for sid, v in parse(http.json(url)).items():
                if kind == "notice" and items.get(sid, {}).get("kind") == "disposal":
                    continue
                items[sid] = v
        except Exception as err:  # noqa: BLE001
            notes.append(f"注意股、處置股名單沒抓到一份：{err}")
            failed.add(kind)
    return items, notes, failed


def update(engine, http, day: str) -> str:
    """有一份沒抓到時，那一種沿用上次的（處置期間還沒過的處置股不會因為一次沒抓到就消失；審查 12/23）。"""
    items, notes, failed = fetch(http)
    if not items and notes:
        return "；".join(notes)
    if failed:
        old = (db.get_kv(engine, KV_KEY, {}) or {}).get("items") or {}
        for sid, v in old.items():
            if v.get("kind") in failed and sid not in items:
                if v["kind"] == "disposal" and v.get("until") and v["until"] < day:
                    continue
                items[sid] = v
    db.set_kv(engine, KV_KEY, {"date": day, "items": items})
    n_d = sum(1 for v in items.values() if v["kind"] == "disposal")
    return f"注意股 {len(items) - n_d} 檔、處置股 {n_d} 檔" + (f"（{'；'.join(notes)}）" if notes else "")


def flags(engine, today: str | None = None) -> dict[str, dict]:
    """注意股沒有結束日：名單不是 today 這天的就不算注意股（一直抓不到時不會永遠掛著）。處置股看自己的結束日。"""
    v = db.get_kv(engine, KV_KEY, {}) or {}
    if not isinstance(v, dict):
        return {}
    items = v.get("items") or {}
    if today and v.get("date") and v["date"] < today:
        items = {k: x for k, x in items.items() if x.get("kind") == "disposal"}
    return items


def label(item: dict | None, today: str | None = None) -> str | None:
    """網站上的一句：處置股寫到哪天、撮合方式不同；注意股只寫是注意股。過期的處置不寫。"""
    if not item:
        return None
    if item["kind"] == "disposal":
        if item.get("until") and today and item["until"] < today:
            return None
        u = item.get("until")
        until = f"到 {int(u[5:7])}/{int(u[8:10])}" if u else ""
        return f"處置股{until}：分盤撮合、可能要先收款，成交方式和平常不同"
    return "注意股：最近漲跌或成交量異常，交易所列入注意"
