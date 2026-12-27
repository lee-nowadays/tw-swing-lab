"""第三關：2025～2026（第二輪已經看過，只用來否決）。工作代號 lock 開頭才讀得到。"""
from opt_lib import *  # noqa: F403
g = front(sys.argv[1], "new")
assert not g["X"]["locked"]
bk = Book(g, {"y2025": (2025, 2025), "y2026": (2026, 2026)})
want = json.load(open(ROOT + "/research_flip/r3/frozen3.json"))
variants(Fit(g), range(2025, 2027), bk, want["groups"])
bk.R = {k: v for k, v in bk.R.items() if k == "V0" or k in want["show"]}
bk.save(sys.argv[3], what="stage3 reused", last_day=str(g["dt"][-1].date()))
