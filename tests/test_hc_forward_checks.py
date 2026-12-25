"""「每條檢查在看什麼」要和 forward.exec_check 的判法一樣：成交價對不起來是不過，找不到第二家資料才是無法判定。"""

from twswing import forwardsite as fw


def test_price_check_text_matches_the_rule():
    t = next(c["text"] for c in fw.CHECKS if c["key"] == "price")
    assert "對不起來就不過" in t and "找不到另一家資料才寫「無法判定」" in t
    assert "只決定 QLD 版" in t
