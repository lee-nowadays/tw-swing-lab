from twswing.research.backtest import is_good


def _r(is_cagr, oos_cagr):
    p = lambda c: {"cagr": c, "profit_factor": 1.3, "trades": 500}
    return {"in_sample": p(is_cagr), "out_of_sample": p(oos_cagr)}


def test_pattern_must_beat_0050_in_both_periods():
    bench = _r(0.15, 0.22)
    assert is_good(_r(0.30, 0.25), bench)
    assert not is_good(_r(0.30, 0.10), bench)  # 後段輸 0050
    assert not is_good(_r(0.10, 0.30), bench)  # 前段輸 0050
    assert is_good(_r(0.10, 0.10))  # 沒給基準時照舊
