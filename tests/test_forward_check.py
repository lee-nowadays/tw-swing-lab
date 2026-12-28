"""前瞻檢查每天的工作：分布、月結、期滿、事件（全部用合成的個股和合成的美股，不連網）。"""

from __future__ import annotations

import json
import runpy
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import r6_freeze as z  # noqa: E402
import r6_rehearse as rh  # noqa: E402

from twswing import forward as fw  # noqa: E402
from twswing import forward_check as fc  # noqa: E402
from twswing import forward_data as data_  # noqa: E402
from twswing import forward_dist as fd  # noqa: E402
from twswing import forward_inputs as fi  # noqa: E402
from twswing import forward_replay as fr  # noqa: E402
from twswing.data.us import nyse_open  # noqa: E402
from twswing.web import forward_io as io_  # noqa: E402

PROBE = runpy.run_path(str(ROOT / "scripts" / "r6_closure_probe.py"))


@pytest.fixture(scope="module")
def reg():
    return z.load_reg()


@pytest.fixture(scope="module")
def market():
    px, acts, stocks, dates = PROBE["local_tw"]("2026-12-16", 40)
    return px, acts, stocks, dates


@pytest.fixture(scope="module")
def db(market, tmp_path_factory):
    px, acts, stocks, dates = market
    p = tmp_path_factory.mktemp("db") / "full.sqlite"
    st = stocks.assign(market="twse", industry="半導體業", delisted_on=None)[["stock_id", "name", "market", "industry", "delisted_on"]]
    with sqlite3.connect(p) as c:
        px[px["date"] >= "2023-06-01"].to_sql("prices", c, index=False)
        acts.to_sql("corporate_actions", c, index=False)
        st.to_sql("stocks", c, index=False)
    return p


def fake_dist(ids_bench) -> dict:
    return {"calendar": {"tw_closed_after_t0": []}, "experiments": {
        i: {"p10": {"R": -0.9, "excess": {b: -0.9 for b in bs}}, "mdd_bt": -0.8} for i, bs in ids_bench.items()}}


@pytest.fixture(scope="module")
def dist(reg):
    return fake_dist({i: e["benchmarks"] for i, e in reg["experiments"].items()})


def no_net(url):
    raise RuntimeError("測試不連網")


@pytest.fixture(scope="module")
def tw_store(reg, dist, db, market, tmp_path_factory):
    dates = market[3]
    t0, t_end = dates[-52], dates[-20]
    stops = [f"{dates[k + 1]}T07:00" for k in (-48, -21, -20, -4)]  # 每站都是隔天早上；第二站還差一天才期滿
    out = tmp_path_factory.mktemp("tw")
    plan = {"t0": t0, "t_end": t_end, "hist": dates[-215]}
    return rh.rehearse_tw(reg, dist, {"experiments": {}}, str(db), out, 2, plan, stops, get=no_net, night=None), t0, t_end


# ---------------------------------------------------------------- 分布：共用 Context 的跑法和 R 原本的一樣

def test_shared_windows_equal_run_tw_replay(reg, market):
    px, acts, stocks, dates = market
    data = fr.TwData(px, acts, "2026-12-16", stocks=stocks)
    wins = [(dates[-40], dates[-25]), (dates[-30], dates[-15])]
    one, many = (fd.run_tw_windows(reg, data, wins, workers=n) for n in (1, 3))
    for s, e in wins:
        want = fd.ledger_shas(fr.run_tw_replay(fd.reg_at(reg, s), data, [d for d in dates if s <= d <= e]))
        assert fd.ledger_shas(one[(s, e)]) == want == fd.ledger_shas(many[(s, e)])


def test_first_start_needs_full_history():
    cal = ["2015-01-05", "2016-08-24", "2016-08-26", "2016-08-29"]  # 8/24 往前 600 天是週五 1/2，資料沒有；8/26 是週日，可以
    assert fd.first_start(cal, "2015-01-05", 600, "2015-01-01") == "2016-08-26"


def test_split_keeps_trade_result():
    fills = [{"date": "2026-01-05", "sid": "A", "side": "buy", "shares": 1000, "price": 100.0, "fee": 10.0},
             {"date": "2026-02-05", "sid": "A", "side": "sell", "shares": 4000, "price": 30.0, "fee": 10.0}]
    got, ratios = fi.adjust_splits(fills, [{"date": "2026-01-20", "sid": "A", "side": "split", "shares": 3000}])
    t, = fw.round_trips(got, [], {}, "2026-01-01", "2026-02-28", lambda s, v: 0.0)
    assert t.pnl == pytest.approx(120000 - 100000 - 20) and ratios == {"A": [("2026-01-20", 4.0)]}
    assert fills[0]["shares"] == 1000  # 原本的帳本沒動到


# ---------------------------------------------------------------- 台股從頭跑到期滿

def test_tw_run_goes_from_waiting_to_final(tw_store):
    store, t0, t_end = tw_store
    st = store.read("forward_status.json", None)
    rows = {r["id"]: r for r in st["rows"]}
    assert rows["breakout"]["window"]["start"] == t0 and rows["breakout"]["window"]["end"] == t_end
    for i in ("breakout", "core_satellite"):
        assert rows[i]["e9"]["state"] == "fail" and rows[i]["e9"]["final"] and rows[i]["needs_user"]
        assert rows[i]["data_through"] == t_end  # 期滿那次就定案，之後再跑整列不動
    assert rows["etf"]["e9"]["state"] == "pending"
    kinds = [e["kind"] for e in store.events()]
    assert kinds.count("e9_verdict") == 2 and "data_revised" not in kinds
    fc.check_events(store.events(), "2026-12-31")


def test_months_closed_once(tw_store):
    store, t0, t_end = tw_store
    c = store.read("forward_closings.json", {})
    assert set(c) == {"breakout", "core_satellite", "etf"} and len(c["etf"]) >= 1
    assert all(x["c2"] == "same" and len(x["ledger_sha"]) == 64 and "latest_sha" not in x for m in c.values() for x in m.values())


def test_backfilled_days_marked(tw_store):
    store, *_ = tw_store
    bf = [e for e in store.events() if e["kind"] == "backfill" and e["strategy"] == "breakout"]
    assert bf and all(e["values"]["days"] for e in bf)


def test_provisional_days_never_write_events(reg, dist, db, market, tmp_path):
    px, acts, stocks, dates = market
    t0, cut = dates[-30], dates[-10]
    small, mirror = tmp_path / "small.sqlite", tmp_path / "mirror.sqlite"
    rh.copy_db(db, small, "2023-01-01", cut)
    rh.make_mirror(db, mirror, "2026-01-01", dates[-1])
    flat = {d: 1.0 for d in dates if dates[-215] <= d <= t0}
    fz = rh.frozen(reg, dist, {"experiments": {}}, "tw", t0, "2027-06-30", {"etf": {"etf": flat, "bench:0050": flat}}, [])
    store = io_.Store(tmp_path / "s")
    now = datetime.fromisoformat(f"{dates[-1]}T20:00:00+08:00")
    io_.run_tw(fz, store, now, str(small), str(mirror), 2, get=no_net)
    m = store.read("forward_status.json", None)["markets"]["tw"]
    assert m["formal_through"] == cut and m["through"] == dates[-1]
    assert all(r["provisional"] for r in store.read("forward_status.json", None)["rows"])
    assert all(e["trigger_date"] <= cut for e in store.events())
    closed = store.read("forward_closings.json", {})
    assert all(k <= cut for v in closed.values() for k in v)
    # 暫算那段出錯，前面算好的正式結果還在
    broken, s2 = tmp_path / "broken.sqlite", io_.Store(tmp_path / "s2")
    sqlite3.connect(broken).close()
    with pytest.raises(Exception, match="no such table"):
        io_.run_tw(fz, s2, now, str(small), str(broken), 2, get=no_net)
    assert s2.read("forward_status.json", None)["markets"]["tw"]["formal_through"] == cut


# ---------------------------------------------------------------- 美股

def us_market():
    px, rf, fx, cal = PROBE["synthetic_us"](end="2026-06-30")
    cal = [d for d in cal if nyse_open(d)]  # 合成資料沒有放假，真的檢查會核對紐約行事曆
    return px[px["date"].isin(cal)].assign(split=0.0), rf, fx, cal


def page(px, sid="QLD"):
    rows = "".join(f"<tr><td>{datetime.fromisoformat(r.date):%b %d, %Y}</td><td>{r.open}</td><td>{r.close}</td></tr>"
                   for r in px[px["stock_id"] == sid].itertuples())
    return f"<table><tr><th>Date</th><th>Open</th><th>Close</th></tr>{rows}</table>".encode()


def test_us_run_to_verdict_with_second_source(reg, dist, tmp_path, monkeypatch):
    monkeypatch.setenv("MARKET_KEY", "test-only")
    px, rf, fx, cal = us_market()
    plan = {"t0": cal[-110], "t_end": cal[-10]}
    stops = [f"{cal[k + 1]}T08:00" for k in (-100, -60, -10, -3)]
    get = lambda url: page(px, "QLD" if "/qld/" in url else "QQQ")  # noqa: E731
    store = rh.rehearse_us(reg, dist, {"experiments": {}}, px, rf, fx, tmp_path, plan, stops, get=get)
    row = {r["id"]: r for r in store.read("forward_status.json", None)["rows"]}["qld_vol"]
    assert row["e9"]["state"] in ("pass", "fail") and row["e9"]["final"]
    assert row["execution"]["verified"] == row["execution"]["fills"] > 0
    assert not [e for e in store.events() if e["strategy"] == "qqq_200ma"]  # 只報告
    enc = list((tmp_path / "us" / "evidence").iterdir())
    assert enc and all(p.read_bytes()[:8] == b"Salted__" for p in enc)


def test_us_waits_then_undetermined_without_second_source(reg, dist, tmp_path):
    px, rf, fx, cal = us_market()
    plan = {"t0": cal[-150], "t_end": cal[-40]}
    stops = [f"{cal[k + 1]}T08:00" for k in (-40, -21, -20)]
    store, seen = io_.Store(tmp_path / "us"), []
    real = rh.report
    try:
        rh.report = lambda s, stop: seen.append({r["id"]: r for r in s.read("forward_status.json", None)["rows"]}["qld_vol"]["e9"])
        rh.rehearse_us(reg, dist, {"experiments": {}}, px, rf, fx, tmp_path, plan, stops, get=no_net)
    finally:
        rh.report = real
    assert seen[-1]["final"] and seen[-1]["state"] in ("undetermined", "fail")
    if seen[-1]["state"] == "undetermined":
        assert [x["final"] for x in seen] == [False, False, True]
    assert store.events()


def test_us_data_never_comes_is_closed_after_the_limit(reg, dist, tmp_path):
    """期滿那幾天的資料一直沒來：第 19 個交易日還在等，第 20 個交易日照規則定案成無法判定。"""
    px, rf, fx, cal = us_market()
    flat = {d: 1.0 for d in cal[-300:-149]}
    fz = rh.frozen(reg, dist, {"experiments": {}}, "us", cal[-150], cal[-40], {"qqq_200ma": {"qqq_200ma": flat, "bench:QQQ": flat}}, [])
    short = px[px["date"] <= cal[-42]]
    store, get = io_.Store(tmp_path), lambda: (short, rf, fx)
    with pytest.raises(io_.NotReady):
        io_.run_us(fz, store, rh.at(f"{cal[-20]}T08:00"), fetch=get, get=no_net)
    io_.run_us(fz, store, rh.at(f"{cal[-19]}T08:00"), fetch=get, get=no_net)
    e9 = {r["id"]: r for r in store.read("forward_status.json", None)["rows"]}["qld_vol"]["e9"]
    assert e9["state"] == "undetermined" and e9["final"]
    assert [e["kind"] for e in store.events()].count("e9_verdict") == 1


def test_us_hole_in_the_middle_cannot_pass_after_the_limit(reg, dist, tmp_path):
    """中間缺一天：上限以前一直等，過了上限就定案，之後補齊也不會變成過。"""
    px, rf, fx, cal = us_market()
    flat = {d: 1.0 for d in cal[-300:-149]}
    fz = rh.frozen(reg, dist, {"experiments": {}}, "us", cal[-150], cal[-40], {"qqq_200ma": {"qqq_200ma": flat, "bench:QQQ": flat}}, [])
    hole = px[~((px["stock_id"] == "QLD") & (px["date"] == cal[-80]))]
    store = io_.Store(tmp_path)
    run = lambda k, x: io_.run_us(fz, store, rh.at(f"{cal[k]}T08:00"), fetch=lambda: (x[x["date"] <= cal[k - 1]], rf, fx), get=no_net)  # noqa: E731
    with pytest.raises(data_.DataProblem):
        run(-30, hole)
    run(-15, hole)
    run(-5, px)
    e9 = {r["id"]: r for r in store.read("forward_status.json", None)["rows"]}["qld_vol"]["e9"]
    assert e9["state"] == "undetermined" and e9["final"]


def test_after_limit_never_passes():
    cal = [f"2027-07-{d:02d}" for d in range(1, 31)]
    win = fw.Window("qld_vol", "us", "2026-12-18", "2027-06-30", None, ())
    ok, bad = fw.Verdict("pass", {}, (), True), fw.Verdict("fail", {}, (), True)
    assert fc.after_limit(ok, cal, win, 20, "2027-07-20") is ok
    assert fc.after_limit(ok, cal, win, 20, "2027-07-21").state == "undetermined"
    assert fc.after_limit(bad, cal, win, 20, "2027-07-30") is bad


def test_linked_experiment_is_not_easier_than_the_one_it_needs():
    t = lambda a, b: {"full_rule": {"h1": {"pass_rate": a, "e10": {"pf12": 0.7}}, "h0": {"pass_rate": b}}}  # noqa: E731
    oc = {"experiments": {"breakout": t(0.08, 0.01), "core_satellite": t(0.12, 0.03)}}
    assert fc.oc_of(oc, "core_satellite", "breakout") == {"pass_if_edge": 0.08, "pass_if_no_edge": 0.01, "e10_false_kill": 0.7}
    assert fc.oc_of({}, "breakout")["pass_if_edge"] is None


def test_full_rule_counts_positions_still_held(reg, market):
    """「有多難過」那張表：月底還抱著的部位要照收盤算進去，和每天檢查用的 rolling_pf 一樣。"""
    px, acts, stocks, dates = market
    s, e = dates[-60], dates[-10]
    led = fd.run_tw_windows(reg, fr.TwData(px, acts, "2026-12-16", stocks=stocks), [(s, e)], workers=2)[(s, e)]
    cl, r = fd.closes_of(px), fd.window_result("breakout", led, reg, fd.closes_of(px))
    d = {"p10": {"R": -0.9, "excess": {"0050": -0.9}}, "mdd_bt": -0.8}
    got = fd.full_rule("breakout", [led], [r], d, reg, cl, dates, 0.0)
    th, mes = reg["thresholds"], fw.month_ends(dates)
    ms = [m for m in mes if s < m <= e]
    marks = fi.marks_for(cl, [f["sid"] for f in led["breakout"].fills], [s, e, *ms])
    want = any(fw.rolling_pf(led["breakout"].fills, fi.dividends(led["breakout"].actions), marks, m, s, th["pf_window_months"],
                             th["min_trades"], th["pf_min"], mes, fi.exit_cost_for(reg["experiments"]["breakout"])).triggered for m in ms)
    assert got["h1"]["e10"]["pf12"] == float(want) and got["h1"] == got["h0"]


def test_data_shas_take_missing_values(market):
    px, acts, stocks, _ = market
    st = stocks.assign(delisted_on=[None] * (len(stocks) - 1) + ["2026-11-02"], market="twse", industry="x")
    a, b = (data_.tw_shas(fr.TwData(px, acts, "2026-12-16", stocks=s)) for s in (st, st.iloc[::-1].reset_index(drop=True)))
    assert a == b and all(len(v) == 64 for v in a.values())  # 有空白的欄位也算得出來，和列的順序無關
    s = pd.Series([1.0, None], index=["2026-12-17", "2026-12-18"])
    assert set(z.us_shas(pd.DataFrame({"stock_id": ["QQQ"], "date": ["2026-12-18"], "open": [1.0], "close": [1.0], "dividend": [0.0]}),
                         s, s, ["2026-12-18"])) == {"us", "rf", "fx"}


def test_history_only_keeps_month_ends():
    h = {"2026-10-30": 1.0, "2026-11-02": 1.1, "2026-11-30": 1.2, "2026-12-01": 1.3, "2026-12-18": 1.0}
    assert z.month_ends_only(h) == {"2026-10-30": 1.0, "2026-11-30": 1.2, "2026-12-18": 1.0}


# ---------------------------------------------------------------- 事件檔、日曆、第二來源

def test_events_cannot_go_back_or_be_edited():
    e = {"dedup_key": ["a", "b", "2026-12-21"], "supersedes": None, "strategy": "a", "kind": "b", "trigger_date": "2026-12-21",
         "detected_on": "2026-12-28", "values": {}, "thresholds": None, "registration_sha": "", "ledger_sha": None, "after_the_fact": True}
    e["event_id"] = fw._event_id(e)
    older = {**e, "detected_on": "2026-12-27"}
    fc.check_events([older, e], "2026-12-28")
    for bad in ([e, older], [{**e, "values": {"x": 1}}], [{**e, "detected_on": "2026-12-29"}]):
        with pytest.raises(fc.CheckError):
            fc.check_events(bad, "2026-12-28")


def test_backfill_is_after_next_open():
    cal = ["2026-12-21", "2026-12-22", "2026-12-23"]
    runs = {"2026-12-21": "2026-12-22T08:59:00+08:00", "2026-12-22": "2026-12-23T09:00:00+08:00"}
    assert fc.backfilled(runs, cal, "tw") == ["2026-12-22"]
    assert fc.backfilled(runs, cal, "us") == []


def test_calendar_uses_real_days_then_plan():
    cal = fc.full_calendar(["2026-12-18", "2026-12-21", "2026-12-23"], "tw", ["2026-12-25"], "2026-12-29")
    assert cal == ["2026-12-18", "2026-12-21", "2026-12-23", "2026-12-24", "2026-12-28", "2026-12-29"]


def test_last_us_session():
    assert io_.last_us_session(datetime.fromisoformat("2026-12-26T07:00:00+08:00")) == "2026-12-24"
    assert io_.last_us_session(datetime.fromisoformat("2026-12-29T04:00:00+08:00")) == "2026-12-24"


def test_stockanalysis_open_column_and_split_basis():
    html = ("<table><thead><tr><th>Date</th><th>Open</th><th>High</th></tr></thead><tr><td><!--[-->Dec 21, 2026</td>"
            "<td>1,234.50</td><td>9</td></tr></table>")
    assert io_.parse_stockanalysis(html) == {"2026-12-21": 1234.5}
    with pytest.raises(data_.DataProblem):
        io_.parse_stockanalysis("<html>改版了</html>")
    o = {"2026-12-21|QLD": {"open": 100.0, "queried_at": "2026-12-22T07:00:00+08:00"}}
    assert io_.split_basis(o, {"QLD": [("2027-01-05", 2.0)]})["2026-12-21|QLD"]["open"] == 50.0


def test_recorded_trigger_is_never_withdrawn():
    ev = [{"strategy": "breakout", "kind": "e10_trigger",
           "values": {"kind": "pf12", "date": "2027-03-31", "value": 0.8, "limit": 1.0, "bench": None}}]
    got = fc.merge_e10([fw.E10Result((), {})], ev, "breakout")
    assert got.state == "triggered" and got.triggers[0].date == "2027-03-31"


def _trig(kind="lag_b", bench="0050", d="2027-06-30"):
    return fw.Trigger(kind, d, -0.2, -0.15, bench)


def test_two_triggers_same_day_are_one_event_and_do_not_grow():
    row = {"id": "core_satellite", "e9": {"state": "pending"}, "execution": {}, "window": {"end": "2027-12-17"}, "thresholds": {}}
    ev = []
    for day in ("2027-07-04", "2027-07-11", "2027-07-18"):
        e10 = fc.merge_e10([fw.E10Result((_trig(), _trig(bench="comp")), {})], ev, "core_satellite")
        assert len(e10.triggers) == 2
        trig = [{"kind": t.kind, "date": t.date, "value": t.value, "limit": t.limit, "bench": t.bench} for t in e10.triggers]
        ev += fw.new_events(ev, {**row, "e10": {"triggers": fc.one_event_a_day(trig)}}, day)
    assert len(ev) == 1 and ev[0]["values"]["also"][0]["bench"] == "comp"


def test_recorded_trigger_keeps_pass_from_happening():
    win = fw.Window("breakout", "tw", "2026-12-18", "2027-12-17", None, ())
    ok = fw.Verdict("pass", {"C9": {"applies": True, "required": True, "pass": True, "value": 0, "limit": 0, "note": ""}}, (), True)
    got = fc.not_looser(ok, fw.E10Result((_trig(),), {}), win)
    assert got.state == "fail" and got.final and got.checks["C9"]["pass"] is False
    assert fc.not_looser(ok, fw.E10Result((), {}), win) is ok


def test_infinite_profit_factor_can_be_saved(tmp_path):
    s = io_.Store(tmp_path)
    s.write_all({"forward_status.json": {"rows": [{"value": float("inf")}]}}, [])
    assert s.read("forward_status.json", None) == {"rows": [{"value": None}]}
    with pytest.raises(ValueError):  # 事件不能有這種數；一出錯就什麼都不寫
        s.write_all({"forward_status.json": {}}, [{"x": float("inf")}])
    assert s.read("forward_status.json", None) == {"rows": [{"value": None}]}


def test_second_opens_are_only_kept_encrypted(tmp_path, monkeypatch):
    monkeypatch.setenv("MARKET_KEY", "test-only")
    s = io_.Store(tmp_path)
    s.evidence("opens-us", json.dumps({"2026-12-21|QLD": {"open": 1.5}}).encode())
    assert s.opens("us") == {"2026-12-21|QLD": {"open": 1.5}} and s.opens("tw") == {}


def test_tw_expected_day():
    f = lambda s: io_.tw_expected(rh.at(s), "2026-12-18", ["2026-12-25", "2027-01-01"])  # noqa: E731
    assert f("2026-12-28T23:20") == ("2026-12-28", False) and f("2026-12-29T07:00") == ("2026-12-28", False)
    assert f("2027-01-03T18:00") == ("2026-12-31", True)


# ---------------------------------------------------------------- 填登記檔（只排練，不寫檔）

def test_amend_only_fills_three_shas(reg):
    dist = z.dump({"registration_sha256": fw._sha(z.REG.read_bytes()), "ref_ledger": {"sha256": "a" * 64}})
    now = datetime.fromisoformat("2026-12-28T12:00:00+08:00")
    if reg["distribution"]["dist_sha"]:
        with pytest.raises(SystemExit):
            z.amended(reg, dist, b"{}", now, {"tw": "2026-12-25", "us": "2026-12-24"})
        return
    new = z.amended(reg, dist, b"{}", now, {"tw": "2026-12-25", "us": "2026-12-24"})
    fw.require_frozen(new)
    back = json.loads(json.dumps(new))
    back["amendments"] = reg["amendments"]
    back["distribution"]["dist_sha"] = back["oc"]["oc_sha"] = back["r_lock"]["ref_ledger_sha"] = None
    assert back == reg


def test_real_registration_still_waits_or_is_complete(reg):
    """登記檔填好之前，每天的工作一定拒絕跑；填好之後，檔案要齊、檢查碼要對。"""
    if reg["distribution"]["dist_sha"] is None:
        with pytest.raises(fw.RegistrationError):
            io_.load_frozen()
    else:
        io_.load_frozen()
