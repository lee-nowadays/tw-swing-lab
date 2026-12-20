"""第五輪 F2：個股均線只算有成交的日子（跟網站 api.py 一樣）。稽核 synth.py T2 改寫成測試。"""

import numpy as np
import pandas as pd

from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import Features, PatternParams
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES, Book, Costs, Engine, Fixes, State
from twswing.sim.portfolios import Context, StrategyConfig
from twswing.sim.stock_strategy import StockStrategy

from synthetic import fake_universe

COLS = ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]
P = [PatternParams("breakout", trail_ma=50, max_stop=0.10, opts=(("n", 60), ("vol", 1.5)))]
N = 460
D = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2018-01-01", periods=N)]


def make(c, vols):
    rows = [("TAIEX", d, 10000, 10000, 10000, 10000, 1e9, 1e12) for d in D]
    for i, d in enumerate(D):
        v = vols.get(i, 1_000_000)
        rows.append(("A", d, c[i], c[i] * 1.005, c[i] * 0.995, c[i], v, c[i] * max(v, 1)))
    return build_panel(pd.DataFrame(rows, columns=COLS))


def exits(panel, traded_days):
    book = Book(panel)
    f = Features(panel, universe_top_n=0, ma_traded_days=traded_days)
    strat = StockStrategy(book, f, P, pd.Series(1.0, index=panel.dates), 1)
    _, trades = Engine(book, strat, Costs(), stop_mode="close").run(State(cash=500_000))
    return [(t.date, t.side, t.reason[:8]) for t in trades]


PATH = np.full(N, 100.0)
PATH[300:330] = 112.0
PATH[330:] = np.linspace(111, 104, N - 330)  # 慢慢跌破 50 日線、沒跌破 10% 停損


def test_one_zero_volume_day_no_longer_disables_trailing_exit():
    clean = make(PATH, {300: 3_000_000})
    gap = make(PATH, {300: 3_000_000, 310: 0})  # 第 310 天零成交量
    assert exits(gap, traded_days=False) != exits(clean, traded_days=False)  # 舊算法：出場延後好幾週
    old_sell = next(d for d, s, _ in exits(gap, traded_days=False) if s == "sell")
    new_sell = next(d for d, s, _ in exits(gap, traded_days=True) if s == "sell")
    clean_sell = next(d for d, s, _ in exits(clean, traded_days=True) if s == "sell")
    assert new_sell < old_sell and abs(D.index(new_sell) - D.index(clean_sell)) <= 1


def test_same_as_website_and_unchanged_without_gaps():
    prices, inst, rev, info = fake_universe(30, start="2022-01-01")
    prices.loc[prices.sample(frac=0.01, random_state=1).index, "volume"] = 0  # 隨機幾天零成交量
    panel = build_panel(prices, None, inst, rev, info)
    new, old = Features(panel), Features(panel, ma_traded_days=False)
    for n in (20, 50, 200):
        m = new.ma(n)
        for sid in panel.stocks()[:10]:
            c = panel.close[sid].dropna()
            web = c.rolling(n).mean()  # web/api.py 的算法
            assert np.allclose(m[sid].dropna().to_numpy(), web.dropna().to_numpy(), rtol=0, atol=1e-9)
            assert m[sid][panel.close[sid].isna()].isna().all()  # 沒成交的日子維持 NaN
    # 沒有零成交量的股票（只有上市前、下市後的空白）：新舊算法一模一樣
    prices, inst, rev, info = fake_universe(30, start="2022-01-01")
    panel = build_panel(prices, None, inst, rev, info)
    new, old = Features(panel), Features(panel, ma_traded_days=False)
    gapless = [s for s in panel.stocks() if panel.close[s].dropna().index.equals(
        panel.close[s].loc[panel.close[s].first_valid_index():panel.close[s].last_valid_index()].index)]
    assert len(gapless) >= 20
    for n in (20, 50, 200):
        assert np.array_equal(new.ma(n)[gapless].to_numpy(), old.ma(n)[gapless].to_numpy(), equal_nan=True)


def test_context_follows_fixes():
    prices, inst, rev, info = fake_universe(10, start="2023-01-01")
    panel = build_panel(prices, None, inst, rev, info)
    cfg = StrategyConfig.load()
    assert Context(panel, cfg, R5_FIXES).features.ma_traded_days and Fixes().ma_traded_days
    assert not Context(panel, cfg).features.ma_traded_days  # 一般路徑預設 LEGACY_FIXES（r5_recheck 判定前）
    assert not Context(panel, cfg, LEGACY_FIXES).features.ma_traded_days
