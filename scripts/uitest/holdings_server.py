"""持倉頁操作測試用：全新的暫存 sqlite，只放虛構的 3 檔 ETF 和虛構價格，起後端和前端。
不需要完整資料庫、不讀任何 secret、不碰正式資料庫。用法：python holdings_server.py frontend/dist 8000
"""
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

dist, port = Path(sys.argv[1]), int(sys.argv[2])
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp()) / 'holdings-web.sqlite'}"
os.environ.pop("API_KEY", None)

import uvicorn  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from twswing.web import db  # noqa: E402
from twswing.web.api import app  # noqa: E402

eng = db.get_engine()
db.metadata.create_all(eng)
# 價格是編的，不是真的行情
FAKE = {"0056": ("元大高股息", 40.0), "00878": ("國泰永續高股息", 25.0), "006208": ("富邦台50", 150.0), "TAIEX": ("加權指數", 20000.0)}
days = [date.today() - timedelta(days=i) for i in range(400, 0, -1)]
days = [d.isoformat() for d in days if d.weekday() < 5]
with eng.begin() as conn:
    cols = {c.name for c in db.stocks.columns}
    pcols = {c.name for c in db.prices.columns}
    for sid, (name, px) in FAKE.items():
        conn.execute(db.stocks.insert().values(**{k: v for k, v in {"stock_id": sid, "name": name}.items() if k in cols}))
        conn.execute(db.prices.insert(), [{k: v for k, v in {"stock_id": sid, "date": d, "open": px, "high": px, "low": px, "close": px,
                                                             "volume": 1000}.items() if k in pcols} for d in days])

app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    return FileResponse(dist / "index.html")


print("ready", flush=True)
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
