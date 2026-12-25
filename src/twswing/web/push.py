"""手機推播（使用者 12/23）：台股燈號、ETF 換檔規則、QQQ 200 日線規則有變的那天，推一則通知到開過通知的手機。

- 金鑰（VAPID）第一次用到時自動產生，存在資料庫 kv「push_vapid」；訂閱存在 kv「push_subs」。
- 通知只寫規則的狀態，不寫買賣（協調者裁定 12/21：網站不對你的真錢做任何買賣建議）。
- 同一天同一件事只推一次（kv「push_sent」），每日更新重跑不會重推。
- 規則有沒有變，是和「上次說過的狀態」比（kv「push_told_tw」「push_told_us」），不是和前一天比：
  變的那天沒跑、過了午夜才跑、或那次每支手機都沒送到，下一次白天的更新會補說。
  有一支送到就算說過：另一支那次剛好收不到的話，不會再單獨補推給它。
- 推不到（手機取消通知、換手機）回 404／410 的訂閱會自動刪掉。
"""

from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timezone

from twswing.web import db

VAPID_KEY, SUBS_KEY, SENT_KEY = "push_vapid", "push_subs", "push_sent"
TOLD_TW, TOLD_US = "push_told_tw", "push_told_us"
RETRIES, RETRY_WAIT = 2, 5  # 逾時、太頻繁、推播服務自己出錯：隔幾秒再試，最多再試兩次
CONTACT = "https://tw-swing-lab-api.onrender.com"  # 推播服務要的聯絡網址（不用個人信箱）
MAX_SUBS = 20
LIGHT_WORD = {"green": "偏強", "yellow": "普通", "red": "轉弱"}
TW_RULE = {"00631L": "積極狀態（規則的做法是拿 00631L）", "0050": "保守狀態（規則的做法是拿 0050）"}


# ---------- 金鑰 ----------

def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def vapid(engine) -> dict:
    """{"public": 給瀏覽器的公鑰（base64url）, "private": PEM}；沒有就產生一組存起來。"""
    v = db.get_kv(engine, VAPID_KEY)
    if v and v.get("public") and v.get("private"):
        return v
    from cryptography.hazmat.primitives import serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import ec  # noqa: PLC0415

    key = ec.generate_private_key(ec.SECP256R1())
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    v = {"public": _b64(pub), "private": pem}
    db.set_kv(engine, VAPID_KEY, v)
    return v


# ---------- 訂閱 ----------

def subs(engine) -> list[dict]:
    return list(db.get_kv(engine, SUBS_KEY, []) or [])


def _valid(sub: dict) -> bool:
    keys = sub.get("keys") or {}
    ep = sub.get("endpoint") or ""
    return ep.startswith("https://") and len(ep) < 2000 and bool(keys.get("p256dh")) and bool(keys.get("auth"))


def subscribe(engine, sub: dict, label: str = "") -> int:
    if not _valid(sub):
        raise ValueError("訂閱資料不完整")
    clean = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]},
             "label": label[:40], "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    rest = [s for s in subs(engine) if s["endpoint"] != clean["endpoint"]]
    out = (rest + [clean])[-MAX_SUBS:]
    db.set_kv(engine, SUBS_KEY, out)
    return len(out)


def unsubscribe(engine, endpoint: str) -> int:
    out = [s for s in subs(engine) if s["endpoint"] != endpoint]
    db.set_kv(engine, SUBS_KEY, out)
    return len(out)


# ---------- 推 ----------

def _send_one(sub: dict, payload: dict, v: dict) -> int:
    """回傳狀態碼（201 成功）。用 pywebpush；測試會換掉這個函式。"""
    from py_vapid import Vapid02  # noqa: PLC0415
    from pywebpush import WebPushException, webpush  # noqa: PLC0415

    try:
        # 金鑰存的是 PEM：要先轉成 Vapid 物件（直接給字串，pywebpush 會當成 base64 解，每次都失敗）。
        # 用 02（RFC 8292）：01 是舊草案，公鑰不在 Authorization 裡，Apple 的文件寫明要放在裡面
        key = Vapid02.from_pem(v["private"].encode())
        r = webpush({"endpoint": sub["endpoint"], "keys": sub["keys"]}, json.dumps(payload, ensure_ascii=False),
                    vapid_private_key=key, vapid_claims={"sub": CONTACT}, ttl=12 * 3600, timeout=15)
        return getattr(r, "status_code", 201)
    except WebPushException as err:
        return getattr(err.response, "status_code", 0) or 0
    except Exception:  # noqa: BLE001 連線逾時等：這一個算失敗，其他訂閱照推
        return 0


def send(engine, title: str, body: str, url: str = "/", only: str | None = None, sender=None,
         retries: int = RETRIES) -> dict:
    """推給全部訂閱（only＝只推給這個 endpoint）。回傳 {"sent", "failed", "removed"}；404／410 的訂閱刪掉。"""
    sender = sender or _send_one
    v = vapid(engine)
    targets = [s for s in subs(engine) if only is None or s["endpoint"] == only]
    sent = failed = 0
    gone: list[str] = []
    for n in range(retries + 1):
        if n:
            time.sleep(RETRY_WAIT)
        again = []
        for s in targets:
            code = sender(s, {"title": title, "body": body, "url": url}, v)
            if code in (200, 201, 202):
                sent += 1
            elif code in (404, 410):
                gone.append(s["endpoint"])
            elif code in (0, 429) or code >= 500:
                again.append(s)
            else:
                failed += 1
        targets = again
        if not targets:
            break
    failed += len(targets)
    for ep in gone:
        unsubscribe(engine, ep)
    return {"sent": sent, "failed": failed, "removed": len(gone)}


# ---------- 什麼時候推 ----------

def tw_changes(prev: dict | None, cur: dict) -> list[str]:
    """前一個交易日和今天的 market_daily：燈號、ETF 換檔規則有變就各一句。prev 沒有（第一天）就不推。"""
    if not prev:
        return []
    out = []
    if prev.get("light") != cur.get("light") and cur.get("light") in LIGHT_WORD:
        out.append(f"台股大盤從「{LIGHT_WORD.get(prev.get('light'), '—')}」變成「{LIGHT_WORD[cur['light']]}」。")
    pt = ((prev.get("detail") or {}).get("etf_target"))
    ct = ((cur.get("detail") or {}).get("etf_target"))
    if pt and ct and pt != ct and ct in TW_RULE:
        out.append(f"台股 ETF 換檔規則轉為{TW_RULE[ct]}。")
    return out


def us_changes(last: dict) -> list[str]:
    d = last.get("detail") or {}
    if not d.get("changed"):
        return []
    return ["QQQ 200 日線規則轉為持有狀態。" if last.get("on") else "QQQ 200 日線規則轉為放現金狀態。"]


def notify(engine, key: str, lines: list[str], title: str, sender=None) -> dict | None:
    """有變動才推；同一個 key（例如 tw:2026-12-23）只推一次。沒有人訂閱就不推也不記。"""
    if not lines or not subs(engine):
        return None
    sent_keys = list(db.get_kv(engine, SENT_KEY, []) or [])
    if key in sent_keys:
        return None
    r = send(engine, title, "\n".join(lines), url="/", sender=sender)
    if r["sent"]:
        db.set_kv(engine, SENT_KEY, (sent_keys + [key])[-60:])
    return r


def tell(engine, told_key: str, state: dict, lines: list[str], key: str, title: str) -> dict | None:
    """lines＝state 和上次說過的比，有變的那幾句。說到了、沒變、或沒人訂閱，就把 state 記成說過；
    每支手機都沒送到才不記，下一次更新再說（有一支送到就算說過）。"""
    r = notify(engine, key, lines, title)
    if not lines or (r and r["sent"]) or not subs(engine):
        db.set_kv(engine, told_key, state)
    return r
