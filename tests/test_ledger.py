import pytest

from twswing.web.ledger import derive


def test_transfer_then_adjust_cost():
    """從 A 券商轉到 B：轉入沒有價格，之後自己調整成本。"""
    r = derive([
        {"id": 1, "kind": "open", "date": "2025-01-02", "shares": 1000, "price": 150},
        {"id": 2, "kind": "transfer_in", "date": "2025-06-01", "shares": 500},
    ])
    assert r["shares"] == 1500 and r["cost"] is None and not r["cost_known"]
    r = derive([
        {"id": 1, "kind": "open", "date": "2025-01-02", "shares": 1000, "price": 150},
        {"id": 2, "kind": "transfer_in", "date": "2025-06-01", "shares": 500},
        {"id": 3, "kind": "cost_adjust", "date": "2025-06-02", "price": 160.5},
    ])
    assert r["shares"] == 1500 and r["cost"] == pytest.approx(160.5) and r["cost_known"]


def test_buy_split_sell_dividend():
    r = derive([
        {"id": 1, "kind": "buy", "date": "2025-01-02", "shares": 100, "price": 200, "fee": 20},
        {"id": 2, "kind": "split", "date": "2025-06-18", "shares": 300},
        {"id": 3, "kind": "sell", "date": "2025-07-01", "shares": 100},
        {"id": 4, "kind": "cash_dividend", "date": "2025-07-20", "amount": 150},
    ])
    assert r["shares"] == 300
    assert r["cost"] == pytest.approx(20020 / 400)
    assert r["dividends"] == 150
    assert [x["after_shares"] for x in r["rows"]] == [100, 400, 300, 300]


def test_bad_entries():
    with pytest.raises(ValueError):
        derive([{"id": 1, "kind": "sell", "date": "2025-01-01", "shares": 5}])
    with pytest.raises(ValueError):
        derive([{"id": 1, "kind": "cost_adjust", "date": "2025-01-01", "price": 10}])
    with pytest.raises(ValueError):
        derive([{"id": 1, "kind": "what", "date": "2025-01-01"}])


def test_open_always_first():
    """轉倉後補登一筆比開帳日期還早的調整成本：開帳照樣算在最前面，不會被拒。"""
    r = derive([
        {"id": 1, "kind": "open", "date": "2026-12-22", "shares": 1000, "price": 150},
        {"id": 2, "kind": "cost_adjust", "date": "2025-01-01", "price": 120},
    ])
    assert r["shares"] == 1000 and r["cost"] == pytest.approx(120)
