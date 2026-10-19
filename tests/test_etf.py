from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from twswing.backtest.etf import AccumulationRules, Bars, LeveragedRules, run_accumulation, run_leveraged
from twswing.config import Config, CostConfig

DATES = pd.Index(pd.bdate_range("2020-01-01", "2020-06-30").strftime("%Y-%m-%d"))
N = len(DATES)
CFG = Config(cost=CostConfig(sell_tax_rate=0.001))


def bars(close, one_line_days=()):
    c = pd.Series(close, index=DATES, dtype=float)
    high, low = c * 1.01, c * 0.99
    for d in one_line_days:
        high[d] = low[d] = c[d]
    return Bars(c.copy(), high, low, c, pd.Series(1000.0, index=DATES))


def series(values):
    return pd.Series(values, index=DATES, dtype=float)


def test_trend_buys_all_in_and_exits_below_ma():
    # 指數先盤整、上漲站上均線，第 80 天後跌破
    index = series([100.0] * 10 + list(np.linspace(100, 130, 70)) + list(np.linspace(130, 100, N - 80)))
    etf = bars([10.0] * N)
    rules = LeveragedRules(mode="trend", ma_days=5, stop_loss=0.30)
    res = run_leveraged(etf, index, rules, CFG, DATES[0], DATES[-1], strategy="D1")
    t = res.trades.iloc[0]
    assert t["exit_reason"] == "跌破均線"
    # 全部資金買進：成交金額接近 50 萬
    assert t["shares"] * t["exit_price"] > 495_000
    # ETF 證交稅 0.1%
    proceeds = t["shares"] * 10 * 0.999
    assert t["pnl"] == pytest.approx(proceeds * (1 - 0.001425 * 0.6 - 0.001) - t["entry_price"] * t["shares"])


def test_crossover_ignores_brief_dips_below_slow_ma():
    # D10：月線在季線之上才持有。指數上漲後收盤跌破長均線 2 天又回來，短均線仍在長均線之上，所以不賣；
    # 之後持續下跌，短均線跌破長均線才全部賣出
    up = list(np.linspace(100, 130, 60))
    index = series(up + [124.0, 124] + [130.0] * 10 + list(np.linspace(130, 90, N - 72)))
    etf = bars([10.0] * N)
    cross = LeveragedRules(mode="trend", ma_days=20, fast_ma=5, stop_loss=None)
    res = run_leveraged(etf, index, cross, CFG, DATES[0], DATES[-1])
    plain = run_leveraged(etf, index, replace(cross, fast_ma=None), CFG, DATES[0], DATES[-1])
    assert len(res.trades) == 1 and res.trades.iloc[0]["exit_date"] > DATES[72]
    assert plain.trades.iloc[0]["exit_date"] == DATES[61]  # 收盤價跌破長均線，隔天開盤就賣


# 指數上漲 70 天後急跌：第 70 天收盤 RSI(2) 超賣，第 71 天開盤買第 1 份
PULLBACK_INDEX = list(np.linspace(100, 130, 70)) + [120.0, 121, 122, 123, 124, 125, 135]
D2 = LeveragedRules(mode="pullback", ma_days=60, tranches=3, add_step=0.10, stop_loss=0.30)


def pullback_index():
    return series(PULLBACK_INDEX + [136.0] * (N - len(PULLBACK_INDEX)))


def etf_path(*values):
    head = [20.0] * 72 + list(values)
    return bars(head + [values[-1]] * (N - len(head)))


def test_pullback_adds_tranches_on_further_drops_and_waits_for_profit():
    # 第 72、74 天各再跌 10% 觸發加碼；指數第 74 天就站上 5MA，但部位虧損所以續抱，第 76 天轉為獲利才出場
    res = run_leveraged(etf_path(17.9, 17.9, 16.0, 16.0, 19.5), pullback_index(), D2, CFG, DATES[0], DATES[-1])
    t = res.trades.iloc[0]
    assert "3 份" in t["name"]
    assert (t["entry_date"], t["exit_date"], t["exit_reason"]) == (DATES[71], DATES[77], "反彈出場")
    assert t["pnl"] > 0


def test_pullback_stop_loss_on_average_cost():
    # 買 2 份後平均成本約 18.97，收盤 12 低於 70% 觸發停損
    t = run_leveraged(etf_path(17.9, 17.9, 12.0), pullback_index(), D2, CFG, DATES[0], DATES[-1]).trades.iloc[0]
    assert (t["exit_reason"], t["exit_date"]) == ("停損", DATES[75])


def test_no_stop_loss_keeps_holding():
    rules = replace(D2, stop_loss=None)
    res = run_leveraged(etf_path(17.9, 17.9, 12.0), pullback_index(), rules, CFG, DATES[0], DATES[-1])
    assert res.trades.empty
    assert "3 份" in res.open_positions["name"].iloc[0]


def test_leveraged_lock_threshold_is_twenty_percent():
    # 第 10 天收盤站上均線，第 11 天 00631L 一字線漲 15%：還沒到 ±20% 漲停，照常買進
    index = series([100.0] * 10 + [110.0] * (N - 10))
    etf = bars([10.0] * 11 + [11.5] * (N - 11), one_line_days=[DATES[11]])
    rules = LeveragedRules(mode="trend", ma_days=5)
    res = run_leveraged(etf, index, rules, CFG, DATES[0], DATES[-1])
    assert res.open_positions["entry_date"].iloc[0] == DATES[11]
    # 若用個股的 9.5% 門檻，同一天會被當成漲停買不到
    stock_like = run_leveraged(etf, index, replace(rules, limit_threshold=0.095), CFG, DATES[0], DATES[-1])
    assert stock_like.open_positions["entry_date"].iloc[0] > DATES[11]


def test_lump_sum_invests_everything_on_day_one():
    res = run_accumulation(bars([50.0] * N), AccumulationRules(mode="lump"), CFG, DATES[0], DATES[-1])
    pos = res.open_positions.iloc[0]
    assert pos["entry_date"] == DATES[0]
    assert pos["shares"] * 50 > 495_000


def test_dca_buys_one_installment_per_month():
    rules = AccumulationRules(mode="dca", installments=3)
    res = run_accumulation(bars([50.0] * N), rules, CFG, DATES[0], DATES[-1])
    # 3 期之後就不再買：持股約 50 萬的股數，現金接近 0
    shares = res.open_positions["shares"].iloc[0]
    assert shares * 50 == pytest.approx(500_000, rel=0.01)
    # 第一個月只投入三分之一
    jan_end = res.equity.index[res.equity.index.str[:7] == "2020-01"][-1]
    assert res.positions[jan_end] == 1


def test_dip_buying_deploys_reserve_on_drawdowns():
    # 前 3 個月平盤，之後跌 15%，再跌到 -25%
    close = [50.0] * 70 + [42.5] * 20 + [37.5] * (N - 90)
    rules = AccumulationRules(mode="dip", installments=4)
    res = run_accumulation(bars(close), rules, CFG, DATES[0], DATES[-1])
    dca = run_accumulation(bars(close), replace(rules, mode="dca"), CFG, DATES[0], DATES[-1])
    dip_shares = res.open_positions["shares"].iloc[0]
    dca_shares = dca.open_positions["shares"].iloc[0]
    # 逢跌加碼把一半的錢留到低點才買，同樣的錢買到更多股
    assert dip_shares > dca_shares


def test_trend_pullback_holds_one_tranche_and_adds_on_new_oversold_days():
    # 指數站上均線後持有 1 份。第一次急跌第 70、71 天連續超賣，只加碼一次；
    # 第二次急跌連跌三天，第 78 天新的一次超賣再加碼；最後一天跌破均線出場
    rise = list(np.linspace(100, 130, 70))
    dip1 = [120.0, 119.0, 125, 131, 133, 133.5]
    dip2 = [131.0, 127, 123, 134, 136]
    seq = rise + dip1 + dip2
    index = series(seq + [100.0] * (N - len(seq)))
    # 上限設 4 份：若連續超賣被重複計算就會買到 4 份
    rules = LeveragedRules(mode="trend_pullback", ma_days=60, tranches=4)
    t = run_leveraged(bars([20.0] * N), index, rules, CFG, DATES[0], DATES[-1]).trades.iloc[0]
    assert "3 份" in t["name"]
    assert t["exit_reason"] == "跌破均線"


# ---------- D4、D5：D3 加上隔夜美股規則 ----------

D3_FAST = LeveragedRules(mode="trend_pullback", ma_days=5, tranches=3)


def us_moves(**moves):
    """隔夜美股漲跌，key 為第幾個交易日，例如 d11=-0.05。"""
    s = series([0.0] * N)
    for k, v in moves.items():
        s.iloc[int(k[1:])] = v
    return s


def rising_index():
    # 前 10 天盤整，第 10 天收盤站上 5 日均線，第 11 天開盤買第 1 份
    return series([100.0] * 10 + list(np.linspace(101, 150, N - 10)))


def test_d4_requires_us_data():
    with pytest.raises(ValueError):
        run_leveraged(bars([20.0] * N), rising_index(), replace(D3_FAST, us_block=0.03), CFG, DATES[0], DATES[-1])


def test_d4_postpones_buy_while_us_drops_and_counts_the_order_once():
    etf = bars(list(np.linspace(20, 30, N)))
    base = run_leveraged(etf, rising_index(), D3_FAST, CFG, DATES[0], DATES[-1])
    assert base.open_positions.iloc[0]["entry_date"] == DATES[11]
    rules = replace(D3_FAST, us_block=0.03)
    res = run_leveraged(etf, rising_index(), rules, CFG, DATES[0], DATES[-1], us_overnight=us_moves(d11=-0.05, d12=-0.03))
    assert res.open_positions.iloc[0]["entry_date"] == DATES[13]
    assert res.events["us"] == 1
    # 跌幅沒達門檻不影響
    res = run_leveraged(etf, rising_index(), rules, CFG, DATES[0], DATES[-1], us_overnight=us_moves(d11=-0.029))
    assert res.open_positions.iloc[0]["entry_date"] == DATES[11] and res.events["us"] == 0


def test_d4_cancels_postponed_buy_when_index_falls_back_below_ma():
    index = series([100.0] * 10 + [101.0] + [95.0] * (N - 11))
    d3 = run_leveraged(bars([20.0] * N), index, D3_FAST, CFG, DATES[0], DATES[-1])
    assert len(d3.trades) == 1 and d3.trades.iloc[0]["exit_reason"] == "跌破均線"
    d4 = run_leveraged(bars([20.0] * N), index, replace(D3_FAST, us_block=0.03), CFG, DATES[0], DATES[-1],
                       us_overnight=us_moves(d11=-0.05))
    assert d4.trades.empty and d4.open_positions.empty and d4.events["us"] == 1


def test_d4_postponed_add_on_is_cancelled_by_exit_signal():
    # 沿用加碼的情境：第 70 天新一次超賣，第 71 天開盤加碼；美股從第 71 天起連跌，加碼一直被暫停
    rise = list(np.linspace(100, 130, 70))
    index = series(rise + [120.0, 119.0, 125, 131, 133, 133.5] + [100.0] * (N - 76))
    rules = LeveragedRules(mode="trend_pullback", ma_days=60, tranches=3)
    d3 = run_leveraged(bars([20.0] * N), index, rules, CFG, DATES[0], DATES[-1]).trades.iloc[0]
    assert "2 份" in d3["name"]
    us = us_moves(**{f"d{i}": -0.05 for i in range(71, N)})
    d4 = run_leveraged(bars([20.0] * N), index, replace(rules, us_block=0.03), CFG, DATES[0], DATES[-1], us_overnight=us)
    t = d4.trades.iloc[0]
    assert "1 份" in t["name"] and t["exit_reason"] == "跌破均線"
    assert d4.open_positions.empty and d4.pending["buy_amount"] == 0


def test_d5_sells_on_us_crash_and_reenters_next_day():
    rules = replace(D3_FAST, us_exit=0.04)
    res = run_leveraged(bars([20.0] * N), rising_index(), rules, CFG, DATES[0], DATES[-1],
                        us_overnight=us_moves(d30=-0.05, d40=-0.03))
    t = res.trades.iloc[0]
    assert t["exit_reason"] == "美股大跌" and t["exit_date"] == DATES[30]
    assert res.open_positions.iloc[0]["entry_date"] == DATES[31]
    assert len(res.trades) == 1 and res.events["us"] == 1


def test_d7_first_entry_buys_two_tranches_then_adds_one():
    rules = replace(D3_FAST, initial_tranches=2)
    res = run_leveraged(bars([20.0] * N), rising_index(), rules, CFG, DATES[0], DATES[-1])
    pos = res.open_positions.iloc[0]
    assert "2 份" in pos["name"] and pos["entry_date"] == DATES[11]
    assert pos["shares"] * 20 == pytest.approx(500_000 * 2 / 3, rel=0.01)
    assert res.pending["tranches_held"] == 2
    # 空手時的待買金額也是兩份
    flat = run_leveraged(bars([20.0] * N), rising_index(), rules, CFG, DATES[0], DATES[10])
    assert flat.pending["buy_amount"] == pytest.approx(500_000 * 2 / 3)
