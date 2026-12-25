"""前瞻檢查的錯誤事件：日期寫成別的格式（斜線、帶時間）要直接報錯，不能靜靜當成窗外或還沒偵測到。"""

import pytest

from test_forward import TW_CAL, fw, make_reg

REG = make_reg()
WIN = fw.window("etf", REG, TW_CAL)
D = WIN.days[4]


def _ev(kind="data_gap", **kw):
    return {"event_id": "e1", "kind": kind, "strategy": "etf", "trigger_date": D, "detected_on": D, **kw}


def _open(ev, cutoff=WIN.end):
    return fw.c11_unresolved_events([ev], REG, "etf", WIN, cutoff=cutoff)


@pytest.mark.parametrize("field", ["trigger_date", "detected_on"])
@pytest.mark.parametrize("bad", [D.replace("-", "/"), D.replace("-", ""), D + "T10:00:00"])
def test_odd_date_formats_raise(field, bad):
    with pytest.raises(fw.ForwardError, match="YYYY-MM-DD"):
        _open(_ev(**{field: bad}))
    with pytest.raises(fw.ForwardError, match="YYYY-MM-DD"):
        fw.c11_late_events([_ev(**{field: bad})], "etf", WIN, WIN.days[2], WIN.end)


def test_plain_dates_unchanged_and_other_kinds_not_checked():
    assert _open(_ev()) == ["e1"]
    # 不是程式或資料錯誤的事件不看，格式怎麼寫都不擋；別的策略的也一樣
    assert _open(_ev(kind="code_change", trigger_date=D.replace("-", "/"))) == []
    assert _open(_ev(strategy="breakout", trigger_date=D.replace("-", "/"))) == []
    verdict = {"kind": "e9_verdict", "strategy": "etf", "detected_on": D + "T10:00:00"}
    assert fw.first_use_date([verdict], "etf") == D + "T10:00:00"
