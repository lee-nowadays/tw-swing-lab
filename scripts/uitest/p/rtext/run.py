"""rtext 第三輪：大盤不是轉弱的日子，每日更新會存 ETF 那列；看 0050／00631L 個股頁顯示什麼。"""
import os
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk
w = Walk()
SITE = Path(__file__).resolve().parents[5] / "site"
r = subprocess.run([sys.executable, "-c", "from twswing.web import daily, db\ne=db.get_engine()\nfor d in ('2026-09-30','2026-11-16'):\n  m=daily.compute_and_store(e,d,step_accounts=False)\n  print(d,m['light'],m['detail']['etf_target'])"],
                   cwd=str(SITE), env={**os.environ, "DATABASE_URL": "sqlite:////tmp/web.sqlite"}, capture_output=True, text=True)
w.rec("算", out=r.stdout[-400:], err=r.stderr[-300:])
with w.page("phone") as p:
    for sid in ("00631L", "0050"):
        def f():
            w.go(p, f"/stock/{sid}", 0.9)
            p.evaluate("() => document.querySelectorAll('main details').forEach(d => { d.open = true; })")
            w.shot(p, "g-" + sid)
            return [x for x in w.text(p).split("\n") if "策略" in x or "新買點" in x or "停損" in x]
        w.attempt(p, sid, f)
