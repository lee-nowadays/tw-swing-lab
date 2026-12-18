"""第三輪新策略（research/r3.py）：指標、限價成交、S1 檔位、S3 選股、出場、門檻判定。"""

import math

import numpy as np
import pandas as pd
import pytest

from twswing.research import r3

EXE = {"tw_buy_limit_mult": 1.04, "us_buy_limit_mult": 1.01, "us_sell_limit_mult": 0.97,
       "max_adv_fraction": 0.01, "adv_days": 20}


# ---------- 登記檔 ----------

def test_registration_grids_within_limits():
    reg, sha = r3.load_registration()
    assert len(sha) == 64
    for key in ("S2", "S3"):
        g = reg[key]["grid"]
        assert len(g) <= 2 and math.prod(len(v) for v in g.values()) <= 6
    assert reg["S1"]["target_vol_main"] == 0.30
    assert reg["S3"]["price_stop"] is None and reg["S3"]["max_hold_days"] == 7
    assert reg["costs"]["tw"]["commission_discount"] == 1.0


# ---------- RSI(2) ----------

def test_rsi_wilder_by_hand():
    s = pd.Series([10, 11, 10.5, 10, 11], dtype=float)
    rsi = r3.rsi_wilder(s, 2)
    assert rsi.iloc[:2].isna().all()
    # 起點：前兩個漲跌 +1、−0.5 → avg_gain 0.5、avg_loss 0.25
    assert rsi.iloc[2] == pytest.approx(100 - 100 / (1 + 0.5 / 0.25))
    # 再跌 0.5：gain (0.5×1+0)/2 = 0.25、loss (0.25+0.5)/2 = 0.375
    assert rsi.iloc[3] == pytest.approx(100 - 100 / (1 + 0.25 / 0.375))
    # 再漲 1：gain 0.625、loss 0.1875
    assert rsi.iloc[4] == pytest.approx(100 - 100 / (1 + 0.625 / 0.1875))


def test_rsi_edge_cases_and_frame():
    up = pd.Series(np.arange(1, 8, dtype=float))
    flat = pd.Series(np.full(7, 5.0))
    assert r3.rsi_wilder(up, 2).iloc[-1] == 100
    assert r3.rsi_wilder(flat, 2).iloc[-1] == 50
    df = pd.DataFrame({"a": [10, 11, 10.5, 10, 11], "b": [10, 11, np.nan, 10.5, 10]}, dtype=float)
    out = r3.rsi_wilder(df, 2)
    assert out["a"].tolist()[2:] == pytest.approx(r3.rsi_wilder(df["a"], 2).tolist()[2:])
    assert np.isnan(out.loc[2, "b"])  # 停牌那天沒有值
    # 停牌用前一天收盤補：b 的漲跌是 +1、0、−0.5、−0.5
    assert out.loc[3, "b"] == pytest.approx(100 - 100 / (1 + (0.5 * 1 + 0) / 2 / ((0.0 * 1 + 0.5) / 2)))


# ---------- 限價成交、成本 ----------

def test_limit_buy_fill():
    assert r3.limit_buy_fill(100, 98, 104) == 100  # 開盤 ≤ 限價：開盤價
    assert r3.limit_buy_fill(106, 103, 104) == 104  # 開高但盤中碰到：限價
    assert r3.limit_buy_fill(106, 105, 104) is None  # 沒碰到：不成交
    assert r3.limit_buy_fill(float("nan"), 1, 104) is None


def test_limit_sell_fill():
    assert r3.limit_sell_fill(100, 101, 97) == 100
    assert r3.limit_sell_fill(95, 98, 97) == 97
    assert r3.limit_sell_fill(95, 96, 97) is None


def test_cost_model_tw_and_us():
    c = r3.CostModel()
    # 1,000 股 × 10 元：滑價 0.1% → 10,010；手續費 14.26 < 20 → 20；整張沒有零股加碼
    assert c.buy_cost("2330", 1000, 10) == pytest.approx(10010 + 20)
    # 1,500 股：500 股零股每邊多 0.2%
    assert c.buy_cost("2330", 1500, 10) == pytest.approx(15015 + 21.3964 + 500 * 10 * 0.002, rel=1e-4)
    v = 100_000 * (1 - 0.001)
    assert c.sell_proceeds("2330", 10_000, 10) == pytest.approx(v - v * 0.001425 - v * 0.003)
    assert c.sell_proceeds("0050", 10_000, 10) == pytest.approx(v - v * 0.001425 - v * 0.001)
    n = c.max_shares("2330", 50_000, 10)
    assert c.buy_cost("2330", n, 10) <= 50_000 < c.buy_cost("2330", n + 1, 10)
    us = r3.CostModel("us", us_per_side=0.002)
    assert us.buy_cost("SPY", 10, 100) == pytest.approx(1002)
    assert us.sell_proceeds("SPY", 10, 100) == pytest.approx(998)


# ---------- 小市場 ----------

def make_market(close, open_=None, high=None, low=None, ids=("2330",), kind="tw", start="2020-01-01"):
    close = np.asarray(close, float).reshape(len(close), -1)
    op = close if open_ is None else np.asarray(open_, float).reshape(close.shape)
    hi = np.maximum(op, close) if high is None else np.asarray(high, float).reshape(close.shape)
    lo = np.minimum(op, close) if low is None else np.asarray(low, float).reshape(close.shape)
    dates = [str(d.date()) for d in pd.bdate_range(start, periods=len(close))]
    return r3.Market(dates, list(ids), op, hi, lo, close, np.ones_like(close), None, kind)


# ---------- S1 ----------

def test_floor_tier():
    assert r3.floor_tier(0.6) == 0.5
    assert r3.floor_tier(0.75) == 0.75
    assert r3.floor_tier(1.3) == 1.0
    assert r3.floor_tier(0.2499) == 0.0
    assert r3.floor_tier(float("nan")) == 0.0


def test_min_step_rule():
    seq = [0.5, 0.75, 1.0, 0.75, 0.0, 0.25]
    assert r3.apply_min_step(seq, 1) == seq  # 一檔就換（檔位是離散的）
    assert r3.apply_min_step(seq, 2) == [0.5, 0.5, 1.0, 1.0, 0.0, 0.0]  # 差兩檔才換；回到 0 一定換


def test_s1_tiers_off_below_ma_and_volatility():
    reg, _ = r3.load_registration()
    cfg = reg["S1"]
    n = 300
    rng = np.random.default_rng(0)
    calm = 100 * np.exp(np.cumsum(0.001 + rng.normal(0, 0.005, n)))  # 年化波動約 8%：w 遠大於 1 → 100%
    t = r3.s1_tiers(pd.Series(calm), 0.30, cfg)
    assert (t.iloc[:199] == 0).all()  # 200 日線不足（第 200 天才有）
    assert t.iloc[-1] == 1.0
    wild = 100 * np.exp(np.cumsum(0.002 + rng.normal(0, 0.03, n)))  # 年化約 48%：30/(2×48) ≈ 0.31 → 25%
    t2 = r3.s1_tiers(pd.Series(wild), 0.30, cfg)
    assert set(t2.unique()) <= {0.0, 0.25, 0.5}
    down = pd.Series(np.linspace(200, 100, n))
    assert (r3.s1_tiers(down, 0.30, cfg) == 0).all()


def test_run_weights_trades_only_when_tier_changes():
    m = make_market(np.column_stack([np.full(12, 10.0), np.full(12, 50.0)]), ids=("00631L", "0050"))
    keys = [0.5] * 4 + [0.75] * 4 + [0.75] * 4
    curve, info = r3.run_weights(m, keys, lambda t: {"00631L": t, "0050": 1 - t}, costs=r3.CostModel(), exe=EXE,
                                 start=0, end=11, capital=1_000_000)
    assert info["rebalances"] == 2  # 第一次建倉、0.5 → 0.75 各一次
    assert curve.iloc[-1] < 1_000_000  # 只付了成本


def test_run_weights_retries_unfilled_buy():
    close = np.full(6, 10.0)
    op = np.array([10, 10, 11, 10, 10, 10.0])  # 第 2 天開盤跳空 10%，低點也在限價之上 → 沒買到
    lo = np.array([10, 10, 10.9, 10, 10, 10.0])
    m = make_market(close, op, low=lo, ids=("00631L",))
    curve, info = r3.run_weights(m, [1.0] * 6, lambda t: {"00631L": t}, costs=r3.CostModel(), exe=EXE,
                                 start=1, end=5, capital=100_000)
    assert info["rebalances"] == 1  # 第 2 天沒成交，第 3 天補買
    assert curve.iloc[1] == pytest.approx(100_000)  # 第 2 天還是現金


# ---------- S3 選股 ----------

def test_pick_order_and_lottery_reproducible():
    ids = ["2330", "1101", "2317", "2454", "3008"]
    rank = np.array([-0.10, -0.15, -0.10, -0.09, -0.20])
    cand = [0, 1, 2, 3, 4]
    assert r3.pick(cand, 3, rank, ids, None) == [4, 1, 2]  # 跌最多優先；同分 −10% 用代號，2317 排在 2330 前
    a = r3.pick(cand, 2, rank, ids, np.random.default_rng(7))
    b = r3.pick(cand, 2, rank, ids, np.random.default_rng(7))
    assert a == b and len(a) == 2
    draws = {tuple(r3.pick(cand, 2, rank, ids, np.random.default_rng(s))) for s in range(20)}
    assert len(draws) > 1  # 不同種子會抽到不同組合
    assert r3.pick([1, 2], 3, rank, ids, None) == [1, 2]


def test_run_short_lottery_reproducible():
    n, k = 30, 6
    rng = np.random.default_rng(1)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, (n, k)), axis=0))
    m = make_market(close, ids=tuple(str(1101 + i) for i in range(k)))
    sig = np.zeros((n, k), bool)
    sig[[3, 10, 18], :] = True
    ma = np.full((n, k), np.inf)  # 不會站上均線：只靠持有天數出場
    args = dict(slots=2, max_hold=3, costs=r3.CostModel(), exe=EXE, start=0, end=n - 1, capital=1_000_000)
    _, t1 = r3.run_short(m, sig, np.zeros((n, k)), ma, rng=np.random.default_rng(5), **args)
    _, t2 = r3.run_short(m, sig, np.zeros((n, k)), ma, rng=np.random.default_rng(5), **args)
    assert [t["sid"] for t in t1] == [t["sid"] for t in t2]
    _, t3 = r3.run_short(m, sig, np.zeros((n, k)), ma, **args)
    assert [t["sid"] for t in t3][:2] == ["1101", "1102"]  # 沒抽籤：同分用代號


# ---------- 出場 ----------

def test_exit_on_close_above_ma5_next_open():
    close = np.array([10, 10, 10, 10, 10, 9, 9.5, 10.5, 11, 11, 11.0])
    op = close.copy()
    op[6] = 9.2  # 限價 9 × 1.04 = 9.36，開盤 9.2 成交
    m = make_market(close, op)
    sig = np.zeros((11, 1), bool)
    sig[5] = True
    ma = r3.sma(pd.Series(close), 5).to_numpy().reshape(-1, 1)
    _, trades = r3.run_short(m, sig, np.zeros((11, 1)), ma, slots=1, max_hold=7, costs=r3.CostModel(), exe=EXE,
                             start=0, end=10, capital=1_000_000)
    assert len(trades) == 1
    t = trades[0]
    assert t["entry"] == m.dates[6]  # 訊號日隔天開盤買
    assert t["exit"] == m.dates[8]  # 第 7 天收盤 10.5 > 5 日線 → 第 8 天開盤賣
    assert t["hold"] == 2


def test_exit_after_max_hold_and_locked_limit_down_delays():
    close = np.full(20, 10.0)
    m = make_market(close)
    sig = np.zeros((20, 1), bool)
    sig[2] = True
    ma = np.full((20, 1), np.inf)
    _, trades = r3.run_short(m, sig, np.zeros((20, 1)), ma, slots=1, max_hold=7, costs=r3.CostModel(), exe=EXE,
                             start=0, end=19, capital=1_000_000)
    assert trades[0]["entry"] == m.dates[3] and trades[0]["exit"] == m.dates[10]  # 第 3 天買，持有滿 7 天，第 10 天開盤賣
    # 第 10、11 天一整天鎖跌停：延到第 12 天
    c2 = close.copy()
    c2[10:12] = [9.0, 8.1]
    c2[12:] = 7.5
    m2 = make_market(c2, open_=c2, high=c2, low=c2)
    _, t2 = r3.run_short(m2, sig, np.zeros((20, 1)), ma, slots=1, max_hold=7, costs=r3.CostModel(), exe=EXE,
                         start=0, end=19, capital=1_000_000)
    assert t2[0]["exit"] == m2.dates[12]
    assert t2[0]["ret"] < -0.15  # 沒有停損，照實吃到跌停


def test_no_buy_when_open_limit_up():
    close = np.array([10, 10, 10, 11, 11, 11.0])
    low = close.copy()
    low[3] = 10.2  # 盤中有碰到限價 10.4，但開盤就漲停：不買
    m = make_market(close, open_=close, low=low)
    sig = np.zeros((6, 1), bool)
    sig[2] = True
    curve, trades = r3.run_short(m, sig, np.zeros((6, 1)), np.full((6, 1), np.inf), slots=1, max_hold=7,
                                 costs=r3.CostModel(), exe=EXE, start=0, end=5, capital=1_000_000)
    assert curve.iloc[-1] == 1_000_000 and not trades


# ---------- 成績與門檻 ----------

def test_trade_stats():
    trades = [{"pnl": 100, "ret": 0.02, "hold": 2}, {"pnl": -50, "ret": -0.01, "hold": 3},
              {"pnl": 30, "ret": 0.006, "hold": 5}]
    s = r3.trade_stats(trades)
    assert s["trades"] == 3 and s["profit_factor"] == pytest.approx(130 / 50, abs=1e-3)
    assert s["avg_net"] == pytest.approx((0.02 - 0.01 + 0.006) / 3, abs=1e-5)
    assert s["exposure_cagr"] == pytest.approx((1.02 * 0.99 * 1.006) ** (252 / 10) - 1, abs=1e-4)


def _stat(cagr=0.1, total=0.3, trades=120, pf=1.5, avg=0.006, exp=0.3, sharpe=0.8, mdd=-0.1):
    return {"cagr": cagr, "total_return": total, "trades": trades, "profit_factor": pf, "avg_net": avg,
            "exposure_cagr": exp, "sharpe": sharpe, "max_drawdown": mdd}


def _short(**kw):
    r = {"in_sample": _stat(**kw), "halves": {"first": _stat(trades=60), "second": _stat(trades=60)},
         "stress": _stat(pf=1.1), "extra": _stat(avg=0.001), "oos_new": _stat(), "oos_continuous": _stat()}
    return r


BENCH = {"in_sample": _stat(cagr=0.15), "halves": {"first": _stat(cagr=0.1), "second": _stat(cagr=0.2)},
         "oos_new": _stat(cagr=0.2, sharpe=1.0), "oos_continuous": _stat(cagr=0.2, sharpe=1.0)}


def test_judge_short_pass_and_fail():
    reg, _ = r3.load_registration()
    th = reg["thresholds"]["short"]
    assert r3.judge_short_is(_short(), BENCH, th, 100, 25, 0.005) == []
    assert r3.judge_short_oos(_short(), BENCH, th) == []
    bad = _short(pf=1.1, avg=0.004, exp=0.1)
    reasons = r3.judge_short_is(bad, BENCH, th, 100, 25, 0.005)
    assert any("PF" in x for x in reasons) and any("每筆" in x for x in reasons) and any("有部位" in x for x in reasons)
    r = _short()
    r["extra"]["avg_net"] = -0.001
    r["halves"]["first"]["total_return"] = -0.01
    reasons = r3.judge_short_is(r, BENCH, th, 100, 25, 0.005)
    assert any("0.5%" in x for x in reasons) and any("前半沒賺錢" in x for x in reasons)
    r = _short()
    r["oos_new"]["profit_factor"] = 1.05
    r["oos_continuous"]["sharpe"] = 0.4
    out = r3.judge_short_oos(r, BENCH, th)
    assert len(out) == 2


def test_judge_s1():
    reg, _ = r3.load_registration()
    th = reg["thresholds"]["S1"]
    rule = {"in_sample": _stat(cagr=0.25, mdd=-0.30, sharpe=1.0), "oos_new": _stat(cagr=0.2, mdd=-0.4),
            "oos_continuous": _stat(cagr=0.2, mdd=-0.4)}
    good = {"in_sample": _stat(cagr=0.26, mdd=-0.25, sharpe=1.1), "halves": {"first": _stat(cagr=0.2),
                                                                             "second": _stat(cagr=0.3)},
            "stress": _stat(cagr=0.24), "oos_new": _stat(cagr=0.2, mdd=-0.3), "oos_continuous": _stat(cagr=0.2, mdd=-0.3)}
    assert r3.judge_s1_is(good, rule, BENCH, th) == [] and r3.judge_s1_oos(good, rule) == []
    worse = dict(good, in_sample=_stat(cagr=0.26, mdd=-0.30, sharpe=0.9))  # 年化÷跌幅只有 0.87，不到 1.1 倍
    reasons = r3.judge_s1_is(worse, rule, BENCH, th)
    assert any("1.1 倍" in x for x in reasons) and any("Sharpe" in x for x in reasons)


def test_grid_median_and_neighbors():
    def row(t, n, sharpe, ok):
        return {"params": {"t": t, "n": n}, "label": f"{t}/{n}", "in_sample": {"sharpe": sharpe, "trades": 50},
                "is_reasons": [] if ok else ["x"]}
    rows = [row(5, 100, 0.9, True), row(5, 200, 0.8, True), row(10, 100, 0.7, False),
            row(10, 200, 1.0, True), row(15, 100, 0.2, False), row(15, 200, 0.3, False)]
    mi = r3.select_main(rows, 30)
    assert mi == 3
    # 中位數那組：Sharpe 由高到低第 4 名（0.7，沒過）；鄰居 (5,200)、(15,200)、(10,100) 只有 1/3 過
    out = r3.grid_checks(rows, mi, ["t", "n"])
    assert any("中位數" in x for x in out) and any("1/3" in x for x in out)
    rows[2]["is_reasons"] = []
    assert r3.grid_checks(rows, mi, ["t", "n"]) == []  # 中位數過了、鄰居 2/3 過半


def test_select_main_requires_min_trades():
    rows = [{"in_sample": {"sharpe": 2.0, "trades": 10}}, {"in_sample": {"sharpe": 1.0, "trades": 40}}]
    assert r3.select_main(rows, 30) == 1
    rows[1]["in_sample"]["trades"] = 5
    assert r3.select_main(rows, 30) == 0  # 都不夠就取 Sharpe 最高（之後一定判不通過）


def test_path_summary_pct10_is_second_worst():
    reg, _ = r3.load_registration()
    th, cfg = reg["thresholds"]["short"], reg["S3"]
    runs = []
    for i in range(20):
        r = _short()
        for part in ("in_sample", "oos_new", "oos_continuous"):
            r[part]["profit_factor"] = 1.3 + i * 0.01
        runs.append(r)
    runs[0]["in_sample"]["profit_factor"] = 0.5
    runs[1]["in_sample"]["profit_factor"] = 0.95
    p = r3.path_summary(runs, BENCH, th, cfg)
    assert p["pct10_pf"]["in_sample"] == pytest.approx(0.95)
    assert any("第 2 差" in x for x in p["reasons"])


def test_verdict_and_account_check():
    assert r3.verdict([])["pass"] is True
    assert r3.verdict(["x"])["status"].startswith("不通過")
    assert r3.verdict([], pending="缺資料")["pass"] is None
    reg, _ = r3.load_registration()
    idx = [str(d.date()) for d in pd.bdate_range("2015-01-01", periods=300)]
    rng = np.random.default_rng(0)
    base = pd.Series(np.cumprod(1 + rng.normal(0.0005, 0.01, 300)), index=idx)
    bench = pd.Series(np.cumprod(np.full(300, 1.0003)), index=idx)
    good = pd.Series(np.cumprod(1 + np.abs(rng.normal(0.001, 0.002, 300))), index=idx)
    a = r3.account_check(base, good, bench, 0.2, reg["thresholds"]["short"], idx[0], idx[-1])
    assert a["reasons"] == [] and a["with_sleeve"]["sharpe"] > a["with_cash"]["sharpe"]


def test_post_registration_change_is_disclosed():
    # 登記後才加的「被 1% 上限截掉的權重型買單隔天補買」要留紀錄：r3 輸出、現有 results/r3.json、登記文件附錄
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    note = r3.POST_REGISTRATION_NOTE
    assert note in r3.known_biases({}, "測試") and "冒煙測試" in note and "隔天補買" in note
    assert note in json.loads((root / "results" / "r3.json").read_text(encoding="utf-8"))["known_biases"]
    assert "## 登記後修改" in (root / "docs" / "r3_registration.md").read_text(encoding="utf-8")


class _Ran(Exception):
    pass


def _guard_setup(tmp_path, monkeypatch, out_text):
    reg = tmp_path / "reg.json"
    reg.write_bytes(r3.REG_PATH.read_bytes())
    out = tmp_path / "r3.json"
    if out_text is not None:
        out.write_text(out_text, encoding="utf-8")

    def load_tw(db):  # 真的開始跑就會走到這裡
        raise _Ran

    monkeypatch.setattr(r3, "load_tw", load_tw)
    _, sha = r3.load_registration(reg)
    return ["--db", str(tmp_path / "none.sqlite"), "--registration", str(reg), "--out", str(out)], out, sha


def test_main_refuses_to_overwrite_same_registration(tmp_path, monkeypatch, capsys):
    import json
    args, out, sha = _guard_setup(tmp_path, monkeypatch, None)
    text = json.dumps({"registration": {"sha256": sha}, "summary": {"S1": "不通過"}}, ensure_ascii=False)
    out.write_text(text, encoding="utf-8")
    r3.main(args)  # 正常結束，不跑、不覆寫
    assert out.read_text(encoding="utf-8") == text
    assert "--force" in capsys.readouterr().out
    with pytest.raises(_Ran):
        r3.main(args + ["--force"])  # 加 --force 才重跑


@pytest.mark.parametrize("old", [None, '{"registration": {"sha256": "別的登記"}}', "不是 JSON", "[]"])
def test_main_runs_when_no_result_or_other_registration(tmp_path, monkeypatch, old):
    args, _, _ = _guard_setup(tmp_path, monkeypatch, old)
    with pytest.raises(_Ran):
        r3.main(args)


def test_committed_result_is_frozen_for_current_registration():
    _, sha = r3.load_registration()
    assert r3.frozen_result(r3.RESULTS_PATH, sha)  # 現在的 results/r3.json 就是這份登記的結果：預設不會被蓋掉
