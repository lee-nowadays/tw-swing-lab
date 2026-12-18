from twswing.research.backtest import is_good, oos_would_pass


def _p(c, pf=1.3, trades=500):
    return {"cagr": c, "profit_factor": pf, "trades": trades}


def _r(is_cagr, oos_cagr=None, first=None, second=None):
    r = {"in_sample": _p(is_cagr)}
    if oos_cagr is not None:
        r["out_of_sample"] = _p(oos_cagr)
    if first is not None:
        r["in_sample_halves"] = {"first": _p(first, trades=200), "second": _p(second, trades=200)}
    return r


BENCH = {"in_sample": _p(0.15), "out_of_sample": _p(0.22),
         "in_sample_halves": {"first": _p(0.10), "second": _p(0.20)}}


def test_pattern_must_beat_0050_in_sample():
    assert is_good(_r(0.30, first=0.25, second=0.35), BENCH)
    assert not is_good(_r(0.10, first=0.12, second=0.25), BENCH)  # 樣本內輸 0050
    assert is_good(_r(0.10))  # 沒給基準時照舊


def test_both_in_sample_halves_must_pass():
    assert not is_good(_r(0.30, first=0.50, second=0.15), BENCH)  # 後半輸 0050
    assert not is_good(_r(0.30, first=0.05, second=0.60), BENCH)  # 前半輸 0050


def test_out_of_sample_does_not_affect_selection():
    # 樣本外很差也照留（只報告）；樣本外很好也救不回樣本內不及格的
    good = _r(0.30, oos_cagr=-0.20, first=0.25, second=0.35)
    assert is_good(good, BENCH) and oos_would_pass(good, BENCH) is False
    bad = _r(0.10, oos_cagr=0.60, first=0.12, second=0.25)
    assert not is_good(bad, BENCH) and oos_would_pass(bad, BENCH) is True


# ---------- 模擬實驗／移除分流（沒有「觀察」） ----------

from twswing.research.backtest import RECHECK_PARAMS, known_biases, pattern_status  # noqa: E402

BENCH2 = {**BENCH, "out_of_sample_continuous": _p(0.22)}
GOOD_IS = _r(0.30, first=0.25, second=0.35)


def _row(oos_cagr=0.20, oos_pf=1.3):
    return {**GOOD_IS, "out_of_sample": _p(oos_cagr, pf=oos_pf)}


def test_paper_needs_both_out_of_sample_and_cost_stress():
    st, why = pattern_status("breakout", _row(), _p(0.20), _p(0.25, pf=1.2), BENCH2)
    assert st == "paper" and len(why) == 1
    # 2022 起新資金重跑過、2015 一路跑切段沒過（法人的情形：11.6%／6.9%）→ 移除（不再有觀察）
    st, why = pattern_status("institutional", _row(0.116, 1.25), _p(0.069, pf=1.22), _p(0.2, pf=1.3), BENCH2)
    assert st == "removed" and len(why) == 1 and "一路跑" in why[0] and "一半" in why[0]
    # 獲利因子不到 1.1 → 移除
    st, why = pattern_status("breakout", _row(0.20, 1.01), _p(0.20), _p(0.2, pf=1.3), BENCH2)
    assert st == "removed" and "1.1" in why[0]
    # 成本壓力下獲利因子 < 1.05 → 移除
    st, why = pattern_status("breakout", _row(), _p(0.20), _p(0.1, pf=1.02), BENCH2)
    assert st == "removed" and "滑價" in why[0]


def test_in_sample_fail_is_removed_and_oos_cannot_rescue():
    bad = {**_r(0.10, first=0.12, second=0.25), "out_of_sample": _p(0.60)}
    st, why = pattern_status("momentum", bad, _p(0.60), _p(0.2, pf=1.5), BENCH2)
    assert st == "removed" and any("0050" in w for w in why)


def test_recheck_uses_the_params_from_removal():
    p = RECHECK_PARAMS["institutional"].to_dict()
    assert p == {"pattern": "institutional", "trail_ma": 50, "max_stop": 0.1, "opts": {"days": 3, "who": "trust"}}


def test_known_biases_mention_survivors_and_etf_pick():
    b = known_biases(7)
    assert any("前 200 名" in x for x in b) and any("ETF 規則" in x and "7 筆" in x for x in b)
    assert any("樣本外" in x for x in b)
    assert any("法人連續買超" in x and "重驗" in x for x in b)
