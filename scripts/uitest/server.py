"""UI 測試用：在 runner 上用完整資料庫快取建暫存 sqlite 網站資料庫，起後端，並把 build 好的前端一起放出來。
DATABASE_URL 只會是 runner 上的暫存 sqlite，不碰正式資料庫。用法：python scripts/uitest/server.py data/twswing.sqlite frontend/dist 8000
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

full, dist, port = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3])
tmp = Path(tempfile.mkdtemp()) / "uitest-web.sqlite"
os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
os.environ.pop("API_KEY", None)
assert os.environ["DATABASE_URL"].startswith("sqlite:///")

import uvicorn  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from twswing.web import daily, db  # noqa: E402
from twswing.web.api import app  # noqa: E402

last = sqlite3.connect(full).execute("SELECT MAX(date) FROM prices WHERE stock_id = '2330' AND volume > 0").fetchone()[0]  # 最後一個收齊的日子（試用回報：12/17 沒收齊）
eng = db.get_engine()
daily.bootstrap(full, engine=eng, until=last)
with eng.begin() as conn:  # 沒收齊的那天整天拿掉，網站各頁才會停在同一天
    for t in (db.prices, db.institutional, db.corporate_actions):
        conn.execute(db.delete(t).where(t.c.date > last))
days = sorted(db.read_df(eng, db.select(db.prices.c.date).where(db.prices.c.stock_id == daily.MARKET_ID)
                         .distinct())["date"])[-3:]
for d in days:
    daily.compute_and_store(eng, d, errors=[])
for mod in ("us_daily", "dashboard"):
    try:
        __import__(f"twswing.web.{mod}", fromlist=["main"]).main([])
    except SystemExit:
        pass
    except Exception as e:  # noqa: BLE001
        print(mod, "略過：", e)

app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    return FileResponse(dist / "index.html")


print("ready", flush=True)
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
