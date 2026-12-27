"""stack：公開的整套疊加條件。規則見 RULES_stack.md。用法：python stack_1.py <db> <repo_root> <out>"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from lib import *  # noqa: E402,F403
from lib import _p  # noqa: E402

D, M, X = load(sys.argv[1])
L = Log(D, M, X, "stack")
N = len(D["di"])
ALL = np.ones(N, bool)
O, H, Lo, C, V, F, LU, ref, AC, AO = (D[k] for k in ("O", "H", "L", "C", "V", "F", "LU", "ref", "AC", "AO"))
LOT = 1000.0
di = D["di"]
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
_ind = pd.read_sql("SELECT stock_id, industry FROM stocks", con).set_index("stock_id").industry
con.close()
noind = pd.Series(X["names"]).map(_ind).isna().values[D["sid"]]

_o = np.lexsort((D["date"], D["sid"]))
_sid, _age = D["sid"][_o], D["age"][_o]


def Lg(a, k):
    """同一檔往前第 k 個有成交日的值；中間有掉出面板的日子就是 NaN。"""
    v = np.asarray(a, float)[_o]
    y = np.full(N, np.nan)
    ok = (_sid[k:] == _sid[:-k]) & (_age[k:] - _age[:-k] == k)
    y[k:][ok] = v[:-k][ok]
    r = np.empty(N)
    r[_o] = y
    return r


def mk(x, prev=False):
    x = np.asarray(x, float)
    return (lag(x) if prev else x)[di] == 1


vr = V / D["v20"]
r = D["r"]
red = C > O
nh60 = AC > D["hc60"]
tx = M["tx_close"]
ix = {k: (tx > M[f"tx_ma{k}"]) for k in (5, 10, 20, 60)}
ma5up = M["tx_ma5"] > lag(M["tx_ma5"])
br = M["breadth20"][di]
nind = np.where(noind, 0, D["ind_n5"])
CLOSE, STOP, CLAIM = "收盤資訊", "做得到", "宣稱（偷看未來，不能當候選）"
CAND, KEEP = {}, {}


def go(name, fam, sel, note, entry=None, **kw):
    out = L.ev(name, sel, entry=entry, univ=ALL, keep=True, note=note, **kw)
    if note != CLAIM and not kw:
        CAND[name] = (fam, sel, entry)
    return out


def bracket(e, tp, sl, days, first):
    x, u = np.full(N, np.nan), np.isfinite(e)
    S, T = e * (1 - sl), e * (1 + tp)
    for k in range(1, days + 1):
        o, h, lo_ = D[f"O{k}"], D[f"H{k}"], D[f"L{k}"]
        u = u & np.isfinite(o)
        rules = [(o <= S, D[f"so{k}"]), (o >= T, o)]
        rules += [(lo_ <= S, S), (h >= T, T)] if first == "sl" else [(h >= T, T), (lo_ <= S, S)]
        for m, p in rules:
            q = u & m
            x[q] = p[q]
            u = u & ~m
        if k == days:
            x[u] = D[f"sc{k}"][u]
    return x


# ---- S1 收盤版
a = (r >= .07 - EPS) & (O < ref * 1.07) & (V >= 1000 * LOT)
b = a & (AC >= D["hc60"] * .97)
first_ = (D["rng20"] <= .15) & (D["maxr20"] < .05) & nh60 & (vr >= 2) & (D["v20"] >= 500 * LOT)
quiet = nh60 & (vr < 2)
star = first_ | quiet
G = nind >= 3
S = "S1收"
go("S1h a +7%", S, a, CLOSE)
go("S1h b +近60日高", S, b, CLOSE)
go("S1h b+起漲第1根", S, b & first_, CLOSE)
go("S1h b+創高且vr<2", S, b & quiet, CLOSE)
go("S1h b+⭐", S, b & star, CLOSE)
go("S1h b+族群3", S, b & G, CLOSE)
go("S1h b+⭐+族群3", S, b & star & G, CLOSE)
go("S1h b+⭐+族群3+廣度30", S, b & star & G & (br >= .3), CLOSE)
go("S1h b+廣度<30", S, b & (br < .3), CLOSE)
go("S1h b+創高且vr>=2", S, b & nh60 & (vr >= 2), CLOSE)
go("S1h b+創高且量創20日高", S, b & nh60 & (V >= D["vmax20"]), CLOSE)
# ---- S1 宣稱版、觸價版
t7 = ceil_tick(np.nan_to_num(ref * 1.07))
hit7 = (H >= t7 - EPS) & (O < t7 - EPS) & (t7 < LU + EPS) & (t7 > 0)
e7 = t7 * F
cb = hit7 & (V >= 1000 * LOT) & (AC >= D["hc60"] * .97)
go("S1claim b", "", cb, CLAIM, e7)
go("S1claim ⭐", "", cb & star, CLAIM, e7)
go("S1claim ⭐+族群3", "", cb & star & G, CLAIM, e7)
go("S1claim ⭐+族群3+廣度30", "", cb & star & G & (br >= .3), CLAIM, e7)
ib = hit7 & (D["v20"] >= 1000 * LOT) & (e7 >= D["hc60"] * .97)
go("S1stop b", "S1觸", ib, STOP, e7)
go("S1stop b+起漲第1根(無量)", "S1觸", ib & (D["rng20"] <= .15) & (D["maxr20"] < .05) & (e7 > D["hc60"]), STOP, e7)


# ---- S2
def below(n):
    p = np.nan_to_num(LU).copy()
    for _ in range(n):
        p = np.round(p - tick(p - 1e-4), 2)
    return p


t2, t4 = below(2), below(4)
s2 = lambda t: (H >= t - EPS) & (O < LU - EPS) & (t < 100) & (t > 0) & (D["v20"] > 500 * LOT) & ~D["ky"]  # noqa: E731
e2, e4 = np.maximum(O, t2) * F, np.maximum(O, t4) * F
q2 = s2(t2)
bb2 = q2 & (t2 * F > D["pbbu"])
go("S2stop 基本", "S2觸", q2, STOP, e2)
go("S2 其中鎖住的", "", q2 & ~D["notlu"], CLAIM, e2)
go("S2stop+布林", "S2觸", bb2, STOP, e2)
go("S2stop+布林+指數20", "S2觸", bb2 & mk(ix[20], True), STOP, e2)
go("S2stop+布林+指數60", "S2觸", bb2 & mk(ix[60], True), STOP, e2)
go("S2stop4檔+布林", "S2觸", s2(t4) & (t4 * F > D["pbbu"]), STOP, e4)
c2 = (C >= t2 - EPS) & (C < 100) & (V > 500 * LOT) & ~D["ky"] & D["notlu"]
go("S2h 基本", "S2收", c2, CLOSE)
go("S2h+布林", "S2收", c2 & (AC > D["bbu"]), CLOSE)
go("S2h+布林+指數20", "S2收", c2 & (AC > D["bbu"]) & mk(ix[20]), CLOSE)
go("S2h+MACD翻正", "S2收", c2 & (D["osc"] > 0) & (D["posc"] <= 0), CLOSE)
# ---- S4
v5 = (V + Lg(V, 1) + Lg(V, 2) + Lg(V, 3) + Lg(V, 4)) / 5
s4 = (C >= LU * .99 - EPS) & (D["nlu20"] == 0) & (v5 >= 1000 * LOT) & (AC > D["hh20"])
vh = V >= D["vmax20"]
go("S4 前四條", "S4", s4, CLOSE)
go("S4+量創20日高", "S4", s4 & vh, CLOSE)
go("S4 完整六條", "S4", s4 & vh & mk(ix[10]), CLOSE)
go("S4 量改vr<2+指數10", "S4", s4 & (vr < 2) & mk(ix[10]), CLOSE)
t99 = ceil_tick(np.nan_to_num(LU * .99))
e99 = np.maximum(O, t99) * F
go("S4stop 無量+指數10", "S4", (H >= t99 - EPS) & (O < LU - EPS) & (t99 > 0) & (D["nlu20"] == 0) & (D["v20"] >= 1000 * LOT) & (t99 * F > D["hh20"]) & mk(ix[10], True), STOP, e99)
# ---- 楊雲翔
y = (AC > D["hc120"]) & red & (D["body"] > D["upsh"]) & (D["vr60"] >= 1.8)
go("楊 隔天開盤", "楊", y, CLOSE)
go("楊 1.5/2.5/3日 先停損", "楊", y, CLOSE, exit_=bracket(AC, .015, .025, 3, "sl"), hold=3)
go("楊 1.5/2.5/3日 先停利(上限)", "楊", y, CLOSE, exit_=bracket(AC, .015, .025, 3, "tp"), hold=3)
# ---- 二階堂
hot = AC > D["bbu"]
was = np.zeros(N, bool)
for k in range(2, 11):
    was |= (Lg(hot, k) == 1) & (Lg(D["ret5"], k) >= .10)
nA = was & (Lg(AC, 1) < Lg(D["ma5"], 1)) & (D["body"] >= .03) & (AC > D["ma5"])
spike = (D["AH"] > D["bbu"]) & (D["upsh"] >= .03) & (D["upsh"] >= np.abs(D["body"]))
nB, mx = np.zeros(N, bool), np.full(N, -np.inf)
for k in range(1, 11):
    hk = Lg(D["AH"], k)
    nB |= (Lg(spike, k) == 1) & (AC > hk) & (mx <= hk)
    mx = np.maximum(mx, Lg(AC, k))
nB &= red
go("二階堂A", "二階堂", nA, CLOSE)
go("二階堂A+指數5日線向上", "二階堂", nA & mk(ma5up), CLOSE)
go("二階堂B", "二階堂", nB, CLOSE)
go("二階堂B+指數5日線向上", "二階堂", nB & mk(ma5up), CLOSE)
# ---- 發財橘子、張、黃
og = (D["on"] <= -.025) & (Lo <= O * .99) & red
for z in (.15, .20, .25):
    go(f"橘子 10日跌{int(z*100)}", "橘子", og & (D["ret10"] <= -z), CLOSE)
h5 = np.max([Lg(D["AH"], k) for k in range(1, 6)], axis=0)
c5 = np.array([Lg(AC, k) for k in range(1, 6)])
go("張文赫五式", "張", (D["maxr10"] >= .05) & (V >= 30000 * LOT) & red & (AC > h5) & (c5.max(0) / c5.min(0) <= 1.08), CLOSE)
plat = (D["rng20"] <= .15) & (AC > D["hh20"]) & D["notlu"]
go("黃冠凱 平台第一根", "黃", plat & (r >= .03) & red & (vr >= 2) & (D["adv20"] < 3e8) & mk(ix[20]), CLOSE)
# ---- S6
s6 = plat & (D["body"] >= .03)
s6t = topn(D, vr, 5, s6)
go("S6 盤整突破前5", "S6", s6t, CLOSE)
if "us_next_^SOX" in M:
    lv = np.r_[1.0, np.cumprod(1 + np.nan_to_num(M["us_next_^SOX"][:-1]))]      # 第 t 天台股開盤前最後一個費半收盤
    soxok = lv > pd.Series(lv).rolling(5).mean().values
else:
    soxok = np.ones(len(tx), bool)
s6f = s6t & mk(ix[5], True) & mk(soxok)
go("S6+指數、費半5日線", "S6", s6f, CLOSE)
go("S6 2.5/2 先停損", "S6", s6f, CLOSE, exit_=bracket(AC, .025, .02, 1, "sl"))
go("S6 2.5/2 先停利(上限)", "S6", s6f, CLOSE, exit_=bracket(AC, .025, .02, 1, "tp"))
# ---- 出場：只看 dev 挑三組
best = {}
for nme, (fam, sel, ent) in CAND.items():
    d = L.R[nme].get("dev")
    if d and d["n"] >= 240 and d["days"] >= 120 and d["c2"]["t"] is not None:
        if fam not in best or d["c2"]["t"] > best[fam][0]:
            best[fam] = (d["c2"]["t"], nme)
pick = [n_ for _, n_ in sorted(best.values(), reverse=True)[:3]]
print("挑中做出場", pick, best, flush=True)
gap = D["O1"] / AC - 1
for nme in pick:
    fam, sel, ent = CAND[nme]
    e = AC if ent is None else ent
    nt = CLOSE if ent is None else STOP
    go(f"出場甲 >5%抱收盤｜{nme}", fam, sel, nt, ent, exit_=np.where(gap > .05, D["sc1"], D["so1"]))
    go(f"出場乙 2.5/2先停損｜{nme}", fam, sel, nt, ent, exit_=bracket(e, .025, .02, 1, "sl"))
    go(f"出場丙 2.5/2先停利(上限)｜{nme}", fam, sel, nt, ent, exit_=bracket(e, .025, .02, 1, "tp"))


# ---- 拆解（不佔設定）
def parts(nme, e):
    k, g, _ = L.TR[nme]
    o = {}
    for q in ("dev", "val"):
        s0, s1 = SEG[q]
        m = (D["date"][k] >= np.datetime64(s0)) & (D["date"][k] < np.datetime64(s1))
        j = k[m]
        if len(j) == 0:
            continue
        lk = ~D["notlu"][j]
        ov = D["so1"][j] / AC[j] - 1
        o[q] = {"n": len(j), "gross": _p(g[m].mean()), "trigger_to_close": _p((AC[j] / e[j] - 1).mean()), "close_to_next_open": _p(ov.mean()),
                "locked_pct": _p(lk.mean()), "gross_locked": _p(g[m][lk].mean()) if lk.any() else None, "gross_unlocked": _p(g[m][~lk].mean()) if (~lk).any() else None,
                "overnight_locked": _p(ov[lk].mean()) if lk.any() else None, "overnight_unlocked": _p(ov[~lk].mean()) if (~lk).any() else None}
    return o


dec = {n_: parts(n_, e) for n_, e in (("S1claim b", e7), ("S1claim ⭐", e7), ("S1claim ⭐+族群3", e7), ("S1stop b", e7), ("S2stop 基本", e2), ("S2stop+布林", e2), ("S4stop 無量+指數10", e99))}
diag = {"noind_rows_pct": _p(noind.mean()), "sox": "us_next_^SOX" in M}
for n_ in ("S1h b", "S1h b +近60日高", "S1h b+⭐", "S2stop 基本"):
    if n_ in L.TR:
        k, g, _ = L.TR[n_]
        z = noind[k]
        diag["無產業 " + n_] = {"n": int(z.sum()), "gross": _p(g[z].mean()) if z.any() else None, "其他": _p(g[~z].mean())}
# dev＋val 合併日平均 t
comb = {n_: {c: nw_t(pd.Series(net(g, c)).groupby(d_).mean().values) for c in ("c2", "cf")} for n_, (k, g, d_) in L.TR.items()}
print("拆解", json.dumps(dec, ensure_ascii=False), diag, flush=True)
L.save(sys.argv[3], pick=pick, decomposition=dec, diag=diag, combined_t=comb)
