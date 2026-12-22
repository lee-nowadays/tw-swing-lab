"""第七輪網站第二批：前瞻檢查（佔位／讀檔）、模擬實驗期限（B1 12 個月）、持股只顯示規則狀態（不出買賣提醒）、
美股區（QQQ 待你確認、QLD 說明、U1／S4 研究中）、清掉已移除型態舊單、帳本切換日。

全部是純函式（twswing.forwardsite、twswing.paper_cleanup、twswing.siteinfo），不用 fastapi／sqlalchemy；
web 層本機 import 不了的，核對原始碼。
"""

import copy
import json
import re
import subprocess

import pytest

from twswing import forwardsite as fw
from twswing import paper_cleanup as pc
from twswing import siteinfo
from twswing.sim.paper import ledger_state
from twswing.status import EXPERIMENT_MONTHS, EXPERIMENTS, REMOVED_PATTERNS, add_months

CFG = fw.load()
API = (siteinfo.ROOT / "src" / "twswing" / "web" / "api.py").read_text(encoding="utf-8")
NO_HOL: set[str] = set()


def _walk_strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _walk_strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _walk_strings(v)


# ---------- 期限：照 config/forward_windows.json（B1），不改 status.py ----------

def test_windows_follow_b1_and_original_qld():
    w = fw.windows(CFG)
    assert set(w) == set(EXPERIMENTS)  # 三個模擬實驗都有，沒有多也沒有少
    for k in ("breakout", "core_satellite"):
        assert (w[k]["since"], w[k]["until"], w[k]["months"]) == ("2026-12-18", "2027-12-17", 12)
    assert (w["qld_vol"]["since"], w["qld_vol"]["until"], w["qld_vol"]["months"]) == ("2026-12-18", "2027-06-17", 6)
    for k, v in w.items():
        assert v["since"] == EXPERIMENTS[k]  # 登記日和 status.py 一樣
        # 到期日＝登記日加 N 個月；那天休市取之前（2027-12-18 是週六、2027-06-18 美股休市）
        nominal = add_months(v["since"], v["months"])
        assert v["until"] <= nominal and fw.trading_days(v["until"], nominal, v["market"], NO_HOL) == []


def test_b1_site_text_matches_window():
    notice = siteinfo.load_json(siteinfo.NOTICE_PATH)
    assert "2027-12-17" in notice["decisions"]["b1"] and "12 個月" in notice["decisions"]["b1"]


def test_status_py_is_not_touched():
    """status.py 是登記過的檔：EXPERIMENT_MONTHS 還是 6、工作區和 HEAD 一樣（期限放在新檔）。"""
    assert EXPERIMENT_MONTHS == 6
    r = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "src/twswing/status.py"], cwd=siteinfo.ROOT)
    assert r.returncode == 0


def test_registration_file_agrees_when_it_exists():
    """r6 正式登記檔 commit 之後，experiments[id].t_end 要和網站設定檔一樣（現在還沒有登記檔就跳過）。"""
    reg = siteinfo.load_json(siteinfo.ROOT / "config" / "r6_forward_registration.json")
    if reg is None:
        pytest.skip("r6 正式登記檔還沒 commit")
    for k, v in fw.windows(CFG).items():
        assert reg["experiments"][k]["t_end"] == v["until"], k


def test_experiment_uses_config_and_falls_back_to_status():
    assert fw.experiment("breakout", CFG)["until"] == "2027-12-17"
    assert fw.experiment("half", CFG) is None and fw.experiment("", CFG) is None
    old = fw.experiment("breakout", None)  # 設定檔讀不到：退回 status.py 的 6 個月，而且標出來
    assert old["until"] == "2027-06-18" and old["fallback"] is True and "6 個月" in old["basis"]


def test_bad_window_entries_are_rejected():
    bad = {"experiments": {
        "breakout": {"since": "2026-12-18", "until": "2026-12-01", "months": 12},  # 到期在登記之前
        "core_satellite": {"since": "x", "until": "2027-12-17", "months": 12},
        "qld_vol": {"since": "2026-12-18", "until": "2027-06-17", "months": True},  # True 不算整數
    }}
    assert fw.windows(bad) == {}
    assert fw.experiment("breakout", bad)["fallback"] is True


def test_api_experiment_dates_come_from_forwardsite():
    """API 各處的期限都用 forwardsite（不再 import status.experiment）；web/paper.py 是鎖定檔，期限在 api 補。"""
    imp = API[API.index("from twswing.status import ("):API.index(")", API.index("from twswing.status import ("))]
    assert "experiment" not in imp
    body = API[API.index("def experiment(key: str)"):API.index("# 「我的錢」")]
    assert "forwardsite.experiment(key, forwardsite.load())" in body
    paper = API[API.index("def read_paper("):API.index("def write_paper(")]
    assert 'a["experiment"] = experiment(PLAN_EXPERIMENT.get(a["id"], ""))' in paper
    assert "siteinfo.ledger_switch(" in paper


# ---------- 交易日曆 ----------

def test_trading_days_tw_and_us():
    assert fw.trading_days("2026-12-18", "2026-12-25", "tw", NO_HOL) == [
        "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"]
    assert "2026-12-25" not in fw.trading_days("2026-12-18", "2026-12-28", "us", NO_HOL)  # 美股聖誕節休市
    assert fw.trading_days("2027-06-16", "2027-06-18", "us", NO_HOL) == ["2027-06-17"]  # 6/18 美股休市
    assert fw.trading_days("2026-12-18", "2026-12-22", "tw", {"2026-12-21"}) == ["2026-12-22"]


def test_holidays_known():
    assert fw.holidays_known("us", NO_HOL, "2026-12-18", "2027-06-17") is True
    assert fw.holidays_known("tw", {"2026-10-10"}, "2026-12-18", "2027-12-17") is False
    assert fw.holidays_known("tw", {"2026-10-10", "2027-02-08"}, "2026-12-18", "2027-12-17") is False  # 每年要 ≥ 5 天
    y26 = {f"2026-0{m}-01" for m in range(1, 6)}
    y27 = {f"2027-0{m}-01" for m in range(1, 6)}
    assert fw.holidays_known("tw", y26 | y27, "2026-12-18", "2027-12-17") is True


# ---------- 前瞻檢查頁：佔位（還沒有 forward_status.json） ----------

def test_placeholder_has_three_experiments_and_deadlines():
    v = fw.forward_view(None, CFG, "2026-12-21", NO_HOL)
    assert v["source"] == "placeholder" and v["start_text"] == "1 月開始每天檢查"
    assert [x["id"] for x in v["experiments"]] == ["breakout", "core_satellite", "qld_vol"]
    by = {x["id"]: x for x in v["experiments"]}
    assert by["breakout"]["until"] == by["core_satellite"]["until"] == "2027-12-17" and by["qld_vol"]["until"] == "2027-06-17"
    for x in v["experiments"]:
        total = len(fw.trading_days(x["since"], x["until"], x["market"], NO_HOL))
        assert x["days_done"] == 1 and x["days_done"] + x["days_left"] == total  # 12/21 算已經過了
        assert x["state_text"] == "1 月開始每天檢查" and x["needs_user"] is False
        assert "1 月開始每天檢查" in x["plain"] and "網站資料暫停到 1 月" in x["plain"]
    assert by["breakout"]["exact"] is False and "先照平日算" in by["breakout"]["plain"]  # 不知道 2027 台股假日
    assert by["qld_vol"]["exact"] is True and "先照平日算" not in by["qld_vol"]["plain"]
    assert [r["id"] for r in v["rules"]] == ["etf", "qqq_200ma"]
    assert all("網站不對你的真錢做任何買賣建議" in r["text"] for r in v["rules"])
    assert v["needs_user"] == 0


def test_placeholder_progress_edges():
    win = {"market": "tw", "since": "2026-12-18", "until": "2027-12-17", "months": 12}
    before = fw.placeholder_row("breakout", win, "2026-12-01", NO_HOL)
    assert before["days_done"] == 0 and before["days_left"] == len(fw.trading_days("2026-12-18", "2027-12-17", "tw", NO_HOL))
    after = fw.placeholder_row("breakout", win, "2028-01-10", NO_HOL)
    assert after["days_left"] == 0 and after["days_done"] == len(fw.trading_days("2026-12-18", "2027-12-17", "tw", NO_HOL))
    resumed = fw.placeholder_row("breakout", win, "2027-01-05", NO_HOL, paused=False)
    assert "網站資料暫停" not in resumed["plain"] and "檢查結果還沒產生" in resumed["plain"]


def test_placeholder_has_no_performance_numbers():
    """不放任何回測或演練績效數字：整包沒有百分比、沒有年化、報酬率、跌幅數字。"""
    v = fw.forward_view(None, CFG, "2026-12-21", NO_HOL)
    text = "\n".join(_walk_strings(v))
    assert "%" not in text and "％" not in text
    for bad in ("年化", "報酬率", "最大跌幅", "成五", "成九", "五成", "九成", "15～21", "約一半", "一半機會"):
        assert bad not in text, bad
    # 每條檢查都只寫在看什麼
    assert [c["key"] for c in v["checks"]] == ["period", "trades", "price", "pf", "bench", "tail", "exit", "live"]
    assert all(c["title"] and c["text"] for c in v["checks"])


def test_paused_follows_notice():
    v = fw.forward_view(None, CFG, "2027-01-05", NO_HOL, paused=False)
    assert all("網站資料暫停" not in x["plain"] for x in v["experiments"])


# ---------- 前瞻檢查頁：有 forward_status.json ----------

ROW = {"id": "breakout", "name": "breakout", "kind": "paper", "status": "paper",
       "window": {"start": "2026-12-18", "end": "2027-12-17", "trading_days_done": 40, "trading_days_left": 200},
       "data_through": "2027-02-26",
       "e9": {"state": "pending", "progress": [{"id": "C1", "value": 40, "limit": 240}, {"id": "C3", "value": 4, "limit": 30}]},
       "e10": {"state": "ok", "checks": [{"id": "dd", "value": -0.123, "limit": -0.9}], "triggers": []},
       "oc": {"pass_if_edge": 0.61}, "execution": {"mean_d": 0.0004},
       "plain": "新高突破（模擬，不是真錢）：……", "needs_user": False}


def test_file_rows_are_whitelisted():
    v = fw.forward_view([ROW], CFG, "2027-03-01", NO_HOL)
    assert v["source"] == "file"
    b = next(x for x in v["experiments"] if x["id"] == "breakout")
    assert (b["days_done"], b["days_left"], b["trades"]) == (40, 200, {"done": 4, "need": 30})
    assert b["state"] == "checking" and b["plain"] == ROW["plain"] and b["source"] == "file"
    # 數字欄位（跌幅、PF、通過機率、成交價差）不帶到網站
    for k in ("e9", "e10", "oc", "execution", "checks", "live_run"):
        assert k not in b
    assert "-0.123" not in json.dumps(v) and "0.61" not in json.dumps(v)
    # 檔案裡沒有的兩個實驗照佔位
    assert {x["id"]: x["source"] for x in v["experiments"]} == {"breakout": "file", "core_satellite": "placeholder",
                                                                "qld_vol": "placeholder"}


def test_file_formats():
    for f in ([ROW], {"strategies": [ROW]}, {"rows": [ROW]}, {"breakout": {k: v for k, v in ROW.items() if k != "id"}}):
        assert "breakout" in fw.file_rows(f), f


@pytest.mark.parametrize("patch,state,text", [
    ({"needs_user": True}, "needs_user", "碰到條件，等你決定"),
    ({"e10": {"state": "triggered"}}, "needs_user", "碰到條件，等你決定"),
    ({"e9": {"state": "pass"}}, "pass", "期滿，全部檢查都過（只代表可以開始談，不是建議投入）"),
    ({"e9": {"state": "fail"}}, "fail", "期滿沒過"),
    ({"e9": {"state": "undetermined"}}, "undetermined", "無法判定"),
])
def test_file_states(patch, state, text):
    b = fw.experiment_from_file("breakout", {**ROW, **patch}, fw.experiment("breakout", CFG))
    assert (b["state"], b["state_text"]) == (state, text)
    assert b["needs_user"] is (state == "needs_user")


def test_live_rules_never_show_file_plain():
    """ETF 換檔規則、QQQ 200 日線：檔案裡的 plain 有「那份錢照規則出場狀態放 0050」這類對真錢的說法，網站不帶。"""
    etf = {"id": "etf", "kind": "live", "needs_user": True, "e9": {"state": "pending"}, "e10": {"state": "triggered"},
           "plain": "ETF 換檔規則（你真的在照做的）在 12/31 碰到『落後 0050』條件：差距 21.0 個百分點。照規則建議退回模擬 6 個月，那份錢照規則出場狀態放 0050"}
    v = fw.forward_view([etf], CFG, "2027-01-05", NO_HOL)
    r = next(x for x in v["rules"] if x["id"] == "etf")
    assert r["needs_user"] is True and r["state_text"] == "碰到條件，等你決定" and "plain" not in r
    assert "放 0050" not in json.dumps(v, ensure_ascii=False) and "21.0" not in json.dumps(v)
    assert v["needs_user"] == 1


def test_api_forward_only_reads_and_calls_forwardsite():
    body = API[API.index("def forward():"):API.index('@app.get("/api/chart/')]
    assert "forwardsite.forward_view(" in body and "forwardsite.STATUS_PATH" in body
    assert "paused=notice is not None" in body


# ---------- 持股：只顯示規則的狀態（協調者裁定擴大到 QQQ 家族和個股） ----------

NO_ORDER_WORDS = ("買", "賣", "換成", "股數", "比例", "建議改")


def _clean(t):
    return t.replace("不是對你真錢的建議", "")


def test_us_rule_state_is_information_only():
    for on, dist, changed in ((True, 0.03, False), (False, -0.02, True), (True, 0.004, False), (None, None, False)):
        r = siteinfo.us_rule_state(on, dist, changed=changed)
        assert r["note"] == "這是規則的狀態，不是對你真錢的建議。" and r["title"] == "QQQ 200 日線規則現在的狀態"
        for bad in NO_ORDER_WORDS:
            assert bad not in r["line"], (bad, r["line"])
    assert siteinfo.us_rule_state(True, 0.03)["line"] == "規則目前是持有狀態（QQQ 在 200 日線上 3.0%）。"
    assert siteinfo.us_rule_state(False, -0.02, changed=True)["line"] == "規則今天剛轉成放現金狀態（QQQ 在 200 日線下 2.0%）。"
    assert siteinfo.us_rule_state(True, 0.004)["line"] == "規則目前是持有狀態（QQQ 在 200 日線上 0.4%），在上下 1% 的緩衝內，規則先不換。"


def test_qqq_family_and_stock_rule_lines_have_no_orders():
    lines = [siteinfo.qqq_family_rule_line(s, on, d) for s in ("QQQ", "QLD", "TQQQ") for on, d in ((True, .02), (False, -.02))]
    lines += siteinfo.stock_rule_lines(95, stop=97, stop_now=92.15, ma_n=20, ma=96.5)
    lines += siteinfo.stock_rule_lines(90, stop=97, ma_n=50, ma=80)
    for l in lines:
        for bad in ("買", "賣", "換成", "股數"):
            assert bad not in l, (bad, l)
        assert "規則" in l
    assert lines[1] == "QQQ 200 日線規則目前是放現金狀態（QQQ 在 200 日線下 2.0%），規則的做法是不拿 QQQ、放現金。"
    assert "已碰到" in lines[-2] and "沒碰到" in lines[-4] and "（除息後相當於 92.15）" in lines[-4]


def test_holding_rule_item_skips_real_money_etfs_and_has_no_action():
    assert siteinfo.holding_rule_item(1, "0050", "", "tw", ["x"], 1.0, None) is None
    assert siteinfo.holding_rule_item(1, "00631l", "", "tw", ["x"], 1.0, None) is None
    assert siteinfo.holding_rule_item(1, "2330", "", "tw", [], 1.0, None) is None
    it = siteinfo.holding_rule_item(7, "2330", "台積電", "tw", ["a"], 1000.0, 0.1)
    assert it["kind"] == "rule_state" and "action" not in it and "shares" not in it and "messages" not in it
    assert it["note"] == siteinfo.RULE_NOT_ADVICE


def test_us_daily_summary_uses_rule_state():
    """us_daily（本機 import 不了）存進資料庫的摘要改用 siteinfo.us_rule_state，不再寫「買進 QQQ」「賣掉放現金」。"""
    src = (siteinfo.ROOT / "src" / "twswing" / "web" / "us_daily.py").read_text(encoding="utf-8")
    body = src[src.index("def summary_text("):src.index("def compute_and_store(")]
    assert "us_rule_state(on, dist, BAND, changed)" in body
    code = body.split('"""')[-1]  # 說明文字裡會提到舊句子，只看程式
    assert "買進" not in code and "賣掉" not in code and "先不買" not in code and "f\"" not in code
    today = API[API.index("def us_today("):API.index("# ---------- 持倉")]
    assert '"summary": rule["line"]' in today
    assert "import LIGHT_TEXT" not in API and '"light_text": ETF_LIGHT_TEXT.get(' in API  # 不再用「可以買」「今天不要買」


# ---------- 美股區（第 13 項） ----------

def test_us_strategy_status():
    q = siteinfo.us_strategy_status("qqq_200ma", True, None, None)
    assert q == {"status": "live", "confirm": "待你確認有沒有照做"}
    exp = fw.experiment("qld_vol", CFG)
    qld = siteinfo.us_strategy_status("qld_vol", False, None, exp)
    assert qld["status"] == "paper" and qld["experiment"]["until"] == "2027-06-17"
    assert "沒有含成本的模擬帳戶" in qld["note"] and "模擬帳戶每天照跑" not in qld["note"]
    assert siteinfo.us_strategy_status("tqqq_vol", False, "已移除", None)["status"] == "removed"
    assert siteinfo.us_strategy_status("spy_bh", False, None, None) == {"status": "benchmark"}
    body = API[API.index("def us_details("):]
    assert "siteinfo.us_strategy_status(" in body and 'siteinfo.research_rows("us")' in body
    assert 's["status"] = "live"' not in body


def test_research_rows():
    us, tw = siteinfo.research_rows("us"), siteinfo.research_rows("tw")
    assert [r["id"] for r in us] == ["u1"] and [r["id"] for r in tw] == ["s4"]
    for r in us + tw:
        assert r["status"] == "research" and r["text"].startswith("研究中，1 月跑") and r["name"]
        assert "%" not in r["text"]
    assert 'siteinfo.research_rows("tw")' in API[API.index("def list_portfolios("):API.index("def portfolio_detail(")]


# ---------- 清掉已移除型態的舊單（第 5 項） ----------

def _order(sid, side, tag="", **kw):
    return {"sid": sid, "side": side, "value": kw.get("value"), "stop": kw.get("stop"), "tag": tag, "reason": kw.get("reason", ""),
            "add": False, "signal_date": kw.get("signal_date", ""), "stop_capped": False, "trail_ma": None, "max_stop": None}


# 正式資料庫 paper1_stocks 12/18 排好的單（審查 S4）：0050 七成＋7765、6245（拉回轉強，已移除）、6416、2395、3029
P1218 = {
    "sleeves": [
        {"cash": 700000, "positions": {}, "pending": [_order("0050", "buy", "etf", reason="進場")], "last_date": "2026-12-18", "equity": 700000},
        {"cash": 300000, "positions": {}, "pending": [
            _order("7765", "buy", "pullback", value=60000, signal_date="2026-12-18"),
            _order("6245", "buy", "pullback", value=60000, signal_date="2026-12-18"),
            _order("6416", "buy", "breakout", value=60000),
            _order("2395", "buy", "breakout", value=60000),
            _order("3029", "buy", "breakout", value=60000),
            _order("1234", "sell", "", reason="收盤跌破 50 日線（上升趨勢拉回的出場規則）"),
        ], "last_date": "2026-12-18", "equity": 300000},
    ],
    "plan": "stocks", "capital": 1000000, "round": 1,
}


def test_removed_buys_only_drops_buys_of_removed_patterns():
    keep, drop = pc.removed_buys(P1218["sleeves"][1]["pending"])
    assert [o["sid"] for o in keep] == ["6416", "2395", "3029", "1234"]  # 順序不變；賣單留著
    assert [x["order"]["sid"] for x in drop] == ["7765", "6245"]
    assert all("上升趨勢拉回" in x["reason"] and "清掉不買" in x["reason"] for x in drop)
    assert pc.removed_buys(P1218["sleeves"][0]["pending"]) == (P1218["sleeves"][0]["pending"], [])
    assert pc.removed_buys(None) == ([], [])
    # 每一個移除的型態都會被清；還在跑的（新高突破）不會
    for tag in REMOVED_PATTERNS:
        assert pc.removed_buys([_order("1", "buy", tag)])[1]
    assert not pc.removed_buys([_order("1", "buy", "breakout")])[1]
    assert not pc.removed_buys([_order("1", "sell", "pullback")])[1]


def test_purge_account_state_is_pure_and_records_history():
    before = copy.deepcopy(P1218)
    r = pc.purge_account_state(P1218, "2027-01-05")
    assert P1218 == before  # 不改傳進來的
    assert [d["stock_id"] for d in r["dropped"]] == ["7765", "6245"] and {d["sleeve"] for d in r["dropped"]} == {1}
    assert [o["sid"] for o in r["state"]["sleeves"][1]["pending"]] == ["6416", "2395", "3029", "1234"]
    assert r["state"]["sleeves"][0] == P1218["sleeves"][0]
    e = r["history_entry"]
    assert e["event"] == "purge_removed_pending" and e["from"] == "2027-01-05" and e["hash"] is None
    assert [x["stock_id"] for x in e["dropped"]] == ["7765", "6245"]
    assert r["state"]["config_history"] == [e]
    # 沒有要刪的：原樣、不記空的一筆
    clean = pc.purge_account_state(r["state"], "2027-01-06")
    assert clean["dropped"] == [] and clean["history_entry"] is None and clean["state"] == r["state"]


def test_purge_then_next_step_and_site_text():
    """清完之後，下一次每天更新（sim.paper.ledger_state）照常記換指紋；網站的帳本說明把清單和換算法分開寫。"""
    r = pc.purge_account_state(P1218, "2027-01-05")
    nxt = ledger_state(r["state"], [], "fp_fixed", "2027-01-05")
    hist = nxt["config_history"]
    assert [h.get("event") for h in hist] == ["purge_removed_pending", None] and hist[-1]["hash"] == "fp_fixed"
    t = siteinfo.ledger_switch(hist, "2026-12-18")
    assert t["switch_on"] == "2027-01-05" and t["changes"] == [] and t["purged"] == [{"on": "2027-01-05", "n": 2}]
    assert "1/5 起換成修正後的算法和成本" in t["text"] and "清掉 2 張已移除型態的舊買單" in t["text"]
    # 帳戶已經有指紋時：清單那筆用同一個 hash，下一次更新不會多記一次「換設定」
    with_fp = {**P1218, "config_hash": "fp_fixed", "config_history": [{"from": "2026-12-18", "hash": "fp_fixed"}]}
    r2 = pc.purge_account_state(with_fp, "2027-01-05")
    assert ledger_state(r2["state"], [], "fp_fixed", "2027-01-06")["config_history"] == r2["state"]["config_history"]


def test_purge_is_not_wired_anywhere():
    """只寫純函式，不接到每天更新、API 或任何會執行的地方（要等使用者選 (a) 或 (b)）。"""
    for p in (siteinfo.ROOT / "src" / "twswing").rglob("*.py"):
        if p.name != "paper_cleanup.py":
            assert not re.search(r"import\s+[^\n]*paper_cleanup|twswing\.paper_cleanup", p.read_text(encoding="utf-8")), p
    assert not list((siteinfo.ROOT / ".github").rglob("*paper_cleanup*"))


# ---------- 帳本切換日（第 15 項） ----------

def test_ledger_switch_texts():
    assert siteinfo.ledger_switch(None, None)["text"] == ""
    old = siteinfo.ledger_switch([], "2026-12-18")
    assert old["switch_on"] is None and "舊程式開的" in old["text"] and "少算股利" in old["text"]
    same = siteinfo.ledger_switch([{"from": "2027-01-05", "hash": "a"}], "2027-01-05")
    assert same["switch_on"] is None and same["text"] == "從開始那天起就是修正後的算法和成本。"
    sw = siteinfo.ledger_switch([{"from": "2027-01-05", "hash": "a"}, {"from": "2027-03-02", "hash": "b"}], "2026-12-18")
    assert sw["switch_on"] == "2027-01-05" and sw["changes"] == ["2027-03-02"]
    assert sw["text"].startswith("1/5 起換成修正後的算法和成本；12/18 到 1/5 前那段是舊程式算的，少算股利。")
    assert "3/2 換過設定" in sw["text"]
