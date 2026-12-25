"""收盤剛好等於停損價那句。"""
from twswing import siteinfo


def test_close_equal_to_stop_is_not_called_below():
    up, same, down = (siteinfo.stock_rule_lines(c, stop=92)[0] for c in (92.05, 92.00, 91.95))
    assert "沒碰到" in up and "還在停損價之上" in up
    assert "已碰到" in same and "剛好在停損價" in same and "之下" not in same
    assert "已碰到" in down and "在停損價之下" in down
