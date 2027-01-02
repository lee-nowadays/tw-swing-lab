"""前瞻檢查的自動檢查還沒接上：頁面不寫一個到了也不會發生的月份；期限過了還沒判定要列進「要你看」。"""

import json

from twswing import forwardsite as fw
from twswing import siteinfo

CFG = fw.load()


def _row(v, key):
    return next(x for x in v["experiments"] if x["id"] == key)


def test_no_promised_month():
    v = fw.forward_view(None, CFG, "2027-03-01", set(), paused=False)
    text = json.dumps(v, ensure_ascii=False)
    for bad in ("1 月開始", "1 月起", "1 月算出", "1 月資料"):
        assert bad not in text, bad
    assert v["start_text"] == "自動檢查尚未啟用"
    assert all(x["state_text"] == "自動檢查尚未啟用" for x in v["experiments"] + v["rules"])
    assert "1 月起" not in siteinfo.QLD_NOTE and "1 月起" not in siteinfo.number_sources(None)["paper"]["text"]


def test_deadline_passed_without_verdict_needs_user():
    on_last_day = fw.forward_view(None, CFG, "2027-06-17", set(), paused=False)
    assert on_last_day["needs_user"] == 0 and _row(on_last_day, "qld_vol")["state"] == "waiting"
    v = fw.forward_view(None, CFG, "2027-06-18", set(), paused=False)
    q = _row(v, "qld_vol")
    assert (q["state"], q["state_text"], q["needs_user"]) == ("expired", "期限已到，尚未判定", True)
    assert v["needs_user"] == 1 and q["days_left"] == 0
    assert "期滿後判定" not in q["plain"] and "期限已到，尚未判定" in q["plain"]
    # 台股那兩個：12/17 當天還不算，隔天才列
    assert fw.forward_view(None, CFG, "2027-12-17", set(), paused=False)["needs_user"] == 1
    assert fw.forward_view(None, CFG, "2027-12-18", set(), paused=False)["needs_user"] == 3


def test_file_rows_not_marked_expired():
    """有 forward_status.json 的那一列照檔案（期滿後還有幾天才判定是正常的），不套「還沒判定」。"""
    row = {"id": "qld_vol", "e9": {"state": "pending"}, "e10": {"state": "ok"}, "needs_user": False}
    q = _row(fw.forward_view([row], CFG, "2027-06-25", set(), paused=False), "qld_vol")
    assert q["state"] == "checking" and q["needs_user"] is False
