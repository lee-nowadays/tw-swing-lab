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
