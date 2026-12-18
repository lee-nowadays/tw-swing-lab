import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from synthetic import fake_universe
from twswing.data.store import Store
from twswing.web import api, daily, db, paper


@pytest.fixture(scope="module")
def full_sqlite(tmp_path_factory):
    """假的完整資料庫（和 data/twswing.sqlite 同結構），日期到 2026-12-16。"""
    path = tmp_path_factory.mktemp("db") / "twswing.sqlite"
    prices, inst, rev, info = fake_universe(90, start="2024-01-01")
    store = Store(path)
    store.upsert("prices", prices[prices["stock_id"] != "00631L"])
    store.upsert("institutional", inst)
    store.upsert("month_revenue", rev)
    store.upsert("stocks", info.assign(market="twse", industry="半導體業", delisted_on=None)
                 [["stock_id", "name", "market", "industry", "delisted_on"]])
    store.close()
    return str(path)


@pytest.fixture(scope="module")
def engine(full_sqlite, tmp_path_factory):
    url = f"sqlite:///{tmp_path_factory.mktemp('web') / 'web.sqlite'}"
    eng = db.get_engine(url)
    daily.bootstrap(full_sqlite, engine=eng, until="2026-12-16")
    daily.compute_and_store(eng, "2026-12-15")
    daily.compute_and_store(eng, "2026-12-16")
    return eng


def test_bootstrap_loads_two_years(engine):
    p = db.read_df(engine, select(db.prices.c.date))
    assert p["date"].min() >= "2024-11-01"
    ids = set(db.read_df(engine, select(db.prices.c.stock_id).distinct())["stock_id"])
    assert {"TAIEX", "0050", "00631L"} <= ids


def test_daily_results(engine):
    md = db.read_df(engine, select(db.market_daily))
    assert list(md["date"]) == ["2026-12-15", "2026-12-16"]
    assert set(md["light"]) <= {"green", "yellow", "red"}
    picks = db.read_df(engine, select(db.picks).where(db.picks.c.date == "2026-12-16"))
    assert (picks["kind"] == "stock").sum() <= daily.MAX_STOCK_PICKS
    pf = db.read_df(engine, select(db.portfolios))
    assert (~pf["id"].str.startswith("paper")).sum() == 10
    eq = db.read_df(engine, select(db.portfolio_equity))
    assert eq.groupby("portfolio_id")["date"].max().eq("2026-12-16").all()


def test_rerun_same_day_is_idempotent(engine):
    before = len(db.read_df(engine, select(db.portfolio_equity)))
    daily.compute_and_store(engine, "2026-12-16")
    assert len(db.read_df(engine, select(db.portfolio_equity))) == before


@pytest.fixture()
def client(engine, monkeypatch):
    monkeypatch.setattr(api, "_engine", engine)
    monkeypatch.setenv("API_KEY", "secret")
    return TestClient(api.app)


def test_api_requires_key(client):
    assert client.get("/api/today").status_code == 401
    assert client.get("/api/health").status_code == 200


def test_render_without_key_is_closed(client, monkeypatch):
    monkeypatch.delenv("API_KEY")
    monkeypatch.setenv("RENDER", "true")
    assert client.get("/api/today").status_code == 503


def test_today_and_holdings(client):
    h = {"X-Api-Key": "secret"}
    t = client.get("/api/today", headers=h).json()
    assert t["ready"] and t["light"] in ("green", "yellow", "red")
    if t["light"] == "red":
        assert all(p["kind"] == "stock" for p in t["picks"])  # 紅燈不列 ETF，個股照自己的條件
    # 核心 ETF 永遠告訴前端該拿哪一檔和價錢（空手的人也知道要買什麼）
    assert t["core"]["target"] in ("0050", "00631L", None)
    assert set(t["core"]["prices"]) == {"0050", "00631L"}
    assert t["stale"] == (t["date"] < t["expected"])
    assert t["health"]["failed_at"] is None and "tw_holidays" in t["calendar"]
    sid = "1101"
    r = client.post("/api/holdings", headers=h, json={"stock_id": sid, "shares": 1000, "cost": 10, "stop": 1e6})
    hid = r.json()["id"]
    alerts = client.get("/api/today", headers=h).json()["alerts"]
    assert any(a["holding_id"] == hid and "停損" in a["messages"][0] for a in alerts)
    assert client.get("/api/holdings", headers=h).json()[0]["stock_id"] == sid
    client.put(f"/api/holdings/{hid}", headers=h, json={"stock_id": sid, "shares": 2000})
    assert client.get("/api/holdings", headers=h).json()[0]["shares"] == 2000
    client.delete(f"/api/holdings/{hid}", headers=h)
    assert client.get("/api/holdings", headers=h).json() == []


def test_details_endpoints(client):
    h = {"X-Api-Key": "secret"}
    pf = client.get("/api/portfolios", headers=h).json()
    assert len(pf["portfolios"]) >= 10
    d = client.get("/api/portfolios/etf", headers=h).json()
    assert d["equity"]
    c = client.get("/api/chart/1101", headers=h).json()
    assert c["bars"] and "ma20" in c["bars"][-1]
    assert client.get("/api/stocks?q=11", headers=h).json()
    assert client.get("/api/market", headers=h).json()


def test_stock_picks_when_patterns_kept(engine, monkeypatch, tmp_path):
    from twswing.sim.portfolios import StrategyConfig
    cfg = StrategyConfig.load()
    cfg.kept = ["momentum", "breakout", "pullback"]
    cfg.regime = cfg.regime.__class__(green_at=0, red_below=0)  # 燈號永遠綠，確定會選股
    from twswing.analysis.etf import EtfRule
    cfg.etf_rule = EtfRule("hold")
    path = tmp_path / "strategy.json"
    cfg.save(path)
    monkeypatch.setattr(daily, "CONFIG_PATH", path)
    market = daily.compute_and_store(engine, "2026-12-16")
    picks = db.read_df(engine, select(db.picks).where(db.picks.c.date == "2026-12-16"))
    assert market["light"] == "green"
    assert (picks["kind"] == "etf").sum() == 1
    stocks = picks[picks["kind"] == "stock"]
    assert 0 < len(stocks) <= 5
    assert (stocks["stop"] < stocks["close"]).all()


def test_mirror_matches_database(engine, monkeypatch, tmp_path):
    direct = daily.load_panel(engine, "2026-12-16")
    monkeypatch.setenv("MIRROR_DB", str(tmp_path / "mirror.sqlite"))
    mirrored = daily.load_panel(engine, "2026-12-16")
    pd.testing.assert_frame_equal(direct.close, mirrored.close)
    pd.testing.assert_frame_equal(direct.foreign_net, mirrored.foreign_net)
    # 第二次只會重抓最後一天
    mirror = db.get_engine(f"sqlite:///{tmp_path / 'mirror.sqlite'}")
    n = len(db.read_df(mirror, select(db.prices)))
    daily.load_panel(engine, "2026-12-16")
    assert len(db.read_df(mirror, select(db.prices))) == n


def test_failed_update_shows_on_today(client, engine, monkeypatch):
    h = {"X-Api-Key": "secret"}
    monkeypatch.setattr(db, "get_engine", lambda url=None: engine)
    try:
        raise RuntimeError("交易所連不上")
    except RuntimeError:
        daily.record_error("last_error")
    t = client.get("/api/today", headers=h).json()
    assert t["health"]["failed_at"]
    db.set_kv(engine, "last_error", {})


def test_holidays_saved_weekly(engine):
    from datetime import date

    class FakeHttp:
        calls = 0

        def json(self, url):
            FakeHttp.calls += 1
            return [{"Name": "開國紀念日", "Date": "1160101"}]

    db.set_kv(engine, "tw_holidays", {})
    daily.update_holidays(engine, date(2026, 12, 18), FakeHttp())
    saved = db.get_kv(engine, "tw_holidays")
    assert saved["days"] == ["2027-01-01"] and saved["fetched"] == "2026-12-18"
    n = FakeHttp.calls
    daily.update_holidays(engine, date(2026, 12, 20), FakeHttp())
    assert FakeHttp.calls == n  # 一週內不重抓


def test_etf_swap_alerts_both_ways(client, engine):
    h = {"X-Api-Key": "secret"}
    target = client.get("/api/today", headers=h).json()["core"]["target"]
    if target is None:
        return
    other = "0050" if target == "00631L" else "00631L"
    hid = client.post("/api/holdings", headers=h, json={"stock_id": other, "shares": 1000}).json()["id"]
    alerts = client.get("/api/today", headers=h).json()["alerts"]
    assert any(a["holding_id"] == hid and target in a["messages"][0] for a in alerts)
    client.delete(f"/api/holdings/{hid}", headers=h)


def test_partial_sell_records_trade(client):
    h = {"X-Api-Key": "secret"}
    hid = client.post("/api/holdings", headers=h, json={"stock_id": "2330", "shares": 1500, "cost": 100}).json()["id"]
    r = client.post(f"/api/holdings/{hid}/sell", headers=h, json={"shares": 500, "price": 110, "sold_on": "2026-12-17"}).json()
    assert r["left"] == 1000
    # 手續費 6 折：買 100*500*0.001425*0.6=42.75，賣 47.0；證交稅 110*500*0.003=165
    assert r["fees"] == pytest.approx(42.75 + 47.025 + 165, abs=0.02)
    assert r["pnl"] == pytest.approx(5000 - r["fees"], abs=0.02)
    rows = {x["id"]: x for x in client.get("/api/holdings", headers=h).json()}
    assert rows[hid]["shares"] == 1000
    assert client.post(f"/api/holdings/{hid}/sell", headers=h, json={"shares": 2000, "price": 110}).status_code == 422
    assert client.post(f"/api/holdings/{hid}/sell", headers=h, json={"shares": 1000, "price": 90}).json()["left"] == 0
    assert hid not in {x["id"] for x in client.get("/api/holdings", headers=h).json()}
    trades = client.get("/api/trades", headers=h).json()
    assert [t["shares"] for t in trades[:2]] == [1000, 500]
    # 記錯了刪掉：股數放回持倉，回傳當時的賺賠
    back = [client.delete(f"/api/trades/{t['id']}", headers=h).json() for t in trades[:2]]
    assert back[0]["pnl"] == trades[0]["pnl"] and back[0]["market"] == "tw"
    again = [x for x in client.get("/api/holdings", headers=h).json() if x["stock_id"] == "2330"]
    assert [x["shares"] for x in again] == [1500]
    client.delete(f"/api/holdings/{again[0]['id']}", headers=h)


def test_settings_round_trip(client):
    h = {"X-Api-Key": "secret"}
    assert client.get("/api/settings", headers=h).json()["fee_discount"] == 0.6
    body = {"capital": 1000000, "capital_us": None, "stage4": False, "fee_discount": 0.28,
            "core_swap": {"to": "0050", "amount": 150000, "day": "2026-12-18"}}
    assert client.put("/api/settings", headers=h, json=body).json()["capital"] == 1000000
    got = client.get("/api/settings", headers=h).json()
    assert got["stage4"] is False and got["core_swap"]["to"] == "0050"
    assert "stage4" in got["_stored"] and got["plan"] == "half"
    # 6 折填成 6 或 60 都當 0.6；不認得的配法擋掉
    assert client.put("/api/settings", headers=h, json={**body, "fee_discount": 6}).json()["fee_discount"] == 0.6
    assert client.put("/api/settings", headers=h, json={**body, "fee_discount": 60}).json()["fee_discount"] == 0.6
    assert client.put("/api/settings", headers=h, json={**body, "plan": "yolo"}).status_code == 422
    assert client.put("/api/settings", headers=h, json={**body, "plan": "stocks", "sleeve": "0050"}).json()["plan"] == "stocks"
    client.put("/api/settings", headers=h, json={})


def test_stop_alert_follows_ex_dividend():
    """停損價是買進那天的價格；除息後股價掉一截不算跌破。"""
    from twswing.web.api import adj_ratio
    c = pd.Series([95.0, 95.0, 96.0], index=pd.to_datetime(["2026-01-02", "2026-01-05", "2026-01-06"]))
    raw = pd.Series([100.0, 100.0, 96.0], index=c.index)  # 1/6 除息 5 元：還原價 96、實際價 96
    # 1/2 買在 100、停損 97：除息後相當於 97×0.95=92.15，收盤 96 沒有跌破
    stop_now = 97 * adj_ratio(c, raw, "2026-01-02") / (96 / 96)
    assert stop_now == pytest.approx(92.15)
    assert adj_ratio(c, raw, None) == pytest.approx(0.95)


# ---------- 模擬帳戶 ----------

def test_paper_accounts_run_every_day(engine):
    pf = db.read_df(engine, select(db.portfolios))
    acc = pf[pf["id"].str.startswith("paper1_")]
    assert sorted(acc["id"]) == sorted(f"paper1_{k}" for k in ("stocks", "half", "seventy", "all", "hold0050"))
    assert set(acc["started_on"]) == {"2026-12-15"} and set(acc["updated_on"]) == {"2026-12-16"}
    tr = db.read_df(engine, select(db.portfolio_trades).where(db.portfolio_trades.c.portfolio_id.like("paper1_%")))
    buys = tr[tr["side"] == "buy"]
    assert len(buys) and buys["date"].eq("2026-12-16").all()  # 12/15 收盤決定，12/16 開盤成交
    assert (buys["fee"] >= 20).all() and buys["sleeve"].notna().all() and buys["reason"].str.len().gt(0).all()


def test_paper_api(client):
    h = {"x-api-key": "secret"}
    d = client.get("/api/paper", headers=h).json()
    assert d["config"]["main"] == "half" and d["config"]["capital"] == 1_000_000  # 預設先顯示一半一半
    acc = {a["id"]: a for a in d["accounts"]}
    assert acc["hold0050"]["benchmark"] and acc["half"]["curve"][0]["date"] == "2026-12-15"
    assert abs(acc["half"]["curve"][0]["equity"] - 1_000_000) < 1
    det = d["detail"]["half"]
    assert det["positions"] and all(p["name"] and p["close"] for p in det["positions"])
    assert abs(sum(p["value"] for p in det["positions"]) + det["cash"] - det["equity"]) < 1
    assert det["fees_total"] > 0 and det["trades"][0]["name"]
    # 「策略回測」的 10 組不包含模擬帳戶
    assert not [p for p in client.get("/api/portfolios", headers=h).json()["portfolios"] if p["id"].startswith("paper")]


def test_paper_restart_and_main(client, engine):
    h = {"x-api-key": "secret"}
    assert client.put("/api/paper", headers=h, json={"main": "nope"}).status_code == 422
    assert client.put("/api/paper", headers=h, json={"capital": 50}).status_code == 422
    r = client.put("/api/paper", headers=h, json={"capital": 500_000, "main": "half"}).json()
    assert r == {"capital": 500_000, "main": "half", "round": 2}
    d = client.get("/api/paper", headers=h).json()
    assert d["config"]["restart_pending"] and all(a["equity"] is None for a in d["accounts"]) and d["detail"] == {}
    daily.compute_and_store(engine, "2026-12-16")
    d = client.get("/api/paper", headers=h).json()
    acc = {a["id"]: a for a in d["accounts"]}
    assert acc["half"]["started_on"] == "2026-12-16" and acc["half"]["equity"] == 500_000
    assert d["detail"]["half"]["orders"]  # 第一天收盤排好明天開盤的單
    assert not d["config"]["restart_pending"]
    # 舊的一輪留在資料庫
    assert len(db.read_df(engine, select(db.portfolios).where(db.portfolios.c.id.like("paper1_%")))) == 5
    paper.set_config(engine, main="stocks")
