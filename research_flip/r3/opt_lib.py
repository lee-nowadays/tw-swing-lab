"""第三輪共用（規則見 SPEC3.md）：讀資料、B-S 預測的各種訓練法、把每天的交易換成整個帳戶的報酬、和 V0 成對比較。"""
import json, os, sqlite3, sys, time
import numpy as np, pandas as pd

ROOT = sys.argv[2]
sys.path.insert(0, ROOT + "/research_flip/r2")
from sklearn.ensemble import HistGradientBoostingRegressor  # noqa: E402
from sklearn.linear_model import Ridge  # noqa: E402

US5 = ["us_prev_TSM", "us_prev_^GSPC", "us_prev_^IXIC", "us_prev_^SOX", "us_prev_^VIX"]
F6, F1 = .001425 * .6, .001425
COST = {"c2": (F6 + .001, F6 + .004), "slip2": (F6 + .002, F6 + .005), "full": (F1 + .001, F1 + .004)}
T0 = time.time()
MAXGAP = {"new": .25, "old": .075}


def front(db, kind):
    """select_1 到訓練之前的部分。kind＝old：漲跌停 7%、2006 年起、超過漲跌停的隔夜報酬當資料錯。"""
    r2 = ROOT + "/research_flip/r2/"
    lib = open(r2 + "lib.py", encoding="utf-8").read()
    src = open(r2 + "select_1.py", encoding="utf-8").read()
    src = src[:src.index('for nm, f, m in (("A", fA, MA)')]

    def rep(s, a, b, n=1):
        assert s.count(a) == n, (a, s.count(a))
        return s.replace(a, b)
    lib = rep(lib, 'f = {"date": dt,', 'f = {"AC6": lag(AC, 6), "AC30": lag(AC, 30), "date": dt,')
    if kind == "old":
        lib = rep(rep(lib, "ref * 1.1)", "ref * 1.07)"), "ref * 0.9)", "ref * 0.93)")
        lib = rep(rep(lib, "2014-06-01", "2005-01-01"), 'start="2015-07-01"', 'start="2006-07-01"')
        src = rep(src, "np.abs(raw) < .25", "np.abs(raw) < .075")
    src = rep(src, 'us = sorted(k for k in M if k.startswith("us_prev_") and np.isfinite(M[k]).mean() > .9)', "us = list(US_)")
    src = rep(src, "from lib import *  # noqa: E402,F403\n", "")
    lg = {"__name__": "lib_front"}
    exec(compile(lib, "lib_front", "exec"), lg)
    g = {k: v for k, v in lg.items() if not k.startswith("__")}
    g.update({"__name__": "select_front", "US_": US5})
    old, sys.argv = sys.argv, [sys.argv[0], db, ROOT]
    exec(compile(src, "select_front", "exec"), g)
    sys.argv = old
    if os.environ.get("QUICK"):
        g["HP"].update(max_iter=15, learning_rate=.3)     # 只給假資料測程式用
    g["D0"] = pd.Timestamp("2006-07-01" if kind == "old" else "2015-07-01")
    return g


class Fit:
    def __init__(s, g):
        s.g = g
        s.Z = g["mat"](g["fB"], g["MB"])
        G = np.column_stack(list(g["MB"].values())).astype(float)
        G[~np.isfinite(G)] = np.nan
        s.G = G

    def run(s, years, step="Y", seed=None, half=None):
        """回傳每列的預測和每天的大盤預測。step：Y 每年、Q 每季重訓；seed：抽 80% 的日子；half：近的日子權重大（半衰期，年）。"""
        g, Z, G = s.g, s.Z, s.G
        ok, U, raw, um, di, dt, YR, T, N = (g[k] for k in ("ok", "U", "raw", "um", "di", "dt", "YR", "T", "N"))
        p, pm = np.full(N, np.nan), np.full(T, np.nan)
        qt = dt.quarter.values
        folds = [(Y, q) for Y in years for q in ((1, 2, 3, 4) if step == "Q" else (0,))]
        for Y, q in folds:
            b = dt.searchsorted(pd.Timestamp(Y, 3 * max(q, 1) - 2, 1)) - 5
            dte = (YR == Y) & ((qt == q) | (q == 0))
            keep = np.ones(T, bool)
            if seed is not None:
                keep = np.random.default_rng(1000 * seed + Y).random(T) < .8
            tr, te = ok & (di < b) & keep[di], U & dte[di]
            if tr.sum() < 5000 or not te.any():
                continue
            e = raw[tr] - um[di[tr]]
            y = np.clip(e, *np.quantile(e, [.005, .995]))
            hp = {**g["HP"], "random_state": seed or 0}
            age = (b - np.arange(T)) / 245
            w = None if half is None else .5 ** (age[di[tr]] / half)
            p[te] = HistGradientBoostingRegressor(**hp).fit(Z[tr], y, sample_weight=w).predict(Z[te])
            d = np.where(np.isfinite(um) & (np.arange(T) < b) & (dt >= g["D0"]) & keep)[0]
            a, c = g["zs"](G[d], G[dte])
            pm[dte] = Ridge(alpha=100.).fit(a, np.clip(um[d], *np.quantile(um[d], [.005, .995])), sample_weight=None if half is None else .5 ** (age[d] / half)).predict(c)
        print(f"訓練 {step} seed={seed} half={half} {time.time()-T0:.0f}s", flush=True)
        return p + pm[di], pm


def net(g, c):
    b, s = COST[c]
    return (1 + g) * (1 - s) / (1 + b) - 1


def choose(g, p, n=1, th=.007, tick=False, excl=False, adv=None, mkt=None, vol=False):
    """回傳（列、資金比例）。"""
    D, di = g["D"], g["di"]
    with np.errstate(invalid="ignore"):
        m = g["ok"] & (p > th)
        if tick:
            m = m & (g["tick"](D["C"]) / D["C"] <= .002)
        if excl:
            m = m & ~((D["AC"] / D["AC6"] - 1 > .25) | (D["AC"] / D["AC30"] - 1 > 1.))
        if adv:
            m = m & (D["adv20"] >= adv)
        if mkt is not None:
            m = m & (mkt[di] > 0)
    k = np.where(g["topn"](D, p, n, m))[0]
    w = 1 / np.bincount(di[k], minlength=g["T"])[di[k]] if len(k) else np.zeros(0)
    if vol:
        w = w * np.minimum(1, .025 / np.maximum(D["vol20"][k], 1e-4))
    return k, w


class Book:
    """days：要算的交易日（布林）。"""

    def __init__(s, g, segs):
        s.g, s.segs, s.R = g, segs, {}
        s.day = {q: np.where((g["YR"] >= a) & (g["YR"] <= b))[0] for q, (a, b) in segs.items()}
        s.day["all"] = np.sort(np.concatenate(list(s.day.values())))
        s.S = {}

    def stat(s, r):
        c = np.cumprod(1 + r)
        return {"cagr": round(100 * (c[-1] ** (245 / len(r)) - 1), 1), "mdd": round(100 * float((c / np.maximum(np.maximum.accumulate(c), 1) - 1).min()), 1),
                "sharpe": round(float(r.mean() / r.std() * 245 ** .5), 3) if r.std() > 0 else None, "day_mean": round(100 * float(r.mean()), 4)}

    def add(s, name, k, w):
        g = s.g
        di, raw, T = g["di"][k], g["raw"][k], g["T"]
        ser = {c: np.bincount(di, weights=w * net(raw, c), minlength=T) for c in COST}
        s.S[name] = ser["c2"]
        o = {}
        for q, d in s.day.items():
            m = np.isin(di, d)
            x = net(raw[m], "c2")
            e = {"trades": int(m.sum()), "days": int(len(np.unique(di[m]))), "invested": round(100 * float(np.bincount(di[m], weights=w[m], minlength=T)[d].mean()), 1)}
            if m.sum() >= 20:
                dm = pd.Series(x).groupby(di[m]).mean().values
                e.update(per_trade=round(100 * float(x.mean()), 3), t=g["nw_t"](dm), win=round(100 * float((x > 0).mean()), 1), avg_win=round(100 * float(x[x > 0].mean()), 2), avg_loss=round(100 * float(x[x <= 0].mean()), 2))
                for c in COST:
                    e[c] = s.stat(ser[c][d])
            o[q] = e
        o["by_year"] = {int(y): round(100 * float(np.prod(1 + ser["c2"][g["YR"] == y]) - 1), 1) for y in np.unique(g["YR"][s.day["all"]])}
        s.R[name] = o
        z = o["all"]
        print(f"{name:<18} " + " | ".join(f"{q} n{o[q]['trades']} 每筆{o[q].get('per_trade')} t{o[q].get('t')} 年{o[q].get('c2', {}).get('cagr')} 回檔{o[q].get('c2', {}).get('mdd')} 夏普{o[q].get('c2', {}).get('sharpe')} 滑價0.2年{o[q].get('slip2', {}).get('cagr')}" for q in s.day), flush=True)
        return z

    def versus(s, base="V0", B=5000, L=10):
        for q, d in s.day.items():
            n, rng = len(d), np.random.default_rng(3)
            st = rng.integers(0, n, (B, -(-n // L)))
            ix = ((st[:, :, None] + np.arange(L)) % n).reshape(B, -1)[:, :n]
            sh = lambda a: a.mean(-1) / a.std(-1) * 245 ** .5  # noqa: E731
            b = s.S[base][d]
            bb = b[ix]
            sb, mb = sh(bb), bb.mean(1)
            for nm, r in s.S.items():
                if nm == base or r[d].std() == 0:
                    continue
                a = r[d]
                aa = a[ix]
                ds, dm = sh(aa) - sb, aa.mean(1) - mb
                s.R[nm][q]["vs"] = {"d_sharpe": round(float(sh(a) - sh(b)), 3), "p_sharpe": round(float((ds <= 0).mean()), 4), "d_mean": round(100 * float(a.mean() - b.mean()), 4), "p_mean": round(float((dm <= 0).mean()), 4)}

    def save(s, path, **kw):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        json.dump({**kw, "segments": s.segs, "results": s.R, "seconds": round(time.time() - T0)}, open(path, "w"), ensure_ascii=False, indent=1)
        print("存", path, f"{time.time()-T0:.0f}s")


NBAG = 8


def variants(f, years, bk, want, show=None):
    """want：要跑的組。V0 每組都算，當核對。"""
    g = f.g
    p0, m0 = f.run(years)
    A = lambda name, p, /, **kw: bk.add(name, *choose(g, p, **kw)) if show is None or name in show else None  # noqa: E731
    A("V0", p0)
    if "rule" in want:
        A("N3", p0, n=3)
        A("N5", p0, n=5)
        A("VOL", p0, vol=True)
        A("TICK", p0, tick=True)
        A("EXCL", p0, excl=True)
        A("ADV3", p0, adv=3e8)
        A("MKT", p0, mkt=m0)
    if "train" in want:
        A("QTR", f.run(years, step="Q")[0])
        A("REC", f.run(years, half=2)[0])
    if "bag" in want:
        pb = np.mean([f.run(years, seed=i)[0] for i in range(1, NBAG + 1)], 0)
        A("BAG", pb)
        A("BAG10", pb, th=.010)
        A("BAG+N3", pb, n=3)
        A("BAG+N3+TICK", pb, n=3, tick=True)
        A("BAG+N3+TICK+VOL", pb, n=3, tick=True, vol=True)
    bk.versus()
