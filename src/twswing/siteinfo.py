"""網站上要顯示的判斷（第七輪審查），全部是純函式：不 import fastapi／sqlalchemy，web/api.py 只呼叫。

- 第 1 題（比例選好前出現進場訊號怎麼辦）：照 sim/policy.q1_mode；沒答＝先不新買 00631L。
- 資料暫停公告：config/site_notice.json；資料恢復（價格日期追上應有的那天）就自動不顯示。
- 0050／00631L 換檔提醒：第 1 題沒答時不發「0050 換成 00631L」，出場（00631L 換回 0050）照舊。
- 三套數字的來源：回測（修正前的算法）、回測對照組合（只供對照）、模擬帳戶（正式成績看前瞻檢查）。
"""

from __future__ import annotations

import json
from pathlib import Path

from twswing.sim.policy import q1_mode

ROOT = Path(__file__).resolve().parents[2]
ANSWERS_PATH = ROOT / "config" / "account_policy_answers.json"
NOTICE_PATH = ROOT / "config" / "site_notice.json"

# 第 1 題沒有代答（T-decisions v2 A3）；網站上的白話句照「網站上要怎麼對使用者說」那一節
Q1_UNANSWERED_TEXT = "這題管的是你的真錢，我們沒有替你答，等你回來。"
Q1_WAIT_TEXT = ("加權站上 200 日線上 2%，規則轉成拿 00631L。但「比例選好前，規則轉進場要不要先買 00631L」"
                "這一題管的是你的真錢，我們沒有替你答，等你回來；在那之前網站照預設先不新買 00631L，"
                "手上的 0050 照舊拿著。")


def load_json(path: Path | str | None) -> dict | None:
    """讀設定檔；沒有這個檔或讀不懂都當成沒有（網站照預設）。"""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return d if isinstance(d, dict) else None


def q1_choice(answers: dict | None) -> int | None:
    """答案檔裡第 1 題的答案（1 或 2）；沒答、不是本人答的（user_confirmed 不是 true）都算沒答。

    第 1 題管真錢，不能代答：答案檔裡就算寫了 Q1，沒有本人確認也不算。"""
    if not answers or answers.get("user_confirmed") is not True:
        return None
    v = answers.get("Q1")
    if isinstance(v, dict):
        v = v.get("choice")
    if isinstance(v, str):
        v = {"1": 1, "①": 1, "2": 2, "②": 2}.get(v.strip()[:1])
    return v if v in (1, 2) else None


def q1_state(answers: dict | None, data_paused: bool = False) -> dict:
    """/api/today 帶的第 1 題狀態：mode 是 temporary_C（照原本一半做法）或 wait（先不新買 00631L）。"""
    choice = q1_choice(answers)
    mode = q1_mode(choice, data_paused)
    return {"mode": mode, "answered": choice is not None,
            "text": Q1_UNANSWERED_TEXT if choice is None else "",
            "wait_text": Q1_WAIT_TEXT if mode == "wait" else ""}


def notice_state(notice: dict | None, data_date: str | None, expected: str | None) -> dict | None:
    """資料暫停公告：設定檔 active 是 true、而且資料還停在比應有的那天舊（或還沒有資料）才顯示。

    資料恢復每天更新、追上應有的那天，公告就自動不顯示，不用記得去關。"""
    if not notice or notice.get("active") is not True or not notice.get("text"):
        return None
    if data_date and expected and data_date >= expected:
        return None
    return {"text": str(notice["text"]), "data_paused": True, "since": notice.get("since")}


def etf_switch_message(sid: str, target: str | None, q1: str) -> str | None:
    """手上的 0050／00631L 照 ETF 換檔規則該不該換。q1＝第 1 題的 mode。

    00631L 出場（換回 0050 或現金）一律提醒；0050 換成 00631L 只在 q1 不是 wait 時提醒
    （第 1 題沒答、或資料暫停中，照預設先不新買 00631L）。"""
    if not target:
        return None
    if sid == "00631L" and target != "00631L":
        return f"加權跌破 200 日線下 2%：00631L 換成{' 0050' if target == '0050' else '現金'}"
    if sid == "0050" and target == "00631L" and q1 != "wait":
        return "加權站上 200 日線上 2%：0050 換成 00631L"
    return None


def backtest_engine(bt: dict | None) -> str:
    """回測結果是哪一版算法算的：結果檔有 engine_fixes 而且不是修正前那一版才算 fixed，其他都當 legacy。"""
    fx = (bt or {}).get("engine_fixes")
    if isinstance(fx, dict) and fx.get("name") and fx.get("name") != "legacy":
        return "fixed"
    return "legacy"


def number_sources(bt: dict | None) -> dict:
    """三套數字各自從哪裡來，網站每一處數字旁邊照這個標（審查 S6）。"""
    legacy = backtest_engine(bt) == "legacy"
    return {
        "backtest": {"engine": "legacy" if legacy else "fixed",
                     "text": ("回測數字是用修正前的算法算的，1 月重新驗證後更新。" if legacy
                              else "回測數字是用修正後的算法算的。")},
        "portfolios": {"text": "回測對照組合：每天照規則跑的對照，只供對照，不是實驗成績。"},
        "paper": {"text": "模擬實驗的正式成績看前瞻檢查（1 月起才有），這裡的帳戶只用來對帳。"},
    }
