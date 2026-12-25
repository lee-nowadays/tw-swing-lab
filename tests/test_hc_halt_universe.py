"""存託憑證（代號 91 開頭）不算普通股：剛上市或已下市的股票，產業別常常是空的，不能只靠產業別擋。"""

import pytest

from twswing.universe import is_common_stock


@pytest.mark.parametrize("industry", [None, "", float("nan"), "存託憑證", "其他電子業"])
def test_depositary_receipt_is_never_common_stock(industry):
    assert not is_common_stock("9105", industry, "某某-DR")


@pytest.mark.parametrize("stock_id", ["1910", "2891", "8091", "9001", "9201", "9910"])
def test_codes_near_91_stay_common_stock(stock_id):
    assert is_common_stock(stock_id, None, "某某")
