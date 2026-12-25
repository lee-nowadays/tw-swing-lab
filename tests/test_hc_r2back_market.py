"""市場頁：某天來源多給一批時，正常的日子不能變成沒收齊；借券賣出餘額說得出是哪天的。數字都是編的。"""
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

from twswing.web import chips, dashboard


def gaps(counts):
    """每天有幾檔有法人資料 → 被當成沒收齊的那幾天（第幾天）。"""
    net = pd.DataFrame(np.nan, index=range(len(counts)), columns=range(max(counts)))
    for i, n in enumerate(counts):
        net.iloc[i, :n] = 1.0
    return list(np.flatnonzero(dashboard.inst_gap(net).to_numpy()))


OLD = [1056] * 30  # 早期只有一部分股票


@pytest.mark.parametrize("counts, want", [
    (OLD + [2228] * 6 + [2850] + [2228] * 8, []),  # 有一天多了 28%：前後都是正常的日子
    ([2850] + [2228] * 8, []),
    (OLD + [2228] * 6, []),
    (OLD + [2228] * 6 + [1300], [36]),  # 少一個市場
    (OLD + [2228] * 6 + [2850] + [1300, 0], [37, 38]),  # 剛多過一天，之後少一個市場、整天沒有也看得出來
    (OLD + [2228] * 4 + [1300] * 8, list(range(34, 42))),  # 連續好幾天都少
    (OLD + [250] * 2 + [2228] * 6, [30, 31]),
])
def test_one_oversized_day_does_not_turn_normal_days_into_gaps(counts, want):
    assert gaps(counts) == want


def test_full_since_is_not_moved_by_the_oversized_day():
    n = pd.Series(OLD + [2228] * 6 + [2850] + [2228] * 3)
    assert (n >= 0.8 * dashboard.full_count(n)).idxmax() == 30


def test_sbl_total_says_which_day_it_is():
    """最後一天少了上櫃：總額還是前一天的，要說得出是前一天的，融資那天的日期照舊。"""
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-12-01", "2026-12-16")]
    listed, otc = [str(i) for i in range(1101, 1161)], [str(i) for i in range(3001, 3041)]
    px = pd.DataFrame(10.0, index=days, columns=listed + otc)
    panel = NS(dates=days, volume=px * 1e5, raw_close=px, market=pd.Series(1.0, index=days), stocks=lambda: list(px))

    def total(last_ids):
        credit = pd.DataFrame([{"stock_id": i, "date": d, "margin": 1000.0, "margin_limit": 9e4, "short": 5.0, "sbl": 2000.0}
                               for d in days for i in (last_ids if d == days[-1] else listed + otc)])
        out = chips.market_view(credit, {}, panel, {}, {})
        return out["sbl_total"], out["credit_date"]
    t, credit_day = total(listed)
    assert t["v"][-1] is None and t["dates"][-1] == days[-1] and t["date"] == days[-2] and credit_day == days[-1]
    t, _ = total(listed + otc)
    assert t["v"][-1] == t["v"][-2] and t["date"] == days[-1]
