"""前端「記一筆」存之前先算給人看（frontend/src/ledger.js）和後端要算得一樣：
兩邊跑同一份例子，前端那邊在 frontend/tests/record-ledger.test.js。後面的整套流程也拿後端真的存的結果比。"""
import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from twswing.web import api
from twswing.web.ledger import derive

ROOT = Path(__file__).resolve().parent.parent
CASES = json.loads((ROOT / "tests/fixtures/ledger-cases.json").read_text(encoding="utf-8"))
close = lambda a, b: a == b if a is None or b is None else a == pytest.approx(b, abs=1e-5)  # noqa: E731


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_same_cases_as_frontend(case):
    if case.get("error"):
        with pytest.raises(ValueError):
            derive(case["entries"])
        return
    r = derive(case["entries"])
    assert (r["shares"], r["dividends"]) == (case["shares"], case["dividends"])
    assert close(r["cost"], case["cost"])
    assert [x["after_shares"] for x in r["rows"]] == [a[0] for a in case["after"]]
    assert all(close(x["after_cost"], a[1]) for x, a in zip(r["rows"], case["after"]))


# 一步一步記，每一步先問前端會變成多少，再真的存進後端，兩邊要一樣
STEPS = [
    {"kind": "buy", "date": "2026-05-06", "shares": 1000, "price": 39.5},
    {"kind": "cash_dividend", "date": "2026-07-21", "amount": 3210},
    {"kind": "sell", "date": "2026-08-03", "shares": 700, "price": 41.15},
    {"kind": "stock_dividend", "date": "2026-08-10", "shares": 115},
    {"kind": "match", "shares": 2500, "price": 36.2},
    {"kind": "match", "shares": 2500, "price": 36.4},
    {"kind": "sell", "date": "2026-07-01", "shares": 100, "price": 38},
    {"kind": "buy", "date": "2026-06-01", "shares": 500, "price": 30},
    {"kind": "sell", "date": "2026-05-01", "shares": 2100, "price": 38},
    {"kind": "transfer_in", "date": "2026-12-20", "shares": 300},
    {"kind": "sell", "date": "2026-12-20", "shares": 50, "price": 38},
    {"kind": "match", "shares": 500, "price": 40},
    {"kind": "sell", "date": "2026-12-21", "shares": 500, "price": 41},
]


def preview(was, act, today):
    code = (f"import {{ after }} from {json.dumps((ROOT / 'frontend/src/ledger.js').as_uri())};"
            f"let r; try {{ r = after({json.dumps(was)}, {json.dumps(act)}, {{ discount: 0.6, today: {json.dumps(today)} }}); }} catch (e) {{ r = {{ error: e.message }}; }}"
            "console.log(JSON.stringify(r));")
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(not (ROOT / "frontend/node_modules/vue").exists(), reason="前端套件沒裝（npm ci）")
def test_preview_matches_backend_step_by_step(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 't.sqlite'}")
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setattr(api, "_engine", None)
    c = TestClient(api.app)
    today = api.datetime.now(api.TAIPEI).date().isoformat()
    hid = c.post("/api/holdings", json={"stock_id": "0056", "shares": 2000, "cost": 35, "bought_on": "2025-03-10"}).json()["id"]
    for act in STEPS:
        h = c.get("/api/holdings").json()[0]
        log = c.get(f"/api/holdings/{hid}/entries").json()
        if log["summary"] and not log["summary"]["cost_known"]:
            h["cost"] = None
        want = preview({"h": h, "entries": log["entries"]}, act, today)
        kind = act["kind"]
        if kind == "sell":
            r = c.post(f"/api/holdings/{hid}/sell", json={"shares": act["shares"], "price": act["price"], "sold_on": act["date"]})
        elif kind == "match":
            r = c.put(f"/api/holdings/{hid}/match", json={"shares": act["shares"], "cost": act["price"]})
        else:
            r = c.post(f"/api/holdings/{hid}/entries", json=act)
        assert (r.status_code == 200) == ("error" not in want), (act, r.text, want)
        if "error" in want:
            continue
        got = c.get(f"/api/holdings/{hid}/entries").json()
        assert got["summary"]["shares"] == want["h"]["shares"], act
        assert close(got["summary"]["cost"], want["h"]["cost"]) or got["summary"]["cost"] == pytest.approx(want["h"]["cost"], abs=1e-4), act
        assert got["summary"]["dividends"] == want["dividends"], act
        if kind == "sell":
            assert want["sale"]["pnl"] == pytest.approx(r.json()["pnl"], abs=0.02), act
            assert want["sale"]["fees"] == pytest.approx(r.json()["fees"], abs=0.02), act


def test_transfer_without_price_forgets_the_old_average(tmp_path, monkeypatch):
    """轉入沒填均價：均價變成不知道，之後賣出也不拿舊均價算賺賠；補上均價就又算得出來。賣出紀錄有股票名稱。"""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 't.sqlite'}")
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setattr(api, "_engine", None)
    c = TestClient(api.app)
    with api.engine().begin() as conn:
        conn.execute(api.db.stocks.insert().values(stock_id="0056", name="元大高股息"))
    hid = c.post("/api/holdings", json={"stock_id": "0056", "shares": 500, "cost": 22, "bought_on": "2026-01-05"}).json()["id"]
    row = lambda: c.get("/api/holdings").json()[0]  # noqa: E731
    assert c.post(f"/api/holdings/{hid}/entries", json={"kind": "transfer_in", "date": "2026-02-01", "shares": 2000}).status_code == 200
    assert (row()["shares"], row().get("cost")) == (2500, None)
    r = c.post(f"/api/holdings/{hid}/sell", json={"shares": 100, "price": 25, "sold_on": "2026-03-02"}).json()
    assert (r["left"], r["pnl"]) == (2400, None)
    assert c.get("/api/trades").json()[0]["name"] == "元大高股息"
    c.put(f"/api/holdings/{hid}/match", json={"shares": 2400, "cost": 21.5})
    assert row()["cost"] == 21.5
