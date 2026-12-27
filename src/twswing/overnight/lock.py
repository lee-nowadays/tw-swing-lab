"""規則鎖：登記檔、模型、算法那幾支程式的檢查碼寫在 config/overnight_lock.json，每次執行都核對。

第一筆之後真的非改不可（例如算錯）：改完在 amendments 加一筆 {"on": 日期, "why": 原因, "from": 改之前整組的檢查碼}，
再把 files 換成新的。沒有寫原因就改，每日程式會停下來不記。"""

from __future__ import annotations

import hashlib
import json

from twswing.overnight.model import CONFIG

LOCK_PATH = CONFIG / "overnight_lock.json"
FILES = ("config/overnight_registration.json", "config/overnight_model.npz", "src/twswing/overnight/features.py",
         "src/twswing/overnight/model.py", "src/twswing/overnight/book.py", "src/twswing/overnight/rules.py")


def actual(files=FILES) -> dict[str, str]:
    return {f: hashlib.sha256((CONFIG.parent / f).read_bytes()).hexdigest() for f in files}


def digest(files: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def current(path=LOCK_PATH, files=FILES) -> tuple[str, list[dict]]:
    """現在這組規則的檢查碼、改過的紀錄。檔案和鎖不一樣就丟錯。"""
    lock = json.loads(path.read_text(encoding="utf-8"))
    if lock["files"] != actual(files):
        raise RuntimeError("隔日沖的規則檔和鎖住的檢查碼不一樣")
    return digest(lock["files"]), lock["amendments"]


def allowed(before: str, now: str, amendments: list[dict]) -> bool:
    """這次的規則和上次執行的一樣，或有寫下為什麼從上次那組改過來。"""
    return before == now or any(a.get("from") == before and a.get("why") for a in amendments)
