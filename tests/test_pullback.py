"""拉回型態：逐日判斷有沒有碰到當天的均線，並且離 20 日線不能太遠。"""

import numpy as np
import pandas as pd

from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import Features, PatternParams, pullback

P = PatternParams("pullback", trail_ma=20, opts=(("ma", 10), ("tol", 0.03)))


def _features(closes, lows=None, highs=None):
    closes = np.asarray(closes, float)
    dates = pd.bdate_range("2020-01-01", periods=len(closes)).strftime("%Y-%m-%d")
    lows = closes * 0.99 if lows is None else np.asarray(lows, float)
    highs = closes * 1.01 if highs is None else np.asarray(highs, float)
    stock = pd.DataFrame({"stock_id": "2330", "date": dates, "open": closes, "high": highs, "low": lows,
                          "close": closes, "volume": 10_000, "turnover": 1e8})
    taiex = stock.assign(stock_id="TAIEX")
    info = pd.DataFrame({"stock_id": ["2330"], "name": ["測試"], "is_common": [True]})
    return Features(build_panel(pd.concat([taiex, stock]), None, None, None, info))


def _trend(n=260, step=0.003):
    return 100 * (1 + step) ** np.arange(n)


def _old_touched(f, m=10, tol=0.03):
    ma_p, ma50 = f.ma(m), f.ma(50)
    return (f.l.rolling(5).min() <= ma_p * (1 + tol)) & (f.l.rolling(5).min() >= ma50 * 0.97)


def test_run_up_is_not_a_pullback():
    # 跳空 6% 後連漲 4 天，每天低點都離當天 10 日線 3% 以上；舊寫法拿 5 天最低點比今天的均線會算成碰到
    base = _trend()
    p = base[-1]
    closes = np.r_[base, p * 1.06 * 1.02 ** np.arange(5)]
    f = _features(closes)
    assert bool(_old_touched(f)["2330"].iloc[-1])  # 舊寫法會觸發
    assert float(closes[-1] / f.ma(20)["2330"].iloc[-1]) < 1.15  # 不是被延伸上限擋掉的
    assert not bool(pullback(f, P).entry["2330"].iloc[-1])


def test_real_pullback_still_triggers():
    # 上升趨勢中回到 10 日線、隔天收盤站上前一天高點
    base = _trend()
    p = base[-1]
    closes = np.r_[base, p * 0.985, p * 0.975, p * 0.99, p * 1.01]
    f = _features(closes)
    ma10 = f.ma(10)["2330"]
    lows = closes * 0.99
    lows[-3] = ma10.iloc[-3] * 1.01  # 那一天的低點離那一天的 10 日線 1%
    f = _features(closes, lows=lows)
    assert bool(pullback(f, P).entry["2330"].iloc[-1])


def test_extended_more_than_15pct_above_ma20_is_skipped():
    # 急漲中有一天低點下探 10 日線（逐日也算碰到），但收盤離 20 日線超過 15%
    closes = np.r_[_trend(), _trend()[-1] * 1.025 ** np.arange(1, 13)]
    f = _features(closes)
    ma10 = f.ma(10)["2330"]
    lows = closes * 0.99
    lows[-2] = ma10.iloc[-2]
    f = _features(closes, lows=lows)
    assert float(closes[-1] / f.ma(20)["2330"].iloc[-1]) > 1.15
    touch = (f.l <= f.ma(10) * 1.03)["2330"]
    assert bool(touch.iloc[-2])
    assert not bool(pullback(f, P).entry["2330"].iloc[-1])
