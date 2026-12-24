"""srv.py DIST PORT DBURL：起網站（哪一版後端看 PYTHONPATH）。DBURL 只會是 runner 上的暫存資料庫。"""
import os, sys
from pathlib import Path
dist, port, url = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
os.environ["DATABASE_URL"] = url
os.environ.pop("API_KEY", None)
import uvicorn  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
import twswing  # noqa: E402
from twswing.web.api import app  # noqa: E402
print("後端", twswing.__path__[0], "前端", dist, url.split(":")[0], flush=True)
app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    f = dist / path
    return FileResponse(f if path and f.is_file() else dist / "index.html")


uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
