"""第五輪 B 演練（規格 v4 第 5 節 V-h）：research/r5_walk.py 的合成資料測試＋真資料無管制核對。

假資料本金 500,000。真資料測試只檢查相等、pass/fail，不印任何跌幅、報酬或績效數字。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import test_r4_risk as T
from twswing.research import r4_risk as r4
from twswing.research import r5_walk as W
from twswing.research.r4_risk import CORE, LEVERED, R4Engine, r4_rebalance, run_accounts
from twswing.analysis.etf import EtfStrategy
from twswing.sim.engine import State
from twswing.sim.policy import annual_transfer, unit_nav
from twswing.status import add_months

ROOT = Path(__file__).resolve().parents[1]
FREE, MAIN = T.FREE, T.MAIN


# ---------------------------------------------------------------- 假資料

def steps(dates, knots: dict, start: float) -> list[float]:
    """階梯價：knots＝{日期: 當天收盤}，之後維持。"""
    out, v = [], start
    for d in dates:
        v = knots.get(d, v)
        out.append(float(v))
    return out


def build(start: str, n: int, lev: dict, core: dict | None = None, halt: dict | None = None,
          lockdown: dict | None = None, costs=FREE):
    """開盤＝前一天收盤（沒有跳空）；halt＝{檔: [日期…]} 停牌；lockdown＝{檔: [日期…]} 當天鎖跌停
    （開＝高＝低＝收＝前收×(1−lim)，之後整條價格跟著往下平移）。"""
    d = T.bdays(start, n)

    def mk(closes, sid):
        closes = list(closes)
        locks = sorted(d.index(x) for x in (lockdown or {}).get(sid, []))
        lim = 0.1 if sid == CORE else 0.2
        for i in locks:
            f = closes[i - 1] * (1 - lim) / closes[i]
            closes[i:] = [c * f for c in closes[i:]]
        opens = [closes[0]] + closes[:-1]
        p = T.bar(closes, opens)
        for i in locks:
            p = T.lock(p, i, closes[i])
        for day in (halt or {}).get(sid, []):
            p = T.with_day(p, d.index(day), halt=True)
        return p

    panel = T.mkpanel(d, {CORE: mk(steps(d, core or {}, 10.0), CORE), LEVERED: mk(steps(d, lev, 10.0), LEVERED)})
    return d, T.setup_for(panel, costs=costs)


def walk(setup, dates, q=0.5, target=LEVERED, **kw):
    t = T.tg(dates, [target] * len(dates)) if isinstance(target, str) else target
    return W.run_walk(setup, t, W.WalkCfg(q=q, **kw)), t


def kinds(w, kind):
    return [e for e in w.events if e["kind"] == kind]


def fills(w, day=None, sid=None, side=None, sleeve=None):
    return [t for t in w.trades if t.side in ("buy", "sell") and (day is None or t.date == day)
            and (sid is None or t.sid == sid) and (side is None or t.side == side)
            and (sleeve is None or t.sleeve == sleeve)]


JAN, JAN2 = "2021-01-01", "2021-01-04"  # 假日曆（bdate_range）的 2021 第一、第二個交易日


def nxt(dates, day, k=1):
    return dates[dates.index(day) + k]


def recover_day(dates, trigger):
    target = add_months(trigger, 6)
    return next(d for d in dates if d >= target)


# ---------------------------------------------------------------- 無管制＝r4_risk run_accounts（V-c 的合成版）

def _random_targets(d, seed=1):
    rng = np.random.default_rng(seed)
    vals, cur = [], CORE
    for _ in d:
        if rng.random() < 0.03:
            cur = LEVERED if cur == CORE else CORE
        vals.append(cur)
    return T.tg(d, vals)


@pytest.mark.parametrize("costs", ["free", "main"])
@pytest.mark.parametrize("q", [0.0, 0.3, 0.5, 1.0])
def test_uncontrolled_equals_run_accounts(q, costs):
    d, p = T._random_panel(seed=3, n=560)
    st = T.setup_for(p, costs=FREE if costs == "free" else MAIN)
    t = _random_targets(d)
    w = W.run_walk(st, t, W.WalkCfg(q=q, controlled=False))
    r = run_accounts(st, t, q)
    assert np.array_equal(w.account, r.curve.to_numpy())
    assert [vars(x) for x in w.trades] == [vars(x) for x in r.trades]
    assert w.log == r.log and w.rebalances == r.rebalances and w.transfers == r.transfers
    if 0 < q < 1:
        assert all(np.array_equal(a, b) for a, b in zip(w.sleeve_equity_r4, r.sleeve_equity))
        assert w.rebalances  # 真的有年度轉帳
    assert w.checks["unit_nav_quant"] and w.checks["unit_nav_long"]


def test_uncontrolled_r4_metrics_entry_equals_run_accounts_entry():
    d, p = T._random_panel(seed=5, n=560)
    st = T.setup_for(p, costs=MAIN)
    t = _random_targets(d, 2)
    w = W.run_walk(st, t, W.WalkCfg(q=0.5, controlled=False))
    r = run_accounts(st, t, 0.5)
    run = W.as_run_result(w)
    assert r4.trade_stats(run) == r4.trade_stats(r)
    assert r4.blocked_summary(run) == r4.blocked_summary(r)
    assert W.diff_keys({"a": [1, {"b": 2}]}, {"a": [1, {"b": 3}]}) == ["/a[1]/b"]


# ---------------------------------------------------------------- N1、N5：D 觸發 → 隔天開盤換 0050（不是 t+2）

def _d_scenario(**kw):
    """2020-02-03 起；00631L 漲到 20、2020-04-27 收盤跌 35%（量化單位淨值跌 35% ≥ D 30%）。"""
    d = T.bdays("2020-02-03", 520)
    lev = {d[20]: 15.0, d[40]: 20.0, "2020-04-27": 13.0}
    lev.update(kw.pop("lev_extra", {}))
    return build("2020-02-03", 520, lev, **kw)


def test_n1_n5_D_trigger_switches_to_0050_next_open():
    d, st = _d_scenario()
    w, _ = walk(st, d, D=0.30)
    br = kinds(w, "breaker")
    assert [e["date"] for e in br][:1] == ["2020-04-27"] and br[0]["line"] == "D" and br[0]["mode"] == "hold0050"
    t1 = nxt(d, "2020-04-27")
    sells = fills(w, t1, LEVERED, "sell", "rule")
    buys = fills(w, t1, CORE, "buy", "rule")
    assert sells and buys and sells[0].reason == "熔斷 D" and buys[0].reason == "熔斷 D"
    assert not fills(w, "2020-04-27", sleeve="rule")  # 觸發當天沒成交
    # 熔斷中只抱 0050：之後到恢復前，量化不再買 00631L
    rec = recover_day(d, "2020-04-27")
    assert not [t for t in fills(w, sid=LEVERED, side="buy") if t1 <= t.date <= rec]
    # breaker_step 記的開盤執行日＝引擎實際成交日（N4）
    ex = [e for e in kinds(w, "breaker_order_executed") if e["order"] == ["switch_to_0050", LEVERED]]
    assert ex and ex[0]["date"] == t1


def test_n4_tradable_from_engine_blocked_sell_waits_and_executed_day_matches():
    d, st = _d_scenario(lockdown={LEVERED: ["2020-04-28", "2020-04-29"]})
    w, _ = walk(st, d, D=0.30)
    assert kinds(w, "breaker")[0]["date"] == "2020-04-27"
    assert not fills(w, "2020-04-28", LEVERED, "sell") and not fills(w, "2020-04-29", LEVERED, "sell")
    s = fills(w, "2020-04-30", LEVERED, "sell", "rule")
    assert s and s[0].reason == "熔斷 D"
    ex = [e for e in kinds(w, "breaker_order_executed") if e["order"] == ["switch_to_0050", LEVERED]]
    assert ex[0]["date"] == "2020-04-30"
    g = w.gaps[0]
    assert g["trigger_date"] == "2020-04-27" and g["exec_date"] == "2020-04-30" and g["exec_delay_days"] == 3
    assert g["extra_vs_line_wan"] == pytest.approx((g["dd_exec"] - 0.30) * 100)


# ---------------------------------------------------------------- 恢復 → 半額（從 hold0050），Q_idle，1 月併回，半額結束

def test_recover_from_hold0050_split_idle_and_next_open_fills():
    d, st = _d_scenario()
    w, _ = walk(st, d, D=0.30)
    rec = recover_day(d, "2020-04-27")
    assert [e["date"] for e in kinds(w, "recover")] == [rec]
    sp = kinds(w, "split")[0]
    assert sp["date"] == rec and sp["origin"] == "hold0050" and sp["q0050_shares"] > 0
    idle = kinds(w, "idle_carved")
    assert idle and idle[0]["date"] == rec and idle[0]["shares_0050"] > 0  # 現金不夠 → 撥 0050 股數
    t1 = nxt(d, rec)
    # Q_idle 撥進的 0050：目標現金，t+1 開盤賣（不是 t+2），原因「恢復」
    s = fills(w, t1, CORE, "sell", W.Q_LABEL_IDLE)
    assert s and s[0].reason == "恢復" and s[0].shares == idle[0]["shares_0050"]
    # Q_rule 照規則（00631L）：賣 0050、買 00631L，t+1 開盤；Q_0050 不動
    assert fills(w, t1, CORE, "sell", "rule") and fills(w, t1, LEVERED, "buy", "rule")
    assert fills(w, t1, LEVERED, "buy", "rule")[0].reason == "恢復"
    assert not fills(w, sleeve=W.Q_LABEL_0050)
    # Q_idle 不 topup：之後從沒買過
    assert not fills(w, side="buy", sleeve=W.Q_LABEL_IDLE)
    # V-f(4)：恢復日 stress_total ≤ B＋1%×帳戶×S_ref，另報 Q_idle 持有 0050 的天數（只有恢復當天收盤）
    assert w.stress and all(x["ok"] for x in w.stress) and w.idle_0050_days == 1


def test_half_period_january_transfer_uses_three_sleeves_and_idle_merges_in_january():
    d, st = _d_scenario()
    w, _ = walk(st, d, D=0.30)
    jan = next(x for x in d if x.startswith("2021"))
    a = [x for x in w.annual if x["trigger"] == jan][0]
    # Q_idle ≥ 帳戶 1%（權重 0）→ 不是 small；做完、方向撥回
    assert a["status"] == "done" and a["direction"] == "return"
    assert kinds(w, "idle_merged_in_january")[0]["date"] == jan
    vals = [v for v, dd in zip(w.sleeve_values, d) if dd == jan][0]
    assert "idle" not in vals and "q0050" in vals  # 1 月檢討後 Q_idle 沒了，半額期兩小份還在
    # 半額結束（第一個 ≥ half_until 的交易日收盤）：只併 Q_0050，Q_rule 自己換檔、t+1 成交、原因「半額結束」
    rec = recover_day(d, "2020-04-27")
    hu = next(x for x in d if x >= add_months(rec, 6))
    m = [e for e in kinds(w, "merge_half") if e["why"] == "半額結束"]
    assert m and m[0]["date"] == hu
    s = fills(w, nxt(d, hu), CORE, "sell", "rule")
    assert s and s[0].reason == "半額結束"
    # 規則目標 00631L 已持有：EtfStrategy 只下賣單，賣得的現金走 2.1(c) 補買，t+2 開盤買進（既有路徑，不另寫）；
    # 這筆補買是半額結束造成的，標「半額結束」（審查建議 2），events 記多一天現金
    assert not fills(w, nxt(d, hu), LEVERED, "buy", "rule")
    b = fills(w, nxt(d, hu, 2), LEVERED, "buy", "rule")
    assert b and b[0].reason == "半額結束"
    assert [e["date"] for e in kinds(w, "half_end_topup_t2")] == [nxt(d, hu)]
    # 「恢復」只標恢復日當天下的單（t+1 成交）：Q_0050 半額期補買、1 月切出 Q_idle 後的賣單都不算
    assert {t.date for t in fills(w) if t.reason == "恢復"} == {nxt(d, rec)}
    assert all(t.date in (nxt(d, hu), nxt(d, hu, 2)) for t in fills(w) if t.reason == "半額結束")
    assert W.v_f(w)["pass"]


def test_breaker_day_after_half_end_clears_half_follow():
    """審查小建議 2：半額結束隔天就熔斷（hold0050）→ half_follow 清掉；熔斷恢復後的「補買」不會被誤標「半額結束」。
    00631L 價格放大 3,000 倍：恢復後買進的零頭現金 > 1%，恢復隔天收盤會有一筆補買單（拿掉 half_follow＝None 會被誤記
    half_end_topup_t2）。"""
    d0 = T.bdays("2020-02-03", 520)
    rec = recover_day(d0, "2020-04-27")
    hu = next(x for x in d0 if x >= add_months(rec, 6))
    k = 3000.0
    lev = {d0[0]: 10 * k, d0[20]: 15 * k, d0[40]: 20 * k, "2020-04-27": 13 * k, nxt(d0, hu): 13 * k * 0.2}
    d, st = build("2020-02-03", 520, lev)
    w, _ = walk(st, d, D=0.30)
    assert [e["date"] for e in kinds(w, "breaker")] == ["2020-04-27", nxt(d, hu)]
    assert [e["date"] for e in kinds(w, "merge_half") if e["why"] == "半額結束"] == [hu]
    assert kinds(w, "recover")[-1]["date"] == recover_day(d, nxt(d, hu))
    assert not kinds(w, "half_end_topup_t2")
    assert {t.date for t in fills(w) if t.reason == "半額結束"} == {nxt(d, hu)}


def test_policy_and_r4_rebalance_agree_three_sleeves_and_zero_weight():
    """三份：量化合計在 1% 內但一小份偏離 > 1% → 兩邊都不是 small；權重 0 那份 ≥ 1% 同樣。"""
    d = T.bdays("2021-01-04", 3)
    p = T.mkpanel(d, {CORE: T.flat(3), LEVERED: T.flat(3)})
    st = T.setup_for(p)
    book = st.book

    def eng(strategy, label):
        return R4Engine(book, strategy, FREE, st.limits, label=label)

    for vals, weights in (([170_000.0, 130_000.0, 700_000.0], [0.15, 0.15, 0.7]),
                          ([285_000.0, 15_000.0, 700_000.0], [0.3, 0.0, 0.7])):
        engines = [eng(EtfStrategy(T.tg(d, [CORE] * 3)), "a"), eng(W.CashStrategy(3), "b"),
                   eng(EtfStrategy(T.tg(d, [CORE] * 3)), "c")]
        states = [State(cash=v) for v in vals]
        sl = [{"value": v, "weight": w_, "quant": k < 2} for k, (v, w_) in enumerate(zip(vals, weights))]
        pol = annual_transfer(300_000.0, 700_000.0, 0.3, alert=False, sleeves=sl)
        r = r4_rebalance(1, engines, weights, states, [])
        assert pol["skipped"] is None and r["status"] == "done"
        assert states[1].cash == pytest.approx(1_000_000 * weights[1])


# ---------------------------------------------------------------- N2：exit（H），從現金恢復

def test_n2_exit_sells_all_no_topup_then_recover_from_cash():
    d, st = _d_scenario()
    w, _ = walk(st, d, D=0.60, H=0.30, dest="cash")
    br = kinds(w, "breaker")[0]
    assert br["line"] == "H" and br["mode"] == "exit"
    t1 = nxt(d, br["date"])
    s = fills(w, t1, LEVERED, "sell", "rule")
    assert s and s[0].reason == "熔斷 H"
    rec = recover_day(d, br["date"])
    assert not [t for t in fills(w, side="buy") if t1 <= t.date <= rec and t.sleeve != "0050"]  # 量化沒買、沒 topup
    sp = kinds(w, "split")[0]
    assert sp["origin"] == "exit" and sp["q0050_cash"] > 0
    r1 = nxt(d, rec)
    assert fills(w, r1, CORE, "buy", W.Q_LABEL_0050) and fills(w, r1, LEVERED, "buy", "rule")  # t+1 不是 t+2
    assert fills(w, r1, CORE, "buy", W.Q_LABEL_0050)[0].reason == "恢復"
    assert kinds(w, "idle_carved")[0]["shares_0050"] == 0  # 從現金恢復：Q_idle 只拿現金
    assert not fills(w, sleeve=W.Q_LABEL_IDLE)


def test_rebreak_in_half_merges_rule_and_0050_but_not_idle():
    # 恢復後半額期裡再跌一次（00631L 再跌 35%）
    d0 = T.bdays("2020-02-03", 520)
    rec = recover_day(d0, "2020-04-27")
    again = d0[d0.index(rec) + 30]
    for kw in ({"D": 0.30}, {"D": 0.60, "H": 0.30, "dest": "cash"}):
        d, st = _d_scenario(lev_extra={again: 13.0 * 0.2})
        w, _ = walk(st, d, **kw)
        b = [e for e in kinds(w, "breaker") if e["date"] == again]
        assert b, kw
        m = [e for e in kinds(w, "merge_half") if e["date"] == again]
        assert m and m[0]["why"] == "熔斷"
        idle_vals = [v.get("idle") for v, x in zip(w.sleeve_values, d) if rec < x <= nxt(d, again, 3)]
        assert idle_vals and len(set(round(v, 6) for v in idle_vals[1:])) == 1  # Q_idle 現金沒動
        assert not fills(w, side="buy", sleeve=W.Q_LABEL_IDLE)


# ---------------------------------------------------------------- 年度轉帳：熔斷跳過、1 月第一天同時有熔斷單、警戒

def test_breaker_on_dec31_jan_first_day_executes_breaker_and_skips_transfer_no_review():
    d = T.bdays("2020-09-01", 400)
    d, st = build("2020-09-01", 400, {d[20]: 20.0, "2020-12-31": 13.0})
    w, _ = walk(st, d, D=0.30)
    assert kinds(w, "breaker")[0]["date"] == "2020-12-31"
    jan = JAN
    assert fills(w, jan, LEVERED, "sell", "rule")[0].reason == "熔斷 D"
    a = [x for x in w.annual if x["trigger"] == jan][0]
    assert a["status"] == "skipped" and a["why"] == "熔斷跳過"
    assert not [t for t in fills(w, jan) if t.reason == "年度再平衡"]
    assert not [e for e in kinds(w, "idle_merged_in_january") if e["date"].startswith("2021")]
    assert not [x for x in w.stress if x["where"] == "1 月內部檢討" and x["date"].startswith("2021")]


def test_alert_blocks_topup_but_return_still_happens():
    d = T.bdays("2020-09-01", 120)
    d1, st = build("2020-09-01", 120, {"2020-12-31": 6.5})  # 量化低於目標、警戒中 → 不補
    w, _ = walk(st, d1, D=0.60)
    a = [x for x in w.annual if x["trigger"] == JAN][0]
    assert a["status"] == "skipped" and a["why"] == "警戒不補" and a["intended_amount"] > 0
    d2, st2 = build("2020-09-01", 120, {d[20]: 20.0, "2020-12-31": 13.0})  # 量化高於目標、警戒中 → 照撥回
    w2, _ = walk(st2, d2, D=0.60)
    assert w2.alert[d2.index("2020-12-31")]
    a2 = [x for x in w2.annual if x["trigger"] == JAN][0]
    assert a2["status"] == "done" and a2["direction"] == "return" and a2["actual_amount"] < 0


def test_postponed_then_breaker_cancels_and_v_d_inject_matches():
    d = T.bdays("2020-09-01", 300)
    d, st = build("2020-09-01", 300, {d[20]: 20.0, JAN: 13.0}, halt={CORE: [JAN, JAN2]})
    w, t = walk(st, d, D=0.30)
    a = [x for x in w.annual if x["trigger"] == JAN][0]
    assert a["status"] == "cancelled_after_postpone" and a["why"] == "熔斷跳過" and a["date"] == JAN2
    assert any(e["kind"] == "rebalance_postponed" and e["date"] == JAN for e in w.log)
    vd = W.v_d(st, t, w)
    assert vd["pass"] and vd["first_breaker"] == JAN


def test_postponed_then_alert_cancels_topup():
    d = T.bdays("2020-09-01", 120)
    d, st = build("2020-09-01", 120, {d[20]: 8.0, JAN: 5.0}, halt={CORE: [JAN]})
    w, t = walk(st, d, D=0.80)
    assert w.alert[d.index(JAN)]
    a = [x for x in w.annual if x["trigger"] == JAN][0]
    assert a["status"] == "cancelled_after_postpone" and a["why"] == "警戒不補" and a["date"] == JAN2
    assert W.v_d(st, t, w)["pass"]


def test_postponed_direction_flip_uses_todays_direction():
    d = T.bdays("2020-09-01", 120)
    d, st = build("2020-09-01", 120, {d[20]: 8.0, JAN: 11.0}, halt={CORE: [JAN]})
    w, _ = walk(st, d, D=0.80)
    a = [x for x in w.annual if x["trigger"] == JAN][0]
    assert a["intended_amount"] > 0  # 第一天算出補錢（被擋延後）
    assert a["status"] == "done" and a["direction"] == "return" and a["date"] == JAN2 and a["actual_amount"] < 0


def test_postponed_across_half_end_uses_new_sleeves_next_day_and_idle_untouched_at_half_end():
    """恢復 2021-07-20、half_until 2022-01-20；1 月年度轉帳被 0050 停牌延後到半額結束之後。"""
    d = T.bdays("2020-11-02", 330)
    lev = {"2021-01-11": 20.0, "2021-01-20": 13.0}
    halt_days = [x for x in d if "2022-01-03" <= x <= "2022-01-24"]
    d, st = build("2020-11-02", 330, lev, halt={CORE: halt_days})
    w, _ = walk(st, d, D=0.30)
    assert kinds(w, "breaker")[0]["date"] == "2021-01-20"
    rec = recover_day(d, "2021-01-20")
    hu = next(x for x in d if x >= add_months(rec, 6))
    assert hu <= halt_days[-1]
    a = [x for x in w.annual if x["trigger"] == "2022-01-03"][0]
    assert a["date"] > hu and a["status"] == "done"
    ch = kinds(w, "annual_postponed_sleeves_changed")
    assert ch and ch[0]["date"] > hu and "q0050" not in ch[0]["sleeves"]
    # 半額結束那天 Q_idle 沒動
    iv = [v.get("idle") for v, x in zip(w.sleeve_values, d) if nxt(d, rec, 2) <= x <= hu]
    assert iv and len(set(round(v, 6) for v in iv)) == 1
    assert W.v_f(w)["pass"]


# ---------------------------------------------------------------- N6：轉長期

def test_n6_move_out_long_transfers_0050_and_sells_only_00631L():
    d0 = T.bdays("2020-02-03", 520)
    rec = recover_day(d0, "2020-04-27")
    again = d0[d0.index(rec) + 30]
    d, st = _d_scenario(lev_extra={again: 13.0 * 0.05})
    w, _ = walk(st, d, D=0.30, H=0.36, dest="long")  # 第一次跌 35% 只碰 D；半額期再跌碰 H
    b = [e for e in kinds(w, "breaker") if e["date"] == again]
    assert b and b[0]["line"] == "H" and b[0]["mode"] == "exit"
    t1 = nxt(d, again)
    assert not fills(w, t1, CORE, "sell")  # 0050 不賣
    s = fills(w, t1, LEVERED, "sell", "rule")
    assert s and s[0].reason == "熔斷 H"
    tr = [x for x in w.transfers if x["date"] == t1 and x["reason"] == "熔斷 H 轉長期"]
    assert tr and all(x["stock_id"] == CORE and x["to"] == "0050" for x in tr)
    mv = kinds(w, "move_out_long")
    assert mv and mv[0]["date"] == t1
    k = d.index(t1)
    assert w.quant[k] == pytest.approx(0.0, abs=1e-6)  # Q_idle 的現金也跟著轉
    chk = W.transfer_day_check(w)
    assert chk["pass"] and any(x["date"] == t1 and x["sleeve"] == "long" for x in w.checks["transfer_days"])
    # 全部轉出那天 policy.unit_nav 因浮點誤差 raise → V-f 記不相符（見 test_amend1_unit_nav_full_outflow_float）
    assert not w.checks["unit_nav_quant"] and not W.v_f(w)["pass"]


def test_n6_idle_unsold_0050_goes_to_long_and_its_sell_is_dropped():
    """恢復日撥進 Q_idle 的 0050 隔天起連兩天鎖跌停賣不掉；第一天碰 D（半額期再熔斷、Q_idle 不併），
    第二天碰 H、轉長期 → Q_idle 的 0050 直接轉長期，那張賣單撤掉，從沒賣過。"""
    d0 = T.bdays("2020-02-03", 520)
    lev = {d0[20]: 15.0, d0[40]: 20.0, "2020-04-27": 18.9}
    rec = recover_day(d0, "2020-04-27")
    r1, r2, r3 = nxt(d0, rec), nxt(d0, rec, 2), nxt(d0, rec, 3)
    d, st = build("2020-02-03", 520, lev, lockdown={CORE: [r1, r2]})
    w, _ = walk(st, d, D=0.05, H=0.15, dest="long")
    assert kinds(w, "breaker")[0]["date"] == "2020-04-27" and kinds(w, "recover")[0]["date"] == rec
    assert kinds(w, "idle_carved")[0]["shares_0050"] > 0
    assert not fills(w, r1, CORE, "sell", W.Q_LABEL_IDLE) and not fills(w, r2, CORE, "sell", W.Q_LABEL_IDLE)
    assert [e["line"] for e in kinds(w, "breaker") if e["date"] in (r1, r2)] == ["D", "H"]
    assert not fills(w, r3, CORE, "sell")
    assert any(x["from"] == W.Q_LABEL_IDLE and x["stock_id"] == CORE for x in w.transfers if x["date"] == r3)
    assert not fills(w, side="sell", sleeve=W.Q_LABEL_IDLE)
    assert w.quant[d.index(r3)] == pytest.approx(0.0, abs=1e-6)


@pytest.mark.xfail(strict=True, reason="adv3-amend1 的 policy.unit_nav 全部轉出時浮點誤差（單位數 −1e-11）會 raise；"
                                       "要修正 1 補相對容忍（兩位簽），N6 使用者的線另跑前要修")
def test_amend1_unit_nav_full_outflow_float():
    nav = unit_nav([478514.42, 0.0, 0.0], [0.0, -333025.08, 0.0], flow_base_values=[None, 333025.08, None])
    assert nav[1] == pytest.approx(333025.08 / 478514.42)


# ---------------------------------------------------------------- 逐年 D：凍結延後生效、2015 沒有 D

def test_yearly_d_freeze_delays_effective_date_and_no_d_before_first_year():
    d = T.bdays("2020-09-01", 160)
    d, st = build("2020-09-01", 160, {"2020-12-31": 6.5, "2021-02-01": 10.0})
    w, _ = walk(st, d, d_schedule={2021: 0.5}, H=0.6)
    assert all(x is None for x, dd in zip(w.d_eff, d) if dd < JAN)
    assert w.alert[d.index("2020-12-31")]
    ch = w.d_changes[0]
    assert ch["year"] == 2021 and ch["delayed"] and ch["effective"] > JAN
    assert kinds(w, "d_update_delayed")[0]["date"] == JAN
    assert w.d_eff[d.index(ch["effective"])] == 0.5 and w.d_eff[d.index(JAN)] is None
    # 沒有 H：2015 這種沒有 D 的年份不可能警戒、不可能熔斷
    w2, _ = walk(st, d, d_schedule={2021: 0.5})
    assert not any(w2.alert[: d.index(JAN)]) and not kinds(w2, "breaker")


def test_yearly_d_formula_uses_history_before_year():
    idx = ["2015-01-05", "2015-06-01", "2015-12-31", "2016-03-01", "2016-12-30", "2017-01-03"]
    s = pd.Series([1.0, 1.2, 0.9, 1.3, 0.65, 0.7], index=idx)
    y = W.yearly_d(s)
    assert y[2016] == pytest.approx(1.5 * 0.25) and y[2017] == pytest.approx(1.5 * 0.5)


# ---------------------------------------------------------------- 轉帳日單位淨值（開盤換算）、V-f、V-g、V-i

def test_transfer_day_unit_nav_matches_policy_and_independent_check():
    d, p = T._random_panel(seed=7, n=560)
    st = T.setup_for(p, costs=MAIN)
    t = _random_targets(d, 4)
    w = W.run_walk(st, t, W.WalkCfg(q=0.5, controlled=True))
    assert w.checks["unit_nav_quant"] and w.checks["transfer_days"]
    chk = W.transfer_day_check(w)
    assert chk["pass"] and chk["days"] >= 2
    flows_days = [a["date"] for a in w.annual if a["status"] == "done"]
    assert flows_days


def test_v_g_x_runs_equal_until_first_difference_and_monotonic_report():
    d, st = _d_scenario()
    main, t = walk(st, d)
    xs = {}
    for x in (20, 30, 40):
        xw = W.run_walk(st, t, W.WalkCfg(q=0.5, H=x / 100, dest="cash"))
        assert W.v_g(main, xw)["pass"]
        xs[x] = xw
    mono = W.monotonic_explain(xs)
    assert mono["monotonic"] and mono["first_h"][20] <= mono["first_h"][30]


def test_v_i_same_input_same_report_hash():
    d, st = _d_scenario()
    reg = json.loads((ROOT / "config" / "r5_b_registration.json").read_text(encoding="utf-8"))
    outs = []
    for _ in range(2):
        w, _t = walk(st, d, D=0.30)
        outs.append(W.dump(W.walk_report(w, reg, "C")))
    assert outs[0] == outs[1]


def test_user_table_has_fixed_fields_and_no_end_value():
    d, st = _d_scenario()
    reg = json.loads((ROOT / "config" / "r5_b_registration.json").read_text(encoding="utf-8"))
    plans = {}
    for plan, q in (("A", 0.0), ("B", 0.3), ("C", 0.5)):
        res = {}
        free = W.run_walk(st, T.tg(d, [LEVERED] * len(d)), W.WalkCfg(q=q, controlled=False))
        fifty = W.run_walk(st, T.tg(d, [LEVERED] * len(d)), W.WalkCfg(q=0.5, controlled=False))
        for k, kw in (("main", {"D": 0.30}), ("yearly_d", {"d_schedule": {2021: 0.3}})):
            if q == 0 and k == "yearly_d":
                continue
            w, _ = walk(st, d, q=q, **kw)
            rep = W.walk_report(w, reg, plan)
            rep["Q7"] = {"same_w": W.diff_vs(w, free, reg), "fifty": W.diff_vs(w, fifty, reg)}
            res[k] = rep
        plans[plan] = res
    out = {"plans": plans, "fixed_text": reg["fixed_text"], "limits": reg["limits"]}
    text = W.user_table(out)
    for k in range(1, 10):
        assert f"| {k} " in text
    assert reg["fixed_text"]["q1_main"] in text and reg["fixed_text"]["yearly_bound"] in text
    assert "end_value" not in text and "期末" not in text and "報酬" not in text
    # A 只有跌幅列；量化線 D 用量化每 100 萬（67.45 → 67.5 萬）
    assert all(" A " not in line or line.startswith("| 6 ") for line in text.splitlines() if line.startswith("| "))
    assert "| 1 量化線 D（萬元） | B | 30.0 |" in text  # 這裡主跑用 D＝0.30
    assert W._d_text({"Q1": {"D_fixed": W.D_MAIN}}) == "67.5"  # 67.45 → 67.5 萬
    row = next(line for line in text.splitlines() if line.startswith("| 1 量化線 D（萬元） | B |"))
    yearly = row.split(" | ")[3]
    assert [x.split("：")[0] for x in yearly.split("；")] == [str(y) for y in range(2016, 2027)]
    rt = W.review_table(out)
    assert "期末" in rt and rt.count("\n") == 2 + 5 + 2 and "兩種算法" in rt


def test_bootstrap_cell_picks_closest_and_user_line_runs_shape():
    saved = {"bootstrap": {"60": {"weights": {"100": {"drawdown": {"P_gt_30": 1.0, "P_gt_40": 0.9, "P_gt_50": 0.5}}}}}}
    assert W.bootstrap_cell(saved, 0.42)["cell"] == "P_gt_40"
    assert W.bootstrap_cell(saved, 0.35)["cell"] == "P_gt_30"  # 等距取淺的那格
    assert W.bootstrap_cell(saved, 0.9)["cell"] == "P_gt_50"
    d, st = _d_scenario()
    t = T.tg(d, [LEVERED] * len(d))
    reg = json.loads(W.REG_PATH.read_text(encoding="utf-8"))
    note = reg["user_line_run"]["note_2015"]
    runs = W.user_line_runs(st, t, {2021: 0.3}, 0.25, "cash")
    assert set(runs) == {"B", "C", "note_2015"} and runs["note_2015"] == note  # 讀登記原文（登記修訂 1）
    assert W.user_line_runs(st, t, {2021: 0.3}, 0.25, "cash", note_2015=note)["note_2015"] == note
    assert all(set(runs[k]) == {"main", "yearly_d"} for k in ("B", "C"))
    assert kinds(runs["C"]["main"], "breaker")[0]["line"] == "H"
    # 建議 6、8：轉長期要等修正 1 的小修正；2015 那句話沒定不跑；答案檔沒 commit 不准另跑
    with pytest.raises(W.WalkAbort):
        W.user_line_runs(st, t, {2021: 0.3}, 0.25, "long", note_2015="x")
    with pytest.raises(ValueError):
        W.user_line_runs(st, t, {2021: 0.3}, 0.25, "cash", note_2015=" ")
    with pytest.raises(ValueError):  # 和登記不同一字就不跑
        W.user_line_runs(st, t, {2021: 0.3}, 0.25, "cash", note_2015=note + "。")
    with pytest.raises(ValueError):  # 登記裡沒有那句話就不跑
        W.user_line_runs(st, t, {2021: 0.3}, 0.25, "cash", reg={"user_line_run": {}})
    if not W.ANSWERS_PATH.exists():
        with pytest.raises(r4.R4Abort):
            W.user_line_preflight()


# ---------------------------------------------------------------- 登記、凍結

def _git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True).stdout.strip()


def test_registration_hardcoded_sha_and_committed_alone():
    assert r4.file_sha256(W.REG_PATH) == W.REG_SHA256
    log = _git("log", "--format=%H", "--", "config/r5_b_registration.json").splitlines()
    if not log:
        pytest.skip("不在 git 裡")
    assert log[-1] == W.REG_COMMIT
    files = _git("show", "--name-only", "--format=", W.REG_COMMIT).splitlines()
    assert sorted(files) == ["config/r5_b_registration.json", "docs/r5_b_registration.md"]
    reg = json.loads(W.REG_PATH.read_text(encoding="utf-8"))
    amend = reg["amend1"]["commit"]
    assert _git("rev-parse", f"{W.REG_COMMIT}^") == amend
    am_files = sorted(_git("show", "--name-only", "--format=", amend).splitlines())
    assert am_files == ["config/account_policy.json", "docs/adv3-amend1.md", "src/twswing/sim/policy.py",
                        "tests/test_policy.py"]
    assert reg["x_lines"]["values"] == [0.2, 0.3, 0.4, 0.5, 0.6]


def test_registration_revision_1_committed_alone_before_any_result():
    """登記修訂 1：主跑前單獨 commit（只有登記檔和 docs），那時 results/ 沒有任何 r5 檔；之後登記沒再改。"""
    log = _git("log", "--format=%H", "--", "config/r5_b_registration.json").splitlines()
    if not log:
        pytest.skip("不在 git 裡")
    assert log == [W.REG_REV_COMMIT, W.REG_COMMIT]
    files = _git("show", "--name-only", "--format=", W.REG_REV_COMMIT).splitlines()
    assert sorted(files) == ["config/r5_b_registration.json", "docs/r5_b_registration.md"]
    tree = _git("ls-tree", "-r", "--name-only", W.REG_REV_COMMIT, "results/").splitlines()
    assert not [f for f in tree if "r5" in f]
    reg = json.loads(W.REG_PATH.read_text(encoding="utf-8"))
    assert "14" in reg["limits"] and "half_end_topup_t2" in reg["limits"]["14"]
    assert {"review_same_day_breaker", "breaker_trade_label"} <= set(reg["half_period"])
    assert {"note_2015", "dest_long_gate"} <= set(reg["user_line_run"])


def test_direction_check_tolerates_tiny_amount():
    """審查小建議 1：|amount| < 總值 0.1% 時不比正負，只核 |qf − amount| 在相抵殘差內。"""
    total = 1_000_000.0
    assert W.direction_ok(0.0, 300.0, total, 2)  # 量化內部相抵做完、量化合計幾乎剛好在目標：qf＝0 不中止
    assert W.direction_ok(-50.0, 300.0, total, 2)
    assert not W.direction_ok(-25_000.0, 300.0, total, 2)  # 超過相抵殘差（2 份 × 1%）
    assert W.direction_ok(40_000.0, 50_000.0, total, 2)
    assert not W.direction_ok(-1.0, 50_000.0, total, 2)  # 一般情況照舊比正負
    assert not W.direction_ok(1.0, -5_000.0, total, 2)


def test_preflight_refuses_existing_output(tmp_path, monkeypatch):
    f = tmp_path / "r5_b_replay.json"
    f.write_text("{}")
    monkeypatch.setattr(W, "RESULT_PATH", f)
    with pytest.raises(r4.R4Abort):
        W.preflight()


MAIN_RESULT_SHA256 = "719678ca846fcf08986e0b7483279b20c68203f505c2d8722a891bd506238806"  # 1e866fd 主演練，鎖定


def test_main_outputs_locked_after_main_run():
    """主跑（1e866fd）之後：結果檔要在、sha256 和 .sha256 檔、寫死的值三者相同（不准改、不准重跑）。
    X 封存檔照登記只確認存在，不打開、不算雜湊。"""
    assert W.RESULT_PATH.exists() and W.SHA_PATH.exists() and W.X_PATH.exists()
    assert r4.file_sha256(W.RESULT_PATH) == W.SHA_PATH.read_text(encoding="utf-8").strip() == MAIN_RESULT_SHA256
    log = _git("log", "--format=%H", "--", "results/r5_b_replay.json").splitlines()
    if log:
        assert len(log) == 1  # 只 commit 過一次，之後沒再改


# ---------------------------------------------------------------- 真資料：V-a、V-b、V-c、V-c2、V-c3（只看相等）

@pytest.fixture(scope="module")
def real():
    reg, _ = r4.load_registration()
    data = r4.load_data(reg)
    rule = r4.load_rule()
    dates = [str(x) for x in data.panel.dates]
    setup = r4.actual_setup(reg, data, r4.actual_limits(dates))
    t = r4.target_assets(rule, data.panel.market)
    t.index = pd.Index(dates)
    saved = json.loads((ROOT / "results" / "r4_risk.json").read_text(encoding="utf-8"))
    us = {s: r4.us_overnight(dates, data.us, s) for s in reg["gaps"]["us"]}
    return {"reg": reg, "data": data, "setup": setup, "t": t, "saved": saved, "us": us}


# 整合分支（r7-site）：演練結果是在 r5-walk 的程式上算的（結果 commit 1e866fd）。之後併入 r5-engine 的引擎修正
# 和第六輪的 e9_type，所以 HEAD 的這三個檔和登記不同是預期的；網站顯示演練結果時要標「修正前引擎算的」。
R5_RESULTS_COMMIT = "1e866fd"
CHANGED_SINCE_WALK = {"config/account_policy.json", "src/twswing/sim/engine.py", "src/twswing/sim/portfolios.py"}


def test_real_v_a_hashes_and_blobs():
    reg, sha = W.load_registration()
    va = W.v_a(reg, sha)
    bad_blobs = {k for k, ok in va["blobs"].items() if not ok}
    assert bad_blobs <= CHANGED_SINCE_WALK, f"多出未預期的程式變動：{sorted(bad_blobs - CHANGED_SINCE_WALK)}"
    others = {k: v for k, v in va.items() if k not in ("blobs", "pass")}
    assert all(v is True or (isinstance(v, dict) and all(v.values())) for v in others.values()), others
    # 演練當時的程式（1e866fd）必須和登記的 blob 完全一致
    blobs = {**reg["amend1"]["blobs"], **reg["blobs_at_259c612"]}
    at = {k: subprocess.run(["git", "-C", str(ROOT), "rev-parse", f"{R5_RESULTS_COMMIT}:{k}"],
                            capture_output=True, text=True).stdout.strip() for k in blobs}
    if not any(at.values()):
        pytest.skip("這個 repo 沒有 1e866fd")
    assert at == blobs


def test_real_uncontrolled_matches_r4_risk(real):
    """V-b、V-c、V-c2、V-c3：只回報 pass/fail 和不同的欄位路徑，不印任何數字。"""
    out, _runs = W.uncontrolled_checks(real["setup"], real["t"], real["reg"], real["saved"], real["data"].panel,
                                       real["us"])
    bad = {k: v.get("diff_paths", []) for k, v in out.items() if isinstance(v, dict) and not v["pass"]}
    assert out["pass"], f"沒過：{list(bad)}；欄位：{[p for v in bad.values() for p in v][:20]}"


def test_compute_end_to_end_on_fake_data(monkeypatch):
    """主程式組裝（不碰真資料）：無管制核對換成假的通過，其餘照跑；輸出可 dump、使用者版不含期末值。"""
    d, st = _d_scenario()
    t = T.tg(d, [LEVERED] * len(d))
    reg = json.loads((ROOT / "config" / "r5_b_registration.json").read_text(encoding="utf-8"))

    def fake_unc(setup, targets, r4reg, saved, panel, us):
        runs = {k: W.run_walk(setup, targets, W.WalkCfg(q=q, controlled=False))
                for k, q in (("0", 0.0), ("30", 0.3), ("50", 0.5), ("100", 1.0))}
        return {"pass": True}, runs

    monkeypatch.setattr(W, "uncontrolled_checks", fake_unc)
    code, out, x = W.compute(reg, W.REG_SHA256, st, t, {}, {}, None, {})
    assert code == 0, {k: v.get("pass") for k, v in out["validation"].items() if isinstance(v, dict)}
    assert set(out["plans"]) == {"A", "B", "C"} and set(out["plans"]["C"]) == {"main", "yearly_d"}
    assert set(x) == {"B", "C"} and set(x["C"]) == {"20", "30", "40", "50", "60", "monotonic"}
    text = W.dump(out)
    assert W.dump(out) == text
    out["fixed_text"], out["limits"] = reg["fixed_text"], reg["limits"]
    assert "期末" not in W.user_table(out) and "期末" in W.review_table(out)


def test_second_recovery_keeps_existing_idle_and_adds_new_excess():
    """半額期裡 00631L 先漲 4 倍再跌 45% → 再熔斷（D）；1 月轉帳因熔斷跳過，Q_idle 留著；
    第二次恢復時 Q_idle 保留、新的超額加進去。"""
    d0 = T.bdays("2020-02-03", 520)
    rec = recover_day(d0, "2020-04-27")
    up, down = d0[d0.index(rec) + 10], d0[d0.index(rec) + 20]
    d, st = _d_scenario(lev_extra={up: 52.0, down: 52.0 * 0.55})
    w, _ = walk(st, d, D=0.30)
    br = kinds(w, "breaker")
    assert [e["date"] for e in br][:2] == ["2020-04-27", down]
    rec2 = recover_day(d, down)
    assert [e["date"] for e in kinds(w, "recover")][:2] == [rec, rec2]
    a = [x for x in w.annual if x["trigger"] == JAN][0]
    assert a["status"] == "skipped" and a["why"] == "熔斷跳過"
    carved = kinds(w, "idle_carved")
    assert [e["date"] for e in carved][:2] == [rec, rec2]
    k1, k2 = d.index(nxt(d, rec, 2)), d.index(rec2)
    before = w.sleeve_values[k2 - 1]["idle"]
    assert w.sleeve_values[k1]["idle"] == pytest.approx(before)  # 中間沒動（含再熔斷那天）
    px = st.book.px(st.book.close_ffill, k2, CORE)
    got = w.sleeve_values[k2]["idle"] - before
    assert got == pytest.approx(carved[1]["cash"] + carved[1]["shares_0050"] * px)
    assert carved[1]["amount"] - px < got <= carved[1]["amount"] + 1e-6  # 股數無條件捨去
    assert not fills(w, side="buy", sleeve=W.Q_LABEL_IDLE)


def test_half_end_with_rule_in_0050_needs_no_trade():
    d, st = _d_scenario()
    rec = recover_day(d, "2020-04-27")
    hu = next(x for x in d if x >= add_months(rec, 6))
    t = T.tg(d, [CORE if x >= d[d.index(hu) - 5] else LEVERED for x in d])
    w, _ = walk(st, d, D=0.30, target=t)
    assert [e["date"] for e in kinds(w, "merge_half") if e["why"] == "半額結束"] == [hu]
    assert not fills(w, nxt(d, hu), sleeve="rule") and not fills(w, nxt(d, hu, 2), sleeve="rule")


# ---------------------------------------------------------------- 第五輪 B 程式審查（B-codereview.md）補的測試

def test_postponed_recheck_before_small_alert_cancels_topup_and_no_review():
    """必改 1 探針：1 月第一天不警戒、0050 停牌延後；第一天收盤進警戒；第二天開盤方向是補錢、偏離 < 1%
    → 照 postponed_recheck 先重判：延後後取消（警戒不補），不是 small，那年不做內部檢討。"""
    d = T.bdays("2020-09-01", 120)
    d, st = build("2020-09-01", 120, {d[20]: 12.0, JAN: 9.8}, halt={CORE: [JAN]})
    w, t = walk(st, d, D=0.30)
    assert not w.alert[d.index(JAN) - 1] and w.alert[d.index(JAN)] and w.mode[d.index(JAN)] == "normal"
    assert any(e["kind"] == "rebalance_postponed" and e["date"] == JAN for e in w.log)
    k = d.index(JAN2)
    qv, total = w.quant[k - 1], w.account[k - 1]  # 第二天開盤＝第一天收盤（假資料沒有跳空）
    assert 0 < 0.5 * total - qv < 0.01 * total  # 補錢、偏離 < 1%：照舊順序會是 small
    a = [x for x in w.annual if x["trigger"] == JAN][0]
    assert a["status"] == "cancelled_after_postpone" and a["why"] == "警戒不補" and a["date"] == JAN2
    assert a["direction"] == "topup"
    assert not [x for x in w.stress if x["where"] == "1 月內部檢討"]
    assert not kinds(w, "annual_small") and kinds(w, "annual_cancelled")
    assert W.v_d(st, t, w)["pass"]


def test_yearly_d_pending_at_period_end_is_recorded_and_user_row_lists_every_year():
    """必改 3：期末時還在延後中（一直警戒）也補記事件；使用者表第 1 項固定列 2016～2026 每一年。"""
    d = T.bdays("2020-09-01", 160)
    d, st = build("2020-09-01", 160, {"2020-12-31": 6.5})  # 警戒到期末都沒解除
    w, _ = walk(st, d, d_schedule={2021: 0.5}, H=0.6)
    assert all(w.alert[d.index(JAN) - 1:]) and not w.d_changes
    ne = kinds(w, "d_update_never_effective")
    assert len(ne) == 1 and ne[0]["year"] == 2021 and ne[0]["at_period_end"] and ne[0]["date"] == d[-1]
    assert w.d_years == [{"year": 2021, "D": 0.5, "first_trading_day": JAN, "effective": None, "status": "never"}]
    r = {"Q1": {"D_fixed": None, "D_years": [
        {"year": 2016, "D": 0.31, "effective": "2016-01-04", "status": "on_time"},
        {"year": 2017, "D": 0.32, "effective": "2017-02-03", "status": "delayed"},
        {"year": 2018, "D": 0.33, "effective": None, "status": "never"}]}}
    parts = W._d_text(r).split("；")
    assert [p.split("：")[0] for p in parts] == [str(y) for y in range(2016, 2027)]
    assert parts[0] == "2016：31.0（2016-01-04）" and parts[1] == "2017：32.0（延後至 2017-02-03）"
    assert parts[2] == "2018：33.0（期內未生效）" and parts[3] == "2019：—"


def test_january_review_skipped_when_breaker_trips_same_close():
    """建議 1：年度轉帳開盤做完、同一天收盤觸發熔斷 → 不做 1 月內部檢討（不拿熔斷後的現金併回 Q_rule 買 0050）。"""
    d = T.bdays("2020-09-01", 300)
    d, st = build("2020-09-01", 300, {d[20]: 20.0, JAN: 13.0})
    w, _ = walk(st, d, D=0.30)
    a = [x for x in w.annual if x["trigger"] == JAN][0]
    assert a["status"] == "done" and a["date"] == JAN
    assert kinds(w, "breaker")[0]["date"] == JAN
    assert [e["date"] for e in kinds(w, "review_skipped_breaker_same_day")] == [JAN]
    assert not [x for x in w.stress if x["where"] == "1 月內部檢討"]


def test_events_carry_dd_line_and_d():
    """建議 7：每筆事件都有當時跌幅、線別、當時的 D。"""
    d, st = _d_scenario()
    w, _ = walk(st, d, D=0.30)
    assert w.events and all({"ctx_dd", "ctx_line", "ctx_D", "ctx_at"} <= set(e) for e in w.events)
    an = [e for e in w.events if e["kind"].startswith("annual_")]
    assert an and all(e["ctx_at"] == "前一天收盤" for e in an)
    br = kinds(w, "breaker")[0]
    assert br["ctx_at"] == "當天收盤" and br["ctx_line"] == "D" and br["ctx_D"] == 0.30


def test_split_excess_excludes_existing_idle():
    """建議 3(a)：第二次恢復拆份時，allocate 的量化本金不含已存在的 Q_idle（v4 必改 2）。"""
    d0 = T.bdays("2020-02-03", 520)
    rec = recover_day(d0, "2020-04-27")
    up, down = d0[d0.index(rec) + 10], d0[d0.index(rec) + 20]
    d, st = _d_scenario(lev_extra={up: 52.0, down: 52.0 * 0.55})
    w, _ = walk(st, d, D=0.30)
    rec2 = recover_day(d, down)
    k2 = d.index(rec2)
    carved = [e for e in kinds(w, "idle_carved") if e["date"] == rec2][0]
    idle_before = w.sleeve_values[k2 - 1]["idle"]
    acct = w.account[k2]
    vq_excl = w.quant[k2] - idle_before  # 拆份前收盤值（拆併份前後帳戶市值相同）減掉原有的 Q_idle（全是現金）
    B = 0.5 * W.S_REF * acct
    al = W.allocate(vq_excl, B, [W.Strat("etf", W.S_REF, W.D_MAIN, etf_type=True, phase="half",
                                         groups={"etf_rule": 1.0})])
    assert idle_before > 0.01 * acct
    assert carved["amount"] == pytest.approx(al["idle_cash"], rel=1e-9)


def test_alert_blocked_topup_year_has_no_review_but_return_year_does():
    """建議 3(b)：警戒擋補錢那年不做內部檢討（判斷 2）；警戒中照撥回那年照做。"""
    d = T.bdays("2020-09-01", 120)
    d1, st = build("2020-09-01", 120, {"2020-12-31": 6.5})
    w, _ = walk(st, d1, D=0.60)
    assert [x for x in w.annual if x["trigger"] == JAN][0]["why"] == "警戒不補"
    assert not [x for x in w.stress if x["where"] == "1 月內部檢討"]
    d2, st2 = build("2020-09-01", 120, {d[20]: 20.0, "2020-12-31": 13.0})
    w2, _ = walk(st2, d2, D=0.60)
    assert [x["date"] for x in w2.stress if x["where"] == "1 月內部檢討"] == [JAN]


def test_q9_exec_drop_uses_open_value_not_close():
    """建議 3(c)：Q9 用出場成交那天開盤（成交後）的量化市值算，不是收盤（判斷 6、登記 numbers.gap_Q9）。"""
    d, st = _d_scenario(lockdown={LEVERED: ["2020-04-28", "2020-04-29"]}, core={"2020-04-30": 11.0})
    w, _ = walk(st, d, D=0.30)
    g = w.gaps[0]
    assert g["exec_date"] == "2020-04-30"
    k = d.index("2020-04-30")
    # 假資料：開盤＝前一天收盤、FREE 成本 → 開盤賣 00631L、買 0050 後的量化市值＝前一天收盤值；當天 0050 收盤漲 10%
    assert w.quant[k] != pytest.approx(w.quant[k - 1])
    assert g["dd_exec"] == pytest.approx(1 - w.quant_nav[k - 1] / g["peak"], rel=1e-12)


def test_annual_direction_checked_against_actual_quant_inflow(monkeypatch):
    """建議 4：方向斷言核實際量化淨流入 qf 的正負（不是拿同一個式子比）。r4_rebalance 被換成反向權重 → 中止。"""
    d = T.bdays("2020-09-01", 120)
    d, st = build("2020-09-01", 120, {d[20]: 12.0})
    w, _ = walk(st, d, q=0.3, D=0.60)
    assert [x for x in w.annual if x["trigger"] == JAN][0]["direction"] == "return"
    real = W.r4_rebalance
    monkeypatch.setattr(W, "r4_rebalance", lambda i, e, wts, *a, **k: real(i, e, list(reversed(wts)), *a, **k))
    with pytest.raises(W.WalkAbort, match="淨流入方向"):
        walk(st, d, q=0.3, D=0.60)


# ---------------------------------------------------------------- 必改 2、建議 5：中止只印哪一步、完整訊息封存、重跑要明示

def _main_env(monkeypatch, tmp_path):
    """main 換成假資料：前置檢查、載入資料、無管制核對換掉，輸出路徑換到 tmp。"""
    import types
    d, st = _d_scenario()
    t = T.tg(d, [LEVERED] * len(d))
    reg = json.loads((ROOT / "config" / "r5_b_registration.json").read_text(encoding="utf-8"))

    def fake_pre(root=W.ROOT, after_failure=None):  # 只留輸出／失敗紀錄的檢查，登記、blob、git 狀態不核
        W.check_outputs(after_failure)
        return reg, W.REG_SHA256, {"commit": "fake"}, {"blobs": {}, "pass": True}

    def fake_unc(setup, targets, r4reg, saved, panel, us):
        runs = {k: W.run_walk(setup, targets, W.WalkCfg(q=q, controlled=False))
                for k, q in (("0", 0.0), ("30", 0.3), ("50", 0.5), ("100", 1.0))}
        return {"pass": True}, runs

    for name in ("RESULT_PATH", "SHA_PATH", "X_PATH", "META_PATH", "FAIL_PATH", "ABORT_PATH"):
        monkeypatch.setattr(W, name, tmp_path / getattr(W, name).name)
    monkeypatch.setattr(W, "preflight", fake_pre)
    monkeypatch.setattr(W, "_load_inputs", lambda reg_: ({}, types.SimpleNamespace(panel=None, sha={"fake": "0"}),
                                                         st, t, {}, {}))
    monkeypatch.setattr(W, "uncontrolled_checks", fake_unc)
    return d


def test_main_abort_prints_only_stage_and_seals_message(monkeypatch, tmp_path, capsys):
    import re
    d = _main_env(monkeypatch, tmp_path)
    real = W.Walk._annual_step

    def boom(self, i, *a, **k):
        if self.cfg.controlled and self.cfg.q == 0.3:
            raise W.WalkAbort(f"{self.dates[i]} 延後重判和 policy 開關對不上")
        return real(self, i, *a, **k)

    monkeypatch.setattr(W.Walk, "_annual_step", boom)
    assert W.main([]) == 3
    out = capsys.readouterr()
    assert out.out.strip() == "中止：主跑 B" and not out.err
    assert not re.search(r"\d{4}-\d{2}-\d{2}", out.out) and "對不上" not in out.out
    sealed = W.ABORT_PATH.read_text(encoding="utf-8")
    assert "中止：主跑 B" in sealed and "延後重判和 policy 開關對不上" in sealed and "Traceback" in sealed
    assert json.loads(W.FAIL_PATH.read_text(encoding="utf-8"))[0]["stage"] == "主跑 B"
    assert not W.RESULT_PATH.exists() and not W.X_PATH.exists() and not W.SHA_PATH.exists()
    # 其他例外（不是 WalkAbort）也一樣：沒帶 --after-failure 就不准重跑；帶了才跑
    monkeypatch.setattr(W.Walk, "_annual_step", real)
    assert W.main([]) == 2
    assert "--after-failure" in capsys.readouterr().out
    monkeypatch.setattr(W, "v_d", lambda *a, **k: {}["2020-04-27"])
    assert W.main(["--after-failure", "測試"]) == 3
    assert capsys.readouterr().out.strip() == "中止：V-e B 主跑"
    assert "KeyError" in W.ABORT_PATH.read_text(encoding="utf-8")


def test_main_rerun_after_failure_records_previous_attempts(monkeypatch, tmp_path, capsys):
    _main_env(monkeypatch, tmp_path)
    W.FAIL_PATH.write_text(json.dumps([{"at": "t", "kind": "abort", "stage": "主跑 B"}]), encoding="utf-8")
    assert W.main(["--after-failure", "修好延後重判順序"]) == 0
    top = json.loads(W.RESULT_PATH.read_text(encoding="utf-8"))
    assert top["rerun"] == {"reason": "修好延後重判順序", "previous_attempts": [{"kind": "abort", "stage": "主跑 B"}]}
    assert top["known_biases"] and W.X_PATH.exists() and W.SHA_PATH.exists()
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == r4.file_sha256(W.RESULT_PATH)


def test_preflight_after_failure_flag_rules(tmp_path, monkeypatch):
    for name in ("RESULT_PATH", "SHA_PATH", "X_PATH", "FAIL_PATH"):
        monkeypatch.setattr(W, name, tmp_path / getattr(W, name).name)
    with pytest.raises(r4.R4Abort, match="不能帶"):
        W.preflight(after_failure="x")
    W.FAIL_PATH.write_text("[]", encoding="utf-8")
    with pytest.raises(r4.R4Abort, match="--after-failure"):
        W.preflight()
    with pytest.raises(r4.R4Abort, match="--after-failure"):
        W.preflight(after_failure="  ")


def test_main_validation_failure_records_only_pass_fail(monkeypatch, tmp_path, capsys):
    _main_env(monkeypatch, tmp_path)
    monkeypatch.setattr(W, "v_d", lambda *a, **k: {"pass": False, "compared_days": 123, "first_breaker": "2020-04-27"})
    assert W.main([]) == 1
    rec = json.loads(W.FAIL_PATH.read_text(encoding="utf-8"))
    assert rec[0]["kind"] == "validation" and set(rec[0]) == {"at", "kind", "validation"}
    assert all(v in (True, False, None) for v in rec[0]["validation"].values())
    assert "2020-04-27" not in capsys.readouterr().out and not W.RESULT_PATH.exists()


def test_this_wave_r4_cummax_matches_r4_event_drops():
    """判斷 7：另留 r4 event_drops 算法（全期累計最高點）給審查者核對，和 r4 的函式同值。"""
    idx = [str(x.date()) for x in pd.bdate_range("2026-09-01", periods=60)]
    v = np.r_[np.linspace(1.0, 1.3, 20), np.linspace(1.3, 1.1, 10), np.linspace(1.1, 1.2, 15), np.linspace(1.2, 0.9, 15)]
    s = pd.Series(v, index=idx)
    a, b = idx[25], idx[-1]
    mine = W.wave_info_cummax(s, a, b)
    ref = r4.event_drops(s, [(a, b, "")])[0]
    assert round(mine["drop"], 4) == ref["drop"] and mine["peak"] == ref["peak"] and mine["trough"] == ref["trough"]
    assert mine["peak"] < a  # 全期最高點在區間前 → 和登記算法（區間最高點）不同
    reg = json.loads((ROOT / "config" / "r5_b_registration.json").read_text(encoding="utf-8"))
    reg = {**reg, "period": {**reg["period"], "this_wave": {"peak_from": a, "to": b}}}
    assert not W.periods(s, reg)["this_wave_r4_cummax_reviewer_only"]["same_as_this_wave"]


def test_idle_sell_after_january_carve_is_not_counted_as_breaker_trade(monkeypatch):
    """建議 2：熔斷成交只標恢復日當天、半額結束和它順延的那筆。1 月內部檢討切出 Q_idle 後的賣單照引擎原因，
    不算熔斷造成。真資料上要 Q_rule 抱 0050、現金不夠才撥得到股數，合成資料不好湊：這裡把 1 月檢討換成
    「從 Q_0050 撥帳戶 2% 進 Q_idle」（先拿現金，不夠撥 0050 股數），只測標籤。"""
    d, st = _d_scenario()
    k_jan = next(k for k, x in enumerate(d) if x.startswith("2021"))

    def fake_review(self, i, rv, stress_rec, n_checks):
        if self.get("q0050") is not None:  # 只動 2021 年 1 月（半額期內）那次
            self._carve_idle(i, self.get("q0050"), 0.02 * rv["account_open"], why="1 月內部檢討")

    monkeypatch.setattr(W.Walk, "_review", fake_review)
    w, _ = walk(st, d, D=0.30)
    carved = [e for e in kinds(w, "idle_carved") if e["date"] == d[k_jan]]
    assert carved and carved[0]["shares_0050"] > 0
    s = fills(w, d[k_jan + 1], CORE, "sell", W.Q_LABEL_IDLE)
    assert s and s[0].reason not in W.BREAKER_REASONS
    assert W.trade_summary(w)["breaker_trades_by_reason"]["恢復"] == len([t for t in fills(w) if t.reason == "恢復"])
