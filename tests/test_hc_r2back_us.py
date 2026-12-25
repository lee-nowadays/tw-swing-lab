"""美股分割遇上第一個來源出問題：備援來源沒有改以前的價格時，不能存成一半新比例、一半舊比例。資料都是假的。"""

import pandas as pd
import pytest
from sqlalchemy import select

from test_hc_data_us import EXTRA, bars, closes, engine, now, source  # noqa: F401
from twswing.web import db, us_daily


def raw(split, calls=None):
    """備援來源：分割日起是新比例，以前的還是舊比例（沒有跟著改）。"""
    def fetch(tickers, start):
        if calls is not None:
            calls.append(tuple(tickers))
        df = bars(tickers, start, end=fetch.day)
        cut = (df["stock_id"] == split[0]) & (df["date"] >= split[1])
        df.loc[cut, ["open", "high", "low", "close", "adj_close"]] /= 2
        return df
    return fetch


def down(tickers, start):
    raise RuntimeError("連不上")


def smooth(engine, ticker):  # noqa: F811
    return closes(engine, ticker).pct_change().abs().max() < 0.01


@pytest.mark.parametrize("ticker", [EXTRA, "QQQ"])
def test_held_back_ticker_is_not_taken_from_the_next_source(engine, ticker):  # noqa: F811
    """分割那天第一個來源整段抓不到：先不存那一檔，也不能改拿備援的那天接上去。隔天自己補好。"""
    split, calls = (ticker, "2026-12-16"), []
    b = raw(split, calls)
    good = source("2026-12-16", split)

    def half(tickers, start):
        return down(tickers, start) if len(tickers) == 1 else good(tickers, start)
    us_daily.run(engine, (("a", source("2026-12-15", split)), ("b", b)), now("2026-12-15"))
    b.day = "2026-12-16"
    assert us_daily.run(engine, (("a", half), ("b", b)), now("2026-12-16")) == (ticker == "QQQ")  # QQQ 那天沒存進去才變紅
    assert calls == [] and closes(engine, ticker).index[-1] == "2026-12-15" and smooth(engine, ticker)
    assert any("沒抓到 2026-12-16" in n for n in db.get_kv(engine, "us_last_run")["notes"])
    assert us_daily.run(engine, (("a", source("2026-12-17", split)), ("b", b)), now("2026-12-17")) == 0
    assert closes(engine, ticker).index[-1] == "2026-12-17" and smooth(engine, ticker)
    q = db.read_df(engine, select(db.us_daily.c.on).where(db.us_daily.c.date >= "2026-12-14"))["on"]
    assert q.astype(bool).all()  # 一直漲：規則沒有被假的腰斬翻過


@pytest.mark.parametrize("ticker", [EXTRA, "QQQ"])
def test_backup_on_the_split_day_waits_for_the_first_source(engine, ticker):  # noqa: F811
    """分割那天第一個來源整個連不上：備援的那一檔一天少一半，先不存；其他檔照存。"""
    split = (ticker, "2026-12-16")
    b = raw(split)
    us_daily.run(engine, (("a", source("2026-12-15", split)), ("b", b)), now("2026-12-15"))
    b.day = "2026-12-16"
    us_daily.run(engine, (("a", down), ("b", b)), now("2026-12-16"))
    assert closes(engine, ticker).index[-1] == "2026-12-15" and closes(engine, "SPY").index[-1] == "2026-12-16"
    us_daily.run(engine, (("a", source("2026-12-17", split)), ("b", b)), now("2026-12-17"))
    assert closes(engine, ticker).index[-1] == "2026-12-17" and smooth(engine, ticker)


@pytest.mark.parametrize("ticker", [EXTRA, "QQQ"])
def test_backup_after_the_split_keeps_the_new_scale(engine, ticker):  # noqa: F811
    """分割已經補好，隔天第一個來源連不上：備援以前的日子還是舊比例，只能存新的那天。"""
    split = (ticker, "2026-12-16")
    b = raw(split)
    for d in ("2026-12-15", "2026-12-16"):
        us_daily.run(engine, (("a", source(d, split)), ("b", b)), now(d))
    before = closes(engine, ticker)
    b.day = "2026-12-17"
    assert us_daily.run(engine, (("a", down), ("b", b)), now("2026-12-17")) == 0
    px = closes(engine, ticker)
    assert px.index[-1] == "2026-12-17" and smooth(engine, ticker)
    pd.testing.assert_series_equal(px[:-1], before)


def test_backup_after_the_split_with_a_new_holding(engine, monkeypatch):  # noqa: F811
    """同一天剛好多登記一檔（全部從兩年前重抓）：也一樣不能蓋掉以前的。"""
    split = (EXTRA, "2026-12-16")
    b = raw(split)
    us_daily.run(engine, (("a", source("2026-12-16", split)), ("b", b)), now("2026-12-16"))
    monkeypatch.setattr(us_daily, "tickers_to_track", lambda _: [*us_daily.BASE, EXTRA, "ZZU"])
    b.day = "2026-12-17"
    us_daily.run(engine, (("a", down), ("b", b)), now("2026-12-17"))
    assert closes(engine, EXTRA).index[-1] == "2026-12-17" and smooth(engine, EXTRA) and len(closes(engine, "ZZU")) > 400


def test_backup_that_does_rewrite_still_heals(engine):  # noqa: F811
    """備援來源有跟著改以前的價格：照舊整段重抓。"""
    split = (EXTRA, "2026-12-16")
    us_daily.run(engine, (("a", source("2026-12-15", split)),), now("2026-12-15"))
    us_daily.run(engine, (("a", down), ("b", source("2026-12-16", split))), now("2026-12-16"))
    assert closes(engine, EXTRA).index[-1] == "2026-12-16" and smooth(engine, EXTRA)


def test_stored_mix_from_before_is_healed(engine):  # noqa: F811
    """資料庫已經混到（以前存的）：第一個來源回來就整段換掉。"""
    split = (EXTRA, "2026-12-16")
    old = bars([EXTRA], "2024-06-03", "2026-12-15")
    new = bars([EXTRA], "2026-12-16", "2026-12-16", split)
    us_daily.run(engine, (("a", source("2026-12-15", split)),), now("2026-12-15"))
    db.upsert(engine, db.us_prices, pd.concat([old, new])[["stock_id", "date", "open", "high", "low", "close", "adj_close", "volume"]])
    assert not smooth(engine, EXTRA)
    us_daily.run(engine, (("a", source("2026-12-17", split)),), now("2026-12-17"))
    assert smooth(engine, EXTRA)
