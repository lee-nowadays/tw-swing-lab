"""select 追加：檢查 A-S、B-S 的高預測桶是不是假的。先執行 select_1.py 的前半（資料、特徵、訓練），只留需要的模型。"""
import sys
src = open(sys.argv[2] + "/research_flip/r2/select_1.py").read()
src = src[:src.index("SG = {")]


def rep(a, b):
    global src
    assert src.count(a) == 1, a
    src = src.replace(a, b)


rep("        pR[te] = HistGradientBoostingRegressor(**HP).fit(Z[tr], yr_).predict(Z[te])\n", "")
rep("pX[te] = HistGradientBoostingRegressor(**HP).fit(Z[tr], ye).predict(Z[te])", """mx = HistGradientBoostingRegressor(**HP).fit(Z[tr], ye)
        pX[te] = mx.predict(Z[te])
        if nm == "B":
            pN[te] = mx.predict(Zn[te])""")
rep("        a, c = zs(Z[tr], Z[te])\n        pL[te] = Ridge(alpha=1000.).fit(a, yr_).predict(c)\n", "")
rep("    pm = np.full(T, np.nan)\n", """    pm = np.full(T, np.nan)
    if nm == "B":
        Zn, pN = mat({**f, **noisy()}, m), np.full(N, np.nan)
""")
rep("for nm, f, m in ((\"A\"", '''
def noisy(sd=.003):
    """今天收盤換成加雜訊的價格，重算會變的特徵（均線、MACD 用一階近似）。"""
    e = np.random.default_rng(0).normal(0, sd, N)
    C = np.clip(D["C"] * (1 + e), D["L"], D["H"])
    e = C / D["C"] - 1
    A, V, O_, H_, L_, ref = AC * (1 + e), .95, D["O"], D["H"], D["L"], D["ref"]
    rg = H_ - L_
    b = {"r": C / ref - 1, "dy": C / O_ - 1, "pos": np.where(rg > EPS, (C - L_) / np.where(rg > EPS, rg, 1), 1.), "vr": D["vr"] * V, "vr60": D["vr60"] * V, "vmax": bar["vmax"] * V,
         "body": (C - O_) / ref, "upsh": (H_ - np.maximum(C, O_)) / ref}
    for k in (3, 5, 10, 20, 60):
        b[f"ret{k}"] = (1 + D[f"ret{k}"]) * (1 + e) - 1
    for k in (5, 20, 60):
        b[f"dy{k}"] = D[f"dy{k}"] + (b["dy"] - D["dy"]) / k
    for k in (5, 10, 20, 60, 200):
        b[f"c_ma{k}"] = A / (D[f"ma{k}"] + AC * e / k) - 1
    m20 = D["ma20"] + AC * e / 20
    up = m20 + D["bbu"] - D["ma20"]
    b["c_bbu"], b["bbw"] = A / up - 1, up / m20 - 1
    osc = D["osc"] + AC * e * (2 / 13 - 2 / 27) * .8
    b["osc"], b["dosc"] = osc / A, (osc - D["posc"]) / A
    for k in (20, 60, 120, 240):
        b[f"c_hc{k}"] = A / D[f"hc{k}"] - 1
    b["r_x"], b["r_ind"] = b["r"] - M["u_r"][di], b["r"] - D["ind_r"]
    print("雜訊後價格差標準差%", round(100 * float(e[U].std()), 3), flush=True)
    return b


for nm, f, m in (("A"''')
rep('PR[nm + "-X"] = pR, pX + pm[di], pL, pm, pX', 'PR[nm + "-X"] = pR, pX + pm[di], pL, pm, pX\n    if nm == "B":\n        PR["N-S"] = pN + pm[di]')
exec(compile(src, "select_1_front", "exec"))

r2 = lambda v: None if not np.isfinite(v) else round(float(v), 3)  # noqa: E731
OUT, G_ = {}, {}
JOBS = [("A-S", .010, 5), ("A-S", .007, 5), ("B-S", .007, 1), ("B-S", .010, 5), ("N-S", .007, 1), ("N-S", .010, 5)]
TH = {}
for nm, th, n in JOBS:
    name = ("B-S 收盤加雜訊" if nm == "N-S" else nm) + f" >{100*th:.1f}% 最多{n}"
    L.ev(name, topn(D, PR[nm], n, ok & (PR[nm] > th)), keep=True, note=None if nm == "N-S" else "select_1 已算過，重跑對照，不重複計數")
    if name not in L.TR or len(L.TR[name][0]) < 30:
        continue
    TH[name] = PR[nm]
    k, g, d = L.TR[name]
    x, ex, y = net(g, "c2"), g - um[d], YR[d]
    seg = np.where(y <= 2021, "dev", "val")

    def cut(lab):
        o_ = {}
        for v in sorted(set(lab)):
            for q in ("dev", "val"):
                m = (lab == v) & (seg == q)
                if m.any():
                    o_[f"{v} {q}"] = [int(m.sum()), r2(100 * g[m].mean()), r2(100 * x[m].mean()), r2(100 * ex[m].mean())]
        return o_
    pick = lambda v, b, l: np.array(l)[np.searchsorted(b, v[k], side="right")]  # noqa: E731
    dm = pd.Series(x).groupby(d).mean()
    mon = pd.PeriodIndex(dt[d], freq="M").astype(str)
    ms = pd.Series(x).groupby(np.asarray(mon)).agg(["sum", "size"]).sort_values("sum")
    o_ = {"cols": ["筆數", "毛%", "c2%", "超過U%"],
          "成交額": cut(pick(D["adv20"], [3e8, 1e9], ["1-3億", "3-10億", "10億以上"])), "股價": cut(pick(D["C"], [20, 50, 100], ["a<20", "b20-50", "c50-100", "d100以上"])),
          "昨天漲停": cut(pick(D["plu"], [.5], ["否", "是"])), "今天漲幅": cut(pick(D["r"], [-.03, 0, .03, .07], ["a<-3", "b-3~0", "c0~3", "d3~7", "e>7"])),
          "20日波動": cut(pick(D["vol20"], [.02, .035], ["a<2%", "b2-3.5%", "c>3.5%"])), "今天開盤": cut(pick(D["on"], [-.01, .01, .03], ["a<-1", "b-1~1", "c1~3", "d>3"])),
          "截在±5%_c2": {q: r2(100 * net(np.clip(g[seg == q], -.05, .05), "c2").mean()) for q in ("dev", "val")},
          "開盤再差0.2%_c2日平均": {q: r2(100 * pd.Series(net((1 + g[seg == q]) * .998 - 1, "c2")).groupby(d[seg == q]).mean().mean()) for q in ("dev", "val")},
          "毛日平均": {q: r2(100 * pd.Series(g[seg == q]).groupby(d[seg == q]).mean().mean()) for q in ("dev", "val")},
          "月數": int(len(ms)), "賺的月%": r2(100 * (ms["sum"] > 0).mean()), "拿掉最賺3個月_c2": r2(100 * ms["sum"].values[:-3].sum() / max(1, ms["size"].values[:-3].sum())),
          "日平均": {"n": len(dm), "c2": r2(100 * dm.mean()), "t5": nw_t(dm.values), "t20": nw_t(dm.values, 20)},
          "長相（交易中位 對 U中位）": {}}
    for a, v in {"on": D["on"], "r": D["r"], "pr": D["pr"], "ret5前": P1(D["ret5"]), "ret20前": P1(D["ret20"]), "ret60前": P1(D["ret60"]), "vol20": D["vol20"], "on20": D["on20"], "on60": D["on60"], "nlu20": D["nlu20"],
                 "vr": D["vr"], "adv億": D["adv20"] / 1e8, "股價": D["C"], "pfv": D["pfv"], "ptv": D["ptv"], "pos": D["pos"]}.items():
        z = ok & (YR[di] >= 2018)
        o_["長相（交易中位 對 U中位）"][a] = [round(float(np.nanmedian(v[k])), 4), round(float(np.nanmedian(v[z])), 4)]
    OUT[name] = o_
acc = {}
for nm, slots in (("A-S >1.0% 最多5", 5), ("B-S >0.7% 最多1", 1), ("B-S 收盤加雜訊 >0.7% 最多1", 1)):
    if nm in TH:
        acc[nm] = {f"{cp//10000}萬 {lot} 低消{mf}": account(D, dt, L.TR[nm], cp, slots, lot, fee=F6, minfee=mf, rank=TH[nm]) for cp in (100000, 300000, 1000000) for lot in ("board", "odd") for mf in (20, 1)}
same = ok & np.isfinite(PR["N-S"])
L.save(sys.argv[3], checks=OUT, account=acc, noise_corr=r2(np.corrcoef(PR["N-S"][same], PR["B-S"][same])[0, 1]), new_trials=2)
