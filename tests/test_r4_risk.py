"""第四輪 R4-H1（規格 v4 第 6 節）：research/r4_risk.py、research/r4_q3.py 的單元測試。

假資料測試的本金一律 500,000（U5）。用到真資料的測試只檢查「相等／不相等」、次數、日期，不印任何報酬或跌幅。
"""

from __future__ import annotations

import inspect
import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from twswing.analysis.etf import EtfStrategy, target_assets
from twswing.analysis.panel import build_panel
from twswing.research import r4_q3, r4_risk as m
from twswing.research.r4_risk import (
    CORE, LEVERED, FractionOddLot, Limits, R4Abort, R4Engine, RawOddLot, Setup, actual_limits, no_odd_lot,
    run_accounts,
)
from twswing.sim import portfolios as pf
from twswing.sim.engine import Book, Costs, Engine, Order, Position, State

ROOT = Path(__file__).resolve().parents[1]
CAP = 500_000
FREE = Costs(commission_rate=0, commission_discount=1.0, min_commission=0, etf_tax=0, slippage=0)
MAIN = Costs(commission_rate=0.001425, commission_discount=1.0, min_commission=20, etf_tax=0.001, slippage=0.001)


# ---------------------------------------------------------------- 假資料

def bar(closes, opens=None, highs=None, lows=None):
    """None 的那天停牌（沒有資料列 → build_panel 給 NaN）。"""
    opens = list(closes) if opens is None else list(opens)
    highs = [None if c is None else max(o, c) for o, c in zip(opens, closes)] if highs is None else list(highs)
    lows = [None if c is None else min(o, c) for o, c in zip(opens, closes)] if lows is None else list(lows)
    return {"open": opens, "high": highs, "low": lows, "close": list(closes)}


def locked(price):
    return {"o": price, "h": price, "l": price, "c": price}


def mkpanel(dates, px: dict, taiex=None):
    rows = []
    tx = taiex if taiex is not None else [100.0] * len(dates)
    for i, d in enumerate(dates):
        rows.append(("TAIEX", d, tx[i], tx[i], tx[i], tx[i], 1000, 1000))
    for sid, p in px.items():
        for i, d in enumerate(dates):
            if p["close"][i] is None:
                continue
            rows.append((sid, d, p["open"][i], p["high"][i], p["low"][i], p["close"][i], 1000, 1000))
    df = pd.DataFrame(rows, columns=["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"])
    return build_panel(df)


def setup_for(panel, costs=FREE, odd=no_odd_lot, lim=None, capital=CAP):
    dates = [str(d) for d in panel.dates]
    return Setup(Book(panel), lim or actual_limits(dates), costs, odd, 0.002, 0.01, capital, 0.10)


def bdays(start, n):
    return [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, periods=n)]


def tg(dates, vals):
    return pd.Series(vals, index=dates)


def trades_on(run, day, side=None):
    return [t for t in run.trades if t.date == day and (side is None or t.side == side)]


def flat(n, v=10.0):
    return bar([v] * n)


def with_day(p: dict, i: int, o=None, h=None, l=None, c=None, halt=False):
    p = {k: list(v) for k, v in p.items()}
    if halt:
        for k in p:
            p[k][i] = None
        return p
    for k, v in (("open", o), ("high", h), ("low", l), ("close", c)):
        if v is not None:
            p[k][i] = v
    return p


def lock(p, i, price):
    return with_day(p, i, price, price, price, price)


# ---------------------------------------------------------------- 1～3 週版、週六、ISO 53 週

WEEK_DATES = (["2021-03-01", "2021-03-02", "2021-03-03", "2021-03-04", "2021-03-05"]  # A：週一～五
              + ["2021-03-08", "2021-03-09", "2021-03-10", "2021-03-11"]  # B：週五休市
              # C：2021-03-15～19 整週休市
              + ["2021-03-23", "2021-03-24", "2021-03-25", "2021-03-26"])  # D：週一休市


def test_weekly_signal_days_main_and_holidays():
    d = WEEK_DATES
    assert [d[i] for i in m.weekly_signal_days(d)] == ["2021-03-05", "2021-03-11", "2021-03-26"]


def test_weekly_phase_skips_week_without_earlier_day():
    d = WEEK_DATES
    assert [d[i] for i in m.weekly_signal_days(d, 0)] == ["2021-03-01", "2021-03-08"]  # D 週沒有週一 → 不看
    assert [d[i] for i in m.weekly_signal_days(d, 2)] == ["2021-03-03", "2021-03-10", "2021-03-24"]


def test_weekly_flip_wednesday_buys_next_week_first_day_and_holiday_week_keeps_position():
    d = WEEK_DATES
    n = len(d)
    daily = tg(d, [CORE] * 2 + [LEVERED] * (n - 2))  # 週三（03-03）翻多
    tw = m.weekly_targets(daily, m.weekly_signal_days(d))
    assert list(tw[:4]) == [CORE] * 4 and tw["2021-03-05"] == LEVERED
    p = mkpanel(d, {CORE: flat(n), LEVERED: flat(n)})
    r = run_accounts(setup_for(p), tw, 1.0)
    buys = [t for t in r.trades if t.sid == LEVERED and t.side == "buy"]
    assert [t.date for t in buys] == ["2021-03-08"]  # 下週第一個交易日開盤
    # 整週休市（C 週）沒有訊號日，持倉不變
    assert not [t for t in r.trades if t.date >= "2021-03-09"]


def test_saturday_is_week_signal_day_and_us_alignment():
    d = ["2016-01-25", "2016-01-26", "2016-01-27", "2016-01-28", "2016-01-29", "2016-01-30", "2016-02-01"]
    assert d[m.weekly_signal_days(d)[0]] == "2016-01-30"
    us = pd.DataFrame({"stock_id": "^SOX", "date": ["2016-01-27", "2016-01-28", "2016-01-29", "2016-02-01"],
                       "close": [100.0, 101.0, 103.02, 110.0], "adj_close": np.nan})
    s = m.us_overnight(d, us, "^SOX")
    assert s["2016-01-30"] == pytest.approx(103.02 / 101 - 1)  # 週六配上週五美股
    assert s["2016-02-01"] == 0.0  # 接著的週一配 0（美股 02-01 是 d＝t，不准用）


def test_iso_week_53():
    assert m.iso_key("2015-12-28") == m.iso_key("2016-01-03") == (2015, 53)
    assert m.iso_key("2016-01-04") == (2016, 1)
    d = ["2015-12-28", "2015-12-29", "2015-12-30", "2015-12-31", "2016-01-04"]
    assert [d[i] for i in m.weekly_signal_days(d)] == ["2015-12-31", "2016-01-04"]


# ---------------------------------------------------------------- 4 晚一天、5 換檔定義

def test_delay_trades_two_days_after_signal():
    d = bdays("2021-03-01", 7)
    daily = tg(d, [CORE] * 2 + [LEVERED] * 5)  # 第 k＝2 天翻多
    td = m.delayed(daily)
    assert list(td) == [CORE] * 3 + [LEVERED] * 4
    p = mkpanel(d, {CORE: flat(7), LEVERED: flat(7)})
    r = run_accounts(setup_for(p), td, 1.0)
    assert not trades_on(r, d[3])  # 第 k+1 天沒有交易
    assert [t.sid for t in trades_on(r, d[4], "buy")] == [LEVERED]  # 第 k+2 天開盤


def test_switch_definition_fake_and_real():
    d = bdays("2021-03-01", 8)
    t = tg(d, [CORE, CORE, LEVERED, LEVERED, CORE, LEVERED, LEVERED, CORE])
    assert len(m.switch_days(t)) == 4
    p = mkpanel(d, {CORE: flat(8), LEVERED: flat(8)})
    r = run_accounts(setup_for(p), t, 1.0)
    assert m.trade_stats(r, t)["fill_rounds"] == 5


def test_switch_count_real_data(real):
    sw = m.switch_days(real["t"])
    assert len(sw) == 14
    assert [real["dates"][i] for i in sw] == real["reg"]["definitions"]["expected_switch_dates"]
    saved = json.loads((ROOT / "results" / "allocations.json").read_text(encoding="utf-8"))
    assert all(v["switches"] == len(sw) + 1 for v in saved["fill_rule"].values())


# ---------------------------------------------------------------- 6 偏離門檻

def _threshold_run(x_close):
    d = bdays("2021-03-01", 5)
    lev = bar([10, 10, 10, x_close, x_close])
    p = mkpanel(d, {CORE: flat(5), LEVERED: lev})
    return d, run_accounts(setup_for(p), tg(d, [LEVERED] * 5), 0.5, "threshold")


def test_threshold_599_no_trigger_600_trigger():
    _, r = _threshold_run(0.599 * 10 / 0.401)
    assert r.rebalances == []
    d, r = _threshold_run(15.0)  # 規則那份 375,000／625,000＝60.0%
    assert [(x["trigger"], x["date"]) for x in r.rebalances] == [(d[3], d[4])]
    rule_value = r.sleeve_equity[0][4]
    assert abs(rule_value - r.curve.iloc[4] / 2) <= 15.0  # 調回 50%±一股


def test_threshold_does_no_annual_rebalance():
    d = ["2020-12-28", "2020-12-29", "2020-12-30", "2021-01-04", "2021-01-05"]
    lev = bar([10, 10, 11, 11, 11])  # 偏離約 2.4 個百分點：> 1% 但 < 10 個百分點
    p = mkpanel(d, {CORE: flat(5), LEVERED: lev})
    t = tg(d, [LEVERED] * 5)
    assert run_accounts(setup_for(p), t, 0.5, "threshold").rebalances == []
    assert [x["date"] for x in run_accounts(setup_for(p), t, 0.5, "annual").rebalances] == ["2021-01-04"]


# ---------------------------------------------------------------- 7 軋差、8 再平衡重構不改現狀

YEAR_DATES = ["2020-12-21", "2020-12-22", "2020-12-23", "2020-12-24", "2020-12-28", "2021-01-04", "2021-01-05",
              "2021-01-06"]


def _both_0050(lock_jan=False):
    d = YEAR_DATES
    lev = bar([10, 10, 13, 13, 13, 13, 13, 13])
    core = flat(8)
    if lock_jan:
        core = lock(core, 5, 9.0)
        core = with_day(core, 6, 9.0, 9.0, 9.0, 9.0)
        core = with_day(core, 7, 9.0, 9.0, 9.0, 9.0)
    p = mkpanel(d, {CORE: core, LEVERED: lev})
    t = tg(d, [LEVERED] * 3 + [CORE] * 5)  # 12-24 收盤換 0050 → 12-28 開盤換
    return d, run_accounts(setup_for(p), t, 0.5, "annual")


def test_netting_both_0050_zero_trades():
    d, r = _both_0050()
    jan = d[5]
    assert trades_on(r, jan) == []
    assert [x["date"] for x in r.transfers] == [jan] and r.transfers[0]["stock_id"] == CORE
    assert r.shares[CORE][5] == r.shares[CORE][4]  # 總股數不變
    assert r.rebalances[0]["status"] == "done" and r.rebalances[0]["netted"] == 1
    assert abs(r.sleeve_equity[0][5] - r.sleeve_equity[1][5]) <= 10.0  # 兩份股數改了、調回一半一半
    assert sum(e.fees for e in r.engines) == 0


def test_netting_only_when_same_stock():
    d = YEAR_DATES
    lev = bar([10, 10, 12, 14, 14, 14, 14, 14])
    p = mkpanel(d, {CORE: flat(8), LEVERED: lev})
    r = run_accounts(setup_for(p, MAIN), tg(d, [LEVERED] * 8), 0.5, "annual")
    jan = trades_on(r, d[5])
    assert {(t.sid, t.side) for t in jan} == {(LEVERED, "sell"), (CORE, "buy")}
    assert r.transfers == []


def _loop(make_engines, fn, panel, weights):
    book = Book(panel)
    engines = make_engines(book)
    states = [State(cash=CAP * w, equity=CAP * w) for w in weights]
    dates = book.dates
    trades, curve = [], []
    for i in range(len(dates)):
        started = all(st.last_date is not None for st in states)
        for eng, st in zip(engines, states):
            eng.open_phase(i, st, trades)
        if started and i > 0 and dates[i][:4] != dates[i - 1][:4]:
            fn(i, engines, weights, states, trades)
        curve.append(sum(eng.close_phase(i, st, trades) for eng, st in zip(engines, states)))
    return curve, [(t.date, t.sid, t.side, t.shares, t.price, t.fee, t.reason, t.sleeve) for t in trades]


def _random_panel(seed=3, n=560, start="2019-12-02"):
    rng = np.random.default_rng(seed)
    d = bdays(start, n)
    r = rng.normal(0.0008, 0.009, n)
    c50 = 50 * np.exp(np.cumsum(r))
    cl = 20 * np.cumprod(1 + 2 * r)
    tx = 10000 * np.exp(np.cumsum(r))
    o50 = np.r_[c50[0], c50[:-1] * np.exp(rng.normal(0, 0.002, n - 1))]
    ol = np.r_[cl[0], cl[:-1] * (1 + 2 * (o50[1:] / c50[:-1] - 1))]
    return d, mkpanel(d, {CORE: bar(c50.round(4), o50.round(4)), LEVERED: bar(cl.round(4), ol.round(4))}, list(tx))


@pytest.mark.parametrize("kind", ["engine_costs", "r4engine_main"])
def test_r4_rebalance_equals_old_rebalance_without_netting(kind):
    d, p = _random_panel()
    rule_t = tg(d, [LEVERED] * len(d))  # 年初規則那份拿 00631L、另一份 0050：沒有同檔相抵
    core_t = tg(d, [CORE] * len(d))
    lim = actual_limits(d)

    def make(book):
        if kind == "engine_costs":
            return [Engine(book, EtfStrategy(rule_t), Costs(), label="rule"),
                    Engine(book, EtfStrategy(core_t), Costs(), label="0050")]
        return [R4Engine(book, EtfStrategy(rule_t), MAIN, lim, FractionOddLot(0.05, 0.002), label="rule"),
                R4Engine(book, EtfStrategy(core_t), MAIN, lim, FractionOddLot(0.05, 0.002), label="0050")]

    c_old, t_old = _loop(make, pf._rebalance, p, [0.5, 0.5])
    c_new, t_new = _loop(make, lambda *a: m.r4_rebalance(*a), p, [0.5, 0.5])
    assert any(x[6] == "年度再平衡" for x in t_old)  # 真的有再平衡成交
    assert c_old == c_new
    assert t_old == t_new


# ---------------------------------------------------------------- 9 ETF 漲跌停

def _switch_case(core=None, lev=None, dates=None, targets=None, w=1.0, lim=None, costs=FREE):
    d = dates or bdays("2021-03-01", 6)
    n = len(d)
    p = mkpanel(d, {CORE: core or flat(n), LEVERED: lev or flat(n)})
    t = targets if targets is not None else tg(d, [CORE] * 2 + [LEVERED] * (n - 2))  # 第 2 天收盤換 → 第 3 天開盤
    return d, run_accounts(setup_for(p, costs, lim=lim), t, w)


def test_open_limit_up_buy_waits_one_day():
    d, r = _switch_case(lev=with_day(flat(6), 3, o=12.0, h=12.0))  # 開盤 +20%
    assert [t.side for t in trades_on(r, d[3])] == ["sell"]
    assert [t.sid for t in trades_on(r, d[4], "buy")] == [LEVERED]
    assert [(e["kind"], e["date"]) for e in r.log] == [("buy_limit", d[3])]


def test_locked_limit_down_sell_waits_and_buy_waits_for_sell():
    d, r = _switch_case(core=lock(flat(6), 3, 9.0))
    assert trades_on(r, d[3]) == []
    assert {(e["kind"], e["date"]) for e in r.log} == {("sell_limit", d[3]), ("wait_sell", d[3])}
    assert [(t.side, t.sid) for t in trades_on(r, d[4])] == [("sell", CORE), ("buy", LEVERED)]


def test_locked_limit_up_sell_fills_and_locked_down_buy_fills():
    d, r = _switch_case(core=lock(flat(6), 3, 11.0), lev=lock(flat(6), 3, 8.0))
    assert [(t.side, t.sid) for t in trades_on(r, d[3])] == [("sell", CORE), ("buy", LEVERED)]
    assert r.log == []


def test_limits_before_2015_06_01_and_lim_array_override():
    early = bdays("2015-05-20", 4)
    late = bdays("2015-06-08", 4)
    core = with_day(flat(4), 1, o=10.7, h=10.7)  # 開盤 +7%
    t = lambda d: tg(d, [CORE] * 4)  # noqa: E731
    _, r = _switch_case(core=core, dates=early, targets=t(early))
    assert [e["kind"] for e in r.log] == ["buy_limit"]
    _, r = _switch_case(core=core, dates=late, targets=t(late))
    assert r.log == []
    lim5 = Limits(np.full((4, 2), 0.05), {CORE: 0, LEVERED: 1})  # 給不同的 lim 陣列就照陣列判斷（不看日期）
    _, r = _switch_case(core=core, dates=late, targets=t(late), lim=lim5)
    assert [e["kind"] for e in r.log] == ["buy_limit"]


def test_original_engine_etf_unchanged_and_r4engine_never_calls_limit_pct():
    d = bdays("2021-03-01", 3)
    p = mkpanel(d, {CORE: with_day(flat(3), 1, o=11.0, h=11.0), LEVERED: flat(3)})
    book = Book(p)
    eng = Engine(book, EtfStrategy(tg(d, [CORE] * 3)))
    assert eng.opens_limit_up(1, CORE) is False
    r4 = R4Engine(book, EtfStrategy(tg(d, [CORE] * 3)), FREE, actual_limits(d))
    assert r4.opens_limit_up(1, CORE) is True
    assert "limit_pct" not in inspect.getsource(R4Engine)


# ---------------------------------------------------------------- 9b 被擋單之後（2.1）

@pytest.mark.parametrize("blocked", ["locked", "halt"])
def test_9b1_switch_sell_blocked_no_buy_then_full_cash(blocked):
    core = lock(flat(6), 3, 9.0) if blocked == "locked" else with_day(flat(6), 3, halt=True)
    d, r = _switch_case(core=core, costs=MAIN)
    assert trades_on(r, d[3], "buy") == []
    assert "wait_sell" in [e["kind"] for e in r.log]
    sell, buy = trades_on(r, d[4], "sell"), trades_on(r, d[4], "buy")
    assert len(sell) == 1 and len(buy) == 1
    assert r.cash[4] < buy[0].price + 20 + 0.002 * r.curve.iloc[4]  # 用全部現金買（不是零頭）


def test_9b2_signal_flips_back_cancels_sell():
    d = bdays("2021-03-01", 6)
    t = tg(d, [CORE, CORE, LEVERED, CORE, CORE, CORE])
    d, r = _switch_case(core=lock(flat(6), 3, 9.0), targets=t)
    assert ("cancel", d[3]) in [(e["kind"], e["date"]) for e in r.log]
    assert trades_on(r, d[4]) == []


def test_9b3_idle_cash_topup():
    d = bdays("2021-03-01", 3)
    p = mkpanel(d, {CORE: flat(3), LEVERED: flat(3)})
    book = Book(p)

    def go(frac):
        eng = R4Engine(book, EtfStrategy(tg(d, [CORE] * 3)), MAIN, actual_limits(d))
        cash = CAP * frac
        st = State(cash=cash, positions={CORE: Position(CORE, int((CAP - cash) / 10), 10.0, d[0])})
        trades = []
        eng.close_phase(0, st, trades)
        eng.open_phase(1, st, trades)
        eng.close_phase(1, st, trades)
        return st, trades, eng

    st, trades, eng = go(0.0101)
    assert [t.reason for t in trades] == ["補買"] and [e["kind"] for e in eng.log] == ["topup"]
    assert st.cash < 0.002 * st.equity
    st, trades, eng = go(0.0099)
    assert trades == [] and eng.log == []


def _annual(core, lev, w=0.5):
    d = YEAR_DATES
    p = mkpanel(d, {CORE: core, LEVERED: lev})
    return d, run_accounts(setup_for(p), tg(d, [LEVERED] * 8), w, "annual")


LEV_UP = bar([10, 10, 12, 14, 14, 14, 14, 14])


@pytest.mark.parametrize("case", ["trim_locked_down", "add_open_limit_up", "halt"])
def test_9b4_rebalance_postponed_whole(case):
    core, lev = flat(8), LEV_UP
    if case == "trim_locked_down":
        lev = lock(lev, 5, 11.2)
        lev = with_day(lev, 6, 11.2, 11.2, 11.2, 11.2)
        lev = with_day(lev, 7, 11.2, 11.2, 11.2, 11.2)
    elif case == "add_open_limit_up":
        core = with_day(core, 5, o=11.0, h=11.0)
    else:
        lev = with_day(lev, 5, halt=True)
    d, r = _annual(core, lev)
    jan = d[5]
    assert trades_on(r, jan) == []
    assert r.shares[CORE][5] == r.shares[CORE][4] and r.shares[LEVERED][5] == r.shares[LEVERED][4]
    assert r.cash[5] == r.cash[4]
    assert [e["date"] for e in r.log if e["kind"] == "rebalance_postponed"] == [jan]
    assert len(r.rebalances) == 1 and r.rebalances[0]["date"] == d[6] and r.rebalances[0]["delay_days"] == 1
    assert trades_on(r, d[6])


def test_9b5_transfer_stock_locked_is_not_blocked():
    d, r = _both_0050(lock_jan=True)
    assert trades_on(r, d[5]) == []
    assert [x["date"] for x in r.transfers] == [d[5]]
    assert not [e for e in r.log if e["kind"] == "rebalance_postponed"]
    assert r.rebalances[0]["delay_days"] == 0


def test_9b6_threshold_postponed_two_days_then_watch_again():
    d = bdays("2021-03-01", 9)
    c = [10, 10, 11.9, 11.9 * 1.19, 11.9 * 1.19 ** 2, None, None, None, None]
    c[7] = c[4] * 1.6
    c[8] = c[7]
    lev = bar(c, opens=[10, 10, 11.9, 11.9 * 1.19, 11.9 * 1.19 ** 2, None, None, c[4], c[7]])
    p = mkpanel(d, {CORE: flat(9), LEVERED: lev})
    r = run_accounts(setup_for(p), tg(d, [LEVERED] * 9), 0.5, "threshold")
    assert [(x["trigger"], x["date"], x["delay_days"]) for x in r.rebalances] == [(d[4], d[7], 2), (d[7], d[8], 0)]
    assert [e["date"] for e in r.log if e["kind"] == "rebalance_postponed"] == [d[5], d[6]]


def test_9b7_third_ticker_aborts():
    d = bdays("2021-03-01", 3)
    p = mkpanel(d, {CORE: flat(3), LEVERED: flat(3)})
    with pytest.raises(R4Abort):
        run_accounts(setup_for(p), tg(d, [CORE, "00632R", CORE]), 0.5)


def test_9b8_cancel_uses_versions_own_targets():
    d = bdays("2021-03-01", 6)
    tw = tg(d, [CORE, CORE, LEVERED, CORE, CORE, CORE])  # 週版今天目標翻回 0050
    daily = tg(d, [CORE, CORE, LEVERED, LEVERED, LEVERED, LEVERED])
    core = lock(flat(6), 3, 9.0)
    _, r = _switch_case(core=core, targets=tw)
    assert "cancel" in [e["kind"] for e in r.log]
    _, r = _switch_case(core=core, targets=daily)
    assert "cancel" not in [e["kind"] for e in r.log]


# ---------------------------------------------------------------- 10 零股、買進股數

def test_odd_lot_actual_shares():
    d = bdays("2021-03-01", 1)
    phi = pd.DataFrame({CORE: [1 / 22], LEVERED: [1.0]}, index=d)
    raw = pd.DataFrame({CORE: [440.0], LEVERED: [20.0]}, index=d)
    odd = RawOddLot(phi, raw, 0.002, 0.0)
    assert odd.actual_shares(0, CORE, 22_000) == 1000
    assert odd(0, CORE, 22_000, 22_000 * 20.0, "buy") == (0.0, 0.0)
    assert odd.actual_shares(0, CORE, 23_100) == 1050
    v, extra = odd(0, CORE, 23_100, 23_100 * 20.0, "buy")
    assert v == pytest.approx(50 * 440.0) and extra == pytest.approx(50 * 440.0 * 0.002)


@pytest.mark.parametrize("cash", [300_000, 500_000, 1_000_000])
@pytest.mark.parametrize("price", [0.971, 11.67, 45.0])
def test_buy_shares_never_negative_cash(cash, price):
    d = bdays("2021-03-01", 2)
    p = mkpanel(d, {CORE: bar([price, price]), LEVERED: flat(2)})
    eng = R4Engine(Book(p), EtfStrategy(tg(d, [CORE] * 2)), MAIN, actual_limits(d), FractionOddLot(1.0, 0.002))
    st = State(cash=float(cash), equity=float(cash))
    st.pending = [Order(CORE, "buy", value=None)]
    trades = []
    eng.open_phase(1, st, trades)
    px = price * 1.001
    assert len(trades) == 1 and st.cash >= 0
    assert st.cash < px + max(20, px * 0.001425) + 0.002 * cash


def test_any_fill_keeps_cash_nonnegative_real_odd_lot(real):
    run = m.run_accounts(real["setup"], real["t"], 0.5)
    assert all(e.trade_value > 0 for e in run.engines)
    assert bool(np.all(run.cash >= 0))


# ---------------------------------------------------------------- 11、12 拔靴

class _StubRng:
    def __init__(self, start):
        self.start = start

    def integers(self, lo, hi, size):
        return np.full(size, self.start)


def test_bootstrap_same_seed_and_circular():
    a = m.bootstrap_paths(100, 20, 3, 20261219)
    b = m.bootstrap_paths(100, 20, 3, 20261219)
    assert all((x == y).all() for x, y in zip(a, b))
    assert (m.block_indices(50, 50, _StubRng(0)) == np.arange(50)).all()  # L＝N、起點 0 → 原序列
    assert list(m.block_indices(10, 5, _StubRng(8))[:5]) == [8, 9, 0, 1, 2]  # 超過尾端接回頭


def _eq_nan(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return bool(np.all((np.isnan(a) & np.isnan(b)) | np.isclose(a, b, rtol=1e-9, atol=0)))


def test_bootstrap_vectors_bound_by_day_and_flags_follow(real):
    vec = real["vec"]
    idx = m.bootstrap_paths(vec.n, 60, 1, 20261219)[0]
    fake, lim = m.rebuild_panel(real["dates"], vec, idx)
    v2 = m.build_vectors(fake, lim)
    assert _eq_nan(v2.mkt_r, vec.mkt_r[idx])
    for name in ("po", "oh", "ol", "oc", "lim"):
        assert _eq_nan(getattr(v2, name), getattr(vec, name)[idx]), name
    assert (v2.flag == vec.flag[idx]).all()


def test_bootstrap_calendar_is_actual_calendar(real):
    vec = real["vec"]
    idx = m.bootstrap_paths(vec.n, 60, 1, 20261219)[0]
    fake, _ = m.rebuild_panel(real["dates"], vec, idx)
    fd = [str(x) for x in fake.dates]
    assert fd == real["dates"] and len(fd) == 2913
    jan = [fd[i] for i in range(1, len(fd)) if fd[i][:4] != fd[i - 1][:4]]
    assert jan == ["2016-01-04", "2017-01-03", "2018-01-02", "2019-01-02", "2020-01-02", "2021-01-04", "2022-01-03",
                   "2023-01-03", "2024-01-02", "2025-01-02", "2026-01-02"]
    assert m.weekly_signal_days(fd) == m.weekly_signal_days(real["dates"])


def test_bootstrap_limit_follows_vector_lim_not_date(real):
    vec = real["vec"]
    idx = np.arange(vec.n)
    fake, lim = m.rebuild_panel(real["dates"], vec, idx)
    book = Book(fake)
    g = (fake.open[CORE] / fake.close[CORE].ffill().shift(1) - 1).to_numpy()
    i = int(np.nanargmax(np.where(g < 0.03, g, -1)))  # 開盤漲幅 < 3% 裡最大的一天
    st = EtfStrategy(tg(real["dates"], [CORE] * len(real["dates"])))
    assert R4Engine(book, st, MAIN, lim).opens_limit_up(i, CORE) is False
    tight = m.Vectors(vec.mkt_r, vec.po, vec.oh, vec.ol, vec.oc, vec.flag, np.full_like(vec.lim, 0.01), vec.day0)
    _, lim2 = m.rebuild_panel(real["dates"], tight, idx)
    assert R4Engine(book, st, MAIN, lim2).opens_limit_up(i, CORE) is True


def test_identity_rebuild_matches_real_panel(real):
    vec = real["vec"]
    fake, lim = m.rebuild_panel(real["dates"], vec, np.arange(vec.n))
    p = real["data"].panel
    ok = True
    for f in ("open", "high", "low", "close"):
        ok &= _eq_nan(getattr(fake, f)[[CORE, LEVERED]].to_numpy(), getattr(p, f)[[CORE, LEVERED]].to_numpy())
    ok &= _eq_nan(fake.close["TAIEX"].to_numpy(), p.close["TAIEX"].to_numpy())
    ok &= bool((lim.arr == real["lim"].arr).all())
    t_fake = target_assets(real["rule"], fake.market)
    ok &= list(t_fake) == list(real["t"])
    for w in (0.0, 0.3, 0.5, 0.7, 1.0):
        st_real = Setup(Book(p), real["lim"], MAIN, FractionOddLot(0.05, 0.002))
        st_fake = Setup(Book(fake), lim, MAIN, FractionOddLot(0.05, 0.002))
        a = run_accounts(st_real, real["t"], w).curve.to_numpy()
        b = run_accounts(st_fake, t_fake, w).curve.to_numpy()
        ok &= bool(np.all(np.abs(b / a - 1) < 1e-9))
    assert ok


# ---------------------------------------------------------------- 14 美股對齊

def test_us_alignment_rules():
    tw = ["2021-02-05", "2021-02-08", "2021-02-17", "2021-02-18", "2021-04-02"]
    us = pd.DataFrame({"stock_id": "^IXIC",
                       "date": ["2021-02-04", "2021-02-05", "2021-02-08", "2021-02-09", "2021-02-10", "2021-02-11",
                                "2021-02-12", "2021-02-16", "2021-02-17", "2021-02-18", "2021-04-01", "2021-04-05"],
                       "close": [100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111.0], "adj_close": np.nan})
    s = m.us_overnight(tw, us, "^IXIC")
    assert s["2021-02-08"] == pytest.approx(101 / 100 - 1)  # 週一配上週五
    assert s["2021-02-17"] == pytest.approx(107 / 101 - 1)  # 春節後第一天：02-08～02-16 連乘（含美股休市 02-15）
    assert s["2021-02-18"] == pytest.approx(108 / 107 - 1)  # d＝02-17
    # 台股休、美股開（04-01 之前台股休 02-19～04-01）→ 併入下一個台股日
    assert s["2021-04-02"] == pytest.approx(110 / 108 - 1)
    tw2 = ["2021-04-01", "2021-04-02"]
    us2 = pd.DataFrame({"stock_id": "TSM", "date": ["2021-03-31", "2021-04-01", "2021-04-02"],
                        "close": np.nan, "adj_close": [100.0, 101.0, 150.0]})
    assert m.us_overnight(tw2, us2, "TSM")["2021-04-02"] == pytest.approx(0.01)  # 絕不取 d＝t（04-02）
    us3 = us2.copy()
    us3.loc[us3["date"] == "2021-04-02", "adj_close"] = 1.0  # 改掉 d＝t 那天 → 不變
    assert m.us_overnight(tw2, us3, "TSM")["2021-04-02"] == pytest.approx(0.01)
    us4 = pd.DataFrame({"stock_id": "TSM", "date": ["2021-03-30", "2021-03-31"], "close": np.nan,
                        "adj_close": [100.0, 101.0]})  # 美股休市而台股開 → 0
    assert m.us_overnight(["2021-03-31", "2021-04-01", "2021-04-02"], us4, "TSM")["2021-04-02"] == 0.0


# ---------------------------------------------------------------- 15 未來資料擾動（偷看未來）

def _perturbed(panel, k, seed=11):
    rng = np.random.default_rng(seed)
    out = {}
    for f in ("open", "high", "low", "close"):
        df = getattr(panel, f).copy()
        out[f] = df
    n = len(panel.dates)
    for c in out["close"].columns:
        base = out["close"][c].ffill().iloc[k]
        walk = base * np.exp(np.cumsum(rng.normal(0, 0.03, n - k - 1)))
        opn = walk * np.exp(rng.normal(0, 0.02, n - k - 1))
        for f, v in (("close", walk), ("open", opn), ("high", np.maximum(walk, opn) * 1.01),
                     ("low", np.minimum(walk, opn) * 0.99)):
            col = out[f][c].to_numpy().copy()
            mask = ~np.isnan(col[k + 1:]) if c != "TAIEX" else np.ones(n - k - 1, bool)
            col[k + 1:] = np.where(mask, v, np.nan)
            out[f][c] = col
    from twswing.analysis.panel import Panel  # noqa: PLC0415

    return Panel(dates=panel.dates, open=out["open"], high=out["high"], low=out["low"], close=out["close"],
                 raw_close=panel.raw_close, volume=panel.volume, turnover=panel.turnover)


def _versions(panel, rule, dates, window):
    t = target_assets(rule, panel.market)
    tw = m.weekly_targets(t, m.weekly_signal_days(dates))
    tb = tw.copy()
    a, b = window
    tb.iloc[a:b] = t.iloc[a:b].to_numpy()  # 拿掉最有利一次：k* 的視窗固定（k* 本身是全期事後挑的）
    out = {"daily": (t, "annual"), "delay": (m.delayed(t), "annual"), "weekly": (tw, "annual"),
           "drop_best": (tb, "annual"), "threshold": (t, "threshold")}
    for ph in range(5):
        out[f"phase{ph}"] = (m.weekly_targets(t, m.weekly_signal_days(dates, ph)), "annual")
    return out


def test_future_perturbation_no_lookahead(real):
    p = real["data"].panel
    dates = real["dates"]
    k = dates.index("2020-03-11")  # 換檔訊號日
    q = _perturbed(p, k)
    window = (k, k + 3)
    va, vb = _versions(p, real["rule"], dates, window), _versions(q, real["rule"], dates, window)
    for name in va:
        ta, ra = va[name]
        tb_, rb = vb[name]
        assert list(ta[:k + 1]) == list(tb_[:k + 1]), name
        a = run_accounts(Setup(Book(p), real["lim"], MAIN, FractionOddLot(0.05, 0.002)), ta, 0.5, ra)
        b = run_accounts(Setup(Book(q), real["lim"], MAIN, FractionOddLot(0.05, 0.002)), tb_, 0.5, ra)
        cut = dates[k]
        ka = [(t.date, t.sid, t.side, t.shares, t.price) for t in a.trades if t.date <= cut]
        kb = [(t.date, t.sid, t.side, t.shares, t.price) for t in b.trades if t.date <= cut]
        assert ka == kb, name
        assert a.pending_log[:k + 1] == b.pending_log[:k + 1], name
        assert bool((a.curve.to_numpy()[:k + 1] == b.curve.to_numpy()[:k + 1]).all()), name


# ---------------------------------------------------------------- 16～19

def test_event_drop_uses_full_period_peak():
    s = pd.Series([100, 120, 110, 100, 105.0],
                  index=["2020-01-02", "2020-02-03", "2020-09-01", "2020-10-01", "2020-12-01"])
    ev = m.event_drops(s, [("2020-09-01", "2020-12-31", "")])[0]
    assert ev["drop"] == round(100 / 120 - 1, 4) and ev["peak"] == "2020-02-03" and ev["trough"] == "2020-10-01"


def test_money_conversion():
    assert m.to_yuan(-0.3781) == 378_000
    assert m.to_wan(m.to_yuan(-0.3781)) == 37.8


def test_leverage_split_and_zero_drift(real):
    d = ["2021-03-01", "2021-03-02", "2021-03-03"]
    p = mkpanel(d, {CORE: bar([10, 11, 9.9]), LEVERED: bar([10, 12, 9.6])})
    row = m.leverage_split(p)[0]
    assert row["daily_2x"] == round(1.2 * 0.8 - 1, 4)
    assert row["path_effect"] == round((1.2 * 0.8 - 1) - 2 * (1.1 * 0.9 - 1), 4)
    assert row["product_cost"] == 0.0
    z = m.zero_drift(real["vec"])
    assert abs(float(np.sum(np.log1p(z.mkt_r)))) < 1e-9
    ok = z.flag[:, 0]
    assert abs(float(np.sum(np.log(z.po[ok, 0] * z.oc[ok, 0])))) < 1e-9


def test_confidence_ranks():
    assert m.ci_ranks(2000, 0.95) == (1881, 1919)


# ---------------------------------------------------------------- 20 輸出、第 3 題

def _fake_risk(reg_sha="x"):
    actual, weights = {}, {}
    for w, h, p95 in (("0", 300_000, 350_000), ("30", 380_000, 420_000), ("50", 450_000, 500_000),
                      ("70", 520_000, 600_000), ("100", 600_000, 700_000)):
        actual[w] = {"all": {"drawdown": {"yuan": h}, "underwater": {"longest_days": 100},
                             "worst_year": {"yuan": 100_000}, "worst_1d": {"yuan": 50_000},
                             "events": [{"yuan": 10_000, "note": ""}]},
                     "worst_night": {"yuan": 20_000}}
        weights[w] = {"drawdown": {"P50": {"yuan": h - 50_000}, "P95": {"yuan": p95}}}
    return {"registration_sha": reg_sha, "actual": actual, "bootstrap": {"60": {"weights": weights}}}


def test_recommend_rule_three():
    risk = _fake_risk()
    assert r4_q3.recommend(risk, 50.0)["weight"] == "50"
    assert r4_q3.recommend(risk, 45.0)["weight"] == "30"
    rec = r4_q3.recommend(risk, 20.0)
    assert rec["weight"] == "0" and rec["fits"] is False
    risk["actual"]["30"]["all"]["drawdown"]["yuan"] = 990_000  # 30% 不符 → 更高的也不能選
    assert r4_q3.recommend(risk, 60.0)["weight"] == "0"


def test_user_tables_wait_for_q3_and_no_cagr():
    assert r4_q3.user_table(_fake_risk(), None) == r4_q3.WAITING
    assert r4_q3.frequency_table(_fake_risk(), None) == r4_q3.WAITING
    t = r4_q3.user_table(_fake_risk(), {"max_loss_wan": 40})
    keys = {k for row in t["rows"] for k in row}
    assert not any(x in k for k in keys for x in ("年化", "Sharpe", "cagr", "sharpe"))
    assert "q3_answer" not in inspect.getsource(m.main)


def test_frontend_does_not_reference_r4_risk():
    hits = [p for p in (ROOT / "frontend").rglob("*") if p.is_file() and "node_modules" not in p.parts
            and "r4_risk" in p.read_text(encoding="utf-8", errors="ignore")]
    assert hits == []


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def _write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _repo(tmp_path, order):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    reg = '{"r": 1}\n'
    _write(repo, r4_q3.REG_REL, reg)
    reg_sha = r4_q3._sha256_bytes(reg.encode())
    risk = json.dumps(_fake_risk(reg_sha)) + "\n"
    ans = json.dumps({"answers": [{"max_loss_wan": 45, "time": "2026-12-20T10:00"}]}) + "\n"
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "reg")

    def c1():
        _write(repo, r4_q3.RISK_REL, risk)
        _write(repo, r4_q3.SHA_REL, r4_q3._sha256_bytes(risk.encode()) + "\n")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "c1")

    def c2():
        _write(repo, r4_q3.ANSWER_REL, ans)
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "c2")

    if order == "normal":
        c1()
        c2()
    elif order == "answer_first":
        c2()
        c1()
    elif order == "same_commit":
        _write(repo, r4_q3.ANSWER_REL, ans)
        c1()
    elif order == "risk_changed_after":
        c1()
        c2()
        _write(repo, r4_q3.RISK_REL, risk.replace("100", "101"))
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "edit")
    return repo


def test_q3_git_checks_normal_passes(tmp_path):
    repo = _repo(tmp_path, "normal")
    v = r4_q3.verify(repo)
    assert v["c1"] != v["c2"] and v["first_answer"]["max_loss_wan"] == 45
    assert r4_q3.main(repo) == 0
    out = json.loads((repo / r4_q3.OUT_REL).read_text(encoding="utf-8"))
    assert out["risk_commit"] == v["c1"] and out["answer_commit"] == v["c2"]
    assert out["recommendation"]["weight"] == "30"


@pytest.mark.parametrize("order", ["answer_first", "same_commit", "risk_changed_after"])
def test_q3_git_checks_abort(tmp_path, order):
    repo = _repo(tmp_path, order)
    with pytest.raises(r4_q3.Q3Abort):
        r4_q3.verify(repo)
    assert r4_q3.main(repo) == 1
    assert not (repo / r4_q3.OUT_REL).exists()


def test_q3_sha_mismatch_uncommitted_edit_aborts(tmp_path):
    repo = _repo(tmp_path, "normal")
    p = repo / r4_q3.RISK_REL
    p.write_text(p.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(r4_q3.Q3Abort):
        r4_q3.verify(repo)


def test_q3_without_answer_waits(tmp_path, capsys):
    repo = tmp_path / "empty"
    repo.mkdir()
    assert r4_q3.main(repo) == 0
    assert capsys.readouterr().out.strip() == r4_q3.WAITING
    assert not (repo / r4_q3.OUT_REL).exists()


# ---------------------------------------------------------------- 6.2 對帳（真資料，只看相等與否、次數、日期）

@pytest.fixture(scope="module")
def real():
    reg, _ = m.load_registration()
    data = m.load_data(reg)
    rule = m.load_rule()
    dates = [str(d) for d in data.panel.dates]
    lim = actual_limits(dates)
    t = target_assets(rule, data.panel.market)
    return {"reg": reg, "data": data, "rule": rule, "dates": dates, "lim": lim, "t": t,
            "setup": m.actual_setup(reg, data, lim), "vec": m.build_vectors(data.panel, lim)}


def test_62_data_checks(real):
    c = m.data_checks(real["reg"], real["data"], real["lim"])
    assert c["sha256"] and c["rows"] and c["close_on_tradable_days"] and c["split_days_lt_10pct"]
    assert c["jump_mismatch_days"] == ["2015-01-23"]
    assert c["locked_days_ok"], c["locked_days"]


def test_62_reproduce_allocations(real):
    saved = json.loads((ROOT / "results" / "allocations.json").read_text(encoding="utf-8"))
    from twswing.analysis.etf import rule_id  # noqa: PLC0415

    assert rule_id(real["rule"].to_dict()) == saved["rule_id"] == real["reg"]["rule"]["rule_id"]
    bad = m.reproduce_allocations(real["data"].panel, real["rule"], saved)
    assert all(not v for v in bad.values()), bad  # 只列不相等的欄位名


def test_62_capital_scaling(real):
    ok = True
    for pid in ("hold0050", "all", "half", "seventy"):
        p = m.alloc.PLANS[pid]
        a = m.original_plan_curve(real["data"].panel, real["rule"], p["parts"], p["rebalance"], 1_000_000)
        b = m.original_plan_curve(real["data"].panel, real["rule"], p["parts"], p["rebalance"], 500_000)
        ok &= abs(float((a / a.cummax() - 1).min()) - float((b / b.cummax() - 1).min())) < 0.002
    assert ok


def test_62_blocked_orders_expectations(real):
    runs = m.actual_runs(real["reg"], real["data"], real["rule"], real["setup"])
    assert len(runs["table"]) == 14
    sub = {k: v for k, v in runs["runs"].items() if k.startswith(("daily", "delay", "weekly", "drop_best", "phase"))}
    assert m.blocked_expectations(sub) == []
    for k, v in runs["runs"].items():
        check = k.startswith(("daily", "delay", "weekly", "drop_best"))
        if check:
            assert v.counts()["topup"] == 0, k
    assert [x["date"] for x in runs["runs"]["daily_50"].transfers] == ["2023-01-03"]


# ---------------------------------------------------------------- 主程式冒煙測試（假 ETF 價格，不是真結果）

def test_compute_pipeline_smoke_on_synthetic_etf_prices(tmp_path):
    """真加權（只用來算訊號，換檔日跟真的一樣）＋隨機的 0050、00631L 價格；拔靴只跑 3 條。
    只檢查主程式各段跑得完、輸出欄位齊全、可以存成 JSON、沒有第 3 題答案；數字是假的，不看。"""
    real_prices = pd.read_csv(ROOT / "data" / "market" / "prices.csv", dtype={"stock_id": str})
    tx = real_prices[real_prices["stock_id"] == "TAIEX"].reset_index(drop=True)
    rng = np.random.default_rng(7)
    n = len(tx)
    r = rng.normal(0.0003, 0.006, n)
    rows = [tx]
    for sid, lev, p0 in ((CORE, 1, 60.0), (LEVERED, 2, 20.0)):
        c = p0 * np.cumprod(1 + lev * r)
        o = np.r_[c[0], c[:-1] * (1 + lev * rng.normal(0, 0.002, n - 1))]
        rows.append(pd.DataFrame({"stock_id": sid, "date": tx["date"], "open": o.round(3),
                                  "high": (np.maximum(o, c) * 1.003).round(3), "low": (np.minimum(o, c) * 0.997).round(3),
                                  "close": c.round(3), "volume": 1000, "turnover": 1000}))
    d = tmp_path / "market"
    d.mkdir()
    pd.concat(rows).to_csv(d / "prices.csv", index=False)
    pd.DataFrame(columns=["stock_id", "date", "kind", "before_price", "after_price"]).to_csv(
        d / "corporate_actions.csv", index=False)
    (d / "us_prices.csv").write_bytes((ROOT / "data" / "market" / "us_prices.csv").read_bytes())
    reg, reg_sha = m.load_registration()
    data = m.load_data(reg, d, check_sha=False)
    saved = json.loads((ROOT / "results" / "allocations.json").read_text(encoding="utf-8"))
    code, out = m.compute(reg, reg_sha, data, m.load_rule(), saved, paths=3, skip_checks=True, log=lambda *_: None)
    assert code == 0
    for k in ("registration_sha", "data_sha256", "rule_id", "data_through", "costs", "odd_lot_f", "blocked",
              "trials_added", "known_biases", "actual", "bootstrap", "delay", "weekly", "rebalance", "gaps",
              "limit_days", "checks", "limits"):
        assert k in out, k
    assert "q3_answer" not in out and out["trials_added"] == 2
    assert set(out["actual"]) == {"0", "30", "50", "70", "100"}
    assert set(out["bootstrap"]) == {"20", "60", "120", "zero_drift"}
    assert "S10" in out["bootstrap"]["60"]["weights"]["50"] and "S3" in out["bootstrap"]["60"]
    assert len(out["weekly"]["switch_table"]) == 14
    json.dumps(out, ensure_ascii=False)
    tbl = r4_q3.user_table(out, {"max_loss_wan": 50})
    assert len(tbl["rows"]) == 5
    assert isinstance(r4_q3.frequency_table(out, {"max_loss_wan": 50}), dict)
