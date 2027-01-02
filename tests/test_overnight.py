"""隔日沖紙上記錄：規則沒被改、算帳、從頭到尾跑好幾天（假資料、不連網）。"""

import hashlib
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select, update

from twswing.overnight import book, features, rules
from twswing.overnight.lock import current as current_lock
from twswing.overnight.model import MODEL_PATH, REGISTRATION_PATH, Model
from twswing.web import db
from twswing.web import overnight as ov

ROOT = Path(__file__).resolve().parents[1]
TPE = timezone(timedelta(hours=8))
HOLIDAYS = {"2027-01-01"}


# ---------- 寫死的東西 ----------

def test_registration_and_model_are_frozen():
    """第一筆之後不能再改規則和模型。這裡不過＝有人改了，不是改測試就好。"""
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
    assert sha(MODEL_PATH) == "be1db4932b36043b698d44beb5662b1416e1889a74fac68b68a6d19edf039c95"
    assert sha(REGISTRATION_PATH) == "4dfc34a64c8299ea50ef8d63fd824390a8ccb3dc917ca6e93f5fba23ea31f5a1"
    reg = ov.registration()
    assert reg["model_sha256"] == sha(MODEL_PATH)
    assert reg["rule"]["min_adv20"] == features.POOL and reg["rule"]["min_pred"] == 0.007
    assert reg["rule"]["cutoff"] == "13:24" and features.CUTOFF == 1325


def test_model_file_is_plain_numbers():
    m = Model.load(sha=ov.registration()["model_sha256"])
    assert m.meta["data_to"] == "2026-12-22" and len(m.x_names) == 87 and m.x_names[-len(m.g_names):] == m.g_names
    assert all(v.dtype != object for v in m.a.values())
    X = np.random.default_rng(0).normal(0, .1, (50, 87))
    X[::7, ::3] = np.nan
    out = m.tree(X)
    # 一列一列照樹走，和向量算的一樣
    a = m.a
    for i in (0, 7, 13):
        s = float(a["baseline"])
        for k in a["roots"]:
            while not a["is_leaf"][k]:
                x = X[i, a["feature"][k]]
                k = a["left"][k] if (a["missing_left"][k] if np.isnan(x) else x <= a["threshold"][k]) else a["right"][k]
            s += a["value"][k]
        assert out[i] == pytest.approx(s, abs=1e-15)
    with pytest.raises(RuntimeError):
        Model.load(sha="0" * 64)


# ---------- 算帳 ----------

def px(rows, sid="1234"):
    return pd.DataFrame([{"stock_id": sid, "date": d, "open": o, "close": c} for d, o, c in rows])


NO_CA = pd.DataFrame(columns=["stock_id", "date", "kind", "before_price", "after_price"])


def test_sell_next_open_and_limit_down():
    s = book.sell(px([("2026-12-28", 99, 100), ("2026-12-29", 101, 95)]), NO_CA, "2026-12-28", 100)
    assert (s.date, s.price, s.at) == ("2026-12-29", 101, "open") and s.gross == pytest.approx(.01)
    # 開盤跌停：收盤打開就收盤賣
    s = book.sell(px([("2026-12-28", 99, 100), ("2026-12-29", 90, 92)]), NO_CA, "2026-12-28", 100)
    assert (s.date, s.price, s.at) == ("2026-12-29", 92, "close")
    # 整天跌停：下一天再賣；資料還沒到就還沒結算
    d = [("2026-12-28", 99, 100), ("2026-12-29", 90, 90)]
    assert book.sell(px(d), NO_CA, "2026-12-28", 100) is None
    s = book.sell(px(d + [("2026-12-30", 85, 88)]), NO_CA, "2026-12-28", 100)
    assert (s.date, s.price, s.at) == ("2026-12-30", 85, "open") and s.gross == pytest.approx(-.15)
    # 一直跌停：第 10 天照收盤算
    c, rows = 100.0, [("2026-01-01", 100, 100.0)]
    for i in range(12):
        c = float(features.ceil_tick(np.array([c * .9]))[0])
        rows.append((f"2026-02-{i + 1:02d}", c, c))
    s = book.sell(px(rows), NO_CA, "2026-01-01", 100)
    assert s.date == "2026-02-10" and s.at == "close"


def test_sell_restores_dividend_and_waits_for_missing_action():
    ca = pd.DataFrame([{"stock_id": "1234", "date": "2026-12-29", "kind": "dividend", "before_price": 100, "after_price": 95}])
    s = book.sell(px([("2026-12-28", 99, 100), ("2026-12-29", 95, 96)]), ca, "2026-12-28", 100)
    assert s.price == 95 and s.gross == pytest.approx(0)  # 除息 5 元，開平盤＝沒賺沒賠
    # 除息後的跌停是照參考價算：86 高於 95×0.9，賣得掉
    assert book.sell(px([("2026-12-28", 99, 100), ("2026-12-29", 86, 90)]), ca, "2026-12-28", 100).at == "open"
    # 一天跌一半：不是真的賠，是減資或分割還沒登記，先不結算
    assert book.sell(px([("2026-12-28", 99, 100), ("2026-12-29", 50, 51)]), NO_CA, "2026-12-28", 100) is None


def test_costs_match_the_document():
    c = ov.registration()["costs"]
    assert [round(100 * sum(c[k]), 3) for k in ("main", "slip2", "full_fee")] == [.671, .871, .785]
    assert book.net(.01, c["main"]) == pytest.approx(1.01 * (1 - .004855) / 1.001855 - 1)


def test_rank_ties_go_to_the_smaller_code():
    p = np.array([.01, .02, .02, np.nan, .5, .007])
    assert book.rank(p, np.array([1, 1, 1, 1, 0, 1], bool), .007).tolist() == [1, 2, 0]


def test_nw_t_and_drawdown():
    x = np.random.default_rng(1).normal(.01, .02, 300)
    e = x - x.mean()
    v = e @ e / 300 + sum(2 * (1 - k / 6) * (e[k:] @ e[:-k]) / 300 for k in range(1, 6))
    assert book.nw_t(x) == pytest.approx(x.mean() / np.sqrt(v / 300)) and book.nw_t(x[:19]) is None
    assert book.drawdown([-.1, .5, -.2, -.5]) == pytest.approx(-.6) and book.drawdown([-.1]) == pytest.approx(-.1)


def judge(x, today="2027-12-28", days=250, missed=0, slip=.002):
    x = np.asarray(x, float)
    return book.judge(ov.registration()["judge"], "2026-12-28", today, x, x - slip, days, missed)["state"]


def test_judge():
    good = np.random.default_rng(2).normal(.006, .02, 200)
    assert judge(good) == "passed"
    assert judge(good, today="2027-12-27") == "running"  # 還沒滿 12 個月
    assert judge(good, missed=13) == "failed" and judge(good, days=260, missed=13) == "passed"  # 漏記 5% 以內
    assert judge(good, slip=.02) == "failed"  # 每邊差 0.2% 就賠
    assert judge(good - .006) == "failed"
    assert judge(good[:199]) == "running" and judge(good[:199], today="2028-06-28") == "unclear"  # 延到 18 個月
    assert judge(good[:200], today="2028-06-28") == "passed"


def test_early_stop():
    assert judge([.01, -.3, -.22], today="2027-01-10") == "stopped"  # 從最高點跌 45%
    assert judge([.01, -.3, -.2], today="2027-01-10") == "running"
    bad = np.random.default_rng(3).normal(-.002, .008, 120)
    assert judge(bad, today="2027-08-01") == "stopped" and judge(bad[:99], today="2027-08-01") == "running"


def test_first_day():
    f = lambda s: rules.first_day(datetime.fromisoformat(s).replace(tzinfo=TPE), HOLIDAYS)  # noqa: E731
    assert f("2026-12-27T15:00") == "2026-12-28"  # 週日併進去：週一開始
    assert f("2026-12-28T10:00") == "2026-12-28" and f("2026-12-28T20:00") == "2026-12-28"
    assert f("2026-12-29T03:00") == "2026-12-28"  # 排程晚到半夜，還沒過 09:00
    assert f("2026-12-29T09:00") == "2026-12-29"
    assert f("2027-01-01T20:00") == "2027-01-04"  # 元旦休市


def test_ex_list_parsing():
    assert ov.parse_ex([{"Date": "1151229", "Code": "1234 "}, {"Date": "", "Code": "1"}], "Date", "Code") == {("2026-12-29", "1234")}
    assert ov.parse_ex([], "Date", "Code") is None and ov.parse_ex({"x": 1}, "Date", "Code") is None
    ask = {"1": True, "2": None}.get
    assert rules.choose(["1", "2"], "2026-12-29", {}, {}, ask) == ("2", 1, False)  # 問不到：照選，但要說沒查到
    assert rules.choose(["1"], "2026-12-29", {"1": "twse"}, {"twse": {("2026-12-30", "1")}}, None) == ("1", 0, True)
    assert rules.choose(["1"], "2026-12-29", {"1": "twse"}, {"twse": {("2026-12-29", "1")}}, None) == (None, 1, True)


# ---------- 從頭跑好幾天 ----------

SIDS = ["2330"] + [str(3001 + i) for i in range(24)]
A, B, C = SIDS[3], SIDS[4], SIDS[5]


def fresh_engine(tmp_path):
    """空的資料庫。TEST_PG_URL 有給就用 Postgres（正式網站用的那種），放在自己的 schema，不碰別的測試的表。"""
    url = os.environ.get("TEST_PG_URL")
    if not url:
        return db.get_engine(f"sqlite:///{tmp_path}/w.sqlite")
    with db.get_engine(url).begin() as c:
        c.exec_driver_sql("DROP SCHEMA IF EXISTS overnight_test CASCADE")
        c.exec_driver_sql("CREATE SCHEMA overnight_test")
    return db.get_engine(url + ("&" if "?" in url else "?") + "options=-csearch_path%3Dovernight_test")


class World:
    """假的市場＋資料庫＋時鐘。score：代號 → 預測；沒寫的 0。"""

    def __init__(self, tmp_path, monkeypatch):
        self.engine = fresh_engine(tmp_path)
        db.init_db(self.engine)
        self.rng, self.score, self.close_score = np.random.default_rng(5), {}, None
        self.last = {s: 100.0 for s in SIDS}
        self.bars_, self.ex, self.asked, self.lost, self.down = [], {"twse": {("2020-01-01", "0000")}, "tpex": {("2020-01-01", "0000")}}, [], 0, set()
        db.upsert(self.engine, db.stocks, [{"stock_id": s, "name": f"名{s}", "market": "tpex" if i % 4 == 3 else "twse",
                                            "industry": f"i{i % 3}", "is_common": True} for i, s in enumerate(SIDS)])
        db.set_kv(self.engine, "tw_holidays", {"days": sorted(HOLIDAYS)})
        for d in pd.bdate_range(end="2026-12-24", periods=300):
            self.day(d.date().isoformat(), store=False)
        self.flush()
        world = self

        class Fake:
            sha, a = "m" * 64, None

            @staticmethod
            def load(path, sha=None):
                return Fake()

            def predict(self, side):
                t = world.score if side.x_names and side is world.cut_side() else (world.close_score or world.score)
                assert len(side.X) == len(world.F.stock_id)
                return np.array([t.get(str(s), 0.0) for s in world.F.stock_id])
        real = features.compute

        def compute(*a, **k):
            self.F = real(*a, **k)
            return self.F
        monkeypatch.setattr(ov, "Model", Fake)
        monkeypatch.setattr(ov.features, "compute", compute)
        monkeypatch.delenv("MIRROR_DB", raising=False)
        self.http = self

    def cut_side(self):
        return self.F.cut

    # 行情：moves＝{代號: (開盤, 13:24, 收盤) 對前一天收盤的漲跌}
    buf: dict = None

    def day(self, d, moves=None, store=True, actions=()):
        self.buf = self.buf or {"prices": [], "institutional": [], "corporate_actions": []}
        acts = {s: a for s, a in actions}
        for s in SIDS:
            ref = acts.get(s, self.last[s])
            if s in acts:
                self.buf["corporate_actions"].append({"stock_id": s, "date": d, "kind": "dividend", "before_price": self.last[s], "after_price": ref})
            m = (moves or {}).get(s, tuple(self.rng.normal(0, .004, 3)))
            if m is None:
                continue  # 停牌
            o, p, c = (round(ref * (1 + x), 1) for x in m)
            hi, lo = max(o, p, c), min(o, p, c)
            self.buf["prices"].append({"stock_id": s, "date": d, "open": o, "high": hi, "low": lo, "close": c, "volume": 3_000_000, "turnover": int(3e6 * c)})
            self.buf["institutional"].append({"stock_id": s, "date": d, "foreign_net": 1000, "trust_net": 0, "dealer_net": -500})
            ymd = int(d.replace("-", ""))
            for h, (a, b) in enumerate(((o, o), (o, hi if hi != c else o), (o, lo if lo != c else o), (o, p), (p, p))):
                self.bars_.append((int(s), ymd, 900 + 100 * h, a, max(a, b), min(a, b), b, 0 if h == 0 else 500_000))
            self.bars_.append((int(s), ymd, 1330, c, c, c, c, 1))  # 收盤那一根不能用到
            self.last[s] = c
        for s, x in (("TAIEX", 20000), ("0050", 100)):
            v = x * (1 + .001 * len(self.bars_) / 1000)
            self.buf["prices"].append({"stock_id": s, "date": d, "open": v, "high": v, "low": v, "close": v, "volume": 1, "turnover": 1})
        if store:
            self.flush()
            db.set_kv(self.engine, "last_run", {"date": d, "complete": True})

    def flush(self):
        for t, rows in self.buf.items():
            db.upsert(self.engine, db.metadata.tables[t], rows, chunk=1000)
        self.buf = None

    # 假的來源
    def bars(self, ids, market):
        y = pd.DataFrame(self.bars_, columns=["sid", "ymd", "hm", "o", "h", "l", "c", "v"])
        return y[y["sid"].isin(list(map(int, ids[self.lost:]))) & (y["ymd"] > 20260920)].reset_index(drop=True)

    def us(self, start, session):
        if "us" in self.down:
            return pd.DataFrame()
        ds = [d.date().isoformat() for d in pd.bdate_range(start, session)]
        return pd.DataFrame([{"stock_id": s, "date": d, "adj_close": 100 + i % 3} for s in features.US for i, d in enumerate(ds)])

    def ex_lists(self):
        return dict(self.ex)

    def ask_ex(self, sid, day):
        self.asked.append(sid)
        return None

    def json(self, url):
        raise RuntimeError("不連網")

    def run(self, at, capsys=None):
        t = datetime.fromisoformat(at).replace(tzinfo=TPE)
        assert ov.run(self.engine, self, now=lambda: t) == 0
        return self.rows()

    def rows(self, variant="main"):
        return {r["date"]: r for r in ov.rows_of(self.engine, variant).to_dict("records")}


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


UP = (.02, .03, .03)


def test_whole_story(w, capsys, monkeypatch):
    # 週日併進去、先跑一次：週一開始，還沒有東西
    assert w.run("2026-12-27T20:00") == {}
    v = ov.view(w.engine)
    assert v["state"] == "waiting" and v["start_on"] == "2026-12-28" and v["judge_on"] == "2027-12-28" and v["rows"] == []
    assert v["state_text"] == "12/28 開始"
    # 12/28：A 的預測最高，買收盤價
    w.score = {A: .012, B: .009, C: .0069}
    w.day("2026-12-28", {A: UP, B: UP})
    r = w.run("2026-12-28T19:50")["2026-12-28"]
    assert (r["status"], r["stock_id"], r["n_over"], r["pred"]) == ("bought", A, 2, .012)
    assert r["buy"] == w.last[A] and r["sell_date"] is None and r["reason"] is None and r["model_sha"] == "m" * 64
    with w.engine.connect() as c:  # 之後從資料庫讀出來也對得上檢查碼
        for x in c.execute(select(db.overnight_days)).mappings():
            assert ov.row_sha(dict(x)) == x["sha"] and x["sha"] != ov.row_sha({**x, "buy": 1.0})
    text = capsys.readouterr().out
    assert r["sha"] in text and A not in text and str(r["buy"]) not in text  # 公開紀錄沒有代號和價格
    assert w.rows("at1324")["2026-12-28"]["buy"] == r["price_1324"]
    # 重跑：預測換了也不改
    w.score = {B: .05}
    assert w.run("2026-12-28T21:10")["2026-12-28"] == r
    # 12/29：開盤賣掉 A；預測都不夠，不買
    w.score = {A: .007}
    w.day("2026-12-29", {A: (.01, 0, 0)})
    rows = w.run("2026-12-29T19:50")
    s = rows["2026-12-28"]
    assert (s["sell_date"], s["sell_at"]) == ("2026-12-29", "open") and s["gross"] == pytest.approx(s["sell"] / s["buy"] - 1)
    assert s["net"] == pytest.approx(book.net(s["gross"], (.001855, .004855))) and s["net_slip2"] < s["net_full_fee"] < s["net"]
    assert {k: s[k] for k in ov.PICKED} == {k: r[k] for k in ov.PICKED}
    assert rows["2026-12-29"]["status"] == "none" and rows["2026-12-29"]["n_over"] == 0
    # 12/30：B 收盤鎖漲停買不到，不補第二名；13:24 那版買得到
    w.score = {B: .02, C: .01}
    lim = lambda s: float(features.floor_tick(np.array([w.last[s] * 1.1]))[0]) / w.last[s] - 1  # noqa: E731
    w.day("2026-12-30", {B: (.02, .08, lim(B)), C: UP})  # 尾盤才鎖上去
    rows = w.run("2026-12-30T19:50")
    assert (rows["2026-12-30"]["status"], rows["2026-12-30"]["stock_id"], rows["2026-12-30"]["buy"]) == ("not_filled", B, None)
    assert w.rows("at1324")["2026-12-30"]["status"] == "bought"
    assert w.rows("close_info")["2026-12-30"]["stock_id"] == C  # 收盤資料那版不會選鎖漲停的
    # 12/31：C 明天（1/4，中間元旦）除權息，跳過，選 A
    w.score = {C: .03, A: .02}
    w.ex["tpex"] = w.ex["twse"] = {("2027-01-04", C)}
    w.day("2026-12-31", {A: UP, C: UP})
    r = w.run("2026-12-31T19:50")["2026-12-31"]
    assert (r["stock_id"], r["n_over"], r["reason"]) == (A, 1, "前面 1 檔隔天除權息")
    # 1/4：A 開盤跌停、收盤也跌停：賣不掉，今天不買
    dn = lambda s: float(features.ceil_tick(np.array([w.last[s] * .9]))[0]) / w.last[s] - 1  # noqa: E731
    w.day("2027-01-04", {A: (dn(A),) * 3})
    rows = w.run("2027-01-04T19:50")
    assert rows["2026-12-31"]["sell_date"] is None and rows["2027-01-04"]["status"] == "held"
    # 1/5：A 開盤又跌停、收盤打開：收盤賣，今天還是不買
    w.score = {B: .02}
    w.day("2027-01-05", {A: (dn(A), dn(A), -.05)})
    rows = w.run("2027-01-05T19:50")
    assert (rows["2026-12-31"]["sell_date"], rows["2026-12-31"]["sell_at"]) == ("2027-01-05", "close")
    assert rows["2027-01-05"]["status"] == "held" and rows["2026-12-31"]["net"] < -.1
    # 1/6：正常買 B。1/7 B 真的除息（預告沒寫到）：還原之後算
    w.day("2027-01-06", {B: UP})
    assert w.run("2027-01-06T19:50")["2027-01-06"]["stock_id"] == B
    was = w.last[B]
    w.score = {}
    w.day("2027-01-07", {B: (0, 0, 0)}, actions=[(B, round(was * .95, 1))])
    s = w.run("2027-01-07T19:50")["2027-01-06"]
    assert s["sell"] == pytest.approx(round(was * .95, 1)) and s["gross"] == pytest.approx(0, abs=1e-9)
    # 給網站的
    v = json.loads(json.dumps(ov.view(w.engine)))
    m = v["main"]
    assert (m["days"], m["bought"], m["closed"], m["not_filled"], m["held"], m["missed"]) == (8, 3, 3, 1, 2, 0)
    x = [r["net"] for r in v["rows"] if r["net"] is not None]
    assert m["return"] == pytest.approx(np.prod([1 + i for i in x]) - 1) and m["wins"] == sum(i > 0 for i in x)
    assert m["curve"][-1]["ret"] == pytest.approx(m["return"], abs=1e-6) and m["curve"][0] == {"date": "2026-12-28", "ret": 0.0}
    assert v["state"] == "running" and v["data_date"] == "2027-01-07" and v["rows"][0]["date"] == "2027-01-07"
    assert v["rows"][-1]["name"] == f"名{A}" and [c["id"] for c in v["compare"]] == ["slip2", "full_fee", "at1324", "close_info"]
    assert v["compare"][0]["avg_net"] < v["compare"][1]["avg_net"] < m["avg_net"]
    assert v["hold0050"]["return"] == pytest.approx(v["hold0050"]["curve"][-1]["ret"], abs=1e-6) and v["hold0050"]["return"] > 0


def test_missed_and_not_ready(w):
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.lost = 10  # Yahoo 只來了一部分：先不記
    assert w.run("2026-12-28T19:50") == {}
    w.lost, w.down = 0, {"us"}
    assert w.run("2026-12-28T21:10") == {}
    w.down = set()
    db.set_kv(w.engine, "incomplete_days", {"days": {"2026-12-28": ["上櫃行情沒抓到"]}})
    assert w.run("2026-12-28T22:20") == {}
    db.set_kv(w.engine, "incomplete_days", {"days": {}})
    # 隔天 08:59 還可以；09:00 就是漏記，不補算
    r = w.run("2026-12-29T09:00")["2026-12-28"]
    assert r["status"] == "missed" and r["stock_id"] is None and r["reason"] == "台股資料還沒收齊"
    w.day("2026-12-29", {A: UP})
    assert w.run("2026-12-30T08:59")["2026-12-29"]["status"] == "bought"
    # 整天都沒跑
    w.day("2026-12-30")
    w.day("2026-12-31", {A: UP})
    rows = w.run("2026-12-31T19:50")
    assert rows["2026-12-30"]["status"] == "missed" and rows["2026-12-31"]["status"] == "bought"
    assert rows["2026-12-28"]["status"] == "missed" and ov.view(w.engine)["main"]["missed"] == 2


def test_close_price_leaking_into_the_bar_is_refused(w):
    w.score = {A: .02}
    w.day("2026-12-28", {s: (.01, .02, .02) for s in SIDS})
    assert w.run("2026-12-28T19:50") == {}
    assert db.get_kv(w.engine, ov.KV_WAIT)["reason"] == "盤中資料混到收盤價"


def test_unknown_ex_dividend_is_said(w):
    w.score = {A: .02}
    w.ex = {"twse": None, "tpex": None}
    w.day("2026-12-28", {A: UP})
    r = w.run("2026-12-28T19:50")["2026-12-28"]
    assert w.asked == [A] and r["stock_id"] == A and r["reason"] == "沒查到除權息預告"


def test_two_runs_at_once_keep_the_first(w):
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    first = w.run("2026-12-28T19:50")["2026-12-28"]
    late = [{"variant": v, "date": "2026-12-28", "status": "bought", "stock_id": B, "buy": 1.0} for v in ov.VARIANTS]
    assert ov.save_rows(w.engine, ov.stamp(late, datetime.now(timezone.utc), "x")) is False
    assert w.rows()["2026-12-28"] == first and w.rows("close_info")["2026-12-28"]["stock_id"] == A
    # 結算也只填一次
    w.day("2026-12-29")
    s = w.run("2026-12-29T19:50")["2026-12-28"]
    with w.engine.begin() as c:
        c.execute(update(db.prices).where(db.prices.c.stock_id == A, db.prices.c.date == "2026-12-29").values(open=1.0))
    assert w.run("2026-12-29T21:10")["2026-12-28"] == s


def test_simultaneous_saves_keep_one_set(w):
    """同時存：三列一定是同一次執行的，不會混在一起。"""
    go, won = threading.Barrier(4), []

    def one(n):
        rows = [{"variant": v, "date": "2026-12-28", "status": "bought", "stock_id": A, "buy": float(n)} for v in ov.VARIANTS]
        ov.stamp(rows, datetime.now(timezone.utc), "m")
        go.wait()
        if ov.save_rows(w.engine, rows):
            won.append(float(n))
    ts = [threading.Thread(target=one, args=(n,)) for n in range(4)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert len(won) == 1 and [r["buy"] for r in ov.rows_of(w.engine).to_dict("records")] == won * 3


def test_settle_waits_for_incomplete_day(w):
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    w.day("2026-12-29", {A: None})  # 那天的行情還沒補齊，A 那一列還沒有
    db.set_kv(w.engine, "incomplete_days", {"days": {"2026-12-29": ["上櫃行情沒抓到"]}})
    w.day("2026-12-30")
    assert w.run("2026-12-30T19:50")["2026-12-28"]["sell_date"] is None
    db.set_kv(w.engine, "incomplete_days", {"days": {}})  # 真的停牌：下一個有成交的日子賣
    assert w.run("2026-12-30T21:10")["2026-12-28"]["sell_date"] == "2026-12-30"


def test_stop_keeps_records_and_picks_no_more(w):
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    old = {"variant": "main", "date": "2026-12-25", "status": "bought", "stock_id": A, "buy": 1.0}
    old = {**old, "sha": ov.row_sha(old), "sell_date": "2026-12-28", "sell": 1.0, "sell_at": "open", "gross": -.5, "net": -.5,
           "net_slip2": -.5, "net_full_fee": -.5}
    with w.engine.begin() as c:  # 假裝前面已經賠掉一半
        c.execute(db.overnight_days.insert(), [{**old, "settle_sha": ov.settle_sha(old)}])
    w.day("2026-12-29", {A: UP})
    rows = w.run("2026-12-29T19:50")
    assert rows["2026-12-28"]["sell_date"] == "2026-12-29" and "2026-12-29" not in rows
    w.day("2026-12-30", {A: UP})
    assert "2026-12-29" not in w.run("2026-12-31T19:50")  # 停了以後也不記漏記
    v = ov.view(w.engine)
    assert v["state"] == "stopped" and v["state_text"] == "已停止：最大跌幅超過 45%" and len(v["rows"]) == 2


def test_attention_snapshot_and_flag(w, monkeypatch):
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    lists = {"twse_notice": {A: {"kind": "notice", "until": None, "text": "漲太多"}, "070001": {}}, "tpex_notice": {B: {}}, "twse_disposal": {}}
    got = lambda hhmm: {n: f"2026-12-28T{hhmm}:00+08:00" for n in lists}  # noqa: E731
    db.set_kv(w.engine, "attention", {"date": "2026-12-28", "got": got("19:40"), "lists": lists})
    r = w.run("2026-12-28T19:50")["2026-12-28"]
    assert r["flag"] == "注意股"
    table = lambda: {x["list"]: x for x in db.read_df(w.engine, select(db.attention_days)).to_dict("records")}  # noqa: E731
    assert not any(x["final"] for x in table().values()) and len(table()) == 3
    # 9 點以後補成最後版本：又列了處置。挑的那一列和檢查碼不變，只有標記變
    lists["tpex_disposal"] = {A: {"until": "2027-01-10", "text": "分盤"}}
    monkeypatch.setattr(ov.attention, "fetch", lambda http, d, n: (lists, []))
    r2 = w.run("2026-12-28T21:10")["2026-12-28"]
    assert r2["flag"] == "處置股" and {**r2, "flag": 0} == {**r, "flag": 0}
    assert len(table()) == 4 and all(x["final"] for x in table().values())
    items = table()["twse_notice"]["items"]
    assert set(json.loads(items) if isinstance(items, str) else items) == {A}  # 權證不留
    monkeypatch.setattr(ov.attention, "fetch", lambda http, d, n: pytest.fail("收齊了不用再抓"))
    w.run("2026-12-28T22:20")


def test_features_refuse_future_rows(w):
    w.day("2026-12-28")
    data = ov.read_market(w.engine, "2026-12-28")
    us = w.us("2026-11-01", "2026-12-25")
    with pytest.raises(ValueError):
        features.compute("2026-12-24", "2026-12-28", data["prices"], data["actions"], data["inst"], data["stocks"], us)


def test_real_model_on_fake_market(w, monkeypatch):
    """真的模型檔接真的特徵：欄位對得上、算得出數字；改掉 13:30 收盤那一根不影響 13:24 的預測。"""
    w.day("2026-12-28", {A: UP})
    data = ov.read_market(w.engine, "2026-12-28")
    b = w.bars(SIDS, {})
    go = lambda y: features.compute("2026-12-28", "2026-12-29", data["prices"], data["actions"], data["inst"], data["stocks"],  # noqa: E731
                                    w.us("2026-11-01", "2026-12-25"), y)
    F, m = go(b), Model.load()
    p = m.predict(F.cut)
    assert np.isfinite(p).all() and np.abs(p).max() < .1 and np.isfinite(m.predict(F.close)).all() and F.usable == 1
    b2 = b.copy()
    b2.loc[b2["hm"] == 1330, ["o", "h", "l", "c", "v"]] *= 9
    assert np.array_equal(m.predict(go(b2).cut), p)


def test_api(w, monkeypatch):
    from fastapi.testclient import TestClient

    from twswing.web import api
    monkeypatch.setattr(api, "_engine", w.engine)
    monkeypatch.setenv("API_KEY", "k")
    c = TestClient(api.app)
    assert c.get("/api/overnight").status_code == 401
    v = c.get("/api/overnight", headers={"x-api-key": "k"}).json()
    assert v["state"] == "waiting" and v["start_on"] is None and v["judge_on"] is None and v["data_date"] is None
    assert v["main"]["curve"] == [] and v["main"]["return"] is None and v["hold0050"] == {"return": None, "curve": []}
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    v = c.get("/api/overnight", headers={"x-api-key": "k"}).json()
    assert v["state"] == "running" and v["rows"][0]["stock_id"] == A and v["rows"][0]["net"] is None
    assert set(v["rows"][0]) == {"date", "status", "stock_id", "name", "price_1324", "buy", "sell_date", "sell", "net", "flag", "reason", "sell_at"}


# ---------- 獨立檢查（12/27）找到的 ----------

def test_rules_are_locked(w, monkeypatch, capsys):
    from twswing.overnight import lock
    sha, _ = lock.current()  # 檔案和 config/overnight_lock.json 一樣
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    t = datetime.fromisoformat("2026-12-29T19:50").replace(tzinfo=TPE)
    w.day("2026-12-29")
    monkeypatch.setattr(ov, "current_lock", lambda: ("new", []))
    assert ov.run(w.engine, w, now=lambda: t) == 1 and set(w.rows()) == {"2026-12-28"}  # 改了又沒寫原因：不記
    monkeypatch.setattr(ov, "current_lock", lambda: ("new", [{"from": sha, "why": "算錯", "on": "2026-12-29"}]))
    assert ov.run(w.engine, w, now=lambda: t) == 0 and set(w.rows()) == {"2026-12-28", "2026-12-29"}
    assert [x["sha"] for x in db.get_kv(w.engine, ov.KV)["rules"]] == [sha, "new"]


def test_edited_row_is_noticed(w, capsys):
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    with w.engine.begin() as c:
        c.execute(update(db.overnight_days).where(db.overnight_days.c.variant == "main").values(buy=1.0))
    t = datetime.fromisoformat("2026-12-28T21:10").replace(tzinfo=TPE)
    assert ov.run(w.engine, w, now=lambda: t) == 1
    assert "有 1 列和當初存的不一樣" in capsys.readouterr().out


def test_unknown_sale_is_not_called_held(w):
    """買進後有一天資料沒收齊：不知道賣掉沒有，那幾天先不記，不能寫成「前一檔還沒賣掉」。"""
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    w.day("2026-12-29")
    db.set_kv(w.engine, "incomplete_days", {"days": {"2026-12-29": ["法人沒抓到"]}})
    w.run("2026-12-29T19:50")
    w.day("2026-12-30")
    w.run("2026-12-30T19:50")
    w.day("2026-12-31", {B: UP})
    w.score = {B: .02}
    r = w.run("2026-12-31T19:50")
    assert "2026-12-31" not in r and r["2026-12-30"]["status"] == "missed"
    db.set_kv(w.engine, "incomplete_days", {"days": {}})
    r = w.run("2026-12-31T21:10")
    assert r["2026-12-28"]["sell_date"] == "2026-12-29" and r["2026-12-31"]["status"] == "bought"


def tdays(a, b):
    return [d for d in (x.date().isoformat() for x in pd.bdate_range(a, b)) if d not in HOLIDAYS]


def test_never_sellable_is_closed_after_ten_days(w):
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    w.score = {B: .02}
    days = tdays("2026-12-29", "2027-01-13")
    for d in days:
        w.day(d, {A: None})
        r = w.run(d + "T19:50")
    x = r["2026-12-28"]
    assert x["sell_at"] == "forced" and x["sell_date"] == days[9] and x["gross"] == pytest.approx(-.1)
    assert all(r[d]["status"] == "held" for d in days[:10]) and r[days[10]]["status"] == "bought"
    assert ov.view(w.engine)["rows"][-1]["sell_at"] == "forced"


@pytest.mark.parametrize("drop", [-.12, -.15, -.18, -.5])
def test_unlisted_split_waits_then_closes(w, drop):
    """漏登分割、減資（一天跌超過 10%）：先不記，不當成還沒賣；十天還沒補就照跌之前的收盤打 9 折。"""
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    w.score = {}
    days = tdays("2026-12-29", "2027-01-12")
    first = drop
    for i, d in enumerate(days):
        w.day(d, {A: (first,) * 3} if i == 0 else None)
        r = w.run(d + "T19:50")
        assert d not in r or i == 9
    x = r["2026-12-28"]
    assert (x["sell_date"], x["sell_at"]) == (days[9], "forced") and x["gross"] == pytest.approx(-.1)
    assert {r[d]["status"] for d in days[:9]} == {"missed"}


def test_verdict_waits_for_the_last_sale(w):
    rows, ds = [], tdays("2026-01-02", "2026-12-24")
    rng = np.random.default_rng(2)
    sha = current_lock()[0]
    db.set_kv(w.engine, ov.KV, {"start": "2025-12-29", "rules": [{"sha": sha}]})
    for i, d in enumerate(ds):
        g = float(rng.normal(.02, .01))
        rows.append({"variant": "main", "date": d, "status": "bought", "stock_id": B, "buy": 1., "sell_date": ds[min(i + 1, len(ds) - 1)],
                     "sell": 1., "sell_at": "open", "gross": g, "net": g - .0067, "net_slip2": g - .0087, "net_full_fee": g - .0078})
    rows[-1].update({"stock_id": A, "buy": w.last[A], **dict.fromkeys(("sell_date", "sell", "sell_at", "gross", "net", "net_slip2", "net_full_fee"))})
    for r in rows:
        r["sha"] = ov.row_sha(r)
        r["settle_sha"] = ov.settle_sha(r)
    with w.engine.begin() as c:
        c.execute(db.overnight_days.insert(), rows)
    w.day("2026-12-28", {A: (-.099, -.099, -.099)})
    db.set_kv(w.engine, "incomplete_days", {"days": {"2026-12-28": ["x"]}})
    w.day("2026-12-29")
    w.run("2026-12-29T19:50")
    assert db.get_kv(w.engine, ov.KV_VERDICT) is None
    db.set_kv(w.engine, "incomplete_days", {"days": {}})
    r = w.run("2026-12-29T21:10")
    assert r["2026-12-24"]["net"] < -.09 and db.get_kv(w.engine, ov.KV_VERDICT)["state"] == "passed"
    db.set_kv(w.engine, ov.KV_VERDICT, {"state": "failed", "why": "t,slip2", "on": "2026-12-29"})
    assert ov.view(w.engine)["state_text"] == "未通過：報酬率可能只是運氣、買賣滑價各多 0.1% 就虧損"


def test_backup_keeps_the_log(w, tmp_path):
    from twswing.web import backup
    w.score = {A: .02123456789012345}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    w.day("2026-12-29")
    w.run("2026-12-29T19:50")
    data = json.loads(json.dumps(backup.export(w.engine)))
    e2 = db.get_engine(f"sqlite:///{tmp_path}/b.sqlite")
    backup.restore(e2, data)
    back = ov.rows_of(e2).to_dict("records")
    assert len(back) == 6 and all(ov.row_sha(x) == x["sha"] and ov.settle_sha(x) == x["settle_sha"] for x in back)
    assert sum(x["settle_sha"] is not None for x in back) == 3


def test_control_stuck_does_not_block_main(w):
    """只有對照（close_info）那檔漏登分割：main 照常記，對照自己記漏記。"""
    w.score, w.close_score = {A: .02}, {B: .02}
    w.day("2026-12-28", {A: UP, B: UP})
    w.run("2026-12-28T19:50")
    w.score = w.close_score = {}
    w.day("2026-12-29", {B: (-.5, -.5, -.5)})
    r = w.run("2026-12-29T19:50")
    assert r["2026-12-28"]["sell_date"] == "2026-12-29" and r["2026-12-29"]["status"] == "none"
    assert w.rows("close_info")["2026-12-29"]["status"] == "missed" and w.rows("at1324")["2026-12-29"]["status"] == "none"


def test_edited_result_or_deleted_day_is_noticed(w):
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    w.day("2026-12-29")
    w.run("2026-12-29T19:50")
    T, t = db.overnight_days, datetime.fromisoformat("2026-12-29T21:10").replace(tzinfo=TPE)
    again = lambda: ov.run(w.engine, w, now=lambda: t)  # noqa: E731
    assert again() == 0
    real = w.rows()["2026-12-28"]["net"]
    for v, ok in ((.5, 1), (real, 0)):
        with w.engine.begin() as c:
            c.execute(update(T).where(T.c.variant == "main", T.c.date == "2026-12-28").values(net=v))
        assert again() == ok
    with w.engine.begin() as c:
        c.execute(T.delete().where(T.c.date == "2026-12-28"))
    assert again() == 1


@pytest.mark.parametrize("skip", [False, True])
def test_forced_close_does_not_depend_on_when_it_runs(w, skip):
    """停牌到第 10 天，第 11 天復牌大漲：第 10 天有沒有跑到，結果都一樣。"""
    w.score = {A: .02}
    w.day("2026-12-28", {A: UP})
    w.run("2026-12-28T19:50")
    w.score = {}
    days = tdays("2026-12-29", "2027-01-13")[:11]
    for i, d in enumerate(days):
        w.day(d, {A: None if i < 10 else (.05, .05, .05)})
        if not (skip and i == 9):
            r = w.run(d + "T19:50")
    x = r["2026-12-28"]
    assert (x["sell_date"], x["sell_at"]) == (days[9], "forced") and x["gross"] == pytest.approx(-.1)
