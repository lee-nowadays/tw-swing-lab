"""美股模擬帳戶的大盤配法：買賣、調回比例、配息。假資料，不連網路。"""

import pytest

from twswing.sim import us_mix, us_paper as sim

D = ["2025-12-30", "2025-12-31", "2026-01-02", "2026-01-05", "2026-12-31", "2027-01-04", "2027-01-05"]


def book(**px):
    """px＝{ 代號: [收盤…] }，開盤＝同一天收盤。"""
    return {"days": D, "px": {s: {"o": [float(x) for x in v], "c": [float(x) for x in v]} for s, v in px.items()}, "divs": {s: {} for s in px}}


def run(b, w, start=D[0], capital=30_000, following=None):
    return us_mix.replay(b, w, start, capital, following)


def test_one_fund_matches_the_old_hold_account():
    b = book(QQQ=[100, 101, 98, 97, 120, 119, 130])
    b["divs"]["QQQ"] = {D[2]: 1.0}
    rows = [{"d": d, "o": o, "c": c, "on": False, "x": 0} for d, o, c in zip(D, b["px"]["QQQ"]["o"], b["px"]["QQQ"]["c"])]
    new, old = run(b, {"QQQ": 1.0}), sim.replay(rows, b["divs"]["QQQ"], D[0], 30_000, False)
    assert new["curve"] == pytest.approx([x["equity"] for x in old["curve"]])
    assert (new["mdd"], new["fees_total"], new["dividends_total"]) == pytest.approx((old["mdd"], old["fees_total"], old["dividends_total"]))


def test_buys_the_next_open_in_whole_shares():
    r = run(book(VT=[100] * 7, QQQ=[400] * 7), {"VT": 0.7, "QQQ": 0.3})
    assert r["curve"][0] == 30_000 and {t["date"] for t in r["trades"]} == {D[1]}
    n = {p["sid"]: p["shares"] for p in r["positions"]}
    assert n["VT"] == 210 and n["QQQ"] == 22  # 30% 是 22.5 股
    spent = 210 * 100 * 1.0005 * 1.0025 + 22 * 400 * 1.0005 * 1.0025
    assert r["cash"] == pytest.approx(30_000 - spent) and r["fees_total"] == pytest.approx((210 * 100 + 22 * 400) * 1.0005 * 0.0025)


def test_rebalances_only_on_the_first_session_of_a_year_and_only_when_off():
    up = book(VT=[100] * 7, QQQ=[100, 100, 100, 150, 150, 150, 150])
    r = run(up, {"VT": 0.7, "QQQ": 0.3})
    assert [t["date"] for t in r["trades"]] == [D[5], D[5], D[1], D[1]]  # 2026/1/2 那次還沒跑掉，不動
    sell = next(t for t in r["trades"] if t["side"] == "sell")
    assert sell["sid"] == "QQQ" and sell["pnl"] > 0
    w = {p["sid"]: p["value"] / r["equity"] for p in r["positions"]}
    assert w["QQQ"] == pytest.approx(0.3, abs=0.01) and w["VT"] == pytest.approx(0.7, abs=0.01)
    assert len(run(book(VT=[100] * 7, QQQ=[100, 100, 100, 105, 105, 105, 105]), {"VT": 0.7, "QQQ": 0.3})["trades"]) == 2


def test_the_part_left_in_cash_stays_cash_and_is_topped_up_in_january():
    w = {"VT": 0.5}
    r = run(book(VT=[100] * 7), w)
    assert len(r["trades"]) == 1 and r["cash"] == pytest.approx(15_000, abs=100)  # 價格沒動：一半現金不算跑掉，不買
    r = run(book(VT=[100, 100, 100, 100, 50, 50, 50]), w)
    assert [(t["date"], t["side"]) for t in r["trades"]] == [(D[5], "buy"), (D[1], "buy")]
    assert r["cash"] / r["equity"] == pytest.approx(0.5, abs=0.01)
    assert r["mdd"] == pytest.approx(-0.25, abs=0.005)  # 股票跌一半，只放一半就跌四分之一


def test_dividends_are_taxed_and_go_back_in_next_january():
    b = book(VT=[100] * 7)
    b["divs"]["VT"] = {D[1]: 9.0, "2026-06-01": 5.0}  # 買進當天除息的拿不到；資料沒有那一天的也不漏
    r = run(b, {"VT": 1.0})
    first = next(t for t in r["trades"] if t["date"] == D[1])["shares"]
    assert r["dividends_total"] == pytest.approx(first * 5 * 0.7)
    again = [t for t in r["trades"] if t["side"] == "buy"][0]
    assert again["date"] == D[5] and again["shares"] == int((r["dividends_total"] + 30_000 - first * 100.05 * 1.0025) / (100.05 * 1.0025) + 1e-9)


def test_orders_for_the_next_open():
    b = book(VT=[100] * 7, QQQ=[100, 100, 100, 150, 150, 150, 150])
    b = {**b, "days": D[:5], "px": {s: {k: v[:5] for k, v in p.items()} for s, p in b["px"].items()}}
    assert [(o["side"], o["sid"]) for o in run(b, {"VT": 0.7, "QQQ": 0.3}, following="2027-01-04")["orders"]] == [("sell", "QQQ"), ("buy", "VT")]
    assert run(b, {"VT": 0.7, "QQQ": 0.3}, following="2026-12-31")["orders"] == []
    assert [(o["side"], o["sid"]) for o in run(b, {"VT": 1.0}, start=D[4], following="2027-01-04")["orders"]] == [("buy", "VT")]
    assert run(b, {"VT": 1.0}, start="2027-02-01") is None


def test_waits_for_an_open_price_and_says_when_a_share_is_too_expensive():
    b = book(VT=[100] * 7, QQQ=[3000] * 7)
    b["px"]["VT"]["o"][1] = None
    r = run(b, {"VT": 0.7, "QQQ": 0.3}, capital=5_000)
    assert {t["date"] for t in r["trades"] if t["shares"] > 1} == {D[2]}
    assert r["short"] == ["QQQ"] and r["cash"] >= 0
