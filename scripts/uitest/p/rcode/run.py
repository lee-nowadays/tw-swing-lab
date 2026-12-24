"""rcode：審查合併後的版本。SET=old 重跑前一批的主要情境；SET=new 找新問題。只用虛構持股。"""
import os
import subprocess
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
out = Path(sys.argv[2])
if os.environ.get("SET") == "old":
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
    subprocess.call([sys.executable, str(HERE / "new2.py"), sys.argv[1], str(out / "n")], env={**os.environ, "RC_PORT": "8500"})
    os._exit(0)
sys.exit(subprocess.call([sys.executable, str(HERE / f"{os.environ.get('SET', 'new')}.py"), *sys.argv[1:]]))
