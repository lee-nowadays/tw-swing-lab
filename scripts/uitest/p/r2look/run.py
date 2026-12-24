"""r2look 第二輪看畫面。env 的 SET：walk＝每頁五種寬度；pairs＝前一位的改前改後情境；old＝fixb、fixc、fixd 的腳本；look＝第一輪之後改的地方。只用虛構持股。"""
import os
import subprocess
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
out = Path(sys.argv[2])
S = os.environ.get("SET", "walk")
if S == "old":
    sys.path.insert(0, str(HERE))
    from kit import Env
    from lib import Walk
    w = Walk()
    ps = [subprocess.Popen([sys.executable, str(HERE / "old_b.py"), "http://x", str(out / "b")], stdout=subprocess.DEVNULL, env={**os.environ, "RC_PORT": "8300"})]
    es = []
    for k in ("c", "d"):
        e = Env(w, k, "2026-12-16 21:30:00")
        es.append(e)
        ps.append(subprocess.Popen([sys.executable, str(HERE / f"old_{k}.py"), e.direct, str(out / k)], stdout=subprocess.DEVNULL, stderr=open(out / f"err-{k}.txt", "w")))
    for p in ps:
        p.wait()
    for e in es:
        e.stop()
    os._exit(0)
for s in S.split("+"):
    subprocess.call([sys.executable, str(HERE / {"walk": "sheet5.py", "pairs": "check.py", "look": "look.py", "last": "last.py"}[s]), sys.argv[1], str(out if "+" not in S else out / s)])
