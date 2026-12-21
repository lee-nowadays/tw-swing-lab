from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from twswing.data.us import nyse_open
from twswing.web import api, db, us_daily

SESSION = "2026-12-16"


def fake_bars(tickers, start, end=SESSION, crash=True):
    """QQQ 先漲一年多、最後兩個月大跌（燈號會從亮轉暗）；其他代號跟著 QQQ 走。"""
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-06-03", end) if nyse_open(d.strftime("%Y-%m-%d"))]
    rng = np.random.default_rng(1)
    r = rng.normal(0.0008, 0.01, len(days))
    if crash:
        r[-45:] = -0.006
    qqq = 400 * np.cumprod(1 + r)
    out = []
    for t in tickers:
        lev = {"QLD": 2, "TQQQ": 3}.get(t, 1)
        px = 100 * np.cumprod(1 + lev * r) if t != "QQQ" else qqq
        out.append(pd.DataFrame({"stock_id": t, "date": days, "open": px, "high": px * 1.01, "low": px * 0.99,
                                 "close": px, "adj_close": px, "volume": 1000}))
    df = pd.concat(out, ignore_index=True)
    return df[df["date"] >= start].reset_index(drop=True)


@pytest.fixture()
def engine(tmp_path):
    return db.get_engine(f"sqlite:///{tmp_path / 'web.sqlite'}")


NOW = datetime(2026, 12, 16, 23, 0, tzinfo=timezone.utc)  # 美東 18:00


def test_last_session():
    assert us_daily.last_session(NOW) == "2026-12-16"
    assert us_daily.last_session(datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)) == "2026-12-15"
    assert us_daily.last_session(datetime(2026, 12, 26, 23, 0, tzinfo=timezone.utc)) == "2026-12-24"  # 聖誕節、週六


def test_band_trend_hysteresis():
    p = pd.Series([100.0] * 200 + [102, 100.5, 99.5, 98.5, 99.5, 101.5])
    s = us_daily.band_trend(p)
    # 站上 1% 才亮，掉到 -1% 以下才暗，中間維持
    assert list(s.iloc[200:]) == [1, 1, 1, 0, 0, 1]
    assert s.iloc[:199].eq(0).all()


def test_run_with_fallback_and_alerts(engine, monkeypatch):
    calls = []

    def broken(tickers, start):
        calls.append("yf")
        raise RuntimeError("429 Too Many Requests")

    def ok(tickers, start):
        calls.append(("fm", tuple(tickers), start))
        return fake_bars(tickers, start)

    assert us_daily.run(engine, fetchers=(("yfinance", broken), ("FinMind", ok)), now=NOW) == 0
    assert calls[0] == "yf" and calls[1][1] == ("QQQ", "SPY", "QLD", "TQQQ")
    md = db.read_df(engine, select(db.us_daily).order_by(db.us_daily.c.date))
    assert md["date"].iloc[-1] == SESSION
    assert 0 < len(md) <= us_daily.HISTORY_DAYS
    last = md.iloc[-1]
    assert not last["on"] and last["exposure"] == 0
    assert "放現金" in last["detail"]["summary"]
    assert md["on"].any()  # 大跌前是亮的
    assert db.get_kv(engine, "us_last_run")["source"] == "FinMind"

    # 第二次只從最後一天往前 10 天抓，重跑結果一樣
    calls.clear()
    us_daily.run(engine, fetchers=(("yfinance", ok),), now=NOW)
    assert calls[0][2] == "2026-12-06"
    assert len(db.read_df(engine, select(db.us_daily))) == len(md)

    monkeypatch.setattr(api, "_engine", engine)
    monkeypatch.setenv("API_KEY", "k")
    c = TestClient(api.app)
    h = {"X-Api-Key": "k"}
    t = c.get("/api/today", headers=h).json()
    assert t["ready"] is False  # 台股還沒資料，美股照樣顯示
    assert t["us"]["date"] == SESSION and t["us"]["on"] is False and t["us"]["detail"]["dist"] < 0

    # 美股持倉：代號轉大寫；QQQ 在燈號轉弱時只顯示規則的狀態（第七輪第二批：不出賣出提醒）
    hid = c.post("/api/holdings", headers=h, json={"stock_id": "qqq", "shares": 10, "cost": 300}).json()["id"]
    rows = c.get("/api/holdings", headers=h).json()
    assert rows[0]["stock_id"] == "QQQ" and rows[0]["market"] == "us" and rows[0]["close"] > 0
    assert rows[0]["name"].startswith("Invesco")
    t = c.get("/api/today", headers=h).json()
    assert t["alerts"] == []
    rule = next(r for r in t["holding_rules"] if r["holding_id"] == hid)
    assert "200 日線" in rule["lines"][0] and "放現金狀態" in rule["lines"][0] and "賣" not in rule["lines"][0]
    assert "買" not in t["us"]["summary"] and "賣" not in t["us"]["summary"]

    # 其他美股：停損與 20 日線，下一次更新才開始抓
    c.post("/api/holdings", headers=h, json={"stock_id": "AAPL", "shares": 5, "cost": 100, "stop": 1e9})
    assert "AAPL" in us_daily.tickers_to_track(engine)
    us_daily.run(engine, fetchers=(("yfinance", ok),), now=NOW)
    t = c.get("/api/today", headers=h).json()
    assert t["alerts"] == []
    assert any(r["stock_id"] == "AAPL" and "停損" in r["lines"][0] for r in t["holding_rules"])

    d = c.get("/api/us", headers=h).json()
    assert d["date"] == SESSION and d["today"]["qqq_200ma"] == 0
    assert set(d["today"]) == {"qqq_200ma", "qld_vol"}  # TQQQ 波動度版移除：每天不算
    assert set(md.iloc[-1]["detail"]["alternatives"]) == {"QLD"}
    st = {s["id"]: s for s in d["backtest"]["strategies"]}
    assert len(st) == 5  # 研究頁還留 TQQQ 那一行歷史數字，標「已移除，只留對照」
    assert st["tqqq_vol"]["status"] == "removed" and "只留對照" in st["tqqq_vol"]["removed_note"]
    # 期限照 config/forward_windows.json（QLD 照原登記：2027-06-18 美股休市，取 6/17）
    assert st["qld_vol"]["status"] == "paper" and st["qld_vol"]["experiment"]["until"] == "2027-06-17"
    assert "沒有含成本的模擬帳戶" in st["qld_vol"]["note"]
    assert st["qqq_200ma"]["status"] == "live" and st["qqq_200ma"]["confirm"] == "待你確認有沒有照做"
    assert st["spy_bh"]["status"] == "benchmark"
    assert [r["id"] for r in d["research"]] == ["u1"] and d["research"][0]["text"].startswith("研究中，1 月跑")
    assert d["history"][-1]["ma200"] > d["history"][-1]["qqq"]
    ch = c.get("/api/chart/qqq", headers=h).json()
    assert ch["stock_id"] == "QQQ" and "ma20" in ch["bars"][-1]
    assert c.get("/api/stocks?q=TQ", headers=h).json()[0]["stock_id"] == "TQQQ"


def test_no_data_keeps_database(engine):
    assert us_daily.run(engine, fetchers=(("yfinance", lambda t, s: pd.DataFrame()),), now=NOW) == 1
    assert db.get_kv(engine, "us_last_check")["status"] == "no_data"


def test_stale_source_is_used_when_nothing_newer(engine):
    old = lambda t, s: fake_bars(t, s, end="2026-12-15")  # noqa: E731
    assert us_daily.run(engine, fetchers=(("yfinance", old),), now=NOW) == 0
    assert db.read_df(engine, select(db.us_daily.c.date))["date"].max() == "2026-12-15"


def test_vol_target_steps():
    p = pd.Series(100 * np.cumprod(1 + np.full(300, 0.002) + np.tile([0.01, -0.01], 150)))
    w = us_daily.vol_target(p, 3)
    assert set(w.unique()) <= {0, 0.25, 0.5, 0.75, 1.0}
    assert w.iloc[-1] > 0
