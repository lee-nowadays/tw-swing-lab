"""用講的查數字（look.py）：和網站那幾頁同一份數字，只看不改。股票、帳戶、金額都是編的。"""

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import test_us_market as us
from synthetic import fake_revenue, fake_stocks
from test_paper_web import setup as paper_setup  # noqa: F401 用它跑好的模擬帳戶
from twswing.analysis import us_board
from twswing.data import us_universe as uni
from twswing.web import api, dashboard, db, money, us_market, voice

DAY = us.DAY


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    """台股一年半、美股整套，照每天更新那樣算好存進去。"""
    e = db.get_engine(f"sqlite:///{tmp_path_factory.mktemp('look') / 'web.sqlite'}")
    db.init_db(e)
    dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(end=DAY, periods=330)]
    px, rng = fake_stocks(dates, n=30), np.random.default_rng(3)
    for sid, start in (("TAIEX", 20000.0), ("0050", 100.0), ("00631L", 40.0)):
        c = start * np.exp(np.cumsum(rng.normal(0.0005, 0.01, len(dates))))
        px = pd.concat([px, pd.DataFrame({"stock_id": sid, "date": dates, "open": c, "high": c * 1.01, "low": c * 0.99, "close": c.round(2), "volume": 5_000_000,
                                          "turnover": 5_000_000_000})], ignore_index=True)
    ids = list(px.stock_id.unique())
    names = {"0050": "元大台灣50", "00631L": "元大台灣50正2", "TAIEX": "加權指數"}
    inst = px[px.date >= dates[-60]][["stock_id", "date"]].copy()
    for k in ("foreign_net", "trust_net", "dealer_net"):
        inst[k] = rng.normal(0, 1e5, len(inst)).astype(int)
    for table, df in ((db.prices, px), (db.institutional, inst), (db.month_revenue, fake_revenue([s for s in ids if s not in names], start="2025-01-01")),
                      (db.stocks, pd.DataFrame({"stock_id": ids, "name": [names.get(s, f"假股{s}") for s in ids], "market": "twse", "industry": "半導體業",
                                                "is_common": [s not in names for s in ids]}))):
        db.upsert(e, table, df.to_dict("records"), 500)
    dashboard.build_and_store(e)
    u = us.universe()
    b = us.bars([*uni.INDEXES, *(x["id"] for x in u), *uni.ETFS, *uni.ADRS])
    en = {x["id"]: x["en"] for x in u}
    us_market.save(e, b, us_board.compute(b, u, DAY, en), u, en, [], [], None, DAY)
    yield e, ids
    e.dispose()


@pytest.fixture()
def site(full, monkeypatch):
    monkeypatch.setattr(api, "_engine", full[0])
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    c = TestClient(api.app)
    return lambda path, status=200, **q: (lambda r: r.json() if r.status_code == status else pytest.fail(f"{r.status_code} {r.text}"))(c.get(f"/api/{path}", params=q))


def test_tw_stock_is_the_same_as_its_page(site, full):
    sid = next(s for s in full[1] if s not in ("0050", "00631L", "TAIEX"))
    page, x = site(f"stock/{sid}"), site("look/stock", q=f"假股{sid}")
    m = page["metrics"]
    assert x["stock"] == f"{sid} 假股{sid}" and x["currency"] == "台幣" and x["date"] == DAY and x["close"] == page["bars"][-1]["raw"]
    assert x["change_pct"] == {n: m[k] for k, n in (("r1", "1日"), ("r5", "5日"), ("r20", "20日"), ("r60", "60日"), ("r120", "120日"))}
    assert x["distance_pct"]["200日線乖離率"] == m["d200"] and len(x["closes"]) == 10 and list(x["closes"])[-1] == DAY
    assert x["近5日買賣超（億元）"]["外資"] == round(sum(f["f"] for f in page["flows"][-5:]), 2)
    assert x["revenue"]["yoy_pct"] == page["revenue"][-1]["yoy"] and "heard" not in x


def test_stock_by_a_spoken_name(site):
    x = site("look/stock", q="正二")
    assert x["stock"] == "00631L 元大台灣50正2" and "辨識為 00631L" in x["heard"] and "revenue" not in x
    assert "有好幾檔" in site("look/stock", 422, q="假股")["detail"]
    assert "查無「沒這檔」" in site("look/stock", 422, q="沒這檔")["detail"]


def test_numbers_of_another_day_are_not_mixed_in(site, full, monkeypatch):
    real = db.get_kv
    monkeypatch.setattr(db, "get_kv", lambda e, k, d=None: {**real(e, k, d), "date": "2026-01-02"} if k == "screener" else real(e, k, d))
    x = site("look/stock", q="0050")
    assert x["change_pct"] == {} and "漲跌幅和均線尚未更新" in x["missing"] and x["close"]


def test_us_stock_and_market(site):
    page, x = site("us/stock/VOO"), site("look/stock", q="voo")
    assert x["currency"] == "美元" and x["close"] == page["bars"][-1]["raw"] and x["change_pct"]["20日"] == page["metrics"]["r20"]
    d, m = site("us/dashboard"), site("look/us")
    assert m["date"] == DAY and [i["name"] for i in m["indexes"]][:2] == ["標普 500", "那斯達克"]
    assert m["indexes"][0]["1日"] == d["indexes"]["^GSPC"]["ret1"] and m["sp500"]["站上50日線的比例"] == d["breadth"]["above50"][-1]
    assert len(m["up"]) == 5 and m["up"][0]["pct"] == d["movers"]["up"][0]["ret"]
    assert [s["1日"] for s in m["sectors"]] == sorted((s["1日"] for s in m["sectors"]), reverse=True)


def test_answers_are_short(site):
    """放進對話裡的：不能把整頁（一檔就 250 天的圖）都倒進去。"""
    for path, q in (("look/stock", {"q": "0050"}), ("look/stock", {"q": "VOO"}), ("look/us", {}), ("look/paper", {}), ("look/sold", {}), ("look/worth", {})):
        assert len(str(site(path, **q))) < 6000, path


def test_paper(paper_setup, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api, "_engine", paper_setup[0])
    monkeypatch.delenv("API_KEY", raising=False)
    c = TestClient(api.app)
    page, x = c.get("/api/paper").json(), c.get("/api/look/paper").json()
    assert "模擬帳戶，不是你的持股" in x["note"] and [a["name"] for a in x["tw"]["accounts"]] == [a["name"] for a in page["accounts"]]
    one = next(a for a in x["tw"]["accounts"] if a["shown_first"])
    was = next(a for a in page["accounts"] if a["id"] == page["config"]["main"])
    assert one["return_pct"] == round(was["return"] * 100, 2) and one["now"] == round(was["equity"])
    assert "尚無美股模擬帳戶資料" in x["us"]["missing"]


@pytest.fixture()
def mine(tmp_path, monkeypatch):
    e = db.get_engine(f"sqlite:///{tmp_path / 'mine.sqlite'}")
    db.init_db(e)
    monkeypatch.setattr(api, "_engine", e)
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setattr(voice, "today", lambda: "2026-06-30")
    db.upsert(e, db.stocks, [{"stock_id": "9991", "name": "測試甲"}, {"stock_id": "9992", "name": "測試乙"}])
    yield e, TestClient(api.app)
    e.dispose()


def test_sold(mine, monkeypatch):
    e, c = mine
    t = {"shares": 10, "price": 5.0, "cost": 4.0, "bought_on": "2025-01-02", "fees": 1.0}
    with e.begin() as conn:
        for sid, day, pnl in (("9991", "2025-12-31", 99.0), ("9991", "2026-01-05", 100.5), ("9992", "2026-02-05", -40.0), ("9992", "2026-03-05", None), ("AAPL", "2026-03-06", 7.0),
                              ("9991", None, 1.0)):
            conn.execute(db.trades.insert().values(stock_id=sid, sold_on=day, pnl=pnl, **t))
    get = lambda **q: c.get("/api/look/sold", params=q).json()  # noqa: E731
    x = get()
    assert (x["since"], x["until"], x["count"]) == ("2026-01-01", "2026-06-30", 4) and "1 筆沒有賣出日期" in x["undated"]
    assert x["台股（台幣）"] == {"pnl": 60.5, "win": 1, "lose": 1, "unknown": 1} and x["美股（美元）"]["pnl"] == 7
    assert [r["sold_on"] for r in x["recent"]] == ["2026-03-06", "2026-03-05", "2026-02-05", "2026-01-05"]
    x = get(since="2025-01-01", q="測試甲")
    assert x["count"] == 2 and x["台股（台幣）"]["pnl"] == 199.5 and "美股（美元）" not in x
    for day, since in (("2026-01-02", "2025-01-01"), ("2026-03-31", "2025-01-01"), ("2026-04-01", "2026-01-01")):  # 剛過年：去年賣的也要看得到
        monkeypatch.setattr(voice, "today", lambda d=day: d)
        assert (get()["since"], get()["until"]) == (since, day)
    assert get(since="2026-01-01", until="2026-01-31")["count"] == 1  # 自己說了期間就照說的
    monkeypatch.setattr(voice, "today", lambda: "2026-06-30")
    assert get(since="2027-01-01")["detail"].startswith("開始日期不可晚於結束日期")
    assert c.get("/api/look/sold", params={"since": "昨天"}).status_code == 422
    with e.connect() as conn:
        assert len(conn.execute(select(db.trades)).all()) == 6


def test_net_worth(mine):
    e, c = mine
    get = lambda: c.get("/api/look/worth").json()  # noqa: E731
    assert "尚無紀錄" in get()["missing"]
    c.put("/api/money", json={"cash": [{"bank": "甲銀行", "amount": 5, "on": "2026-06-01"}], "loans": [], "rev": 0})
    note = lambda day, tw, debt: money.note_day(e, day, money.DayIn(tw=tw, us=10, cash=5, debt=debt, exposure=1, rev=1))  # noqa: E731
    note("2026-05-20", 100, 50)
    note("2026-06-20", 200, 40)
    note("2026-06-28", 300, 30)
    x = get()
    assert x["latest"] == {"day": "2026-06-28", "net": 285, "台股": 300, "美股": 10, "現金": 5, "信貸": 30}
    assert x["changes"] == {"7天前": {"day": "2026-06-20", "net": 175, "change": 110}, "30天前": {"day": "2026-05-20", "net": 65, "change": 220},
                            "從開始記": {"day": "2026-05-20", "net": 65, "change": 220}}
    assert "甲銀行" not in str(x) and "不等於投資損益" in x["note"]


def test_needs_key(mine, monkeypatch):
    monkeypatch.setenv("API_KEY", "k")
    for path in ("stock?q=0050", "us", "paper", "sold", "worth"):
        assert mine[1].get(f"/api/look/{path}").status_code == 401
        assert mine[1].post(f"/api/look/{path}").status_code in (401, 405)


def test_overnight_in_paper(mine, monkeypatch):
    """隔日沖三版：最近幾天選了什麼、為什麼；只讀，壞了不影響其他帳戶；新聞標題不放。"""
    from datetime import datetime, timezone
    from sqlalchemy import select
    from twswing.overnight import ai
    from twswing.web import look, overnight as ov, overnight_ai as oa
    e, c = mine
    empty = c.get("/api/look/paper").json()
    assert [x["name"] for x in empty["overnight"]] == [ov.registration(t)["name"] for t in (ov.MAIN, ov.VOTE, oa.AI)] and all(x["recent"] == [] for x in empty["overnight"])
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    sid = "9991"
    for tr in (ov.MAIN, ov.VOTE):
        db.set_kv(e, tr.kv, {"start": "2026-12-28"})
        ov.save_rows(e, ov.stamp([{"variant": "main", "date": "2026-12-28", "status": "bought", "stock_id": sid, "pred": .0123, "price_1324": 10.0, "buy": 10.1}], now, "x"), tr)
    db.set_kv(e, oa.AI.kv, {"start": "2026-12-28"})
    p = {"date": "2026-12-28", "status": "none", "stock_id": None, "price": None, "why": "扣掉成本不會賺", "recorded_at": "2026-12-28T04:54:36+00:00",
         "detail": {"at": "12:35", "cands": {"A": sid}, "votes": ["none", "A", "none"], "top3": [], "against": "可能錯過", "news": [{"title": "別人寫的標題", "source": "Yahoo 股市", "at": "x", "url": None}]}}
    with e.begin() as conn:
        conn.execute(db.overnight_ai_picks.insert().values(**p, prev_sha=None, sha=ai.chain(None, oa.record_of(p))))
    ov.save_rows(e, ov.stamp([{"variant": "main", "date": "2026-12-28", "status": "none", "reason": p["why"]}], now, "x"), oa.AI)
    before = {t.name: len(db.read_df(e, select(t))) for t in db.metadata.sorted_tables}
    r = c.get("/api/look/paper")
    a, b, d = r.json()["overnight"]
    assert a["recent"][0]["stock"].startswith(sid) and "1.23%" in a["recent"][0]["why"] and a["recent"][0]["buy"] == 10.1 and b["days"] == {"買進": 1}
    assert (d["recent"][0]["did"], d["recent"][0]["why"], d["recent"][0]["votes"], d["recent"][0]["saved_at"]) == ("不買進", p["why"], "AI 判斷 3 次，2 次一樣", "12:54")
    assert "別人寫的標題" not in r.text and len(r.text) < 6000
    assert before == {t.name: len(db.read_df(e, select(t))) for t in db.metadata.sorted_tables}  # 讀了不會多寫任何東西
    monkeypatch.setattr(look, "overnight_look", lambda e: 1 / 0)
    x = c.get("/api/look/paper").json()
    assert "隔日沖資料載入失敗" in x["overnight"]["missing"] and x["tw"] == empty["tw"]
