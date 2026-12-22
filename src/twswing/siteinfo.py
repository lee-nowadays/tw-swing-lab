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
from twswing.sitenames import label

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
QQQ_FAMILY = ("QQQ", "QLD", "TQQQ")


def holding_alert_allowed(sid: str) -> bool:
    """登記的持倉能不能出「賣出」提醒：一律不出（協調者裁定 12/21，第二批擴大）。

    第一批只擋 0050／00631L；第二批起 QQQ／QLD／TQQQ、台股和美股個股（跌破 200 日線、停損、出場均線）也不出賣出提醒，
    全部改成「規則現在的狀態」資訊（holding_rule_item）。使用者登記的持股就是他的真錢。"""
    return False


def _pct(x: float) -> str:
    return f"{abs(x) * 100:.1f}%"


def us_rule_state(on: bool | None, dist: float | None, band: float = 0.01, changed: bool = False) -> dict:
    """「QQQ 200 日線規則現在的狀態」資訊：只寫規則在什麼狀態，不寫買、賣、股數（取代 us_daily 存的舊摘要）。"""
    if on is None:
        state, line = None, "規則目前的狀態讀不到。"
    else:
        state = "持有" if on else "放現金"
        where = "" if dist is None else f"（QQQ 在 200 日線{'上' if dist >= 0 else '下'} {_pct(dist)}）"
        near = "，在上下 1% 的緩衝內，規則先不換" if dist is not None and abs(dist) < band else ""
        when = "今天剛轉成" if changed else "目前是"
        line = f"規則{when}{state}狀態{where}{near}。"
    return {"title": "QQQ 200 日線規則現在的狀態", "state": state, "line": line, "note": RULE_NOT_ADVICE}


def stock_rule_lines(close: float, stop: float | None = None, stop_now: float | None = None,
                     ma_n: int | None = None, ma: float | None = None) -> list[str]:
    """個股（台股、美股）持股的規則狀態：停損價、出場均線各一句「規則目前是…」。只是狀態，不寫賣出。

    stop_now：除息後相當於多少（台股停損價跟著除息往下調）；沒給就等於 stop。"""
    out = []
    if stop is not None:
        now = stop if stop_now is None else stop_now
        adj = "" if abs(now - stop) < 0.005 else f"（除息後相當於 {now:,.2f}）"
        hit = close <= now
        out.append(f"你設的停損價 {stop:g}{adj}：規則目前是{'已碰到' if hit else '沒碰到'}"
                   f"（收盤 {close:g} {'在停損價之下' if hit else '還在停損價之上'}）。")
    if ma_n and ma is not None:
        below = close < ma
        out.append(f"{ma_n} 日線（{ma:,.2f}）：規則目前是{'收盤跌破這條線' if below else '收盤還在線上'}。")
    return out


def qqq_family_rule_line(sid: str, on: bool | None, dist: float | None) -> str:
    """QQQ／QLD／TQQQ 持股的規則狀態（看 QQQ 對 200 日線）；規則的做法只寫「拿／不拿」，不寫買賣。"""
    st = us_rule_state(on, dist)
    if st["state"] is None:
        return f"QQQ 200 日線{st['line']}"
    if sid == "QQQ":
        do = "規則的做法是拿 QQQ" if on else "規則的做法是不拿 QQQ、放現金"
        return f"QQQ 200 日線{st['line'][:-1]}，{do}。"
    why = "（QLD 波動度版是另一個模擬實驗）" if sid == "QLD" else "（TQQQ 波動度版已移除）" if sid == "TQQQ" else ""
    return f"QQQ 200 日線{st['line'][:-1]}。這條規則拿的是 QQQ，不是 {sid}{why}。"


def holding_rule_item(holding_id: int, sid: str, name: str, market: str, lines: list[str], close: float | None,
                      pnl: float | None) -> dict | None:
    """/api/today 的 holding_rules 一列：你登記的一檔持股，規則現在的狀態。沒有任何一條規則可看就回 None。
    沒有 action、沒有股數、沒有下單步驟。0050／00631L 不在這裡（看 etf_rule）。"""
    if not lines or str(sid).upper() in REAL_MONEY_ETFS:
        return None
    return {"holding_id": int(holding_id), "stock_id": sid, "name": name, "market": market, "kind": "rule_state",
            "lines": list(lines), "close": close, "pnl": pnl, "note": RULE_NOT_ADVICE}


# ---------- 美股區（第七輪審查 M5、第 13 項） ----------

# 研究中、1 月才跑的（還不是模擬實驗，沒有期限、沒有數字）
RESEARCH = {
    "u1": {"market": "us", "text": "研究中，1 月跑：幾種美股 ETF 之間照過去一段時間的漲跌換著拿。跑完、兩位審過，才決定要不要登記成模擬實驗。"},
    "s4": {"market": "tw", "text": "研究中，1 月跑：挑月營收成長一個月比一個月快的股票。跑完、兩位審過，才決定要不要登記成模擬實驗。"},
}
US_CONFIRM_TEXT = "待你確認有沒有照做"
QLD_NOTE = "目前只每天算規則的部位，沒有含成本的模擬帳戶；正式成績 1 月起用重放（照規則把每天重算一遍）算，看「前瞻檢查」。"


def research_rows(market: str) -> list[dict]:
    return [{"id": k, **label(k), "status": "research", "status_name": "研究中", "text": v["text"]}
            for k, v in RESEARCH.items() if v["market"] == market]


def us_strategy_status(sid: str, main: bool, removed_note: str | None, experiment: dict | None) -> dict:
    """美股回測表每一列的狀態（審查第 13 項）：
    - QQQ 200 日線（main）：狀態照登記是規則，但你有沒有照做還不知道（B6）→ 標「待你確認有沒有照做」，不寫「實際下單」。
    - QLD 波動度版：模擬實驗，但沒有網站模擬帳戶 → 寫清楚。
    - TQQQ 波動度版：已移除，只留對照。
    - *_bh：基準。"""
    if removed_note:
        return {"status": "removed", "removed_note": removed_note}
    if main:
        return {"status": "live", "confirm": US_CONFIRM_TEXT}
    if experiment is not None:
        return {"status": "paper", "experiment": experiment, "note": QLD_NOTE if sid == "qld_vol" else ""}
    if sid.endswith("_bh"):
        return {"status": "benchmark"}
    return {}


# ---------- 模擬帳戶的帳本切換日（第七輪審查 M10、第 15 項） ----------

def ledger_switch(history: list | None, started_on: str | None) -> dict:
    """模擬帳戶 config_history → 網站上的一句話。

    - 沒有換指紋的紀錄：帳戶是舊程式（漏算除權息）開的，修正版還沒換上。
    - 第一筆的 from 晚於開始日：那天起換成修正後的算法和成本，之前那段少算股利。
    - 第一筆的 from 就是開始日：整段都是修正後的算法。
    - 之後每多一筆：那天換了一次設定（策略、成本或算法）。
    - event＝purge_removed_pending 的那筆（paper_cleanup）：那天清掉幾張已移除型態的舊買單，不算換設定。"""
    hist = [h for h in (history or []) if isinstance(h, dict) and isinstance(h.get("from"), str)]
    fps = [h for h in hist if not h.get("event")]
    purges = [h for h in hist if h.get("event") == "purge_removed_pending"]
    if not started_on:
        return {"switch_on": None, "changes": [], "purged": [], "text": ""}
    purged = [{"on": h["from"], "n": len(h.get("dropped") or [])} for h in purges]
    tail = "".join(f"{_md(p['on'])} 清掉 {p['n']} 張已移除型態的舊買單（沒有成交）。" for p in purged)
    if not fps:
        return {"switch_on": None, "changes": [], "purged": purged,
                "text": "這個帳戶是舊程式開的：除權息那天沒有把股利算進來（少算股利）。修好的版本換上那天，這裡會標出日期。" + tail}
    first = fps[0]["from"]
    changes = [h["from"] for h in fps[1:]]
    if first > started_on:
        text = f"{_md(first)} 起換成修正後的算法和成本；{_md(started_on)} 到 {_md(first)} 前那段是舊程式算的，少算股利。"
    else:
        text = "從開始那天起就是修正後的算法和成本。"
    if changes:
        text += f"之後在 {'、'.join(_md(d) for d in changes)} 換過設定（策略、成本或算法），數字從那天起照新的算。"
    return {"switch_on": first if first > started_on else None, "changes": changes, "purged": purged, "text": text + tail}


def _md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}"


def etf_rule_state(target: str | None, data_date: str | None) -> dict:
    """「ETF 換檔規則現在的狀態」資訊卡：只寫規則在什麼狀態、規則的做法是拿哪一檔、資料日期，
    加「這是規則的狀態，不是對你真錢的建議」。不寫買、賣、換、股數、比例。"""
    if target == "00631L":
        state, line = "積極", "規則目前是積極狀態（規則的做法是拿 00631L）。"
    elif target == "0050":
        state, line = "保守", "規則目前是保守狀態（規則的做法是拿 0050）。"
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
