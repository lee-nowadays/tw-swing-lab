import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from synthetic import fake_universe
from twswing.data.store import Store
from twswing.web import api, daily, db, paper, sources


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
    assert (~pf["id"].str.startswith("paper")).sum() == 5  # 第三輪移除五種型態後剩 5 組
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
    assert t["core"]["peak"]["price"] >= round(t["core"]["prices"]["0050"], 2) and t["core"]["peak"]["date"] <= t["date"]
    assert t["stale"] == (t["date"] < t["expected"])
    assert t["health"]["failed_at"] is None and "tw_holidays" in t["calendar"]
    sid = "1101"
    r = client.post("/api/holdings", headers=h, json={"stock_id": sid, "shares": 1000, "cost": 10, "stop": 1e6})
    hid = r.json()["id"]
    t = client.get("/api/today", headers=h).json()
    # 第七輪第二批：個股也不出賣出提醒（alerts 一律空），改成規則的狀態（holding_rules，只是資訊）
    assert t["alerts"] == []
    rule = next(r for r in t["holding_rules"] if r["holding_id"] == hid)
    assert "停損" in rule["lines"][0] and "已碰到" in rule["lines"][0] and "action" not in rule
    assert rule["note"] == "這是規則的狀態，不是對你真錢的建議。"
    assert not any("賣" in x for x in rule["lines"])
    assert client.get("/api/holdings", headers=h).json()[0]["stock_id"] == sid
    client.put(f"/api/holdings/{hid}", headers=h, json={"stock_id": sid, "shares": 2000})
    assert client.get("/api/holdings", headers=h).json()[0]["shares"] == 2000
    client.delete(f"/api/holdings/{hid}", headers=h)
    assert client.get("/api/holdings", headers=h).json() == []


def test_details_endpoints(client):
    h = {"X-Api-Key": "secret"}
    pf = client.get("/api/portfolios", headers=h).json()
    # results/backtest.json 可能還是舊的（10 組）：移除的型態組合不列
    assert {p["id"] for p in pf["portfolios"]} == {"etf", "core_satellite", "breakout", "hold_0050", "old_d6"}
    assert not set(pf["patterns"]) & {"vcp", "pullback", "momentum", "revenue", "institutional"}
    d = client.get("/api/portfolios/etf", headers=h).json()
    assert d["equity"]
    c = client.get("/api/chart/1101", headers=h).json()
    assert c["bars"] and "ma20" in c["bars"][-1]
    found = client.get("/api/stocks?q=11", headers=h).json()
    assert found
    # 輸入框選了代號就帶出最近收盤價（12/22 使用者：輸入框沒有方便的工具）
    assert all(x.get("close") is None or x["close"] > 0 for x in found)
    assert any(x.get("close") for x in found) and all("close_date" in x for x in found if x.get("close"))
    assert client.get("/api/market", headers=h).json()


def test_stock_picks_when_patterns_kept(engine, monkeypatch, tmp_path):
    import json as _json
    from twswing.analysis.patterns import PatternParams
    from twswing.sim.portfolios import StrategyConfig
    cfg = StrategyConfig.load()
    cfg.kept = ["breakout"]
    # 新高突破放寬一點（20 日新高、量不用放大），確定假資料最後一天有候選
    cfg.patterns = {"breakout": PatternParams.from_dict({"pattern": "breakout", "trail_ma": 50, "max_stop": 0.1,
                                                         "opts": {"n": 20, "vol": 1.0}})}
    cfg.regime = cfg.regime.__class__(green_at=0, red_below=0)  # 燈號永遠綠，確定會選股
    from twswing.analysis.etf import EtfRule
    cfg.etf_rule = EtfRule("hold")
    path = tmp_path / "strategy.json"
    cfg.save(path)
    # 舊設定檔還留著移除的型態（在 kept 裡、也有參數）：每天不算，候選只會是新高突破
    d = _json.loads(path.read_text(encoding="utf-8"))
    d["kept"] = ["momentum", "breakout", "pullback"]
    d["patterns"]["momentum"] = {"pattern": "momentum", "trail_ma": 50, "max_stop": 0.1, "opts": {"top": 0.95}}
    d["patterns"]["pullback"] = {"pattern": "pullback", "trail_ma": 50, "max_stop": 0.1,
                                 "opts": {"ma": 20, "tol": 0.03}}
    path.write_text(_json.dumps(d, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(daily, "CONFIG_PATH", path)
    market = daily.compute_and_store(engine, "2026-12-16")
    picks = db.read_df(engine, select(db.picks).where(db.picks.c.date == "2026-12-16"))
    assert market["light"] == "green"
    assert (picks["kind"] == "etf").sum() == 1
    stocks = picks[picks["kind"] == "stock"]
    assert 0 < len(stocks) <= 5
    assert (stocks["stop"] < stocks["close"]).all()
    assert set(stocks["pattern"]) == {"breakout"}
    # 12/23：全部候選另外存，網站列出的那幾檔標 listed
    allc = db.read_df(engine, select(db.candidates).where(db.candidates.c.date == "2026-12-16"))
    assert len(allc) >= len(stocks) and set(allc.loc[allc["listed"].astype(bool), "stock_id"]) == set(stocks["stock_id"])
    assert list(allc.sort_values("rank")["rank"]) == list(range(1, len(allc) + 1))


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


def test_no_alerts_for_real_money_etfs(client, engine):
    """協調者裁定（第七輪）：登記的 0050／00631L 不管規則進場、出場、第 1 題答了沒，都不發賣出提醒；
    /api/today 改帶 etf_rule（只是規則的狀態）。"""
    h = {"X-Api-Key": "secret"}
    today = client.get("/api/today", headers=h).json()
    rule = today["etf_rule"]
    assert rule["title"] == "ETF 換檔規則現在的狀態" and rule["note"] == "這是規則的狀態，不是對你真錢的建議。"
    assert "買" not in rule["line"] and "賣" not in rule["line"] and "換成" not in rule["line"]
    ids = [client.post("/api/holdings", headers=h, json={"stock_id": sid, "shares": 1000}).json()["id"]
           for sid in ("0050", "00631L")]
    t = client.get("/api/today", headers=h).json()
    assert t["alerts"] == []
    assert not any(r["holding_id"] in ids for r in t["holding_rules"])  # 0050／00631L 只看 etf_rule
    for hid in ids:
        client.delete(f"/api/holdings/{hid}", headers=h)


def test_today_carries_site_texts_and_q1(client):
    """api.today／site_state 的接線（審查 P7、P8、P9）：q1_mode 一定有，公告顯示中 q1_mode 一定是 wait，
    代定文字照 config/site_notice.json。"""
    h = {"X-Api-Key": "secret"}
    t = client.get("/api/today", headers=h).json()
    assert t["q1_mode"] in ("wait", "temporary_C") and t["q1"]["mode"] == t["q1_mode"]
    if t["notice"]:
        assert t["notice"]["data_paused"] is True and t["q1_mode"] == "wait"
    dec = t["decisions"]
    assert dec["short"] == "兩個 AI 審查角色代定，你回來可以改；這些都不是買賣建議。"
    assert "不對你的真錢做任何買賣" in dec["money"] and "00631L" not in dec["money"]  # 12/23：不在公開 repo 寫你的配置
    assert {x["key"] for x in dec["items"]} >= {"a1", "a3", "b1", "b6", "money"}
    assert client.get("/api/portfolios", headers=h).json()["decisions"]["short"] == dec["short"]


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


def test_holding_entries_transfer_and_adjust(client):
    """持倉明細：第一次加明細先記開帳（原本的數字留著）、轉入不填價格、自己調整成本、賣出也記一筆、刪掉賣出紀錄放回來。"""
    h = {"X-Api-Key": "secret"}
    hid = client.post("/api/holdings", headers=h, json={"stock_id": "2330", "shares": 1000, "cost": 100,
                                                         "bought_on": "2025-01-02"}).json()["id"]
    assert client.get(f"/api/holdings/{hid}/entries", headers=h).json()["entries"] == []
    r = client.post(f"/api/holdings/{hid}/entries", headers=h, json={"kind": "transfer_in", "date": "2025-06-01", "shares": 500}).json()
    assert [e["kind"] for e in r["entries"]] == ["open", "transfer_in"]
    assert r["entries"][0]["shares"] == 1000 and r["entries"][0]["price"] == 100
    assert r["summary"]["shares"] == 1500 and r["summary"]["cost_known"] is False
    row = next(x for x in client.get("/api/holdings", headers=h).json() if x["id"] == hid)
    assert row["shares"] == 1500 and row.get("cost") is None  # 算不出均價就是不知道：留著舊的，賺賠會拿 1000 股的均價算 1500 股
    r = client.post(f"/api/holdings/{hid}/entries", headers=h, json={"kind": "cost_adjust", "date": "2025-06-02", "price": 120}).json()
    row = next(x for x in client.get("/api/holdings", headers=h).json() if x["id"] == hid)
    assert row["shares"] == 1500 and row["cost"] == pytest.approx(120)
    # 編輯持倉時股數、成本不能直接改（從明細算）
    client.put(f"/api/holdings/{hid}", headers=h, json={"stock_id": "2330", "shares": 1, "cost": 1, "note": "x"})
    row = next(x for x in client.get("/api/holdings", headers=h).json() if x["id"] == hid)
    assert row["shares"] == 1500 and row["note"] == "x"
    # 賣出也記一筆明細；刪掉賣出紀錄就放回來
    client.post(f"/api/holdings/{hid}/sell", headers=h, json={"shares": 500, "price": 130, "sold_on": "2026-12-17"})
    r = client.get(f"/api/holdings/{hid}/entries", headers=h).json()
    assert r["entries"][-1]["kind"] == "sell" and r["summary"]["shares"] == 1000
    sell_entry = r["entries"][-1]["id"]
    assert client.delete(f"/api/holdings/{hid}/entries/{sell_entry}", headers=h).status_code == 422
    t = client.get("/api/trades", headers=h).json()[0]
    client.delete(f"/api/trades/{t['id']}", headers=h)
    r = client.get(f"/api/holdings/{hid}/entries", headers=h).json()
    assert r["summary"]["shares"] == 1500 and "sell" not in [e["kind"] for e in r["entries"]]
    # 算不通的不存：沒有股數就不能、種類不對 422
    assert client.post(f"/api/holdings/{hid}/entries", headers=h, json={"kind": "sell", "date": "2026-01-01", "shares": 1}).status_code == 422
    bad = client.post(f"/api/holdings/{hid}/entries", headers=h, json={"kind": "buy", "date": "2026-01-01", "shares": 0, "price": 1})
    assert bad.status_code == 422
    # 改一筆明細：開帳改成 1200 股
    op = next(e["id"] for e in r["entries"] if e["kind"] == "open")
    ed = client.put(f"/api/holdings/{hid}/entries/{op}", headers=h, json={"date": "2025-01-02", "shares": 1200, "price": 100}).json()
    assert ed["summary"]["shares"] == 1700
    assert client.put(f"/api/holdings/{hid}/entries/{op}", headers=h, json={"date": "2025-01-02", "shares": 0, "price": 100}).status_code == 422
    client.put(f"/api/holdings/{hid}/entries/{op}", headers=h, json={"date": "2025-01-02", "shares": 1000, "price": 100})
    # 刪掉轉入那筆：回到 1000 股
    tr = next(e["id"] for e in r["entries"] if e["kind"] == "transfer_in")
    assert client.delete(f"/api/holdings/{hid}/entries/{tr}", headers=h).json()["summary"]["shares"] == 1000
    client.delete(f"/api/holdings/{hid}", headers=h)
    assert client.get(f"/api/holdings/{hid}/entries", headers=h).status_code == 404


def test_match_holding_to_broker(client):
    """改成和券商一樣（12/24）：沒有明細直接改登記的數字；有明細就在最後記一筆，前面的不動，同一天再改不會多一筆。"""
    h = {"X-Api-Key": "secret"}
    hid = client.post("/api/holdings", headers=h, json={"stock_id": "2330", "shares": 1000, "cost": 100, "bought_on": "2025-01-02"}).json()["id"]
    row = lambda: next(x for x in client.get("/api/holdings", headers=h).json() if x["id"] == hid)  # noqa: E731
    put = lambda **b: client.put(f"/api/holdings/{hid}/match", headers=h, json=b)  # noqa: E731
    kinds = lambda: [(e["kind"], e["shares"], e["price"]) for e in client.get(f"/api/holdings/{hid}/entries", headers=h).json()["entries"]]  # noqa: E731
    assert put(shares=1050, cost=98.76, bought_on="2024-03-05").json()["entries"] == []
    assert (row()["shares"], row()["cost"], row()["bought_on"]) == (1050, 98.76, "2024-03-05")
    assert put(shares=1050, cost=98.76).status_code == 200 and row()["bought_on"] == "2024-03-05"  # 沒帶日期就不動日期
    assert put(shares=0, cost=1).status_code == 422
    client.post(f"/api/holdings/{hid}/entries", headers=h, json={"kind": "buy", "date": "2025-06-01", "shares": 950, "price": 110})
    before = kinds()
    # 數字沒變：不多記
    put(shares=2000, cost=row()["cost"])
    assert kinds() == before
    # 只有均價不同：調整成本；同一天再改，改同一筆；股數也不同變成對帳；再只改均價，股數留著
    put(shares=2000, cost=105.5)
    assert kinds() == before + [("cost_adjust", None, 105.5)]
    put(shares=2000, cost=105.6)
    assert kinds() == before + [("cost_adjust", None, 105.6)]
    put(shares=1900, cost=105.6)
    assert kinds() == before + [("match", 1900, 105.6)]
    put(shares=1900, cost=104)
    assert kinds() == before + [("match", 1900, 104.0)]
    assert (row()["shares"], row()["cost"]) == (1900, 104)
    # 有明細時均價要填；對帳不能從「加一筆」進來
    assert put(shares=1900).status_code == 422
    assert client.post(f"/api/holdings/{hid}/entries", headers=h, json={"kind": "match", "date": "2026-01-01", "shares": 1, "price": 1}).status_code == 422
    # 刪掉那筆：回到明細算的
    last = client.get(f"/api/holdings/{hid}/entries", headers=h).json()["entries"][-1]["id"]
    assert client.delete(f"/api/holdings/{hid}/entries/{last}", headers=h).json()["summary"]["shares"] == 2000
    client.delete(f"/api/holdings/{hid}", headers=h)
    assert put(shares=1, cost=1).status_code == 404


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
    # 「台股都登記完了」存得進去（第七輪）
    assert client.put("/api/settings", headers=h, json={**body, "holdings_done": True}).json()["holdings_done"] is True
    client.put("/api/settings", headers=h, json={})


# ---------- 模擬帳戶 ----------

def test_paper_accounts_run_every_day(engine):
    pf = db.read_df(engine, select(db.portfolios))
    acc = pf[pf["id"].str.startswith("paper1_")]
    assert sorted(acc["id"]) == sorted(f"paper1_{k}" for k in ("stocks", "half", "all", "early", "hold0050"))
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
    # 「策略回測」的模擬組合不包含模擬帳戶
    assert not [p for p in client.get("/api/portfolios", headers=h).json()["portfolios"] if p["id"].startswith("paper")]
    # 第七輪第二批：期限照 config/forward_windows.json（核心加衛星 12 個月），帳本切換日（修正版程式從開始那天就跑）
    assert acc["stocks"]["experiment"]["until"] == "2027-12-17" and acc["half"]["experiment"] is None
    assert acc["half"]["ledger"]["text"] == "從開始那天起就是修正後的算法和成本。"
    pf = client.get("/api/portfolios", headers=h).json()
    assert pf["research"] == [] and pf["experiments"]["breakout"]["until"] == "2027-12-17"


def test_forward_api(client):
    """前瞻檢查（第七輪第 10 項）：還沒有 results/forward_status.json 時是佔位，三個模擬實驗都有期限。"""
    f = client.get("/api/forward", headers={"x-api-key": "secret"}).json()
    assert [x["id"] for x in f["experiments"]] == ["breakout", "core_satellite", "qld_vol"]
    assert {x["until"] for x in f["experiments"]} == {"2027-12-17", "2027-06-17"}
    assert [x["id"] for x in f["rules"]] == ["etf", "qqq_200ma"] and f["start_text"] == "自動檢查還沒接上"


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
    # 舊的一輪留在資料庫（五個帳戶：七成跟規則、三成 0050 已拿掉；12/23 加跌深收復提早拿正二）
    assert len(db.read_df(engine, select(db.portfolios).where(db.portfolios.c.id.like("paper1_%")))) == 5
    paper.set_config(engine, main="stocks")


def test_paper_start_date_replays(engine, tmp_path):
    """使用者 12/22：模擬帳戶可以自己選從哪天開始、多少本金；下次每天更新從那天照規則重算到最新。"""
    eng = copy_engine(engine, tmp_path)
    import pytest as _pt
    with _pt.raises(ValueError):
        paper.set_config(eng, capital=300_000, start_on="2020-01-01", today="2026-12-16")
    with _pt.raises(ValueError):
        paper.set_config(eng, capital=300_000, start_on="2027-01-01", today="2026-12-16")
    cfg = paper.set_config(eng, capital=300_000, start_on="2026-11-02", today="2026-12-16")
    assert cfg["start_on"] == "2026-11-02" and cfg["capital"] == 300_000
    daily.compute_and_store(eng, "2026-12-16")
    v = paper.view(eng, 0.7)
    acc = {a["id"]: a for a in v["accounts"]}
    assert "2026-11-02" <= acc["half"]["started_on"] < "2026-11-10"
    assert len(acc["half"]["curve"]) > 10
    assert v["config"]["start_on"] == "2026-11-02"
    # 只改本金、不填日期：照舊從下次更新那天開始
    assert "start_on" not in paper.set_config(eng, capital=400_000)


# ---------- 漏跑保護、不完整日、資料新鮮度 ----------

NOW = __import__("datetime").datetime(2026, 12, 18, 11, 0, tzinfo=__import__("datetime").timezone.utc)  # 台北 19:00


def copy_engine(engine, tmp_path):
    """複製一份資料庫，跑每日更新不影響其他測試。"""
    import shutil
    dst = tmp_path / "copy.sqlite"
    shutil.copy(engine.url.database, dst)
    eng = db.get_engine(f"sqlite:///{dst}")
    db.set_kv(eng, "tw_holidays", {"days": [], "fetched": "2026-12-18"})  # 不連網抓休市日
    return eng


def fake_day(eng, day, base="2026-12-16", missing=()):
    """拿 base 那天的行情當樣子，造出 day 的行情（每天漲一點點）。"""
    p = db.read_df(eng, select(db.prices).where(db.prices.c.date == base))
    k = 1 + (pd.Timestamp(day) - pd.Timestamp(base)).days * 0.002
    for c in ("open", "high", "low", "close"):
        p[c] = (p[c] * k).round(2)
    p["date"] = day
    return sources.DayData(day, p, source="exchange", missing=list(missing))


class FakeFetch:
    def __init__(self, missing=None):
        self.calls, self.missing = [], missing or {}

    def __call__(self, eng, day, source, prev_day):
        self.calls.append((day, prev_day))
        return fake_day(eng, day, missing=self.missing.get(day, ()))


def accounts(eng) -> dict:
    """10 組組合和這一輪模擬帳戶：{id: (updated_on, state)}。"""
    pf = db.read_df(eng, select(db.portfolios))
    rnd = paper.get_config(eng)["round"]
    keep = ~pf["id"].str.startswith("paper") | pf["id"].str.startswith(f"paper{rnd}_")
    return {r["id"]: (r["updated_on"], json.dumps(r["state"], sort_keys=True))
            for r in pf[keep].to_dict("records")}


def market_days(eng) -> set:
    return set(db.read_df(eng, select(db.market_daily.c.date))["date"])


def test_latest_closes_keep_dates_for_reference_guard(engine):
    prev = daily.latest_closes(engine, "2026-12-18")
    d, c = prev["TAIEX"]
    assert d == "2026-12-16"
    q = pd.DataFrame([{"stock_id": "TAIEX", "date": "2026-12-18", "close": c * 1.02, "ref_price": c * 1.01}])
    assert sources.actions_from_ref(q, prev, "2026-12-17").empty  # 12/17 漏了：不拿 12/16 的收盤比
    assert len(sources.actions_from_ref(q, prev, "2026-12-16")) == 1


def test_run_fills_missed_days_then_skips(engine, tmp_path):
    eng = copy_engine(engine, tmp_path)
    assert {u for u, _ in accounts(eng).values()} == {"2026-12-16"}
    fetch = FakeFetch()
    assert daily.run(engine=eng, fetch=fetch, side_jobs=False, now=NOW) == 0
    assert fetch.calls == [("2026-12-17", "2026-12-16"), ("2026-12-18", "2026-12-17")]  # 先補 12/17
    assert {"2026-12-17", "2026-12-18"} <= market_days(eng)
    assert {u for u, _ in accounts(eng).values()} == {"2026-12-18"}
    lr = db.get_kv(eng, "last_run")
    assert lr["complete"] and lr["days"] == ["2026-12-17", "2026-12-18"] and lr["date"] == "2026-12-18"
    f = db.get_kv(eng, "freshness")
    assert f["expected"] == "2026-12-17"  # 台北 19:00，還不算應該要有今天
    assert f["complete"] and f["incomplete_days"] == []
    assert f["datasets"]["prices"]["date"] == "2026-12-18" and f["datasets"]["prices"]["rows"] > 50
    assert f["datasets"]["revenue"]["month"] and f["datasets"]["credit"] is None
    # 備援時段：今天已經完整跑過，直接結束
    again = FakeFetch()
    assert daily.run(engine=eng, fetch=again, side_jobs=False, now=NOW) == 0
    assert again.calls == []
    # 手動指定日期照跑
    assert daily.run("2026-12-18", engine=eng, fetch=again, side_jobs=False, now=NOW) == 0
    assert [c[0] for c in again.calls] == ["2026-12-18"]


def test_late_run_counts_as_the_night_before(engine, tmp_path, monkeypatch):
    """GitHub 過了午夜才跑（12/19 01:28）：補的是 12/18，算完整；注意股名單每次執行都會看。"""
    from datetime import datetime, timedelta, timezone
    eng = copy_engine(engine, tmp_path)
    seen = []
    monkeypatch.setattr(daily, "update_attention", lambda e, hol, http=None: seen.append(daily.last_market_day(e)))
    late = datetime(2026, 12, 19, 1, 28, tzinfo=timezone(timedelta(hours=8)))
    fetch = FakeFetch()
    monkeypatch.setattr(daily, "_push", lambda *a: pytest.fail("半夜不推播"))
    monkeypatch.setattr(sources.Http, "json", lambda self, url: (_ for _ in ()).throw(RuntimeError("測試不連網")))
    assert daily.run(engine=eng, fetch=fetch, now=late) in (0, 1)  # 其他附帶步驟沒網路，會記成錯誤
    assert [c[0] for c in fetch.calls] == ["2026-12-17", "2026-12-18"]
    assert db.get_kv(eng, "last_run")["date"] == "2026-12-18"
    assert seen == ["2026-12-18"]
    db.set_kv(eng, "last_run", {**db.get_kv(eng, "last_run"), "complete": True})
    again = FakeFetch()
    assert daily.run(engine=eng, fetch=again, now=late) == 0
    assert again.calls == [] and seen == ["2026-12-18"] * 2  # 已完整更新：不重跑，名單還是看一次


def test_attention_status_on_picks_and_stock_page(engine, tmp_path, monkeypatch):
    from twswing.web import attention
    eng = copy_engine(engine, tmp_path)
    ids = list(db.read_df(eng, select(db.stocks.c.stock_id).where(db.stocks.c.is_common)
                          .order_by(db.stocks.c.stock_id))["stock_id"][:2])
    with eng.begin() as conn:
        conn.execute(db.picks.delete().where(db.picks.c.date == "2026-12-16"))
    base = {"date": "2026-12-16", "kind": "stock", "pattern": "breakout", "close": 10.0, "stop": 9.0, "reason": "x"}
    db.upsert(eng, db.picks, [{**base, "stock_id": s, "rank": k} for k, s in enumerate(ids, 1)])
    monkeypatch.setattr(api, "_engine", eng)
    monkeypatch.setenv("API_KEY", "secret")
    c, h = TestClient(api.app), {"X-Api-Key": "secret"}

    def got():
        t = {p["stock_id"]: p for p in c.get("/api/today", headers=h).json()["picks"] if p["kind"] == "stock"}
        out = [(t[s]["attention_status"], t[s]["attention"]) for s in ids]
        page = c.get(f"/api/stock/{ids[0]}", headers=h)
        if page.status_code == 200:
            assert (page.json()["attention_status"], page.json()["attention"]) == out[0]
        return out
    assert got() == [("unknown", attention.UNKNOWN_TEXT)] * 2  # 沒抓過名單：不知道，不是沒有
    lists = {n: {} for n in attention.LISTS}
    lists["twse_notice"] = {ids[0]: {"kind": "notice", "until": None, "text": "x"}}
    at = "2026-12-16T22:00:00+08:00"
    db.set_kv(eng, attention.KV_KEY, {"date": "2026-12-16", "lists": lists, "got": {n: at for n in lists}})
    a, b = got()
    assert a[0] == "listed" and a[1].startswith("注意股") and b == ("clear", None)


def test_incomplete_day_holds_accounts_until_filled(engine, tmp_path):
    eng = copy_engine(engine, tmp_path)
    before = accounts(eng)
    fetch = FakeFetch(missing={"2026-12-17": ["上櫃行情"]})
    assert daily.run("2026-12-17", engine=eng, fetch=fetch, side_jobs=False, now=NOW) == 0
    assert "2026-12-17" in market_days(eng)  # 燈號照算
    assert accounts(eng) == before  # 模擬帳戶和 10 組組合不往前跑，單留著
    assert daily.get_incomplete(eng) == {"2026-12-17": ["上櫃行情沒抓到"]}
    assert db.get_kv(eng, "last_run")["complete"] is False
    assert db.get_kv(eng, "freshness")["complete"] is False
    assert not daily.already_done(eng, "2026-12-17")
    # 下次（補齊了）：先重抓 12/17，再跑 12/18，帳戶一起往前
    fetch = FakeFetch()
    assert daily.run(engine=eng, fetch=fetch, side_jobs=False, now=NOW) == 0
    assert [c[0] for c in fetch.calls] == ["2026-12-17", "2026-12-18"]
    assert daily.get_incomplete(eng) == {}
    assert {u for u, _ in accounts(eng).values()} == {"2026-12-18"}


def test_account_failure_does_not_stop_update(engine, tmp_path, monkeypatch):
    eng = copy_engine(engine, tmp_path)

    def boom(*a, **k):
        raise RuntimeError("模擬帳戶壞掉")

    monkeypatch.setattr(daily.paper_account, "step", boom)
    assert daily.run("2026-12-17", engine=eng, fetch=FakeFetch(), side_jobs=False, now=NOW) == 1  # 讓 workflow 變紅
    assert "2026-12-17" in market_days(eng)
    lr = db.get_kv(eng, "last_run")
    assert lr["date"] == "2026-12-17" and not lr["complete"] and "模擬帳戶壞掉" in lr["errors"][0]
    assert "模擬帳戶壞掉" in db.get_kv(eng, "paper_error")["error"]
    ups = {pid: u for pid, (u, _) in accounts(eng).items() if not pid.startswith("paper")}
    assert set(ups.values()) == {"2026-12-17"}  # 10 組組合照樣往前


def test_freshness_api(client, engine, monkeypatch):
    h = {"X-Api-Key": "secret"}
    assert client.get("/api/freshness").status_code == 401
    db.set_kv(engine, "freshness", None)
    f = client.get("/api/freshness", headers=h).json()
    assert f["stale"] and f["expected"] and set(f["datasets"]) == set(api.DATASETS)
    from datetime import datetime, timedelta, timezone
    done = datetime(2026, 12, 16, 21, 0, tzinfo=timezone(timedelta(hours=8)))
    daily.save_freshness(engine, set(), {}, [], [], now=done)
    monkeypatch.setattr(api, "expected_tw_day", lambda hol: "2026-12-16")
    f = client.get("/api/freshness", headers=h).json()
    assert f["datasets"]["prices"]["date"] == "2026-12-16" and f["complete"] is True
    assert not f["stale"] and f["missing_days"] == [] and f["notes"] == []
    # 12/25 凌晨：隔天的更新整天沒跑，存著的 complete 還是 True，但不能看起來是好的
    monkeypatch.setattr(api, "expected_tw_day", lambda hol: "2026-12-18")
    late = client.get("/api/freshness", headers=h).json()
    assert late["stale"] and late["complete"] is False and late["incomplete_days"] == []
    assert late["missing_days"] == ["2026-12-17", "2026-12-18"] and "2026-12-18" in late["notes"][0]
    assert db.get_kv(engine, "freshness")["complete"] is True  # 只改回覆，不改資料庫
    assert f["datasets"]["institutional"]["rows"] > 0 and f["datasets"]["us"] is None


def test_etf_lookthrough_estimates_0050_from_market_cap(client, engine):
    """ETF 成分透視（12/23）：還沒存已發行股數時是空的；存了之後 0050 是市值前幾大、00631L 槓桿 2。"""
    from twswing.web import etfthrough
    h = {"x-api-key": "secret"}
    assert client.get("/api/etf-lookthrough", headers=h).json()["etfs"] == {}
    px = db.read_df(engine, select(db.prices.c.stock_id).where(db.prices.c.date == "2026-12-16"))
    ids = [s for s in px["stock_id"] if etfthrough.is_common(s)][:5]
    db.set_kv(engine, etfthrough.KV, {"at": "2026-12-16T10:00:00+00:00", "shares": {s: 1e9 for s in ids}})
    r = client.get("/api/etf-lookthrough", headers=h).json()
    hold = r["etfs"]["0050"]["holdings"]
    assert {x["id"] for x in hold} == set(ids) and abs(sum(x["w"] for x in hold) - 1) < 1e-3
    assert r["etfs"]["00631L"]["leverage"] == 2.0 and r["date"] == "2026-12-16"
    db.set_kv(engine, etfthrough.KV, None)


def test_peak_0050_after_split(tmp_path):
    """資產頁的風險線從最高點往下算：分割前的 200 元還原成 50 元，不能拿來當最高點；還沒到的分割、之後的日子不算。"""
    e = db.get_engine(f"sqlite:///{tmp_path / 'p.sqlite'}")
    db.metadata.create_all(e)
    assert api.peak_0050(e, "2026-01-08") is None
    px = [("2026-01-05", 200.0), ("2026-01-06", 55.0), ("2026-01-07", 60.0), ("2026-01-08", 48.0), ("2026-01-09", 99.0)]
    with e.begin() as c:
        c.execute(db.prices.insert(), [{"date": d, "stock_id": "0050", "open": x, "high": x, "low": x, "close": x, "volume": 1} for d, x in px])
        c.execute(db.corporate_actions.insert(), [
            {"date": "2026-01-06", "stock_id": "0050", "kind": "split", "before_price": 200.0, "after_price": 50.0},
            {"date": "2026-02-01", "stock_id": "0050", "kind": "split", "before_price": 48.0, "after_price": 12.0}])
    assert api.peak_0050(e, "2026-01-08") == {"price": 60.0, "date": "2026-01-07"}
