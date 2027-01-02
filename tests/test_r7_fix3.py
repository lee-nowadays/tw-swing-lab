"""第七輪第三批：審查 r7/A-site2 中-2、輕-4、輕-5（本機不用 fastapi，核對原始碼和純函式）。"""

import itertools
import re

from twswing import siteinfo

API = (siteinfo.ROOT / "src" / "twswing" / "web" / "api.py").read_text(encoding="utf-8")
DAILY = (siteinfo.ROOT / "src" / "twswing" / "web" / "daily.py").read_text(encoding="utf-8")
# web/daily.py 要 sqlalchemy，本機 import 不了：只取出 summary_text 這個純函式來跑
_ns: dict = {}
_body = DAILY[DAILY.index("def summary_text("):]
exec(_body[:_body.index("\n\n\n")], _ns)
summary_text = _ns["summary_text"]
BAD = re.compile("可以買|可以加碼|加碼|換成|該賣|買進|賣出")


def test_today_etf_rule_reads_detail_target():
    calls = re.findall(r"siteinfo\.etf_rule_state\(([^\n]*)", API)
    real = [c for c in calls if not c.startswith("None")]
    assert real and all(c.startswith('(m["detail"] or {}).get("etf_target")') for c in real), calls


def test_light_text_has_no_buy_words():
    m = re.search(r"ETF_LIGHT_TEXT = (\{[^}]*\})", API)
    assert m and not BAD.search(m.group(1))


def test_summary_text_never_tells_buy_or_sell():
    picks = [[], [{"kind": "stock", "stock_id": "2330"}], [{"kind": "etf", "stock_id": "0050"}]]
    for light, target, p, follow in itertools.product(["green", "yellow", "red"], ["0050", "00631L", None], picks, [True, False]):
        t = summary_text(light, None, target, p, follow)
        assert not BAD.search(t), t


def test_q1_needs_literal_true_by_user():
    for v in ["true", 1, "yes", "1"]:
        assert siteinfo.q1_choice({"Q1": {"choice": 1, "by_user": v}}) is None, v
    assert siteinfo.q1_choice({"Q1": {"choice": 1, "by_user": True}}) == 1


def test_qqq_rule_never_needs_user_and_etf_says_what_to_decide():
    from twswing import forwardsite as fw
    q = fw.rule_row("qqq_200ma", {"needs_user": True})
    assert q["needs_user"] is False and "只供參考" in q["state_text"]
    e = fw.rule_row("etf", {"needs_user": True})
    assert e["needs_user"] is True and "不是建議買賣" in e["text"]
    assert "不算正式事件" in fw.RULE_TEXT["qqq_200ma"]


def test_leveraged_holdings_not_told_rule_holds_them():
    for sid in ["QLD", "TQQQ"]:
        for on in [True, False]:
            t = siteinfo.qqq_family_rule_line(sid, on, 0.05 if on else -0.05)
            assert f"抱 {sid}" not in t and f"持有 {sid}" not in t and "標的是 QQQ" in t, t


def test_holidays_known_needs_a_real_calendar():
    from twswing import forwardsite as fw
    assert not fw.holidays_known("tw", {"2027-01-01"}, "2026-12-18", "2027-12-17")
