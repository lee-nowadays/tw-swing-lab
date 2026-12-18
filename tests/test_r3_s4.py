"""第三輪 S4 營收加速每月換股（research/r3_s4.py）：營收可用日、g3／g12、換股日、出場、同分打亂、覆蓋率、不覆寫。"""

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from twswing.research import r3, r3_s4

EXE = {"buy_limit_mult": 1.04, "max_adv_fraction": 0.01}
ROOT = Path(__file__).resolve().parents[1]


# ---------- 登記檔 ----------

def test_registration_matches_base_and_limits():
    reg, sha = r3_s4.load_registration()
    assert len(sha) == 64
    base, base_sha = r3.load_registration()
    assert reg["base_registration"]["sha256"] == base_sha  # 原登記檔沒動
    assert reg["S4"]["grid"] == base["S4"]["grid"]  # 格點跟原登記一樣
    g = reg["S4"]["grid"]
    assert len(g) <= 2 and math.prod(len(v) for v in g.values()) == 4
    assert reg["costs"]["commission_discount"] == 1.0 and reg["costs"]["odd_lot_extra_slippage"] == 0.002
    assert reg["S4"]["signal_day_of_month_at_least"] == 11 and reg["S4"]["keep_rank_mult"] == 2
    assert reg["S4"]["revenue"]["publish_lag_days"] == 10
    assert reg["thresholds"]["E8"]["fractions"] == {"conservative": 0.20, "aggressive": 0.30}
    assert reg["thresholds"]["E7"]["only_when_main_top_k"] == 10
    assert "## 開發者的解讀" in (ROOT / "docs" / "r3_s4_registration.md").read_text(encoding="utf-8")


# ---------- 換股日 ----------

def test_signal_days_first_trading_day_on_or_after_11th():
    dates = ["2024-02-08", "2024-02-15", "2024-02-16",  # 2/11 是週日、2/12～14 春節：2/15
             "2024-03-08", "2024-03-11", "2024-03-12",  # 剛好 11 日
             "2024-05-10", "2024-05-13", "2024-05-14"]  # 5/11 是週六：5/13
    assert r3_s4.signal_days(dates) == [1, 4, 7]
    assert r3_s4.signal_days(["2024-06-03", "2024-06-10"]) == []  # 當月資料沒到 11 日就沒有換股日


# ---------- 月營收 ----------

def rev_rows(sid, values: dict, pub_day: int = 1, pub_month_offset: int = 1):
    """values：{(年, 月): 營收}，預設在下個月 1 日公布（跟 FinMind 一樣記成公布月份的 1 日）。"""
    rows = []
    for (y, m), v in values.items():
        k = y * 12 + m - 1 + pub_month_offset
        rows.append((sid, f"{k // 12}-{k % 12 + 1:02d}-{pub_day:02d}", y, m, float(v)))
    return pd.DataFrame(rows, columns=["stock_id", "date", "revenue_year", "revenue_month", "revenue"])


def months_back(y, m, n):
    """(y, m) 往前 n 個月（含）的 [(年, 月)...]，由舊到新。"""
    k = y * 12 + m - 1
    return [((k - i) // 12, (k - i) % 12 + 1) for i in range(n - 1, -1, -1)]


def test_known_on_is_publish_month_plus_10_days_with_guard():
    s = r3_s4.known_on(pd.Series(["2024-02-01", "2024-01-01", "2024-01-01"]), pd.Series([2024, 2023, 2024]),
                       pd.Series([1, 12, 1]))
    assert [str(x)[:10] for x in s] == ["2024-02-11", "2024-01-11", "2024-02-11"]  # 最後一筆公布月份填錯：防呆


def test_revenue_not_used_before_known():
    vals = {ym: 100.0 for ym in months_back(2024, 1, 24)}
    t = r3_s4.revenue_table(rev_rows("2330", vals), ["2330"])
    before = r3_s4.growth_at(t, "2024-02-08")  # 1 月營收 2/11 才可用
    assert not before["has_latest"][0] and np.isnan(before["g3"][0]) and np.isnan(before["g12"][0])
    after = r3_s4.growth_at(t, "2024-02-15")
    assert after["has_latest"][0] and after["g3"][0] == pytest.approx(0.0)
    assert r3_s4.growth_at(t, "2024-02-11")["has_latest"][0]  # 剛好第 11 天：可用
    # 公布晚了（2/20 才記錄）：2/15 還不能用，也不拿 12 月頂替
    late = rev_rows("2330", vals)
    late.loc[late["revenue_month"].eq(1) & late["revenue_year"].eq(2024), "date"] = "2024-02-20"
    t2 = r3_s4.revenue_table(late, ["2330"])
    g = r3_s4.growth_at(t2, "2024-02-15")
    assert not g["has_latest"][0] and np.isnan(g["g3"][0])
    # 3 月的換股日只看 2 月營收：沒有 2 月那筆就算沒有資料（不往前找）
    assert not r3_s4.growth_at(t, "2024-03-12")["has_latest"][0]


def test_g3_g12_sum_ratio_by_calendar_month():
    vals = {ym: 100.0 for ym in months_back(2023, 1, 12)}  # 2022-02～2023-01：每月 100
    vals.update({ym: 110.0 for ym in months_back(2023, 10, 9)})  # 2023-02～2023-10：110
    vals.update({(2023, 11): 140.0, (2023, 12): 150.0, (2024, 1): 160.0})
    t = r3_s4.revenue_table(rev_rows("2330", vals), ["2330"])
    g = r3_s4.growth_at(t, "2024-02-15")
    assert g["g3"][0] == pytest.approx(450 / 300 - 1)  # 合計相除
    assert g["g12"][0] == pytest.approx((9 * 110 + 450) / 1200 - 1)
    # 少了 2022-06（g12 的去年那段）：g12 算不出來，g3 用不到那個月照算
    holed = {k: v for k, v in vals.items() if k != (2022, 6)}
    g = r3_s4.growth_at(r3_s4.revenue_table(rev_rows("2330", holed), ["2330"]), "2024-02-15")
    assert np.isnan(g["g12"][0]) and g["g3"][0] == pytest.approx(0.5)
    # 去年同期合計 ≤ 0：算不出來
    zero = dict(vals)
    zero.update({(2022, 11): 0.0, (2022, 12): 0.0, (2023, 1): 0.0})
    assert np.isnan(r3_s4.growth_at(r3_s4.revenue_table(rev_rows("2330", zero), ["2330"]), "2024-02-15")["g3"][0])


def test_duplicate_month_uses_latest_published_row():
    vals = {ym: 100.0 for ym in months_back(2024, 1, 24)}
    df = pd.concat([rev_rows("2330", vals),
                    pd.DataFrame([("2330", "2024-03-01", 2024, 1, 999.0)], columns=["stock_id", "date", "revenue_year",
                                                                                  "revenue_month", "revenue"])])
    t = r3_s4.revenue_table(df, ["2330"])
    assert not r3_s4.growth_at(t, "2024-02-15")["has_latest"][0]  # 更正版 3/11 才可用：保守，不偷看
    row = r3_s4.month_key(2024, 1) - t.m0
    assert t.rev[row, 0] == 999.0 and str(t.known[row, 0]) == "2024-03-11"


# ---------- 選股 ----------

def make_rotation(g3, g12=None, ma_ok=None, traded=None, pool=None, mkt=None, signals=None):
    g3 = np.atleast_2d(np.asarray(g3, float))
    S, N = g3.shape
    full = np.ones((S, N), bool)
    return r3_s4.Rotation(mkt, signals or {}, g3, np.zeros((S, N)) if g12 is None else np.atleast_2d(g12),
                          full if pool is None else np.atleast_2d(pool), full if ma_ok is None else np.atleast_2d(ma_ok),
                          full if traded is None else np.atleast_2d(traded))


def test_ranked_needs_all_conditions_and_orders_by_g3_then_id():
    g3 = [0.30, 0.50, 0.30, 0.12, 0.40, 0.60]
    g12 = [0.10, 0.60, 0.10, 0.05, 0.10, 0.10]  # 第 1 檔沒加速
    ma = [True, True, True, True, True, False]  # 第 5 檔均線不符
    rot = make_rotation(g3, g12, ma)
    assert rot.ranked(0, 0.10).tolist() == [4, 0, 2, 3]  # 0.40、0.30（代號小的先）、0.30、0.12
    assert rot.ranked(0, 0.15).tolist() == [4, 0, 2]  # g3 > 15%（嚴格大於）
    rot2 = make_rotation([0.15, 0.2], [0.0, 0.0])
    assert rot2.ranked(0, 0.15).tolist() == [1]


def test_pick_new_shuffles_only_ties_at_kth():
    g3 = np.array([0.5, 0.4, 0.3, 0.3, 0.3, 0.2])
    cand = [0, 1, 2, 3, 4, 5]
    assert r3_s4.pick_new(cand, 3, g3) == [0, 1, 2]  # 不打亂：同分照代號
    picks = {tuple(r3_s4.pick_new(cand, 3, g3, np.random.default_rng(s))) for s in range(30)}
    assert all(p[:2] == (0, 1) and len(p) == 3 and p[2] in (2, 3, 4) for p in picks)  # 排名在前的不動
    assert len(picks) > 1  # 不同種子抽到不同的同分候選
    a = r3_s4.pick_new(cand, 3, g3, np.random.default_rng(7))
    assert a == r3_s4.pick_new(cand, 3, g3, np.random.default_rng(7))  # 同種子可重現
    # 第 K 名沒有卡住的同分（第 2、3 名不同分）：每個種子都一樣
    assert {tuple(r3_s4.pick_new(cand, 2, g3, np.random.default_rng(s))) for s in range(30)} == {(0, 1)}
    # 同分整組都進得去：也不打亂
    assert {tuple(r3_s4.pick_new(cand, 5, g3, np.random.default_rng(s))) for s in range(30)} == {(0, 1, 2, 3, 4)}
    assert r3_s4.pick_new(cand, 0, g3) == [] and r3_s4.pick_new([1, 2], 5, g3) == [1, 2]


def test_rebalance_plan_keeps_top_2k_only():
    g3 = [0.9, 0.8, 0.7, 0.6, 0.5, 0.4]
    rot = make_rotation(g3)
    keep, sell, buy = r3_s4.rebalance_plan(rot, 0, 0.1, 2, held=[3, 4])  # K=2：前 4 名才留
    assert keep == [3] and sell == [4] and buy == [0]
    # 均線不符：就算 g3 最高也賣
    rot = make_rotation(g3, ma_ok=[False, True, True, True, True, True])
    keep, sell, buy = r3_s4.rebalance_plan(rot, 0, 0.1, 2, held=[0])
    assert keep == [] and sell == [0] and buy == [1, 2]
    # 掉出標的池也賣；新買跳過訊號日沒成交的
    rot = make_rotation(g3, pool=[True, False, True, True, True, True], traded=[False, True, True, True, True, True])
    keep, sell, buy = r3_s4.rebalance_plan(rot, 0, 0.1, 2, held=[1])
    assert sell == [1] and buy == [2, 3]


# ---------- 換股模擬 ----------

def make_market(close, open_=None, high=None, low=None, ids=("1101",), start="2024-01-01"):
    close = np.asarray(close, float).reshape(len(close), -1)
    op = close if open_ is None else np.asarray(open_, float).reshape(close.shape)
    hi = np.maximum(op, close) if high is None else np.asarray(high, float).reshape(close.shape)
    lo = np.minimum(op, close) if low is None else np.asarray(low, float).reshape(close.shape)
    dates = [str(d.date()) for d in pd.bdate_range(start, periods=len(close))]
    return r3.Market(dates, list(ids), op, hi, lo, close, np.ones_like(close), None, "tw")


def two_month_setup(c_b=None, open_b=None, high_b=None, low_b=None):
    T = 50
    close = np.full((T, 3), 50.0)
    close[:, 1] = 20.0 if c_b is None else c_b
    close[:, 2] = 30.0
    op, hi, lo = close.copy(), close.copy(), close.copy()
    for arr, b in ((op, open_b), (hi, high_b), (lo, low_b)):
        if b is not None:
            arr[:, 1] = b
    hi, lo = np.maximum(hi, np.maximum(op, close)), np.minimum(lo, np.minimum(op, close))
    m = make_market(close, op, hi, lo, ids=("1101", "1102", "1103"))
    # 兩個換股日：第 5 天、第 27 天。第一次 1102 最好，第二次 1102 不再加速（g3 < g12）
    g3 = np.array([[0.2, 0.5, 0.3], [0.2, 0.5, 0.3]])
    g12 = np.array([[0.0, 0.1, 0.0], [0.0, 0.9, 0.0]])
    return m, r3_s4.Rotation(m, {5: 0, 27: 1}, g3, g12, np.ones((2, 3), bool), np.ones((2, 3), bool),
                             np.ones((2, 3), bool))


def test_rotation_buys_next_open_and_holds_through_month():
    c_b = np.full(50, 20.0)
    c_b[10:20] = 12.0  # 月中跌 40%：月中不出場
    m, rot = two_month_setup(c_b)
    _, trades, reb = r3_s4.run_rotation(rot, 0.1, 1, costs=r3.CostModel(), exe=EXE, start=0, end=49, capital=1_000_000)
    assert reb == [m.dates[6], m.dates[28]]  # 換股日隔天各一次
    assert trades[0]["sid"] == "1102" and trades[0]["entry"] == m.dates[6]
    assert trades[0]["exit"] == m.dates[28]  # 第二次換股日不符合條件 → 隔天開盤賣
    assert trades[0]["ret"] < 0 and len(trades) == 1  # 第二次換股買進 1103（名單第 1），到最後還沒賣


def test_rotation_keeps_within_2k_and_sells_outside():
    m, rot = two_month_setup()
    rot.g12[1, 1] = 0.1  # 第二次 1102 照樣符合，但排第 2：K=1 時 2K=2 → 留下
    rot.g3[1] = [0.4, 0.5, 0.7]  # 1103、1102、1101
    rot._cache.clear()
    _, trades, reb = r3_s4.run_rotation(rot, 0.1, 1, costs=r3.CostModel(), exe=EXE, start=0, end=49, capital=1_000_000)
    assert trades == [] and reb == [m.dates[6]]  # 留下、沒空位、第二次沒有成交不算換股
    rot.g3[1, 0] = 0.55  # 1103、1101、1102：1102 排第 3 → 掉出前 2 名，賣
    rot._cache.clear()
    _, trades, reb = r3_s4.run_rotation(rot, 0.1, 1, costs=r3.CostModel(), exe=EXE, start=0, end=49, capital=1_000_000)
    assert trades[0]["sid"] == "1102" and trades[0]["exit"] == m.dates[28]


def test_rotation_locked_limit_down_delays_sale_and_gap_up_skips_buy():
    c_b = np.full(50, 20.0)
    c_b[28:30] = [18.0, 16.2]  # 第 28、29 天一整天鎖跌停
    c_b[30:] = 15.0
    m, rot = two_month_setup(c_b, open_b=c_b, high_b=c_b, low_b=c_b)
    _, trades, _ = r3_s4.run_rotation(rot, 0.1, 1, costs=r3.CostModel(), exe=EXE, start=0, end=49, capital=1_000_000)
    assert trades[0]["exit"] == m.dates[30]
    # 換股日隔天開盤跳空 10%、盤中也沒回到限價：不買，那一格當月放現金
    op = np.full(50, 20.0)
    op[6] = 22.0
    lo = np.full(50, 20.0)
    lo[6] = 21.5
    m, rot = two_month_setup(open_b=op, low_b=lo)
    curve, trades, reb = r3_s4.run_rotation(rot, 0.1, 1, costs=r3.CostModel(), exe=EXE, start=0, end=26,
                                            capital=1_000_000)
    assert trades == [] and reb == [] and curve.iloc[-1] == 1_000_000


def test_rotation_path_shuffle_changes_only_tied_kth():
    T = 40
    close = np.full((T, 4), 50.0)
    m = make_market(close, ids=("1101", "1102", "1103", "1104"))
    g3 = np.array([[0.9, 0.3, 0.3, 0.3]])
    rot = r3_s4.Rotation(m, {5: 0}, g3, np.zeros((1, 4)), np.ones((1, 4), bool), np.ones((1, 4), bool),
                         np.ones((1, 4), bool))
    second = set()
    for s in range(20):
        _, trades, _ = r3_s4.run_rotation(rot, 0.1, 2, costs=r3.CostModel(), exe=EXE, start=0, end=T - 1,
                                          capital=1_000_000, rng=np.random.default_rng(s))
        _, _, buy = r3_s4.rebalance_plan(rot, 0, 0.1, 2, [], rng=np.random.default_rng(s))
        assert buy[0] == 0  # 第 1 名永遠買，只有卡在第 2 名（K）的三檔同分輪流
        second.add(buy[1])
    assert second == {1, 2, 3}
    assert r3_s4.rebalance_plan(rot, 0, 0.1, 2, [])[2] == [0, 1]  # 不打亂：同分照代號


# ---------- 成績、門檻 ----------

def _stat(cagr=0.2, sharpe=1.2, pf=1.5, reb=70, mdd=-0.2):
    return {"cagr": cagr, "sharpe": sharpe, "profit_factor": pf, "rebalances": reb, "trades": 100, "max_drawdown": mdd,
            "total_return": 1.0}


BENCH = {"in_sample": _stat(0.12, 0.9), "halves": {"first": _stat(0.08), "second": _stat(0.2)},
         "oos_new": _stat(0.2, 1.0), "oos_continuous": _stat(0.2, 1.0)}


def _row(**kw):
    return {"in_sample": _stat(**kw), "halves": {"first": _stat(0.1), "second": _stat(0.25)},
            "stress": _stat(pf=1.1), "oos_new": _stat(0.15, 0.6), "oos_continuous": _stat(0.15, 0.6)}


def test_judges():
    reg, _ = r3_s4.load_registration()
    th = reg["thresholds"]
    r = _row()
    assert r3_s4.judge_e3a(r, BENCH, th["E3a"]) == [] and r3_s4.judge_e4(r, th["E4"]) == []
    assert r3_s4.judge_e6(r, BENCH, th["E6"]) == []
    bad = _row(cagr=0.12, pf=1.1, reb=59, sharpe=0.8)
    out = r3_s4.judge_e3a(bad, BENCH, th["E3a"])
    assert len(out) == 4 and any("沒贏" in x for x in out) and any("換股 59 次" in x for x in out)
    bad["halves"]["first"]["cagr"] = 0.08  # 跟 0050 一樣不算贏
    assert any("前半" in x for x in r3_s4.judge_e3a(bad, BENCH, th["E3a"]))
    r = _row()
    r["stress"]["profit_factor"] = 1.0
    r["oos_new"]["profit_factor"] = 1.05
    r["oos_continuous"]["cagr"] = 0.09
    assert r3_s4.judge_e4(r, th["E4"]) and len(r3_s4.judge_e6(r, BENCH, th["E6"])) == 2


def test_select_main_by_rebalances_then_sharpe():
    rows = [{"in_sample": {"sharpe": 2.0, "rebalances": 50}}, {"in_sample": {"sharpe": 1.0, "rebalances": 70}},
            {"in_sample": {"sharpe": 1.0, "rebalances": 80}}]
    assert r3_s4.select_main(rows, 60) == 1  # 同分取格點順序在前
    for r in rows:
        r["in_sample"]["rebalances"] = 10
    assert r3_s4.select_main(rows, 60) == 0


def test_coverage_definition():
    cfg = {"median_at_least": 0.97, "min_at_least": 0.90}

    def rows(ratios):
        return [{"date": f"2020-{i + 1:02d}-11", "pool": 200, "pool_latest": int(round(200 * x)),
                 "pool_computable": 150, "market": 900, "market_latest": 880} for i, x in enumerate(ratios)]
    assert r3_s4.coverage_summary(rows([0.98, 0.99, 0.92]), cfg)["sufficient"]
    low = r3_s4.coverage_summary(rows([0.98, 0.99, 0.85]), cfg)
    assert not low["sufficient"] and low["pool_min_date"] == "2020-03-11"
    assert not r3_s4.coverage_summary(rows([0.96, 0.96, 0.99]), cfg)["sufficient"]  # 中位數不到 97%
    assert not r3_s4.coverage_summary([], cfg)["sufficient"]


def test_preliminary_verdict_cannot_pass():
    reg, _ = r3_s4.load_registration()
    v = r3_s4.verdict([], [], reg, coverage_ok=False)
    assert v["pass"] is None and v["status"].startswith("初步")
    assert r3_s4.verdict([], [], reg, coverage_ok=True)["pass"] is True
    assert r3_s4.verdict(["x"], [], reg, coverage_ok=True)["status"] == "不通過 → 移除"


def test_pool_equal_weight_monthly_buy_and_hold():
    c = np.array([[10, 10], [10, 10], [11, 10], [12, 10], [12, 10], [12, 12.0]])
    pool = np.array([[True, True], [True, False]])
    s = r3_s4.pool_equal_weight(c, pool, {1: 0, 4: 1}, [f"d{i}" for i in range(6)])
    assert s.index[0] == "d1" and s.iloc[0] == 1.0
    assert s.loc["d3"] == pytest.approx(0.5 * 1.2 + 0.5)  # 兩檔各半，中間不再平衡
    assert s.loc["d5"] == pytest.approx(s.loc["d4"])  # 第二次只剩第 1 檔，第 2 檔漲了不算


# ---------- 端到端（合成資料） ----------

def test_run_all_synthetic_end_to_end(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    from synthetic import fake_revenue, fake_stocks, market_prices

    from twswing.analysis.panel import build_panel

    mp = market_prices()
    dates = sorted(mp.loc[mp["stock_id"] == "TAIEX", "date"].unique())
    fs = fake_stocks(dates, n=30)
    ids = sorted(fs["stock_id"].unique())
    stocks = pd.DataFrame({"stock_id": ids, "name": ids, "market": "twse",
                           "industry": ["金融保險業"] * 2 + ["半導體業"] * (len(ids) - 2), "is_common": True})
    panel = build_panel(pd.concat([mp, fs]), stocks=stocks)
    reg, sha = r3_s4.load_registration()
    base, _ = r3.load_registration()
    industry = dict(zip(stocks["stock_id"], stocks["industry"]))
    res = r3_s4.run_all(panel, fake_revenue(ids), industry, reg, sha, base, "測試", log=lambda m: None)
    s4 = res["strategies"]["S4"]
    assert res["registration"]["sha256"] == sha and res["coverage"]["sufficient"]
    assert len(s4["grid"]) == 4 and sum(r["main"] for r in s4["grid"]) == 1
    assert s4["stock_count"] == len(ids) - 2  # 金融業不在標的池
    assert s4["grid"][0]["in_sample"]["start"] >= "2015-12-01"
    assert s4["verdict"]["pass"] in (True, False)
    assert s4["path_test"]["runs"] in (0, 20)
    json.dumps(res, ensure_ascii=False, allow_nan=False)  # 能寫成 JSON
    # 覆蓋不足（一半的股票沒有營收）：只能初步
    res2 = r3_s4.run_all(panel, fake_revenue(ids[:15]), industry, reg, sha, base, log=lambda m: None)
    assert not res2["coverage"]["sufficient"] and res2["strategies"]["S4"]["verdict"]["pass"] is None
    # 沒有營收：待定
    empty = pd.DataFrame(columns=["stock_id", "date", "revenue_year", "revenue_month", "revenue"])
    res3 = r3_s4.run_all(panel, empty, industry, reg, sha, base, log=lambda m: None)
    assert res3["summary"]["S4"].startswith("待定")


# ---------- 不覆寫 ----------

class _Ran(Exception):
    pass


def _guard(tmp_path, monkeypatch, old):
    reg = tmp_path / "reg.json"
    reg.write_bytes(r3_s4.REG_PATH.read_bytes())
    out = tmp_path / "r3_s4.json"
    _, sha = r3_s4.load_registration(reg)
    if old is not None:
        out.write_text(json.dumps(old(sha), ensure_ascii=False), encoding="utf-8")

    def load_inputs(db):
        raise _Ran

    monkeypatch.setattr(r3_s4, "load_inputs", load_inputs)
    return ["--db", str(tmp_path / "none.sqlite"), "--registration", str(reg), "--out", str(out)], out


def test_main_refuses_to_overwrite_final_result(tmp_path, monkeypatch, capsys):
    args, out = _guard(tmp_path, monkeypatch, lambda sha: {"registration": {"sha256": sha},
                                                           "coverage": {"sufficient": True}})
    before = out.read_text(encoding="utf-8")
    r3_s4.main(args)
    assert out.read_text(encoding="utf-8") == before and "--force" in capsys.readouterr().out
    with pytest.raises(_Ran):
        r3_s4.main(args + ["--force"])


@pytest.mark.parametrize("old", [None,
                                 lambda sha: {"registration": {"sha256": sha}, "coverage": {"sufficient": False}},
                                 lambda sha: {"registration": {"sha256": "別的登記"}, "coverage": {"sufficient": True}}])
def test_main_reruns_preliminary_or_other_registration(tmp_path, monkeypatch, old):
    args, _ = _guard(tmp_path, monkeypatch, old)
    with pytest.raises(_Ran):
        r3_s4.main(args)


def test_r3_results_untouched():
    _, sha = r3.load_registration()
    assert r3.frozen_result(r3.RESULTS_PATH, sha)  # S4 不動 results/r3.json
