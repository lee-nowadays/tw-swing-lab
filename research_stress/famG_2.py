"""G2：美股個股版 R1。81 格 × 檔數 {3,5,10,20} × 每邊成本 {0.05,0.1,0.2,0.3%}，全部用 repo 引擎跑。
用法：famG_2.py bench｜check｜grid <0|1|2>（按新高天數分三批）"""
import itertools
import json
import pickle
import sys

import numpy as np
import pandas as pd

import famG_core as G
import stresslib as S
from twswing.analysis.patterns import top_turnover

NS, VOLS, TRAILS, STOPS = (60, 120, 250), (1.0, 1.5, 2.0), (10, 20, 50), (0.08, 0.10, 0.15)
POS, COSTS = (3, 5, 10, 20), (0.0005, 0.001, 0.002, 0.003)


def ew(p, member, cost=0.001, start=G.START):
    """等權重：月底收盤後看 member，隔天開盤調成等權重，月中不動；換手扣每邊 cost。"""
    st = p.common; C = p.close[st].ffill().to_numpy(); O = p.open[st].to_numpy(); O = np.where(np.isnan(O), np.vstack([C[:1], C[:-1]]), O)
    alive = p.close[st].notna().to_numpy()
    m = member.reindex(columns=st).to_numpy() & alive
    days = [str(d) for d in p.dates]; a = days.index(start)
    val = np.zeros(len(st)); cash = 1.0; E = []; turn = 0.0
    for i in range(a, len(days)):
        if i > a and (i == a + 1 or days[i][:7] != days[i - 1][:7]):
            v_open = val * np.where(C[i - 1] > 0, O[i] / C[i - 1], 1.0); v_open = np.nan_to_num(v_open)
            tot = v_open.sum() + cash; k = m[i - 1]; tgt = k * tot / k.sum()
            t = np.abs(tgt - v_open).sum(); turn += t / tot / 2; tgt *= 1 - t * cost / tot; cash = 0.0
            val = tgt * np.nan_to_num(C[i] / O[i], nan=1.0)
        elif i > a:
            val = val * np.nan_to_num(C[i] / C[i - 1], nan=1.0)
        E.append(val.sum() + cash)
    s = pd.Series(E, index=days[a:]); return G.rets(s), turn / (len(E) / 252)


def bench():
    L = G.Lab(); p = L.p; idx = pd.Index([str(d) for d in p.dates]); idx = idx[idx >= G.START]
    b = {"SPY": G.spy(idx)}
    b["池250等權"], t1 = ew(p, L.f.universe)
    every = p.close[p.common].notna()
    b["全池等權"], t2 = ew(p, every)
    A = S.us_asset("RSP"); r = A["close"].pct_change().dropna(); b["RSP"] = r
    pickle.dump((b, dict(turn250=t1, turnall=t2)), open(f"{G.SCR}/bench.pkl", "wb"))
    out = {}
    for k in ("SPY", "池250等權", "全池等權"):
        out[k] = {n: {a: round(v, 4) for a, v in S.metrics(S.cut(b[k], *w)).items() if a in ("cagr", "mdd", "sharpe", "vol")} for n, w in G.PERIODS.items()}
    j = r.index[(r.index >= "2003-05-02")]
    cmp_ = {}
    for a, z in (("2003-05-01", "2009-12-31"), ("2010-01-01", "2019-12-31"), ("2020-01-01", "2026-12-17"), ("2003-05-01", "2026-12-17")):
        jj = [d for d in j if a <= d <= z]; yrs = len(jj) / 252
        cmp_[a[:4] + "-" + z[:4]] = {k: round(float((1 + b[k].reindex(jj).fillna(0)).prod() ** (1 / yrs) - 1), 4) for k in ("RSP", "SPY", "全池等權", "池250等權")}
    out["對照RSP"] = cmp_; out["turnover_yr"] = dict(池250=round(t1, 2), 全池=round(t2, 2))
    out["pool_size"] = {y: int(every[p.close.index.astype(str).str[:4] == y].sum(axis=1).median()) for y in ("2000", "2005", "2010", "2015", "2020", "2026")}
    json.dump(out, open(f"{G.SCR}/bench.json", "w"), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))


def check():
    L = G.Lab(); out = []
    cells = [dict(), dict(n=120, trail=20, vol=2.0, stop=0.15, positions=10, cost=0.002), dict(n=250, trail=10, vol=1.0, stop=0.08, positions=3, cost=0.0005), dict(n=60, trail=10, vol=1.0, stop=0.15, positions=20, cost=0.003)]
    for c in cells:
        a, tr = L.run(**c); b, k = G.independent(L.p, **c)
        out.append(dict(cell={**G.BASE, "positions": 5, "cost": 0.001, **c}, engine_final=round(float(a.iloc[-1])), indep_final=round(float(b.iloc[-1])), trades=[G.tstats(tr)["trades"], k], max_rel_diff=float((a / b - 1).abs().max())))
        print(out[-1], flush=True)
    json.dump(out, open(f"{G.SCR}/check.json", "w"))


def grid(batch):
    L = G.Lab(); n = NS[batch]; rows = []
    for vol, tr_, st in itertools.product(VOLS, TRAILS, STOPS):
        for pos, cost in itertools.product(POS, COSTS):
            c, tr = L.run(n=n, vol=vol, trail=tr_, stop=st, positions=pos, cost=cost)
            r = G.rets(c); ts = G.tstats(tr)
            rows.append(dict(n=n, vol=vol, trail=tr_, stop=st, pos=pos, cost=cost, **ts, per={k: {a: S.metrics(S.cut(r, *w))[a] for a in ("cagr", "mdd", "sharpe", "vol")} for k, w in G.PERIODS.items()}))
        print(n, vol, tr_, st, {k: round(v, 3) for k, v in rows[-11]["per"]["全期"].items()}, flush=True)
    pickle.dump(rows, open(f"{G.SCR}/grid{batch}.pkl", "wb"))


if __name__ == "__main__":
    {"bench": bench, "check": check, "grid": lambda: grid(int(sys.argv[2]))}[sys.argv[1]]()
