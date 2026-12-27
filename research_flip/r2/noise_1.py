"""核對：還原價每檔乘上隨機常數（數學上什麼都沒變，只有小數捨入和平手會變），重訓後 B1／B5／A5 的數字晃多少。
只用 2024 年以前。用來判斷 lock_1 的 2022～2024 和舊結果的小差異是不是捨入造成的。"""
import json, os, sys, types, zlib
r2 = sys.argv[2] + "/research_flip/r2"
sys.path.insert(0, r2)
import numpy as np, pandas as pd
assert os.environ.get("LOCKBOX") != "1"
s = open(r2 + "/lib.py").read()
a = "F = np.r_[np.cumprod(step[::-1])[::-1][1:], 1.0]"
assert s.count(a) == 1
RNG = [None]
s = s.replace(a, a + "\n    F = F * (1.0 if RNG[0] is None else float(RNG[0].uniform(.3, 3)))")
m = types.ModuleType("lib"); m.__file__ = r2 + "/lib.py"; m.RNG = RNG; sys.modules["lib"] = m
exec(compile(s, "lib.py", "exec"), m.__dict__)
from exec_lib import front  # noqa: E402
out, res = sys.argv[3], {}
part = int(out[:-5].split("_")[-1])
for seed in ([0, 1, 2] if part == 0 else [3, 4, 5] if part == 1 else [6, 7, 8]):
    RNG[0] = np.random.default_rng(seed) if seed else None
    g = front(sys.argv[2], range(2018, 2025))
    D, ok, di, YR, raw, PR = (g[k] for k in ("D", "ok", "di", "YR", "raw", "PR"))
    for nm, p, th, n in (("B1", "B-S", .007, 1), ("B5", "B-S", .010, 5), ("A5", "A-S", .010, 5)):
        k = np.where(m.topn(D, PR[p], n, ok & (PR[p] > th)))[0]
        y = YR[di[k]]; x = m.net(raw[k], "c2"); o = {}
        for q, z in (("dev", y <= 2021), ("val", y >= 2022), ("all", y > 0)):
            dm = pd.Series(x[z]).groupby(di[k][z]).mean().values
            o[q] = [int(z.sum()), len(dm), round(100 * float(x[z].mean()), 3), round(100 * float(dm.mean()), 3), m.nw_t(dm)]
        res[f"{seed}{'(原樣)' if seed == 0 else ''} {nm}"] = o
        print(seed, nm, o, flush=True)
json.dump({"cols": ["n", "days", "c2", "c2_day", "t"], "r": res}, open(out, "w"), ensure_ascii=False, indent=1)
