"""勝率補算（SPEC §9）。用法同 flip.py；先整支跑 flip.py 拿同一批交易。"""
import json
import runpy
import sys
from pathlib import Path

import numpy as np

DB, REPO, OUT = sys.argv[1:4]
tmp = str(Path(OUT).with_suffix(".tmp"))
sys.argv = ["flip.py", DB, REPO, tmp]
G = runpy.run_path(str(Path(REPO) / "research_flip/flip.py"))
Path(tmp).unlink()
D, TR, iO, COST, net = G["D"], G["TR"], G["iO"], G["COST"], G["net"]
R = lambda x, n=3: None if x is None or not np.isfinite(x) else round(float(x), n)  # noqa: E731
P = lambda x: R(100 * x)  # noqa: E731


def side(n_, w=None):
    """n_：淨報酬；w：權重。"""
    w = np.ones(len(n_)) if w is None else w
    W = w.sum()
    if W == 0:
        return None
    win = n_ > 0
    a = (n_[win] * w[win]).sum() / w[win].sum() if w[win].sum() else np.nan
    b = (n_[~win] * w[~win]).sum() / w[~win].sum() if w[~win].sum() else np.nan
    return {"win": R(100 * w[win].sum() / W, 1), "avg_win": P(a), "avg_loss": P(b), "mean": P((n_ * w).sum() / W),
            "need_win": R(100 * -b / (a - b), 1) if a - b > 0 else None}


def worst(n_):
    q = np.quantile(n_, 0.01)
    return [P(q), P(n_[n_ <= q].mean())]


RES, CLAIM = {}, []
for name, (k, g, di, e, o1, h1, xc) in TR.items():
    exits = {"open": g, "close": xc / e - 1}
    for tp in (.01, .02, .03):
        t = e * (1 + tp)
        exits[f"tp{tp*100:.0f}"] = np.where(h1 >= t, np.maximum(o1, t), xc) / e - 1
    b, s = COST["c2"]
    ever = h1 >= e * (1 + b) / (1 - s)
    r = {}
    for q, m in (("all", np.ones(len(g), bool)), ("is", di < iO), ("oos", di >= iO)):
        if not m.any():
            continue
        x = {"n": int(m.sum()), "gross_win": R(100 * (g[m] > 0).mean(), 1), "gross_flat": R(100 * (g[m] == 0).mean(), 1), "gross_mean": P(g[m].mean()),
             "worst1_c2": worst(net(g[m], "c2")), "ever_up_next_day": R(100 * ever[m].mean(), 1)}
        for en, v in exits.items():
            v = v[m]
            v = v[np.isfinite(v)]
            x[en] = {c: side(net(v, c)) for c in ("c1", "c2")}
        r[q] = x
    RES[name] = r
    for en in exits:
        for c in ("c1", "c2"):
            z = r["all"][en][c]
            if z["win"] > 50 and z["mean"] < 0:
                CLAIM.append([name, en, c, z] + [r[q][en][c] if q in r else None for q in ("is", "oos")])
    z = r["all"]
    print(f"{name:<28} n{z['n']:>7} 毛勝{z['gross_win']} c2勝{z['open']['c2']['win']} c1勝{z['open']['c1']['win']} 賺{z['open']['c2']['avg_win']} 賠{z['open']['c2']['avg_loss']} "
          f"均{z['open']['c2']['mean']} 最差{z['worst1_c2']} 曾賺{z['ever_up_next_day']} tp1 {z['tp1']['c2']['win']}/{z['tp1']['c2']['mean']}", flush=True)

# 漲停排隊
k, g, di, *_ = TR["L3 掛漲停價 碰到就成交（上限）"]
lock = D["C"][k] >= D["LU"][k] - 1e-6
Q = {}
for q, m in (("all", np.ones(len(g), bool)), ("is", di < iO), ("oos", di >= iO)):
    o = {"locked_share_pct": R(100 * lock[m].mean(), 1)}
    for nm, z in (("locked", m & lock), ("not_locked", m & ~lock)):
        o[nm] = {"n": int(z.sum()), "gross_win": R(100 * (g[z] > 0).mean(), 1), "gross_mean": P(g[z].mean()), "c1": side(net(g[z], "c1")),
                 "c2": side(net(g[z], "c2")), "worst1_c2": worst(net(g[z], "c2"))}
    for f in (0, .1, .25, .5, .75, .94, 1):
        w = np.where(lock[m], f, 1.0)
        o[f"q{f*100:.0f}"] = {c: side(net(g[m], c), w) for c in ("c1", "c2")}
        o[f"q{f*100:.0f}"]["filled_that_locked_pct"] = R(100 * (w * lock[m]).sum() / w.sum(), 1)
    Q[q] = o
print(json.dumps(Q, ensure_ascii=False))
print("勝率過半但平均賠：", len(CLAIM))
for c in CLAIM:
    print("  ", json.dumps(c, ensure_ascii=False))
json.dump({"results": RES, "queue": Q, "claim_win_over_half_but_losing": CLAIM}, open(OUT, "w"), ensure_ascii=False, indent=1)
