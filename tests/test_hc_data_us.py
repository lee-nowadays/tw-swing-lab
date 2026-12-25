"""美股每日更新：分割後重抓整段、漏掉的代號問下一個來源、不空等、不寫假的起算日。資料都是假的。"""

from datetime import datetime, timezone

import pandas as pd
import pytest
from sqlalchemy import select

from twswing.data.us import nyse_open
from twswing.web import db, us_daily

EXTRA = "ZZT"  # 不存在的代號


def now(day):
    return datetime.fromisoformat(f"{day}T23:00:00").replace(tzinfo=timezone.utc)


def bars(tickers, start, end, split=None, first="2024-06-03"):
    """每天漲 0.1%。split＝(代號, 哪天起 1 拆 2)：資料來源會把以前的價格一起改成新的比例。"""
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(first, end) if nyse_open(d.strftime("%Y-%m-%d"))]
    out = []
    for t in tickers:
        px = pd.Series([100 * 1.001 ** i for i in range(len(days))])
        if split and split[0] == t and end >= split[1]:
            px = px / 2
        out.append(pd.DataFrame({"stock_id": t, "date": days, "open": px, "high": px, "low": px, "close": px,
                                 "adj_close": px, "volume": 1}))
    df = pd.concat(out, ignore_index=True)
    return df[df["date"] >= start].reset_index(drop=True)


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    e = db.get_engine(f"sqlite:///{tmp_path / 'web.sqlite'}")
    monkeypatch.setattr(us_daily, "tickers_to_track", lambda _: [*us_daily.BASE, EXTRA])
    return e


def closes(engine, ticker):
    p = db.us_prices
    df = db.read_df(engine, select(p.c.date, p.c.close).where(p.c.stock_id == ticker).order_by(p.c.date))
    return df.set_index("date")["close"]


def source(end, split=None, calls=None, skip=()):
    def fetch(tickers, start):
        if calls is not None:
            calls.append((tuple(tickers), start))
        return bars([t for t in tickers if t not in skip], start, end, split)
    return fetch


def test_split_refetches_the_whole_history(engine):
    split, calls = (EXTRA, "2026-12-16"), []
    for day in ("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"):
        assert us_daily.run(engine, (("a", source(day, split, calls)),), now(day)) == 0
    px = closes(engine, EXTRA)
    assert px.pct_change().abs().max() < 0.01  # 沒有一半舊比例、一半新比例
    assert px.iloc[-1] > px.rolling(20).mean().iloc[-1]  # 一直漲，不會說跌破 20 日線
    # 平常一天只抓一次；分割那天才多抓那一檔
    assert [c[0] for c in calls] == [(*us_daily.BASE, EXTRA)] * 3 + [(EXTRA,)] + [(*us_daily.BASE, EXTRA)]
    assert calls[3][1] < "2024-12-01"


def test_split_waits_when_the_history_cannot_be_fetched(engine):
    """整段抓不到就先不存那一檔：存進去會變成新舊比例混在一起，之後也看不出來。隔天再試。"""
    split = (EXTRA, "2026-12-16")
    assert us_daily.run(engine, (("a", source("2026-12-15", split)),), now("2026-12-15")) == 0
    good = source("2026-12-16", split)

    def broken(tickers, start):
        if len(tickers) == 1:
            raise RuntimeError(f"no data for {EXTRA}")
        return good(tickers, start)
    assert us_daily.run(engine, (("a", broken),), now("2026-12-16")) == 0
    assert closes(engine, EXTRA).index[-1] == "2026-12-15" and closes(engine, "QQQ").index[-1] == "2026-12-16"
    notes = db.get_kv(engine, "us_last_run")["notes"]
    assert any("1 檔" in n for n in notes) and EXTRA not in str(notes)
    assert us_daily.run(engine, (("a", source("2026-12-17", split)),), now("2026-12-17")) == 0
    px = closes(engine, EXTRA)
    assert px.index[-1] == "2026-12-17" and px.pct_change().abs().max() < 0.01


def test_missing_ticker_is_asked_from_the_next_source(engine):
    calls = []
    fetchers = (("a", source("2026-12-16", skip=(EXTRA,))), ("b", source("2026-12-16", calls=calls)))
    assert us_daily.run(engine, fetchers, now("2026-12-16")) == 0
    assert [c[0] for c in calls] == [(EXTRA,)]
    assert closes(engine, EXTRA).index[-1] == "2026-12-16"
    run = db.get_kv(engine, "us_last_run")
    assert run["source"] == "a" and run["notes"] == []


def test_still_missing_is_said_as_a_count(engine, capsys):
    def broken(tickers, start):
        print(f"{tickers} 重試")
        raise RuntimeError(f"no data for {tickers}")
    fetchers = (("a", source("2026-12-16", skip=(EXTRA, "SPY"))), ("b", broken))
    assert us_daily.run(engine, fetchers, now("2026-12-16")) == 0
    assert db.get_kv(engine, "us_last_run")["notes"] == ["SPY 沒抓到 2026-12-16 的資料", "持股有 1 檔沒抓到 2026-12-16 的資料"]
    assert EXTRA not in capsys.readouterr().out
    assert closes(engine, "QQQ").index[-1] == "2026-12-16"


def test_fallback_does_not_wait_longer_than_the_job(engine, monkeypatch):
    """兩個來源都不行：等待要遠少於 20 分鐘的上限，才來得及把原因存下來。"""
    import twswing.data.finmind as fm

    class Busy:
        status_code, text = 402, ""

        def get(self, *a, **k):
            return self
    slept, real = [], fm.FinMindClient
    monkeypatch.setattr(fm, "FinMindClient", lambda *a, **k: real(*a, session=Busy(), sleep=slept.append, **k))

    def down(tickers, start):
        raise RuntimeError("down")
    assert us_daily.run(engine, (("yfinance", down), ("FinMind", us_daily.fetch_finmind)), now("2026-12-16")) == 1
    assert 0 < sum(slept) <= 300


def panel(values):
    days = pd.bdate_range(end="2026-12-16", periods=len(values)).strftime("%Y-%m-%d")
    return pd.DataFrame({"QQQ": values}, index=days)


def test_since_is_unknown_when_the_turn_is_older_than_the_data():
    up = [100 * 1.001 ** i for i in range(500)]
    rows = us_daily.compute(panel(up))
    assert all(r["on"] and r["exposure"] == 1.0 and not r["detail"]["changed"] for r in rows)
    assert {r["detail"]["since"] for r in rows} == {None}
    # 一開始在均線附近、還看不出強弱：第一次表態也不算「轉強」的日子
    flat = us_daily.compute(panel([100.0] * 210 + [100 + 0.5 * i for i in range(100)]))
    assert flat[-1]["on"] and flat[-1]["detail"]["since"] is None


def test_since_is_the_day_of_a_real_turn():
    values = [100 * 0.999 ** i for i in range(300)] + [90 * 1.003 ** i for i in range(60)]
    px = panel(values)
    on = us_daily.band_trend(px["QQQ"])
    turn = on.index[on.diff() == 1][0]
    last = us_daily.compute(px)[-1]
    assert last["on"] and last["detail"]["since"] == turn
