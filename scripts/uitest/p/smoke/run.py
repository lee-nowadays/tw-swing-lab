import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import ROUTES, Walk

w = Walk()
for size in ("phone", "desktop"):
    with w.page(size) as p:
        for r in ROUTES:
            w.attempt(p, f"看 {r}", lambda r=r: (w.go(p, r), w.shot(p, "page" + r.replace("/", "_")), {"outside": w.outside(p), "chars": len(w.text(p, "body"))})[-1])
