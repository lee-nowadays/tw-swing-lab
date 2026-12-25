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
