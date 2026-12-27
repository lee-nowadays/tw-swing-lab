"""參考（不改判定）：網站是用 13:24 看得到的資料挑，投票版和上線版在 2024～2026 這樣挑各是多少。只有這段有分 K，2025 年以後是看過的。
用法：python vote_1324.py <db> <root> <out>；LOCKBOX=1（代號 lock 開頭）。"""
import sys
sys.path[:0] = [sys.argv[2] + "/research_flip/r2", sys.argv[2] + "/research_flip/r3"]
import exec_lib as E  # noqa: E402
import opt_lib as O  # noqa: E402
from opt_lib import *  # noqa: E402,F403

YEARS = (2024, 2025, 2026)
g = E.front(sys.argv[2], YEARS, 20990101)
D, U, di, dt, YR, T, N, um, ok, raw, Q = (g[k] for k in ("D", "U", "di", "dt", "YR", "T", "N", "um", "ok", "raw", "Q_"))
P = Q.P
can = U & ~D["ev1"] & Q.has & (P < D["LU"] - g["EPS"]) & np.isfinite(D["so1"])
p0 = {"close": g["PR"]["B-S"].copy(), "24": Q.p["24"].copy()}
Z = g["mat"](g["fB"], g["MB"])
G = np.column_stack(list(g["MB"].values())).astype(float)
G[~np.isfinite(G)] = np.nan


class Avg:
    """把 8 個模型包成一個，給 At1324.predict 用。"""

    def __init__(s, ms):
        s.ms = ms

    def predict(s, x):
        return np.mean([m(x) for m in s.ms], 0)


pc = np.full(N, np.nan)
for Y in YEARS:
    b = dt.searchsorted(pd.Timestamp(Y, 1, 1)) - 5
    te, trees, ridges = U & (YR == Y)[di], [], []
    for i in range(1, NBAG + 1):
        keep = np.random.default_rng(1000 * i + Y).random(T) < .8
        tr = ok & (di < b) & keep[di]
        e = raw[tr] - um[di[tr]]
        trees.append(HistGradientBoostingRegressor(**{**g["HP"], "random_state": i}).fit(Z[tr], np.clip(e, *np.quantile(e, [.005, .995]))).predict)
        d = np.where(np.isfinite(um) & (np.arange(T) < b) & (dt >= "2015-07-01") & keep)[0]
        mu, sd = np.nanmean(G[d], 0), np.nanstd(G[d], 0)
        sd[~(sd > 0)] = 1
        f = lambda x, mu=mu, sd=sd: np.nan_to_num(np.clip((x - mu) / sd, -4, 4))  # noqa: E731
        ridges.append(lambda x, r=Ridge(alpha=100.).fit(f(G[d]), np.clip(um[d], *np.quantile(um[d], [.005, .995]))), f=f: r.predict(f(x)))
    pm = np.full(T, np.nan)
    pm[YR == Y] = Avg(ridges).predict(G[YR == Y])
    pc[te] = Avg(trees).predict(Z[te]) + pm[di[te]]
    Q.predict(Y, Avg(trees), Avg(ridges), None, lambda a, x: (None, x), YR)
    print(Y, f"{time.time()-T0:.0f}s", flush=True)
p1 = {"close": pc, "24": Q.p["24"].copy()}
bk = Book(g, {"y2024": (2024, 2024), "y2025": (2025, 2025), "y2026": (2026, 2026)})
S = {}
for tag, p in (("V0", p0), ("BAG", p1)):
    k = np.where(g["topn"](D, p["close"], 1, ok & (p["close"] > .007)))[0]
    bk.add(tag + " 收盤資訊", k, np.ones(len(k)))
    k = np.where(g["topn"](D, p["24"], 1, can & (p["24"] > .007)))[0]
    S[tag] = dict(zip(di[k], k))
    k = k[D["notlu"][k]]
    bk.add(tag + " 13:24資訊", k, np.ones(len(k)))
bk.versus(base="V0 13:24資訊")
both = [d for d in S["V0"] if d in S["BAG"]]
bk.save(sys.argv[3], what="vote 13:24 (reference, reused data)", last_day=str(dt[-1].date()),
        same_pick_pct=round(100 * float(np.mean([S["V0"][d] == S["BAG"][d] for d in both])), 1), both_days=len(both), days_v0=len(S["V0"]), days_vote=len(S["BAG"]))
