"""整條接起來跑：真的連接器（本機的 Worker）→ 真的後端 → 網頁自己的算法（資產頁、今天頁）。數字都是編的，不連外網。

步驟和檢查在 voice_site_flow.mjs；這裡只準備資料庫、把後端開起來。
"""
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from hc_holdings_helper import PG, fresh_url
from twswing.web import api, db

ROOT = Path(__file__).resolve().parents[1]
FLOW = ROOT / "tests" / "voice_site_flow.mjs"
READY = shutil.which("node") and (ROOT / "mcp" / "node_modules").exists() and (ROOT / "frontend" / "node_modules").exists()
DAY = "2026-01-05"


def seed(e):
    db.upsert(e, db.stocks, [{"stock_id": k, "name": n} for k, n in (("0050", "元大台灣50"), ("00631L", "元大台灣50正2"), ("9991", "測試甲"))])
    db.upsert(e, db.prices, [{"stock_id": k, "date": DAY, "open": c, "high": c * 1.05, "low": c * 0.95, "close": c, "volume": 1000, "turnover": 1000}
                             for k, c in (("0050", 100.0), ("00631L", 50.0), ("9991", 20.0), ("TAIEX", 20000.0))])
    db.upsert(e, db.market_daily, [{"date": DAY, "light": "red", "score": 1.0, "exposure": 0.0, "stock_exposure": 0.0, "etf_on": False,
                                    "detail": {"etf_target": "0050"}}])
    db.set_kv(e, "us_dashboard", {"date": DAY, "indexes": {"TWD=X": {"close": 30.0, "date": DAY}}})


@pytest.mark.skipif(not READY, reason="沒有 node，或 mcp/、frontend/ 沒有 npm install")
def test_connector_backend_and_pages_agree(tmp_path, monkeypatch):
    import uvicorn

    with fresh_url(tmp_path) as url:
        e = db.get_engine(url)
        db.init_db(e)
        seed(e)
        monkeypatch.setattr(api, "_engine", e)
        monkeypatch.setenv("API_KEY", "k")
        monkeypatch.delenv("RENDER", raising=False)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=port, log_level="warning"))
        t = threading.Thread(target=server.run, daemon=True)
        t.start()
        try:
            until = time.time() + 20
            while not server.started and time.time() < until:
                time.sleep(0.05)
            r = subprocess.run(["node", "--test", str(FLOW)], capture_output=True, text=True, encoding="utf-8", timeout=170,
                               env={**os.environ, "SITE": f"http://127.0.0.1:{port}", "AT_ONCE": "1" if PG else ""})
            assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-2000:]
            assert "# fail 0" in r.stdout and "# pass 0" not in r.stdout
        finally:
            server.should_exit = True
            t.join(10)
            e.dispose()
