"""E1 分段帳、E2 拿掉最好最差天、E5 漏做/做反。"""
from famE_core import *
D = day_arrays(L, Z)
base = S.switch_curve(ON, L, Z); r0 = base["ret"]; z = S.hold_curve(Z); l = S.hold_curve(L)
g, nt, h = sim(ON, D)
assert np.allclose(g[0], 1 + r0, atol=1e-12) and (h[0] == base["held"]).all()
rng = np.random.default_rng(1)
for _ in range(20):  # 隨機訊號核對向量版
    x = np.repeat(rng.random(N // 30 + 1) < .5, 30)[:N]; assert np.allclose(sim(x, D)[0][0], 1 + S.switch_curve(x, L, Z)["ret"], atol=1e-12)
res = {"base": evaluate(r0, base["held"], z), "trades": int(base["trade"].sum()),
       "hold_00631L": {p: keep(S.metrics(S.cut(l, *PER[p]))) for p in PER}}
eng, tr = S.run_engine(S.target_assets(S.LIVE, M["close"])); res["engine"] = keep(S.metrics(eng.pct_change()))
# ---- 分段帳：開盤到開盤，加總＝全部對數超額
t = np.flatnonzero(base["trade"].to_numpy()); held = base["held"].to_numpy(); segs = []
opn = lambda X, i: float(X.open.iloc[i])
for j, i in enumerate(t):
    e = t[j + 1] if j + 1 < len(t) else None
    px = lambda X: np.log((opn(X, e) if e is not None else float(X.close.iloc[-1])) / opn(X, i))
    lz, ll = px(Z), px(L); own = ll if held[i] == 1 else lz
    cost = (-np.log(1 + BUY)) + (np.log(1 - SELL) if e is not None else 0)
    exc = own + cost - lz + (np.log(1 + BUY) if j == 0 else 0)  # 0050 一直抱也付一次買進成本
    last = (e - 1) if e is not None else N - 1
    path = (Z.close.iloc[i:last + 1] / opn(Z, i)); pl = (L.close.iloc[i:last + 1] / opn(L, i))
    segs.append(dict(no=j + 1, asset="00631L" if held[i] == 1 else "0050", entry=IDX[i], exit=IDX[e] if e is not None else "未結束",
        days=int((e if e is not None else N) - i), ret_0050=np.expm1(lz), ret_00631L=np.expm1(ll), net_own=np.expm1(own + cost),
        log_excess_vs_0050=exc, log_vs_00631L=own + cost - ll + (np.log(1 + BUY) if j == 0 else 0),
        worst_0050=float(min(path.min() - 1, 0)), worst_00631L=float(min(pl.min() - 1, 0))))
tot = float(np.log1p(r0).sum() - np.log1p(z).sum()); totL = float(np.log1p(r0).sum() - np.log1p(l).sum())
assert abs(sum(s["log_excess_vs_0050"] for s in segs) - tot) < 1e-9 and abs(sum(s["log_vs_00631L"] for s in segs) - totL) < 1e-9
for s in segs:
    s["share"] = s["log_excess_vs_0050"] / tot
res["segments"] = segs; res["log_excess_vs_0050"] = tot; res["log_excess_vs_00631L"] = totL
# ---- 登記項目 E1
def flip(js):
    """把第 js 段（換手編號）改成跟前一段一樣（＝漏做），或 E1 把正二段換成 0050。"""
    x = ON.copy()
    for j in js:
        i = t[j]; e = t[j + 1] if j + 1 < len(t) else N + 1
        x[i - 1: e - 1] = ~x[i - 1: e - 1]
    return x
lev = [j for j in range(len(t)) if held[t[j]] == 1]
order = sorted(lev, key=lambda j: -segs[j]["log_excess_vs_0050"])
E1 = {}
for tag, od in (("best", order), ("worst", order[::-1])):
    for k in range(1, 5 if tag == "best" else 3):
        b = S.switch_curve(flip(od[:k]), L, Z); E1[f"{tag}{k}"] = dict(evaluate(b["ret"], b["held"], z), removed=[segs[j]["entry"] for j in od[:k]], trades=int(b["trade"].sum()))
res["E1"] = E1
# ---- E2（報酬設 0，日曆不縮短；各自拿掉自己的）
def rm(k, best):
    def f(r):
        r = r.copy(); x = r.iloc[1:]; o = np.argsort(x.to_numpy(), kind="stable"); r.iloc[1 + (o[-k:] if best else o[:k])] = 0.0; return r
    return f
res["E2"] = {f"{'best' if b else 'worst'}{k}": evaluate(r0, base["held"], z, transform=rm(k, b)) for b in (True, False) for k in (1, 5, 10, 20, 30)}
o = np.argsort(r0.to_numpy())
res["E2_info"] = {f"{n}{k}": dict(in_00631L=int((held[i] == 1).sum()), years={y: int(c) for y, c in pd.Series([IDX[q][:4] for q in i]).value_counts().sort_index().items()})
                  for k in (10, 30) for n, i in (("best", o[-k:]), ("worst", o[:k]))}
i10b, i10w = o[-10:], o[:10]
res["E2_info"]["best10_within_20d_of_worst10"] = int(sum((abs(i10w - q) <= 20).any() for q in i10b))
# 拿掉規則贏 0050 最多的 k 天（登記外）
ex = np.log1p(r0) - np.log1p(z); q = np.sort(ex.to_numpy())[::-1]
res["X_top_excess_days_share"] = {k: float(q[:k].sum() / tot) for k in (1, 5, 10, 20, 30)}
# ---- E5
E5 = {}
for j in range(len(t)):
    if j == 0:
        e = t[1]; r = r0.copy(); r.iloc[:e] = 0.0; r.iloc[e] = float(L.close.iloc[e] / L.open.iloc[e] / (1 + BUY) - 1); hh = base["held"].copy(); hh.iloc[:e] = -1
        E5["miss1"] = dict(evaluate(r, hh, z), date=IDX[t[0]])
    else:
        b = S.switch_curve(flip([j]), L, Z); E5[f"miss{j+1}"] = dict(evaluate(b["ret"], b["held"], z), date=IDX[t[j]], trades=int(b["trade"].sum()))
b = S.switch_curve(flip([0]), L, Z); E5["reverse1"] = dict(evaluate(b["ret"], b["held"], z), date=IDX[t[0]])
res["E5"] = E5
# 登記外：第 j 次換手後就不再理訊號
X = {}
for j in range(len(t)):
    x = ON.copy(); x[t[j] - 1:] = ON[t[j] - 1]; b = S.switch_curve(x, L, Z); X[f"stop_after{j+1}"] = dict(S0=IDX[t[j]], hold="00631L" if held[t[j]] == 1 else "0050", **evaluate(b["ret"], b["held"], z)["全期"])
res["X_stop_after"] = X
dump("p1", res)
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
print(res["base"], res["engine"], res["trades"], res["hold_00631L"], tot, totL); print(pd.DataFrame(segs).round(3).to_string())
def show(d):
    for k, v in d.items():
        print(k, v.get("date", v.get("removed", "")), *[f"| {p} {v[p]['rule']['cagr']:.3f}/{v[p]['rule']['mdd']:.3f}/{v[p]['rule']['sharpe']:.2f} z {v[p]['b0050']['cagr']:.3f}/{v[p]['b0050']['sharpe']:.2f} mix {v[p]['mix']['cagr']:.3f} " + "".join(str(int(x)) for x in v[p]['fails'].values()) for p in PER])
for q in ("E1", "E2", "E5"): print(q); show(res[q])
print(res["E2_info"], res["X_top_excess_days_share"])
for k, v in X.items(): print(k, v["S0"], v["hold"], v["rule"], v["fails"])
