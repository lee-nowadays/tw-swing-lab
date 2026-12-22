"""模擬帳戶「清掉已移除型態的舊單」（第七輪審查 S4、第 5 項），只有純函式：不連資料庫、不執行。

背景：正式資料庫的「七成跟規則＋個股」帳戶（＝核心加衛星實驗）12/18 收盤排好的單裡，有第三輪已移除的型態
（上升趨勢拉回 pullback 的 7765、6245）。新程式上線第一天，引擎會照 state.pending 成交，實驗帳本就混進已移除的策略。

兩條路由使用者選（docs/r7/paper-reset-choice.md）：
(a) 開第 2 輪：PUT /api/paper 改本金（網站上「用這個本金重新開始」），所有帳戶從下一次每天更新重來；
(b) 清掉舊單：補跑前把 pending 裡「型態已移除的買單」拿掉，記一筆 config_history。這個模組就是 (b) 的計算。

規則：
- 只刪買單，而且只刪 tag（下單的型態）在移除清單裡的。
- 賣單一律留著：手上已經有的持股照當時的出場規則賣（status.REMOVED_PATTERN_PARAMS 的用意）。
- 沒有 tag 的買單（ETF 換檔、年度再平衡）和還在跑的型態（新高突破）都留著。
- sim/paper.py 是 r6 登記鎖定的檔（r_lock），不改它；這裡另外放。
"""

from __future__ import annotations

import copy
from typing import Mapping

from twswing.sitenames import display_name
from twswing.status import REMOVED_PATTERNS

PURGE_EVENT = "purge_removed_pending"


def removed_buys(pending: list[dict] | None, removed: Mapping[str, str] = REMOVED_PATTERNS
                 ) -> tuple[list[dict], list[dict]]:
    """排好的單（State.to_dict()["pending"] 的格式，按原本順序）→（留下的單、要刪的單）。

    要刪的每一筆是 {"order": 原本那張單, "reason": 白話理由}。留下的單順序不變、內容不變。"""
    keep, drop = [], []
    for o in pending or []:
        tag = (o or {}).get("tag") or ""
        if (o or {}).get("side") == "buy" and tag in removed:
            drop.append({"order": dict(o), "reason": f"{display_name(tag)}在第三輪已經移除（{removed[tag]}）；"
                                                     f"這張 {o.get('sid')} 買單是移除前排的，清掉不買"})
        else:
            keep.append(o)
    return keep, drop


def purge_account_state(state: dict, day: str, removed: Mapping[str, str] = REMOVED_PATTERNS) -> dict:
    """一個模擬帳戶的 state（web/paper 存在 portfolios.state 的樣子：{"sleeves": [State dict, ...], ...}）
    → {"state": 清過的新 state, "dropped": [...], "history_entry": 記進 config_history 的那筆或 None}。

    不改傳進來的 state。沒有要刪的單就原樣回傳、history_entry 是 None（不記空的一筆）。
    history_entry 的 hash 照帳戶現在的 config_hash：下一次每天更新比指紋時不會因為這筆多記一次「換設定」。"""
    new = copy.deepcopy(state or {})
    dropped = []
    for i, sl in enumerate(new.get("sleeves") or []):
        keep, drop = removed_buys(sl.get("pending"), removed)
        if drop:
            sl["pending"] = keep
            for x in drop:
                o = x["order"]
                dropped.append({"sleeve": i, "stock_id": o.get("sid"), "tag": o.get("tag"),
                                "signal_date": o.get("signal_date") or None, "reason": x["reason"]})
    if not dropped:
        return {"state": new, "dropped": [], "history_entry": None}
    entry = {"from": day, "hash": new.get("config_hash"), "event": PURGE_EVENT,
             "dropped": [{k: d[k] for k in ("stock_id", "tag", "signal_date")} for d in dropped]}
    new["config_history"] = list(new.get("config_history") or []) + [entry]
    return {"state": new, "dropped": dropped, "history_entry": entry}
