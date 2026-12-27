"""adv 檢查 1（挑股條件）、2、4（相似股、簡單規則）、5、6、7、8。規則見 RULES_adv.md。"""
import sqlite3
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from adv_common import *  # noqa: E402,F403
np.seterr(all="ignore")
setup(globals())
if N < 400000:                                                # 假資料預測值很小，門檻放低才有單
    CFG = {a: (b, .0005, n, 300) for a, (b, t, n, K) in CFG.items()}
fake = N < 400000
OUT = {}
exec(NOISY.replace("default_rng(0)", "default_rng(NSEED)"), globals())
NSEED = 0
P = {"A": train("A")}
Znoise = {}
f, m = fB, MB
P["B"] = train("B")
for lab, sd in (("0.3%", .003), ("0.5%", .005), ("波動10%", np.nan_to_num(D["vol20"] * .1, nan=.003))):
    P["N" + lab] = train("B", extra=mat({**f, **noisy(sd)}, m))[1]
FLAG, OUT["處置近似檢查（觸發後5日均量/前5日）"] = disposition(D, M)
C, AC_ = D["C"], D["AC"]
r20p, v20p = P1(D["ret20"]), P1(D["vol20"])
nextdi = np.full(N, -1)                                       # 下一列（同檔）的位置
o = np.lexsort((di, D["sid"]))
s_ = D["sid"][o][1:] == D["sid"][o][:-1]
nextdi[o[:-1][s_]] = o[1:][s_]
calday = D["date"].astype("datetime64[D]").astype(float)
nxcal = np.r_[pd.DatetimeIndex(X["cal"]).values.astype("datetime64[D]").astype(float)[1:], np.nan][di]
nx = lambda a: np.where(nextdi >= 0, np.asarray(a, float)[np.maximum(nextdi, 0)], np.nan)  # noqa: E731
O1, LU1r, LD1r, H1r, L1r, V1 = nx(D["O"]), nx(D["LU"]), nx(D["LD"]), nx(D["H"]), nx(D["L"]), nx(D["V"])
# 資料可疑旗標
bigjump = np.abs(D["r"]) > .105
cs = np.zeros(N)
b_ = pd.Series(bigjump[o].astype(float)).groupby(D["sid"][o]).transform(lambda v: v.rolling(60, min_periods=1).sum()).values
cs[o] = b_
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
ca = pd.read_sql("SELECT stock_id, date, kind FROM corporate_actions WHERE kind != 'dividend' AND date < '2025-01-01'", con)
con.close()
near = np.zeros(N, bool)
sidx = {s: i for i, s in enumerate(X["names"])}
cad = pd.to_datetime(ca.date).values
ci = np.searchsorted(X["cal"], cad)
bad_ = {(sidx[s], int(c) + j) for s, c in zip(ca.stock_id, ci) if s in sidx for j in range(-3, 4)}
near = np.array([(a, b) in bad_ for a, b in zip(D["sid"].tolist(), di.tolist())]) if bad_ else near
SUS = {"下一筆不是下個交易日": D["nd"] != nxcal, "前後3天有減資或分割": near, "過去60日有單日>10.5%": cs > 0, "開盤超出當日漲跌停": (O1 > LU1r + EPS) | (O1 < LD1r - EPS),
       "開盤不在當日高低之間": (O1 > H1r + EPS) | (O1 < L1r - EPS), "隔夜≥9.5%": raw >= .095, "隔夜剛好0": raw == 0, "隔天量<20日均量5%": V1 < .05 * D["v20"]}
nm_all = ["下一筆不是下個交易日", "前後3天有減資或分割", "過去60日有單日>10.5%", "開盤超出當日漲跌停", "開盤不在當日高低之間", "隔夜≥9.5%", "隔天量<20日均量5%"]
SUS["以上可疑全部（不含剛好0）"] = np.any([SUS[a] for a in nm_all], 0)
tk = tick(C) / C
tk1 = tick(O1) / O1
w_ = pd.PeriodIndex(dt, freq="W").astype(str).values if False else np.asarray(dt.to_period("W").astype(str))


def netx(k, g, slip_b, slip_s):
    return (1 + g) * (1 - slip_s) * (1 - F6 - .003) / ((1 + slip_b) * (1 + F6)) - 1


def seg3(k, x):
    y = yday[k]
    return [r3(100 * x[y <= 2021].mean()), r3(100 * x[y >= 2022].mean()), r3(100 * x.mean())]


def boot(x, d, nb=10000):
    """以週為區塊；H0：每筆平均＝0。回傳單尾 p（每筆平均和日平均）。"""
    wk = pd.factorize(w_[d])[0]
    nw = wk.max() + 1
    s, n = np.bincount(wk, x, nw), np.bincount(wk, minlength=nw)
    dm = pd.Series(x).groupby(d).mean()
    wd = pd.factorize(w_[dm.index.values])[0]
    s2, n2 = np.bincount(wd, dm.values, nw), np.bincount(wd, minlength=nw)
    rng = np.random.default_rng(7)
    a = np.empty((nb, 2))
    for i in range(nb):
        j = rng.integers(0, nw, nw)
        a[i] = s[j].sum() / n[j].sum(), s2[j].sum() / n2[j].sum()
    obs = np.array([x.mean(), dm.mean()])
    sd = a.std(0)
    from scipy.stats import norm
    z = obs / sd
    return {"週區塊_z": [r3(v) for v in z], "p單尾(常態近似)": [float(f"{norm.sf(v):.2e}") for v in z], "p單尾(重抽)": [float(((a[:, i] - obs[i]) >= obs[i]).mean()) for i in range(2)], "95%區間每筆": [r3(100 * v) for v in np.quantile(a[:, 0], [.025, .975])]}


RES = {}
for tag, (nm, th, n, K) in CFG.items():
    p = P[nm]
    base = ok & (p > th)
    S0 = topn(D, p, n, base)
    k = np.where(S0)[0]
    if len(k) < 30:
        continue
    g, d, y = raw[k], di[k], yday[k]
    x = net(g, "c2")
    R = {"原版": stat(D, k, g, d, y, um)}
    # 1 挑股條件有沒有用到未來
    free = U & D["notlu"] & ~D["ev1"] & (p > th) & (di < T - 1)
    kf = np.where(topn(D, p, n, free))[0]
    gone = np.setdiff1d(kf, k)
    rf = np.where(np.isfinite(raw[kf]), raw[kf], -.10)
    R["1_不看未來的挑法"] = {"因|隔夜|≥25%或沒下一筆而被刪的": int(len(gone)), "其中沒下一筆": int((~np.isfinite(raw[gone])).sum()), "其中≤-25%": int((raw[gone] <= -.25).sum()), "其中≥25%": int((raw[gone] >= .25).sum()), "補回（沒下一筆算-10%，異常照實算）": stat(D, kf, rf, di[kf], yday[kf], um)}
    # 2 資料可疑
    R["2_可疑單"] = {}
    for a, v in SUS.items():
        z = v[k]
        R["2_可疑單"][a] = {"占%": r3(100 * z.mean()), "這些的c2": r3(100 * x[z].mean()) if z.any() else None, "拿掉後": stat(D, k[~z], g[~z], d[~z], y[~z]) if (~z).sum() > 30 else None}
    top = np.argsort(-g)[: max(1, len(k) // 20)]
    R["2_最賺5%的單"] = {"筆數": len(top), "隔夜毛%": r3(100 * g[top].mean()), "各可疑占%": {a: r3(100 * v[k][top].mean()) for a, v in SUS.items()}, "前後價格連續（今天收盤=隔天參考價）%": r3(100 * (np.abs(nx(D["ref"])[k][top] / C[k][top] - 1) < 1e-6).mean())}
    # 隔天不在開盤賣
    alt = {"隔天收盤": D["sc1"], "隔天(開高低收)/4": np.where(D["stuck1"], D["so1"], (D["O1"] + D["H1"] + D["L1"] + D["C1"]) / 4), "隔天(開+低)/2": np.where(D["stuck1"], D["so1"], (D["O1"] + D["L1"]) / 2)}
    R["2_換賣點c2(dev,val,全)"] = {a: seg3(k, net(v[k] / AC_[k] - 1, "c2")) for a, v in alt.items()}
    # 4 相似股、簡單規則
    rng = np.random.default_rng(3)
    by = {q: np.where(ok & (di == q))[0] for q in np.unique(d)}

    def alike(vs, near_n=10):
        """同一天、同特徵排名最接近的 near_n 檔（不含當天被挑的），平均。"""
        e = np.full(len(k), np.nan)
        for i, kk in enumerate(k):
            c = by[d[i]]
            c = c[~S0[c]]
            if len(c) < 30:
                continue
            q = np.zeros(len(c))
            for v in vs:
                u = pd.Series(np.r_[v[kk], v[c]]).rank(pct=True, na_option="keep").values
                q += np.nan_to_num((u[1:] - u[0]) ** 2, nan=1.)
            e[i] = raw[c[np.argsort(q, kind="stable")[:near_n]]].mean()
        return e
    r1_, on20, on60 = D["r"] if nm == "B" else P1(D["r"]), D["on20"], D["on60"]
    R["4_相似股"] = {}
    for a, vs in {"20日漲幅+波動": (r20p, v20p), "再加20日和60日平均隔夜": (r20p, v20p, on20, on60), "再加量比和當日漲幅": (r20p, v20p, on20, on60, D["vr"] if nm == "B" else P1(D["vr"]), r1_)}.items():
        e = alike(vs)
        z = np.isfinite(e)
        dd = pd.Series(g[z] - e[z]).groupby(d[z]).mean()
        R["4_相似股"][a] = {"相似股毛%(dev,val,全)": seg3(k[z], e[z]), "相似股c2": seg3(k[z], net(e[z], "c2")), "模型多出%": seg3(k[z], g[z] - e[z]), "多出的日t": nw_t(dd.values)}
    R["4_同樣日子的簡單規則c2(dev,val,全)"] = {}
    ond = np.zeros(T, bool)
    ond[d] = True
    for a, v in {"20日漲幅最高": r20p, "波動最高": v20p, "20日平均隔夜最高": on20, "60日平均隔夜最高": on60, "20日漲幅+波動+隔夜排名和": None}.items():
        if v is None:
            v = sum(pd.Series(np.where(ok, q, np.nan)).groupby(di).rank(pct=True).values for q in (r20p, v20p, on20, on60))
        q = np.where(topn(D, np.where(np.isfinite(v), v, -9.), n, ok & ond[di]))[0]
        R["4_同樣日子的簡單規則c2(dev,val,全)"][a] = seg3(q, net(raw[q], "c2"))
    # 5 集中度
    dm = pd.Series(x).groupby(d).agg(["sum", "size"]).sort_values("sum")
    mon = np.asarray(dt[d].to_period("M").astype(str))
    ms = pd.Series(x).groupby(mon).sum().sort_values()
    ss = pd.Series(x).groupby(D["sid"][k]).sum().sort_values()
    odr = np.argsort(-x)
    n1 = max(1, int(np.ceil(len(k) * .01)))
    mask = lambda z: seg3(k[z], x[z])  # noqa: E731
    z1 = np.ones(len(k), bool)
    z1[odr[:n1]] = False
    R["5_集中度c2(dev,val,全)"] = {"原版": mask(x > -9), "拿掉最賺1%": mask(z1), "拿掉最賺10天": mask(~np.isin(d, dm.index.values[-10:])), "拿掉最賺一個月": mask(mon != ms.index[-1]), "拿掉最賺10檔股票": mask(~np.isin(D["sid"][k], ss.index.values[-10:])),
                               "檔數": int(len(ss)), "最常買的一檔占%": r3(100 * pd.Series(D["sid"][k]).value_counts().iloc[0] / len(k)), "最賺10檔占總賺%": r3(100 * ss.values[-10:].sum() / x.sum()), "賺的月%": r3(100 * (ms > 0).mean())}
    R["5_各年[筆,毛,c2]"] = {int(v): [int((y == v).sum()), r3(100 * g[y == v].mean()), r3(100 * x[y == v].mean())] for v in np.unique(y)}
    qq = np.asarray(dt[d].to_period("Q").astype(str))
    qs = pd.Series(x).groupby(qq).agg(["mean", "size"])
    R["5_各季c2"] = {a: [int(b["size"]), r3(100 * b["mean"])] for a, b in qs.iterrows()}
    tu = (M["tx_close"] > M["tx_ma60"])[d] if nm == "B" else np.r_[False, (M["tx_close"] > M["tx_ma60"])[:-1]][d]
    R["5_大盤拆開[筆,毛,c2]"] = {a: [int(z.sum()), r3(100 * g[z].mean()), r3(100 * x[z].mean())] for a, z in {"60日線上": tu, "60日線下": ~tu, "當晚大盤漲": um[d] > 0, "當晚大盤跌": um[d] <= 0, "當天大盤漲": M["tx_r"][d] > 0, "當天大盤跌": M["tx_r"][d] <= 0}.items()}
    # 6 處置近似
    R["6_疑似處置"] = {}
    for a, v in FLAG.items():
        if a.startswith("觸發"):
            continue
        z = v[k]
        k2 = np.where(topn(D, p, n, base & ~v))[0]
        R["6_疑似處置"][a] = {"占原單%": r3(100 * z.mean()), "這些單[毛,c2]": [r3(100 * g[z].mean()), r3(100 * x[z].mean())] if z.any() else None, "先剔除再挑": stat(D, k2, raw[k2], di[k2], yday[k2], um), "占U%": r3(100 * v[ok & (yday >= 2018)].mean())}
        if a in ("處置寬", "處置嚴"):
            R["6_疑似處置"][a]["剔除後各年[筆,c2]"] = {int(q): [int((yday[k2] == q).sum()), r3(100 * net(raw[k2][yday[k2] == q], "c2").mean())] for q in range(2018, 2025)}
    # 7 成本
    R["7_每邊滑價後淨%(dev,val,全)"] = {f"{s*100:.1f}%": seg3(k, netx(k, g, s, s)) for s in (0, .001, .002, .003)}
    R["7_每邊跳數後淨%"] = {f"{h}跳": seg3(k, netx(k, g, h * tk[k], h * tk1[k])) for h in (.5, 1)}
    R["7_一跳占價格%"] = {"平均": r3(100 * tk[k].mean()), "中位": r3(100 * np.median(tk[k])), "90分位": r3(100 * np.quantile(tk[k], .9)), ">0.1%的占比": r3(100 * (tk[k] > .001 + 1e-9).mean()), ">0.2%的占比": r3(100 * (tk[k] > .002 + 1e-9).mean()), "U平均": r3(100 * tk[ok].mean())}
    R["7_打平的每邊滑價%"] = {q: r3(100 * ((1 + g[z].mean()) * (1 - F6 - .003) / (1 + F6) - 1) / 2) for q, z in (("dev", y <= 2021), ("val", y >= 2022))}
    adv = D["adv20"][k] / 1e8
    R["7_日均成交額億(10/50/90分位)"] = [r3(v) for v in np.quantile(adv, [.1, .5, .9])]
    # 8 多重測試材料
    dd = pd.Series(x).groupby(d).mean().values
    R["8_日序列"] = {"n": len(dd), "平均": r3(100 * dd.mean()), "SR每日": r3(dd.mean() / dd.std()), "偏態": r3(pd.Series(dd).skew()), "峰度": r3(pd.Series(dd).kurt() + 3)}
    R["8_週區塊重抽"] = boot(x, d)
    if nm == "B":
        R["追加_收盤雜訊"] = {}
        for a in ("N0.3%", "N0.5%", "N波動10%"):
            q = np.where(topn(D, P[a], n, ok & (P[a] > th)))[0]
            R["追加_收盤雜訊"][a] = stat(D, q, raw[q], di[q], yday[q])
    # 臨時休市：gapdays 用到隔天有沒有開
    odd = ((M["gapdays"] > 1) & (dt.dayofweek.values < 4))[d]
    R["平日隔天休市的單"] = [int(odd.sum()), r3(100 * x[odd].mean()) if odd.any() else None, seg3(k[~odd], x[~odd])]
    RES[tag] = R
    print(tag, json.dumps(R["原版"]), f"{time.time()-T0:.0f}s", flush=True)
OUT["結果"] = RES
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump(OUT, open(sys.argv[3], "w"), ensure_ascii=False, indent=1, default=lambda v: None if isinstance(v, float) else v.item() if hasattr(v, "item") else str(v))
print("done", f"{time.time()-T0:.0f}s")
