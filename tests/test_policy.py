"""帳戶架構 M3（review r4 adv3 規格 v4）：policy.py 純函式，全部用假資料。對應規格 6.1 V2。"""

import hashlib
import json
from pathlib import Path

import pytest

from twswing.sim.policy import (
    TW_FLOOR, BreakerState, MixedQuantError, Strat, alert_line, allocate, annual_transfer, annual_transfer_recheck,
    anomaly_dd, breaker_step,
    effective_answer, initial_setup, load_policy, phase_from_status, move_out, q1_mode, quant_anomaly_dd, recovery_ok,
    setup_day, single_dd_line, stress_dd, stress_total, unit_nav, user_line,
)

ROOT = Path(__file__).resolve().parents[1]
S_ETF, D_ETF = 0.68025, 0.6745
PLANS = {"A": {"long": 1.0, "quant": 0.0}, "B": {"long": 0.7, "quant": 0.3}, "C": {"long": 0.5, "quant": 0.5}}


def etf(phase="full", S=S_ETF, D=D_ETF):
    return Strat("etf", S, D, etf_type=True, phase=phase, groups={"etf_rule": 1.0})


def tstrat(id, S, D, phase="full", groups=None):
    """測配錢數學用的 ETF 型假策略（這版只支援實際下單全是 ETF 型）。"""
    return Strat(id, S, D, etf_type=True, phase=phase, groups=groups or {})


def run(navs, *, D=0.5, H=None, strats=None, dest="cash", start="2027-01-04", recover=None, peak=None):
    """每天一個假日期（月份照真的走：第 k 天＝start 往後 k 天）。recover：哪幾天恢復條件過。"""
    from datetime import date, timedelta
    d0 = date.fromisoformat(start)
    st, all_ev = BreakerState(peak=peak or navs[0]), []
    for k, nav in enumerate(navs):
        day = (d0 + timedelta(days=k)).isoformat()
        st, ev = breaker_step(st, day=day, nav=nav, D=D, H=H, strats=strats or [etf()], dest=dest,
                              can_recover=bool(recover and recover(day)))
        all_ev += ev
    return st, all_ev


def kinds(ev, kind):
    return [e for e in ev if e["kind"] == kind]


# ---------------------------------------------------------------- 設定檔（M2）和 r4_risk 核對

def test_policy_config_matches_frozen_r4_risk():
    pol = load_policy()
    assert pol["plan"] is None
    src = pol["source"]
    risk_path = ROOT / "archive" / "research-2026-12" / src["file"]  # 12/23 封存（設定檔裡記的是封存前的路徑）
    assert risk_path.exists()
    raw = risk_path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == src["sha256"]
    risk = json.loads(raw)
    assert risk["data_through"] == src["data_through"] and risk["rule_id"] == src["rule_id"]

    def get(path):
        o = risk
        for k in path.split("."):
            o = o[k]
        return abs(o)

    e = pol["strategies"]["etf"]
    assert get(e["mdd_from"]) == e["mdd"] and get(e["p95_from"]) == e["p95"]
    f = pol["floors"]["tw"]
    assert get(f["mdd_from"]) == f["mdd"] and get(f["p95_from"]) == f["p95"]
    floor = stress_dd(f["mdd"], f["p95"], floor=None, may_be_all_equity=False)
    assert floor == f["value"] == TW_FLOOR == pol["long"]["S_long_tw"]
    assert stress_dd(e["mdd"], e["p95"], floor=floor) == pytest.approx(e["S"], abs=1e-12)
    assert anomaly_dd(e["mdd"], e["p95"]) == e["D"]
    assert pol["budget"]["S_ref"] == e["S"]
    # 4.2 表：B＝量化比例 × 68.025%、D＝量化比例 × 67.45%（每 100 萬，萬）
    assert round(0.3 * e["S"] * 100, 1) == 20.4 and round(0.3 * e["D"] * 100, 1) == 20.2
    assert round(0.5 * e["S"] * 100, 1) == 34.0 and round(0.5 * e["D"] * 100, 1) == 33.7
    assert pol["plan_options"] == PLANS


def test_config_unknowns_are_explicit_null_waiting_january():
    pol = load_policy()
    assert pol["floors"]["us"]["value"] is None and "1 月" in pol["floors"]["us"]["pending"]
    for k in ("qqq_200ma", "qld_vol", "u1"):
        s = pol["strategies"][k]
        assert s["S"] is None and s["D"] is None and "1 月" in s["pending"], k
    for k, s in pol["strategies"].items():
        if s["S"] is None:
            assert s.get("pending"), k
    from twswing.status import bucket
    assert all(bucket(k) == s["bucket"] for k, s in pol["strategies"].items())


def test_us_strategy_cannot_get_stress_before_floor():
    with pytest.raises(ValueError):
        stress_dd(0.3, 0.4, floor=None)  # 美股下限 1 月才有


# ---------------------------------------------------------------- 2.1

def test_unit_nav_transfers_are_not_pnl():
    # 第 2 天撥回長期 50 萬、第 3 天存進 30 萬：淨值不動，跌幅不會因此出現
    vals = [100.0, 110.0, 60.0, 90.0, 81.0]
    flows = [0, 0, -50.0, 30.0, 0]
    nav = unit_nav(vals, flows)
    assert nav[:4] == pytest.approx([1.0, 1.1, 1.1, 1.1])
    assert nav[4] == pytest.approx(1.1 * 81 / 90)


def test_withdrawal_day_cannot_trigger_breaker():
    nav = unit_nav([100.0, 100.0, 10.0, 10.0], [0, 0, -90.0, 0])  # 撥走九成
    st, ev = run(nav, D=0.5, H=0.2)
    assert not kinds(ev, "breaker") and not kinds(ev, "alert_on") and st.mode == "normal"


def test_stress_floor_and_d_le_s_invariant():
    assert stress_dd(0.2, 0.3, floor=TW_FLOOR) == TW_FLOOR  # 下限
    assert stress_dd(0.2, 0.3, floor=TW_FLOOR, may_be_all_equity=False) == pytest.approx(0.3)
    assert stress_dd(0.4535, 0.6745, floor=TW_FLOOR) == pytest.approx(S_ETF)
    for mdd in (0.1, 0.3, 0.4535, 0.66, 0.9):
        for p95 in (0.2, 0.5109, 0.6745, 0.99):
            assert anomaly_dd(mdd, p95) <= stress_dd(mdd, p95, floor=TW_FLOOR) + 1e-15
    with pytest.raises(ValueError):
        allocate(100, 50, [tstrat("x", 0.5, 0.6)])


def test_user_line_and_amendment():
    assert user_line(None) is None and user_line(40) == 0.4
    assert effective_answer([(0, 40)], 0) == 40
    assert effective_answer([(0, 40), (7, 55)], 0) == 55  # 10 個交易日內改一次 → 改過的算數
    assert effective_answer([(0, 40), (10, 55)], 0) == 55
    assert effective_answer([(0, 40), (11, 55)], 0) == 40  # 超過期限不算
    assert effective_answer([(0, 40), (3, 55), (5, 60)], 0) == 55  # 只能改一次


def test_amendment_window_starts_from_report_read_day():
    """B5：10 個交易日從「看完回報」起算，不是答題那天。"""
    assert effective_answer([(0, 40), (14, 55)], 5) == 55  # 答題後 14 天、看完回報後 9 天 → 算
    assert effective_answer([(0, 40), (15, 55)], 5) == 55  # 看完回報後第 10 天 → 算
    assert effective_answer([(0, 40), (16, 55)], 5) == 40  # 第 11 天 → 不算
    assert effective_answer([(0, 40), (30, 55)], None) == 55  # 還沒看完回報：期限還沒開始
    with pytest.raises(TypeError):  # 回報日必填
        effective_answer([(0, 40), (7, 55)])


# ---------------------------------------------------------------- 2.2 配錢

def test_single_etf_uses_whole_quant():
    a = allocate(50.0, 50 * S_ETF, [etf()])
    r = a["strategies"]["etf"]
    assert r["B_i"] == pytest.approx(50 * S_ETF) and r["invest"] == pytest.approx(50.0)
    assert a["idle_cash"] == pytest.approx(0.0) and a["D_quant"] == D_ETF


def test_equal_risk_same_signal_cap_and_no_leverage():
    cs = tstrat("core_satellite", 0.80, 0.75, groups={"etf_rule": 0.7, "breakout": 0.3})
    bo = tstrat("breakout", 0.99, 0.95, groups={"breakout": 1.0})
    B = 50 * S_ETF
    a = allocate(50.0, B, [etf(), cs, bo])
    rows = a["strategies"]
    etf_rule = rows["etf"]["B_i"] + 0.7 * rows["core_satellite"]["B_i"]
    assert etf_rule <= 0.5 * B + 1e-9  # 同訊號合併 ≤ B 的 50%
    assert rows["breakout"]["B_i"] == pytest.approx(B / 3)  # 沒超過的不被縮、也不多拿
    inv = sum(r["invest"] for r in rows.values())
    assert inv <= 50.0 + 1e-9 and all(r["invest"] <= 50.0 for r in rows.values())
    assert stress_total(a, [etf(), cs, bo]) <= B + 1e-9
    assert a["D_quant"] == pytest.approx(quant_anomaly_dd(
        {k: r["invest"] for k, r in rows.items()}, {"etf": D_ETF, "core_satellite": 0.75, "breakout": 0.95}))


def test_D_quant_hand_computed_weighted_mean():
    # 兩個策略、S 相同 → 等風險投入一樣（各 B/2÷S）；D 不同 → D_量化＝(0.6+0.3)/2，不是 min、也不是 max
    a = allocate(100.0, 40.0, [tstrat("a", 0.8, 0.6), tstrat("b", 0.8, 0.3)])
    assert a["strategies"]["a"]["invest"] == pytest.approx(25.0) == a["strategies"]["b"]["invest"]
    assert a["D_quant"] == pytest.approx(0.45)
    # S 不同 → 投入 25 和 50，加權 (25×0.6+50×0.3)/75＝0.4
    a = allocate(100.0, 40.0, [tstrat("a", 0.8, 0.6), tstrat("b", 0.4, 0.3)])
    assert a["D_quant"] == pytest.approx(0.4)
    assert quant_anomaly_dd({"a": 25.0, "b": 50.0}, {"a": 0.6, "b": 0.3}) == pytest.approx(0.4)


def test_sum_invest_capped_by_capital():
    low = tstrat("short", 0.2, 0.15)  # 壓力小 → B_i ÷ S 會超過本金
    a = allocate(50.0, 50 * S_ETF, [low])
    assert a["strategies"]["short"]["invest"] == pytest.approx(50.0)


def test_etf_demoted_and_half_hold_0050_non_etf_demoted_to_cash():
    other = tstrat("x", 0.9, 0.8, phase="half")
    a = allocate(50.0, 50 * S_ETF, [etf("demoted"), other])
    e, x = a["strategies"]["etf"], a["strategies"]["x"]
    # 判斷 2：降級的 ETF 照 S_i 占一份 B_i（不是 0、不讓給別人）
    assert e["B_i"] == pytest.approx(50 * S_ETF / 2) and x["B_i"] == pytest.approx(50 * S_ETF / 2)
    assert e["invest"] == pytest.approx(e["B_i"] / S_ETF) and e["invest"] > 0
    assert e["etf_0050"] == pytest.approx(e["invest"]) and e["in_rule"] == 0 and e["cash"] == 0
    assert x["in_rule"] == pytest.approx(x["invest"] / 2) and x["etf_0050"] == pytest.approx(x["invest"] / 2)
    assert a["idle_cash"] == pytest.approx(50.0 - e["invest"] - x["invest"])
    h = allocate(50.0, 50 * S_ETF, [etf("half")])["strategies"]["etf"]
    assert h["in_rule"] == pytest.approx(25.0) and h["etf_0050"] == pytest.approx(25.0) and h["cash"] == 0
    # 非 ETF 型降級不占份、錢照 2.2
    d = allocate(50.0, 50 * S_ETF, [Strat("x", 0.9, 0.8, phase="demoted")])
    assert d["strategies"]["x"]["invest"] == 0 and d["idle_cash"] == pytest.approx(50.0)
    d = allocate(50.0, 50 * S_ETF, [etf(), Strat("x", 0.9, 0.8, phase="demoted")])  # 不占份 → ETF 拿全部
    assert d["strategies"]["etf"]["invest"] == pytest.approx(50.0)


def test_etf_hits_D_only_its_invest_goes_0050_gap_stays_cash():
    """W1：照 2.3 (b)：ETF 策略的投入_i 全部 0050，Σ投入 < 本金的差額照 2.2（現金），不是整份量化都 0050。"""
    a = allocate(50.0, 50 * S_ETF, [etf(S=0.80, D=0.70)], d_hold=True)  # 1 月 S 更新變大的情況
    r = a["strategies"]["etf"]
    assert r["etf_0050"] == pytest.approx(50 * S_ETF / 0.80) and r["in_rule"] == 0
    assert a["idle_cash"] == pytest.approx(50.0 - r["etf_0050"]) and a["idle_cash"] > 0
    same = allocate(50.0, 50 * S_ETF, [etf()], d_hold=True)  # S 沒更新：兩種說法一樣
    assert same["strategies"]["etf"]["etf_0050"] == pytest.approx(50.0) and same["idle_cash"] == pytest.approx(0)


def test_removed_0050_stays_and_v2_invariant_holds():
    B = 50 * S_ETF
    leftover = 50 * S_ETF / S_ETF  # 移除那份 0050 留到 1 月
    cs = tstrat("core_satellite", 0.8, 0.75, groups={"etf_rule": 0.7, "breakout": 0.3})
    a = allocate(60.0, B, [etf("removed"), cs], other_0050=leftover)
    assert a["strategies"]["etf"]["invest"] == 0 and a["other_0050"] == leftover
    assert stress_total(a, [etf("removed"), cs]) <= B + 1e-9
    for strats in ([etf()], [etf("half")], [etf("demoted")], [etf("demoted"), cs], [etf(), cs]):
        for d_hold in (False, True):
            for o in (0.0, 10.0):
                al = allocate(60.0, B, strats, d_hold=d_hold, other_0050=o)
                assert stress_total(al, strats) <= B + 1e-9, (strats, d_hold, o)
                if strats[0].phase == "demoted":  # 降級的 ETF 仍占份：它的 0050 有算進 stress_total
                    e = al["strategies"]["etf"]
                    assert e["invest"] > 0 and e["etf_0050"] == pytest.approx(e["invest"]), (strats, d_hold, o)


# ---------------------------------------------------------------- 2.3 熔斷

def test_threshold_equal_triggers():
    st, ev = run([1.0, 0.5], D=0.5)
    assert kinds(ev, "breaker")[0]["line"] == "D" and st.mode == "hold0050"
    st, ev = run([1.0, 0.7], D=0.5, H=0.3)
    assert kinds(ev, "breaker")[0]["line"] == "H" and st.mode == "exit"
    st, ev = run([1.0, 0.75], D=0.5)  # 警戒線 0.25 剛好
    assert kinds(ev, "alert_on") and st.alert and st.mode == "normal"


def test_alert_line_uses_min_but_breaker_lines_separate():
    assert alert_line(None, 0.6745) == pytest.approx(0.33725)
    assert alert_line(0.8, 0.6745) == pytest.approx(0.33725)
    assert alert_line(0.3, 0.6745) == pytest.approx(0.15)
    # H 比 D 深：不取 min → 跌到 D 先停在 0050；跌到 H 才出場
    st, ev = run([1.0, 0.6, 0.3, 0.19], D=0.4, H=0.8, dest="cash")
    b = kinds(ev, "breaker")
    assert [(x["line"], x["mode"]) for x in b] == [("D", "hold0050"), ("H", "exit")]
    assert st.mode == "exit" and st.peak == 1.0  # 同一個最高點
    ex = [e["order"] for e in kinds(ev, "executed")]
    assert ("switch_to_0050", "00631L") in ex
    assert st.pending == (("sell", "00631L"), ("sell", "0050"))  # 碰 H 隔天開盤執行
    # 沒答 → 只有 D
    st, ev = run([1.0, 0.6, 0.3, 0.19], D=0.4, H=None)
    assert [x["line"] for x in kinds(ev, "breaker")] == ["D"] and st.mode == "hold0050"


def test_H_shallower_than_D_triggers_first_and_d_not_min():
    st, ev = run([1.0, 0.75], D=0.6745, H=0.25)
    assert [x["line"] for x in kinds(ev, "breaker")] == ["H"]
    st, ev = run([1.0, 0.70], D=0.25, H=0.6745)  # D 先碰 → 0050，不賣
    assert st.mode == "hold0050" and st.pending == (("switch_to_0050", "00631L"),)


def test_mixed_or_unpriced_live_strategies_raise():
    """必改 2：QQQ（非 ETF 型、S／D 還沒算）實際下單時，配錢和熔斷都不能用這版（2.3 (c)、QQQ 部位不在單裡）。"""
    qqq = Strat("qqq_200ma", None, None, etf_type=False)
    qqq_priced = Strat("qqq_200ma", 0.6, 0.5, etf_type=False)
    etf_unpriced = Strat("etf", None, None, etf_type=True)
    for strats in ([etf(), qqq], [etf(), qqq_priced], [qqq_priced], [etf(), Strat("x", 0.9, 0.8, phase="half")],
                   [etf_unpriced], [Strat("etf", None, None, etf_type=True, phase="demoted")]):
        with pytest.raises(MixedQuantError):
            allocate(50.0, 50 * S_ETF, strats)
        if any(s.phase in ("full", "half") for s in strats):
            with pytest.raises(MixedQuantError):
                breaker_step(BreakerState(peak=1.0), day="2027-03-01", nav=0.99, D=0.5, strats=strats)
    with pytest.raises(TypeError):  # strats 必填，沒有預設值
        breaker_step(BreakerState(peak=1.0), day="2027-03-01", nav=0.99, D=0.5)
    # 非 ETF 型只在模擬／降級（不實際下單）不擋
    breaker_step(BreakerState(peak=1.0), day="2027-03-01", nav=0.99, D=0.5,
                 strats=[etf(), Strat("qqq_200ma", None, None, phase="demoted")])


def test_stress_total_skips_non_slot_strategies_without_S():
    """必改 1（第 2 輪）：模擬／降級的非 ETF 型 S＝None 不占份，stress_total 不能當掉。"""
    for other in (Strat("qqq_200ma", None, None, phase="demoted"), Strat("qld_vol", None, None, phase="paper"),
                  Strat("qqq_200ma", None, None, phase="removed")):
        strats = [etf(), other]
        a = allocate(50.0, 50 * S_ETF, strats)
        assert a["strategies"]["etf"]["invest"] == pytest.approx(50.0)
        assert stress_total(a, strats) == pytest.approx(50 * S_ETF)


def test_phase_must_be_known_and_config_status_maps_explicitly():
    """必改 2（第 2 輪）：config 的 live／paper／research 不能直接當 phase，繞過 check_live。"""
    for bad in ("live", "paper_trading", "research", "", "Full"):
        with pytest.raises(ValueError):
            Strat("qqq_200ma", None, None, phase=bad)
    assert phase_from_status("live", half=False) == "full" and phase_from_status("live", half=True) == "half"
    assert phase_from_status("paper", half=False) == "paper" and phase_from_status("research", half=False) == "paper"
    with pytest.raises(ValueError):
        phase_from_status("demoted", half=False)
    with pytest.raises(TypeError):  # live 要明確說是不是半額期
        phase_from_status("live")
    # config 照實轉：qqq_200ma 是 live、非 ETF、S／D null → 擋下；paper 的 qld_vol 不擋
    pol = load_policy()
    strats = [Strat(k, v.get("S"), v.get("D"), etf_type=v["etf_type"], phase=phase_from_status(v["status"], half=False))
              for k, v in pol["strategies"].items() if v["bucket"] == "quant"]
    assert any(s.id == "qqq_200ma" and s.phase == "full" for s in strats)
    with pytest.raises(MixedQuantError):
        allocate(50.0, 50 * S_ETF, strats)
    with pytest.raises(MixedQuantError):
        breaker_step(BreakerState(peak=1.0), day="2027-03-01", nav=0.6, D=0.4, strats=strats)


def test_H_to_long_transfers_0050_directly():
    st, ev = run([1.0, 0.6, 0.3], D=0.4, H=0.7, dest="long")
    assert st.pending == (("sell", "00631L"), ("transfer_to_long", "0050"), ("transfer_to_long", "cash"))
    assert ("sell", "0050") not in st.pending  # 去處是長期：0050 不賣
    o = move_out({"0050": 12345, "00631L": 0}, 1000.0, 1.0, "long")
    assert o["transfer_shares"] == {"0050": 12345} and "0050" not in o["sell"] and o["cash"] == 1000.0
    o = move_out({"0050": 1000, "00631L": 3000}, 0.0, 1.0, "long")
    assert o["transfer_shares"] == {"0050": 1000} and o["sell"] == {"00631L": 3000}
    o = move_out({"0050": 1000, "00631L": 3000}, 0.0, 1.0, "cash")
    assert o["transfer_shares"] == {} and o["sell"] == {"0050": 1000, "00631L": 3000}


def test_six_months_from_last_trigger_no_early_recovery_and_peak_frozen():
    # D=0.3：第 1 天碰 D；之後回升（模擬變好、淨值甚至創高）也不恢復、最高點不重設
    navs = [1.0, 0.65] + [1.2] * 20 + [0.65] + [0.9] * 200
    st, ev = run(navs, D=0.3, recover=lambda d: True)
    trig = kinds(ev, "retrigger")
    assert trig and trig[0]["day"] == "2027-01-26"  # 回升後再跌破 D：重新起算
    rec = kinds(ev, "recover")
    assert rec and rec[0]["day"] == "2027-07-26"  # 最後一次觸發起算 6 個月
    assert st.mode == "normal" and st.half_until == "2028-01-26" and st.peak == 0.9  # 恢復那天才重設
    st2, ev2 = run([1.0, 0.65] + [1.2] * 30, D=0.3, recover=lambda d: True)
    assert st2.peak == 1.0 and st2.mode == "hold0050"  # 熔斷中創高也不重設
    st3, ev3 = run([1.0, 0.65] + [0.9] * 200, D=0.3, recover=lambda d: False)
    assert st3.mode == "hold0050" and not kinds(ev3, "recover")  # 條件沒過不恢復


def test_line_keeps_cause_after_exit_and_H_recross_restarts():
    # B1：H 出場後回升、再跌破 D：只重新起算，line 仍是 H（6.3 熔斷紀錄記碰到的是哪一條）
    navs = [1.0, 0.45, 0.8, 0.65]  # 0.45 碰 H 出場；0.8 回到兩條線之上；0.65 只再跌破 D
    st, ev = run(navs, D=0.3, H=0.5)
    assert [x["line"] for x in kinds(ev, "breaker")] == ["H"]
    assert [(x["line"], x["day"]) for x in kinds(ev, "retrigger")] == [("D", "2027-01-07")]
    assert st.mode == "exit" and st.line == "H" and st.last_trigger == "2027-01-07"
    # B2：已出場後回到 H 之上再跌破 H → 重新起算 6 個月
    navs = [1.0, 0.75] + [0.9] * 30 + [0.75] + [0.75] * 200
    st, ev = run(navs, D=0.6, H=0.2, recover=lambda d: True)
    assert [x["day"] for x in kinds(ev, "retrigger")] == ["2027-02-05"]
    assert kinds(ev, "recover")[0]["day"] == "2027-08-05"


def test_H_still_checked_during_D_breaker_and_restarts_clock():
    navs = [1.0, 0.65] + [0.65] * 100 + [0.45] + [0.45] * 200
    st, ev = run(navs, D=0.3, H=0.5, recover=lambda d: True)
    b = kinds(ev, "breaker")
    assert [x["line"] for x in b] == ["D", "H"] and b[1]["day"] == "2027-04-16"
    assert kinds(ev, "recover")[0]["day"] == "2027-10-16"


def test_breaker_and_demotion_same_day_only_breaker_but_counted():
    st = BreakerState(peak=1.0)
    st, ev = breaker_step(st, day="2027-03-01", nav=0.6, D=0.4, strats=[etf()], demote=["etf"])
    assert [e["kind"] for e in ev] == ["breaker", "demote_counted"]
    assert ev[1]["executed"] is False
    st = BreakerState(peak=1.0)
    st, ev = breaker_step(st, day="2027-03-01", nav=0.9, D=0.4, strats=[etf()], demote=["etf"])
    assert [e["kind"] for e in ev] == ["demote"]


def test_blocked_sell_carried_until_tradable():
    st = BreakerState(peak=1.0)
    st, _ = breaker_step(st, day="2027-03-01", nav=0.6, D=0.4, H=0.3, strats=[etf()])
    st, ev = breaker_step(st, day="2027-03-02", nav=0.55, D=0.4, H=0.3, strats=[etf()], tradable={"00631L": False})
    assert ("sell", "00631L") in st.pending and ("sell", "0050") not in st.pending
    assert [e["order"] for e in kinds(ev, "executed")] == [("sell", "0050")]
    st, ev = breaker_step(st, day="2027-03-03", nav=0.55, D=0.4, H=0.3, strats=[etf()], tradable={"00631L": True})
    assert st.pending == () and [e["order"] for e in kinds(ev, "executed")] == [("sell", "00631L")]


def test_H_replaces_queued_blocked_switch_order():
    """B6：D 熔斷的 switch_to_0050 被擋還在排隊時碰到 H，換成出場單，不留兩張衝突的 00631L 單。"""
    for dest, exit_orders in (("cash", (("sell", "00631L"), ("sell", "0050"))),
                              ("long", (("sell", "00631L"), ("transfer_to_long", "0050"),
                                        ("transfer_to_long", "cash")))):
        st = BreakerState(peak=1.0)
        st, _ = breaker_step(st, day="2027-03-01", nav=0.6, D=0.4, H=0.7, dest=dest, strats=[etf()])
        assert st.pending == (("switch_to_0050", "00631L"),)
        st, ev = breaker_step(st, day="2027-03-02", nav=0.25, D=0.4, H=0.7, dest=dest, strats=[etf()],
                              tradable={"00631L": False})
        assert st.mode == "exit" and st.pending == exit_orders
        assert [e["order"] for e in kinds(ev, "cancelled")] == [("switch_to_0050", "00631L")]
        st, ev = breaker_step(st, day="2027-03-03", nav=0.25, D=0.4, H=0.7, dest=dest, strats=[etf()])
        assert st.pending == () and tuple(e["order"] for e in kinds(ev, "executed")) == exit_orders


def test_single_strategy_has_no_dd_line_and_etf_recovery_ignores_pf():
    assert single_dd_line(0.6745, 1) is None and single_dd_line(0.6745, 2) == 0.6745
    assert recovery_ok(True, execution_ok=True, e9_ok=False) is True  # ETF 型不看 PF、不比 0050
    assert recovery_ok(True, execution_ok=False, e9_ok=True) is False
    assert recovery_ok(False, execution_ok=True, e9_ok=False) is False


# ---------------------------------------------------------------- 年度轉帳

def test_annual_transfer_alert_and_breaker():
    assert annual_transfer(30, 70, 0.5, alert=False)["amount"] == pytest.approx(20)
    assert annual_transfer(30, 70, 0.5, alert=True) == {"amount": 0.0, "skipped": "alert"}  # 警戒不補錢
    assert annual_transfer(60, 40, 0.5, alert=True)["amount"] == pytest.approx(-10)  # 超過的照常撥回
    assert annual_transfer(30, 70, 0.5, alert=False, unpriced_live=True)["skipped"] == "unpriced"
    for mode in ("hold0050", "exit"):
        assert annual_transfer(60, 40, 0.5, alert=False, breaker_mode=mode) == {"amount": 0.0, "skipped": "breaker"}


# ---------------------------------------------------------------- 4.3 第 1 題和選定日

def test_q1_modes_and_data_pause():
    assert q1_mode(1) == "temporary_C" and q1_mode(2) == "wait" and q1_mode(None) == "wait"
    assert q1_mode("不確定") == "wait" and q1_mode(1, data_paused=True) == "wait"
    days = [f"2027-01-{d:02d}" for d in range(1, 31)]
    assert setup_day(3, days) == days[13]


def test_choice_1_select_day():
    sh = {"0050": 2000, "00631L": 5000}
    assert initial_setup(1, "C", rule_in=True, plans=PLANS, quant_shares=sh, current_ratio=0.5) == {"action": "none"}
    assert initial_setup(1, None, rule_in=True, plans=PLANS, current_ratio=0.5)["action"] == "keep_temporary_C"
    a = initial_setup(1, "A", rule_in=True, plans=PLANS, quant_shares=sh, quant_cash=100.0, current_ratio=0.5)
    assert a["orders"]["transfer_shares"] == {"0050": 2000} and a["orders"]["sell"] == {"00631L": 5000}
    assert a["orders"]["cash"] == 100.0
    b = initial_setup(1, "B", rule_in=True, plans=PLANS, quant_shares=sh, current_ratio=0.5)
    assert b["orders"]["transfer_shares"] == {"0050": 800} and b["orders"]["sell"] == {"00631L": 2000}
    d = initial_setup(1, "A", rule_in=False, plans=PLANS, breaker_mode="exit", quant_cash=500.0,
                      current_ratio=0.5)
    assert d["action"] == "defer_to_recovery"  # 熔斷出場中（現金）→ 延到恢復日，不拿現金買 0050
    h = initial_setup(1, "A", rule_in=False, plans=PLANS, breaker_mode="hold0050",
                      quant_shares={"0050": 7000}, current_ratio=0.5)
    assert h["orders"]["transfer_shares"] == {"0050": 7000} and h["orders"]["sell"] == {}  # 0050 直接轉


def test_choice_2_builds_at_rule_state_on_select_day():
    b = initial_setup(2, "C", rule_in=True, plans=PLANS, current_ratio=0.5)
    assert b["action"] == "build" and b["switch_to_00631L"] is True and b["target_quant"] == 0.5
    assert initial_setup(None, "B", rule_in=False, plans=PLANS, current_ratio=0.5)["switch_to_00631L"] is False
    assert initial_setup(2, "A", rule_in=True, plans=PLANS, current_ratio=0.5) == {"action": "none"}
    assert initial_setup(2, None, rule_in=True, plans=PLANS, current_ratio=0.5) == {"action": "none"}


def test_current_ratio_required_and_choice_C_never_moves():
    """B4：選定日的實際占比必填；選 C 照規格不動（漂到 0.55 也不減碼，交給 1 月）。"""
    sh = {"0050": 2000, "00631L": 5000}
    with pytest.raises(TypeError):
        initial_setup(1, "B", rule_in=True, plans=PLANS, quant_shares=sh)
    for r in (0.45, 0.5, 0.55, 0.7):
        assert initial_setup(1, "C", rule_in=True, plans=PLANS, quant_shares=sh, current_ratio=r) == {"action": "none"}
    b = initial_setup(1, "B", rule_in=True, plans=PLANS, quant_shares=sh, current_ratio=0.55)
    t = PLANS["B"]["quant"]
    assert b["action"] == "reduce" and b["orders"]["sell"] == {"00631L": int(5000 * (0.55 - t) / 0.55 + 1e-9)}


# ---------------------------------------------------------------- adv3-amend1：年度轉帳執行細則

def test_amend1_transfer_day_unit_nav_opening_conversion_hand_computed():
    """轉帳日：nav_o＝轉帳前（開盤成交後）市值 ÷ 單位數；當天報酬＝(1＋前收→開盤)×(1＋轉帳後開盤→收盤)−1。"""
    # 第 0 天收 100（1 單位＝1.0）；第 1 天開盤 104（前收→開盤 +4%），撥回 54 → 剩 50，收盤 50×1.1＝55
    vals, flows, base = [100.0, 55.0], [0.0, -54.0], [None, 104.0]
    nav = unit_nav(vals, flows, flow_base_values=base)
    assert nav[1] == pytest.approx((1 + 0.04) * (1 + 0.10) - 1 + 1)
    # 補錢也一樣；之後沒有轉帳的日子＝收盤市值 ÷ 單位數
    nav = unit_nav([100.0, 120.0 * 1.05, 120.0 * 1.05 * 0.9], [0.0, 20.0, 0.0], flow_base_values=[None, 100.0, None])
    assert nav == pytest.approx([1.0, 1.05, 1.05 * 0.9])
    # 和收盤換算（預設）不同：同一組資料，收盤換算把開盤→收盤的損益算進轉帳金額
    assert unit_nav([100.0, 55.0], [0.0, -54.0])[1] != pytest.approx(1.144)


def test_amend1_unit_nav_default_unchanged_and_full_outflow_keeps_nav():
    vals, flows = [100.0, 110.0, 60.0, 90.0, 81.0], [0, 0, -50.0, 30.0, 0]
    assert unit_nav(vals, flows) == unit_nav(vals, flows, flow_base_values=None)
    # 全部轉出後淨值不動；再轉入用前一天淨值換算
    nav = unit_nav([100.0, 0.0, 0.0, 50.0, 55.0], [0, -100.0, 0, 50.0, 0], flow_base_values=[None, 100.0, None, 0.0, None])
    assert nav == pytest.approx([1.0, 1.0, 1.0, 1.0, 1.1])
    with pytest.raises(ValueError):
        unit_nav([100.0, 50.0], [0, -50.0], flow_base_values=[None, None])  # 有轉帳要給轉帳前市值


def _sl(*rows):
    return [{"value": v, "weight": w, "quant": q} for v, w, q in rows]


def test_amend1_one_percent_boundary_two_sleeves():
    # 總值 1000、量化目標 300；偏離 9.99 → small，10.01 → 不是 small
    r = annual_transfer(300 - 9.99, 700 + 9.99, 0.3, alert=False)
    assert r == {"amount": 0.0, "skipped": "small"}
    r = annual_transfer(300 - 10.01, 700 + 10.01, 0.3, alert=False)
    assert r["skipped"] is None and r["amount"] == pytest.approx(10.01)
    # 兩份時 sleeves＝None 和明寫兩份一樣
    s = _sl((300 - 10.01, 0.3, True), (700 + 10.01, 0.7, False))
    assert annual_transfer(300 - 10.01, 700 + 10.01, 0.3, alert=False, sleeves=s) == r


def test_amend1_three_sleeves_per_sleeve_drift_and_zero_weight():
    # 半額期：量化兩小份 q/2、q/2，合計剛好在目標（偏離 0），但一小份偏離 20 > 1% → 不是 small、金額 0
    s = _sl((170.0, 0.15, True), (130.0, 0.15, True), (700.0, 0.7, False))
    r = annual_transfer(300.0, 700.0, 0.3, alert=False, sleeves=s)
    assert r["skipped"] is None and r["amount"] == pytest.approx(0.0)
    # 小份都在 1% 內 → small
    s = _sl((154.0, 0.15, True), (146.0, 0.15, True), (700.0, 0.7, False))
    assert annual_transfer(300.0, 700.0, 0.3, alert=False, sleeves=s)["skipped"] == "small"
    # 權重 0 的閒置現金那份 ≥ 總值 1% → 不是 small（只撥出）；< 1% → small
    s = _sl((285.0, 0.3, True), (15.0, 0.0, True), (700.0, 0.7, False))
    r = annual_transfer(300.0, 700.0, 0.3, alert=False, sleeves=s)
    assert r["skipped"] is None and r["amount"] == pytest.approx(0.0)
    s = _sl((291.0, 0.3, True), (9.0, 0.0, True), (700.0, 0.7, False))
    assert annual_transfer(300.0, 700.0, 0.3, alert=False, sleeves=s)["skipped"] == "small"
    # 對不上的 sleeves 直接 raise
    with pytest.raises(ValueError):
        annual_transfer(300.0, 700.0, 0.3, alert=False, sleeves=_sl((290.0, 0.3, True), (700.0, 0.7, False)))


def test_amend1_order_breaker_then_small_then_alert():
    assert annual_transfer(250, 750, 0.3, alert=True, breaker_mode="hold0050")["skipped"] == "breaker"
    assert annual_transfer(295, 705, 0.3, alert=True)["skipped"] == "small"  # 偏離 < 1%：small 先於警戒
    assert annual_transfer(250, 750, 0.3, alert=True)["skipped"] == "alert"
    assert annual_transfer(250, 750, 0.3, alert=False, unpriced_live=True)["skipped"] == "unpriced"
    r = annual_transfer(350, 650, 0.3, alert=True)  # 警戒中照常撥回
    assert r["skipped"] is None and r["amount"] == pytest.approx(-50)


def test_amend1_postponed_then_breaker_cancels():
    assert annual_transfer_recheck(-50.0, prev_alert=False, prev_breaker_mode="hold0050") == \
        {"go": False, "cancelled": "breaker"}
    assert annual_transfer_recheck(+50.0, prev_alert=False, prev_breaker_mode="exit")["cancelled"] == "breaker"


def test_amend1_postponed_then_alert_cancels_only_topup():
    assert annual_transfer_recheck(+50.0, prev_alert=True, prev_breaker_mode="normal") == \
        {"go": False, "cancelled": "alert"}
    assert annual_transfer_recheck(-50.0, prev_alert=True, prev_breaker_mode="normal") == \
        {"go": True, "cancelled": None}
    assert annual_transfer_recheck(+50.0, prev_alert=False, prev_breaker_mode="normal",
                                   unpriced_live=True)["cancelled"] == "unpriced"


def test_amend1_postponed_direction_flip_uses_todays_direction():
    """前一天算出補錢（警戒中會取消），今天算出撥回 → 照今天的方向做，不取消。"""
    day1 = annual_transfer(250, 750, 0.3, alert=False)
    assert day1["amount"] > 0
    day2 = annual_transfer(360, 740, 0.3, alert=True)  # 開盤值變了，方向翻成撥回
    assert day2["skipped"] is None and day2["amount"] < 0
    assert annual_transfer_recheck(day2["amount"], prev_alert=True, prev_breaker_mode="normal")["go"]
    assert not annual_transfer_recheck(day1["amount"], prev_alert=True, prev_breaker_mode="normal")["go"]


def test_amend1_policy_file_fields():
    pol = load_policy()
    at = pol["annual_transfer"]
    for k in ("when", "alert", "breaker", "unpriced_live_strategy", "gate_state", "valuation", "min_drift",
              "direction", "netting", "blocked", "postponed_recheck"):
        assert k in at, k
    assert at["min_drift"]["value"] == 0.01
    assert "adv3-amend1" in pol["spec"] and "adv3-amend1" in pol["formulas"]["percent_basis"]
    assert "唯一的放寬" in pol["budget"]["drift_after_review"]
    # 不動的門檻
    assert pol["strategies"]["etf"]["S"] == S_ETF and pol["strategies"]["etf"]["D"] == D_ETF
    assert pol["alert"]["factor"] == 0.5 and pol["breaker"]["min_months"] == 6
