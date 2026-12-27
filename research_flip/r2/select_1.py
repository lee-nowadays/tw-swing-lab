"""select：機器學習，只在預測賺得過成本時才出手。規則見 RULES_select.md。"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from lib import *  # noqa: E402,F403
from sklearn.ensemble import HistGradientBoostingRegressor  # noqa: E402
from sklearn.linear_model import Ridge  # noqa: E402

np.seterr(all="ignore")
D, M, X = load(sys.argv[1])
L = Log(D, M, X, "select")
di, N, T = D["di"], len(D["di"]), len(X["cal"])
dt = pd.DatetimeIndex(X["cal"])
YR = dt.year.values
U = D["adv20"] >= 1e8

# ---------- 前一列（同檔前一個成交日；距今超過 5 個交易日就當缺值） ----------
o = np.lexsort((di, D["sid"]))
prev = np.full(N, -1)
same = (D["sid"][o][1:] == D["sid"][o][:-1]) & (di[o][1:] - di[o][:-1] <= 5)
prev[o[1:][same]] = o[:-1][same]
P1 = lambda x: np.where(prev >= 0, np.asarray(x, float)[np.maximum(prev, 0)], np.nan)  # noqa: E731
lg = lambda x: np.r_[np.nan, np.asarray(x, float)[:-1]]  # noqa: E731

# ---------- 特徵 ----------
AC, AO = D["AC"], D["AO"]
bar = {k: D[k] for k in ("r", "dy", "pos", "vr", "vr60", "body", "upsh", "lu", "vol20", "ret3", "ret5", "ret10", "ret20", "ret60", "dy5", "dy20", "dy60", "ind_n5", "ind_r")}
bar["amp"] = (D["H"] - D["L"]) / D["ref"]
bar["touch"] = (D["H"] >= D["LU"] - EPS).astype(float)
bar["vmax"] = D["V"] / D["vmax20"]
for k in ("ma5", "ma10", "ma20", "ma60", "ma200", "bbu"):
    bar["c_" + k] = AC / D[k] - 1
bar["bbw"] = D["bbu"] / D["ma20"] - 1
bar["osc"], bar["dosc"] = D["osc"] / AC, (D["osc"] - D["posc"]) / AC
for k in (20, 60, 120, 240):
    bar[f"c_hc{k}"] = AC / D[f"hc{k}"] - 1
bar["r_x"] = D["r"] - M["u_r"][di]
bar["r_ind"] = D["r"] - D["ind_r"]
# 兩組都知道的：欄位本來就只到昨天，或只用到今天開盤
key = di.astype(np.int64) * 1000 + D["ind"]
ind_on = pd.Series(np.where(U, D["on"], np.nan)).groupby(key).transform("mean").values
both = {k: D[k] for k in ("on", "on5", "on20", "on60", "nlu20", "nlu5", "rng20", "maxr20", "maxr10", "pfv", "ptv", "pdv", "pfv5", "ptv5")}
both.update(ladv=np.log(D["adv20"]), lpx=np.log(D["ref"]), advch=D["adv20"] / D["adv60"], on_x=D["on"] - M["u_on"][di], ind_on=ind_on,
            o_hc20=AO / D["hc20"] - 1, o_hc60=AO / D["hc60"] - 1, o_bb=AO / D["pbbu"] - 1, o_ma20=AO / P1(D["ma20"]) - 1)
uon = M["u_on"]
m_close = {"tx_r": M["tx_r"], "tx_dy": M["tx_close"] / M["tx_open"] - 1, "b20": M["breadth20"], "b5": M["breadth5"], "advr": M["adv_ratio"], "nlu": np.log1p(M["n_lu"]), "u_r": M["u_r"],
           **{f"tx_{k}": M["tx_close"] / M[f"tx_ma{k}"] - 1 for k in (5, 20, 60, 200)}, "txvol": roll(M["tx_r"], 20, "std"), "tx_ret5": M["tx_close"] / lag(M["tx_close"], 5) - 1}
m_open = {"tx_on": M["tx_open"] / lg(M["tx_close"]) - 1, "u_on": uon, "u_on5": roll(uon, 5), "u_on20": roll(uon, 20), "gap": M["gapdays"], "dow": dt.dayofweek.values.astype(float)}
us = sorted(k for k in M if k.startswith("us_prev_") and np.isfinite(M[k]).mean() > .9)
print("美股欄位", us, [k for k in M if k.startswith("us_prev_") and k not in us], flush=True)
m_open.update({k: M[k] for k in us})
MA = {**m_open, **{"p_" + k: lg(v) for k, v in m_close.items()}}
MB = {**m_open, **m_close}
fA = {**both, **{"p_" + k: P1(v) for k, v in bar.items()}}
fB = {**both, **bar, "pr": D["pr"], "pvr": D["pvr"], "plu": D["plu"]}


def mat(f, m):
    Z = np.empty((N, len(f) + len(m)), np.float32)
    for j, v in enumerate(list(f.values()) + [v[di] for v in m.values()]):
        Z[:, j] = v
    Z[~np.isfinite(Z)] = np.nan
    return Z


raw = D["so1"] / AC - 1
ok = U & D["notlu"] & ~D["ev1"] & np.isfinite(raw) & (np.abs(raw) < .25)
um = np.bincount(di[ok], weights=raw[ok], minlength=T) / np.where(np.bincount(di[ok], minlength=T) > 0, np.bincount(di[ok], minlength=T), np.nan)   # 當天 U 平均隔夜報酬（實際）
yday = YR[di]
PR, MK, COV = {}, {}, {}
HP = dict(max_iter=300, learning_rate=.03, max_leaf_nodes=15, min_samples_leaf=2000, l2_regularization=10., early_stopping=False, random_state=0)
if N < 400000:
    HP["min_samples_leaf"] = 200     # 只給假資料測試用


def zs(tr, te):
    mu, sd = np.nanmean(tr, 0), np.nanstd(tr, 0)
    sd[~(sd > 0)] = 1
    f = lambda a: np.nan_to_num(np.clip((a - mu) / sd, -4, 4))  # noqa: E731
    return f(tr), f(te)


for nm, f, m in (("A", fA, MA), ("B", fB, MB)):
    Z = mat(f, m)
    G = np.column_stack(list(m.values())).astype(float)
    G[~np.isfinite(G)] = np.nan
    pR, pX, pL = (np.full(N, np.nan) for _ in range(3))
    pm = np.full(T, np.nan)
    for Y in range(2018, 2025):
        b = dt.searchsorted(pd.Timestamp(f"{Y}-01-01")) - 5
        tr, te = ok & (di < b), U & (yday == Y)
        if tr.sum() < 5000 or not te.any():
            continue
        lo, hi = np.quantile(raw[tr], [.005, .995])
        yr_ = np.clip(raw[tr], lo, hi)
        e = raw[tr] - um[di[tr]]
        ye = np.clip(e, *np.quantile(e, [.005, .995]))
        pR[te] = HistGradientBoostingRegressor(**HP).fit(Z[tr], yr_).predict(Z[te])
        pX[te] = HistGradientBoostingRegressor(**HP).fit(Z[tr], ye).predict(Z[te])
        a, c = zs(Z[tr], Z[te])
        pL[te] = Ridge(alpha=1000.).fit(a, yr_).predict(c)
        d_tr = np.where(np.isfinite(um) & (np.arange(T) < b) & (dt >= "2015-07-01"))[0]
        d_te = np.where(YR == Y)[0]
        a, c = zs(G[d_tr], G[d_te])
        pm[d_te] = Ridge(alpha=100.).fit(a, np.clip(um[d_tr], *np.quantile(um[d_tr], [.005, .995]))).predict(c)
        print(nm, Y, int(tr.sum()), f"{time.time()-T0:.0f}s", flush=True)
    PR[nm + "-R"], PR[nm + "-S"], PR[nm + "-L"], MK[nm], PR[nm + "-X"] = pR, pX + pm[di], pL, pm, pX
    COV[nm] = [Z.shape[1], round(float(np.isfinite(Z[ok]).mean()), 3)]
    del Z

SG = {"dev": (2018, 2021), "val": (2022, 2024)}
inseg = lambda q, y: (y >= SG[q][0]) & (y <= SG[q][1])  # noqa: E731
BINS = np.array([-9, -.005, 0, .002, .004, .007, .010, .015, .020, 9])
cal, slope = {}, {}
for nm in ("A-R", "A-S", "A-L", "B-R", "B-S", "B-L"):
    p = PR[nm]
    cal[nm], slope[nm] = {}, {}
    for q in SG:
        k = np.where(ok & np.isfinite(p) & inseg(q, yday))[0]
        j = np.searchsorted(BINS, p[k], side="right") - 1
        rows = []
        for h in range(len(BINS) - 1):
            z = k[j == h]
            if len(z) == 0:
                continue
            dm = pd.Series(net(raw[z], "c2")).groupby(di[z]).mean().values
            rows.append({"bin": f"{100*BINS[h]:.1f}~{100*BINS[h+1]:.1f}", "n": len(z), "days": len(dm), "pred": round(100 * float(p[z].mean()), 3),
                         "gross": round(100 * float(raw[z].mean()), 3), "c2": round(100 * float(net(raw[z], "c2").mean()), 3), "excess": round(100 * float((raw[z] - um[di[z]]).mean()), 3),
                         "c2_day": round(100 * float(dm.mean()), 3), "t_day": nw_t(dm)})
        cal[nm][q] = rows
        slope[nm][q] = {"slope_all": round(float(np.polyfit(p[k], raw[k], 1)[0]), 2) if len(k) > 50 else None}
        z = k[p[k] > .007]
        if len(z) > 50:
            slope[nm][q].update(n70=len(z), slope_above70=round(float(np.polyfit(p[z], raw[z], 1)[0]), 2))
mkt = {}
for nm, pm in MK.items():
    for q in SG:
        k = np.where(np.isfinite(pm) & np.isfinite(um) & inseg(q, YR))[0]
        if len(k) < 50:
            continue
        r5 = pd.qcut(pm[k], 5, labels=False)
        mkt[f"{nm} {q}"] = {"corr": round(float(np.corrcoef(pm[k], um[k])[0, 1]), 3), "um_mean": round(100 * float(um[k].mean()), 3),
                            "pred_q5": [round(100 * float(pm[k][r5 == h].mean()), 3) for h in range(5)], "real_q5": [round(100 * float(um[k][r5 == h].mean()), 3) for h in range(5)]}
        px = PR[nm + "-X"]
        w = np.where(ok & np.isfinite(px) & inseg(q, yday))[0]
        g = pd.DataFrame({"d": di[w], "p": px[w], "y": raw[w]})
        g[["p", "y"]] = g.groupby("d")[["p", "y"]].rank(pct=True)
        mkt[f"{nm} {q}"]["rank_ic_rel"] = round(float(((g.p - .5) * (g.y - .5)).groupby(g.d).mean().mean() * 12), 4)

EXTRA = {}


def go(name, sel, **kw):
    r = L.ev(name, sel, keep=True, **kw)
    if name not in L.TR:
        return
    k, g, d = L.TR[name]
    if len(k) == 0:
        return
    base = um if "晚一天" not in name else np.r_[um[1:], np.nan]
    x, y, ex = net(g, "c2"), YR[d], g - base[d]
    q_ = {}
    for q in list(SG) + ["all"]:
        m = inseg(q, y) if q != "all" else np.ones(len(k), bool)
        if not m.any():
            continue
        s = pd.Series(x[m]).groupby(d[m])
        dm, ds = s.mean(), s.sum().sort_values()
        ny = len(np.unique(y[m])) if q == "all" else SG[q][1] - SG[q][0] + 1
        e = pd.Series(ex[m]).groupby(d[m]).mean().values
        q_[q] = {"per_year": round(m.sum() / ny, 1), "days_per_year": round(len(dm) / ny, 1), "gross": round(100 * float(g[m].mean()), 3), "u_avg": round(100 * float(np.nanmean(base[d[m]])), 3),
                 "excess": round(100 * float(np.nanmean(ex[m])), 3), "excess_day_t": nw_t(e[np.isfinite(e)]), "c2": round(100 * float(x[m].mean()), 3), "c2_day": round(100 * float(dm.mean()), 3), "c2_day_t": nw_t(dm.values),
                 "median_c2": round(100 * float(np.median(x[m])), 3), "c2_drop_best10days": round(100 * float((x[m].sum() - ds.values[-10:].sum()) / max(1, m.sum() - np.isin(d[m], ds.index.values[-10:]).sum())), 3)}
    q_["min_year"] = [int(min((y == Y).sum() for Y in range(2018, 2025))), int(min(len(np.unique(d[y == Y])) for Y in range(2018, 2025)))]
    EXTRA[name] = q_


for nm in ("A-R", "A-S", "B-R", "B-S"):
    p = PR[nm]
    for th in (.007, .010, .015):
        for n in (5, 1):
            go(f"{nm} >{100*th:.1f}% 最多{n}", topn(D, p, n, ok & (p > th)))
for nm in ("A-R", "A-S", "B-R", "B-S"):
    go(f"{nm} 每天第1名", topn(D, PR[nm], 1, ok))
for nm in ("A-R", "B-R"):
    for a, w in ((3e8, "3億"), (1e9, "10億")):
        go(f"{nm} >0.7% 最多5 均額≥{w}", topn(D, PR[nm], 5, ok & (PR[nm] > .007) & (D["adv20"] >= a)))
for nm in ("A-L", "B-L"):
    go(f"{nm} 線性 >0.7% 最多5", topn(D, PR[nm], 5, ok & (PR[nm] > .007)))
for nm in ("A-R", "A-S", "B-R", "B-S"):
    s = topn(D, PR[nm], 5, ok & (PR[nm] > .007)) & (D["C1"] < D["LU1"] - EPS)
    go(f"{nm} >0.7% 最多5 晚一天", s, entry=D["C1"], exit_=D["so2"], hold=2)

# ---------- 小資金 ----------
c = [(v["all"]["c2_day"], k) for k, v in EXTRA.items() if k.startswith("A-") and "晚一天" not in k and "all" in v and v["min_year"][0] >= 20 and v["min_year"][1] >= 20]
acc = {}
if c:
    best = max(c)[1]
    tr, slots = L.TR[best], 1 if ("最多1" in best or "第1名" in best) else 5
    acc = {"setting": best, "slots": slots, "fee": "6折", "rows": {}}
    for cp in (100000, 300000, 1000000):
        for lot in ("board", "odd"):
            for mf in (20, 1):
                acc["rows"][f"{cp//10000}萬 {lot} 低消{mf}"] = account(D, dt, tr, cp, slots, lot, fee=F6, minfee=mf, rank=PR[best[:3]])
L.save(sys.argv[3], n_feat=COV, calibration=cal, slope=slope, market_model=mkt, extra=EXTRA, account=acc, us=us, params=HP, u_rows=int(ok.sum()))
