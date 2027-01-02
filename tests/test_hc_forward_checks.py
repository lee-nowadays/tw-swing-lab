"""「每條檢查在看什麼」要和 forward.exec_check 的判法一樣：成交價對不起來是不過，找不到第二家資料才是無法判定。"""

from twswing import forwardsite as fw


def test_price_check_text_matches_the_rule():
    t = next(c["text"] for c in fw.CHECKS if c["key"] == "price")
    assert "不一樣就是未通過" in t and "沒有其他資料來源時標「無法判定」" in t
    assert "只影響 QLD 版的判定" in t
