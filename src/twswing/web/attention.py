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


def fetch(http) -> tuple[dict[str, dict], list[str]]:
    """抓四份名單；處置蓋過注意。抓不到的那份記在 notes，不影響其他。"""
    items: dict[str, dict] = {}
    notes = []
    for url, parse in ((TWSE_NOTICE, parse_notice), (TPEX_NOTICE, parse_notice),
                       (TWSE_PUNISH, parse_disposal), (TPEX_PUNISH, parse_disposal)):
        try:
            items.update(parse(http.json(url)))
        except Exception as err:  # noqa: BLE001
            notes.append(f"注意股、處置股名單沒抓到一份：{err}")
    return items, notes


def update(engine, http, day: str) -> str:
    items, notes = fetch(http)
    if not items and notes:
        return "；".join(notes)
    db.set_kv(engine, KV_KEY, {"date": day, "items": items})
    n_d = sum(1 for v in items.values() if v["kind"] == "disposal")
    return f"注意股 {len(items) - n_d} 檔、處置股 {n_d} 檔" + (f"（{'；'.join(notes)}）" if notes else "")


def flags(engine) -> dict[str, dict]:
    v = db.get_kv(engine, KV_KEY, {}) or {}
    return v.get("items") or {} if isinstance(v, dict) else {}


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
