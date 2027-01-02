"""「回測數字」旁邊那句：重新驗證可能是「要人看」、先不換數字，所以不寫哪個月會更新。"""

from twswing import siteinfo


def test_backtest_text_promises_no_month():
    t = siteinfo.number_sources(None)["backtest"]["text"]
    assert "月" not in t and "修正前的計算方式" in t and "重新驗證" in t
