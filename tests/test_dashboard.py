"""市場儀表板：用假資料算一遍，檢查每一塊都有、數字合理、能存進資料庫再由 API 讀出。"""
import json

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from synthetic import fake_stocks, market_prices
from twswing.web import api, dashboard, db


@pytest.fixture(scope="module")
def frames():
    mp = market_prices("2024-11-01")
    dates = sorted(mp.loc[mp.stock_id == "TAIEX", "date"].unique())
    fs = fake_stocks(dates, n=120)
    prices = pd.concat([mp, fs], ignore_index=True)
    rng = np.random.default_rng(1)
    ids = fs.stock_id.unique()
    inst = fs[fs.date >= dates[-60]][["stock_id", "date"]].copy()
    for c in ["foreign_net", "trust_net", "dealer_net"]:
        inst[c] = rng.normal(0, 1e5, len(inst)).astype(int)
    inds = ["半導體業", "電子零組件業", "航運業", "金融保險業", ""]
    stocks = pd.DataFrame({"stock_id": ids, "name": [f"S{i}" for i in ids], "market": "twse",
                           "industry": [inds[k % 5] for k in range(len(ids))], "is_common": True})
    rev = []
    for sid in ids:
        base = rng.uniform(1e8, 5e9)
        for k in range(26):
            y, m = 2024 + (10 + k) // 12, (10 + k) % 12 + 1
            rev.append({"stock_id": sid, "date": f"{y}-{m:02d}-01", "revenue_year": y, "revenue_month": m,
                        "revenue": base * (1 + 0.01 * k) * rng.uniform(0.8, 1.2)})
    rev = pd.DataFrame(rev)
    latest = rev["date"].max()
    rev.loc[rev["date"] == latest, "revenue_last_year"] = rev.loc[rev["date"] == latest, "revenue"] / 1.5
    us_dates = [d for d in dates if d >= dates[-300]]
    us = pd.concat([pd.DataFrame({"stock_id": t, "date": us_dates, "close": 100 * np.cumprod(1 + rng.normal(0, .01, len(us_dates))),
                                  "adj_close": np.nan}) for t in ("QQQ", "SPY")], ignore_index=True)
    us["adj_close"] = us["close"]
    idx = pd.DataFrame([{"date": d, "name": n, "close": 100 + i + k, "change_pct": 1.0}
                        for i, d in enumerate(dates[-30:]) for k, n in enumerate(["半導體類指數", "金融保險類指數", "發行量加權股價指數"])])
    actions = pd.DataFrame(columns=["stock_id", "date", "kind", "before_price", "after_price"])
    return dict(prices=prices, actions=actions, inst=inst, revenue=rev, stocks=stocks, us=us, indices=idx)


@pytest.fixture(scope="module")
def out(frames):
    return dashboard.clean(dashboard.compute(**frames))


def test_sections_present(out, frames):
    for k in ("taiex", "breadth", "regime", "turnover", "vol", "flows", "sectors", "sector_heat", "movers",
              "leaders", "revenue", "us", "indices"):
        assert k in out, k
    assert not any(k.endswith("_error") for k in out)
    assert out["date"] == frames["prices"]["date"].max()
    assert len(out["dates"]) == len(out["breadth"]["above50"]) == len(out["taiex"]["close"])


def test_numbers_make_sense(out):
    a50 = [x for x in out["breadth"]["above50"] if x is not None]
    assert a50 and all(0 <= x <= 100 for x in a50)
    assert out["revenue"]["median_yoy"] == pytest.approx(50.0, abs=0.1)  # 用交易所給的去年同月
    assert [x["name"] for x in out["indices"]] == ["半導體", "金融保險"]  # 只有類股指數
    assert out["indices"][0]["r5"] is not None
    json.dumps(out, allow_nan=False)  # Postgres 的 JSON 不收 NaN


def test_store_and_api(frames, tmp_path, monkeypatch):
    eng = db.get_engine(f"sqlite:///{tmp_path / 'w.sqlite'}")
    db.init_db(eng)
    monkeypatch.setattr(dashboard, "load", lambda engine, day=None: frames)
    dashboard.build_and_store(eng)
    monkeypatch.setattr(api, "_engine", eng)
    monkeypatch.setenv("API_KEY", "secret")
    c = TestClient(api.app)
    d = c.get("/api/dashboard", headers={"X-Api-Key": "secret"}).json()
    assert d["date"] == frames["prices"]["date"].max() and "computed_at" in d


def test_api_404_before_first_run(tmp_path, monkeypatch):
    eng = db.get_engine(f"sqlite:///{tmp_path / 'e.sqlite'}")
    db.init_db(eng)
    monkeypatch.setattr(api, "_engine", eng)
    monkeypatch.setenv("API_KEY", "secret")
    assert TestClient(api.app).get("/api/dashboard", headers={"X-Api-Key": "secret"}).status_code == 404


def test_old_table_gets_new_column(tmp_path):
    eng = db.get_engine(f"sqlite:///{tmp_path / 'old.sqlite'}")
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE month_revenue (stock_id TEXT, date TEXT, revenue_year INTEGER, "
                             "revenue_month INTEGER, revenue FLOAT, PRIMARY KEY (stock_id, date))")
    db.init_db(eng)
    db.upsert(eng, db.month_revenue, [{"stock_id": "1101", "date": "2026-12-01", "revenue_year": 2026,
                                       "revenue_month": 11, "revenue": 1.0, "revenue_last_year": 2.0}])
    assert db.read_df(eng, db.month_revenue.select())["revenue_last_year"].iloc[0] == 2.0


# ---------- 選股表、個股頁、自選股 ----------

def test_screener_rows(out, frames):
    scr = out["_screener"]
    assert scr["date"] == frames["prices"]["date"].max()
    from twswing.web.stockpage import screener_rows
    rows = {x["id"]: x for x in screener_rows(scr)}
    assert set(frames["stocks"]["stock_id"]) <= set(rows)
    assert rows["0050"]["etf"] and rows["0050"]["ind"] == "ETF"
    x = rows[frames["stocks"]["stock_id"].iloc[0]]
    for k in ("c", "r1", "r20", "h52", "d50", "rs", "to", "vol", "beta", "f5", "t5", "ts", "rv", "ry"):
        assert k in x, k
    rs = [v["rs"] for v in rows.values() if v["rs"] is not None]
    assert rs and min(rs) >= 0 and max(rs) <= 99
    assert all(v["h52"] is None or v["h52"] <= 0.001 for v in rows.values())
    assert x["ry"] == pytest.approx(50.0, abs=0.1)
    json.dumps(scr, allow_nan=False)


def test_screener_stock_and_watchlist_api(frames, tmp_path, monkeypatch):
    eng = db.get_engine(f"sqlite:///{tmp_path / 's.sqlite'}")
    db.init_db(eng)
    monkeypatch.setattr(dashboard, "load", lambda engine, day=None: frames)
    dashboard.build_and_store(eng)
    sid = frames["stocks"]["stock_id"].iloc[0]
    p = frames["prices"]
    keep = p[p.stock_id.isin([sid, "TAIEX"])]
    db.upsert(eng, db.prices, [{k: (None if pd.isna(v) else v) for k, v in row.items()}
                                for row in keep[["stock_id", "date", "open", "high", "low", "close", "volume",
                                                 "turnover"]].to_dict("records")])
    db.upsert(eng, db.stocks, frames["stocks"][frames["stocks"].stock_id == sid].to_dict("records"))
    db.upsert(eng, db.institutional, frames["inst"][frames["inst"].stock_id == sid].to_dict("records"))
    rv = frames["revenue"][frames["revenue"].stock_id == sid]
    db.upsert(eng, db.month_revenue, [{k: (None if pd.isna(v) else v) for k, v in row.items()}
                                      for row in rv.to_dict("records")])
    monkeypatch.setattr(api, "_engine", eng)
    monkeypatch.setenv("API_KEY", "secret")
    c = TestClient(api.app)
    h = {"X-Api-Key": "secret"}
    scr = c.get("/api/screener", headers=h).json()
    assert len(scr["data"]) >= frames["stocks"]["stock_id"].nunique()
    d = c.get(f"/api/stock/{sid}", headers=h).json()
    assert d["id"] == sid and d["metrics"]["id"] == sid
    assert 100 < len(d["bars"]) <= 250 and d["bars"][-1]["ma20"] is not None
    assert d["bars"][0]["rel"] == pytest.approx(100.0)
    assert d["flows"] and d["revenue"][-1]["yoy"] == pytest.approx(50.0, abs=0.1)
    assert all(x["ind"] == d["ind"] for x in d["peers"])
    assert "corr" in d["metrics"] and "credit_run" in d and "credit_chg5" in d
    assert c.get("/api/stock/9999", headers=h).status_code == 404
    assert c.get("/api/watchlist", headers=h).json() == {"ids": []}
    assert c.put("/api/watchlist", json={"ids": ["2330", " 2330", "00631l"]}, headers=h).json() == {
        "ids": ["2330", "00631L"]}
    assert c.get("/api/watchlist", headers=h).json()["ids"] == ["2330", "00631L"]
    # 自選股分組：舊的那組搬成「我的自選」，舊的 kv 不刪
    w = c.get("/api/watchlists", headers=h).json()
    assert w == {"lists": [{"name": "我的自選", "ids": ["2330", "00631L"]}]}
    w = c.put("/api/watchlists", json={"lists": [{"name": "我的自選", "ids": ["2330"]}, {"name": " ETF ", "ids": ["0050", "0050"]}]},
              headers=h).json()
    assert w["lists"][1] == {"name": "ETF", "ids": ["0050"]}
    assert c.get("/api/watchlist", headers=h).json()["ids"] == ["2330"]
    assert c.put("/api/watchlists", json={"lists": [{"name": "a", "ids": []}, {"name": "a", "ids": []}]}, headers=h).status_code == 422
    assert c.put("/api/watchlists", json={"lists": []}, headers=h).status_code == 422
def test_revenue_last_year_empty_column(frames):
    """欄位剛加上時整欄是 None（object），有的公司去年同月是 0：不能整塊算不出來。"""
    rev = frames["revenue"].copy()
    rev["revenue_last_year"] = None
    rev["revenue_last_year"] = rev["revenue_last_year"].astype(object)
    latest = rev["date"].max()
    rev.loc[rev.index[rev["date"] == latest][:3], "revenue_last_year"] = 0.0
    out = dashboard.compute(**{**frames, "revenue": rev})
    assert "revenue_error" not in out and out["revenue"]["with_yoy"] > 0


def test_pattern_status_and_biases_in_api(tmp_path, monkeypatch):
    """型態狀態換成四種（沒有觀察）：舊結果的 live／watch／out 或只有 kept 都換好；移除的型態和它們的組合不列，
    資料庫裡的舊資料列留著；已知偏差列在 backtest_meta。"""
    eng = db.get_engine(f"sqlite:///{tmp_path / 'p.sqlite'}")
    db.init_db(eng)
    best = {"in_sample": {"cagr": 0.1}, "out_of_sample": {"cagr": 0.05, "max_drawdown": -0.2}}
    bt = {"patterns": {"breakout": {"name": "新高突破", "kept": True, "best": best, "status": "live",
                                    "status_reasons": ["樣本內、兩種樣本外和成本壓力都過關"]},
                       "revenue": {"name": "月營收新高", "kept": False, "best": best, "status": "watch",
                                   "status_reasons": ["改過"]},
                       "old": {"name": "舊", "kept": True, "best": best},
                       "w": {"name": "觀察的", "kept": False, "best": best, "status": "watch"}},
          "portfolios": [{"id": "breakout", "name": "新高突破", "description": "只做「新高突破」型態，最多 5 檔，看大盤燈號",
                          "all": {"cagr": 0.28, "max_drawdown": -0.6568}},
                         {"id": "vcp", "name": "VCP 波動收縮突破", "description": "x", "all": {"cagr": 0.1}},
                         {"id": "hold_0050", "name": "0050 一直抱", "description": "基準", "all": {"cagr": 0.18}}],
          "known_biases": ["存活者偏差"]}
    db.set_kv(eng, "backtest", bt)
    db.upsert(eng, db.portfolios, [{"id": "vcp", "name": "VCP 波動收縮突破", "description": "x", "started_on": "2026-01-02",
                                    "state": {"sleeves": []}, "updated_on": "2026-12-10"}])
    monkeypatch.setattr(api, "_engine", eng)
    monkeypatch.setenv("API_KEY", "secret")
    c = TestClient(api.app)
    d = c.get("/api/portfolios", headers={"X-Api-Key": "secret"}).json()
    assert set(d["patterns"]) == {"breakout", "old"}  # revenue 移除、w 是舊的觀察 → 移除，都不列
    assert d["patterns"]["breakout"]["status"] == "paper" and d["patterns"]["old"]["status"] == "live"
    exp = d["patterns"]["breakout"]["experiment"]  # 第七輪 B1：期限改由 config/forward_windows.json 給（12 個月）
    assert {k: exp[k] for k in ("since", "until", "months")} == {"since": "2026-12-18", "until": "2027-12-17", "months": 12}
    assert exp["basis"] and not exp.get("fallback")
    assert {p["key"] for p in d["removed_patterns"]} == {"vcp", "pullback", "momentum", "revenue", "institutional"}
    port = {p["id"]: p for p in d["portfolios"]}
    assert set(port) == {"breakout", "hold_0050"}  # vcp 的資料列還在資料庫，但不列
    assert len(db.read_df(eng, select(db.portfolios))) == 1
    assert port["breakout"]["status"] == "paper" and port["hold_0050"]["status"] == "benchmark"
    assert port["breakout"]["description"] == ("只做「新高突破」型態，最多 5 檔，個股不看大盤燈號，只照型態自己的條件；"
                                               "單獨照做最大跌幅約 −66%")
    assert d["experiments"]["qld_vol"]["until"] == "2027-06-17"  # 6/18 美股休市（forward_windows.json）
    assert d["backtest_meta"]["known_biases"] == ["存活者偏差"]
    assert [(p["key"], p["status"]) for p in api.pattern_list(bt)] == [("breakout", "paper"), ("old", "live")]
    assert api.pattern_list({}) == []


def test_held_stock_from_removed_pattern_keeps_its_exit_ma(tmp_path):
    """手上照「上升趨勢拉回」買的股票：型態移除後，出場提醒還是用當時的 50 日線（不是預設 20 日）。"""
    eng = db.get_engine(f"sqlite:///{tmp_path / 't.sqlite'}")
    db.init_db(eng)
    db.upsert(eng, db.picks, [{"date": "2026-12-01", "stock_id": "1101", "kind": "stock", "pattern": "pullback",
                               "rank": 1, "close": 40.0, "stop": 37.0, "reason": "x"},
                              {"date": "2026-12-01", "stock_id": "2330", "kind": "stock", "pattern": "breakout",
                               "rank": 2, "close": 1000.0, "stop": 950.0, "reason": "y"}])
    h = pd.DataFrame([{"id": 1, "stock_id": "1101", "bought_on": "2026-12-02"},
                      {"id": 2, "stock_id": "2330", "bought_on": "2026-12-02"}])
    assert api.trail_days(eng, h) == {1: 50, 2: 50}
