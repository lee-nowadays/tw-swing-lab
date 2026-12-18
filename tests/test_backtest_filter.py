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
