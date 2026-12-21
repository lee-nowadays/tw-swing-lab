"""第四輪 R4-U1 美股多資產 ETF 每月輪動：合成資料測試（規格 v5 第 9 節 1～57；不需網路）。

`network` 那條（假日表 vs SPY 真資料）只在 CI 有下載好的價格檔時跑：環境變數 R4_U1_PRICES_CSV。
"""

from __future__ import annotations

import ast
import json
import math
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from r4_u1_synth import make_fx, make_px, make_rf, make_tw, to_long
from twswing.research import r4_u1 as m
from twswing.research import r4_u1_calendar as ucal
from twswing.research import r4_u1_data as rd

REG, REG_SHA = m.load_registration()
THR = m.thresholds_from(REG)
BASE = m.costs_from(REG, "base")
EXE = m.exec_from(REG)
ROT = m.RotationSpec(12, 2, ["SPY", "QQQ", "TLT", "GLD"], ["SPY", "QQQ", "TLT", "GLD"], "SHY")


@pytest.fixture(scope="module")
def synth():
    px = make_px()
    cal = list(px["SPY"].index)
    return {"px": px, "cal": cal, "fx": make_fx(cal), "rf": make_rf(cal), "mkt": m.Market(px)}


@pytest.fixture(scope="module")
def full(synth):
    tw = make_tw()
    return m.run_all(REG, synth["px"], synth["fx"], synth["rf"], tw, list(tw["etf_rule"].index),
                     answer_path="/nonexistent/answer.json")


def tiny_px(days: list[str], prices: dict[str, list[float]], opens=None, highs=None, lows=None, divs=None):
    """手造小市場：每檔給收盤；開高低預設等於前收（開）與收盤（高低）。"""
    out = {}
    for t, c in prices.items():
        c = np.asarray(c, float)
        o = np.asarray(opens[t], float) if opens and t in opens else np.r_[c[0], c[:-1]]
        h = np.asarray(highs[t], float) if highs and t in highs else np.maximum(o, c)
        lo = np.asarray(lows[t], float) if lows and t in lows else np.minimum(o, c)
        dv = np.asarray(divs[t], float) if divs and t in divs else np.zeros(len(c))
        out[t] = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "adj_close": c, "volume": 1e6,
                               "dividend": dv, "split": 0.0, "capital_gain": 0.0}, index=pd.Index(days))
    return out


# ---------------------------------------------------------------- 1～4：日曆、動能、排名

def test_01_month_end_with_closures():
    cal = ucal.trading_days("2012-09-01", "2025-02-28")
    me = set(m.month_ends(cal))
    assert "2024-03-28" in me and "2024-03-29" not in cal  # 耶穌受難日 → 3 月訊號日 3-28
    assert "2012-10-29" not in cal and "2012-10-30" not in cal and "2012-10-31" in me
    assert "2018-12-05" not in cal and "2025-01-09" not in cal
    assert cal[cal.index("2024-03-28") + 1] == "2024-04-01"  # T1＝下一個有開的日子
    assert cal[cal.index("2018-12-04") + 1] == "2018-12-06"
    # 回測用 SPY 日曆推：月底在最後一天有開的日子
    cal2 = [d for d in cal if d != "2024-02-29"]
    assert "2024-02-28" in m.month_ends(cal2)


def test_02_momentum_geometric():
    cal = ucal.trading_days("2010-01-01", "2012-12-31")
    me = m.month_ends(cal)
    k = {d: i for i, d in enumerate(me)}
    tr = pd.Series(np.nan, index=cal)
    for d in cal:  # 月底對月底每月 1%（月中值不影響）
        ym = [x for x in me if x[:7] == d[:7]]
        if ym:
            tr[d] = 1.01 ** k[ym[0]] * (1.0 if d == ym[0] else 0.5)
    M = me[20]
    assert abs(m.momentum(tr, M, 12) - (1.01 ** 12 - 1)) < 1e-12


def test_03_rank_tie_order():
    R = {"SPY": 0.1, "QQQ": 0.1, "TLT": 0.1, "GLD": 0.1}
    assert m.select(R, -1.0, 2, ROT.order) == ["SPY", "QQQ"]
    R2 = {"SPY": 0.1, "QQQ": 0.2, "TLT": 0.2 + 1e-13, "GLD": 0.0}
    assert m.select(R2, -1.0, 2, ROT.order) == ["QQQ", "TLT"]  # 差 < 1e-12 算同分，照順序


def test_04_absolute_momentum_tie():
    R = {"SPY": 0.05, "QQQ": 0.03, "TLT": 0.0, "GLD": -0.1}
    assert m.select(R, 0.05, 2, ROT.order) == ["SHY", "SHY"]  # 同分拿 SHY
    assert m.select(R, 0.04, 2, ROT.order) == ["SPY", "SHY"]
    R3 = {k: 0.02 for k in R}
    assert m.select(R3, 0.02, 2, ROT.order) == ["SHY", "SHY"]


# ---------------------------------------------------------------- 5～6：偷看

def _sigs(res):
    return [(s["date"], tuple(s["targets"]), tuple(s["slots"])) for s in res.signals]


def test_05_no_lookahead_signal(synth):
    px, mkt = synth["px"], synth["mkt"]
    M = "2012-06-29"
    a = m.simulate(mkt, ROT, BASE, EXE, 30000.0, "2005-12-30", "2014-12-31")
    px2 = {t: df.copy() for t, df in px.items()}
    for t, df in px2.items():
        after = df.index > M
        for c in ("open", "high", "low", "close", "adj_close"):
            df.loc[after, c] = df.loc[after, c] * 3
    b = m.simulate(m.Market(px2), ROT, BASE, EXE, 30000.0, "2005-12-30", "2014-12-31")
    assert [s for s in _sigs(a) if s[0] <= M] == [s for s in _sigs(b) if s[0] <= M]
    assert a.curve.loc[:M].equals(b.curve.loc[:M])


def test_06_no_lookahead_execution(synth):
    px, mkt = synth["px"], synth["mkt"]
    a = m.simulate(mkt, ROT, BASE, EXE, 30000.0, "2005-12-30", "2007-12-31")
    t1 = "2006-01-03"
    px2 = {t: df.copy() for t, df in px.items()}
    for t in px2:
        if t1 in px2[t].index:
            px2[t].loc[t1, "open"] = px2[t].loc[t1, "open"] * 0.995
    b = m.simulate(m.Market(px2), ROT, BASE, EXE, 30000.0, "2005-12-30", "2007-12-31")
    assert _sigs(a)[0] == _sigs(b)[0]
    buy_a = [e for tr in a.trades for e in tr.events if e[3] == "buy" and e[0] == mkt.idx[t1]]
    buy_b = [e for tr in b.trades for e in tr.events if e[3] == "buy" and e[0] == mkt.idx[t1]]
    assert buy_a and [x[1] for x in buy_a] != [x[1] for x in buy_b]
    # 只有成交價變：股數（限價＝前收×1.01 算的，下單前就知道）兩邊相同
    assert [x[2] for x in buy_a] == [x[2] for x in buy_b]


# ---------------------------------------------------------------- 7～8、38：分格

def test_07_slots_keep_gld():
    assert m.assign_slots(["SPY", "GLD"], ["GLD", "TLT"]) == ["TLT", "GLD"]


def test_08_slots_spy_shy_to_shy_shy():
    new = m.assign_slots(["SPY", "SHY"], ["SHY", "SHY"])
    assert new == ["SHY", "SHY"] and new[1] == "SHY"  # 只有 SPY 那格換


def test_38_slots_more():
    assert m.assign_slots(["SHY", "SHY"], ["GLD", "SHY"]) == ["SHY", "GLD"]
    assert m.assign_slots(["SPY", "QQQ"], ["QQQ", "SPY"]) == ["SPY", "QQQ"]
    assert m.assign_slots([None, "TLT"], ["TLT", "SHY"]) == ["SHY", "TLT"]


# ---------------------------------------------------------------- 9～15：成交、交割、股數、手續費

def test_09_limit_buy():
    pc = 100.0
    assert m.fill_limit("buy", pc, pc * 1.02, pc * 1.03, pc * 1.005, 1.01) == pytest.approx(pc * 1.01)
    assert m.fill_limit("buy", pc, pc * 1.02, pc * 1.03, pc * 1.02, 1.01) is None
    assert m.fill_limit("buy", pc, pc * 1.0, pc * 1.03, pc * 0.99, 1.01) == pc


def test_10_limit_sell():
    pc = 100.0
    assert m.fill_limit("sell", pc, pc * 0.98, pc * 0.995, pc * 0.97, 0.99) == pytest.approx(pc * 0.99)
    assert m.fill_limit("sell", pc, pc * 0.98, pc * 0.98, pc * 0.97, 0.99) is None
    assert m.fill_limit("sell", pc, pc * 1.0, pc * 1.0, pc * 0.97, 0.99) == pc


def test_11_cancel_at_next_month_end():
    days = ucal.trading_days("2019-12-01", "2020-04-30")
    n = len(days)
    base = {t: [100.0] * n for t in ("SPY", "QQQ", "TLT", "GLD", "SHY")}
    base["SPY"] = list(100 * 1.001 ** np.arange(n))
    # GLD 每天跳空 3%（開盤、最低都 > 前收×1.01）→ 買單碰不到
    g = 100 * 1.03 ** np.arange(n)
    opens = {"GLD": np.r_[g[0], g[:-1] * 1.02]}
    lows = {"GLD": np.r_[g[0], g[:-1] * 1.02]}
    base["GLD"] = list(g)
    px = tiny_px(days, base, opens=opens, lows=lows)
    mkt = m.Market(px)
    spec = m.RotationSpec(1, 1, ["SPY", "QQQ", "TLT", "GLD"], ["SPY", "QQQ", "TLT", "GLD"], "SHY")
    res = m.simulate(mkt, spec, BASE, EXE, 30000.0, "2020-01-31", "2020-03-31")
    assert res.signals[0]["targets"] == ["GLD"]
    assert res.log["cancelled"] >= 1 and res.log["limit_delay_days"] >= 15


def test_12_settlement():
    cal = ucal.trading_days("2017-08-01", "2024-07-01")
    sch = [{"before": "2017-09-05", "days": 3}, {"before": "2024-05-28", "days": 2}, {"before": None, "days": 1}]
    assert m.settle_date(cal, "2017-09-01", sch) == "2017-09-07"
    assert m.settle_date(cal, "2017-09-05", sch) == "2017-09-07"
    assert m.settle_date(cal, "2024-05-24", sch) == "2024-05-29"
    assert m.settle_date(cal, "2024-05-28", sch) == "2024-05-29"


def test_13_same_day_cash(synth):
    exe = m.exec_from(REG, wait_settlement=False)
    res = m.simulate(synth["mkt"], ROT, BASE, exe, 30000.0, "2005-12-30", "2010-12-31")
    sells = {(tr.book, e[0]) for tr in res.trades for e in tr.events if e[3] == "sell"}
    buys = {(tr.book, e[0]) for tr in res.trades for e in tr.events if e[3] == "buy"}
    assert sells and sells <= buys  # 賣出那天開盤就買
    assert res.log["settle_wait_days"] == 0


def test_14_whole_shares():
    c = m.Costs(0.0025, 15.0, 0.0005)
    n = m.shares_for(10000, 600, c.slippage, c.commission)
    assert n == 16
    assert n * 600 * 1.0005 + c.commission(n * 600 * 1.0005) <= 10000


def test_15_min_commission():
    assert m.Costs(0.0025, 15.0, 0.0005).commission(2000) == 15.0
    assert m.Costs(0.0025, 15.0, 0.0005).commission(10000) == pytest.approx(25.0)


# ---------------------------------------------------------------- 16～19、33、35、45、47：資料、股利

def test_16_dividend_cash():
    days = ucal.trading_days("2020-01-01", "2020-03-31")
    n = len(days)
    i_ex = days.index("2020-02-10")
    dv = np.zeros(n)
    dv[i_ex] = 1.0
    px = tiny_px(days, {"SPY": [100.0] * n}, divs={"SPY": dv})
    res = m.simulate(m.Market(px), m.WeightsSpec({"SPY": 1.0}, rebalance=False), m.Costs(0.0, 0.0, 0.0), EXE,
                     10100.0, "2020-01-31", "2020-03-31")  # 股數用限價（前收×1.01）算：10100÷101＝100 股
    sh = [e for tr in res.trades for e in tr.events if e[3] == "buy"][0][2]
    assert sh == 100
    assert res.log["div_net"] == pytest.approx(70.0)
    px2 = {t: df.assign(adj_close=df["adj_close"] * 1.7) for t, df in px.items()}
    res2 = m.simulate(m.Market(px2), m.WeightsSpec({"SPY": 1.0}, rebalance=False), m.Costs(0.0, 0.0, 0.0), EXE,
                      10100.0, "2020-01-31", "2020-03-31")
    assert res.curve.equals(res2.curve)  # adj_close 不影響帳


def test_17_dividend_consistency():
    px = make_px("2010-01-04", "2016-12-30", tickers=["SPY", "TLT"])
    assert rd.check_tr_vs_adj(px, ["SPY", "TLT"], 0.5, 2) == {}
    tlt = px["TLT"].copy()
    yrs = [d for d in tlt.index if tlt.loc[d, "dividend"] > 0]
    for y in ("2011", "2012", "2013"):  # 刪三年的股利（每年刪 3 筆）
        for d in [x for x in yrs if x.startswith(y)][:3]:
            tlt.loc[d, "dividend"] = 0.0
    bad = dict(px, TLT=tlt)
    listed = rd.check_tr_vs_adj(bad, ["TLT"], 0.5, 5, abort=False)
    assert len(listed["TLT"]) == 3
    with pytest.raises(rd.DataAbort):
        rd.check_tr_vs_adj(bad, ["TLT"], 0.5, 2)


def test_18_split_assert():
    px = make_px("2010-01-04", "2010-12-31", tickers=["SPY"])
    px["SPY"].loc["2010-06-01", "split"] = 2.0
    with pytest.raises(rd.DataAbort, match="2010-06-01"):
        rd.check_splits(px)


def test_19_calendar_gap_and_tz():
    px = make_px("2010-01-04", "2010-12-31", tickers=["SPY", "TLT"])
    px["TLT"] = px["TLT"].drop("2010-05-05")
    with pytest.raises(rd.DataAbort, match="2010-05-05"):
        rd.check_calendar(px, ["TLT"])
    px2 = make_px("2010-01-04", "2010-12-31", tickers=["SPY", "TLT"])
    px2["TLT"].loc["2010-05-08"] = px2["TLT"].iloc[0]  # 週六：SPY 沒有
    px2["TLT"] = px2["TLT"].sort_index()
    with pytest.raises(rd.DataAbort):
        rd.check_calendar(px2, ["TLT"])
    naive = pd.DatetimeIndex(["2024-03-28", "2024-04-01"])
    aware = naive.tz_localize("America/New_York")
    assert rd.date_str(naive) == rd.date_str(aware) == ["2024-03-28", "2024-04-01"]


def test_33_incomplete_last_month():
    cal = ucal.trading_days("2020-10-01", "2020-12-15")
    me = m.month_ends(cal)
    assert "2020-11-30" in me and not any(d.startswith("2020-12") for d in me)


def test_35_ex_date_sell_and_buy():
    days = ucal.trading_days("2020-01-01", "2020-03-31")
    n = len(days)
    t1 = days.index("2020-02-03")  # 1 月底訊號的 T1＝除息日
    dv = np.zeros(n)
    dv[t1] = 1.0
    up = list(100 * 1.002 ** np.arange(n))
    down = list(100 * 0.998 ** np.arange(n))
    flat = [100.0] * n
    # 1 月：SPY 動能最好；2 月 T1 是 SPY 除息日 → 1 月底訊號換成 QQQ（QQQ 2 月起才漲）
    q = [100.0] * n
    for k in range(days.index("2020-01-15"), n):
        q[k] = 100 * 1.02 ** (k - days.index("2020-01-15"))
    px = tiny_px(days, {"SPY": up, "QQQ": q, "TLT": down, "GLD": down, "SHY": flat}, divs={"SPY": dv})
    spec = m.RotationSpec(1, 1, ["SPY", "QQQ", "TLT", "GLD"], ["SPY", "QQQ", "TLT", "GLD"], "SHY")
    exe = m.exec_from(REG, wait_settlement=False)
    # 12 月底先買 SPY：用 2019-12 資料
    days0 = ucal.trading_days("2019-11-01", "2020-03-31")
    n0 = len(days0)
    pre = days0.index("2020-01-02")
    def ext(x):
        return [x[0]] * pre + x
    sp = ext(up)
    sp[:pre] = list(90 * 1.003 ** np.arange(pre))
    qq = ext(q)
    dv0 = np.r_[np.zeros(pre), dv]
    px = tiny_px(days0, {"SPY": sp, "QQQ": qq, "TLT": ext(down), "GLD": ext(down), "SHY": ext(flat)},
                 divs={"SPY": dv0})
    res = m.simulate(m.Market(px), spec, m.Costs(0.0, 0.0, 0.0), exe, 10000.0, "2019-12-31", "2020-03-31")
    assert res.signals[0]["targets"] == ["SPY"] and res.signals[1]["targets"] == ["QQQ"]
    spy_sh = [e for tr in res.trades if tr.ticker == "SPY" for e in tr.events if e[3] == "buy"][0][2]
    assert res.log["div_net"] == pytest.approx(spy_sh * 0.7)  # 除息日開盤賣出仍拿股利
    # 除息日開盤買進不拿：QQQ 在除息日開盤買，給 QQQ 同日股利
    dq = np.zeros(n0)
    dq[days0.index("2020-02-03")] = 1.0
    px2 = tiny_px(days0, {"SPY": sp, "QQQ": qq, "TLT": ext(down), "GLD": ext(down), "SHY": ext(flat)},
                  divs={"QQQ": dq})
    res2 = m.simulate(m.Market(px2), spec, m.Costs(0.0, 0.0, 0.0), exe, 10000.0, "2019-12-31", "2020-03-31")
    assert res2.log["div_net"] == 0.0
    assert m.dividend_owner(days0, "2020-02-03") == "2020-01-31"


def test_45_capital_gains_and_duplicates():
    px = make_px("2010-01-04", "2010-12-31", tickers=["SPY"])
    px["SPY"].loc["2010-06-01", "capital_gain"] = 0.3
    with pytest.raises(rd.DataAbort, match="Capital Gains"):
        rd.check_capital_gains(px)
    long = to_long(make_px("2010-01-04", "2010-12-31", tickers=["TLT"]))
    d = long[long["dividend"] > 0].iloc[[0]]
    with pytest.raises(rd.DataAbort, match="重複"):
        rd.check_duplicate_dividends(pd.concat([long, d]))


def test_47_total_return_by_hand():
    close = pd.Series([10.0, 10.5, 10.2], index=["a", "b", "c"])
    div = pd.Series([0.0, 0.0, 0.3], index=close.index)
    tr = m.total_return(close, div)
    assert tr.iloc[1] == pytest.approx(1.05) and tr.iloc[2] == pytest.approx(1.05 * (10.5 / 10.5))
    assert tr.iloc[2] == pytest.approx(1.05 * (10.2 + 0.3) / 10.5, abs=1e-15)


# ---------------------------------------------------------------- 20～23、46：閒置現金、基準、匯率、樣本外

def test_20_idle_cash():
    c = m.Costs(0.0025, 15.0, 0.0005)
    assert not m.idle_topup(1400, 100, c, EXE)
    assert m.idle_topup(1600, 100, c, EXE)
    assert not m.idle_topup(1600, 1590, c, EXE)  # 不夠一股＋手續費


def test_21_6040_rebalance_band():
    days = ucal.trading_days("2015-11-01", "2019-03-31")
    n = len(days)
    px = tiny_px(days, {"SPY": list(100 * 1.0008 ** np.arange(n)), "IEF": [100.0] * n})
    spec = m.WeightsSpec({"SPY": 0.6, "IEF": 0.4}, 0.01)
    res = m.simulate(m.Market(px), spec, BASE, EXE, 100000.0, "2015-11-30", "2019-02-28")
    reb = [s["date"] for s in res.signals if s.get("rebalance")]
    assert reb == ["2016-12-30", "2017-12-29", "2018-12-31"]  # 2015-12 偏離還 < 1pp
    px2 = tiny_px(days, {"SPY": [100.0] * n, "IEF": [100.0] * n})
    res2 = m.simulate(m.Market(px2), spec, BASE, EXE, 100000.0, "2015-11-30", "2019-02-28")
    assert [s for s in res2.signals if s.get("rebalance")] == []


def test_22_fx_gap_and_conversion():
    fx = pd.Series([30.0, 31.0], index=["2005-12-28", "2005-12-29"])
    usd = m.capital_usd(REG, fx, "2005-12-30")  # 12-30 缺 → 用 12-29
    assert usd == pytest.approx(1_000_000 / 31.0 * (1 - 0.001))


def test_23_oos_two_kinds(synth):
    mkt, rf = synth["mkt"], synth["rf"]
    cut = m.simulate(mkt, ROT, BASE, EXE, 30000.0, "2005-12-30")
    fresh = m.simulate(mkt, ROT, BASE, EXE, 30000.0, "2021-12-31")
    c1, _, _ = m.seg_curve(cut.curve, mkt, "2022-01-03", mkt.last_full_month_end())
    c2, _, _ = m.seg_curve(fresh.curve, mkt, "2022-01-03", mkt.last_full_month_end())
    assert c1.index[0] == c2.index[0] == "2021-12-31"
    assert (c2 / c2.iloc[0]).iloc[0] == 1.0
    assert c2.loc["2022-01-03"] < c2.iloc[0]  # 新資金第一天有建倉成本


def test_46_benchmark_dividend_tax():
    days = ucal.trading_days("2015-11-01", "2016-06-30")
    n = len(days)
    dv = np.zeros(n)
    for k in range(1, n):
        if days[k][:7] != days[k - 1][:7]:
            dv[k] = 0.3
    px = tiny_px(days, {"SPY": [100.0] * n, "IEF": [100.0] * n, "QQQ": [100.0] * n, "TLT": [100.0] * n,
                        "GLD": [100.0] * n}, divs={"IEF": dv, "TLT": dv})
    for spec in (m.WeightsSpec({"SPY": 0.6, "IEF": 0.4}), m.WeightsSpec({k: 0.25 for k in ("SPY", "QQQ", "TLT", "GLD")})):
        res = m.simulate(m.Market(px), spec, BASE, EXE, 100000.0, "2015-11-30")
        gross = res.log["div_withheld"] + res.log["div_net"]
        assert gross > 0 and res.log["div_withheld"] == pytest.approx(0.3 * gross)


# ---------------------------------------------------------------- 24、26、27：登記、決定性、凍結

def test_24_grid_from_registration(full):
    assert len(full["main"].grid) == 4
    assert REG["grid"]["main"] == [12, 2]
    assert set(full["main"].grid) == {"6,1", "6,2", "12,1", "12,2"}
    assert all(np.isfinite(v["is"]["excess_sharpe"]) for v in full["main"].grid.values())


def test_26_deterministic(synth):
    a = m.simulate(synth["mkt"], ROT, BASE, EXE, 30000.0, "2005-12-30")
    b = m.simulate(synth["mkt"], ROT, BASE, EXE, 30000.0, "2005-12-30")
    assert a.curve.to_numpy().tobytes() == b.curve.to_numpy().tobytes()
    assert json.dumps(m.json_safe(a.log)) == json.dumps(m.json_safe(b.log))


def test_27_freeze(tmp_path):
    out = tmp_path / "r4_u1.json"
    m.check_frozen(REG_SHA, out)  # 正常
    assert REG_SHA == m.REG_SHA256
    with pytest.raises(m.Refuse, match="sha256"):
        m.check_frozen("0" * 64, out)
    out.write_text("{}")
    with pytest.raises(m.Refuse, match="已經存在"):
        m.check_frozen(REG_SHA, out)
    assert m.main(["--out", str(out), "--prices-csv", "x", "--fx-csv", "y", "--rf-csv", "z"]) == 3


# ---------------------------------------------------------------- 28：手算對帳

def test_28_hand_reconciliation():
    """N＝1、L＝1、2 檔、3 個月：12 月底訊號買 SPY；1 月底換 QQQ；2 月底不動。"""
    days = ucal.trading_days("2019-11-01", "2020-03-31")
    n = len(days)
    i = {d: k for k, d in enumerate(days)}
    spy = np.array([100.0 + 0.1 * k for k in range(n)])
    qqq = np.full(n, 50.0)
    for k in range(i["2020-01-02"], n):
        qqq[k] = 50.0 + 0.5 * (k - i["2020-01-02"])
    flat = [100.0] * n
    down = list(100 * 0.999 ** np.arange(n))
    px = tiny_px(days, {"SPY": spy, "QQQ": qqq, "TLT": down, "GLD": down, "SHY": flat})
    spec = m.RotationSpec(1, 1, ["SPY", "QQQ", "TLT", "GLD"], ["SPY", "QQQ", "TLT", "GLD"], "SHY")
    c = m.Costs(0.0025, 15.0, 0.0005)
    exe = m.exec_from(REG)
    res = m.simulate(m.Market(px), spec, c, exe, 20000.0, "2019-12-31", "2020-03-31")
    assert [s["targets"] for s in res.signals] == [["SPY"], ["QQQ"], ["QQQ"]]
    # 手算：T1 2020-01-02 開盤＝前收（tiny_px 的開盤＝前收）≤ 限價 → 開盤價
    cash = 20000.0
    p_b = spy[i["2020-01-02"] - 1] * 1.0005
    lim = spy[i["2020-01-02"] - 1] * 1.01 * 1.0005
    nsh = math.floor(cash / lim)
    while nsh * lim + max(15, nsh * lim * 0.0025) > cash:
        nsh -= 1
    cash -= nsh * p_b + max(15, nsh * p_b * 0.0025)
    # 2 月 T1（2020-02-03）開盤賣 SPY
    p_s = spy[i["2020-02-03"] - 1] * (1 - 0.0005)
    proceeds = nsh * p_s - max(15, nsh * p_s * 0.0025)
    # T+2（2020-02-05）開盤買 QQQ
    d_b = "2020-02-05"
    cash += proceeds
    lim_q = qqq[i[d_b] - 1] * 1.01 * 1.0005
    nq = math.floor(cash / lim_q)
    while nq * lim_q + max(15, nq * lim_q * 0.0025) > cash:
        nq -= 1
    pq = qqq[i[d_b] - 1] * 1.0005
    cash -= nq * pq + max(15, nq * pq * 0.0025)
    want = nq * qqq[i["2020-03-31"]] + cash
    assert abs(res.curve.loc["2020-03-31"] - want) < 1e-9
    assert res.log["settle_wait_days"] == 2


# ---------------------------------------------------------------- 25、29～31、40、41、44、48～52：判定

def M_(cagr=0.08, mdd=-0.2, sh=0.6, num=0.06, pf=1.5, closed=50):
    return {"cagr": cagr, "mdd": mdd, "excess_sharpe": sh, "excess_num": num, "ratio": cagr / abs(mdd),
            "pf": pf, "closed_trades": closed}


def base_main(**kw) -> m.MainMetrics:
    b = {"6040": M_(0.06, -0.25, 0.5, 0.05), "ew4": M_(0.06, -0.25, 0.5, 0.05), "shy": M_(0.01, -0.03, 0.1, 0.001)}
    half = lambda: {"strategy": M_(closed=20), **{k: dict(v) for k, v in b.items()}}  # noqa: E731
    d = dict(is_={"strategy": M_(), **b}, halves=[half(), half()],
             stress_is={"strategy": M_(), "6040": b["6040"], "ew4": b["ew4"]},
             oos={"fresh": {"strategy": M_(), "6040": b["6040"]}, "cut": {"strategy": M_(), "6040": b["6040"]}},
             grid={k: {"is": M_(sh=s), "halves": [M_(closed=20), M_(closed=20)]}
                   for k, s in (("6,1", 0.9), ("6,2", 0.8), ("12,1", 0.7), ("12,2", 0.6))},
             d9a={"corr": 0.1}, account={"after": M_(0.07, -0.2, 0.6, 0.05), "current": M_(0.06, -0.19, 0.5, 0.04),
                                          "is_assumption": True})
    d.update(kw)
    return m.MainMetrics(**d)


def test_25_boundaries():
    ev = m.evaluate(base_main(), THR)
    assert ev["status"] == "模擬實驗" and ev["D6"]["median"] == "12,1"  # 第 3 名
    # D1 剛好等於 → 過；D2 剛好等於 ×1.10 → 過
    st = M_(sh=0.5)
    st["ratio"] = 0.24 * 1.10
    main = base_main(is_={"strategy": st, "6040": M_(0.06, -0.25, 0.5, 0.05), "ew4": M_(0.06, -0.25, 0.5, 0.05),
                          "shy": M_(0.01, -0.03, 0.1, 0.001)})
    ev = m.evaluate(main, THR)
    assert ev["D1"]["pass"] and ev["D2"]["pass"]
    # D3 剛好等於 → 過
    st2 = M_(mdd=-0.25)
    st2["ratio"] = 1.0
    ev = m.evaluate(base_main(is_={**base_main().is_, "strategy": st2}), THR)
    assert ev["D3"]["pass"]
    # D4(a) 剛好 SHY＋2pp → 不過（嚴格大於）
    h = base_main().halves
    h0 = {**h[0], "strategy": M_(cagr=0.03, closed=20)}
    ev = m.evaluate(base_main(halves=[h0, h[1]]), THR)
    assert not ev["D4"]["detail"][0]["a"]
    # D5：40 筆、15 筆、PF 1.2 剛好 → 過；39 → 不過
    st5 = M_(pf=1.2, closed=40)
    hh = [{**x, "strategy": M_(closed=15)} for x in base_main().halves]
    assert m.evaluate(base_main(is_={**base_main().is_, "strategy": st5}, halves=hh), THR)["D5"]["pass"]
    st6 = M_(pf=1.2, closed=39)
    assert not m.evaluate(base_main(is_={**base_main().is_, "strategy": st6}), THR)["D5"]["pass"]
    # D7 PF 1.05 剛好 → 過
    s7 = dict(base_main().stress_is, strategy=M_(pf=1.05))
    assert m.evaluate(base_main(stress_is=s7), THR)["D7"]["pass"]
    # D9(a)：相關剛好 0.7 → 要比；平手不算贏
    q = M_()
    ev = m.evaluate(base_main(d9a={"corr": 0.7, "qqq200_is": q, "qqq200_halves": [M_(), M_()]}), THR)
    assert ev["D9a"]["wins"] is not None and not ev["D9a"]["pass"]
    # D9(b) 跌幅剛好深 3pp → 過；深 3.01pp → 不過（配置是使用者回答的才擋）
    acc = {"after": M_(0.07, -0.22, 0.6, 0.05), "current": M_(0.06, -0.19, 0.5, 0.04), "is_assumption": False}
    ev = m.evaluate(base_main(account=acc), THR)
    assert ev["D9b"]["pass"] and ev["D9b"]["gating"]
    acc2 = dict(acc, after=M_(0.07, -0.2201, 0.6, 0.05))
    ev = m.evaluate(base_main(account=acc2), THR)
    assert not ev["D9b"]["pass"] and ev["status"] == "移除"
    # D10（登記修訂 1）：不管帳戶跌多深、S_U1 多大，進模擬一律只報告
    ev = m.evaluate(base_main(account=dict(acc, after=M_(0.07, -0.9, 0.6, 0.05)), d10_s_u1={"S_U1": 5.0}), THR)
    assert ev["D10"]["gating"] is False and ev["D10"]["pass"] is None and ev["D10"]["s_u1"] == {"S_U1": 5.0}


def test_29_excess_sharpe_zero():
    days = ucal.trading_days("2020-01-01", "2020-12-31")
    if len(days) % 2 == 0:  # 報酬個數（天數−1）要偶數
        days = days[1:]
    rf_y = pd.Series(2.0, index=["2019-12-31"] + days)
    rf = m.rf_daily(days, rf_y)
    sd = 0.015 / math.sqrt(250)
    r = rf + np.array([sd if k % 2 == 0 else -sd for k in range(len(rf))])
    sh, _ = m.excess_sharpe(r, rf)
    raw = float(np.mean(r) / np.std(r, ddof=1) * math.sqrt(250))
    assert abs(sh) < 1e-9 and raw > 1
    # 用它當策略不過 D1（基準超額 Sharpe > 0）
    ev = m.evaluate(base_main(is_={**base_main().is_, "strategy": M_(sh=sh, num=0.0)}), THR)
    assert not ev["D1"]["pass"]


def test_30_d8_edges():
    b = M_(0.06, -0.25, 0.5, 0.05)
    ok = M_(cagr=0.03, mdd=-0.30, sh=0.25, num=0.01)
    ok["ratio"] = b["ratio"] * 0.5
    ok["pf"] = 1.1
    ev = m.evaluate(base_main(oos={"fresh": {"strategy": ok, "6040": b}, "cut": {"strategy": ok, "6040": b}}), THR)
    assert ev["D8"]["pass"]
    for k, bad in (("pf", 1.0999), ("cagr", 0.0299), ("excess_sharpe", 0.2499), ("ratio", b["ratio"] * 0.5 - 1e-6),
                   ("mdd", -0.3001)):
        s = dict(ok, **{k: bad})
        ev = m.evaluate(base_main(oos={"fresh": {"strategy": s, "6040": b}, "cut": {"strategy": ok, "6040": b}}), THR)
        assert not ev["D8"]["pass"], k
    # 基準 ≤ 0 分支：(b) 年化、(c)(d) 比分子
    bn = M_(-0.05, -0.25, -0.4, -0.04)
    s = M_(-0.05, -0.40, -0.3, -0.04, pf=1.2)
    ev = m.evaluate(base_main(oos={"fresh": {"strategy": s, "6040": bn}, "cut": {"strategy": s, "6040": bn}}), THR)
    assert ev["D8"]["detail"]["fresh"]["b"] and ev["D8"]["detail"]["fresh"]["c"] and ev["D8"]["detail"]["fresh"]["d"]
    s2 = dict(s, cagr=-0.0501, excess_num=-0.0401)
    s2["ratio"] = s2["cagr"] / 0.4
    ev = m.evaluate(base_main(oos={"fresh": {"strategy": s2, "6040": bn}, "cut": {"strategy": s, "6040": bn}}), THR)
    d = ev["D8"]["detail"]["fresh"]
    assert not d["b"] and not d["c"] and not d["d"]
    s3 = dict(ok, pf=None)
    ev = m.evaluate(base_main(oos={"fresh": {"strategy": s3, "6040": b}, "cut": {"strategy": ok, "6040": b}}), THR)
    assert not ev["D8"]["pass"]


def test_31_d4c_one_half_loses():
    h = base_main().halves
    h1 = {**h[1], "strategy": M_(sh=0.49, closed=20)}
    ev = m.evaluate(base_main(halves=[h[0], h1]), THR)
    assert ev["D4"]["detail"][0]["c"] and not ev["D4"]["detail"][1]["c"] and not ev["D4"]["pass"]


def test_40_only_main_version(full):
    with pytest.raises(TypeError):
        m.evaluate(full["report"], THR)
    with pytest.raises(TypeError):
        m.evaluate({"is_": {}}, THR)
    a = m.evaluate(full["main"], THR)
    rep = full["report"].data
    rep["sensitivities"]["ideal"]["is"]["excess_sharpe"] = 99.0
    rep["sensitivities"]["same_day_cash"]["is"]["excess_sharpe"] = -99.0
    assert m.evaluate(full["main"], THR) == a


def test_41_no_threshold_literals():
    src = Path(m.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = {"_d1_to_d5", "evaluate", "ratio_pass", "ratio_pass_max", "thr_rank", "thr_neighbors"}
    found = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            for x in ast.walk(node):
                if isinstance(x, ast.Constant) and isinstance(x.value, (int, float)) and not isinstance(x.value, bool):
                    if x.value not in (0, 1):
                        found.append((node.name, x.value))
    assert found == []


def test_44_unrounded():
    a = M_(sh=0.504)
    b = M_(sh=0.500)
    base = base_main().is_
    assert m.evaluate(base_main(is_={**base, "6040": dict(base["6040"], excess_sharpe=0.502),
                                     "strategy": a}), THR)["D1"]["pass"]
    assert not m.evaluate(base_main(is_={**base, "6040": dict(base["6040"], excess_sharpe=0.502),
                                         "strategy": b}), THR)["D1"]["pass"]


def test_48_ratio_rule_sharpe():
    assert m.ratio_pass(-0.4, -0.02, -0.15, -0.03, 1.0)
    assert not m.ratio_pass(-0.15, -0.03, -0.4, -0.02, 1.0)
    assert not (-0.4 >= -0.15)  # 直接比比值會得到相反結果


def test_49_ratio_rule_calmar():
    assert m.ratio_pass(-0.4, -0.02, -0.25, -0.05, 1.10)
    assert not m.ratio_pass(-0.25, -0.05, -0.4, -0.02, 1.10)


def test_50_ratio_rule_max():
    assert m.ratio_pass_max(0.2, 0.01, (-0.1, -0.01), (0.2, 0.02), 1.0)
    assert not m.ratio_pass_max(0.19, 0.5, (-0.1, -0.01), (0.2, 0.02), 1.0)
    # 兩個都 ≤ 0：比兩者分子較大的，D2 不乘 1.10
    assert m.ratio_pass_max(-0.5, -0.01, (-0.1, -0.02), (-0.2, -0.01), 1.10)
    assert not m.ratio_pass_max(-0.01, -0.011, (-0.1, -0.02), (-0.2, -0.01), 1.10)


def test_51_zero_denominator():
    with pytest.raises(m.ZeroDenominator):
        m.excess_sharpe(np.full(10, 0.001), np.full(10, 0.001))
    with pytest.raises(m.ZeroDenominator):
        m.ratio_pass(float("nan"), 0.1, 0.2, 0.1, 1.0)
    c = pd.Series([1.0, 1.01, 1.02], index=["2020-01-02", "2020-01-03", "2020-01-06"])
    assert math.isnan(m.curve_metrics(c, pd.Series(0.0, index=["2020-01-01"]))["ratio"])


def test_52_pf_edges():
    assert m.pf_value([1.0, 2.0]) == math.inf
    assert m.pf_value([]) is None and m.pf_value([0.0, 0.0]) is None
    ev = m.evaluate(base_main(is_={**base_main().is_, "strategy": M_(pf=None)}), THR)
    assert not ev["D5"]["pass"]
    ev = m.evaluate(base_main(is_={**base_main().is_, "strategy": M_(pf=math.inf)}), THR)
    assert ev["D5"]["pass"]
    s7 = dict(base_main().stress_is, strategy=M_(pf=None))
    assert not m.evaluate(base_main(stress_is=s7), THR)["D7"]["pass"]


# ---------------------------------------------------------------- 39、53：交易、PF 段切法

def _mk_res(trades, cal):
    return m.SimResult(pd.Series(dtype=float), trades, {}, {}, [], pd.Series(dtype=float))


def test_39_trade_definition():
    days = ucal.trading_days("2020-01-01", "2020-06-30")
    n = len(days)
    px = tiny_px(days, {"SPY": [100.0] * n, "SHY": [100.0] * n})
    mkt = m.Market(px)
    c = m.Costs(0.0, 0.0, 0.0)
    t1 = m.Trade(0, "SPY", [(5, -1000.0, 10, "buy"), (30, 7.0, 0, "div"), (70, 1100.0, -10, "sell")], 70)
    t2 = m.Trade(0, "SHY", [(71, -1000.0, 10, "buy"), (90, 1200.0, -10, "sell")], 90)
    pnls, closed = m.segment_trades(_mk_res([t1, t2], days), mkt, c, 1, n - 1)
    assert pnls == [pytest.approx(107.0)] and closed == 1  # SHY 不算；跨多月一筆；含稅後股利


def test_53_held_at_start_and_open_at_end():
    days = ucal.trading_days("2013-10-01", "2022-03-31")
    n = len(days)
    i = {d: k for k, d in enumerate(days)}
    close = np.full(n, 100.0)
    close[i["2013-12-31"]] = 120.0
    close[i["2021-12-31"]] = 130.0
    close[i["2014-06-30"]] = 90.0
    px = tiny_px(days, {"SPY": close, "SHY": [100.0] * n})
    mkt = m.Market(px)
    c = m.Costs(0.0025, 15.0, 0.0005)
    # (1) 段末浮虧：2014-06-30 收盤 90，持有 10 股（成本 1000）
    t = m.Trade(0, "SPY", [(i["2014-02-03"], -1000.0, 10, "buy")], None)
    pnls, closed = m.segment_trades(_mk_res([t], days), mkt, c, i["2014-01-02"], i["2014-06-30"])
    v = 10 * 90 * (1 - 0.0005)
    assert pnls == [pytest.approx(v - max(15, v * 0.0025) - 1000.0)] and closed == 0
    # (2) 2013 買、2014 賣：兩段相加＝整筆損益減一次賣出成本
    sell_net = 1300.0
    t2 = m.Trade(0, "SPY", [(i["2013-11-01"], -1000.0, 10, "buy"), (i["2014-03-03"], sell_net, -10, "sell")],
                 i["2014-03-03"])
    r = _mk_res([t2], days)
    p1, c1 = m.segment_trades(r, mkt, c, i["2013-10-01"], i["2013-12-31"])
    p2, c2 = m.segment_trades(r, mkt, c, i["2014-01-02"], i["2014-12-31"])
    v1 = 10 * 120 * (1 - 0.0005)
    sell_cost = 10 * 120 - (v1 - max(15, v1 * 0.0025))
    assert p1[0] == pytest.approx(v1 - max(15, v1 * 0.0025) - 1000.0) and c1 == 0
    assert p2[0] == pytest.approx(sell_net - 1200.0) and c2 == 1
    assert p1[0] + p2[0] == pytest.approx((sell_net - 1000.0) - sell_cost)
    # (3) 2021 年底持有、2022 才賣：一路跑切的 PF 只含 2021-12-31 收盤之後
    t3 = m.Trade(0, "SPY", [(i["2021-06-01"], -500.0, 10, "buy"), (i["2022-02-01"], 1250.0, -10, "sell")],
                 i["2022-02-01"])
    p3, c3 = m.segment_trades(_mk_res([t3], days), mkt, c, i["2022-01-03"], n - 1)
    assert p3 == [pytest.approx(1250.0 - 1300.0)] and c3 == 1


# ---------------------------------------------------------------- 32、54：前瞻、E10

def test_32_forward_windows():
    me = m.month_ends(ucal.trading_days("2005-12-01", "2022-01-31"))
    me = [d for d in me if d >= "2005-12-30"]
    rng = np.random.default_rng(3)
    nav = pd.Series(np.cumprod(np.r_[1.0, 1 + rng.normal(0.005, 0.03, len(me) - 1)]), index=me)
    w = m.rolling_windows(nav, "2005-12-30", "2020-12-31", REG["forward"]["experiment_months"])
    assert len(w) == 181 == REG["forward"]["windows"]["count"]
    assert REG["forward"]["experiment_months"] == 12
    p = float(np.percentile(w, 10, method="linear"))
    assert m.forward_check(p, w, 10, "linear")["pass"]
    assert not m.forward_check(p - 1e-12, w, 10, "linear")["pass"]
    diff = [a - b for a, b in zip(w, list(reversed(w)))]
    assert m.forward_check(float(np.percentile(diff, 10, method="linear")), diff, 10, "linear")["pass"]
    others = [float(np.percentile(w, 10, method=k)) for k in ("lower", "higher", "nearest", "hazen", "weibull")]
    assert any(abs(o - p) > 1e-12 for o in others)
    # 181 窗時 linear 的位置剛好是第 19 小（整數）；hazen 落在第 18、19 小之間 → 介於兩者的前瞻值結果不同
    ph = float(np.percentile(w, 10, method="hazen"))
    assert ph < p
    mid = (p + ph) / 2
    assert not m.forward_check(mid, w, 10, "linear")["pass"] and m.forward_check(mid, w, 10, "hazen")["pass"]


def test_54_e10_pf():
    cfg = REG["forward"]["e10"]
    nav = pd.Series([1.0, 1.01, 1.02], index=["a", "b", "c"])
    r = m.e10(nav, nav, nav, -0.2, [1.0, -2.0, 0.5, -0.5], 4, cfg)
    assert r["pf"]["judged"] is False and not r["pf_trigger"]
    r = m.e10(nav, nav, nav, -0.2, [0.9, -1.0, 0.0, 0.0, 0.0], 5, cfg)
    assert r["pf"]["judged"] and r["pf_trigger"] and r["remove"]


def test_e10_lag_and_dd():
    cfg = REG["forward"]["e10"]
    idx = [f"m{k}" for k in range(8)]
    a = pd.Series([1.0, 0.9, 0.84, 0.84, 0.84, 0.84, 0.84, 0.84], index=idx)
    b = pd.Series([1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0], index=idx)
    r = m.e10(a, a, b, -0.2, [], 0, cfg)
    assert r["lag_months"] == 6 and r["lag_trigger"]
    assert r["dd"] == pytest.approx(-0.16) and not r["dd_trigger"]
    assert m.e10(a, a, b, -0.1, [], 0, cfg)["dd_trigger"]


# ---------------------------------------------------------------- 登記修訂 2：forward.e10 跌幅那條、D10 最深加全期段

def test_e10_registration_amendment2():
    e = REG["forward"]["e10"]
    assert list(e)[-3:] == ["backtest_mdd", "dd_rule", "amendment"] and e["dd_mult"] == 1.5
    assert "thresholds.D10.s_u1.mdd_deepest" in e["backtest_mdd"] and "evaluation.D10.s_u1.u1.mdd_deepest" in e["backtest_mdd"]
    assert "每個交易日收盤" in e["dd_rule"] and "相等不觸發" in e["dd_rule"]
    assert e["amendment"]["number"] == 2 and e["amendment"]["original_registration"] == "d6914a9"
    assert "一路跑全期（2005-12-30～最後完整月底）四段" in REG["thresholds"]["D10"]["s_u1"]["mdd_deepest"]
    assert m.MDD_SEGMENTS == ("is", "oos_cut", "oos_fresh", "full")
    # 修訂 2 補正：floor、freeze 也是四段；整份登記不再出現「三段」
    s = REG["thresholds"]["D10"]["s_u1"]
    assert "最大跌幅照 mdd_deepest 四段取最深" in s["floor"] and "三段" not in s["floor"]
    assert "U1、SPY、QQQ 的最大跌幅（四段和最深）" in s["freeze"] and "三段" not in s["freeze"]
    assert "三段" not in m.REG_PATH.read_text(encoding="utf-8")


def test_e10_dd_uses_daily_close():
    """修訂 2：前瞻跌幅用每個交易日收盤；月中跌深、月底拉回也要算到。"""
    cfg = REG["forward"]["e10"]
    days = ["2027-01-29", "2027-02-10", "2027-02-26", "2027-03-15", "2027-03-31"]
    daily = pd.Series([1.0, 0.60, 0.95, 0.97, 1.0], index=days)
    me = daily.loc[["2027-01-29", "2027-02-26", "2027-03-31"]]
    r = m.e10(daily, me, me, -0.2, [], 0, cfg)
    assert r["dd"] == pytest.approx(-0.40) and r["dd_trigger"] and r["remove"]  # 只看月底是 −5%，不會觸發
    assert r["dd_freq"] == "daily_close" and r["dd_limit"] == pytest.approx(-0.30)
    # 月底淨值跟日淨值在月底那天對不上、日淨值點數比月底淨值少、backtest_mdd 不是負數 → 拒絕
    # （把月底淨值同時當日淨值傳進來擋不住，要由呼叫端用交易日曆核對，見分析師 adv2-amend2-review.md 第 3 節）
    with pytest.raises(ValueError, match="對不上"):
        m.e10(daily, me * 1.01, me, -0.2, [], 0, cfg)
    with pytest.raises(ValueError, match="每個交易日"):
        m.e10(me.iloc[:2], me, me, -0.2, [], 0, cfg)
    with pytest.raises(ValueError, match="負數"):
        m.e10(daily, me, me, 0.2, [], 0, cfg)


def test_e10_lag_uses_month_end_not_daily():
    """登記 lag_rule「連續 6 個月底」：落後 60/40 那條用月底淨值，不是日淨值（分析師 adv2-amend2-review.md N1）。
    日淨值≠月底淨值：每個月底落後 16 個百分點，月中拉回不落後；用月底 → 連 6 個月觸發，用日淨值 → 每天重設、不觸發。"""
    cfg = REG["forward"]["e10"]
    me_days = ["2027-01-29", "2027-02-26", "2027-03-31", "2027-04-30", "2027-05-28", "2027-06-30", "2027-07-30"]
    mid_days = ["2027-02-12", "2027-03-15", "2027-04-15", "2027-05-14", "2027-06-15", "2027-07-15"]
    daily = pd.Series({me_days[0]: 1.0, **{d: 1.0 for d in mid_days}, **{d: 0.84 for d in me_days[1:]}}).sort_index()
    me = daily.loc[me_days]
    b = pd.Series(1.0, index=me_days)
    assert len(daily) > len(me) and not daily.equals(me)
    r = m.e10(daily, me, b, -0.2, [], 0, cfg)
    assert r["lag_months"] == 6 and r["lag_trigger"] and r["remove"]
    assert r["dd"] == pytest.approx(-0.16) and not r["dd_trigger"]
    # 對照：只差最後一個月底不落後 → 5 個月，不觸發
    me5 = me.copy()
    me5.iloc[-1] = 1.0
    daily5 = daily.copy()
    daily5.loc[me_days[-1]] = 1.0
    r5 = m.e10(daily5, me5, b, -0.2, [], 0, cfg)
    assert r5["lag_months"] == 5 and not r5["lag_trigger"] and not r5["remove"]


def test_e10_dd_equal_does_not_trigger():
    """修訂 2：前瞻跌幅 < 1.5 × backtest_mdd（嚴格更深）才移除；剛好相等不觸發。"""
    cfg = REG["forward"]["e10"]
    days = ["d0", "d1", "d2"]
    nav = pd.Series([1.0, 0.625, 0.7], index=days)  # 跌幅剛好 −37.5%＝1.5 × −25%（二進位精確）
    r = m.e10(nav, nav, nav, -0.25, [], 0, cfg)
    assert r["dd"] == -0.375 and r["dd_limit"] == -0.375 and not r["dd_trigger"] and not r["remove"]
    nav2 = pd.Series([1.0, 0.6249, 0.7], index=days)
    assert m.e10(nav2, nav2, nav2, -0.25, [], 0, cfg)["dd_trigger"]


def test_e10_backtest_mdd_from_s_u1(full):
    """修訂 2：backtest_mdd＝evaluation.D10.s_u1.u1.mdd_deepest（四段最深，和 S_U1 同一個數），不是樣本內。"""
    s = full["evaluation"]["D10"]["s_u1"]["u1"]
    assert m.backtest_mdd_from(full) == s["mdd_deepest"] == min(s["mdd"].values())
    fr = full["forward_reference"]
    assert fr["backtest_mdd"] == s["mdd_deepest"] and fr["dd_mult"] == 1.5 and fr["dd_freq"] == "daily_close"
    assert "is_mdd_main" not in fr
    fake = {"evaluation": {"D10": {"s_u1": {"u1": {"mdd_deepest": -0.33, "mdd": {"is": -0.1}}}}}}
    assert m.backtest_mdd_from(fake) == -0.33


# ---------------------------------------------------------------- 34、55：假日表、臨時停市

def test_34_holiday_rules():
    for d in ("2010-12-31", "2021-12-31", "2027-12-31"):
        assert ucal.is_open(d) and ucal.is_month_end(d)
    assert not ucal.is_open("2027-06-18")  # 六月節週六 → 週五休
    assert ucal.is_open("2021-06-18")  # 2022 之前沒有六月節
    assert not ucal.is_open("2022-06-20")  # 週日 → 週一休
    assert not ucal.is_open("2026-07-03") and not ucal.is_open("2021-12-24")
    days = ucal.trading_days("2006-01-01", "2028-12-31")
    want_closed = {"2006-04-14", "2007-01-02", "2012-10-29", "2012-10-30", "2018-12-05", "2025-01-09",
                   "2016-12-26", "2017-01-02", "2028-06-19", "2023-06-19", "2008-01-21", "2015-11-26"}
    assert not (want_closed & set(days))
    assert len([d for d in days if d.startswith("2019")]) == 252


def test_55_unexpected_closure():
    spy = set(ucal.trading_days("2018-11-01", "2018-12-31")) - {"2018-11-30"}
    r = ucal.live_check("2018-11-30", spy)
    assert not r["ok"] and not r["signal"]
    closures = list(ucal.SPECIAL_CLOSURES) + ["2018-11-30"]
    assert ucal.is_month_end("2018-11-29", closures) and not ucal.is_open("2018-11-30", closures)
    assert ucal.next_open("2018-11-29", closures) == "2018-12-03"
    cal = [d for d in ucal.trading_days("2018-01-01", "2019-01-31") if d != "2018-11-30"]
    assert "2018-11-29" in m.month_ends(cal)  # 跟回測用 SPY 日曆推的一樣
    late = ucal.rerun_delay("2018-11-29", "2018-12-04", closures)
    assert late["delayed"] and late["delay_days"] == 1 and late["t1"] == "2018-12-03"
    assert not ucal.rerun_delay("2018-11-29", "2018-12-03", closures)["delayed"]
    # 事前公告：公告當天加入清單 → 月底判定直接正確、不中止
    pre = ucal.live_check("2018-12-04", set(ucal.trading_days("2018-12-01", "2018-12-31")) - {"2018-12-05"})
    assert pre["ok"]
    # 資料延遲但其實有開：資料到了照原月底重跑，晚於開盤記延誤
    spy_late = set(ucal.trading_days("2019-01-01", "2019-02-28"))
    assert ucal.live_check("2019-01-31", spy_late)["signal"]
    assert ucal.rerun_delay("2019-01-31", "2019-02-02")["delayed"]


@pytest.mark.skipif(not os.environ.get("R4_U1_PRICES_CSV"), reason="network：CI 下載真資料後才跑")
def test_network_calendar_vs_spy():
    px = rd.load_prices(os.environ["R4_U1_PRICES_CSV"])
    r = ucal.compare_with_data(list(px["SPY"].index), "2006-01-01")
    assert r["ok"], r["message"]


# ---------------------------------------------------------------- 36、37：帳戶層級

def _acc_inputs():
    # 台股元旦休市：拿掉 1 月 1 日，讓 2016 第一個台股日（2016-01-04）美股、匯率也都有資料
    tw_days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2015-10-01", "2017-03-31")
               if d.strftime("%m-%d") != "01-01"]
    us_days = ucal.trading_days("2015-09-01", "2017-03-31")
    rng = np.random.default_rng(5)
    tw = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, len(tw_days))), index=tw_days)
    us = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, len(us_days))), index=us_days)
    fx = pd.Series(32 + rng.normal(0, 0.1, len(us_days)), index=us_days).drop(us_days[100])
    return tw_days, tw, us, fx


def test_36_account_level_timing():
    tw_days, tw, us, fx = _acc_inputs()
    w = {"a": 0.8, "u": 0.2}
    t = [d for d in tw_days if d.startswith("2016")][0]
    assert t == "2016-01-04" and t in us.index and t in fx.index  # 三邊都有 t，改 t 當天的值才有意義
    t1 = tw_days[tw_days.index(t) + 1]
    assert t1 in us.index and t1 in fx.index

    def run(tw_, us_, fx_):
        log = []
        s = m.account_level(tw_days, {"a": ("TWD", tw_), "u": ("USD", us_)}, w, fx_, "2015-11-02", "2017-03-31",
                            0.001, 0.001855, 0.002855, log=log)
        return s, log
    s0, log0 = run(tw, us, fx)
    tw2 = tw.copy()
    tw2[t] *= 1.5
    us2 = us.copy()
    us2.loc[us2.index >= t] *= 1.3  # 在既有索引上改（含 t 當天），不新增資料
    fx2 = fx.copy()
    fx2.loc[t] = 99.0
    assert list(us2.index) == list(us.index) and list(fx2.index) == list(fx.index)
    _, log1 = run(tw2, us, fx)
    s2, log2 = run(tw, us2, fx)
    s3, log3 = run(tw, us, fx2)
    first = [x for x in log0 if x["date"] == t][0]
    for lg in (log1, log2, log3):
        x = [y for y in lg if y["date"] == t][0]
        assert x["units"] == first["units"] and x["decision_total"] == first["decision_total"]
    # 帳戶日淨值：t 當天的美股收盤、DEXTAUS 改了，t 的淨值不變（用 US < t、FX < t），t+1 才變
    for s_ in (s2, s3):
        assert s_.loc[:t].equals(s0.loc[:t])
        assert s_.loc[t1] != s0.loc[t1]
    # 匯率缺日用之前最近一天
    miss = [d for d in ucal.trading_days("2015-09-01", "2017-03-31") if d not in fx.index][0]
    nxt = tw_days[tw_days.index(miss) + 1] if miss in tw_days else None
    if nxt:
        assert m._asof(fx, nxt, True) == fx[fx.index < nxt].iloc[-1]


def test_37_current_vs_after_same_rule():
    tw_days, tw, us, fx = _acc_inputs()
    parts = {"a": ("TWD", tw), "b": ("TWD", tw * 1.1), "u": ("USD", us)}
    la, lc = [], []
    sa = m.account_level(tw_days, parts, {"a": 0.5, "b": 0.3, "u": 0.2}, fx, "2015-11-02", "2017-03-31",
                         0.001, 0.001855, 0.002855, log=la)
    sc = m.account_level(tw_days, parts, {"a": 0.625, "b": 0.375, "u": 0.0}, fx, "2015-11-02", "2017-03-31",
                         0.001, 0.001855, 0.002855, log=lc)
    assert list(sa.index) == list(sc.index)
    assert [x["date"] for x in la] == [x["date"] for x in lc] and len(la) == 2
    reg_w = REG["account_level"]
    assert reg_w["assumed_allocation"] == {"etf_rule": 0.5, "hold_0050": 0.3, "u1": 0.2}


# ---------------------------------------------------------------- 42、43、56、57

def test_42_deflated_sharpe():
    from statistics import NormalDist
    nd = NormalDist()
    sr, n, sk, ku, N, var = 0.08, 1000, -0.3, 5.0, 5, 0.0004
    g = 0.5772156649015329
    sr0 = math.sqrt(var) * ((1 - g) * nd.inv_cdf(1 - 1 / N) + g * nd.inv_cdf(1 - 1 / (N * math.e)))
    z = (sr - sr0) * math.sqrt(n - 1) / math.sqrt(1 - sk * sr + (ku - 1) / 4 * sr ** 2)
    r = m.deflated_sharpe(sr, n, sk, ku, N, var)
    assert abs(r["dsr"] - nd.cdf(z)) < 1e-6 and abs(r["sr0"] - sr0) < 1e-12


def test_43_forbidden_words(full):
    words = REG["account_level"]["forbidden_words_when_assumption"]
    assert words == ["建議", "應該放", "建議比例"]
    assert m.check_words({"a": ["評估假設"], "b": {"c": "建議比例 20%"}}, words)
    out = m.json_safe({"evaluation": full["evaluation"], "report": full["report"].data, "d10": full["d10"]})
    assert m.check_words(out, words) == []


def test_56_irx_fill():
    cal = ucal.trading_days("2020-01-01", "2021-06-30")
    dtb3 = pd.Series(1.0, index=cal).drop(cal[300:303])
    irx_ok = pd.Series(1.1, index=cal)
    y, info = rd.build_rf(dtb3, irx_ok, cal, 250, 0.2, 5)
    assert info["irx_fill_days"] == 3 and y[cal[301]] == 1.1
    irx_bad = pd.Series(1.3, index=cal)
    with pytest.raises(rd.DataAbort, match="單位"):
        rd.build_rf(dtb3, irx_bad, cal, 250, 0.2, 5)
    with pytest.raises(rd.DataAbort, match="連續"):
        rd.build_rf(pd.Series(1.0, index=cal).drop(cal[10:20]), pd.Series(dtype=float), cal, 250, 0.2, 5)


def test_57_d10_answer_file(tmp_path):
    p = tmp_path / "r4_h1_q3_answer.json"
    assert m.d10_limit(p) == (None, {"answered": False, "file": str(p), "note": "答案檔不存在"})
    p.write_text(json.dumps({"answers": [{"max_loss_wan": 40, "time": "2026-12-20T10:00"},
                                         {"max_loss_wan": 50, "time": "2026-12-22T10:00"}]}), encoding="utf-8")
    lim, info = m.d10_limit(p, want_first_sha=None)
    assert lim == pytest.approx(0.40) and info["changed"] and info["first"]["max_loss_wan"] == 40
    with pytest.raises(rd.DataAbort, match="第一筆"):  # 第一筆被改過（雜湊不符）→ 中止
        m.d10_limit(p)
    # 登記只指向這一個答案檔、沒有其他「能接受跌多少」欄位
    blob = json.dumps(REG, ensure_ascii=False)
    assert blob.count("r4_h1_q3_answer.json") >= 1
    assert set(__import__("re").findall(r"config/[\w]+answer[\w]*\.json", blob)) == {"config/r4_h1_q3_answer.json"}
    # 登記修訂 1：答案檔只是原話紀錄，不再當 D10 輸入
    d10 = REG["thresholds"]["D10"]
    assert "r4_h1_q3_answer.json" not in d10["limit_source"] and "不再當 D10 輸入" in d10["answer_file"]
    assert m.ANSWER_PATH.name == "r4_h1_q3_answer.json"


# ---------------------------------------------------------------- 下載（假物件）、整體

class FakeYF:
    __version__ = REG["data"]["yfinance_version"]

    def __init__(self, px):
        self.px = px

    def download(self, tickers, **kw):
        assert kw["auto_adjust"] is False and kw["group_by"] == "ticker" and kw["threads"] is False
        frames = {}
        for t in tickers:
            df = self.px.get(t)
            if df is None:
                df = self.px["SPY"]
            idx = pd.DatetimeIndex(df.index).tz_localize("America/New_York")
            frames[t] = pd.DataFrame({"Open": df["open"].values, "High": df["high"].values, "Low": df["low"].values,
                                      "Close": df["close"].values, "Adj Close": df["adj_close"].values,
                                      "Volume": df["volume"].values, "Dividends": df["dividend"].values,
                                      "Stock Splits": df["split"].values}, index=idx)
        return pd.concat(frames, axis=1)


def test_download_with_fake_yf(tmp_path):
    px = make_px("2004-01-02", "2006-12-29")
    fake = FakeYF(px)
    csv = "observation_date,X\n2004-01-02,30.1\n2004-01-05,.\n"
    meta = rd.download_all(REG, tmp_path, yf_module=fake, getter=lambda url: csv.replace("X", url.split("=")[-1]))
    got = rd.load_prices(tmp_path / "r4_u1_prices.csv")
    assert set(got) == set(px)
    assert got["SPY"].index[0] == "2004-01-02" and (got["SPY"]["capital_gain"] == 0).all()
    assert meta["yfinance_version"] == REG["data"]["yfinance_version"]
    fx = rd.load_series(tmp_path / "r4_u1_fx.csv", "usdtwd")
    assert list(fx.index) == ["2004-01-02"]
    old = FakeYF.__version__
    FakeYF.__version__ = "0.0.1"
    try:
        with pytest.raises(rd.DataAbort, match="版本"):
            rd.fetch_prices(["SPY"], "2004-01-01", REG["data"]["yfinance_version"], fake)
    finally:
        FakeYF.__version__ = old


def test_run_from_files_needs_meta(tmp_path):
    px = make_px("2004-01-02", "2006-12-29", tickers=["SPY"])
    p = tmp_path / "r4_u1_prices.csv"
    to_long(px).to_csv(p, index=False)
    with pytest.raises(rd.DataAbort, match="下載紀錄"):
        m.read_meta({"prices": p})


def test_full_run_smoke(full):
    ev = full["evaluation"]
    assert ev["status"] in ("模擬實驗", "移除")
    assert ev["D10"]["gating"] is False and ev["D9b"]["gating"] is False  # 沒答、配置是假設
    assert full["forward_reference"]["n_windows"] == 181
    assert full["d10"]["answered"] is False


def test_decisive_version_from_answer():
    assert m.decisive_per_trade_fx(REG) is False  # 沒答 → 外幣交割主版本判定，「每筆換匯」只報告
    reg2 = json.loads(json.dumps(REG))
    reg2["user_answers"]["account_type"]["answer"] = "twd_debit"
    assert m.decisive_per_trade_fx(reg2) is True
    assert m.costs_from(reg2, "base", True).per_trade_fx == 0.001
    assert m.costs_from(reg2, "stress", True).per_trade_fx == 0.003


def test_assemble_json_and_data_checks(full, synth, tmp_path):
    long = to_long(synth["px"])
    checks = m.check_data(REG, long, synth["px"])
    assert checks["tr_vs_adj_listed"] == {}
    files = {}
    for k in ("prices", "fx", "rf"):
        p = tmp_path / f"{k}.csv"
        p.write_text("x\n")
        files[k] = p
    res = m.assemble(REG, REG_SHA, full, files, {"yfinance_version": REG["data"]["yfinance_version"]},
                     REG["data"]["yfinance_version"], {"irx_fill_days": 0}, checks)
    text = json.dumps(m.json_safe(res), ensure_ascii=False)
    assert "評估假設" in text and "外幣交割（主版本）" in text
    reg2 = json.loads(json.dumps(REG))
    reg2["account_level"]["allocation_is_assumption"] = True
    full2 = dict(full, d10={"note": "建議比例 20%"})
    with pytest.raises(rd.DataAbort, match="禁用字"):
        m.assemble(reg2, REG_SHA, full2, files, None, None, {}, checks)


def test_qqq200_reconcile(synth, tmp_path):
    mkt, rf = synth["mkt"], synth["rf"]
    curve = pd.Series(np.linspace(1.0, 2.0, len(mkt.cal)), index=mkt.cal)
    p = tmp_path / "us.json"
    p.write_text(json.dumps({"data_through": "2023-02-28",
                             "strategies": [{"id": "qqq_200ma", "out_of_sample": {"cagr": 0.0}}]}))
    r = m.reconcile_qqq200(curve, mkt, rf, "2022-01-03", 0.3, p)
    assert r["done"] and r["period"] == ["2022-01-03", "2023-02-28"] and r["flag"]
    assert m.reconcile_qqq200(curve, mkt, rf, "2022-01-03", 0.3, tmp_path / "none.json")["done"] is False


# ---------------------------------------------------------------- 端到端（審查必改 1）：真登記檔、合成 CSV、走 main

def _write_inputs(tmp_path, px, cal):
    d = tmp_path / "data"
    d.mkdir()
    files = {"prices": d / "r4_u1_prices.csv", "fx": d / "r4_u1_fx.csv", "rf": d / "r4_u1_rf.csv"}
    to_long(px).to_csv(files["prices"], index=False)
    pd.DataFrame({"date": cal, "usdtwd": 30.0}).to_csv(files["fx"], index=False)
    # DTB3 缺幾天、^IRX 補（單位一致）
    rf = pd.DataFrame({"date": cal, "dtb3": 2.0, "irx": 2.05})
    rf.loc[100:102, "dtb3"] = np.nan
    rf.to_csv(files["rf"], index=False)
    meta = {"files": {k: {"path": str(p), "sha256": rd.sha256_file(p)} for k, p in files.items()},
            "yfinance_version": REG["data"]["yfinance_version"], "pandas_version": pd.__version__}
    (d / "r4_u1_data_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return files


def test_end_to_end_main(synth, tmp_path, monkeypatch):
    """main → run_from_files → run_all → assemble，用真的登記檔（登記裡每個被讀到的鍵都會走過）和分支上的答案檔。"""
    tw = make_tw()
    monkeypatch.setattr(m, "tw_inputs", lambda: (tw, list(tw["etf_rule"].index)))
    files = _write_inputs(tmp_path, synth["px"], synth["cal"])
    out = tmp_path / "out" / "r4_u1.json"
    rc = m.main(["--prices-csv", str(files["prices"]), "--fx-csv", str(files["fx"]), "--rf-csv", str(files["rf"]),
                 "--out", str(out)])
    assert rc == 0 and out.exists()
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["evaluation"]["status"] in ("模擬實驗", "移除")
    assert res["registration"]["sha256"] == m.REG_SHA256
    assert res["data"]["rf"]["irx_fill_days"] == 3
    # 分支上的答案檔（r4-risk 1ae2cb5）：第一筆 max_loss_wan 是 null → D10 只報告
    assert m.ANSWER_PATH.exists()
    assert res["d10_answer"]["reply_without_number"] is True and res["d10_answer"]["answered"] is False
    assert "不再當 D10 輸入" in res["d10_answer"]["role"]
    d10 = res["evaluation"]["D10"]
    assert d10["gating"] is False and d10["pass"] is None and "登記修訂 1" in d10["note"]
    s = d10["s_u1"]
    assert set(s) >= {"u1", "spy", "qqq", "S_U1", "floor_drop", "floor_from", "binding", "data_through", "bootstrap"}
    for k in ("u1", "spy", "qqq"):
        assert set(s[k]["mdd"]) == {"is", "oos_cut", "oos_fresh", "full"}
        assert s[k]["mdd_deepest"] == min(s[k]["mdd"].values()) and s[k]["boot_p95_drop"] > 0
    assert s["bootstrap"] == {"L": 60, "paths": 2000, "seed": "default_rng(20261219 + 60)",
                              "n_days": s["bootstrap"]["n_days"], "shared_starts": True}
    assert s["data_through"] == res["data"]["last_full_month_end"]
    # 審查第 4 節 6：凍結欄位的資料截止日＝s_u1＝最後完整月底
    assert res["d10_s_u1_freeze"]["data_through"] == s["data_through"] == res["data"]["last_full_month_end"]
    # 修訂 2：forward_reference.backtest_mdd＝s_u1.u1.mdd_deepest
    assert res["data"]["forward_reference"]["backtest_mdd"] == s["u1"]["mdd_deepest"]
    assert res["d10_s_u1_freeze"]["e10_backtest_mdd"] == s["u1"]["mdd_deepest"]
    assert res["d10_s_u1_freeze"]["prices_sha256"] == rd.sha256_file(files["prices"])
    assert res["d10_s_u1_freeze"]["registration_sha256"] == m.REG_SHA256
    assert "account_mdd_report_only" in res["report_only"] and "d10_oos_report_only" not in res["report_only"]


def test_57b_d10_answer_without_number(tmp_path):
    """審查必改 2：第一筆 max_loss_wan 是 null／非數字 → 不當掉、照沒答（只報告），不自動挑後來的數字。"""
    p = tmp_path / "r4_h1_q3_answer.json"
    real = json.loads(m.ANSWER_PATH.read_text(encoding="utf-8"))  # 分支上的答案檔（r4-risk 1ae2cb5）
    assert real["answers"][0]["max_loss_wan"] is None
    assert m.answer_sha256(real["answers"][0]) == m.ANSWER0_SHA256
    # (1) null（就是分支上的檔，用寫死的雜湊核對）
    lim, info = m.d10_limit(m.ANSWER_PATH)
    assert lim is None and info["answered"] is False and info["reply_without_number"] is True
    assert "沒給上限數字" in info["note"] and "later_numeric_answers" not in info
    assert set(info["first"]) == {"max_loss_wan", "time"}  # 不轉載自由文字欄（附註有禁用字「建議」）
    words = REG["account_level"]["forbidden_words_when_assumption"]
    assert m.check_words(m.json_safe(info), words) == []
    ev = m.evaluate(base_main(), THR)
    assert ev["D10"]["gating"] is False and ev["D10"]["pass"] is None
    # (2) null＋後來追加 40 → 仍不擋，列出 40
    two = {"answers": [real["answers"][0], {"max_loss_wan": 40, "time": "2026-12-25T10:00:00Z"}]}
    p.write_text(json.dumps(two, ensure_ascii=False), encoding="utf-8")
    lim, info = m.d10_limit(p)
    assert lim is None and info["reply_without_number"] is True
    assert [x["max_loss_wan"] for x in info["later_numeric_answers"]] == [40] and "later_note" in info
    assert m.evaluate(base_main(), THR)["D10"]["gating"] is False
    # (3) 非數字（"30%"、布林、0、負數）→ 同 null，不解析
    for bad in ("30%", "30", True, 0, -5, float("nan")):
        p.write_text(json.dumps({"answers": [{"max_loss_wan": bad}]}), encoding="utf-8")
        lim, info = m.d10_limit(p, want_first_sha=None)
        assert lim is None and info["reply_without_number"] is True, bad


# ---------------------------------------------------------------- 審查建議 S6：規格寫死的口徑，各補一條斷言

def test_s6_rf_uses_strictly_before():
    days = ["2020-01-02", "2020-01-03", "2020-01-06"]
    rf_y = pd.Series([1.0, 5.0, 9.0], index=days)  # t 當天的值不能用
    got = m.rf_daily(days, rf_y)
    assert got[0] == pytest.approx((1.01) ** (1 / 365) - 1, abs=1e-15)  # 01-03 用 01-02
    assert got[1] == pytest.approx((1.05) ** (3 / 365) - 1, abs=1e-15)  # 01-06 用 01-03，Δ＝3 天


def test_s6_ratio_branch_at_zero():
    # 基準比值剛好 0 → 走「比分子」分支（規格：基準比值 ≤ 0）
    assert m.ratio_pass(-1.0, 0.05, 0.0, 0.01, 1.10)
    assert not m.ratio_pass(1.0, 0.0, 0.0, 0.01, 1.10)
    assert m.ratio_pass_max(-1.0, 0.05, (0.0, 0.01), (-0.5, 0.02), 1.10)


def test_s6_d9b_strictly_higher():
    acc = {"after": M_(0.07, -0.2, 0.6, 0.05), "current": M_(0.06, -0.19, 0.6, 0.04), "is_assumption": False}
    ev = m.evaluate(base_main(account=acc), THR)
    assert ev["D9b"]["sharpe"] is False and not ev["D9b"]["pass"]  # 相等不算「較高」
    acc["after"] = dict(acc["after"], excess_sharpe=0.6000001)
    assert m.evaluate(base_main(account=acc), THR)["D9b"]["sharpe"] is True


def test_s6_sharpe_ddof_and_annualization():
    r = np.array([0.01, -0.005, 0.002, 0.004])
    rf = np.zeros(4)
    sh, num = m.excess_sharpe(r, rf)
    x = r - rf
    mean = x.sum() / 4
    sd = math.sqrt(((x - mean) ** 2).sum() / 3)  # ddof＝1
    assert sh == pytest.approx(mean / sd * math.sqrt(250), rel=1e-12)  # √250，不是 √252
    assert num == pytest.approx(mean * 250, rel=1e-12)


def test_s6_limit_open_equals_limit():
    # 開盤剛好＝限價 → 開盤成交（不靠盤中高低；最低價壞掉也一樣成交）
    pc = 100.0
    lim_b, lim_s = pc * 1.01, pc * 0.99
    assert m.fill_limit("buy", pc, lim_b, lim_b, float("nan"), 1.01) == lim_b
    assert m.fill_limit("sell", pc, lim_s, float("nan"), lim_s, 0.99) == lim_s


def test_s6_irx_unit_check_exact():
    cal = ucal.trading_days("2020-01-01", "2021-06-30")
    dtb3 = pd.Series(1.0, index=cal).drop(cal[300:303])
    with pytest.raises(rd.DataAbort, match="單位"):  # 平均絕對差剛好＝門檻 → 中止（規格「≥ 0.2」）
        rd.build_rf(dtb3, pd.Series(1.25, index=cal), cal, 250, 0.25, 5)
    rd.build_rf(dtb3, pd.Series(1.125, index=cal), cal, 250, 0.25, 5)


def test_s6_rebalance_band_exact():
    assert m.needs_rebalance({"SPY": 0.61 - 0.6, "IEF": 0.39 - 0.4}, 0.01)  # 剛好 1pp → 動
    assert m.needs_rebalance({"SPY": 0.01 - 5e-13, "IEF": -(0.01 - 5e-13)}, 0.01)  # 浮點誤差內 → 動
    assert not m.needs_rebalance({"SPY": 0.01 - 1e-9, "IEF": -(0.01 - 1e-9)}, 0.01)


def test_s6_qqq200_trades_next_open():
    days = ucal.trading_days("2020-01-01", "2020-03-31")
    n = len(days)
    px = tiny_px(days, {"SPY": [100.0] * n, "QQQ": [100.0] * n})
    mkt = m.Market(px)
    k = 20
    exp = pd.Series([0.0] * k + [1.0] * 10 + [0.0] * (n - k - 10), index=days)  # days[k] 收盤才出訊號
    r = m.exposure_sim(mkt, "QQQ", exp, pd.Series(0.0, index=days), days[0], None, 10000.0, 0.0, 0.3, 0.7)
    assert r["trades"][0]["buy"] == days[k + 1]  # 隔天開盤才進場
    assert r["trades"][0]["sell"] == days[k + 11]  # 出場也是訊號隔天開盤


def test_s6_account_final_fx_cost():
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2016-03-01", "2017-03-31")]
    us = pd.Series(1.0, index=ucal.trading_days("2016-02-01", "2017-03-31"))
    fx = pd.Series(30.0, index=us.index)
    s = m.account_level(days, {"u": ("USD", us)}, {"u": 1.0}, fx, days[0], days[-1], 0.001, 0.0, 0.0)
    assert s.iloc[-2] == pytest.approx(1_000_000 * 0.999)
    assert s.iloc[-1] == pytest.approx(1_000_000 * 0.999 * 0.999)  # 期末美元換回台幣也扣


def test_s6_month_end_cancel_drops_old_order():
    days = ucal.trading_days("2019-12-01", "2020-04-30")
    n = len(days)
    base = {t: [100.0] * n for t in ("SPY", "QQQ", "TLT", "GLD", "SHY")}
    g = 100 * 1.03 ** np.arange(n)
    base["GLD"] = list(g)
    px = tiny_px(days, base, opens={"GLD": np.r_[g[0], g[:-1] * 1.02]}, lows={"GLD": np.r_[g[0], g[:-1] * 1.02]})
    spec = m.RotationSpec(1, 1, ["SPY", "QQQ", "TLT", "GLD"], ["SPY", "QQQ", "TLT", "GLD"], "SHY")
    res = m.simulate(m.Market(px), spec, BASE, EXE, 30000.0, "2020-01-31", "2020-03-31")
    assert [s["targets"] for s in res.signals] == [["GLD"], ["GLD"]]
    assert res.log["cancelled"] == 1 and res.log["unfilled_at_end"] == 1  # 舊單撤掉，只剩新的一張


def test_s6_idle_cash_uses_month_end_close():
    """閒置現金判斷用月底 M 當天收盤；M 之後的價格不能影響 M 的下單。"""
    days = ucal.trading_days("2020-01-01", "2020-04-30")
    n = len(days)
    i_ex = days.index("2020-02-10")
    i_me = days.index("2020-02-28")
    dv = np.zeros(n)
    dv[i_ex] = 30.0  # 100 股×30×0.7＝2,100 → 現金 2,200 ≥ max(1,500, 一股＋手續費)
    close = np.full(n, 100.0)
    close[i_me + 1] = 3000.0  # M 隔天收盤暴漲（M 當天下單時不可能知道）
    px = tiny_px(days, {"SPY": close}, divs={"SPY": dv})
    res = m.simulate(m.Market(px), m.WeightsSpec({"SPY": 1.0}, rebalance=False), m.Costs(0.0, 0.0, 0.0), EXE,
                     10100.0, "2020-01-31", "2020-03-31")
    buys = [e for tr in res.trades for e in tr.events if e[3] == "buy"]
    assert [e[0] for e in buys] == [days.index("2020-02-03"), i_me + 1]  # 建倉、M 隔天開盤加買
    assert buys[1][2] == 2200 // 101


def test_s6_idle_cash_rotation_uses_month_end_close():
    """同上，輪動那條路（持有標的不換時的加買）。"""
    days = ucal.trading_days("2019-11-01", "2020-04-30")
    n = len(days)
    i_ex = days.index("2020-02-10")
    i_me = days.index("2020-02-28")
    spy = 100 * 1.0005 ** np.arange(n)
    spy[i_me + 1] = 3000.0
    dv = np.zeros(n)
    dv[i_ex] = 30.0
    down = list(100 * 0.999 ** np.arange(n))
    px = tiny_px(days, {"SPY": spy, "QQQ": down, "TLT": down, "GLD": down, "SHY": [100.0] * n}, divs={"SPY": dv})
    spec = m.RotationSpec(1, 1, ["SPY", "QQQ", "TLT", "GLD"], ["SPY", "QQQ", "TLT", "GLD"], "SHY")
    res = m.simulate(m.Market(px), spec, m.Costs(0.0, 0.0, 0.0), EXE, 10000.0, "2019-12-31", "2020-03-31")
    assert [s["targets"] for s in res.signals[:3]] == [["SPY"], ["SPY"], ["SPY"]]
    buys = [e[0] for tr in res.trades for e in tr.events if e[3] == "buy"]
    assert i_me + 1 in buys  # M 當天收盤判斷要加買 → M 隔天開盤成交


# ---------------------------------------------------------------- 登記修訂 1（D10）：S_U1、帳戶層級較深者、上限防呆

def _r4_risk_block_indices(n, L, rng):
    """r4-risk 分支 r4_risk.block_indices 的原文（對照用，不 import 另一個分支）。"""
    nb = -(-n // L)
    starts = rng.integers(0, n, size=nb)
    return ((starts[:, None] + np.arange(L)[None, :]) % n).ravel()[:n]


def test_d10_registration_amendment():
    d10 = REG["thresholds"]["D10"]
    assert d10["what"].startswith("D10 只在談真錢（E9）時判、進模擬（含 1 月這次）一律只報告")
    assert "樣本外 2022– 取較深的" in d10["what"] and "SPY 和 QQQ 壓力跌幅中較深的" in d10["what"]
    assert "question" not in d10 and "later_answers" not in d10
    assert d10["unanswered"] == "沒選方案 → 不談真錢"
    assert d10["amendment"]["original_registration"] == "d6914a9"
    assert d10["s_u1"]["stress_mult"] == 1.5
    assert m._boot_cfg(REG) == {"L": 60, "paths": 2000, "seed_base": 20261219, "q": 0.95}
    bad = json.loads(json.dumps(REG))
    bad["thresholds"]["D10"]["s_u1"]["bootstrap"]["seed"] = "default_rng(20261219 + 20)"  # 種子的 L 跟 L 不同
    with pytest.raises(rd.DataAbort, match="種子"):
        m._boot_cfg(bad)


def test_d10_bootstrap_same_as_r4_risk():
    n, L = 1000, 60
    got = m.bootstrap_paths(n, L, 5, 20261219)
    rng = np.random.default_rng(20261219 + 60)
    want = [_r4_risk_block_indices(n, L, rng) for _ in range(5)]
    assert all((a == b).all() for a, b in zip(got, want))
    assert all(len(a) == n and a.min() >= 0 and a.max() < n for a in got)
    # 循環：起點靠近尾端時接回頭
    ix = m.block_indices(10, 4, np.random.default_rng(0))
    blocks = ix.reshape(-1)[:8].reshape(2, 4)
    for b in blocks:
        assert all((b[j + 1] - b[j]) % 10 == 1 for j in range(3))


def test_d10_path_drop_and_order_stat():
    assert m.path_drop(np.array([-0.1])) == pytest.approx(0.1)  # 起點 1 也算最高點
    assert m.path_drop(np.array([0.1, -0.5, 0.2])) == pytest.approx(0.5)
    assert m.path_drop(np.array([0.1, 0.1])) == 0.0
    a = np.arange(1, 2001, dtype=float)
    assert m.order_stat(a, 0.95) == 1900.0 and m.order_stat(a, 0.5) == 1000.0
    # bootstrap_drop：每條路徑照起點序列重排；全部同一個序列 → 每條一樣
    r = np.array([0.1, -0.2, 0.05, -0.1])
    idxs = [np.array([1, 2, 3, 0])] * 20
    b = m.bootstrap_drop(r, idxs, 0.95)
    assert b["Pq"] == pytest.approx(m.path_drop(r[[1, 2, 3, 0]])) and b["n_paths"] == 20 and b["n_days"] == 4
    with pytest.raises(ValueError, match="天數"):
        m.bootstrap_drop(r, [np.array([0, 1])], 0.95)


def test_d10_deepest_and_stress():
    mdds = {"is": -0.20, "oos_cut": -0.35, "oos_fresh": -0.30}
    assert m.deepest_mdd(mdds) == -0.35  # 取最深（最負）
    assert m.deepest_mdd({"is": -0.4, "oos_cut": -0.1, "oos_fresh": -0.2}) == -0.4
    # 審查第 4 節 4：樣本外·新資金嚴格最深也要取到
    assert m.deepest_mdd({"is": -0.2, "oos_cut": -0.25, "oos_fresh": -0.31, "full": -0.3}) == -0.31
    # 修訂 2：全期段嚴格最深（跨 2021／2022 交界）也要取到
    assert m.deepest_mdd({"is": -0.2, "oos_cut": -0.25, "oos_fresh": -0.22, "full": -0.33}) == -0.33
    assert m.stress_drop(-0.35, 0.50, 1.5) == pytest.approx(0.525)  # 1.5 × 35%
    assert m.stress_drop(-0.30, 0.50, 1.5) == pytest.approx(0.50)  # 拔靴較大
    assert m.stress_drop(-0.30, 0.45, 1.5) == pytest.approx(0.45)  # 剛好相等


def test_d10_s_u1_report_by_hand(monkeypatch):
    """S_U1＝max(1.5×|U1 最深|, U1 P95, max(S_SPY, S_QQQ))；binding 列出取到的那一項；日期不同 → 不共用起點。"""
    days = [f"2020-01-{d:02d}" for d in range(2, 12)]
    flat = pd.Series(np.linspace(100, 110, len(days)), index=days)
    curves = {"u1": flat, "spy": flat, "qqq": flat}
    p95 = {"u1": 0.30, "spy": 0.50, "qqq": 0.60}
    it = iter(["u1", "spy", "qqq"])
    monkeypatch.setattr(m, "bootstrap_drop", lambda r, idxs, q: {"P50": 0.1, "Pq": p95[next(it)]})
    mdds = {"u1": {"is": -0.20, "oos_cut": -0.36, "oos_fresh": -0.10, "full": -0.30},
            "spy": {"is": -0.30, "oos_cut": -0.10, "oos_fresh": -0.10, "full": -0.30},
            "qqq": {"is": -0.10, "oos_cut": -0.38, "oos_fresh": -0.40, "full": -0.40}}
    out = m.d10_s_u1_report(REG, curves, mdds, days[-1])
    assert out["u1"]["mdd_deepest"] == -0.36 and out["u1"]["stress_drop"] == pytest.approx(0.54)
    assert out["spy"]["stress_drop"] == pytest.approx(0.50) and out["qqq"]["stress_drop"] == pytest.approx(0.60)
    assert out["floor_from"] == "QQQ" and out["floor_drop"] == pytest.approx(0.60)
    assert out["S_U1"] == pytest.approx(0.60) and out["binding"] == ["floor"]
    assert out["bootstrap"]["n_days"] == len(days) - 1 and out["data_through"] == days[-1]
    # U1 自己的跌幅最大 → binding＝mdd
    it = iter(["u1", "spy", "qqq"])
    mdds["u1"]["oos_cut"] = -0.5
    out = m.d10_s_u1_report(REG, curves, mdds, days[-1])
    assert out["S_U1"] == pytest.approx(0.75) and out["binding"] == ["mdd"]
    # SPY 比 QQQ 深 → 下限取 SPY
    it = iter(["u1", "spy", "qqq"])
    p95.update(spy=0.70)
    out = m.d10_s_u1_report(REG, curves, mdds, days[-1])
    assert out["floor_from"] == "SPY" and out["floor_drop"] == pytest.approx(0.70)
    # 審查第 4 節 5：U1 自己的拔靴 P95 最大 → binding＝bootstrap、S_U1＝U1 P95
    it = iter(["u1", "spy", "qqq"])
    p95.update(u1=0.90)
    out = m.d10_s_u1_report(REG, curves, mdds, days[-1])
    assert out["S_U1"] == 0.90 and out["binding"] == ["bootstrap"] and out["u1"]["boot_p95_drop"] == 0.90
    # 修訂 2：U1 全期段最深 → mdd_deepest 取全期
    it = iter(["u1", "spy", "qqq"])
    p95.update(u1=0.30, spy=0.50)
    mdds["u1"] = {"is": -0.20, "oos_cut": -0.36, "oos_fresh": -0.10, "full": -0.60}
    out = m.d10_s_u1_report(REG, curves, mdds, days[-1])
    assert out["u1"]["mdd_deepest"] == -0.60 and out["S_U1"] == pytest.approx(0.90) and out["binding"] == ["mdd"]
    # 少一段 → 拒絕
    with pytest.raises(ValueError, match="段落"):
        m.d10_s_u1_report(REG, curves, dict(mdds, spy={"is": -0.3, "oos_cut": -0.1, "oos_fresh": -0.1}), days[-1])
    with pytest.raises(ValueError, match="日期"):
        m.d10_s_u1_report(REG, dict(curves, qqq=flat.iloc[1:]), mdds, days[-1])


def test_d10_s_u1_in_full_run(full):
    s = full["evaluation"]["D10"]["s_u1"]
    assert s["S_U1"] == max(1.5 * abs(s["u1"]["mdd_deepest"]), s["u1"]["boot_p95_drop"], s["floor_drop"])
    assert s["floor_drop"] == max(s["spy"]["stress_drop"], s["qqq"]["stress_drop"])
    # U1 的三段跌幅跟主版本指標一致（樣本內、樣本外兩種）
    mm = full["main"]
    c = full["main_run"].curve
    v = c.to_numpy(float)
    full_hand = float(np.min(v / np.maximum.accumulate(v) - 1))  # 一路跑全期：第一個訊號日的期初本金到最後
    assert c.index[0] == REG["rule"]["first_signal_date"] and c.index[-1] == full["market"].last_full_month_end()
    assert s["u1"]["mdd"] == {"is": mm.is_["strategy"]["mdd"], "oos_cut": mm.oos["cut"]["strategy"]["mdd"],
                              "oos_fresh": mm.oos["fresh"]["strategy"]["mdd"], "full": full_hand}
    for k in ("u1", "spy", "qqq"):  # 全期一定不比樣本內、一路跑切淺
        assert s[k]["mdd"]["full"] <= min(s[k]["mdd"]["is"], s[k]["mdd"]["oos_cut"])
    assert s["spy"]["mdd"]["is"] == mm.is_["spy"]["mdd"]
    # 拔靴 n_days＝主選一路跑的日報酬天數
    assert s["bootstrap"]["n_days"] == len(full["main_run"].curve) - 1
    words = REG["account_level"]["forbidden_words_when_assumption"]
    assert m.check_words(m.json_safe(s), words) == []


def test_account_mdd_report_worst():
    """審查 N2：worst_mdd 取較深（較負）的；樣本內、樣本外哪一邊深都要對。"""
    acc = {"gate": {"after": {"mdd": -0.20}}, "oos": {"after": {"mdd": -0.30}}}
    r = m.account_mdd_report(acc)
    assert r["worst_mdd"] == -0.30 and r["is_mdd"] == -0.20 and r["oos_mdd"] == -0.30
    acc = {"gate": {"after": {"mdd": -0.35}}, "oos": {"after": {"mdd": -0.25}}}
    assert m.account_mdd_report(acc)["worst_mdd"] == -0.35


def test_limit_number_upper_bound():
    """審查 N2：上限要 0＜X≤100；100 剛好可以，超過 100 不行。"""
    assert m._limit_number(100) == 100.0 and m._limit_number(0.5) == 0.5
    assert m._limit_number(100.01) is None and m._limit_number(150) is None


def test_workflow_result_upload_is_last_step():
    """審查 N1：「存資料」在 U1 之前、「存結果」是最後一步（產生結果又上傳成功 ⇔ 整次 success）。"""
    yaml = pytest.importorskip("yaml")
    wf = Path(m.ROOT) / ".github" / "workflows" / "research-r4-us.yml"
    steps = yaml.safe_load(wf.read_text(encoding="utf-8"))["jobs"]["research"]["steps"]
    names = [s.get("name", s.get("uses", "")) for s in steps]
    i_data = next(i for i, n in enumerate(names) if n.startswith("存資料"))
    i_run = next(i for i, n in enumerate(names) if n.startswith("跑 R4-U1"))
    i_res = next(i for i, n in enumerate(names) if n.startswith("存結果"))
    assert i_data < i_run < i_res == len(steps) - 1


def test_d10_bootstrap_shared_starts(monkeypatch):
    """登記 shared_starts：U1、SPY、QQQ 用同一組起點序列（照 r4_risk），起點照 default_rng(20261219 + 60)。"""
    days = [f"2020-01-{d:02d}" for d in range(2, 30)]
    c = pd.Series(np.linspace(100, 90, len(days)), index=days)
    seen = []
    real = m.bootstrap_drop
    monkeypatch.setattr(m, "bootstrap_drop", lambda r, idxs, q: (seen.append(idxs), real(r, idxs, q))[1])
    mdd = {"is": -0.1, "oos_cut": -0.1, "oos_fresh": -0.1, "full": -0.1}
    m.d10_s_u1_report(REG, {"u1": c, "spy": c, "qqq": c}, {k: mdd for k in ("u1", "spy", "qqq")}, days[-1])
    assert len(seen) == 3 and all(len(s) == 2000 for s in seen)
    want = m.bootstrap_paths(len(days) - 1, 60, 2000, 20261219)
    for s in seen:
        assert all((a == b).all() for a, b in zip(s, want))


# ---------------------------------------------------------------- 分析師 adv2-amend-review.md 第 4 節：補保護

def test_d10_bootstrap_drop_order_stat_distinct():
    """第 4 節 1：每條路徑跌幅都不同、順序打亂 → P95＝第 1900 名、P50＝第 1000 名（不內插、要排序）。"""
    n = 2000
    r = -np.arange(1, n + 1) * 1e-6  # 第 j 天報酬 −(j+1)e-6；整條都抽同一天 → 跌幅 1−(1−(j+1)e-6)^n，隨 j 遞增
    perm = np.random.default_rng(3).permutation(n)
    idxs = [np.full(n, j) for j in perm]
    b = m.bootstrap_drop(r, idxs, 0.95)
    drop = lambda j: 1 - (1 + r[j]) ** n  # noqa: E731
    assert b["Pq"] == pytest.approx(drop(1899), rel=1e-9) and b["P50"] == pytest.approx(drop(999), rel=1e-9)
    assert b["Pq"] != pytest.approx(drop(1900), rel=1e-9) and b["n_paths"] == n


def test_d10_s_u1_each_series_own_returns(monkeypatch):
    """第 4 節 2：不換掉 bootstrap_drop；三條不同淨值、手寫 3 組起點序列，手算各自的 P95／P50（簡單報酬）。"""
    days = ["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"]
    curves = {"u1": pd.Series([100, 90, 72, 108], index=days, dtype=float),     # r＝−0.1, −0.2, +0.5
              "spy": pd.Series([100, 120, 90, 72], index=days, dtype=float),    # r＝+0.2, −0.25, −0.2
              "qqq": pd.Series([100, 50, 100, 90], index=days, dtype=float)}    # r＝−0.5, +1.0, −0.1
    idxs = [np.array([0, 1, 2]), np.array([2, 0, 0]), np.array([1, 1, 1])]
    monkeypatch.setattr(m, "bootstrap_paths", lambda n, L, paths, seed: idxs)
    mdd = {"is": -0.01, "oos_cut": -0.01, "oos_fresh": -0.01, "full": -0.01}
    out = m.d10_s_u1_report(REG, curves, {k: mdd for k in curves}, days[-1])
    # 3 條：P95＝第 round(2.85)＝3 名（最大），P50＝第 round(1.5)＝2 名
    # u1：A 0.9→0.72→1.08 跌 0.28；B 1.5→1.35→1.215 跌 0.19；C 0.8→0.64→0.512 跌 0.488
    assert out["u1"]["boot_p95_drop"] == pytest.approx(0.488) and out["u1"]["boot_p50_drop"] == pytest.approx(0.28)
    # spy：A 1.2→0.9→0.72 跌 0.4；B 0.8→0.96→1.152 跌 0.2；C 0.75→0.5625→0.421875 跌 0.578125
    assert out["spy"]["boot_p95_drop"] == pytest.approx(0.578125) and out["spy"]["boot_p50_drop"] == pytest.approx(0.4)
    # qqq：A 0.5→1.0→0.9 跌 0.5；B 0.9→0.45→0.225 跌 0.775；C 2→4→8 跌 0
    assert out["qqq"]["boot_p95_drop"] == pytest.approx(0.775) and out["qqq"]["boot_p50_drop"] == pytest.approx(0.5)
    assert out["S_U1"] == pytest.approx(0.775) and out["floor_from"] == "QQQ" and out["binding"] == ["floor"]


def test_d10_qqq_floor_is_qqq_base_cost(full, synth):
    """第 4 節 3：QQQ 下限那條真的是 QQQ 整筆持有、基本成本（一路跑三段＋新資金）。"""
    reg, mkt, rf = REG, full["market"], synth["rf"]
    per = reg["periods"]
    end = mkt.last_full_month_end()
    sig0, sig_f = reg["rule"]["first_signal_date"], per["oos_fresh"]["signal"]
    base_c = m.costs_from(reg, "base", m.decisive_per_trade_fx(reg))
    hold = m.WeightsSpec({"QQQ": 1.0}, rebalance=False)
    run = m.simulate(mkt, hold, base_c, EXE, m.capital_usd(reg, synth["fx"], sig0), sig0, end)
    fresh = m.simulate(mkt, hold, base_c, EXE, m.capital_usd(reg, synth["fx"], sig_f), sig_f, end)
    is0, is1 = per["in_sample"]
    o0 = per["oos_cut"]["start"]
    want = {"is": m.metrics(run, mkt, rf, base_c, is0, is1, with_trades=False)["mdd"],
            "oos_cut": m.metrics(run, mkt, rf, base_c, o0, end, with_trades=False)["mdd"],
            "oos_fresh": m.metrics(fresh, mkt, rf, base_c, o0, end, with_trades=False)["mdd"],
            "full": m.full_mdd(run.curve, end)}
    s = full["evaluation"]["D10"]["s_u1"]
    assert s["qqq"]["mdd"] == want
    # 合成資料裡 QQQ、SPY 路徑不同（不然這條測不到換錯檔）
    assert all(s["qqq"]["mdd"][k] != s["spy"]["mdd"][k] for k in m.MDD_SEGMENTS)


def test_full_mdd_from_first_signal_to_end():
    """修訂 2：一路跑全期從第一個訊號日的期初本金算起（起點也算最高點），截到 end（不完整月份不進）。"""
    c = pd.Series([100.0, 95.0, 90.0, 50.0], index=["2005-12-30", "2006-01-03", "2006-01-04", "2006-02-01"])
    assert m.full_mdd(c, "2006-01-31") == pytest.approx(-0.10)


def test_forward_reference_backtest_mdd_is_s_u1_deepest(synth, monkeypatch):
    """修訂 2：run_all 的 forward_reference.backtest_mdd 取自 s_u1.u1.mdd_deepest（不是樣本內 mdd）。"""
    real = m.d10_s_u1_report

    def fake(*a, **k):
        out = real(*a, **k)
        out["u1"]["mdd_deepest"] = -0.987
        return out

    monkeypatch.setattr(m, "d10_s_u1_report", fake)
    r = m.run_all(REG, synth["px"], synth["fx"], synth["rf"], answer_path="/nonexistent/answer.json", light=True)
    assert r["forward_reference"]["backtest_mdd"] == -0.987
    assert r["main"].is_["strategy"]["mdd"] != -0.987


def test_freeze_e10_backtest_mdd_is_s_u1_deepest(synth, tmp_path, monkeypatch):
    """修訂 2：凍結欄位 d10_s_u1_freeze.e10_backtest_mdd、forward_reference.backtest_mdd 都＝evaluation.D10.s_u1.u1.mdd_deepest，
    不是樣本內 MDD（分析師 adv2-amend2-review.md N6：合成資料裡兩者剛好相同，要把四段最深改成別的數才分得出來）。"""
    real = m.d10_s_u1_report

    def fake(*a, **k):
        out = real(*a, **k)
        out["u1"]["mdd_deepest"] = -0.987
        return out

    monkeypatch.setattr(m, "d10_s_u1_report", fake)
    tw = make_tw()
    monkeypatch.setattr(m, "tw_inputs", lambda: (tw, list(tw["etf_rule"].index)))
    files = _write_inputs(tmp_path, synth["px"], synth["cal"])
    res = m.run_from_files(REG, m.REG_SHA256, files, None)
    assert res["evaluation"]["D10"]["s_u1"]["u1"]["mdd_deepest"] == -0.987
    assert res["d10_s_u1_freeze"]["e10_backtest_mdd"] == -0.987
    assert res["data"]["forward_reference"]["backtest_mdd"] == -0.987
    assert res["main_version"]["is"]["strategy"]["mdd"] != -0.987
