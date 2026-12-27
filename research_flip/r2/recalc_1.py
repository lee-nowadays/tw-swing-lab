"""select 的獨立重算（規則見 RULES_recalc.md）。沒看 select_*.py、沒匯入 lib.py。
用法：python recalc_1.py <twswing.sqlite> <repo_root> <out.json>；變化版由輸出檔名最後一段決定（recalc_1_<變化版>.json）。只輸出彙總。"""
import json, math, os, sqlite3, sys, time
from collections import defaultdict
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

END = "2025-01-01"                       # 鎖住段：資料庫一律只讀這天以前
assert os.environ.get("LOCKBOX", "0") != "1"
DB, OUT = sys.argv[1], sys.argv[3]
VAR = os.path.basename(OUT)[:-5].split("_")[-1]
assert VAR in ("base", "lean", "alt", "noind", "train", "strict", "seed1", "seed2", "trainlock", "clipfirst"), VAR
STYLE = VAR if VAR in ("lean", "alt") else "base"
FEE, TAX = 0.001425, 0.003
COST = {"c1": (FEE * .6, FEE * .6 + TAX), "c2": (FEE * .6 + .001, FEE * .6 + TAX + .001), "c3": (FEE + .001, FEE + TAX + .001)}
T0 = time.time()
def log(*a): print(f"[{time.time() - T0:6.0f}s]", *a, flush=True)

# ---------- 漲跌停（整數：1 元＝100,000） ----------
def tick(v):
    y = 100_000
    return np.select([v < 10 * y, v < 50 * y, v < 100 * y, v < 500 * y, v < 1000 * y], [1000, 5000, 10000, 50000, 100000], 500000)
def lim_up(ref): v = ref * 11; k = tick(v); return v // k * k
def lim_dn(ref): v = ref * 9; k = tick(v); return -(-v // k) * k

# ---------- 讀資料 ----------
con = sqlite3.connect(DB)
px = pd.read_sql(f"SELECT stock_id sid, substr(date,1,10) d, open o, high h, low l, close c, volume v, turnover tv FROM prices WHERE date < '{END}' "
                 "AND length(stock_id)=4 AND stock_id GLOB '[1-9][0-9][0-9][0-9]' ORDER BY stock_id, date", con)
idx = pd.read_sql(f"SELECT substr(date,1,10) d, open o, close c FROM prices WHERE stock_id='TAIEX' AND date < '{END}' ORDER BY date", con).set_index("d")
inst = pd.read_sql(f"SELECT stock_id sid, substr(date,1,10) d, foreign_net f, trust_net t, dealer_net e FROM institutional WHERE date < '{END}'", con)
us = pd.read_sql(f"SELECT stock_id s, substr(date,1,10) d, close c, adj_close a FROM us_prices WHERE date < '{END}' ORDER BY date", con)
ev = pd.read_sql(f"SELECT stock_id sid, substr(date,1,10) d, before_price b, after_price a FROM corporate_actions WHERE date < '{END}' ORDER BY 1,2", con)
info = pd.read_sql("SELECT stock_id sid, market, industry FROM stocks", con).set_index("sid")
con.close()
assert px.d.max() < END
px = px[(px.o > 0) & (px.c > 0)].reset_index(drop=True)
CAL = np.array(sorted(px.d.unique())); cal_i = {d: i for i, d in enumerate(CAL)}; ND = len(CAL)
px = px.merge(inst, on=["sid", "d"], how="left", sort=False); del inst
px["di"] = px.d.map(cal_i).astype(np.int32)
EV = defaultdict(list)
for s, d, b, a in ev.itertuples(index=False):
    if b > 0 and a > 0: EV[s].append((d, b, a))
log("列數", len(px), "天數", ND, "檔數", px.sid.nunique())

# ---------- 每檔特徵 ----------
W = {"base": dict(ret=[2, 3, 5, 10, 20, 60], on=[5, 20, 60], ma=[5, 10, 20, 60, 120], hi=[20, 60, 120, 240], rng=[10, 20, 60], lu=[5, 20, 60], mx=[5, 20]),
     "lean": dict(ret=[5, 20, 60], on=[5, 20, 60], ma=[20, 60], hi=[20, 60, 240], rng=[], lu=[5], mx=[]),
     "alt": dict(ret=[3, 7, 15, 40], on=[10, 30, 60], ma=[5, 10, 30, 90, 200], hi=[20, 40, 120, 240], rng=[15, 40], lu=[10, 40], mx=[10, 40])}[STYLE]

def per_stock(sid, g):
    n = len(g); d = g.d.values; o, c = g.o.values, g.c.values
    h = np.where(g.h.values > 0, g.h.values, np.maximum(o, c)); l = np.where(g.l.values > 0, g.l.values, np.minimum(o, c))
    tv, v = g.tv.fillna(0).values.astype(float), g.v.fillna(0).values.astype(float)
    ref = np.r_[np.nan, c[:-1]]; event = np.zeros(n, bool); f = {}
    for dd, b, a in EV.get(sid, []):
        i = int(np.searchsorted(d, dd))
        if 0 < i < n: f.setdefault(i, []).append((b, a)); event[i] = True
    for i, x in f.items():
        ref[i] = x[0][1] if len(x) == 1 else c[i - 1] * math.prod(a / b for b, a in x)
    I = lambda p: np.rint(np.nan_to_num(p) * 10000).astype(np.int64)
    LU, LD = lim_up(I(ref)), lim_dn(I(ref)); LU[0], LD[0] = 10**15, 0
    O, C, H = I(o) * 10, I(c) * 10, I(h) * 10
    locked = C >= LU; hitlu = H >= LU
    odd = (C > LU) | (C < LD) | (O > LU) | (O < LD)
    # 賣出：下一個開盤；開盤 ≤ 跌停 → 收盤；再不行就下一天，最多 10 天
    gross = np.full(n, np.nan); delayed = np.zeros(n, bool)
    ok = O[1:] > LD[1:]; gross[:-1][ok] = o[1:][ok] / c[:-1][ok] - 1
    for i in np.flatnonzero(~ok):
        sc, p = 1.0, None; last = min(i + 10, n - 1)
        for j in range(i + 1, last + 1):
            if event[j]: sc *= c[j - 1] / ref[j]
            if O[j] > LD[j]: p = o[j]; break
            if C[j] > LD[j]: p = c[j]; break
        gross[i] = (c[last] if p is None else p) * sc / c[i] - 1; delayed[i] = True
    nextev = np.r_[event[1:], True]        # 沒有下一個成交日也當不能做
    # 還原價
    r = c / ref - 1; r[0] = np.nan; gap = o / ref - 1; intr = c / o - 1
    ac = np.cumprod(np.where(np.isnan(r), 1, 1 + r)); k = ac / c; ah, al, ao = h * k, l * k, o * k
    S = pd.Series
    def roll(x, w, fn, shift=0):
        q = getattr(S(x).rolling(w), fn)().values
        return q if not shift else np.r_[np.full(shift, np.nan), q[:-shift]]
    adv = roll(tv, 20, "mean", 1)
    F = {}
    rg = np.where(h > l, h - l, np.nan)
    F["r"], F["intr"] = r, intr
    F["pos"] = np.where(h > l, (c - l) / rg, 1.0)
    F["vr"] = tv / np.where(adv > 0, adv, np.nan)
    if STYLE != "lean":
        F["hi"], F["lo"] = h / ref - 1, l / ref - 1
        F["ush"], F["lsh"] = (h - np.maximum(o, c)) / ref, (np.minimum(o, c) - l) / ref
        F["vr5"] = tv / np.maximum(roll(tv, 5, "mean", 1), 1)
        sd = roll(ac, 20, "std"); m = roll(ac, 20, "mean")
        F["boll"] = (ac - m) / np.where(sd > 0, sd, np.nan); F["bw"] = sd / m
        e = S(ac).ewm(span=12, adjust=False).mean() - S(ac).ewm(span=26, adjust=False).mean()
        F["macd"] = ((e - e.ewm(span=9, adjust=False).mean()) / ac).values
        F["vol60"] = roll(r, 60, "std")
        F["ltv"] = np.log(np.maximum(tv, 1))
    for w in W["ret"]: F[f"ret{w}"] = ac / np.r_[np.full(min(w, n), np.nan), ac[:-w]][:n] - 1
    for w in W["on"]: F[f"on{w}"] = roll(gap, w, "mean"); F[f"id{w}"] = roll(intr, w, "mean")
    for w in W["ma"]: F[f"ma{w}"] = ac / roll(ac, w, "mean") - 1
    for w in W["hi"]: F[f"hi{w}"] = ac / roll(ah, w, "max", 1) - 1
    for w in W["rng"]: F[f"rng{w}"] = roll(ah, w, "max", 1) / roll(al, w, "min", 1) - 1
    big = (r >= .095) if STYLE == "alt" else locked
    for w in W["lu"]: F[f"lu{w}"] = roll(big.astype(float), w, "sum")
    for w in W["mx"]: F[f"mx{w}"] = roll(r, w, "max")
    F["vol20"] = np.sqrt(roll(np.log(h / l) ** 2, 20, "mean") / (4 * math.log(2))) if STYLE == "alt" else roll(r, 20, "std")
    # 法人：前一個成交日（之後 B 也用 shift 後的）
    P = {}
    for nm in ("f", "t", "e") if STYLE != "lean" else ("f", "t"):
        x = g[nm].values.astype(float); vv = np.where(v > 0, v, np.nan)
        P[f"i{nm}1"] = x / vv
        if STYLE != "lean": P[f"i{nm}5"] = roll(x, 5, "sum") / np.maximum(roll(v, 5, "sum"), 1)
    M = dict(gap=gap, locked=locked, lockdn=C <= LD, hitlu=hitlu, odd=odd, gross=gross, delayed=delayed, nextev=nextev, adv=adv,
             pc=np.r_[np.nan, c[:-1]], age=np.arange(n), a20=np.where(np.arange(n) >= 19, ac > roll(ac, 20, "mean"), np.nan),
             a60=np.where(np.arange(n) >= 59, ac > roll(ac, 60, "mean"), np.nan), lp=np.log(c), lo_=np.log(o),
             ogap20=ao / roll(ac, 20, "mean", 1) - 1, ohi20=ao / roll(ah, 20, "max", 1) - 1)
    return F, P, M

Fs, Ps, Ms = defaultdict(list), defaultdict(list), defaultdict(list)
for sid, g in px.groupby("sid", sort=False):
    a, b, m = per_stock(sid, g)
    for D, x in ((Fs, a), (Ps, b), (Ms, m)):
        for k, q in x.items(): D[k].append(np.asarray(q, dtype=bool if np.asarray(q).dtype == bool else np.float64 if k in ("gross", "adv") else np.float32))
F, P, M = ({k: np.concatenate(v) for k, v in D.items()} for D in (Fs, Ps, Ms)); del Fs, Ps, Ms
di = px.di.values; sid = px.sid.values; N = len(px)
first = np.r_[True, sid[1:] != sid[:-1]]
prev = np.arange(N) - 1; prev[first] = -1
fresh = (prev >= 0) & (di - di[np.maximum(prev, 0)] <= 5)      # 前一列距今 > 5 個交易日 → 缺值
def lag(x):
    y = x[np.maximum(prev, 0)].astype(np.float32); y[~fresh] = np.nan; return y
U = (M["adv"] >= 1e8) & (M["pc"] >= 10) & (M["age"] >= 120)
ind = px.sid.map(info.industry); noind = ind.isna().values | (ind.fillna("").str.strip() == "").values
mkt = px.sid.map(info.market).fillna("").values
if VAR == "strict": U &= (mkt != "emerging") & ~M["odd"]
log("特徵好了；U 列數", int(U.sum()), "平均每天", round(U.sum() / ND, 1))

# ---------- 大盤、產業、美股（每日） ----------
def dmean(x, w):
    z = w & ~np.isnan(x); s = np.bincount(di[z], x[z], ND); k = np.bincount(di[z], minlength=ND)
    return np.where(k > 0, s / np.maximum(k, 1), np.nan)
allm = np.ones(N, bool); r = F["r"].astype(float); gap = M["gap"].astype(float)
ix = idx.reindex(CAL); ic, io = ix.c.ffill(), ix.o
DS = {"mr": dmean(r, U), "mall": dmean(r, allm), "mlu": np.bincount(di, M["locked"], ND) / np.bincount(di, minlength=ND),
      "ab20": dmean(M["a20"].astype(float), allm), "ir1": ic.pct_change(fill_method=None).values, "ir5": ic.pct_change(5, fill_method=None).values,
      "im20": (ic / ic.rolling(20).mean() - 1).values, "im60": (ic / ic.rolling(60).mean() - 1).values}
if STYLE != "lean":
    DS |= {"mld": np.bincount(di, M["lockdn"], ND) / np.bincount(di, minlength=ND), "ab60": dmean(M["a60"].astype(float), allm),
           "ir20": ic.pct_change(20, fill_method=None).values, "im200": (ic / ic.rolling(200).mean() - 1).values, "iv20": ic.pct_change(fill_method=None).rolling(20).std().values,
           "mid": dmean(F["intr"].astype(float), U)}
DO = {"mgap": dmean(gap, U), "igap": (io / ic.shift(1) - 1).values}      # 今天開盤就知道
dts = pd.to_datetime(CAL)
DO["dow"] = dts.dayofweek.values.astype(float); DO["nd"] = np.r_[(dts[1:] - dts[:-1]).days.values, 1].astype(float)
if len(us):
    q = us.assign(p=us.a.fillna(us.c)).pivot(index="d", columns="s", values="p").sort_index().ffill()
    at = np.searchsorted(q.index.values, CAL) - 1                         # 美股日期 < 台股日期的最後一天
    for s in [x for x in ("^SOX", "^GSPC", "^IXIC", "TSM", "^VIX") if x in q.columns and not (STYLE == "lean" and x in ("^IXIC", "^VIX"))]:
        p = q[s].values; now = np.where(at >= 0, p[np.maximum(at, 0)], np.nan)
        b4 = np.r_[at[0] - 1, at[:-1]] if STYLE == "alt" else at - 1       # alt：上一個台股日開盤前看到的那天起累計
        DO["us" + s] = now / np.where(b4 >= 0, p[np.maximum(b4, 0)], np.nan) - 1
        if STYLE == "base": DO["us5" + s] = now / np.where(at >= 5, p[np.maximum(at - 5, 0)], np.nan) - 1
    if "^VIX" in q.columns and STYLE != "lean": DO["vix"] = np.where(at >= 0, q["^VIX"].values[np.maximum(at, 0)], np.nan)
IS, IO = {}, {}
if VAR != "noind":
    code = pd.factorize(ind.where(~noind, None))[0]; good = code >= 0; key = di.astype(np.int64) * (code.max() + 1) + np.maximum(code, 0)
    def imean(x, w):
        z = w & good & ~np.isnan(x); a = pd.DataFrame({"k": key[z], "x": x[z]}).groupby("k").x
        a = a.median() if STYLE == "alt" else a.mean()
        y = pd.Series(key).map(a).values.astype(float); fb = dmean(x, w)[di]; return np.where(good & ~np.isnan(y), y, fb)
    w = U if STYLE == "alt" else allm
    IS["ind_r"] = imean(r, w); up = np.nan_to_num(r) >= .05
    z = good & w; cnt = np.bincount(key[z], up[z], key.max() + 1); tot = np.bincount(key[z], minlength=key.max() + 1)
    oth = cnt[key] - (up & w); base_up = dmean(up.astype(float), w)[di]
    IS["ind_up"] = np.where(good, oth, base_up * np.median(tot[tot > 0]))
    if STYLE == "base": IS["ind_upf"] = np.where(good, oth / np.maximum(tot[key] - 1, 1), base_up)
    IO["ind_gap"] = imean(gap, w)
log("大盤產業好了")

# ---------- 組 A、B 特徵（只留 U 列） ----------
u = np.flatnonzero(U & (px.d.values >= "2015-07-01")); ud = di[u]
def dl(x): return np.r_[np.nan, x[:-1]]                                    # 前一個交易日
def build(k):
    X = {}
    for a, x in F.items(): X[a] = (x if k == "B" else lag(x))[u]
    for a, x in P.items(): X[a] = lag(x)[u]
    for a, x in IS.items(): X[a] = (x if k == "B" else lag(x))[u]
    for a, x in IO.items(): X[a] = x[u]
    X["gap"] = gap[u]; X["ladv"] = np.log(M["adv"][u]); X["lp"] = (M["lp"] if k == "B" else M["lo_"])[u]
    if k == "A" and STYLE != "lean": X["ogap20"], X["ohi20"] = M["ogap20"][u], M["ohi20"][u]
    D = {a: (x if k == "B" else dl(x)) for a, x in DS.items()} | DO
    for a, x in D.items(): X[a] = x[ud]
    X = {a: np.where(np.isfinite(x), x, np.nan).astype(np.float32) for a, x in X.items()}
    Dm = pd.DataFrame(D)
    for j in range(5): Dm[f"dow{j}"] = (Dm.dow == j).astype(float)
    return np.column_stack(list(X.values())), list(X), Dm.drop(columns="dow").replace([np.inf, -np.inf], np.nan).values

gr = M["gross"][u]; tradable = ~M["locked"][u] & ~M["nextev"][u] & np.isfinite(gr)
trn = (~M["nextev"][u] & np.isfinite(gr)) if VAR in ("train", "trainlock") else tradable
def daymean(x, z):
    s = np.bincount(ud[z], x[z], ND); k = np.bincount(ud[z], minlength=ND); return np.where(k > 0, s / np.maximum(k, 1), np.nan)
UM = daymean(gr, tradable); UT = daymean(gr, trn)
yr = np.array([int(x[:4]) for x in CAL]); SEED = {"seed1": 1, "seed2": 2}.get(VAR, 0)

def predict(k):
    X, names, D = build(k); pred = np.full(len(u), np.nan); mk = np.full(ND, np.nan); imp = {}
    for y in range(2018, 2025):
        te = yr[ud] == y
        if not te.any(): continue
        cut = np.flatnonzero(yr == y)[0] - 5; tr = trn & (ud < cut)
        if VAR in ("train", "clipfirst"):
            a, b = np.quantile(gr[tr], [.005, .995]); t = np.clip(gr[tr], a, b) - UT[ud[tr]]
        else:
            t = gr[tr] - UT[ud[tr]]; a, b = np.quantile(t, [.005, .995]); t = np.clip(t, a, b)
        m = HistGradientBoostingRegressor(max_iter=300, learning_rate=.03, max_leaf_nodes=15, min_samples_leaf=2000, l2_regularization=10, early_stopping=False, random_state=SEED)
        m.fit(X[tr], t); pred[te] = m.predict(X[te])
        dt = np.flatnonzero(np.isfinite(UT) & (np.arange(ND) < cut) & (CAL >= "2015-07-01")); mu, sd = np.nanmean(D[dt], 0), np.nanstd(D[dt], 0); sd = np.where(sd > 0, sd, 1)
        Z = lambda q: np.nan_to_num(np.clip((q - mu) / sd, -4, 4)); yy = np.clip(UT[dt], *np.quantile(UT[dt], [.005, .995]))
        dd = np.flatnonzero(yr == y); mk[dd] = Ridge(alpha=100).fit(Z(D[dt]), yy).predict(Z(D[dd]))
        log(k, y, "訓練列", int(tr.sum()), "特徵", len(names))
    return pred + mk[ud], pred, mk, len(names)

# ---------- 統計 ----------
def nw(x, L=5):
    x = np.asarray(x, float); n = len(x)
    if n < 10: return None
    e = x - x.mean(); s = e @ e / n
    for j in range(1, L + 1): s += 2 * (1 - j / (L + 1)) * (e[j:] @ e[:-j]) / n
    return float(x.mean() / math.sqrt(s / n)) if s > 0 else None
def net(g, c): b, s = COST[c]; return (1 + g) * (1 - s) / (1 + b) - 1
def stats(i, extra=False):
    g = gr[i]; d = ud[i]; o = {"n": len(i), "days": len(np.unique(d))}
    if not len(i): return o
    dm = lambda x: pd.Series(x).groupby(d).mean().values
    n2 = net(g, "c2"); w = n2 > 0
    o |= {"gross": 100 * g.mean(), "gross_med": 100 * np.median(g), "gross_day": 100 * dm(g).mean()}
    for c in COST: x = net(g, c); o |= {c: 100 * x.mean(), c + "_day": 100 * dm(x).mean(), c + "_t": nw(dm(x))}
    o |= {"win_c2": 100 * w.mean(), "avg_win": 100 * n2[w].mean() if w.any() else None, "avg_loss": 100 * n2[~w].mean() if (~w).any() else None}
    if extra:
        x = dm(n2); s = np.sort(x)[:-10]
        o |= {"excess_over_U": 100 * (g - UM[d]).mean(), "U_mean_those_days": 100 * UM[d].mean(), "c2_day_drop_best10": 100 * s.mean() if len(s) else None,
              "gross_clip5": 100 * np.clip(g, -.05, .05).mean(), "delayed_pct": 100 * M["delayed"][u][i].mean(),
              "odd_today_pct": 100 * M["odd"][u][i].mean(), "emerging_pct": 100 * (mkt[u][i] == "emerging").mean(), "no_industry_pct": 100 * noind[u][i].mean(),
              "gross_no_industry": 100 * g[noind[u][i]].mean() if noind[u][i].any() else None,
              "r_ge_7_pct": 100 * (r[u][i] >= .07).mean(), "r_le_m5_pct": 100 * (r[u][i] <= -.05).mean(), "adv_med_yi": float(np.median(M["adv"][u][i]) / 1e8),
              "gross_lt_m10_pct": 100 * (g < -.1).mean(), "gross_gt_10_pct": 100 * (g > .1).mean(),
              "top_month_share": float(pd.Series([CAL[q][:7] for q in d]).value_counts(normalize=True).head(6).sum())}
    return {a: (round(float(b), 4) if isinstance(b, (float, np.floating)) else b) for a, b in o.items()}
def pick(score, thr, top):
    z = np.flatnonzero(tradable & np.isfinite(score) & (score > thr)); q = pd.DataFrame({"i": z, "d": ud[z], "s": score[z]})
    return q.sort_values(["d", "s", "i"], ascending=[True, False, True]).groupby("d").head(top).i.values
res = {"variant": VAR, "last_date": CAL[-1], "rows_U": int(len(u)), "U_gross_dev_val": {}, "settings": {}, "calib": {}, "n_features": {}}
Y = yr[ud]
for a, z in (("dev", (Y >= 2018) & (Y <= 2021)), ("val", Y >= 2022)): res["U_gross_dev_val"][a] = stats(np.flatnonzero(tradable & z))
for k, sets in (("B", [("B-S>0.7 top1", .007, 1), ("B-S>1.0 top5", .01, 5)]), ("A", [("A-S>1.0 top5", .01, 5)])):
    sc, tree, mk, nf = predict(k); res["n_features"][k] = nf
    for nm, thr, top in sets:
        i = pick(sc, thr, top); y = Y[i]
        res["settings"][nm] = {"dev": stats(i[y <= 2021], True), "val": stats(i[y >= 2022], True), "all": stats(i, True),
                               "year": {int(q): stats(i[y == q]) for q in range(2018, 2025)}}
    for a, z in (("dev", Y <= 2021), ("val", Y >= 2022)):
        z = z & tradable & np.isfinite(sc); e = [-1, 0, .003, .005, .007, .01, .015, 1]
        res["calib"][f"{k}-{a}"] = {f"{100 * p:g}~{100 * q:g}": stats(np.flatnonzero(z & (sc > p) & (sc <= q))) for p, q in zip(e, e[1:])}
        dd = np.flatnonzero((yr >= 2018) & ((yr <= 2021) if a == "dev" else (yr >= 2022)) & np.isfinite(UM) & np.isfinite(mk))
        ex = gr - UM[ud]; res["calib"][f"{k}-{a}-corr"] = {"tree_vs_excess": round(float(np.corrcoef(tree[z], ex[z])[0, 1]), 4), "day_vs_Umean": round(float(np.corrcoef(mk[dd], UM[dd])[0, 1]), 4)}
os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True); json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1)
for nm, s in res["settings"].items():
    for p in ("dev", "val", "all"): print(nm, p, {k: s[p].get(k) for k in ("n", "days", "gross", "c2", "c2_day", "c2_t", "win_c2")})
log("完成")
