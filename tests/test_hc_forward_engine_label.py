"""回測結果是哪一版算法：讀的格式要和 research/backtest.py 寫的（Fixes.to_dict()）一樣。"""

from twswing import siteinfo
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES


def test_engine_label_reads_what_backtest_writes():
    eng = lambda fx: siteinfo.backtest_engine({"engine_fixes": fx})  # noqa: E731
    assert eng(R5_FIXES.to_dict()) == "fixed"
    assert eng(LEGACY_FIXES.to_dict()) == "legacy"
    assert "修正後的計算方式" in siteinfo.number_sources({"engine_fixes": R5_FIXES.to_dict()})["backtest"]["text"]
    # 只開一個、缺欄位、看不懂的都當修正前
    for k in R5_FIXES.to_dict():
        assert eng({**LEGACY_FIXES.to_dict(), k: True}) == "legacy", k
        assert eng({k: True}) == "legacy", k
    for bad in (None, {}, [], "r5", {"name": "r5"}):
        assert eng(bad) == "legacy", bad
    assert siteinfo.backtest_engine(None) == siteinfo.backtest_engine({}) == "legacy"
