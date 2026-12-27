"""adv（反方）共用：執行 select_1.py 的資料和特徵段，再提供訓練、評估、疑似處置近似。規則見 RULES_adv.md。"""
import sys
ROOT = sys.argv[2] + "/research_flip/r2"
sys.path.insert(0, ROOT)
from lib import *  # noqa: E402,F403
SRC = open(ROOT + "/select_1.py").read()
CUT_FEAT = SRC.index("\ndef mat(f, m):")
CUT_TRAIN = SRC.index('for nm, f, m in (("A"')
NOISY = (lambda s: s[s.index("def noisy"):s.index("\n\nfor nm, f, m in")])(open(ROOT + "/select_2.py").read())


def front(g, upto=CUT_TRAIN):
    exec(compile(SRC[:upto], "select_1_front", "exec"), g)
    return g


def setup(g):
    """在 g（呼叫者的 globals）裡備好 D、M、特徵矩陣和工具。"""
    front(g)
    D, M, T, N, di, dt, YR, U, ok, raw, um, mat, zs, HP = (g[k] for k in "D M T N di dt YR U ok raw um mat zs HP".split())
    if N < 400000:                                            # 假資料測試：少種幾棵
        HP["max_iter"] = 20
    HGB, Ridge = g["HistGradientBoostingRegressor"], g["Ridge"]
    yday = YR[di]
    FE = {"A": (g["fA"], g["MA"]), "B": (g["fB"], g["MB"])}
    ZC = {}

    def Z_(nm):
        if nm not in ZC:
            f, m = FE[nm]
            G = np.column_stack(list(m.values())).astype(float)
            G[~np.isfinite(G)] = np.nan
            ZC[nm] = (mat(f, m), G, list(f) + list(m), list(m))
        return ZC[nm]

    def train(nm, hp=None, frac=None, seed=0, target=None, drop=(), embargo=5, window=None, clip=.005, extra=None):
        """回傳 S 型預測（樹＋每日 Ridge）。target(tr) → (樹的目標, 每日平均)；frac：訓練日抽樣。extra：另一個測試用矩陣。"""
        Z, G, cz, cg = Z_(nm)
        kz = [j for j, c in enumerate(cz) if c not in drop]
        kg = [j for j, c in enumerate(cg) if c not in drop]
        full = len(kz) == len(cz)
        p, p2, pm = np.full(N, np.nan), np.full(N, np.nan), np.full(T, np.nan)
        rng = np.random.default_rng(1000 + seed)
        h = {**HP, **(hp or {})}
        for Y in ((2018, 2022) if N < 400000 else range(2018, 2025)):
            b = dt.searchsorted(pd.Timestamp(f"{Y}-01-01")) - embargo
            keep = np.ones(T, bool)
            if frac:
                keep = rng.random(T) < frac
            if window:
                keep &= dt >= pd.Timestamp(f"{Y-window}-01-01")
            tr, te = np.where(ok & (di < b) & keep[di])[0], np.where(U & (yday == Y))[0]
            if len(tr) < 3000 or len(te) == 0:
                continue
            e, dm = raw[tr] - um[di[tr]], um
            if target:
                e, dm = target(tr, b, rng)
            fin = np.isfinite(e)
            tr, e = tr[fin], e[fin]
            e = np.clip(e, *np.quantile(e, [clip, 1 - clip]))
            mdl = HGB(**h).fit(Z[tr] if full else Z[np.ix_(tr, kz)], e)
            p[te] = mdl.predict(Z[te] if full else Z[np.ix_(te, kz)])
            if extra is not None:
                p2[te] = mdl.predict(extra[te])
            d_tr = np.where(np.isfinite(dm) & (np.arange(T) < b) & (dt >= "2015-07-01") & keep)[0]
            d_te = np.where(YR == Y)[0]
            a, c = zs(G[np.ix_(d_tr, kg)], G[np.ix_(d_te, kg)])
            pm[d_te] = Ridge(alpha=100.).fit(a, np.clip(dm[d_tr], *np.quantile(dm[d_tr], [.005, .995]))).predict(c)
        print(f"  訓練 {nm} {time.time()-T0:.0f}s", flush=True)
        return (p + pm[di], p2 + pm[di]) if extra is not None else p + pm[di]

    g.update(Z_=Z_, train=train, yday=yday)


r3 = lambda v: None if v is None or not np.isfinite(v) else round(float(v), 3)  # noqa: E731
CFG = {"B1": ("B", .007, 1, 1395), "B5": ("B", .010, 5, 1214), "A5": ("A", .010, 5, 815)}


def stat(D, k, g, d, yr, um=None, full=True):
    """dev／val／all：[筆數, 天數, 毛%, c2%, c2日平均%, 日t, 超過U%]"""
    o = {}
    for q, a, b in (("dev", 2018, 2021), ("val", 2022, 2024), ("all", 2018, 2024)):
        m = (yr >= a) & (yr <= b)
        if m.sum() < 2:
            o[q] = [int(m.sum())]
            continue
        x = net(g[m], "c2")
        dm = pd.Series(x).groupby(d[m]).mean().values
        o[q] = [int(m.sum()), len(dm), r3(100 * g[m].mean()), r3(100 * x.mean()), r3(100 * dm.mean()), nw_t(dm)] + ([r3(100 * np.nanmean(g[m] - um[d[m]]))] if um is not None else [])
    return o


def matched(D, p, n, K, base):
    """每天前 n 名裡分數最高的 K 筆（和真模型同樣筆數）。"""
    k = np.where(topn(D, p, n, base))[0]
    k = k[np.argsort(-p[k], kind="stable")[:K]]
    return np.sort(k)


def disposition(D, M):
    """用日 K 近似注意／處置。回傳各旗標（收盤 t 當下：dis_*＝買進日或賣出日在處置期內）。處置在觸發日收盤後公布、次一交易日起 10 日。"""
    N = len(D["di"])
    o = np.lexsort((D["di"], D["sid"]))
    sid, di = D["sid"][o], D["di"][o]

    def S(x, k):
        y = np.full(N, np.nan)
        same = (sid[k:] == sid[:-k]) & (di[k:] - di[:-k] <= k + 10)
        y[k:] = np.where(same, x[:-k], np.nan)
        return y
    AC, C, V, v60, tp = D["AC"][o], D["C"][o], D["V"][o], D["v60"][o], D["tpex"][o]
    tx = M["tx_close"]
    m6 = np.r_[np.full(6, np.nan), tx[6:] / tx[:-6] - 1][di]
    r6 = AC / S(AC, 6) - 1
    mv = np.abs(C - C / (1 + r6))
    a6, b6, pd6 = np.where(tp, .30, .32), np.where(tp, .23, .25), np.where(tp, 40, 50)
    a1 = ((np.abs(r6) > a6) | ((np.abs(r6) > b6) & (mv >= pd6))) & (np.abs(r6 - m6) >= .20)
    a2 = (AC / S(AC, 29) - 1 > 1.0) | (AC / S(AC, 59) - 1 > 1.3) | (AC / S(AC, 89) - 1 > 1.6)
    a3 = (np.abs(r6) > b6) & (V >= 5 * v60)
    c = np.nan_to_num(np.cumsum(np.nan_to_num(V)))
    v6 = (c - np.nan_to_num(S(c, 6), nan=np.nan)) / 6
    a8 = (v6 >= 5 * v60) & (V >= 5 * v60)
    st = a1 | a2 | a3 | a8
    br = st | (np.abs(r6) > b6)

    def cnt(x, n):
        z = np.cumsum(x.astype(float))
        first = np.r_[True, sid[1:] != sid[:-1]]
        st_ = np.maximum.accumulate(np.where(first, np.arange(N), 0))
        lo = np.maximum(np.arange(N) - n, st_ - 1)
        return z - np.where(lo >= 0, z[np.maximum(lo, 0)], 0)
    F = {}
    for nm, at in (("嚴", st), ("寬", br)):
        first_kind = a1 if nm == "嚴" else (np.abs(r6) > b6)
        tg = (cnt(first_kind, 3) >= 3) | (cnt(at, 5) >= 5) | (cnt(at, 10) >= 6) | (cnt(at, 30) >= 12)
        tg &= at                                          # 當天也要達標才會公布
        F["觸發" + nm] = tg
        F["處置" + nm] = cnt(tg, 11) > 0                    # t-10..t 有觸發：買進日或次一日（賣出日）在處置期
        F["買進日處置" + nm] = (cnt(tg, 11) - tg) > 0
    F["近10日有寬注意"] = cnt(br, 11) > 0
    F["近10日有嚴注意"] = cnt(st, 11) > 0
    F["6日漲超過25%"] = np.nan_to_num(r6) > .25
    out = {}
    for a, v in F.items():
        w = np.zeros(N, bool)
        w[o] = v
        out[a] = w
    # 近似準不準：觸發後 5 日均量／觸發前 5 日均量（處置期量通常會縮）；對照＝寬注意但沒觸發
    fv = np.full(N, np.nan)
    c5 = (c - S(c, 5)) / 5
    fv[:-5] = np.where(sid[5:] == sid[:-5], c5[5:], np.nan)
    chk = {}
    for nm in ("嚴", "寬"):
        t1 = F["觸發" + nm] & ~(F["買進日處置" + nm])
        chk["首次觸發" + nm] = [int(t1.sum()), r3(np.nanmedian(fv[t1] / c5[t1]))]
    z = br & ~F["觸發寬"] & ~F["買進日處置寬"]
    chk["有寬注意沒觸發"] = [int(z.sum()), r3(np.nanmedian(fv[z] / c5[z]))]
    return out, chk
