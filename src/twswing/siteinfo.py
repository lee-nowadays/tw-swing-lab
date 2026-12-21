"""網站上要顯示的判斷（第七輪審查），全部是純函式：不 import fastapi／sqlalchemy，web/api.py 只呼叫。

- 協調者裁定（12/21）：網站不對使用者的真錢做任何買賣或比例建議。登記的 0050／00631L 不出任何買賣提醒，
  只顯示「ETF 換檔規則現在的狀態」（etf_rule_state）。
- 第 1 題（比例選好前出現進場訊號怎麼辦）：照 sim/policy.q1_mode；沒答＝wait。只有本人答的才算（Q1.by_user）。
- 資料暫停公告：config/site_notice.json；資料恢復（價格日期追上應有的那天）就自動不顯示。
  公告和第 1 題要一起算（site_state）：公告顯示中＝資料暫停，① 也照 ②。
- 代定事項的網站文字（T-decisions-v3 定稿）：config/site_notice.json 的 decisions（site_texts）。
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
# 規則狀態卡的固定附註（協調者裁定 12/21）
RULE_NOT_ADVICE = "這是規則的狀態，不是對你真錢的建議。"


def load_json(path: Path | str | None) -> dict | None:
    """讀設定檔；沒有這個檔或讀不懂都當成沒有（網站照預設）。"""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return d if isinstance(d, dict) else None


def q1_choice(answers: dict | None) -> int | None:
    """答案檔裡第 1 題的答案（1 或 2）；沒答、不是本人答的都算沒答。

    第 1 題管真錢，不能代答：要 Q1 自己寫 {"choice": 1 或 2, "by_user": true} 才算。
    整檔的 user_confirmed 不算數（答案檔裡有代定的 Q2／Q3，本人答 Q1 時不能把它們一起標成本人確認）。
    choice 只認整數 1、2 或「1」「①」「2」「②」開頭的字；True、1.0 都不算。"""
    q = (answers or {}).get("Q1")
    if not isinstance(q, dict) or q.get("by_user") is not True:
        return None
    v = q.get("choice")
    if isinstance(v, str):
        v = {"1": 1, "①": 1, "2": 2, "②": 2}.get(v.strip()[:1])
    return v if type(v) is int and v in (1, 2) else None


def q1_state(answers: dict | None, data_paused: bool = False) -> dict:
    """/api/today 帶的第 1 題狀態：mode 是 temporary_C 或 wait（sim/policy.q1_mode）。

    mode 只給模擬和研究用；網站對真錢一律不出買賣卡（不管 mode）。"""
    choice = q1_choice(answers)
    mode = q1_mode(choice, data_paused)
    return {"mode": mode, "answered": choice is not None,
            "text": Q1_UNANSWERED_TEXT if choice is None else ""}


def site_state(notice_cfg: dict | None, answers: dict | None, data_date: str | None,
               expected: str | None) -> tuple[dict | None, dict]:
    """公告和第 1 題一起算：公告顯示中＝資料暫停，第 1 題就算本人答了 ①，也照 ②（policy.q1_mode）。
    web/api.py 只讀兩個設定檔再呼叫這裡，不自己組（審查 P8：以前 api 那層少傳 data_paused 沒有測試抓得到）。"""
    notice = notice_state(notice_cfg, data_date, expected)
    return notice, q1_state(answers, data_paused=notice is not None)


def notice_state(notice: dict | None, data_date: str | None, expected: str | None) -> dict | None:
    """資料暫停公告：設定檔 active 是 true、而且資料還停在比應有的那天舊（或還沒有資料）才顯示。

    資料恢復每天更新、追上應有的那天，公告就自動不顯示，不用記得去關。"""
    if not notice or notice.get("active") is not True or not notice.get("text"):
        return None
    if data_date and expected and data_date >= expected:
        return None
    return {"text": str(notice["text"]), "data_paused": True, "since": notice.get("since")}


REAL_MONEY_ETFS = ("0050", "00631L")


def holding_alert_allowed(sid: str) -> bool:
    """登記的持倉能不能出「賣出」提醒：0050／00631L 一律不出（協調者裁定：不對真錢做買賣建議，
    含規則轉出場）。規則的狀態改由 etf_rule_state 顯示成資訊。"""
    return str(sid).upper() not in REAL_MONEY_ETFS


def etf_rule_state(target: str | None, data_date: str | None) -> dict:
    """「ETF 換檔規則現在的狀態」資訊卡：只寫規則在什麼狀態、規則的做法是拿哪一檔、資料日期，
    加「這是規則的狀態，不是對你真錢的建議」。不寫買、賣、換、股數、比例。"""
    if target == "00631L":
        state, line = "進場", "規則目前是進場狀態（規則的做法是拿 00631L）。"
    elif target == "0050":
        state, line = "出場", "規則目前是出場狀態（規則的做法是拿 0050）。"
    else:
        state, line = None, "規則目前的狀態讀不到。"
    return {"title": "ETF 換檔規則現在的狀態", "state": state, "line": line, "date": data_date,
            "note": RULE_NOT_ADVICE}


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


# 代定事項（T-decisions-v3 定稿，網站文字放 config/site_notice.json 的 decisions）。
# 每一項的位置和標籤照 v3 E 表；JSON 裡沒有標籤，標籤在這裡（E 表的「標籤」欄）。
DECISION_ORDER = ("a1", "a2", "a3", "b1", "b2", "b3", "b4", "b5", "b6", "c", "alert", "money")
DECISION_TITLES = {
    "a1": "量化停損線", "a2": "停了錢放哪", "a3": "第 1 題（比例選好前要不要先買 00631L）",
    "b1": "兩個新策略實驗延長", "b2": "GitHub 書籤", "b3": "股息修正版", "b4": "1 月下載歷史價格",
    "b5": "不讀網站資料庫", "b6": "QQQ 有沒有照做", "c": "先顯示方案 B", "alert": "警戒線 25%", "money": "你的真錢",
}
DECISION_LABELS = {
    "a1": "兩位代定，你回來可以改（你答了之後 10 個交易日內還能再改一次，之後每年 1 月改）",
    "a2": "兩位代定，你回來可以改（改成「轉去長期」要先修一個小程式問題）",
    "a3": "沒有代定",
    "b1": "兩位代定；登記後期限不能改，但你隨時可以說「不考慮這兩個」",
    "b2": "兩位代定，你回來可以改（想刪書籤說一聲）",
    "b3": "兩位代定，你回來可以改",
    "b4": "兩位代定，你回來可以改（不下載的話，6 月的判定會寫「無法判定」）",
    "b5": "兩位代定，你回來可以改",
    "b6": "待你確認（先照較嚴的方式算是兩位代定，你回答後就照你的答案改）",
    "c": "兩位代定，你回來可以改",
    "alert": "兩位代定，跟著停損線走，你改停損線它就跟著改",
    "money": "不是代定，是你說的",
}
# 頁首短句（協調者 12/21）：每一頁頁首都放
HEADER_SHORT = "兩個 AI 審查角色代定，你回來可以改；這些都不是買賣建議。"


def site_texts(cfg: dict | None) -> dict | None:
    """config/site_notice.json 的 decisions → API 帶給前端的樣子。沒有這一段就回 None（前端用內建的頁首短句和真錢句）。

    文字照檔案原樣，不在這裡改字；少了哪一項就不列那一項。"""
    dec = (cfg or {}).get("decisions")
    if not isinstance(dec, dict):
        return None
    items = [{"key": k, "title": DECISION_TITLES[k], "text": str(dec[k]), "label": DECISION_LABELS[k]}
             for k in DECISION_ORDER if isinstance(dec.get(k), str) and dec[k].strip()]
    return {"short": HEADER_SHORT, "header": str(dec.get("header") or ""), "items": items,
            "money": str(dec.get("money") or "")}
