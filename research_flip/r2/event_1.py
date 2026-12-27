"""隔日沖第二輪 event：事件、日曆、大盤狀態（規則見 RULES_event.md）。用法：python event_1.py <db> <repo_root> <out>"""
import math
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from lib import *  # noqa: E402,F403

DB, OUT = sys.argv[1], sys.argv[3]
D, M, X = load(DB)
di, T = D["di"], len(M["date"])
L, REF = Log(D, M, X, "event"), Log(D, M, X, "ref")
U = D["adv20"] >= 1e8
day = lambda c: np.asarray(c)[di]                      # noqa: E731  日條件 → 列
C, INFO, OK, CL = {}, {}, "做得到", "收盤資訊"

# ---- 大盤條件 ----
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
v = pd.read_sql("SELECT date, close FROM us_prices WHERE stock_id='^VIX' AND close>0 AND date<'2025-01-01' AND date IN (SELECT date FROM us_prices WHERE stock_id='^GSPC') ORDER BY date", con)
con.close()
vx, vd = v.close.astype(float), pd.DatetimeIndex(pd.to_datetime(v.date))
k = vd.searchsorted(M["date"], side="left") - 1        # 美國日期 < 台灣日期
assert (vd[k[k >= 0]] < M["date"][k >= 0]).all()
at = lambda x: np.where(k >= 0, x.values[np.maximum(k, 0)], np.nan)  # noqa: E731
M["vix"], M["vix60"] = at(vx), at(vx.rolling(60).mean())
den = np.maximum(np.bincount(di[U], minlength=T), 1)
isld = D["C"] <= D["LD"] + EPS
M["ld_pct"] = np.bincount(di[isld & U], minlength=T) / den
above = lambda n: lag((M["tx_close"] > M[f"tx_ma{n}"]).astype(float)) == 1  # noqa: E731
sox, ixic, tsm = (M[f"us_prev_{s}"] for s in ("^SOX", "^IXIC", "TSM"))
with np.errstate(invalid="ignore"):
    MK = {"MA5": (above(5), OK), "MA20": (above(20), OK), "MA200": (above(200), OK), "IDX-2": (M["tx_r"] <= -.02, CL), "BR30": (M["breadth20"] <= .3, CL),
          "SOX-2": (sox <= -.02, OK), "VIX25": (M["vix"] >= 25, OK), "LU10": (M["n_lu"] <= 10, CL), "IDX-3": (M["tx_r"] <= -.03, CL),
          "IXIC-2": (ixic <= -.02, OK), "TSM-3": (tsm <= -.03, OK)}
    # ---- 股票組 ----
    top150 = topn(D, D["adv60"], 150, U)
    G = {"ALL": (U.copy(), OK), "ONM": (topn(D, D["on20"], 10, top150), OK),
         "BRK": ((D["AC"] > D["hc60"]) & (D["vr"] >= 2) & (D["r"] > 0), CL), "PB": ((D["ret3"] <= -.10) & (D["AC"] > D["ma200"]), CL)}

DT = pd.DatetimeIndex(X["cal"])
RD = {}                                                 # 每組每天的平均毛報酬


def daily(tr):
    _, g, d = tr
    return pd.Series(g).groupby(d).mean()


def nwreg(y, x, lags=5):
    """y = a + b x；回傳 a、b 和 NW t。"""
    Z = np.c_[np.ones(len(y)), x]
    q = np.linalg.pinv(Z.T @ Z)
    b = q @ Z.T @ y
    h = Z * (y - Z @ b)[:, None]
    S = h.T @ h
    for j in range(1, lags + 1):
        w = h[j:].T @ h[:-j]
        S += (1 - j / (lags + 1)) * (w + w.T)
    V = q @ S @ q
    return b, b / np.sqrt(np.maximum(np.diag(V), 1e-30))


def extra(log, name, info, group=None, cond=None):
    if name not in log.TR or len(log.TR[name][0]) == 0:
        log.R[name]["info"] = info
        return
    k_, g, d = log.TR[name]
    o = log.R[name]
    o["info"] = info
    u = np.unique(d)
    pool = {"days": len(u), "episodes": int(1 + (np.diff(u) > 5).sum())}
    for c in ("c1", "c2", "c3", "cf"):
        m = pd.Series(net(g, c)).groupby(d).mean().values
        pool[c] = {"trade_mean": _pp(net(g, c).mean()), "day_mean": _pp(m.mean()), "t": nw_t(m)}
        if c == "c2":
            s = np.sort(m)
            pool["c2_day_drop_best5"] = _pp(s[:-5].mean()) if len(s) > 10 else None
            pool["c2_day_median"] = _pp(np.median(m))
    dm = pd.Series(g).groupby(d).mean()
    pool["gross_day"] = _pp(dm.mean())
    if "ALL" in RD:
        z = RD["ALL"].reindex(dm.index)
        pool["ALL_same_day_gross"] = _pp(z.mean())
        pool["excess_vs_ALL"] = _pp((dm - z).mean())
        pool["excess_t"] = nw_t((dm - z).dropna().values)
    o["pool"] = pool
    y = DT.year.values[u]
    o["days_by_year"] = {int(a): int((y == a).sum()) for a in np.unique(y)}
    if group:                                           # 條件日 vs 非條件日（同一組股票）
        b = RD[group]
        on = np.asarray(cond)[b.index.values]
        cmp_ = {}
        for q, (a, z) in list(SEG.items())[:2] + [("pool", ("2016-01-01", "2025-01-01"))]:
            s = np.asarray((DT[b.index] >= a) & (DT[b.index] < z))
            if on[s].sum() >= 5 and (~on[s]).sum() >= 5:
                bb, tt = nwreg(b.values[s], on[s].astype(float))
                cmp_[q] = {"off_days": int((~on[s]).sum()), "off_gross_day": _pp(bb[0]), "off_c2_day": _pp(bb[0] - .00671), "diff": _pp(bb[1]), "diff_t": round(float(tt[1]), 2)}
        o["vs_off"] = cmp_


_pp = lambda x: None if x is None or not np.isfinite(x) else round(100 * float(x), 3)  # noqa: E731

print("== 對照（第一輪重算，不算新設定）")
for g, (s, inf) in G.items():
    REF.ev("對照_" + g, s, keep=True)
    RD[g] = daily(REF.TR["對照_" + g])
for g in G:
    extra(REF, "對照_" + g, G[g][1])


def go(name, sel, info, group=None, cond=None, **kw):
    L.ev(name, sel, keep=True, **kw)
    extra(L, name, info, group, cond)


print("== 1 除權息")
y_ = D["yld1"]
TAX = {}
# 事件只限股利：yld1>0 且只有股利造成的參考價變動（同日又減資／分割的，還原比值會不同，極少，用 yld1<=0.5 擋掉）
dv = D["ev1"] & (y_ > 0) & (y_ < .5)
for th in (.02, .04, .06):
    for nm, x in (("開盤賣", D["so1"]), ("收盤賣", D["sc1"])):
        rr = x / D["AC"] - 1                            # 相對參考價的報酬
        cash = lambda tax, y=y_, rr=rr: (1 - y) * (1 + rr) + y * (1 - tax) - 1  # noqa: E731
        name = f"1 除權息 殖利率≥{th:.0%} {nm}"
        go(name, dv & (y_ >= th), OK, no_event=False, exit_=D["AC"] * (1 + cash(0.0)))
        if name not in L.TR or not len(L.TR[name][0]):
            continue
        kk, _, d = L.TR[name]
        o = {"mean_yield": _pp(y_[kk].mean())}
        o["adj_gross_不用現金流"] = _pp(rr[kk].mean())
        o["share_months_7_9"] = round(float(np.isin(DT.month.values[d], (7, 8, 9)).mean()), 3)
        for tax in (0, .05, .12):
            for pos in (0, 1e5, 3e5, 1e6):
                nhi = np.where(pos * y_ >= 20000, .0211, 0.0)
                r_ = cash(tax + nhi)[kk]
                row = {"nhi_hit_pct": round(100 * float((nhi[kk] > 0).mean()), 1)}
                for q, (a, b) in list(SEG.items())[:2]:
                    m = np.asarray((DT[d] >= a) & (DT[d] < b))
                    if m.any():
                        row[q] = {"gross": _pp(r_[m].mean()), "c1": _pp(net(r_[m], "c1").mean()), "c2": _pp(net(r_[m], "c2").mean())}
                dm = pd.Series(net(r_, "c2")).groupby(d).mean().values
                row["pool_c2_day"], row["pool_t"] = _pp(dm.mean()), nw_t(dm)
                o[f"稅{tax:.0%}_部位{int(pos/1e4)}萬"] = row
        TAX[name] = o

print("== 2 連假")
gap = M["gapdays"]
with np.errstate(invalid="ignore"):
    H = {"連假≥4天": gap >= 4, "週末＝3天": gap == 3, "平日≤2天": gap <= 2}
for h, c in H.items():
    for g in ("ALL", "ONM"):
        go(f"2 {h} {g} 開盤賣", G[g][0] & day(c), OK, g, c)
go("2 連假≥4天 ALL 收盤賣", U & day(H["連假≥4天"]), OK, exit_=D["sc1"])

print("== 3 大盤狀態")
PLAN = [(c, g) for c in ("MA5", "MA20", "MA200", "IDX-2", "BR30", "SOX-2", "VIX25") for g in G]
PLAN += [("LU10", "ALL"), ("LU10", "BRK"), ("IDX-3", "ALL"), ("IDX-3", "PB"), ("IXIC-2", "ONM"), ("TSM-3", "ONM")]
for c, g in PLAN:
    go(f"3 {c} {g}", G[g][0] & day(MK[c][0]), OK if MK[c][1] == OK and G[g][1] == OK else CL, g, MK[c][0])

print("== 4 恐慌")
key = D["sid"].astype(np.int64) * 100000 + D["age"].astype(np.int64)
ldkeys = np.sort(key[isld])
was = lambda n: np.isin(key - n, ldkeys)               # noqa: E731  前 n 個成交日收盤跌停
drop7 = (D["r"] <= -.07) & ~isld
with np.errstate(invalid="ignore"):
    cap1 = drop7 & day(M["tx_r"] < 0)
panic = M["ld_pct"] >= .05
go("4 CAP1 跌7%沒跌停＋指數跌", cap1, CL)
go("4 CAP2 CAP1＋前晚那斯達克≤−2%", cap1 & day(MK["IXIC-2"][0]), CL)
go("4 CAP3 連兩天以上跌停後打開", was(1) & was(2) & ~isld, CL)
go("4 CAP4 全市場≥5%跌停 買ALL", U & day(panic), CL, "ALL", panic)
go("4 CAP5 全市場≥5%跌停 買跌7%沒跌停", drop7 & day(panic), CL)

print("== 5 只在最好的時候")
with np.errstate(invalid="ignore"):
    t1 = above(200) & (M["tx_r"] <= -.007)
    t2 = (sox <= -.01) & (M["u_r"] - M["u_on"] > 0)
    t3 = (M["vix"] > M["vix60"]) & (M["tx_r"] <= -.007)
    a10 = (D["O"] <= D["ref"] * .98) & (D["C"] > D["ref"])
go("5 T1 200日線上＋今天≤−0.7% ONM", G["ONM"][0] & day(t1), CL, "ONM", t1)
go("5 T2 費半≤−1%＋盤中轉強 開低走高", a10 & day(t2), CL)
go("5 T3 VIX>60日均＋今天≤−0.7% ONM", G["ONM"][0] & day(t3), CL, "ONM", t3)

print("== 6 參考：買進之後那一晚的美股")
US6 = {}
names6 = [("對照_" + g, REF) for g in G] + [(n, L) for n in L.R if n.startswith("5 ")]
for n, lg in names6:
    if n not in lg.TR or not len(lg.TR[n][0]):
        continue
    dm = daily(lg.TR[n])
    o = {}
    for q, (a, b) in list(SEG.items())[:2] + [("pool", ("2016-01-01", "2025-01-01"))]:
        s = dm[np.asarray((DT[dm.index] >= a) & (DT[dm.index] < b))]
        r = {}
        for u in ("^SOX", "^GSPC", "^IXIC"):
            x = M[f"us_next_{u}"][s.index.values]
            f = np.isfinite(x)
            if f.sum() < 30:
                continue
            yy, xx = s.values[f], x[f]
            up, dn = xx > 0, xx < 0
            bb, tt = nwreg(yy, xx)
            r[u] = {"up_days": int(up.sum()), "dn_days": int(dn.sum()), "gross_up": _pp(yy[up].mean()), "gross_dn": _pp(yy[dn].mean()), "c2_up": _pp(yy[up].mean() - .00671),
                    "beta": round(float(bb[1]), 3), "beta_t": round(float(tt[1]), 1), "alpha_gross": _pp(bb[0]), "alpha_t": round(float(tt[0]), 2),
                    "corr": round(float(np.corrcoef(yy, xx)[0, 1]), 3), "us_mean": _pp(xx.mean())}
        o[q] = r
    US6[n] = o

# ---- 過關判斷（SPEC2 第 3 節 1～4，Holm 先用自己的設定數）----
NT = len(L.R)
pv = {}
for n, o in L.R.items():
    t = (o.get("pool") or {}).get("c2", {}).get("t")
    pv[n] = 1.0 if t is None else .5 * math.erfc(t / math.sqrt(2))
rank, run = sorted(pv, key=pv.get), 0.0
for i, n in enumerate(rank):
    run = max(run, min(1.0, pv[n] * (NT - i)))
    o = L.R[n]
    dv_, va = o.get("dev"), o.get("val")
    dy_ = o.get("days_by_year", {})
    by = o.get("by_year", {})
    ok1 = bool(dv_ and va and min(dv_["c2"]["mean"], dv_["c2"]["day_mean"], va["c2"]["mean"], va["c2"]["day_mean"]) > 0)
    ok2 = bool((o.get("pool") or {}).get("c2", {}).get("t") and o["pool"]["c2"]["t"] >= 3 and run <= .05)
    ok3 = bool(va and va["c3"]["mean"] > 0)
    ok4 = bool(len(dy_) == 9 and min(dy_.values()) >= 20 and min(v_[0] for v_ in by.values()) >= 20)
    cf = bool(dv_ and va and min(dv_["cf"]["mean"], dv_["cf"]["day_mean"], va["cf"]["mean"], va["cf"]["day_mean"]) > 0 and (o["pool"]["cf"]["t"] or 0) >= 3)
    o["pass"] = {"1_兩段c2>0": ok1, "2_t≥3且Holm": ok2, "3_val_c3>0": ok3, "4_每年夠多": ok4, "cf_1和2": cf, "p_holm": round(run, 4)}

MKD = {c: {int(y): int(np.nan_to_num(np.asarray(m, float))[DT.year.values == y].sum()) for y in range(2016, 2025)}
       for c, m in {**{a: b[0] for a, b in MK.items()}, **H, "panic": panic, "T1": t1, "T2": t2, "T3": t3}.items()}
L.save(OUT, ref=REF.R, tax=TAX, us_next=US6, cond_days=MKD)
