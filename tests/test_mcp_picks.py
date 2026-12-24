"""連接器的 get_todays_picks（mcp/src/picks.js）：用後端真的算出來的 /api/today、/api/freshness 走一遍（假行情）。"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthetic import fake_universe
from twswing.analysis.patterns import PatternParams
from twswing.data.store import Store
from twswing.sim.portfolios import StrategyConfig
from twswing.web import api, daily, db

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="沒有 node")

RUN = """
import { buildPicks } from %s;
let s = ""; for await (const c of process.stdin) s += c;
const { today, freshness, now } = JSON.parse(s);
console.log(JSON.stringify(buildPicks(today, freshness, new Date(now))));
"""


def build(today, freshness, now):
    code = RUN % json.dumps((ROOT / "mcp" / "src" / "picks.js").as_uri())
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8",
                       input=json.dumps({"today": today, "freshness": freshness, "now": now}))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_node_unit_tests():
    r = subprocess.run(["node", "--test", str(ROOT / "mcp" / "test" / "picks.test.mjs")], capture_output=True, text=True,
                       encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr


def test_note_matches_config():
    """說明寫「收盤跌破才算停損」：設定改了要一起改。"""
    assert json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))["stop_mode"] == "close"


def test_from_backend(tmp_path, monkeypatch):
    prices, inst, rev, info = fake_universe(90, start="2024-01-01")
    store = Store(tmp_path / "full.sqlite")
    store.upsert("prices", prices[prices["stock_id"] != "00631L"])
    store.upsert("institutional", inst)
    store.upsert("month_revenue", rev)
    store.upsert("stocks", info.assign(market="twse", industry="半導體業", delisted_on=None)
                 [["stock_id", "name", "market", "industry", "delisted_on"]])
    store.close()
    cfg = StrategyConfig.load()  # 條件放寬，確定假資料最後一天有候選
    cfg.patterns = {"breakout": PatternParams.from_dict({"pattern": "breakout", "trail_ma": 50, "max_stop": 0.1,
                                                         "opts": {"n": 20, "vol": 1.0}})}
    cfg.save(tmp_path / "strategy.json")
    monkeypatch.setattr(daily, "CONFIG_PATH", tmp_path / "strategy.json")
    eng = db.get_engine(f"sqlite:///{tmp_path / 'web.sqlite'}")
    daily.bootstrap(str(tmp_path / "full.sqlite"), engine=eng, until="2026-12-16")
    daily.compute_and_store(eng, "2026-12-16", step_accounts=False)
    daily.save_freshness(eng, set(), {}, [], [])
    monkeypatch.setattr(api, "_engine", eng)
    monkeypatch.setenv("API_KEY", "secret")
    client, h = TestClient(api.app), {"X-Api-Key": "secret"}
    client.post("/api/holdings", headers=h, json={"stock_id": "2330", "shares": 4321, "cost": 1})
    today, fresh = (client.get(p, headers=h).json() for p in ("/api/today", "/api/freshness"))

    r = build(today, fresh, "2026-12-17T07:24:00+08:00")
    listed = [p for p in today["picks"] if p["kind"] == "stock"]
    assert r["status"] == "ok" and r["for_date"] == "2026-12-17" and r["data_date"] == "2026-12-16"
    assert [p["code"] for p in r["picks"]] == [p["stock_id"] for p in listed] and 0 < len(listed) <= 5
    for p in r["picks"]:
        assert p["name"] and "新高突破" in p["reason"] and 0 < p["stop"] < p["close"]
    assert r["rules"] == [{"name": "新高突破", "state": "模擬實驗", "since": "2026-12-18", "until": "2027-12-17"}]
    assert "4321" not in json.dumps(r)

    late = build(today, fresh, "2026-12-18T07:24:00+08:00")  # 隔天沒更新：不列
    assert late["status"] == "stale" and late["picks"] == []
