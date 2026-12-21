"""第七輪網站：第 1 題預設、資料暫停公告、換檔提醒、三套數字來源、顯示名稱、長期／量化、個股圖箭頭。

全部是純函式（twswing.siteinfo、twswing.status），不用 fastapi／sqlalchemy。
"""

import json

from twswing import siteinfo
from twswing.analysis.patterns import PATTERNS
from twswing.sim.paper import plans
from twswing.sim.portfolios import portfolio_defs
from twswing.status import (
    BUCKET, DISPLAY_NAMES, EXPERIMENTS, REMOVED_PATTERNS, chart_signals, display_name, label,
)


# ---------- 第 1 題：沒答＝先不新買 00631L ----------

def test_q1_unanswered_is_wait():
    for answers in (None, {}, {"Q2": "①、0.50", "user_confirmed": False}):
        st = siteinfo.q1_state(answers)
        assert st["mode"] == "wait" and st["answered"] is False
        assert st["text"] == "這題管的是你的真錢，我們沒有替你答，等你回來。"
        assert "先不新買 00631L" in st["wait_text"]


def test_q1_proxy_answer_does_not_count():
    """第 1 題管真錢、不能代答：答案檔寫了 Q1 但沒有本人確認，照沒答。"""
    assert siteinfo.q1_choice({"Q1": 1, "user_confirmed": False}) is None
    assert siteinfo.q1_choice({"Q1": 1}) is None
    assert siteinfo.q1_state({"Q1": 1, "user_confirmed": False})["mode"] == "wait"


def test_q1_user_answer_formats():
    assert siteinfo.q1_choice({"Q1": 1, "user_confirmed": True}) == 1
    assert siteinfo.q1_choice({"Q1": "①", "user_confirmed": True}) == 1
    assert siteinfo.q1_choice({"Q1": "②（先不買）", "user_confirmed": True}) == 2
    assert siteinfo.q1_choice({"Q1": {"choice": 2}, "user_confirmed": True}) == 2
    assert siteinfo.q1_choice({"Q1": 3, "user_confirmed": True}) is None


def test_q1_choice_1_follows_policy_and_pause():
    ans = {"Q1": 1, "user_confirmed": True}
    st = siteinfo.q1_state(ans)
    assert st["mode"] == "temporary_C" and st["answered"] and st["wait_text"] == "" and st["text"] == ""
    # 資料暫停期間 ① 也照 ②
    assert siteinfo.q1_state(ans, data_paused=True)["mode"] == "wait"
    assert siteinfo.q1_state({"Q1": 2, "user_confirmed": True})["mode"] == "wait"


def test_repo_has_no_q1_answer_file_or_it_has_no_user_q1():
    """成品分支：第 1 題沒有代答。答案檔不存在，或存在也沒有本人確認的 Q1。"""
    answers = siteinfo.load_json(siteinfo.ANSWERS_PATH)
    assert siteinfo.q1_choice(answers) is None


# ---------- 0050／00631L 換檔提醒 ----------

def test_no_0050_to_00631L_alert_while_waiting():
    assert siteinfo.etf_switch_message("0050", "00631L", "wait") is None
    assert "0050 換成 00631L" in siteinfo.etf_switch_message("0050", "00631L", "temporary_C")


def test_00631L_exit_alert_always():
    for q1 in ("wait", "temporary_C"):
        assert "00631L 換成 0050" in siteinfo.etf_switch_message("00631L", "0050", q1)
        assert "換成現金" in siteinfo.etf_switch_message("00631L", "cash", q1)
    assert siteinfo.etf_switch_message("00631L", "00631L", "wait") is None
    assert siteinfo.etf_switch_message("0050", "0050", "temporary_C") is None
    assert siteinfo.etf_switch_message("0050", None, "temporary_C") is None


# ---------- 資料暫停公告 ----------

def test_notice_shown_only_while_data_is_behind():
    n = {"active": True, "text": "暫停到 1 月", "since": "2026-12-19"}
    assert siteinfo.notice_state(n, "2026-12-18", "2026-12-21") == {"text": "暫停到 1 月", "data_paused": True,
                                                                    "since": "2026-12-19"}
    assert siteinfo.notice_state(n, None, "2026-12-21")["data_paused"] is True
    # 資料追上了：自動不顯示
    assert siteinfo.notice_state(n, "2026-12-21", "2026-12-21") is None
    assert siteinfo.notice_state({**n, "active": False}, "2026-12-18", "2026-12-21") is None
    assert siteinfo.notice_state({"active": True}, "2026-12-18", "2026-12-21") is None
    assert siteinfo.notice_state(None, "2026-12-18", "2026-12-21") is None


def test_repo_notice_file():
    n = siteinfo.load_json(siteinfo.NOTICE_PATH)
    st = siteinfo.notice_state(n, "2026-12-18", "2026-12-21")
    assert st and "1 月" in st["text"] and "00631L" in st["text"]
    assert "晚上 8 點" not in st["text"]


def test_load_json_bad_file(tmp_path):
    assert siteinfo.load_json(tmp_path / "nope.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert siteinfo.load_json(bad) is None
    arr = tmp_path / "arr.json"
    arr.write_text(json.dumps([1]), encoding="utf-8")
    assert siteinfo.load_json(arr) is None


# ---------- 三套數字的來源 ----------

def test_number_sources_legacy_by_default():
    for bt in (None, {}, json.loads((siteinfo.ROOT / "results" / "backtest.json").read_text(encoding="utf-8"))):
        src = siteinfo.number_sources(bt)
        assert src["backtest"]["engine"] == "legacy" and "修正前的算法" in src["backtest"]["text"]
        assert "只供對照" in src["portfolios"]["text"] and "不是實驗成績" in src["portfolios"]["text"]
        assert "前瞻檢查" in src["paper"]["text"]
    assert siteinfo.backtest_engine({"engine_fixes": {"name": "legacy"}}) == "legacy"
    assert siteinfo.number_sources({"engine_fixes": {"name": "r5"}})["backtest"]["engine"] == "fixed"


# ---------- 顯示名稱、長期／量化 ----------

def test_every_site_id_has_one_display_name():
    ids = {d.id for d in portfolio_defs()} | set(plans()) | set(BUCKET) | set(EXPERIMENTS) | {"seventy"}
    assert ids <= set(DISPLAY_NAMES), ids - set(DISPLAY_NAMES)
    # 同一個東西只有一個名字：核心加衛星（組合）和「七成跟規則＋個股」（模擬帳戶）同名
    assert display_name("core_satellite") == display_name("stocks")
    assert display_name("hold_0050") == display_name("hold0050") == "一直拿 0050"
    assert display_name("etf") == "ETF 換檔規則"
    # 舊名字不再出現
    old = ("ETF 新買點", "0050 一直抱", "使用中", "七成跟規則＋個股")
    assert not [n for n in DISPLAY_NAMES.values() if any(o in n for o in old)]
    # 移除的型態名字和程式裡的一樣
    for k in REMOVED_PATTERNS:
        assert display_name(k) == PATTERNS[k][1]


def test_display_name_fallback():
    assert display_name("not_listed", "原本的名字") == "原本的名字"
    assert display_name("not_listed") == "not_listed"
    assert display_name("etf", "ETF 新買點") == "ETF 換檔規則"


def test_label_has_bucket():
    assert label("etf") == {"name": "ETF 換檔規則", "bucket": "quant", "bucket_name": "量化"}
    assert label("hold_0050")["bucket_name"] == "長期"
    assert label("hold0050")["bucket"] == "long" and label("stocks")["bucket"] == "quant"
    assert label("half")["bucket"] is None  # 一半一半兩邊都有，不畫單一標籤
    assert label("x", "某個東西") == {"name": "某個東西", "bucket": None, "bucket_name": None}


# ---------- 個股圖只畫還在算的型態 ----------

def test_chart_signals_only_live_and_paper():
    rows = [
        {"date": "2026-12-01", "pattern": "breakout", "kind": "stock", "reason": "突破"},
        {"date": "2026-12-02", "pattern": "pullback", "kind": "stock", "reason": "拉回"},
        {"date": "2026-12-03", "pattern": "etf", "kind": "etf", "reason": "ETF"},
        {"date": "2026-12-04", "pattern": "上升趨勢拉回：說明文字", "kind": "stock", "reason": "舊資料"},
        {"date": "2026-12-05", "pattern": None, "kind": "stock", "reason": "沒有型態"},
        {"date": "2026-12-06", "pattern": "live_one", "kind": "stock", "reason": "實際下單"},
    ]
    # 就算狀態表把移除的寫成 live，移除清單裡的也不畫
    st = {"breakout": "paper", "pullback": "live", "live_one": "live", "gone": "removed"}
    out = chart_signals(rows, st)
    assert [(r["date"], r["status"]) for r in out] == [
        ("2026-12-01", "paper"), ("2026-12-03", "live"), ("2026-12-06", "live")]
    assert rows[0].get("status") is None  # 不改到傳進來的列
    assert chart_signals([], st) == []
    assert chart_signals(rows[:2], {}) == []
