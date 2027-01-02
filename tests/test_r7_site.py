"""第七輪網站：第 1 題預設、資料暫停公告、0050／00631L 不出買賣提醒（只有規則狀態）、代定文字、
三套數字來源、顯示名稱、長期／量化、個股圖箭頭。

全部是純函式（twswing.siteinfo、twswing.sitenames），不用 fastapi／sqlalchemy。
"""

import json
import re

from twswing import siteinfo
from twswing.analysis.patterns import PATTERNS
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES
from twswing.sim.paper import plans
from twswing.sim.portfolios import portfolio_defs
from twswing.sitenames import DISPLAY_NAMES, chart_signals, display_name, label
from twswing.status import BUCKET, EXPERIMENTS, REMOVED_PATTERNS


# ---------- 第 1 題：只有本人答的才算 ----------

ME1 = {"Q1": {"choice": 1, "by_user": True}}


def test_q1_unanswered_is_wait():
    for answers in (None, {}, {"Q2": "①、0.50", "user_confirmed": False}):
        st = siteinfo.q1_state(answers)
        assert st["mode"] == "wait" and st["answered"] is False
        assert st["text"] == "這題管的是你的真錢，我們沒有替你答，等你回來。"
        assert "wait_text" not in st  # 不再寫「先不新買 00631L」這種對真錢的買賣說法


def test_q1_proxy_answer_does_not_count():
    """第 1 題管真錢、不能代答：Q1 自己沒有 by_user＝true 就照沒答。"""
    assert siteinfo.q1_choice({"Q1": 1, "user_confirmed": False}) is None
    assert siteinfo.q1_choice({"Q1": 1}) is None
    assert siteinfo.q1_choice({"Q1": {"choice": 1, "by_user": False}}) is None
    assert siteinfo.q1_choice({"Q1": {"choice": 1}}) is None
    assert siteinfo.q1_state({"Q1": {"choice": 1}})["mode"] == "wait"


def test_q1_whole_file_flag_does_not_confirm_q1():
    """審查輕-4：整檔 user_confirmed 是 true（例如本人確認了 Q2）也不能把 Q1 算成本人答的。"""
    assert siteinfo.q1_choice({"Q1": 1, "user_confirmed": True}) is None
    assert siteinfo.q1_choice({"Q1": {"choice": 1}, "Q2": {"choice": "①"}, "user_confirmed": True}) is None


def test_q1_user_answer_formats():
    assert siteinfo.q1_choice(ME1) == 1
    assert siteinfo.q1_choice({"Q1": {"choice": "①", "by_user": True}}) == 1
    assert siteinfo.q1_choice({"Q1": {"choice": "②（先不買）", "by_user": True}}) == 2
    assert siteinfo.q1_choice({"Q1": {"choice": 2, "by_user": True}}) == 2
    assert siteinfo.q1_choice({"Q1": {"choice": 3, "by_user": True}}) is None


def test_q1_bool_and_float_are_not_answers():
    """審查輕-3：True、1.0 不算 1。"""
    for v in (True, 1.0, 2.0, False):
        assert siteinfo.q1_choice({"Q1": {"choice": v, "by_user": True}}) is None, v


def test_q1_choice_1_follows_policy_and_pause():
    st = siteinfo.q1_state(ME1)
    assert st["mode"] == "temporary_C" and st["answered"] and st["text"] == ""
    # 資料暫停期間 ① 也照 ②
    assert siteinfo.q1_state(ME1, data_paused=True)["mode"] == "wait"
    assert siteinfo.q1_state({"Q1": {"choice": 2, "by_user": True}})["mode"] == "wait"


def test_repo_has_no_q1_answer_file_or_it_has_no_user_q1():
    """成品分支：第 1 題沒有代答。答案檔不存在，或存在也沒有本人答的 Q1。"""
    answers = siteinfo.load_json(siteinfo.ANSWERS_PATH)
    assert siteinfo.q1_choice(answers) is None


# ---------- 公告和第 1 題一起算（審查 P8：以前在 api 那層組，少傳 data_paused 沒有測試抓得到） ----------

def test_site_state_pause_forces_wait_even_if_user_answered_1():
    n = {"active": True, "text": "暫停到 1 月"}
    notice, q1 = siteinfo.site_state(n, ME1, "2026-12-18", "2026-12-21")
    assert notice["data_paused"] is True and q1["mode"] == "wait" and q1["answered"] is True
    # 資料追上了：公告不顯示，本人答的 ① 才照 ①
    notice, q1 = siteinfo.site_state(n, ME1, "2026-12-21", "2026-12-21")
    assert notice is None and q1["mode"] == "temporary_C"
    # 公告關掉：一樣照 ①
    assert siteinfo.site_state({**n, "active": False}, ME1, "2026-12-18", "2026-12-21")[1]["mode"] == "temporary_C"
    # 沒答：不管有沒有公告都是 wait
    for nn in (n, None):
        assert siteinfo.site_state(nn, None, "2026-12-18", "2026-12-21")[1]["mode"] == "wait"


def test_api_site_state_only_reads_files_and_calls_siteinfo():
    """api.site_state 本機 import 不了（要 fastapi），核對它的原始碼：只讀兩個設定檔、交給 siteinfo.site_state。"""
    src = (siteinfo.ROOT / "src" / "twswing" / "web" / "api.py").read_text(encoding="utf-8")
    body = src[src.index("def site_state("):src.index("def site_texts(")]
    assert "siteinfo.site_state(" in body
    assert "notice_state" not in body and "q1_state" not in body  # 不在 api 那層自己組


# ---------- 0050／00631L：不出任何買賣提醒，只有規則的狀態（協調者裁定 12/21） ----------

def test_no_holding_alert_for_anything():
    """第一批只擋 0050／00631L；第二批（協調者裁定擴大）：QQQ／QLD／TQQQ、台股和美股個股也都不出賣出提醒。"""
    for sid in ("0050", "00631L", "00631l", "2330", "QQQ", "QLD", "TQQQ", "AAPL", "006208"):
        assert siteinfo.holding_alert_allowed(sid) is False


def test_api_has_no_sell_alerts_at_all():
    """api.holding_alerts 一律回空清單；整個 api.py 沒有任何「賣出」提醒、沒有 etf_switch_message。"""
    src = (siteinfo.ROOT / "src" / "twswing" / "web" / "api.py").read_text(encoding="utf-8")
    body = src[src.index("def holding_alerts("):src.index("def holding_rules(")]
    assert re.search(r'"""\n    return \[\]\n', body)
    assert '"action": "賣出"' not in src and "tw_holding_alerts" not in src and "us_holding_alerts" not in src
    assert "etf_switch_message" not in src and not hasattr(siteinfo, "etf_switch_message")
    # 持股的規則狀態都經過 siteinfo（0050／00631L 不在裡面）
    assert src.count("siteinfo.holding_rule_item(") == 2
    assert "siteinfo.REAL_MONEY_ETFS" in src[src.index("def tw_holding_rules("):src.index("def trail_days(")]


def test_etf_rule_state_is_information_only():
    for target, state, pick in (("00631L", "積極", "00631L"), ("0050", "保守", "0050")):
        r = siteinfo.etf_rule_state(target, "2026-12-18")
        assert r["title"] == "ETF 轉換策略目前狀態" and r["state"] == state and r["date"] == "2026-12-18"
        assert r["line"] == f"策略目前是{state}狀態（持有 {pick}）。"
        assert r["note"] == "這是策略狀態，不是投資建議。"
        text = r["line"] + r["note"]
        for bad in ("買", "賣", "換成", "股數", "比例", "建議改"):
            assert bad not in text.replace("建議。", ""), bad
    assert siteinfo.etf_rule_state(None, None)["state"] is None


def test_daily_summary_text_has_no_etf_orders():
    """每天存進資料庫的大盤摘要（web/daily.summary_text，本機 import 不了）：不寫「手上的…換成」「ETF 可以買」。"""
    src = (siteinfo.ROOT / "src" / "twswing" / "web" / "daily.py").read_text(encoding="utf-8")
    body = src[src.index("def summary_text("):]
    body = body[:body.index("\ndef ", 10)]
    assert "換成" not in body and "ETF 可以買" not in body and "手上的" not in body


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
    # 12/22 使用者：不要這條公告（repo 公開後自動更新不受額度限制），active 關掉；打開時文字規則照舊
    assert n["active"] is False and siteinfo.notice_state(n, "2026-12-18", "2026-12-21") is None
    st = siteinfo.notice_state({**n, "active": True}, "2026-12-18", "2026-12-21")
    assert st and "1 月" in st["text"]
    assert "晚上 8 點" not in st["text"]
    # 審查輕-2：第 1 題那句不寫死在公告裡（答了之後公告還在會錯），由 q1_state 組
    assert "那一題" not in st["text"] and "00631L" not in st["text"]


# ---------- 代定事項的網站文字（T-decisions-v3 定稿） ----------

V3 = siteinfo.ROOT.parent / "review" / "r7" / "T-decisions-v3.md"
# T-decisions-v3 檔末 JSON（定稿）的 sha256（json.dumps(ensure_ascii=False, sort_keys=True)）：審查資料夾不在時也釘住文字
V3_DECISIONS_SHA256 = "70220be75b422965b5452cc7024308e7568d13b181dda79fccef5fbb659bc3f0"  # 12/23：money 句拿掉你的配置（公開 repo 不寫）；12/26：使用者要風險線照策略訂好，money 句跟著改，其他字不變；1/2 用詞：只有「風險線」改叫「風險檢查」；1/2 第二輪用詞：b1、b5、money 三句換成書面寫法，意思不變；1/2 第三輪用詞：b1、b5 改白話（b1 的「新高突破」改「突破新高」），意思不變


def test_site_texts_match_v3_final_json_word_for_word():
    cfg = siteinfo.load_json(siteinfo.NOTICE_PATH)
    dec = cfg["decisions"]
    if V3.exists():  # 審查資料夾在本機才有；CI 只核對下面的結構
        md = V3.read_text(encoding="utf-8")
        final = json.loads(md[md.rindex("```json") + 7:md.rindex("```")])
        final["money"] = dec["money"]  # 12/23 money 句拿掉你的配置
        assert dec == final
    import hashlib
    assert hashlib.sha256(json.dumps(dec, ensure_ascii=False, sort_keys=True).encode()).hexdigest() == V3_DECISIONS_SHA256
    t = siteinfo.site_texts(cfg)
    assert [x["key"] for x in t["items"]] == list(siteinfo.DECISION_ORDER)
    assert all(x["text"] == dec[x["key"]] for x in t["items"])
    assert t["short"] == "兩個 AI 審查角色代定，你回來可以改；這些都不是買賣建議。"
    assert t["header"] == dec["header"] and "這些都不是買賣建議" in t["header"]
    assert t["money"] == dec["money"] and "00631L" not in t["money"]
    assert "不提供買賣建議" in t["money"] and "依你的現況設定，僅供參考，不保證結果" in t["money"]
    labels = {x["key"]: x["label"] for x in t["items"]}
    assert labels["a3"] == "沒有代定" and labels["money"] == "不是代定，是你說的"
    assert "待你確認" not in labels["b6"]  # 問了沒地方回答，只寫是代定的
    assert all(labels[k].startswith("兩位代定") for k in ("a1", "a2", "b2", "b3", "b4", "c", "alert"))
    assert all(labels[k].startswith("由 AI 審查代為決定") for k in ("b1", "b5"))  # 只有這兩句還顯示在頁面上，1/2 改了用詞


def test_site_texts_missing_or_partial():
    assert siteinfo.site_texts(None) is None
    assert siteinfo.site_texts({"decisions": "壞掉"}) is None
    t = siteinfo.site_texts({"decisions": {"a3": "只有這句", "b1": " "}})
    assert [x["key"] for x in t["items"]] == ["a3"] and t["money"] == "" and t["short"]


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
        assert src["backtest"]["engine"] == "legacy" and "修正前的計算方式" in src["backtest"]["text"]
        assert "只供對照" in src["portfolios"]["text"] and "不是模擬實驗的績效" in src["portfolios"]["text"]
        assert "以「模擬實驗」頁為準" in src["paper"]["text"]
    assert siteinfo.backtest_engine({"engine_fixes": LEGACY_FIXES.to_dict()}) == "legacy"
    assert siteinfo.number_sources({"engine_fixes": R5_FIXES.to_dict()})["backtest"]["engine"] == "fixed"


# ---------- 顯示名稱、長期／量化 ----------

def test_every_site_id_has_one_display_name():
    ids = {d.id for d in portfolio_defs()} | set(plans()) | set(BUCKET) | set(EXPERIMENTS) | {"seventy"}
    assert ids <= set(DISPLAY_NAMES), ids - set(DISPLAY_NAMES)
    # 同一個東西只有一個名字：核心衛星（組合）和「七成跟規則＋個股」（模擬帳戶）同名
    assert display_name("core_satellite") == display_name("stocks")
    assert display_name("hold_0050") == display_name("hold0050") == "長期持有 0050"
    assert display_name("etf") == "ETF 轉換策略"
    # 舊名字不再出現
    old = ("ETF 新買點", "0050 一直抱", "使用中", "七成跟規則＋個股",
           "切換規則", "換檔規則", "一直抱", "七成照", "一半照", "全部照")
    assert not [n for n in DISPLAY_NAMES.values() if any(o in n for o in old)]
    # 移除的型態名字和程式裡的一樣
    for k in REMOVED_PATTERNS:
        assert display_name(k) == PATTERNS[k][1]


def test_display_name_fallback():
    assert display_name("not_listed", "原本的名字") == "原本的名字"
    assert display_name("not_listed") == "not_listed"
    assert display_name("etf", "ETF 新買點") == "ETF 轉換策略"


def test_label_has_bucket():
    assert label("etf") == {"name": "ETF 轉換策略", "bucket": "quant", "bucket_name": "量化"}
    assert label("hold_0050")["bucket_name"] == "長期"
    assert label("hold0050")["bucket"] == "long" and label("stocks")["bucket"] == "quant"
    assert label("half")["bucket"] is None  # 一半一半兩邊都有，不畫單一標籤
    assert label("x", "某個東西") == {"name": "某個東西", "bucket": None, "bucket_name": None}


# ---------- 個股圖只畫還在算的型態 ----------

def test_chart_signals_only_live_paper_and_etf_rule():
    rows = [
        {"date": "2026-12-01", "pattern": "breakout", "kind": "stock", "reason": "突破"},
        {"date": "2026-12-02", "pattern": "pullback", "kind": "stock", "reason": "拉回"},
        {"date": "2026-12-03", "pattern": "etf", "kind": "etf", "reason": "ETF"},
        {"date": "2026-12-04", "pattern": "上升趨勢拉回：說明文字", "kind": "stock", "reason": "舊資料"},
        {"date": "2026-12-05", "pattern": None, "kind": "stock", "reason": "沒有型態"},
        {"date": "2026-12-06", "pattern": "live_one", "kind": "stock", "reason": "實際下單"},
    ]
    # 就算狀態表把移除的寫成 live，移除清單裡的也不畫；ETF 那一列是規則的狀態（rule），不是 live 買點
    st = {"breakout": "paper", "pullback": "live", "live_one": "live", "gone": "removed"}
    out = chart_signals(rows, st)
    assert [(r["date"], r["status"]) for r in out] == [
        ("2026-12-01", "paper"), ("2026-12-03", "rule"), ("2026-12-06", "live")]
    assert rows[0].get("status") is None  # 不改到傳進來的列
    assert chart_signals([], st) == []
    assert chart_signals(rows[:2], {}) == []


def test_api_today_carries_q1_mode_decisions_and_rule_in_both_branches():
    """審查 P9：api.today 本機 import 不了；核對原始碼兩個分支（還沒有資料／有資料）都帶 q1_mode、decisions、etf_rule。"""
    src = (siteinfo.ROOT / "src" / "twswing" / "web" / "api.py").read_text(encoding="utf-8")
    body = src[src.index("def today():"):src.index("def pattern_list(")]
    assert body.count('"q1_mode": q1["mode"]') == 2
    assert body.count('"decisions": site_texts()') == 2
    assert body.count('"etf_rule": siteinfo.etf_rule_state(') == 2
