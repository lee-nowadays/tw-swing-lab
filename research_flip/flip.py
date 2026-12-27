"""隔日沖回測（規格見 SPEC.md）。用法：python -I research_flip/flip.py <twswing.sqlite> <repo_root> <out.json>
只輸出彙總數字，不輸出個股代號或價格明細。"""
import json
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

DB, REPO, OUT = sys.argv[1:4]
T0 = time.time()
START, OOS = pd.Timestamp("2016-01-01"), pd.Timestamp("2022-01-01")
FEE6, FEE = 0.001425 * 0.6, 0.001425
COST = {"c0": (0, 0), "c1": (FEE6, FEE6 + 0.003), "c2": (FEE6 + 0.001, FEE6 + 0.001 + 0.003),
        "c3": (FEE + 0.002, FEE + 0.002 + 0.003), "cf": (0.00122, 0.00122)}
EPS = 1e-6


def tick(p):
    return np.select([p < 10, p < 50, p < 100, p < 500, p < 1000], [0.01, 0.05, 0.1, 0.5, 1.0], 5.0)


def floor_tick(p):
    t = tick(p)
    return np.round(np.floor(p / t + 1e-6) * t, 2)


def ceil_tick(p):
    t = tick(p)
    return np.round(np.ceil(p / t - 1e-6) * t, 2)


# ---------------- 讀資料 ----------------
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, open, high, low, close, turnover FROM prices WHERE date >= '2014-06-01'", con)
p["date"] = pd.to_datetime(p.date)
idxp = p[p.stock_id.isin(["TAIEX", "0050"])].copy()
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}")]
ca = pd.read_sql("SELECT stock_id, date, before_price, after_price FROM corporate_actions", con)
ca["date"] = pd.to_datetime(ca.date)
ca = ca[(ca.before_price > 0) & (ca.after_price > 0)]
inst = pd.read_sql("SELECT stock_id, date, foreign_net, trust_net FROM institutional WHERE date >= '2015-01-01'", con)
inst["date"] = pd.to_datetime(inst.date)
con.close()
n_raw = len(p)
p = p[(p.open > 0) & (p.close > 0) & (p.high > 0) & (p.low > 0)]
p = p.merge(inst, on=["stock_id", "date"], how="left").sort_values(["stock_id", "date"], kind="stable").reset_index(drop=True)
del inst
cal = np.sort(p.date.unique())
ca_by = {s: g for s, g in ca.groupby("stock_id")}
print("rows", len(p), "dropped", n_raw - len(p), f"{time.time()-T0:.0f}s", flush=True)

# ---------------- 逐檔算特徵（只有該檔有成交的列） ----------------
cols = {}


def roll(x, n, f="mean"):
    r = pd.Series(x).rolling(n, min_periods=n)
    return getattr(r, f)().values


def lag(x, k=1):
    y = np.full(len(x), np.nan)
    if len(x) > k:
        y[k:] = x[:-k]
    return y


def one(sid, d):
    O, H, L, C, TV = (d[k].values.astype(float) for k in ("open", "high", "low", "close", "turnover"))
    n = len(C)
    dt = d.date.values
    ref = lag(C)
    ev = np.zeros(n, bool)
    step = np.ones(n)
    if sid in ca_by:
        g = ca_by[sid].sort_values("date")
        k = np.searchsorted(dt, g.date.values)
        for kk, b, a in zip(k, g.before_price.values, g.after_price.values):
            if 0 < kk < n and 0.02 < a / b < 50:
                ref[kk] = ref[kk] * a / b if ev[kk] else a
                step[kk] *= a / b
                ev[kk] = True
    F = np.r_[np.cumprod(step[::-1])[::-1][1:], 1.0]      # 之後事件的乘積
    LU, LD = floor_tick(np.nan_to_num(ref * 1.1)), ceil_tick(np.nan_to_num(ref * 0.9))
    LU[~np.isfinite(ref)] = np.nan
    LD[~np.isfinite(ref)] = np.nan
    AO, AH, AL, AC = O * F, H * F, L * F, C * F
    # 從第 j 天開始賣：開盤 → 收盤 → 下一天…，最多 10 天
    opn_ok, cls_ok = O > LD + EPS, C > LD + EPS
    first = np.where(opn_ok, AO, np.where(cls_ok, AC, np.nan))
    sell = first.copy()
    firstc = np.where(cls_ok, AC, np.nan)
    for k in range(1, 10):
        nxt = np.r_[first[k:], np.full(min(k, n), np.nan)][:n]
        sell = np.where(np.isnan(sell), nxt, sell)
    lastc = np.r_[AC[9:], np.full(min(9, n), AC[-1])][:n]
    sell = np.where(np.isnan(sell), lastc, sell)
    sell_n = np.r_[sell[1:], AC[-1]]
    sellc = np.where(np.isnan(firstc), sell_n, firstc)     # 收盤賣，賣不掉照主路徑接著賣
    adv20 = lag(roll(TV, 20))
    adv60 = lag(roll(TV, 60))
    r = C / ref - 1
    on, dy = O / ref - 1, C / O - 1
    rng = H - L
    pos = np.where(rng > EPS, (C - L) / np.where(rng > EPS, rng, 1), 1.0)
    vr = TV / adv20
    LUc = C >= LU - EPS
    f = {"date": dt, "O": O, "H": H, "L": L, "C": C, "ref": ref, "LU": LU, "LD": LD, "F": F, "AC": AC, "AO": AO, "AH": AH,
         "ev1": np.r_[ev[1:], False], "ev2": np.r_[ev[2:], [False] * min(2, n)][:n],
         "s1": np.r_[sell[1:], np.nan], "s1c": np.r_[sellc[1:], np.nan], "s1stuck": np.r_[(~opn_ok)[1:], False],
         "O1": np.r_[AO[1:], np.nan], "H1": np.r_[AH[1:], np.nan],
         "s2": np.r_[sell[2:], [np.nan] * min(2, n)][:n], "s2c": np.r_[sellc[2:], [np.nan] * min(2, n)][:n],
         "s2stuck": np.r_[(~opn_ok)[2:], [False] * min(2, n)][:n],
         "O2": np.r_[AO[2:], [np.nan] * min(2, n)][:n], "H2": np.r_[AH[2:], [np.nan] * min(2, n)][:n],
         "open1_lu": np.r_[(O >= LU - EPS)[1:], True],
         "adv20": adv20, "adv60": adv60, "age": np.arange(n, dtype=float), "pc": lag(C), "r": r, "on": on, "dy": dy,
         "pos": pos, "vr": vr, "LUc": LUc.astype(float), "pLUc": lag(LUc.astype(float)),
         "pr": lag(r), "pvr": lag(vr)}
    for k in (20, 60, 240):
        f[f"hc{k}"] = lag(roll(AC, k, "max"))
    f["hh60"] = lag(roll(AH, 60, "max"))
    f["ma200"] = roll(AC, 200)
    for k in (3, 5, 20, 60):
        f[f"ret{k}"] = AC / lag(AC, k) - 1
    for k in (5, 10, 20, 60):
        f[f"on{k}"] = roll(on, k)
        f[f"dy{k}"] = roll(dy, k)
    f["vol20"] = roll(r, 20, "std")
    f["nlu5"] = roll(LUc.astype(float), 5, "sum")
    fv, tv = d.foreign_net.values * C, d.trust_net.values * C
    f["pfv"], f["ptv"] = lag(fv) / adv20, lag(tv) / adv20
    return f


parts, pos0 = {}, 0
groups = p.groupby("stock_id", sort=True)
sid_code = []
for si, (sid, d) in enumerate(groups):
    if len(d) < 130:
        continue
    f = one(sid, d)
    keep = (f["age"] >= 120) & (f["date"] >= np.datetime64("2015-07-01")) & (f["adv20"] >= 2e7) & (f["pc"] >= 10)
    if not keep.any():
        continue
    for k, v in f.items():
        parts.setdefault(k, []).append(v[keep] if k == "date" else v[keep].astype(np.float64 if v.dtype != bool else bool))
    sid_code.append(np.full(int(keep.sum()), si, np.int32))
D = {k: np.concatenate(v) for k, v in parts.items()}
D["sid"] = np.concatenate(sid_code)
del parts, p
order = np.lexsort((D["sid"], D["date"]))
D = {k: v[order] for k, v in D.items()}
D["di"] = np.searchsorted(cal, D["date"])
M = len(D["di"])
U = D["adv20"] >= 1e8
print("panel", M, "U", int(U.sum()), f"{time.time()-T0:.0f}s", flush=True)
calts = pd.DatetimeIndex(cal)
YEAR = calts.year.values

# 大盤
tx = idxp[idxp.stock_id == "TAIEX"].set_index("date").close.astype(float).sort_index()
tx = tx[tx > 0].reindex(calts).ffill()
bull = (tx > tx.rolling(200).mean()).shift(1).fillna(False).astype(bool).values
have_tx = bool(tx.notna().any())

i0, i1, iO = calts.searchsorted(START), len(calts), calts.searchsorted(OOS)
YRS = {"all": (calts[-1] - START).days / 365.25, "is": (OOS - START).days / 365.25, "oos": (calts[-1] - OOS).days / 365.25}


def nw_t(x, lag_=5):
    x = np.asarray(x, float)
    n = len(x)
    if n < 30:
        return None
    e = x - x.mean()
    v = (e @ e) / n
    for k in range(1, lag_ + 1):
        v += 2 * (1 - k / (lag_ + 1)) * (e[k:] @ e[:-k]) / n
    return round(float(x.mean() / np.sqrt(v / n)), 2) if v > 0 else None


def net(g, c):
    b, s = COST[c]
    return (1 + g) * (1 - s) / (1 + b) - 1


def curve(dr, a, b, y):
    x = np.clip(1 + dr[a:b], 1e-6, None)
    eq = np.cumprod(x)
    pk = np.maximum.accumulate(np.r_[1.0, eq])[1:]
    return {"cagr": round(100 * (eq[-1] ** (1 / y) - 1), 2), "mdd": round(100 * float((eq / pk - 1).min()), 1)}


def port(di, ret, w):
    dr = np.bincount(di, weights=ret * w, minlength=i1)
    return {"all": curve(dr, i0, i1, YRS["all"]), "is": curve(dr, i0, iO, YRS["is"]), "oos": curve(dr, iO, i1, YRS["oos"])}


pc = lambda x: round(100 * float(x), 3)  # noqa: E731


def seg(g, di):
    if len(g) == 0:
        return {"n": 0}
    o = {"n": int(len(g)), "gross": pc(g.mean()), "median": pc(np.median(g)), "win_c2": round(100 * float((net(g, "c2") > 0).mean()), 1)}
    for c in ("c1", "c2", "c3", "cf"):
        o[c] = pc(net(g, c).mean())
    dm = pd.Series(g).groupby(di).mean()
    o["day_gross"] = pc(dm.mean())
    o["t_gross"] = nw_t(dm.values)
    for c in ("c2", "cf"):
        o["t_" + c] = nw_t(pd.Series(net(g, c)).groupby(di).mean().values)
    o["days"] = int(len(dm))
    return o


RES, TR = {}, {}


def ev(name, sel, mode="C", entry=None, detail=True, univ=None):
    """sel：布林（第 t 天的列）。mode C/B：第 t 天買、t+1 賣；N：t+1 開盤買、t+2 賣。entry：還原後買價（B/L3 用）。"""
    sel = sel & (U if univ is None else univ) & (D["di"] >= i0)
    if mode == "N":
        ent, ex, exc, O_, H_, stuck = D["O1"], D["s2"], D["s2c"], D["O2"], D["H2"], D["s2stuck"]
        sel = sel & ~D["ev1"] & ~D["ev2"] & ~D["open1_lu"]
    else:
        ent = D["AC"] if entry is None else entry
        ex, exc, O_, H_, stuck = D["s1"], D["s1c"], D["O1"], D["H1"], D["s1stuck"]
        sel = sel & ~D["ev1"]
    n_drop = int((sel & ~np.isfinite(ex)).sum())
    k = np.where(sel & np.isfinite(ex) & np.isfinite(ent))[0]
    if len(k) == 0:
        RES[name] = {"n": 0}
        print(name, "0 trades")
        return
    g, di = ex[k] / ent[k] - 1, D["di"][k]
    TR[name] = (k, g, di, ent[k], O_[k], H_[k], exc[k])
    is_ = di < iO
    out = {"mode": mode, "no_exit_dropped": n_drop, "per_year": round(len(k) / YRS["all"], 1),
           "all": seg(g, di), "is": seg(g[is_], di[is_]), "oos": seg(g[~is_], di[~is_]),
           "p1": pc(np.quantile(g, 0.01)), "worst": pc(g.min()), "stuck_pct": round(100 * float(stuck[k].mean()), 2)}
    if detail:
        cnt = np.bincount(di, minlength=i1)
        w = np.minimum(0.1, 1 / cnt[di])
        out["port"] = {c: port(di, net(g, c), w) for c in ("c1", "c2", "cf")}
        o = np.lexsort((-D["adv20"][k], di))
        rk = np.empty(len(k), int)
        dis = di[o]
        startpos = np.r_[0, np.where(np.diff(dis))[0] + 1]
        rk[o] = np.arange(len(k)) - np.repeat(startpos, np.diff(np.r_[startpos, len(k)]))
        t5 = rk < 5
        out["top5"] = {"gross": pc(g[t5].mean()), "c2": pc(net(g[t5], "c2").mean()),
                       "port": {c: port(di[t5], net(g[t5], c), 0.2) for c in ("c2", "cf")}}
        g2 = exc[k] / ent[k] - 1
        tp = ent[k] * 1.03
        g3 = np.where(H_[k] >= tp, np.maximum(O_[k], tp), exc[k]) / ent[k] - 1
        for nm, x in (("exit_next_close", g2), ("exit_tp3", g3)):
            ok = np.isfinite(x)
            out[nm] = {q: {"gross": pc(x[m & ok].mean()), "c2": pc(net(x[m & ok], "c2").mean())} if (m & ok).any() else None
                       for q, m in (("is", is_), ("oos", ~is_))}
        yr = YEAR[di]
        out["by_year"] = {int(y): [int((yr == y).sum()), pc(g[yr == y].mean())] for y in np.unique(yr)}
        a = D["adv20"][k]
        out["by_adv"] = {nm: [int(m.sum()), pc(g[m].mean())] for nm, m in
                         (("<1億", a < 1e8), ("1-3億", (a >= 1e8) & (a < 3e8)), ("3-10億", (a >= 3e8) & (a < 1e9)), (">=10億", a >= 1e9)) if m.any()}
        b = bull[di]
        out["regime"] = {nm: {q: ([int((m & s).sum()), pc(g[m & s].mean()), pc(net(g[m & s], "c2").mean())] if (m & s).any() else None)
                              for q, s in (("is", is_), ("oos", ~is_))} for nm, m in (("above200", b), ("below200", ~b))}
    RES[name] = out
    a = out["all"]
    print(f"{name:<34} n={a['n']:>7} 毛{a['gross']:>7} c2 {a['c2']:>7} (IS {out['is'].get('c2')}, OOS {out['oos'].get('c2')}) "
          f"cf(IS {out['is'].get('cf')}, OOS {out['oos'].get('cf')}) t_g={a['t_gross']} t_c2={a['t_c2']} "
          + (f"組合c2 {out['port']['c2']['all']}" if detail else ""), flush=True)


def topn(score, n, base):
    """每天在 base 裡取 score 最高 n 檔（同分用代號順序）。"""
    m = np.zeros(M, bool)
    k = np.where(base & np.isfinite(score) & (D["di"] >= 0))[0]
    o = k[np.lexsort((D["sid"][k], -score[k], D["di"][k]))]
    dis = D["di"][o]
    st = np.r_[0, np.where(np.diff(dis))[0] + 1]
    rk = np.arange(len(o)) - np.repeat(st, np.diff(np.r_[st, len(o)]))
    m[o[rk < n]] = True
    return m


notLU = D["C"] < D["LU"] - EPS
r, vr, pos_ = D["r"], D["vr"], D["pos"]
P = {}                     # 主設定（給濾網、小型股敏感度用）

for x in (0.03, 0.05, 0.07):
    s = notLU & (r >= x) & (pos_ >= 0.8) & (vr >= 2)
    ev(f"A1 強勢收高 r≥{x:.0%}" + ("★" if x == .05 else ""), s)
    if x == .05:
        P["A1"] = s
for k in (20, 60, 240):
    s = notLU & (D["AC"] > D[f"hc{k}"]) & (vr >= 2) & (r > 0)
    ev(f"A2 突破{k}日新高" + ("★" if k == 60 else ""), s)
    if k == 60:
        P["A2"] = s
s = notLU & (D["H"] >= D["LU"] - EPS)
P["A3"] = s
ev("A3 漲停打開★", s)
ev("A3 漲停打開 收盤仍≥7%", s & (D["C"] >= D["ref"] * 1.07))
P["A4"] = notLU & (D["pLUc"] == 1) & (D["C"] > D["O"]) & (D["C"] > D["ref"])
ev("A4 漲停隔天續強★", P["A4"])
for x in (0.03, 0.05, 0.07):
    s = (r <= -x) & (pos_ <= 0.2)
    # 一價到底跌停：高＝低，pos 定義為 1，照規格「跌停收盤也算」補進來
    s |= (r <= -x) & (D["C"] <= D["LD"] + EPS)
    ev(f"A5 急跌 r≤-{x:.0%}" + ("★" if x == .05 else ""), s)
    if x == .05:
        P["A5"] = s
for x in (0.07, 0.10):
    s = notLU & (D["ret3"] <= -x) & (D["AC"] > D["ma200"])
    ev(f"A6 多頭拉回 3日≤-{x:.0%}" + ("★" if x == .10 else ""), s)
    if x == .10:
        P["A6"] = s
for k in (10, 20, 60):
    s = topn(D[f"on{k}"], 10, U & notLU)
    ev(f"A7 隔夜慣性{k}日 前10" + ("★" if k == 20 else ""), s)
    if k == 20:
        P["A7"] = s
big = topn(D["adv60"], 150, U)
P["A8"] = topn(D["on20"], 10, big & notLU)
ev("A8 隔夜慣性 大型股★", P["A8"])
s = notLU & (D["O"] >= D["ref"] * 1.03) & (D["C"] < D["O"])
P["A9"] = s
ev("A9 開高走低★", s)
ev("A9 開高走低 收黑", s & (D["C"] < D["ref"]))
P["A10"] = notLU & (D["O"] <= D["ref"] * 0.98) & (D["C"] > D["ref"])
ev("A10 開低走高★", P["A10"])
for x in (0.05, 0.10):
    s = notLU & (D["pfv"] > 0) & (D["ptv"] > 0) & (D["pfv"] + D["ptv"] >= x)
    ev(f"A11 外資投信同買 ≥{x:.0%}" + ("★" if x == .10 else ""), s)
    if x == .10:
        P["A11"] = s


def trig(x):
    P_ = ceil_tick(np.nan_to_num(D["ref"] * (1 + x)))
    hit = (D["H"] >= P_ - EPS) & (D["O"] < D["LU"] - EPS)
    return hit, np.maximum(D["O"], P_) * D["F"], P_ * D["F"]


ENT = {}
for x in (0.03, 0.05, 0.07, 0.09):
    hit, e, _ = trig(x)
    ev(f"B1 觸價追強 +{x:.0%}" + ("★" if x == .07 else ""), hit, "B", e)
    if x == .07:
        P["B1"], ENT["B1"] = hit, e
        lock = D["C"] >= D["LU"] - EPS
        ev("B1★ 分解：當天鎖漲停", hit & lock, "B", e, False)
        ev("B1★ 分解：當天沒鎖住", hit & ~lock, "B", e, False)
hit, e, Pa = trig(0.05)
P["B2"], ENT["B2"] = hit & (Pa > D["hh60"]), e
ev("B2 觸價+5% 且過60日高★", P["B2"], "B", e)
P["B3"], ENT["B3"] = hit & (D["pvr"] >= 2) & (D["pr"] >= 0.03), e
ev("B3 觸價+5% 且前一天爆量上漲★", P["B3"], "B", e)

LUc = ~notLU
P["N1"] = LUc
ev("N1 漲停隔天開盤買 再隔天賣★", LUc, "N")
P["N2"] = P["A1"]
ev("N2 強勢收高 隔天開盤買★", P["A1"], "N")

ev("L1 漲停收盤買（上限版）", LUc)
one_price = (D["H"] - D["L"] <= EPS)
ev("L2 漲停：一價到底", LUc & one_price)
ev("L2 漲停：盤中鎖上", LUc & ~one_price)
touch = (D["H"] >= D["LU"] - EPS) & (D["O"] < D["LU"] - EPS)
ev("L3 掛漲停價 只有打開才成交（下限）", touch & notLU, "B", D["LU"] * D["F"])
ev("L3 掛漲停價 碰到就成交（上限）", touch, "B", D["LU"] * D["F"])
ev("BASE 股票池全部 每天隔夜", notLU)

# 小型股敏感度：前 20 日均額 2,000 萬以上
U2 = D["adv20"] >= 2e7
for k, s in P.items():
    if k in ("A7", "A8"):
        continue
    ev(f"小型 {k}（均額≥2千萬）", s, "N" if k in ("N1", "N2") else ("B" if k in ENT else "C"), ENT.get(k), univ=U2 & ~U)
ev("小型 A7（均額≥2千萬）", topn(D["on20"], 10, U2 & ~U & notLU), univ=U2 & ~U)

# ---------------- 機器學習 ----------------
from sklearn.ensemble import HistGradientBoostingRegressor  # noqa: E402

tgt = np.clip(D["s1"] / D["AC"] - 1, -0.1, 0.1)
okrow = U & notLU & ~D["ev1"] & np.isfinite(tgt)
sm = np.bincount(D["di"][okrow], weights=tgt[okrow], minlength=i1) / np.maximum(np.bincount(D["di"][okrow], minlength=i1), 1)
y = tgt - sm[D["di"]]
ur = U & np.isfinite(r)
mk = np.bincount(D["di"][ur], weights=r[ur], minlength=i1) / np.maximum(np.bincount(D["di"][ur], minlength=i1), 1)
mko = np.bincount(D["di"][ur], weights=D["on"][ur], minlength=i1) / np.maximum(np.bincount(D["di"][ur], minlength=i1), 1)
dow = calts.dayofweek.values.astype(float)
full = ["r", "on", "dy", "pos", "vr", "on5", "on20", "on60", "dy5", "dy20", "dy60", "vol20", "ret5", "ret20", "ret60", "nlu5", "pfv", "ptv"]
X1 = np.column_stack([D[k] for k in full] + [D["AC"] / D["hh60"] - 1, np.log(D["adv20"]), mk[D["di"]], dow[D["di"]]]).astype(np.float32)
# M2：同檔前一列的值（面板裡的前一列；若前一列不在面板就缺值）＋今天開盤跳空
o2 = np.lexsort((D["di"], D["sid"]))
prev = np.full(M, -1)
same = D["sid"][o2][1:] == D["sid"][o2][:-1]
prev[o2[1:][same]] = o2[:-1][same]
Xp = np.where((prev >= 0)[:, None], X1[np.maximum(prev, 0)], np.nan)
X2 = np.column_stack([Xp[:, :-1], D["on"], mko[D["di"]], dow[D["di"]], np.log(D["adv20"])]).astype(np.float32)
yr = YEAR[D["di"]]
ML, PRED = {}, {}
for nm, X in (("M1 機器學習 當天資料", X1), ("M2 機器學習 只用昨天＋開盤", X2)):
    pred = np.full(M, np.nan)
    for Y in range(2018, int(YEAR[-1]) + 1):
        # 訓練只用 Y 年以前、且賣出日也在 Y 年以前的列
        tr = okrow & (yr < Y) & (D["di"] < calts.searchsorted(pd.Timestamp(f"{Y}-01-01")) - 1)
        te = okrow & (yr == Y)
        if tr.sum() < 5000 or not te.any():
            continue
        m = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=500,
                                          l2_regularization=1.0, random_state=0, early_stopping=False)
        m.fit(X[tr], y[tr])
        pred[te] = m.predict(X[te])
    PRED[nm[:2]] = pred
    ic = pd.DataFrame({"d": D["di"], "p": pred, "y": y})[np.isfinite(pred)]
    ics = ic.groupby("d").apply(lambda g: g.p.rank().corr(g.y.rank()), include_groups=False)
    ML[nm] = {"rank_ic": round(float(ics.mean()), 4), "days": int(len(ics))}
    for n in (10, 5, 30):
        ev(f"{nm} 前{n}" + ("★" if n == 10 else ""), topn(pred, n, okrow), detail=(n != 30))
    print(nm, ML[nm], f"{time.time()-T0:.0f}s", flush=True)

# ---------------- 0050 對照 ----------------
ETF = {}
e = idxp[(idxp.stock_id == "0050") & (idxp.open > 0) & (idxp.close > 0)].set_index("date").sort_index()
if len(e) > 1000:
    f = pd.Series(1.0, index=e.index)
    for q in ca[ca.stock_id == "0050"].itertuples():
        f[e.index < q.date] *= q.after_price / q.before_price
    o_, c_ = (e.open * f), (e.close * f)
    for nm, a, b in (("all", START, calts[-1]), ("is", START, OOS - pd.Timedelta(days=1)), ("oos", OOS, calts[-1])):
        yy = YRS[nm]
        cc = c_.pct_change()[a:b].fillna(0)
        ov = (o_ / c_.shift(1) - 1)[a:b].fillna(0)
        ca_ = lambda x: round(100 * (float((1 + x).prod()) ** (1 / yy) - 1), 2)  # noqa: E731
        dd = lambda x: round(100 * float(((1 + x).cumprod() / (1 + x).cumprod().cummax() - 1).min()), 1)  # noqa: E731
        ETF[nm] = {"hold": [ca_(cc), dd(cc)], "overnight_gross": [ca_(ov), dd(ov)], "overnight_mean_bp": round(1e4 * float(ov.mean()), 2),
                   "overnight_index_futures_0.02%每邊": [ca_(ov - 0.0004), dd(ov - 0.0004)],
                   "overnight_etf_cost_c2(稅0.1%)": [ca_(ov - 0.00471), dd(ov - 0.00471)]}
print(json.dumps(ETF, ensure_ascii=False))

h_over = float((D["H"][U] > D["LU"][U] + EPS).mean())
meta = {"rows": M, "U_rows": int(U.sum()), "avg_U": round(float(U[D["di"] >= i0].sum() / (i1 - i0)), 1), "first": str(calts[i0].date()),
        "last": str(calts[-1].date()), "high_above_LU_pct": round(100 * h_over, 4),
        "low_below_LD_pct": round(100 * float((D["L"][U] < D["LD"][U] - EPS).mean()), 4),
        "taiex": have_tx, "stocks": int(len(np.unique(D["sid"]))), "runtime_s": round(time.time() - T0)}
json.dump({"meta": meta, "cost": COST, "etf0050": ETF, "ml": ML, "results": RES}, open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps(meta, ensure_ascii=False))
