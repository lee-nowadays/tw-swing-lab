"""個股期貨隔夜（規則見 RULES_fut.md）。只讀 2024-12-31 以前；只輸出彙總。"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from lib import *  # noqa
from lib import _p
from math import erf
db, root, out = sys.argv[1:4]
D, M, X = load(db)
cal = pd.DatetimeIndex(X["cal"]); T = len(cal)
N = len(D["di"])
Z = np.load(os.environ["EXTRA"] + "/fut_pre2025.npz")
F = pd.DataFrame(Z["a"], columns=list(Z["cols"])); meta = Z["meta"]
assert F.date.max() < 20250101
chk = {}

# ---------- 期貨表 ----------
cd = cal.strftime("%Y%m%d").astype(int).values
i = np.searchsorted(cd, F.date.values); i2 = np.minimum(i, T - 1)
F["di"] = np.where(cd[i2] == F.date.values, i2, -1)
chk["日期對不到現股日曆的列%"] = round(100 * float((F.di < 0).mean()), 3)
F = F[F.di >= 0].copy()
F["ci"] = F.ci.astype(int); F["cm"] = F.cm.astype(int)
tx = F[(F.ci == 0) & (F.am == 0)]
ltd = tx.groupby("cm").date.max().to_dict()


def last_day(cm):
    if cm in ltd and cm <= 202412:
        return ltd[cm]
    d = pd.Timestamp(cm // 100, cm % 100, 1)
    w = d + pd.Timedelta(days=(2 - d.weekday()) % 7 + 14)
    return int(w.strftime("%Y%m%d"))


F["ltd"] = F.cm.map({c: last_day(c) for c in F.cm.unique()})
P = F[F.am == 0].sort_values(["ci", "cm", "di"]).reset_index(drop=True)
KEY = P.ci.values.astype(np.int64) * 10 ** 12 + P.cm.values.astype(np.int64) * 10 ** 5 + P.di.values
assert (np.diff(KEY) > 0).all(), "重複列"


def shift(col, k):
    """同一契約、日曆上第 di+k 天的值；沒有就 nan。"""
    q = KEY + k; j = np.minimum(np.searchsorted(KEY, q), len(KEY) - 1)
    return np.where(KEY[j] == q, P[col].values[j], np.nan)


for c in ("open", "close", "settle", "vol", "low", "high"):
    P[c + "1"] = shift(c, 1)
P["psettle"] = shift("settle", -1); P["pclose"] = shift("close", -1); P["pvol"] = shift("vol", -1)
nx = np.r_[cd[1:], 99999999]
P["ok"] = (nx[P.di.values] < P.ltd) & (P.close > 0) & (P.vol > 0)
Q = P[P.ok & (P.rk <= 9 if "rk" in P else True)].copy()
Q["m"] = Q.groupby(["ci", "di"]).cm.rank(method="first")
Q = Q[Q.m <= 2].sort_values(["ci", "di", "vol", "cm"], ascending=[True, True, False, True]).drop_duplicates(["ci", "di"])
chk["用到次月的比例%"] = round(100 * float((Q.m == 2).mean()), 1)
sid_ix = {s: k for k, s in enumerate(X["names"])}
dk = D["sid"].astype(np.int64) * 10 ** 5 + D["di"]; od = np.argsort(dk); dks = dk[od]
C, AC = D["C"], D["AC"]
FUT = {}
CO = ("close", "settle", "vol", "open1", "close1", "settle1", "vol1", "high1", "low1", "psettle", "cm")
mism, codes_ok = [], {"std": set(), "small": set()}
for kind, fl in (("std", "0"), ("small", "1")):
    A = {c: np.full(N, np.nan) for c in CO}; A["ci"] = np.full(N, -1)
    for ci in range(1, len(meta)):
        code, sid, sm = meta[ci]
        if sm != fl or sid not in sid_ix:
            continue
        q = Q[Q.ci == ci]
        kk = sid_ix[sid] * 10 ** 5 + q.di.values.astype(np.int64)
        j = np.minimum(np.searchsorted(dks, kk), N - 1); m = dks[j] == kk
        q, r = q[m], od[j[m]]
        if not len(q):
            continue
        dv = np.abs(q.close.values / C[r] - 1); yr = cal.year.values[q.di.values]
        med = pd.Series(dv).groupby(yr).median(); okm = pd.Series(yr).map(med).values <= .03
        mism.append((kind, len(med), int((med > .03).sum())))
        q, r = q[okm], r[okm]
        better = ~(A["vol"][r] >= q.vol.values)          # 同一檔兩個代號就取量大的
        q, r = q[better], r[better]
        for c in CO:
            A[c][r] = q[c].values
        A["ci"][r] = ci
        if len(q):
            codes_ok[kind].add(ci)
    FUT[kind] = A
nmeta = {"std": sum(m[2] == "0" for m in meta) - 1, "small": sum(m[2] == "1" for m in meta) - 2}
chk["涵蓋"] = {k: {"抓到代號": nmeta[k], "對到面板且價格相符": len(codes_ok[k]), "代號年剔除": sum(b for a, _, b in mism if a == k), "代號年": sum(n for a, n, _ in mism if a == k)} for k in ("std", "small")}
big = topn(D, D["adv60"], 150, D["adv20"] >= 1e8)
y16 = D["date"] >= np.datetime64("2016-01-01")
yr = cal.year.values[D["di"]]
chk["前150名裡有標準期貨且量>=100的比例%_分年"] = {int(y): round(100 * float((np.nan_to_num(FUT["std"]["vol"])[big & (yr == y)] >= 100).mean()), 1) for y in range(2016, 2025)}
chk["每天可做檔數_分年(量>=100/500/2000)"] = {int(y): [round(float((np.nan_to_num(FUT["std"]["vol"])[yr == y] >= v).sum() / max(1, len(np.unique(D["di"][yr == y])))), 1) for v in (100, 500, 2000)] for y in range(2016, 2025)}
chk["小型每天可做檔數_分年"] = {int(y): round(float((np.nan_to_num(FUT["small"]["vol"])[yr == y] >= 100).sum() / max(1, len(np.unique(D["di"][yr == y])))), 1) for y in range(2016, 2025)}

# ---------- 盤後列的日期歸屬 ----------
qn = lambda x, p=(.5,): [round(100 * float(v), 3) for v in np.nanquantile(np.asarray(x, float), p)] if np.isfinite(x).any() else None  # noqa: E731
usk = [k for k in M if k.startswith("us_prev_")]
sox = "us_prev_^SOX" if "us_prev_^SOX" in M else (usk[0] if usk else None)
am = {}
for lab, cis in (("TX", [0]), ("個股", [k for k in range(3, len(meta))])):
    a = F[(F.am == 1) & F.ci.isin(cis) & (F.vol > 0) & (F.close > 0)].sort_values(["ci", "di", "vol"], ascending=[True, True, False]).drop_duplicates(["ci", "di"])
    if not len(a):
        continue
    k = a.ci.values.astype(np.int64) * 10 ** 12 + a.cm.values.astype(np.int64) * 10 ** 5 + a.di.values

    def at(col, s):
        q = k + s; j = np.minimum(np.searchsorted(KEY, q), len(KEY) - 1)
        v = np.where(KEY[j] == q, P[col].values[j], np.nan); return np.where(v > 0, v, np.nan)
    r = (a.close / a.open - 1).values
    cr = lambda z: round(float(pd.Series(r).corr(pd.Series(z))), 3)  # noqa: E731
    am[lab] = {"n": len(a), "|盤後開/前一天日盤收-1|中位": qn(np.abs(a.open.values / at("close", -1) - 1)), "|盤後開/當天日盤收-1|中位": qn(np.abs(a.open.values / at("close", 0) - 1)),
               "|當天日盤開/盤後收-1|中位": qn(np.abs(at("open", 0) / a.close.values - 1)), "|隔天日盤開/盤後收-1|中位": qn(np.abs(at("open", 1) / a.close.values - 1)),
               "盤後漲跌和『該日台股開盤前已知美股』相關": cr(M[sox][a.di.values]) if sox else None, "和『該日收盤後的美股』相關": cr(M[sox.replace("prev", "next")][a.di.values]) if sox else None}
chk["盤後列日期歸屬"] = am

# ---------- 價格 ----------
S = FUT["std"]; SM = FUT["small"]
sraw1 = C * D["so1"] / AC; c1raw = C * D["C1"] / AC           # 沒有事件時，隔天現股開盤／收盤的原始價
nextok = np.zeros(N, bool); g1 = D["di"] + 1 < T
nextok[g1] = D["nd"][g1] == cal.values.astype("datetime64[D]").astype(float)[D["di"][g1] + 1]


def ntick(p):                                                  # 2026-07-06 起的股票期貨跳動
    return np.select([p < 10, p < 50, p < 100, p < 500, p < 2500], [0.01, 0.05, 0.1, 0.5, 1.0], 5.0)


for A in (S, SM):
    A["LU"] = floor_tick(np.nan_to_num(A["psettle"] * 1.1)); A["LU"][~(A["psettle"] > 0)] = np.inf
    A["LD1"] = ceil_tick(np.nan_to_num(A["settle"] * .9)); A["LU1"] = floor_tick(np.nan_to_num(A["settle"] * 1.1))
    A["has1"] = (A["vol1"] > 0) & (A["open1"] > 0) & (A["close1"] > 0)
    A["alt"] = np.where(A["settle1"] > 0, A["settle1"], np.nan)
    A["b0"] = A["close"] / C - 1
    A["base"] = np.isfinite(A["close"]) & D["notlu"] & ~D["ev1"] & y16 & (A["close"] < A["LU"] - EPS)
    A["tk2"] = 2 * tick(np.nan_to_num(A["close"], nan=1)) / A["close"]
chk["隔天現股停牌或沒成交而不做%(量>=100)"] = round(100 * float((~nextok)[S["base"] & (S["vol"] >= 100) & (D["di"] < T - 1)].mean()), 3)
for A in (S, SM):
    A["base"] &= nextok


def exit_px(A, how, side=1):
    if how == "settle1":
        return A["alt"]
    if how == "close1":
        return np.where(A["has1"], A["close1"], A["alt"])
    if how == "p900":
        return sraw1 * np.where(A["has1"], A["close1"] / c1raw, 1.0)
    bad = (A["open1"] <= A["LD1"] + EPS) if side > 0 else (A["open1"] >= A["LU1"] - EPS)
    return np.where(A["has1"], np.where(bad, A["close1"], A["open1"]), A["alt"])


COSTS = {"k1": (1, 20, tick), "k2": (2, 50, tick), "k3": (3, 50, tick), "k2n": (2, 50, ntick), "k2c20": (2, 20, tick)}


def cost(p, x, mult, c, idx=False):
    k, cm, tf = COSTS[c]
    return 2e-5 * (1 + x / p) + 2 * cm / (p * mult) + k * (np.ones(len(p)) if idx else tf(p)) / p


SEG2 = {"dev": SEG["dev"], "val": SEG["val"], "all": ("2016-01-01", "2025-01-01")}
R, TR = {}, {}


def stats(g, cs, di, sg=None, w=None):
    o = {"n": len(g), "days": int(len(np.unique(di)))}

    def dm(v):
        return pd.Series(v).groupby(di).mean()
    d0 = dm(g)
    o["gross"], o["gross_win"], o["gross_day"], o["gross_t"] = _p(g.mean()), round(100 * float((g > 0).mean()), 1), _p(d0.mean()), nw_t(d0.values)
    for c, v in cs.items():
        z = g - v; dd = dm(z)
        o[c] = {"mean": _p(z.mean()), "win": round(100 * float((z > 0).mean()), 1), "day": _p(dd.mean()), "t": nw_t(dd.values)}
    z = g - cs["k2"]; m = z > 0
    o["avg_win"], o["avg_loss"] = _p(z[m].mean()) if m.any() else None, _p(z[~m].mean()) if (~m).any() else None
    o["worst"], o["worst1pct"], o["worst_day"] = _p(z.min()), _p(np.quantile(z, .01)), _p(dm(z).min())
    o["day_win"] = round(100 * float((dm(z) > 0).mean()), 1)
    if sg is not None:
        f = np.isfinite(sg)
        o["同批現股收盤到開盤"] = {"gross": _p(sg[f].mean()), "c2": _p(net(sg[f], "c2").mean())}
        o["cost_k2"] = _p(cs["k2"].mean())
    return o


def finish(name, g, cs, di, sg, extra):
    r = dict(extra)
    dt = cal.values[di]
    for q, (a, b) in SEG2.items():
        m = (dt >= np.datetime64(a)) & (dt < np.datetime64(b))
        if m.any():
            r[q] = stats(g[m], {c: v[m] for c, v in cs.items()}, di[m], None if sg is None else sg[m])
    y = cal.year.values[di]
    r["by_year"] = {int(v): [int((y == v).sum()), _p(g[y == v].mean()), _p((g - cs["k2"])[y == v].mean())] for v in np.unique(y)}
    dd = pd.Series(g - cs["k2"]).groupby(di).mean()
    e = np.cumprod(1 + dd.values); pk = np.maximum.accumulate(np.r_[1, e])[1:]
    if len(dd):
        ny = 9.0; r["一倍曝險"] = {"年化k2": round(100 * (max(e[-1], 1e-9) ** (1 / ny) - 1), 1), "最大跌幅": round(100 * float((e / pk - 1).min()), 1)}
    R[name] = r; TR[name] = (g, cs, di)
    z = lambda q: f"{q} n{r[q]['n']} 毛{r[q]['gross']} k1 {r[q]['k1']['mean']} k2 {r[q]['k2']['mean']}/{r[q]['k2']['day']} t{r[q]['k2']['t']} 勝{r[q]['k2']['win']}" if q in r else q + " 0"  # noqa: E731
    print(f"{name[:34]:<34} | {z('dev')} | {z('val')}", flush=True)


def ev(name, sel, A=S, mult=2000, entry="close", ex="open", minvol=100, side=None, need_both=0):
    s = sel & A["base"] & (A["vol"] >= minvol)
    sd = np.ones(N) if side is None else side
    e = A[entry]; x = np.where(sd > 0, exit_px(A, ex, 1), exit_px(A, ex, -1))
    v = np.isfinite(x) & (x > 0) & (e > 0)
    miss = int((s & ~v).sum()); k = np.where(s & v)[0]
    g = x[k] / e[k] - 1
    bad = np.abs(g) > .25; k, g = k[~bad], g[~bad]
    ext = {"沒價格不能算": miss, "超過25%剔除": int(bad.sum()), "隔天沒成交改結算價%": round(100 * float((~A["has1"][k]).mean()), 2) if len(k) else None}
    if need_both:
        c = [np.bincount(D["di"][k[sd[k] == q]], minlength=T) for q in (1, -1)]
        k2 = (c[0] >= need_both) & (c[1] >= need_both); m = k2[D["di"][k]]; k, g = k[m], g[m]
    cs = {c: cost(e[k], x[k], mult, c) for c in COSTS}
    sg = (sraw1[k] / C[k] - 1) * sd[k]
    finish(name, g * sd[k], cs, D["di"][k], sg, ext)
    return k


tr = lambda A=S, v=100: A["base"] & (A["vol"] >= v)  # noqa: E731
allm = np.ones(N, bool)
a8 = lambda n=10, sc="on20", v=100, uni=big, extra=True: topn(D, D[sc] if isinstance(sc, str) else sc, n, uni & tr(S, v) & extra)  # noqa: E731
A8 = a8()
VAR = [("收→開★", "close", "open"), ("收→0900代理", "close", "p900"), ("收→隔天收", "close", "close1"), ("收→隔天結算", "close", "settle1"), ("結算→開", "settle", "open"), ("結算→隔天結算", "settle", "settle1")]
for nm, s in (("ALL", allm), ("A8", A8)):
    for lab, en, ex in VAR:
        ev(f"{nm} {lab}", s, entry=en, ex=ex)
ev("ALL 量500", allm, minvol=500); ev("ALL 量2000", allm, minvol=2000)
ev("ALL 2跳≤0.25%", S["tk2"] <= .0025); ev("ALL 基差≤0", S["b0"] <= 0)
ev("A8 先挑現股再看期貨", topn(D, D["on20"], 10, big & D["notlu"] & (D["adv20"] >= 1e8)))
ev("A8 量500", a8(v=500), minvol=500); ev("A8 量2000", a8(v=2000), minvol=2000)
ev("A8 前5", a8(5)); ev("A8 前20", a8(20)); 
on10 = np.full(N, np.nan)
o_ = np.lexsort((D["di"], D["sid"])); w_ = pd.Series(D["on"][o_]).groupby(D["sid"][o_]).rolling(10, min_periods=10).mean().values; on10[o_] = w_
ev("A8 10天", a8(sc=on10)); ev("A8 60天", a8(sc="on60"))
ev("A8 2跳≤0.25%", a8(extra=S["tk2"] <= .0025)); ev("A8 基差≤0", a8(extra=S["b0"] <= 0))
fon = np.where(S["has1"] & S["base"], S["open1"] / S["close"] - 1, np.nan)       # t→t+1，要往後移一天才是已知
w_ = pd.Series(fon[o_]).groupby(D["sid"][o_]).transform(lambda q: q.shift(1).rolling(20, min_periods=15).mean()).values
fo20 = np.full(N, np.nan); fo20[o_] = w_
ev("A8 期貨自己的隔夜20天", a8(sc=fo20)); ev("A8 不限前150名", a8(uni=allm))
di = D["di"]
ev("A8 加權>200日線", A8 & (M["tx_close"] > M["tx_ma200"])[di]); ev("A8 加權>20日線", A8 & (M["tx_close"] > M["tx_ma20"])[di])
ev("A8 不隔假日", A8 & (M["gapdays"] <= 1)[di]); ev("A8 前晚費半漲", A8 & (M[sox] > 0)[di] if sox else A8); ev("A8 個股當天漲", A8 & (D["r"] > 0))
br = (AC > D["hc60"]) & (D["r"] > 0)
ev("突破60日 量2倍", br & (D["vr"] >= 2)); ev("突破60日", br)
ev("3天跌7% 200日線上", (D["ret3"] <= -.07) & (AC > D["ma200"])); ev("3天跌10% 200日線上", (D["ret3"] <= -.10) & (AC > D["ma200"]))
st_ = (D["pos"] >= .8) & (D["vr"] >= 2)
ev("強勢收高 5%", st_ & (D["r"] >= .05)); ev("強勢收高 3%", st_ & (D["r"] >= .03)); ev("開低走高", (D["O"] <= D["ref"] * .98) & (C > D["ref"]))
for lab, sc, n in (("多空 20天 10/10", "on20", 10), ("多空 20天 20/20", "on20", 20), ("多空 60天 10/10", "on60", 10)):
    lo, sh = topn(D, D[sc], n, big & tr()), topn(D, -D[sc], n, big & tr())
    b = lo & sh; lo, sh = lo & ~b, sh & ~b
    ev(lab, lo | sh, side=np.where(lo, 1.0, -1.0), need_both=5)

# ---------- 台指 ----------
q = Q[(Q.ci == 0)].set_index("di"); q = q[(q.vol >= 100) & (cal.year.values[q.index.values] >= 2016)]
q = q[(q.open1 > 0) & (q.close1 > 0)]
tdi = q.index.values; ton = pd.Series(np.nan, index=range(T)); ton[tdi] = (q.open1 / q.close - 1).values
ton20 = ton.shift(1).rolling(20, min_periods=15).mean().values
stx = np.r_[M["tx_open"][1:], np.nan] / M["tx_close"] - 1


def evt(name, mask, ex="open1"):
    m = mask[tdi]; e, x, d = q.close.values[m], q[ex].values[m], tdi[m]
    finish(name, x / e - 1, {c: cost(e, x, 200, c, True) for c in COSTS}, d, stx[d], {})


at_ = np.ones(T, bool)
evt("TX 每天", at_); evt("TX >200日線", M["tx_close"] > M["tx_ma200"]); evt("TX >20日線", M["tx_close"] > M["tx_ma20"]); evt("TX 不隔假日", M["gapdays"] <= 1)
evt("TX 過去20天隔夜>0", ton20 > 0); evt("TX 前晚費半漲", M[sox] > 0 if sox else at_); evt("TX 每天 抱到隔天收", at_, "close1")
# ---------- 小型 ----------
ev("小型 全部", allm, A=SM, mult=100)
ev("小型 20天隔夜前5", topn(D, D["on20"], 5, tr(SM)), A=SM, mult=100)
ev("小型 2跳＋手續費≤0.25%", SM["tk2"] + 100 / (SM["close"] * 100) <= .0025, A=SM, mult=100)

# ---------- 檢查（不算設定） ----------
b1 = np.where(S["has1"], S["open1"] / sraw1 - 1, np.nan)
fo = np.where(S["has1"], S["open1"] / S["close"] - 1, np.nan); so = sraw1 / C - 1
sel = tr(S, 1)
vt = {"1-99": (1, 100), "100-499": (100, 500), "500-1999": (500, 2000), "2000+": (2000, 1e12)}
chk["期貨對現股_按當天量"] = {}
for lab, (a, b) in vt.items():
    m = sel & (S["vol"] >= a) & (S["vol"] < b) & np.isfinite(fo) & (np.abs(fo) < .25)
    if m.sum() < 50:
        continue
    chk["期貨對現股_按當天量"][lab] = {"n": int(m.sum()), "基差 13:45對13:30 平均/絕對值中位": [_p(np.nanmean(S["b0"][m])), qn(np.abs(S["b0"][m]))[0]], "開盤基差 08:45對09:00 平均/絕對值中位": [_p(np.nanmean(b1[m])), qn(np.abs(b1[m]))[0]],
        "隔夜 期貨/現股 平均": [_p(fo[m].mean()), _p(so[m].mean())], "相關": round(float(np.corrcoef(fo[m], so[m])[0, 1]), 3), "收盤對結算 差>0.5%的比例": round(100 * float((np.abs(S["close"] / S["settle"] - 1)[m] > .005).mean()), 2),
        "收盤對結算 平均差": _p(np.nanmean((S["close"] / S["settle"] - 1)[m])), "2跳占價格 中位": qn(S["tk2"][m])[0], "隔天沒成交%": round(100 * float((~S["has1"])[sel & (S["vol"] >= a) & (S["vol"] < b)].mean()), 2)}
evm = np.isfinite(S["close"]) & D["ev1"] & S["has1"] & (S["vol"] >= 100) & (D["yld1"] > .02)
fr = S["open1"] / S["close"] - 1
chk["除權息那夜(殖利率>2%)"] = {"n": int(evm.sum()), "期貨原始跳空 平均": _p(np.nanmean(fr[evm])), "現股還原後跳空 平均": _p(np.nanmean((D["so1"] / AC - 1)[evm])), "平均殖利率": _p(np.nanmean(D["yld1"][evm]))}


def table(mask, A=S, mult=2000, groups=None):
    o = {}
    x = exit_px(A, "open"); g = x / A["close"] - 1
    for lab, m in groups.items():
        r = {}
        for q_, (a, b) in SEG2.items():
            if q_ == "all":
                continue
            k = np.where(mask & m & np.isfinite(g) & (np.abs(g) < .25) & (D["date"] >= np.datetime64(a)) & (D["date"] < np.datetime64(b)))[0]
            if len(k) < 100:
                continue
            c = {z: cost(A["close"][k], x[k], mult, z) for z in ("k1", "k2", "k2n")}
            dm = pd.Series(g[k] - c["k2"]).groupby(D["di"][k]).mean()
            r[q_] = {"n": len(k), "毛": _p(g[k].mean()), "現股同批毛": _p(np.nanmean(so[k])), "k1": _p((g[k] - c["k1"]).mean()), "k2": _p((g[k] - c["k2"]).mean()), "k2n": _p((g[k] - c["k2n"]).mean()), "k2 日平均": _p(dm.mean()), "t": nw_t(dm.values)}
        o[lab] = r
    return o


rk = np.full(N, 9999.0); kk = np.where(np.isfinite(D["adv60"]))[0]; rk[kk] = pd.Series(-D["adv60"][kk]).groupby(D["di"][kk]).rank().values
px = S["close"]
GR = {"量100-499": (S["vol"] >= 100) & (S["vol"] < 500), "量500-1999": (S["vol"] >= 500) & (S["vol"] < 2000), "量2000+": S["vol"] >= 2000, "現股成交額前20": rk <= 20, "21-50": (rk > 20) & (rk <= 50), "51-150": (rk > 50) & (rk <= 150), "150後": rk > 150,
      "股價<50": px < 50, "50-100": (px >= 50) & (px < 100), "100-200": (px >= 100) & (px < 200), "200-500": (px >= 200) & (px < 500), "500-1000": (px >= 500) & (px < 1000), "1000+": px >= 1000,
      "2跳≤0.25%": S["tk2"] <= .0025, "0.25-0.4%": (S["tk2"] > .0025) & (S["tk2"] <= .004), ">0.4%": S["tk2"] > .004}
tiers = {"ALL": table(tr(), groups=GR), "A8前20檔": table(a8(20), groups=GR),
         "小型ALL": table(tr(SM), A=SM, mult=100, groups={"量100-499": (SM["vol"] >= 100) & (SM["vol"] < 500), "量500-1999": (SM["vol"] >= 500) & (SM["vol"] < 2000), "量2000+": SM["vol"] >= 2000, "股價<300": SM["close"] < 300, "300-1000": (SM["close"] >= 300) & (SM["close"] < 1000), "1000+": SM["close"] >= 1000})}
# 每天依 20 天隔夜分五組
qt = {}
mk = big & tr() & np.isfinite(D["on20"]); kk = np.where(mk)[0]; pr = np.full(N, np.nan); pr[kk] = pd.Series(D["on20"][kk]).groupby(D["di"][kk]).rank(pct=True).values
qt = table(mk, groups={f"第{j+1}組": (pr > j / 5) & (pr <= (j + 1) / 5) for j in range(5)})
# 保證金
mg = {}
for lab, A, mult, m in (("標準 A8", S, 2000, A8), ("標準 ALL", S, 2000, tr()), ("小型 全部", SM, 100, tr(SM))):
    m = m & (D["date"] >= np.datetime64("2022-01-01")); x = exit_px(A, "open"); g = x / A["close"] - 1
    k = np.where(m & np.isfinite(g) & (np.abs(g) < .25))[0]
    if len(k) < 20:
        continue
    no = A["close"][k] * mult; pl = g[k] * no
    mg[lab + " 2022-24"] = {"契約金額 10/50/90分位(元)": [int(round(v, -3)) for v in np.quantile(no, (.1, .5, .9))], "一口保證金中位 13.5%/20.25%(元)": [int(round(float(np.median(no)) * v, -2)) for v in (.135, .2025)], "最差隔夜%": _p(g[k].min()), "1%分位隔夜%": _p(np.quantile(g[k], .01)),
        "一口最差隔夜虧損(元)": int(round(pl.min(), -3)), "一口隔夜虧損1%分位(元)": int(round(float(np.quantile(pl, .01)), -2)), "虧損吃掉13.5%保證金一半以上的比例%": round(100 * float((g[k] < -.0675).mean()), 3), "每筆平均淨賺k2(元)": int((pl - cost(A["close"][k], x[k], mult, "k2") * no).mean())}
# Holm（只算本代號）
pv = {n: .5 * (1 - erf((r["all"]["k2"]["t"] or -9) / 2 ** .5)) for n, r in R.items() if "all" in r}
o_ = sorted(pv, key=pv.get); holm, run = {}, 0
for j, n in enumerate(o_):
    run = max(run, min(1, pv[n] * (len(pv) - j))); holm[n] = round(run, 4)
passed = {}
for n, r in R.items():
    if not all(q in r for q in ("dev", "val", "all")):
        continue
    c1_ = all(r[q]["k2"][z] is not None and r[q]["k2"][z] > 0 for q in ("dev", "val") for z in ("mean", "day"))
    c2_ = (r["all"]["k2"]["t"] or -9) >= 3 and holm[n] < .05; c3_ = r["val"]["k3"]["mean"] > 0
    passed[n] = {"1": bool(c1_), "2(只用本代號Holm)": bool(c2_), "3(k3)": bool(c3_), "holm_p": holm[n]}
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump({"tag": "fut", "n_trials": len(R), "costs": {k: [v[0], v[1]] for k, v in COSTS.items()}, "checks": chk, "passed": passed, "results": R, "tiers": tiers, "隔夜五組": qt, "保證金": mg}, open(out, "w"), ensure_ascii=False, indent=1, default=float)
print("設定數", len(R), "存", out)
