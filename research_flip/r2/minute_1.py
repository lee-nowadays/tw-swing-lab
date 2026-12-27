"""分鐘資料題 1～5（規則見 RULES_minute.md）。策略報酬只用 2024 年；lib 沒開 LOCKBOX，2025 以後的日 K 讀不到，分 K 也在這裡切掉。"""
import json
import os
import sys

sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from lib import *  # noqa: E402,F403
from lib import _p  # noqa: E402
from minute_lib import HS, add_trailing, bars60, find, tcl  # noqa: E402

db, root, out = sys.argv[1:4]
D, M, X = load(db)
assert X["locked"]
Y = add_trailing(bars60(db, 20231215, 20250101))
print("qc", Y["qc"], flush=True)
nmi = X["names"].astype(np.int64)[D["sid"]]
ymd = lambda dt: (lambda q: q.year * 10000 + q.month * 100 + q.day)(pd.DatetimeIndex(dt))  # noqa: E731
keep = D["date"] >= np.datetime64("2024-01-01")
D = {k: v[keep] for k, v in D.items()}
nmi = nmi[keep]
i0 = find(Y, nmi * 100000000 + ymd(D["date"]).values.astype(np.int64))
nd = np.where(np.isfinite(D["nd"]), D["nd"], 0).astype("int64").astype("datetime64[D]")
i1 = find(Y, nmi * 100000000 + ymd(nd).values.astype(np.int64))
at = lambda a, i: np.where((i >= 0)[:, None] if Y[a].ndim == 2 else i >= 0, Y[a][i].astype(float), np.nan)  # noqa: E731
BO, BH, BL, BC, CV, CVm = (at(a, i0) for a in ("BO", "BH", "BL", "BC", "CV", "CVm"))
BV = np.diff(CV, axis=1)
okd = (i0 >= 0) & (at("ok", i0) == 1)
F, ref, LU, LD, C, AC, O = (D[k] for k in ("F", "ref", "LU", "LD", "C", "AC", "O"))
n = len(C)
P = {9: O, **{h: BO[:, h - 9] for h in HS[1:]}, "24": BC[:, 4], "C": C}      # 買點價（原始價）
hi = {h: np.fmax.reduce([BH[:, j] for j in range(h - 9)] + [P[h]]) for h in HS}  # h 點以前的最高（含當下價）
lo = {h: np.fmin.reduce([BL[:, j] for j in range(h - 9)] + [P[h]]) for h in HS}
hi["24"], lo["24"] = np.fmax.reduce(BH, axis=1), np.fmin.reduce(BL, axis=1)
rv = {h: CV[:, h - 9] / np.where(CVm[:, h - 9] > 0, CVm[:, h - 9], np.nan) for h in HS[1:]}
U = (D["adv20"] >= 1e8) & ~D["ev1"]
BASE = U & okd
di = D["di"]
cov = {"U_stock_days_2024": int(U.sum()), "with_ok_bars": int(BASE.sum()), "pct": round(100 * BASE.sum() / U.sum(), 2),
       "gross_all_daily": _p(np.nanmean((D["so1"] / AC - 1)[U & D["notlu"]])), "gross_all_with_bars": _p(np.nanmean((D["so1"] / AC - 1)[BASE & D["notlu"]])), "days": int(len(np.unique(di[BASE])))}
print("coverage", cov, flush=True)
# 隔天各時點的賣價（還原價）；跌停賣不掉往下一個時點延
okn = (i1 >= 0) & (at("ok", i1) == 1)
NO = at("BO", i1)
LDn = D["LD1"] / F
EX = {"O": D["so1"], "C": D["sc1"]}
nxt = D["sc1"]
for h in (13, 12, 11, 10):
    p = NO[:, h - 9]
    nxt = np.where(np.isfinite(p) & (p > LDn + EPS), p * F, nxt)
    EX[h] = np.where(okn, nxt, np.nan)
R = {}
half = D["date"] >= np.datetime64("2024-07-01")
bench = {}


def stats(g, d, b=None, h2=None):
    o = {"n": int(len(g)), "days": int(len(np.unique(d)))}
    if len(g) == 0:
        return o
    dm = pd.Series(g).groupby(d).mean()
    x = net(g, "c2")
    w = x > 0
    o.update(gross=_p(g.mean()), t_cluster=tcl(g, d), day_gross=_p(dm.mean()), t_day_nw=nw_t(dm.values), gross_win=round(100 * float((g > 0).mean()), 1),
             **{c: _p(net(g, c).mean()) for c in ("c1", "c2", "c3", "cf")}, c2_win=round(100 * float(w.mean()), 1), c2_day=_p(pd.Series(x).groupby(d).mean().mean()),
             c2_t_day=nw_t(pd.Series(x).groupby(d).mean().values), c2_t_cluster=tcl(x, d), avg_win=_p(x[w].mean()) if w.any() else None, avg_loss=_p(x[~w].mean()) if (~w).any() else None, worst1=_p(np.quantile(x, .01)))
    if b is not None:
        o["excess"], o["excess_t"] = _p((g - b).mean()), tcl(g - b, d)
    if h2 is not None:
        o["H1"], o["H2"] = _p(g[~h2].mean()) if (~h2).any() else None, _p(g[h2].mean()) if h2.any() else None
    return o


def pick(sel, en, ex, at_lu=False):
    e, x = P[en] if not isinstance(en, np.ndarray) else en, EX[ex]
    s = sel & BASE & np.isfinite(e) & np.isfinite(x) & (e > 0)
    if not at_lu:
        s = s & (e < LU - EPS)
    k = np.where(s)[0]
    g = x[k] / (e[k] * F[k]) - 1
    m = np.abs(g) <= .25
    return k[m], g[m]


def bm(en, ex):
    if (en, ex) not in bench:
        k, g = pick(np.ones(n, bool), en, ex)
        a = np.bincount(di[k], weights=g, minlength=di.max() + 1) / np.maximum(np.bincount(di[k], minlength=di.max() + 1), 1)
        bench[(en, ex)] = a
    return bench[(en, ex)]


def ev(name, sel, en, ex="O"):
    k, g = pick(sel, en, ex)
    R[name] = o = stats(g, di[k], bm(en, ex)[di[k]] if len(k) else None, half[k])
    print(f"{name[:44]:<44} n{o['n']} d{o['days']} 毛{o.get('gross')} t{o.get('t_cluster')} 超額{o.get('excess')} t{o.get('excess_t')} c2 {o.get('c2')} cf {o.get('cf')} 勝{o.get('c2_win')} H1 {o.get('H1')} H2 {o.get('H2')}", flush=True)
    return k, g


# ---------- 題 1
print("== 題1", flush=True)
top = topn(D, D["on20"], 10, BASE)                      # on20 含今天開盤，不含今天收盤
p24, h24, l24 = P["24"], hi["24"], lo["24"]
r24 = p24 / ref - 1
pos24 = np.where(h24 - l24 > EPS, (p24 - l24) / np.where(h24 - l24 > EPS, h24 - l24, 1), 1.0)
vr24 = at("estTV", i0) / D["adv20"]
c3 = AC / (1 + D["ret3"])                                # 三天前收盤（還原）
ma199 = (D["ma200"] * 200 - AC) / 199
dly = {"S1": (D["r"] >= .05) & (D["pos"] >= .8) & (D["vr"] >= 2), "S2": (AC > D["hc60"]) & (D["vr"] >= 2) & (D["r"] > 0),
       "S3": (D["H"] >= LU - EPS) & D["notlu"], "S4": (D["ret3"] <= -.10) & (AC > D["ma200"]), "S5": top}
hon = {"S1": (r24 >= .05) & (pos24 >= .8) & (vr24 >= 2), "S2": (p24 * F > D["hc60"]) & (vr24 >= 2) & (r24 > 0),
       "S3": (h24 >= LU - EPS) & (p24 < LU - EPS), "S4": (p24 * F / c3 - 1 <= -.10) & (p24 * F > ma199), "S5": top}
nmz = {"S1": "強勢收高", "S2": "突破60日", "S3": "漲停打開", "S4": "三日跌10%拉回", "S5": "隔夜慣性前10"}
diag1 = {}
for s in dly:
    kd, gd = ev(f"1 {s}{nmz[s]}｜日K訊號 買收盤", dly[s], "C")
    if s != "S5":
        kh, gh = ev(f"1 {s}{nmz[s]}｜13:24訊號 買收盤", hon[s], "C")
    else:
        kh, gh = kd, gd
    ev(f"1 {s}{nmz[s]}｜13:24訊號 買13:24", hon[s], "24")
    a, b = np.isin(kd, kh), np.isin(kh, kd)
    f = lambda k, g: {"n": int(len(k)), "gross": _p(g.mean()) if len(k) else None, "t": tcl(g, di[k]) if len(k) else None}  # noqa: E731
    k = np.where(hon[s] & BASE & (p24 < LU - EPS))[0]
    mv = C[k] / p24[k] - 1
    kk = np.where(hon[s] & BASE & (p24 < LU - EPS) & ~D["notlu"])[0]
    diag1[s] = {"both": f(kd[a], gd[a]), "daily_only": f(kd[~a], gd[~a]), "honest_only": f(kh[~b], gh[~b]), "auction_move_after_signal": {"mean": _p(mv.mean()) if len(k) else None, "t": tcl(mv, di[k]) if len(k) else None, "abs": _p(np.abs(mv).mean()) if len(k) else None},
                "honest_signal_n": int(len(k)), "ended_locked_at_close(買不到)": int(len(kk)), "their_gross_from_1324": _p((D["so1"][kk] / (p24[kk] * F[kk]) - 1).mean()) if len(kk) else None}
ev("1 S1｜價用13:24、量用真的全日 買收盤", (r24 >= .05) & (pos24 >= .8) & (D["vr"] >= 2), "C")
ev("1 S2｜價用13:24、量用真的全日 買收盤", (p24 * F > D["hc60"]) & (D["vr"] >= 2) & (r24 > 0), "C")
m = BASE & np.isfinite(vr24)
a, b = D["vr"][m], vr24[m]
diag1["vol_estimate"] = {"have_pct": round(100 * float(m.sum() / BASE.sum()), 1), "median_est/true": round(float(np.median(b / a)), 3), "p10_p90": [round(float(q), 3) for q in np.quantile(b / a, [.1, .9])],
                         "true_vr>=2_caught_pct": round(100 * float((b[a >= 2] >= 2).mean()), 1), "est_vr>=2_true_pct": round(100 * float((a[b >= 2] >= 2).mean()), 1)}
print(json.dumps(diag1, ensure_ascii=False), flush=True)

# ---------- 題 2
print("== 題2", flush=True)
T = [9, 10, 11, 12, 13, "24", "C"]
lab = {9: "09:00", 10: "10:00", 11: "11:00", 12: "12:00", 13: "13:00", "24": "13:24", "C": "收盤"}
al = np.ones(n, bool)
for h in T:
    ev(f"2 全部股票 買{lab[h]}", al, h)
for h in T[:5]:
    ev(f"2 隔夜慣性前10 買{lab[h]}", top, h)


def grp(h):
    p, rg = P[h], hi[h] - lo[h]
    q = np.where(rg > EPS, (p - lo[h]) / np.where(rg > EPS, rg, 1), 1.0)
    vol = al if h == 10 else rv[h] >= 2                  # 10:00 以前的量 Yahoo 沒有，10 點那組不看量
    return {"當時強勢": (p / ref - 1 >= .05) & (q >= .8) & vol, "當時突破": (p * F > D["hc60"]) & (p > ref) & vol, "當時拉回": (p * F / c3 - 1 <= -.10) & (p * F > ma199)}


for h in (10, 12, 13):
    for a, s in grp(h).items():
        ev(f"2 {a} 買{lab[h]}", s, h)
drift = {}
for h in (9, 10, 11, 12, 13):
    gs = {"全部股票": al, "隔夜慣性前10": top, **(grp(h) if h > 9 else {})}
    for a, s in gs.items():
        k = np.where(s & BASE & (P[h] < LU - EPS) & np.isfinite(P[h]) & np.isfinite(D["so1"]))[0]
        path = [q for q in T if T.index(q) >= T.index(h)]
        o = {"n": int(len(k)), "lock_at_close_pct": round(100 * float((~D["notlu"][k]).mean()), 1) if len(k) else None}
        for u, v in zip(path[:-1], path[1:]):
            x = P[v][k] / P[u][k] - 1
            o[f"{lab[u]}→{lab[v]}"] = [_p(np.nanmean(x)), tcl(np.nan_to_num(x), di[k])] if len(k) else None
        x = D["so1"][k] / AC[k] - 1
        o["收盤→隔天開盤(含鎖漲停的)"] = [_p(x.mean()), tcl(x, di[k])] if len(k) else None
        drift[f"{lab[h]} {a}"] = o
        print("drift", lab[h], a, o, flush=True)

# ---------- 題 3
print("== 題3", flush=True)
s12 = hon["S1"] | hon["S2"]
for a, s in (("全部股票", al), ("誠實S1或S2", s12)):
    for x in (10, 11, 12, 13, "C"):
        ev(f"3 {a} 買收盤 隔天{lab[x]}賣", s, "C", x)
gapd = {}
O1 = D["O1"]
gap = O1 / AC - 1
bk = [("<=-3%", -9, -.03), ("-3~-1%", -.03, -.01), ("-1~0%", -.01, 0), ("平盤", 0, 0), ("0~1%", 0, .01), ("1~3%", .01, .03), ("3~5%", .03, .05), (">5%", .05, 9), ("開低", -9, 0), ("開高", 0, 9)]
for a, s in (("全部股票", al), ("誠實S1或S2", s12), ("隔夜慣性前10", top)):
    for nme, x, y in bk:
        c = (np.abs(gap) < 1e-9) if nme == "平盤" else (gap > x + 1e-9) & (gap < y - 1e-9) if y == 0 or x == 0 else (gap > x) & (gap <= y)
        k = np.where(s & c & BASE & D["notlu"] & okn & (O1 > D["LD1"] + EPS) & np.isfinite(D["C1"]))[0]
        if len(k) < 20:
            continue
        o = {"n": int(len(k)), "gap": _p(gap[k].mean())}
        for h in (10, 11, 12, 13):
            q = NO[k, h - 9] * F[k] / O1[k] - 1
            o[f"開盤→{lab[h]}"] = [_p(np.nanmean(q)), tcl(np.nan_to_num(q), di[k])]
        q = D["C1"][k] / O1[k] - 1
        o["開盤→收盤"] = [_p(q.mean()), tcl(q, di[k])]
        gapd[f"{a} {nme}"] = o
        print("gap", a, nme, o, flush=True)

# ---------- 題 4
print("== 題4", flush=True)
lu = {}
lockd = ~D["notlu"]
ret_lu = D["so1"] / (LU * F) - 1
okr = BASE & np.isfinite(ret_lu)
tb = BH >= (LU - EPS)[:, None]
first = np.where(O >= LU - EPS, -1, np.where(tb.any(1), tb.argmax(1), np.where(lockd, 9, 99)))
one = (D["L"] >= LU - EPS)
for v, nme in [(-1, "開盤就漲停")] + [(j, f"{HS[j]}點那小時" + ("(13:00~13:24)" if j == 4 else "")) for j in range(5)] + [(9, "收盤競價才到")]:
    k = np.where(okr & (first == v))[0]
    if len(k) == 0:
        continue
    L_, O_ = k[lockd[k]], k[~lockd[k]]
    nev = k[one[k]] if v == -1 else k[:0]
    lu["first " + nme] = {"n": int(len(k)), "lock_pct": round(100 * float(lockd[k].mean()), 1), "all_at_LU": [_p(ret_lu[k].mean()), tcl(ret_lu[k], di[k])], "locked": [int(len(L_)), _p(ret_lu[L_].mean()) if len(L_) else None],
                          "opened": [int(len(O_)), _p(ret_lu[O_].mean()) if len(O_) else None], "one_price_pct": round(100 * len(nev) / len(k), 1)}
    print("LU first", nme, lu["first " + nme], flush=True)
for h in (10, 11, 12, 13):
    j = h - 9
    later = np.fmax.reduce(BH[:, j:], axis=1) >= LU - EPS
    for nme, a, b in (("漲5~7%", .05, .07), ("漲7~9%", .07, .09), ("漲≥9%未到漲停", .09, 9)):
        k = np.where(okr & (P[h] / ref - 1 >= a) & (P[h] / ref - 1 < b) & (P[h] < LU - EPS))[0]
        if len(k) < 20:
            continue
        g = D["so1"][k] / (P[h][k] * F[k]) - 1
        q = lockd[k]
        lu[f"{lab[h]} {nme}"] = {"n": int(len(k)), "touched_before_pct": round(100 * float((hi[h][k] >= LU[k] - EPS).mean()), 1), "touch_later_pct": round(100 * float((later[k] | q).mean()), 1), "lock_pct": round(100 * float(q.mean()), 1),
                                "buy_now_to_next_open": [_p(g.mean()), tcl(g, di[k])], "if_locked": _p(g[q].mean()) if q.any() else None, "if_not": _p(g[~q].mean()) if (~q).any() else None}
        print("LU ≥", lab[h], nme, lu[f"{lab[h]} {nme}"], flush=True)
for h in HS:
    j = h - 9
    k = np.where(okr & (P[h] >= LU - EPS))[0]
    cert = (np.fmin.reduce(BL[k][:, j:], axis=1) < LU[k] - EPS) | ~lockd[k] | (D["L"][k] < LU[k] - EPS if h == 9 else False)
    g = ret_lu[k]
    nc, nl = net(g, "c2")[cert], net(g, "c2")[~cert]
    be = -nc.sum() / nl.sum() if len(nl) and nl.sum() > 0 else None
    be0 = -g[cert].sum() / g[~cert].sum() if (~cert).any() and g[~cert].sum() > 0 else None
    lo_, up_ = stats(g[cert], di[k][cert], None, half[k][cert]), stats(g, di[k], None, half[k])
    R[f"4 {lab[h]} 已漲停 掛漲停價排隊"] = {"n_at_LU": int(len(k)), "lock_pct": round(100 * float(lockd[k].mean()), 1), "sure_fill_pct": round(100 * float(cert.mean()), 1), "lower_only_sure_fills": lo_, "upper_all_filled": up_,
                                    "never_opened": [int((~cert).sum()), _p(g[~cert].mean()) if (~cert).any() else None], "sure_fill_but_relocked": [int((cert & lockd[k]).sum()), _p(g[cert & lockd[k]].mean()) if (cert & lockd[k]).any() else None],
                                    "breakeven_fill_pct_of_never_opened_c2": round(100 * float(be), 1) if be is not None else None, "breakeven_gross": round(100 * float(be0), 1) if be0 is not None else None}
    print("LU order", lab[h], json.dumps(R[f"4 {lab[h]} 已漲停 掛漲停價排隊"], ensure_ascii=False), flush=True)
for h in (10, 11, 12, 13):
    ev(f"4 {lab[h]} 漲≥9%未漲停 直接買", P[h] / ref - 1 >= .09, h)

# ---------- 題 5
print("== 題5", flush=True)
rate = BV / np.array([60, 60, 60, 60, 25])[None]
b5 = (P[12] / ref - 1 >= .05) & (P[13] / ref - 1 >= .05) & (p24 >= h24 * .99) & (p24 < LU - EPS)
bv = rate[:, 4] >= np.max(rate[:, 1:4], 1)
Z = {"Z1 漲5%近高＋13點爆量": b5 & bv, "Z2 漲5%近高 不看量": b5, "Z3 Z1＋10點後都≥5%": b5 & bv & (np.fmin.reduce(BL[:, 1:], axis=1) >= ref * 1.05 - EPS)}
for a, s in Z.items():
    ev(f"5 {a} 買收盤", s, "C")
c5 = {k: AC for k in ("ma5", "ma10", "ma20")}
ny = BASE & (p24 >= 500) & (p24 <= 1000) & (p24 > ref) & np.all([p24 * F > (D[k] * w - AC) / (w - 1) for k, w in (("ma5", 5), ("ma10", 10), ("ma20", 20))], axis=0)
ev("5 Z4 nyk3粗略 500~1000元 每天1檔", topn(D, rv[13], 1, ny), "C")
z5 = {}
for a, s in Z.items():
    k = np.where(s & BASE)[0]
    z5[a] = {"n": int(len(k)), "lock_at_close_pct": round(100 * float(lockd[k].mean()), 1) if len(k) else None, "13:24→收盤": [_p((C[k] / p24[k] - 1).mean()), tcl(C[k] / p24[k] - 1, di[k])] if len(k) else None,
             "gap>=3%_pct": round(100 * float((gap[k] >= .03).mean()), 1) if len(k) else None}
print(z5, flush=True)
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump({"tag": "minute_1", "locked": True, "period": "2024 only", "n_trials": len(R), "qc": Y["qc"], "coverage": cov, "results": R, "q1_diag": diag1, "q2_drift": drift, "q3_gap": gapd, "q4_limit": lu, "q5_diag": z5},
          open(out, "w"), ensure_ascii=False, indent=1)
print("設定數", len(R), f"{time.time()-T0:.0f}s")
