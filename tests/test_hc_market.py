"""市場頁、選股表：來源那天沒抓齊、停牌過的股票、兩頁算法要一致。全部用自己造的價格，不讀 data/market。"""
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

from synthetic import fake_stocks
from twswing.web import chips, daily, dashboard, db, sources, us_daily
from twswing.web.stockpage import screener_rows, stock_detail

D = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2025-09-01", "2026-12-18")]
NO_ACT = pd.DataFrame(columns=["stock_id", "date", "before_price", "after_price"])
FS = fake_stocks(D, n=50).assign(turnover=10**9)
IDS = list(FS["stock_id"].unique())
STOCKS = pd.DataFrame({"stock_id": IDS, "name": "n", "market": "twse", "industry": "x", "is_common": True})


def taiex(turnover=0):
    c = np.linspace(10000, 20000, len(D))
    return pd.DataFrame({"stock_id": "TAIEX", "date": D, "open": c, "high": c, "low": c, "close": c, "volume": 1,
                         "turnover": turnover})


def buys(ids=IDS, days=D):
    """每檔每天外資買 10 萬股、投信買 1 千股。"""
    return pd.DataFrame([{"stock_id": i, "date": d, "foreign_net": 100000., "trust_net": 1000., "dealer_net": 500.}
                         for i in ids for d in days])


def comp(inst, tx=None, prices=FS):
    out = dashboard.compute(pd.concat([taiex() if tx is None else tx, prices], ignore_index=True), NO_ACT, inst, None,
                            STOCKS, None)
    assert not [k for k in out if k.endswith("_error")], out
    return dashboard.clean(out)


@pytest.fixture(scope="module")
def full():
    return comp(buys())


# ---------- 三大法人那天沒收齊 ----------

@pytest.mark.parametrize("some", [0, 30])
def test_inst_missing_last_day_is_blank_not_zero(full, some):
    """最後一天整天沒有、或只收到六成（少一個市場）：那天空白，連買天數不歸零、排行用收齊的日子算。"""
    i = buys()
    f0 = full["flows"]
    out = comp(i[(i.date != D[-1]) | i.stock_id.isin(IDS[:some])])
    f = out["flows"]
    for k in ("foreign", "trust", "dealer", "foreign_pct_turnover"):
        assert f[k][-1] is None, k
        assert f[k][:-1] == f0[k][:-1], k
    assert f["coverage"][-1] == some and f["full_since"] == f0["full_since"]
    assert f0["trust_streaks"][0]["days"] == len(D) and f["trust_streaks"][0]["days"] == len(D) - 1
    assert f["foreign_streak_count"]["buy3"] == len(IDS)
    assert len(f["top_foreign_buy_5d"]) == 10
    assert f["top_foreign_buy_1d"] == [] and all(v["f1"] is None and v["f5"] > 0 for v in out["flows_by_ind"].values())
    assert {x["fs"] for x in screener_rows(out["_screener"])} == {60}


def test_inst_missing_middle_day_does_not_reset_streak():
    i = buys()
    out = comp(i[i.date != D[-3]])
    f = out["flows"]
    assert f["foreign"][-3] is None and f["foreign"][-1] > 0
    assert f["trust_streaks"][0]["days"] == len(D) - 1
    assert {x["ts"] for x in screener_rows(out["_screener"])} == {60}


def test_stock_without_row_on_full_day_still_breaks_streak(full):
    """收齊的那天沒有這一檔，是真的沒有法人買賣：照舊算 0，連買中斷。"""
    i = buys()
    out = comp(i[~((i.stock_id == IDS[0]) & (i.date == D[-1]))])
    assert out["flows"]["foreign"][-1] is not None
    rows = {x["id"]: x for x in screener_rows(out["_screener"])}
    assert rows[IDS[0]]["ts"] == 0 and rows[IDS[1]]["ts"] == 60


def test_older_history_with_fewer_stocks_is_kept():
    """早期只有一部分股票（網頁用灰底標出來）：全部照舊顯示，不能被當成沒收齊清掉。"""
    i = buys()
    f = comp(i[(i.date >= D[-20]) | i.stock_id.isin(IDS[:20])])["flows"]
    assert f["full_since"] == D[-20] and None not in f["foreign"]


def test_partial_days_in_a_row_stay_blank():
    """連續好幾天只收到一部分，也不能因為「前幾天也這麼少」就當成正常。"""
    i = buys()
    f = comp(i[(i.date < D[-8]) | i.stock_id.isin(IDS[:30])])["flows"]
    assert f["foreign"][-8:] == [None] * 8 and f["foreign"][-9] is not None


def test_foreign_share_ignores_index_turnover(full):
    """備援來源的加權指數那列帶著全市場成交值：不能再加一次，占比才不會少一半。"""
    f = comp(buys(), taiex(turnover=50 * 10**9))["flows"]
    assert f["foreign_pct_turnover"] == full["flows"]["foreign_pct_turnover"]
    assert f["foreign_pct_turnover"][-1] == pytest.approx(f["foreign"][-1] / 500 * 100, abs=0.02)


# ---------- 融資融券、借券少一個市場 ----------

def test_credit_day_missing_one_market_is_fetched_again(tmp_path, monkeypatch):
    e = db.get_engine(f"sqlite:///{tmp_path / 'c.sqlite'}")
    db.init_db(e)
    days = D[-7:]
    listed, otc = [str(i) for i in range(1101, 2101)], [str(i) for i in range(3001, 3801)]
    calls, bad = [], {days[-1]}

    def fetch(d, http):
        calls.append(d)
        ids, k = listed + ([] if d in bad else otc), days.index(d)
        return (pd.DataFrame({"stock_id": ids, "date": d, "margin": 1000. + k * 10, "margin_limit": 9e4, "short": 5.}),
                pd.DataFrame({"stock_id": ids, "date": d, "sbl": 2000. + k * 100}), {"lots": 1, "short": 1, "amt": 1.}, [])
    monkeypatch.setattr(chips, "fetch_credit", fetch)
    px = pd.DataFrame(10., index=days, columns=["1101", "3001"])
    panel = NS(dates=days, volume=px * 1e5, raw_close=px, market=pd.Series(1., index=days), stocks=lambda: list(px))

    def total():
        return chips.market_view(chips.load(e, days[-1])[0], {}, panel, {}, {})["sbl_total"]["v"]
    chips.update(e, days, NS(json=lambda u: []), verbose=False)
    assert total()[-1] is None and total()[-2] == 450.0  # 少了上櫃：那天不畫，不拿前一天的補
    bad.clear()
    n = len(calls)
    chips.update(e, days, NS(json=lambda u: []), verbose=False)
    assert calls[n:] == [days[-1]]
    assert total()[-1] == 468.0
    m = chips.stock_metrics(chips.load(e, days[-1])[0], panel)
    assert m.at["3001", "mb"] == 1060 and m.at["3001", "md5"] == 50
    n = len(calls)
    chips.update(e, days, NS(json=lambda u: []), verbose=False)
    assert calls[n:] == []  # 收齊了就不再重抓


# ---------- 美股：跟規則同一個算法 ----------

def test_us_distance_matches_the_rule():
    rng = np.random.default_rng(5)
    close = 400 * np.cumprod(1 + rng.normal(0.0005, 0.01, len(D)))
    adj = close * np.where(np.arange(len(D)) < len(D) - 60, 0.99, 1.0)  # 中間配過一次息
    us = pd.concat([pd.DataFrame({"stock_id": t, "date": D, "close": close, "adj_close": adj}) for t in ("QQQ", "SPY")])
    panel = NS(dates=D, open=pd.DataFrame({"TAIEX": np.linspace(1, 2, len(D))}, index=D),
               market=pd.Series(np.linspace(1, 2, len(D)), index=D))
    q = dashboard.us_view(us, None, panel)["QQQ"]
    rule = us_daily.compute(us.pivot(index="date", columns="stock_id", values="close"))[-1]["detail"]
    assert q["dist200"] == pytest.approx(rule["dist"] * 100, abs=0.011)
    assert q["close"][-1] == rule["qqq"] and q["ma200"][-1] == rule["ma200"]
    assert q["ret5"] == round((adj[-1] / adj[-6] - 1) * 100, 2)  # 報酬照舊用含息的


# ---------- 選股表的均線只算有成交的日子 ----------

def test_screener_average_survives_a_halt(full, tmp_path):
    halted = IDS[3]
    p = FS[~((FS.stock_id == halted) & FS.date.isin(D[-60:-56]))]
    rows = {x["id"]: x for x in screener_rows(comp(None, prices=p)["_screener"])}
    c = p[p.stock_id == halted]["close"].to_numpy()
    for n in (20, 50, 200):
        assert rows[halted][f"d{n}"] == round((c[-1] / c[-n:].mean() - 1) * 100, 1), n
    before = {x["id"]: x for x in screener_rows(full["_screener"])}
    for i in IDS:
        if i != halted:
            assert [rows[i][k] for k in ("d20", "d50", "d200")] == [before[i][k] for k in ("d20", "d50", "d200")]
    # 和個股頁自己的均線一致
    e = db.get_engine(f"sqlite:///{tmp_path / 's.sqlite'}")
    db.init_db(e)
    db.upsert(e, db.prices, pd.concat([taiex(), p[p.stock_id == halted]])[
        ["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]].to_dict("records"))
    b = stock_detail(e, halted, None)["bars"][-1]
    assert rows[halted]["d200"] == round((b["c"] / b["ma200"] - 1) * 100, 1)


def test_screener_average_needs_enough_days():
    new = IDS[4]
    p = FS[(FS.stock_id != new) | (FS.date >= D[-49])]
    x = next(x for x in screener_rows(comp(None, prices=p)["_screener"]) if x["id"] == new)
    assert x["d20"] is not None and x["d50"] is None and x["d200"] is None


# ---------- 市場頁有一塊沒算出來：看得到 ----------

def test_failed_dashboard_part_shows_in_run_result(tmp_path, monkeypatch, capsys):
    from twswing.web import etfthrough, stockpage
    e = db.get_engine(f"sqlite:///{tmp_path / 'r.sqlite'}")
    db.init_db(e)
    day = D[-1]
    db.set_kv(e, "tw_holidays", {"days": [], "fetched": day})
    all_px = pd.concat([taiex(), FS])[["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]]
    db.upsert(e, db.prices, all_px[all_px.date < day].to_dict("records"))
    db.upsert(e, db.stocks, STOCKS.to_dict("records"))
    monkeypatch.setattr(daily, "compute_and_store", lambda *a, **k: {"light": "green", "score": 80.0, "detail": {}})
    monkeypatch.setattr(daily, "update_attention", lambda *a: None)
    monkeypatch.setattr(daily, "_push", lambda *a: None)
    monkeypatch.setattr(daily, "publish_backtest", lambda *a: None)
    monkeypatch.setattr(etfthrough, "update", lambda *a: "")
    monkeypatch.setattr(chips, "update", lambda *a, **k: [])

    def fetch(eng, d, source, prev):
        return sources.DayData(d, all_px[all_px.date == d], source="exchange")

    def go():
        return daily.run(day, engine=e, fetch=fetch, now=datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc))
    assert go() == 0 and db.get_kv(e, "last_run")["errors"] == []

    def boom(*a, **k):
        raise ZeroDivisionError("壞了")
    monkeypatch.setattr(stockpage, "screener_view", boom)
    assert go() == 1
    lr = db.get_kv(e, "last_run")
    assert any("選股資料更新失敗" in x and "ZeroDivisionError" in x for x in lr["errors"])
    assert any("選股資料" in x for x in lr["notes"]) and lr["complete"] is False
    assert db.get_kv(e, "freshness")["datasets"]["dashboard"]["date"] == day  # 其他部分有算好
    # 手動重算（晚上那次）也一樣：說出哪一塊，結束代碼 1
    monkeypatch.setattr(db, "get_engine", lambda *a: e)
    capsys.readouterr()
    assert dashboard.main([]) == 1 and "選股資料更新失敗" in capsys.readouterr().out


# ---------- 大盤摘要：在緩衝帶裡要寫真正在哪一邊 ----------

def test_summary_says_which_side_inside_the_band():
    def t(target, taiex, ma=100.0):
        return daily.summary_text("green", None if taiex is None else {"taiex": taiex, "ma_long": ma}, target, [], False)
    s = t("0050", 101.0)
    assert "在 200 日線上 1.0%" in s and "200 日線下" not in s and "保守狀態" in s and "2%" in s
    s = t("00631L", 98.5)
    assert "在 200 日線下 1.5%" in s and "200 日線上，" not in s and "積極狀態" in s and "2%" in s
    # 沒有不一致、或沒有數字：跟以前一樣
    low, high = t("0050", None), t("00631L", None)
    assert low == "加權指數在 200 日線下，ETF 換檔規則是保守狀態（規則的做法是拿 0050）。"
    assert high == "加權指數在 200 日線上，ETF 換檔規則是積極狀態（規則的做法是拿 00631L）。"
    assert t("0050", 95.0) == t("0050", 99.0) == t("0050", float("nan")) == t("0050", 95.0, None) == low
    assert t("00631L", 105.0) == t("00631L", 101.0) == high
