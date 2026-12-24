"""UI 測試用。兩種用法，DATABASE_URL 都只會是 runner 上的暫存 sqlite，不碰正式資料庫：
  建資料庫：server.py data/twswing.sqlite - 0 /tmp/seed.sqlite   （完整資料庫快取 → 網站資料庫）
  起網站：  server.py - frontend/dist 8000 /tmp/web.sqlite
"""
import os
import sqlite3
import sys
from pathlib import Path

full, dist, port, dbfile = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
os.environ["DATABASE_URL"] = f"sqlite:///{dbfile}"
os.environ.pop("API_KEY", None)
from twswing.web import daily, db  # noqa: E402

if full != "-":
    last = sqlite3.connect(full).execute("SELECT MAX(date) FROM prices WHERE stock_id = '2330' AND volume > 0").fetchone()[0]
    eng = db.get_engine()
    daily.bootstrap(full, engine=eng, until=last)
    with eng.begin() as conn:  # 沒收齊的那天整天拿掉，網站各頁才會停在同一天
        for t in (db.prices, db.institutional, db.corporate_actions):
            conn.execute(db.delete(t).where(t.c.date > last))
    days = sorted(db.read_df(eng, db.select(db.prices.c.date).where(db.prices.c.stock_id == daily.MARKET_ID).distinct())["date"])[-3:]
    for d in days:
        daily.compute_and_store(eng, d, errors=[])
    for mod in ("us_daily", "dashboard"):
        try:
            __import__(f"twswing.web.{mod}", fromlist=["main"]).main([])
        except SystemExit:
            pass
        except Exception as e:  # noqa: BLE001
            print(mod, "略過：", e)
    print("資料到", last)
    sys.exit(0)

import uvicorn  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from twswing.web.api import app  # noqa: E402

app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    f = dist / path
    return FileResponse(f if path and f.is_file() and dist in f.resolve().parents else dist / "index.html")


uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
