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
    assert reg["S4"]["signal_day"]["anchor_day_of_month_at_least"] == 10
    assert reg["S4"]["signal_day"]["trading_days_after_anchor"] == 1 and reg["S4"]["keep_rank_mult"] == 2
    rules = reg["S4"]["universe"]["blank_industry_rules"]
    assert rules["always_exclude_prefixes"] == ["91"] and rules["blank_industry_financial_prefixes"] == ["28"]
    assert "97%" in reg["freeze"]["rule"] and "一字不改" in reg["limits"]
    assert reg["revisions"][0]["replaces_commit"] == "179e276"
    assert reg["S4"]["revenue"]["publish_lag_days"] == 10
    assert reg["thresholds"]["E8"]["fractions"] == {"conservative": 0.20, "aggressive": 0.30}
    e7 = reg["thresholds"]["E7"]
    assert e7["only_when_main_top_k"] == 10 and e7["runs"] == 20 and e7["pct10_pf"] == 1.0
    assert "i mod 10" in e7["run_i"] and "start_offset" in e7["reported_only"]
    doc = (ROOT / "docs" / "r3_s4_registration.md").read_text(encoding="utf-8")
    assert "## 開發者的解讀" in doc and "## 登記修訂紀錄" in doc and "179e276" in doc


# ---------- 換股日 ----------

def test_signal_days_next_trading_day_after_first_on_or_after_10th():
    dates = ["2024-02-08", "2024-02-15", "2024-02-16", "2024-02-19",  # 2/10 週六＋春節：期限延到 2/15 → 換股 2/16
             "2024-03-08", "2024-03-11", "2024-03-12",  # 3/10 週日：期限延到 3/11 → 3/12
             "2024-04-09", "2024-04-10", "2024-04-11",  # 4/10 有開盤：4/11（跟原本「11 日以後第一個」一樣）
             "2024-10-09", "2024-10-11", "2024-10-14"]  # 10/10 國慶：期限延到 10/11 → 10/14
    assert r3_s4.signal_days(dates) == [2, 6, 9, 12]
    reg, _ = r3_s4.load_registration()
    assert r3_s4.signal_days_from_reg(dates, reg["S4"]) == [2, 6, 9, 12]
    assert [dates[i] for i in r3_s4.signal_days(dates)][:1] == ["2024-02-16"]
    assert r3_s4.signal_days(["2024-06-03", "2024-06-07"]) == []  # 當月資料沒到 10 日
    assert r3_s4.signal_days(["2024-06-07", "2024-06-11"]) == []  # 資料停在 10 日以後第一個交易日：還沒有換股日
    # 換股日的營收：1 月營收 2/11 可用，換股日 2/16 一定已知（換股日最早是 11 日）
    assert all(int(dates[i][8:10]) >= 11 for i in r3_s4.signal_days(dates))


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


def test_blank_industry_rule():
    reg, _ = r3_s4.load_registration()
    rules = reg["S4"]["universe"]["blank_industry_rules"]
    assert r3_s4.blank_rule_reason("2823", None, rules).startswith("產業別空白")  # 已下市的金控／壽險
    assert r3_s4.blank_rule_reason("2823", "  ", rules).startswith("產業別空白")
    assert r3_s4.blank_rule_reason("2823", "", rules)
    assert r3_s4.blank_rule_reason("2823", "金融保險業", rules) is None  # 有產業別：照原本的金融業規則處理
    assert r3_s4.blank_rule_reason("2801", "其他業", rules) is None  # 有產業別就不靠代號猜
    assert r3_s4.blank_rule_reason("9105", None, rules).startswith("代號 91xx")
    assert r3_s4.blank_rule_reason("9105", "其他業", rules).startswith("代號 91xx")  # 91xx 一律
    assert r3_s4.blank_rule_reason("2330", None, rules) is None and r3_s4.blank_rule_reason("1101", None, rules) is None
    assert r3_s4.blank_rule_reason("5880", None, rules) is None  # 不是 28xx 的下市金融股抓不到（已知偏差）


def test_shifted_rotation_uses_original_revenue_and_shifted_day():
    T = 30
    m = make_market(np.full((T, 2), 10.0), ids=("1101", "1102"))
    g3 = np.array([[0.5, 0.3], [0.2, 0.6]])
    g12 = np.zeros((2, 2))
    pool_full = np.ones((T, 2), bool)
    pool_full[8, 0] = False  # 第 1 個換股日（第 5 天）錯開 3 天後 1101 掉出標的池
    ma_full = np.ones((T, 2), bool)
    traded_full = np.ones((T, 2), bool)
    traded_full[22, 1] = False  # 第 2 個換股日（第 19 天）錯開 3 天後 1102 沒成交
    sig = [5, 19]
    rot = r3_s4.Rotation(m, {5: 0, 19: 1}, g3, g12, pool_full[sig], ma_full[sig], traded_full[sig])
    d = r3_s4.S4Data(rot, {}, pd.Series(dtype=float), 2, sig, pool_full, ma_full, traded_full)
    r0 = r3_s4.shifted_rotation(d, 0)
    assert r0.signals == {5: 0, 19: 1} and r0.pool.all()
    r3_ = r3_s4.shifted_rotation(d, 3)
    assert r3_.signals == {8: 0, 22: 1}
    assert r3_.g3 is rot.g3 and r3_.g12 is rot.g12  # 營收不因錯開而更新（只用原換股日已知的）
    assert r3_.pool[0].tolist() == [False, True] and r3_.traded[1].tolist() == [True, False]
    assert r3_s4.rebalance_plan(r3_, 0, 0.1, 1, [])[2] == [1]  # 1101 掉出標的池
    assert r3_s4.rebalance_plan(rot, 0, 0.1, 1, [])[2] == [0]
    r12 = r3_s4.shifted_rotation(d, 12)  # 第 2 個換股日錯開後超出資料：拿掉
    assert r12.signals == {17: 0}
    _, _, reb = r3_s4.run_rotation(r3_, 0.1, 1, costs=r3.CostModel(), exe=EXE, start=0, end=T - 1,
                                   capital=1_000_000)
    assert reb[0] == m.dates[9]  # 錯開 3 天的換股日隔天成交


def test_prepare_s4_includes_stocks_only_in_pool_on_shifted_day():
    """某檔只在錯開之後那天進前 N 名（11 年來沒有任何一個原換股日進過）：錯開版要選得到；不錯開的主結果不變。"""
    import copy
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    from synthetic import fake_revenue, fake_stocks, market_prices

    from twswing.analysis.panel import build_panel

    mp = market_prices()
    dates = sorted(mp.loc[mp["stock_id"] == "TAIEX", "date"].unique())
    T = len(dates)
    fs = fake_stocks(dates, n=12)
    ids = sorted(fs["stock_id"].unique())
    reg, _ = r3_s4.load_registration()
    reg = copy.deepcopy(reg)
    reg["S4"]["universe"]["top_n"] = 5  # 讓排名有作用（合成資料只有十幾檔）
    sig = [i for i in r3_s4.signal_days_from_reg(dates, reg["S4"]) if dates[i] >= reg["periods"]["in_sample"][0]]
    sh = min(3, T - 2 - sig[-1])
    assert sh >= 1 and sh in r3_s4.e7_shifts(reg)
    j = sig[-1] + sh  # 最後一個換股日錯開 sh 天：之後沒有原換股日，爆量只影響錯開那天
    # X：穩定上漲（均線條件符合）、平常成交值極小（排最後），只在第 j 天爆量
    close = 50 * np.exp(0.002 * np.arange(T))
    turnover = np.ones(T)
    turnover[j] = 1e15
    x = pd.DataFrame({"stock_id": "1600", "date": dates, "open": close, "high": close * 1.01, "low": close * 0.99,
                      "close": close, "volume": 1, "turnover": turnover})
    # X 的營收越長越快：g3 > g12 > 15%
    months = pd.date_range("2014-01-01", "2026-12-01", freq="MS")
    rev_x = pd.DataFrame([("1600", m.strftime("%Y-%m-%d"), (m - pd.DateOffset(months=1)).year,
                           (m - pd.DateOffset(months=1)).month, 1e9 * math.exp(1e-4 * t * t))
                          for t, m in enumerate(months)],
                         columns=["stock_id", "date", "revenue_year", "revenue_month", "revenue"])
    revenue = pd.concat([fake_revenue(ids), rev_x], ignore_index=True)

    def prepare(with_x):
        sids = ids + (["1600"] if with_x else [])
        stocks = pd.DataFrame({"stock_id": sids, "name": sids, "market": "twse", "industry": "半導體業",
                               "is_common": True})
        panel = build_panel(pd.concat([mp, fs] + ([x] if with_x else [])), stocks=stocks)
        return r3_s4.prepare_s4(panel, revenue, dict(zip(sids, stocks["industry"])), reg, log=lambda m: None)

    d, d0 = prepare(True), prepare(False)
    mkt = d.rot.mkt
    jx = mkt.ids.index("1600")  # 原本只收原換股日進過標的池的股票時，X 根本不在 ids 裡
    assert d.sig_pos == sig and not d.rot.pool[:, jx].any()  # 原換股日從沒進過標的池
    assert d.pool_full[j, jx] and d.stock_count == d0.stock_count  # 只在錯開之後那天進過；主結果的檔數不變
    assert d.stock_count_with_shifts == d.stock_count + 1
    s = len(sig) - 1
    assert jx in r3_s4.rebalance_plan(r3_s4.shifted_rotation(d, sh), s, 0.15, 100, [])[2]  # 錯開版選得到
    assert jx not in r3_s4.rebalance_plan(r3_s4.shifted_rotation(d, 0), s, 0.15, 100, [])[2]
    # 不錯開的主結果：跟沒有 X 的時候一模一樣（淨值、交易、換股日、標的池覆蓋率、等權基準）
    def pool_cov(c):  # 全市場那兩欄會多算 X（多了一檔股票），標的池的欄位要一樣
        return ({k: v for k, v in c.items() if not k.startswith("market") and k != "per_signal"},
                [{k: v for k, v in r.items() if not k.startswith("market")} for r in c["per_signal"]])
    assert pool_cov(d.coverage) == pool_cov(d0.coverage) and d.pool_ew.equals(d0.pool_ew)
    cm = r3_s4.cost_models(reg)["tw"]
    a = mkt.index_from(reg["periods"]["in_sample"][0])
    for y, k in ((0.10, 10), (0.15, 3)):
        c1, t1, r1 = r3_s4.run_rotation(d.rot, y, k, costs=cm, exe=reg["execution"], start=a, end=T - 1,
                                        capital=500_000)
        c0, t0, r0 = r3_s4.run_rotation(d0.rot, y, k, costs=cm, exe=reg["execution"], start=a, end=T - 1,
                                        capital=500_000)
        assert c1.equals(c0) and t1 == t0 and r1 == r0 and len(t1) > 0


def test_file_fingerprint(tmp_path):
    import hashlib
    p = tmp_path / "twswing.sqlite"
    p.write_bytes(b"x" * 3_000_000)
    fp = r3_s4.file_fingerprint(p)
    assert fp == {"path": str(p), "sha256": hashlib.sha256(b"x" * 3_000_000).hexdigest(), "size_bytes": 3_000_000}
    missing = r3_s4.file_fingerprint(tmp_path / "none.sqlite")
    assert missing["sha256"] is None and missing["size_bytes"] is None and missing["error"]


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
    # 下市股（產業別空白）：2809 當金融業、9105 當存託憑證排除；1599 產業別空白但不是 28xx，照常進標的池
    extra = fake_stocks(dates, n=3, seed=5)
    extra["stock_id"] = extra["stock_id"].map(dict(zip(sorted(extra["stock_id"].unique()), ["2809", "9105", "1599"])))
    blank_ids = ["1599", "2809", "9105"]
    stocks = pd.DataFrame({"stock_id": ids + blank_ids, "name": ids + ["甲", "乙", "丙"], "market": "twse",
                           "industry": ["金融保險業"] * 2 + ["半導體業"] * (len(ids) - 2) + [None, None, None],
                           "is_common": True})
    panel = build_panel(pd.concat([mp, fs, extra]), stocks=stocks)
    reg, sha = r3_s4.load_registration()
    base, _ = r3.load_registration()
    industry = dict(zip(stocks["stock_id"], stocks["industry"]))
    rev_all = fake_revenue(ids + blank_ids)
    res = r3_s4.run_all(panel, rev_all, industry, reg, sha, base, "測試", log=lambda m: None)
    s4 = res["strategies"]["S4"]
    assert res["registration"]["sha256"] == sha and res["coverage"]["sufficient"]
    assert len(s4["grid"]) == 4 and sum(r["main"] for r in s4["grid"]) == 1
    assert s4["stock_count"] == len(ids) - 2 + 1  # 金融業、2809、9105 不在標的池；1599 在
    excl = {x["stock_id"]: x for x in s4["universe_rule_excluded"]["stocks"]}
    assert set(excl) == {"2809", "9105"}
    assert excl["2809"]["reason"].startswith("產業別空白") and excl["9105"]["reason"].startswith("代號 91xx")
    assert excl["2809"]["pool_signal_days_without_rule"] > 0 and excl["2809"]["name"] == "乙"
    assert [x["stock_id"] for x in s4["blank_industry_in_pool"]["stocks"]] == ["1599"]
    assert s4["grid"][0]["in_sample"]["start"] >= "2015-12-01"
    assert s4["verdict"]["pass"] in (True, False)
    assert s4["path_test"]["runs"] in (0, 20)
    json.dumps(res, ensure_ascii=False, allow_nan=False)  # 能寫成 JSON
    # E7：主選是幾檔就讓 E7 對那個 K 跑（測試用），檢查換股日錯開版本和只報告的起始日錯開版本
    import copy
    k_main = s4["main"]["top_k"]
    reg7 = copy.deepcopy(reg)
    reg7["thresholds"]["E7"]["only_when_main_top_k"] = k_main
    s47 = r3_s4.run_all(panel, rev_all, industry, reg7, sha, base, log=lambda m: None)["strategies"]["S4"]
    pt, p0 = s47["path_test"], s47["path_test_start_offset_reported_only"]
    assert pt["runs"] == 20 and [r["signal_shift"] for r in pt["per_run"]] == [i % 10 for i in range(20)]
    assert [r["seed"] for r in pt["per_run"]] == list(range(20)) and "start_offset" not in pt["per_run"][0]
    assert "第 2 差＝10 種錯開裡最差的那種" in pt["note"] and s47["stock_count_with_e7_shifts"] >= s47["stock_count"]
    assert 1 <= pt["distinct_paths"]["in_sample"] <= 20 and set(pt["pct10_pf"]) == {"in_sample", "oos_new",
                                                                                    "oos_continuous"}
    assert p0["runs"] == 20 and [r["start_offset"] for r in p0["per_run"]] == list(range(20))
    assert "reasons" not in p0 and "would_fail_reasons" in p0  # 只報告、不判定
    assert all(not x.startswith("路徑測試") or x in pt["reasons"] for x in s47["verdict"]["reasons"])
    # 覆蓋不足（一半的股票沒有營收）：只能初步
    res2 = r3_s4.run_all(panel, fake_revenue(ids[:15]), industry, reg, sha, base, log=lambda m: None)
    assert not res2["coverage"]["sufficient"] and res2["strategies"]["S4"]["verdict"]["pass"] is None
    # 沒有營收：待定
    empty = pd.DataFrame(columns=["stock_id", "date", "revenue_year", "revenue_month", "revenue"])
    res3 = r3_s4.run_all(panel, empty, industry, reg, sha, base, log=lambda m: None)
    assert res3["summary"]["S4"].startswith("待定")


# ---------- 不覆寫、凍結 ----------

class _Ran(Exception):
    pass


def _guard(tmp_path, monkeypatch, old):
    reg = tmp_path / "reg.json"
    reg.write_bytes(r3_s4.REG_PATH.read_bytes())
    out = tmp_path / "r3_s4.json"
    _, sha = r3_s4.load_registration(reg)
    if old is not None:
        out.write_text(old(sha) if callable(old) and isinstance(old(sha), str)
                       else json.dumps(old(sha), ensure_ascii=False), encoding="utf-8")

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
                                 lambda sha: {"registration": {"sha256": sha, "first_result": {"sha256": sha}},
                                              "coverage": {"sufficient": False}}])
def test_main_reruns_missing_or_same_registration_preliminary(tmp_path, monkeypatch, old):
    args, _ = _guard(tmp_path, monkeypatch, old)
    with pytest.raises(_Ran):
        r3_s4.main(args)


@pytest.mark.parametrize("old", [
    lambda sha: {"registration": {"sha256": "別的登記"}, "coverage": {"sufficient": False}},  # 初步也一樣
    lambda sha: {"registration": {"sha256": "別的登記"}, "coverage": {"sufficient": True}},
    lambda sha: {"coverage": {"sufficient": False}},  # 沒記登記
    lambda sha: {"registration": {"sha256": sha, "first_result": {"sha256": "別的登記"}},
                 "coverage": {"sufficient": False}},  # 第一次結果是別的登記
    lambda sha: "{讀不懂",
    lambda sha: "[]",
])
def test_main_refuses_when_registration_changed_after_any_result(tmp_path, monkeypatch, capsys, old):
    args, out = _guard(tmp_path, monkeypatch, old)
    before = out.read_text(encoding="utf-8")
    for extra in ([], ["--force"]):  # --force 也不行
        with pytest.raises(SystemExit) as e:
            r3_s4.main(args + extra)
        assert e.value.code not in (0, None)
        assert "拒絕執行" in capsys.readouterr().out
    assert out.read_text(encoding="utf-8") == before


def test_main_records_first_preliminary_sha(tmp_path, monkeypatch):
    """初步 → 同一份登記重跑成正式：正式結果記下第一次初步結果的 sha256 而且相同；再跑就不覆寫。"""
    from types import SimpleNamespace

    reg = tmp_path / "reg.json"
    reg.write_bytes(r3_s4.REG_PATH.read_bytes())
    out = tmp_path / "r3_s4.json"
    _, sha = r3_s4.load_registration(reg)
    state = {"sufficient": False, "n": 0}

    def load_inputs(db):
        return SimpleNamespace(dates=["2026-12-01"], stocks=list), pd.DataFrame(), {}

    def run_all(panel, revenue, industry, reg_, sha_, *a, **k):
        state["n"] += 1
        status = "正式" if state["sufficient"] else "初步"
        return {"generated_at": f"t{state['n']}", "registration": {"sha256": sha_}, "data_file": k.get("data_file"),
                "coverage": {"sufficient": state["sufficient"]}, "summary": {"S4": status},
                "strategies": {"S4": {"verdict": {"reasons": []}}}}

    monkeypatch.setattr(r3_s4, "load_inputs", load_inputs)
    monkeypatch.setattr(r3_s4, "run_all", run_all)
    db = tmp_path / "twswing.sqlite"
    db.write_bytes(b"research db")
    args = ["--db", str(db), "--registration", str(reg), "--out", str(out)]
    r3_s4.main(args)
    import hashlib
    assert json.loads(out.read_text(encoding="utf-8"))["data_file"] == {
        "path": str(db), "sha256": hashlib.sha256(b"research db").hexdigest(), "size_bytes": 11}  # 研究資料庫是哪一份
    first = json.loads(out.read_text(encoding="utf-8"))["registration"]
    assert first["first_result"] == {"sha256": sha, "generated_at": "t1", "status": "初步", "sufficient": False}
    assert first["first_preliminary_sha256"] == sha and first["first_preliminary_sha256_matches"] is True
    r3_s4.main(args)  # 同一份登記的初步：可以重跑，第一次結果照舊
    assert json.loads(out.read_text(encoding="utf-8"))["registration"]["first_result"]["generated_at"] == "t1"
    state["sufficient"] = True
    r3_s4.main(args)  # 資料補齊 → 正式
    final = json.loads(out.read_text(encoding="utf-8"))["registration"]
    assert final["first_result"]["generated_at"] == "t1" and final["first_preliminary_sha256"] == sha
    assert final["first_preliminary_sha256_matches"] is True and final["first_result_sha256_matches"] is True
    before = out.read_text(encoding="utf-8")
    r3_s4.main(args)  # 正式：不覆寫
    assert out.read_text(encoding="utf-8") == before and state["n"] == 3


def test_attach_first_result():
    res = {"generated_at": "t", "registration": {"sha256": "a"}, "coverage": {"sufficient": True},
           "summary": {"S4": "通過"}}
    out = r3_s4.attach_first_result(json.loads(json.dumps(res)), None, "a")["registration"]
    assert out["first_result"]["sha256"] == "a" and out["first_preliminary_sha256"] is None
    assert out["first_preliminary_sha256_matches"] is None
    with pytest.raises(ValueError):  # 正式結果的第一次結果是別的登記
        r3_s4.attach_first_result(json.loads(json.dumps(res)), {"sha256": "b", "sufficient": False}, "a")


def test_r3_results_untouched():
    _, sha = r3.load_registration()
    assert r3.frozen_result(r3.RESULTS_PATH, sha)  # S4 不動 results/r3.json
