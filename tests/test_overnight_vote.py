"""隔日沖投票版：上線版一點都不能變；投票版自己記、自己結算；兩版的比較只用同一批日子。假資料、不連網。"""

import hashlib
import json
from datetime import datetime

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import update

from test_overnight import A, B, C, TPE, UP, World
from twswing.overnight import lock, vote
from twswing.web import backup, db
from twswing.web import overnight as ov


def test_vote_is_frozen_and_only_the_model_differs():
    r, m = ov.registration(ov.VOTE), ov.registration()
    assert r["model_sha256"] == hashlib.sha256(vote.MODEL_PATH.read_bytes()).hexdigest()
    assert all(r[k] == m[k] for k in ("rule", "costs", "judge", "variants"))
    assert vote.MODEL_PATH.name in r["model_file"] and r["compare"] == {**r["compare"], "months": 12, "max_months": 18, "min_days": 200, "t": 1.65}
    lock.current(*vote.LOCK)
    assert set(lock.FILES[2:]) < set(vote.LOCK[1]) and len(vote.LOCK[1]) == 7


def test_live_version_lock_is_untouched():
    """上線版 12/28 開始記，這幾個檢查碼不能因為加了投票版而變。"""
    sha, amendments = lock.current()
    assert sha == "7306512ddabfd5608ca6053cf706d015eb846939e175d3cd755a7879fb03b548" and amendments == []


def test_vote_model_is_the_mean_of_eight():
    v = vote.load(sha=ov.registration(ov.VOTE)["model_sha256"])
    assert len(v.models) == 8 and len({m.meta["seed"] for m in v.models}) == 8
    assert all(m.meta["data_to"] == "2026-12-22" and m.x_names == v.models[0].x_names for m in v.models)

    class Side:
        x_names, g_names = v.models[0].x_names, v.models[0].g_names
        X, g = np.random.default_rng(1).normal(0, .1, (40, 87)), np.random.default_rng(2).normal(0, .1, len(v.models[0].g_names))
    each = [m.predict(Side) for m in v.models]
    assert v.predict(Side) == pytest.approx(np.mean(each, axis=0)) and np.std(each, axis=0).max() > 0
    from twswing.overnight.model import Model
    assert v.models[0].x_names == Model.load().x_names
    with pytest.raises(RuntimeError):
        vote.load(sha="0" * 64)


# ---------- 比較 ----------

def days(rows):
    return pd.DataFrame([{"date": d, "status": s, "net": n, "stock_id": i, "sell_date": x} for d, s, n, i, x in rows])


def test_paired_days():
    v = days([("d1", "bought", .02, "1", "d2"), ("d2", "none", None, None, None), ("d3", "missed", None, None, None), ("d4", "bought", -.01, "2", "d5"), ("d5", "bought", None, "3", None), ("d6", "none", None, None, None)])
    m = days([("d1", "bought", .01, "1", "d2"), ("d2", "bought", .03, "4", "d3"), ("d3", "bought", .5, "5", "d4"), ("d4", "not_filled", None, "6", None), ("d5", "none", None, None, None), ("d6", "none", None, None, None)])
    p = vote.paired(v, m)
    assert p["date"].tolist() == ["d1", "d2", "d4"]  # d3 有一版漏記；d5 還沒賣完，之後的先不算
    assert p["vote"].tolist() == [.02, 0, -.01] and p["main"].tolist() == [.01, .03, 0]
    assert p["main_id"].tolist() == ["1", "4", None]  # 沒買到的不算挑到同一檔
    assert vote.paired(v[v["date"] == "x"], m).empty


def test_compare_verdict():
    rule = ov.registration(ov.VOTE)["compare"]
    base = np.random.default_rng(4).normal(0, .02, 240)
    p = lambda d, n=240: pd.DataFrame({"vote": (base + d + np.random.default_rng(5).normal(0, .005, 240))[:n], "main": base[:n]})  # noqa: E731
    go = lambda x, today="2027-12-28": vote.compare(rule, "2026-12-28", today, x)["state"]  # noqa: E731
    assert (go(p(.002)), go(p(-.002)), go(p(0))) == ("vote", "main", "same")
    assert go(p(.002), "2027-12-27") == "running" and go(p(.002, 199)) == "running" and go(p(.002, 199), "2028-06-28") == "same"


# ---------- 兩版一起跑 ----------

class Two(World):
    vote_score = None

    def __init__(self, tmp_path, monkeypatch):
        super().__init__(tmp_path, monkeypatch)
        world = self

        class FakeVote:
            sha = "v" * 64

            def predict(self, side):
                return np.array([(world.vote_score or world.score).get(str(s), 0.0) for s in world.F.stock_id])
        monkeypatch.setattr(ov.vote, "load", lambda path=None, sha=None: FakeVote())
        self.asked_bars = 0

    def bars(self, ids, market):
        self.asked_bars += 1
        return super().bars(ids, market)

    def both(self, at):
        t = datetime.fromisoformat(at).replace(tzinfo=TPE)
        src = ov.Shared(self)
        return [ov.run(self.engine, src, now=lambda: t, tr=tr) for tr in (ov.MAIN, ov.VOTE)]

    def votes(self, variant="main"):
        return {r["date"]: r for r in ov.rows_of(self.engine, variant, ov.VOTE).to_dict("records")}


@pytest.fixture
def w(tmp_path, monkeypatch):
    return Two(tmp_path, monkeypatch)


def test_side_by_side(w):
    w.score, w.vote_score = {A: .02}, {B: .03}
    w.day("2026-12-28")
    assert w.both("2026-12-28T20:00") == [0, 0]
    assert w.asked_bars == 1  # 兩版用同一份盤中資料
    assert w.rows()["2026-12-28"]["stock_id"] == A and w.votes()["2026-12-28"]["stock_id"] == B
    w.day("2026-12-29", {A: UP, B: (-.01, 0, 0)})
    w.vote_score = {A: .03}
    w.both("2026-12-29T20:00")
    a, b = w.rows()["2026-12-28"], w.votes()["2026-12-28"]
    assert a["gross"] == pytest.approx(.02, abs=2e-3) and b["gross"] == pytest.approx(-.01, abs=2e-3)
    v, m = ov.view(w.engine, ov.VOTE), ov.view(w.engine)
    assert v["name"] == "隔日沖投票版" and v["start_on"] == m["start_on"] == "2026-12-28"
    assert "versus" not in m
    x = v["versus"]
    assert (x["days"], x["both"], x["same"], x["state"]) == (1, 1, 0, "running")
    assert x["vote"]["return"] == pytest.approx(b["net"]) and x["main"]["return"] == pytest.approx(a["net"])
    assert x["main_curve"][-1]["ret"] == pytest.approx(a["net"], abs=1e-6)


def test_late_start_ignores_earlier_live_days(w):
    """投票版晚幾天上線：上線版之前的紀錄不拿來比。"""
    w.score = {A: .02}
    w.day("2026-12-28")
    w.run("2026-12-28T20:00")
    w.day("2026-12-29", {A: UP})
    w.run("2026-12-29T20:00")
    w.day("2026-12-30", {A: UP})
    w.both("2026-12-30T20:00")
    assert list(w.votes()) == ["2026-12-30"] and len(w.rows()) == 3
    assert ov.view(w.engine, ov.VOTE)["versus"] is None  # 還沒有賣完的同一天
    w.day("2026-12-31", {A: UP})
    w.both("2026-12-31T20:00")
    x = ov.view(w.engine, ov.VOTE)["versus"]
    assert x["days"] == 1 and x["same"] == 1 and x["vote"] == x["main"]  # 挑同一檔就一模一樣


def test_live_version_is_the_same_with_or_without_vote(tmp_path, monkeypatch):
    """同樣的行情，跑不跑投票版，上線版存的每一欄都一樣。"""
    got = []
    for k in (0, 1):
        (tmp_path / str(k)).mkdir()
        x = Two(tmp_path / str(k), monkeypatch)
        x.score, x.vote_score = {A: .02, B: .01}, {C: .05}
        for i, (d, mv) in enumerate([("2026-12-28", None), ("2026-12-29", {A: UP, C: (-.1, -.1, -.1)}), ("2026-12-30", {A: (-.1, -.1, -.1), C: None}), ("2026-12-31", {A: (0, 0, 0), C: None})]):
            x.day(d, mv)
            x.both(f"{d}T20:00") if k else x.run(f"{d}T20:00")
        got.append(ov.rows_of(x.engine).drop(columns=["code_sha", "sha", "settle_sha"]).to_dict("records"))
        if k:
            assert x.votes()["2026-12-31"]["status"] == "held"  # 投票版的停牌還沒賣掉，上線版照常
    assert json.dumps(got[0], default=str) == json.dumps(got[1], default=str) and len(got[0]) == 12


def test_broken_vote_does_not_hurt_the_live_version(w, monkeypatch, capsys):
    w.score = {A: .02}
    w.day("2026-12-28")
    monkeypatch.setattr(ov, "Sources", lambda: w)
    real, t = ov.run, datetime(2026, 12, 28, 20, tzinfo=TPE)
    monkeypatch.setattr(ov, "run", lambda src, tr: real(w.engine, src, now=lambda: t, tr=tr))
    monkeypatch.setattr(ov.vote, "load", lambda path=None, sha=None: 1 / 0)
    assert ov.main() == 1  # 看得到出錯
    assert w.rows()["2026-12-28"]["status"] == "bought" and w.votes() == {}
    assert A not in "".join(capsys.readouterr())


def test_backup_keeps_vote_days(w, tmp_path):
    w.score = {A: .02}
    w.day("2026-12-28")
    w.both("2026-12-28T20:00")
    data = json.loads(json.dumps(backup.export(w.engine)))
    assert len(data["tables"]["overnight_vote_days"]) == 3 and data["kv"]["overnight_vote"]["start"] == "2026-12-28"


def test_compare_result_is_kept(w):
    reg = ov.registration(ov.VOTE)
    db.set_kv(w.engine, ov.VOTE.kv, {"start": "2026-12-28"})
    assert ov.compare(w.engine, reg, "2027-06-01")["state"] == "running" and db.get_kv(w.engine, ov.KV_COMPARE) is None
    assert ov.compare(w.engine, reg, "2028-06-28")["state"] == "same"  # 18 個月還湊不滿
    assert db.get_kv(w.engine, ov.KV_COMPARE)["on"] == "2028-06-28"
    assert ov.compare(w.engine, reg, "2029-01-01")["on"] == "2028-06-28"


def test_edited_vote_row_is_noticed(w):
    w.score = {A: .02}
    w.day("2026-12-28")
    w.both("2026-12-28T20:00")
    with w.engine.begin() as c:
        c.execute(update(db.overnight_vote_days).values(buy=1.0))
    assert w.both("2026-12-28T21:00") == [0, 1]


def test_verdict_waits_for_the_stuck_loser(w):
    """滿 12 個月那天還有賣不掉的：先不下結論（那筆多半是大賠），賣掉以後才定案。"""
    reg = ov.registration(ov.VOTE)
    db.set_kv(w.engine, ov.VOTE.kv, {"start": "2025-12-29"})
    ds = [d.date().isoformat() for d in pd.bdate_range("2025-12-29", periods=230)]
    rng = np.random.default_rng(8)
    for tr, up in ((ov.VOTE, .006), (ov.MAIN, 0)):
        rows = [{"variant": "main", "date": d, "status": "bought", "stock_id": A, "buy": 1.0, "sell_date": n, "net": float(x)}
                for d, n, x in zip(ds, ds[1:] + ["2026-12-28"], rng.normal(up, .01, len(ds)))]
        assert ov.save_rows(w.engine, rows, tr)
    stuck = db.overnight_vote_days
    with w.engine.begin() as c:
        c.execute(update(stuck).where(stuck.c.date == ds[-1]).values(sell_date=None, net=None))
    assert ov.compare(w.engine, reg, "2026-12-29")["state"] == "running" and db.get_kv(w.engine, ov.KV_COMPARE) is None
    assert ov.versus(w.engine, reg, "2025-12-29", ["2025-12-29", "2026-12-29"])["judge_on"] == "2027-06-29"  # 延到最後期限，不寫過去的日期
    with w.engine.begin() as c:
        c.execute(update(stuck).where(stuck.c.date == ds[-1]).values(sell_date="2026-12-29", net=-.19))
    assert ov.compare(w.engine, reg, "2026-12-29")["state"] == "vote"
    assert len(ov.pairs(w.engine, "2025-12-29")) == 230


def test_flag_error_does_not_stop_the_vote_run(w, monkeypatch):
    w.score = {A: .02}
    w.day("2026-12-28")
    real = ov.flag
    monkeypatch.setattr(ov, "flag", lambda e, d, n, tr=ov.MAIN: 1 / 0 if tr.is_vote else real(e, d, n, tr))
    assert w.both("2026-12-28T20:00") == [0, 0] and w.votes()["2026-12-28"]["status"] == "bought"
