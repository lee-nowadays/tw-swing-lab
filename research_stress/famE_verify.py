"""另一種寫法重算（逐日現金／股數迴圈、正式引擎），再把各部分合成 out/famE.json。"""
from famE_core import *
import famE_6 as E6
from famE_core import L as L0, Z as Z0
P = {q: json.loads((SCR / f"p{q}.json").read_text()) for q in (1, 2, 3, 6)}


def loop(on, A, B):
    ao, ac, bo, bc = (x.ffill().tolist() for x in (A.open, A.close, B.open, B.close)); nan = (A.open.isna() | B.open.isna()).tolist()
    cash, sh, who, eq = 1.0, 0.0, None, []
    for i in range(len(ac)):
        if i and not nan[i]:
            want = "A" if on[i - 1] else "B"
            if want != who:
                if who: cash = sh * (ao if who == "A" else bo)[i] * (1 - .001 - .001425 * .6 - .001)
                sh = cash / ((ao if want == "A" else bo)[i] * (1 + .001 + .001425 * .6)); cash = 0.0; who = want
        eq.append(cash + (sh * (ac if who == "A" else bc)[i] if who else 0))
    pk, dd = 0, 0
    for e in eq: pk = max(pk, e); dd = min(dd, e / pk - 1)
    yrs = (pd.Timestamp(IDX[-1]) - pd.Timestamp(IDX[0])).days / 365.25
    return eq[-1] ** (1 / yrs) - 1, dd


chk = {}
def add(k, got, ref): chk[k] = dict(recalc=[round(float(x), 5) for x in got], reported=[round(float(x), 5) for x in ref]); assert abs(got[0] - ref[0]) < 2e-4 and abs(got[1] - ref[1]) < 2e-4, (k, chk[k])
rr = lambda d: (d["全期"]["rule"]["cagr"], d["全期"]["rule"]["mdd"])
add("R0", loop(ON, L0, Z0), rr(P[1]["base"]))
def seg(sets):
    x = ON.copy()
    for a, b in sets: x[(IDX >= a) & (IDX < b)] = ~x[(IDX >= a) & (IDX < b)]
    return x
prev = lambda d: IDX[list(IDX).index(d) - 1]
sg = {s["entry"]: prev(s["exit"]) if s["exit"] != "未結束" else "9999" for s in P[1]["segments"]}
for k in ("best1", "best4"): x = seg([(prev(d), sg[d]) for d in P[1]["E1"][k]["removed"]]); add("E1_" + k, loop(x, L0, Z0), rr(P[1]["E1"][k]))
m8 = P[1]["E5"]["miss8"]["date"]; x = seg([(prev(m8), sg[m8])]); add("E5_miss8", loop(x, L0, Z0), rr(P[1]["E5"]["miss8"]))
eng, _ = S.run_engine(pd.Series(np.where(x, "00631L", "0050"), index=M.index)); mm = S.metrics(eng.pct_change()); add("E5_miss8_正式引擎", (mm["cagr"], mm["mdd"]), rr(P[1]["E5"]["miss8"]))
# E3：每 97 天取一個位移用迴圈重算，對照向量版
D = day_arrays(L0, Z0); sh = list(range(0, N, 97)); g, _, _ = sim(np.stack([np.roll(ON, s) for s in sh]), D); f = fast_metrics(g, IDX); lp = [loop(np.roll(ON, s), L0, Z0) for s in sh]
assert max(abs(a[0] - b) for a, b in zip(lp, f["cagr"])) < 1e-9 and max(abs(a[1] - b) for a, b in zip(lp, f["mdd"])) < 1e-9
chk["E3_每97天取樣30個位移"] = dict(recalc_pct_cagr=float(np.mean([a[0] < lp[0][0] for a in lp])), max_abs_diff=float(max(max(abs(a[0] - b), abs(a[1] - c)) for a, b, c in zip(lp, f["cagr"], f["mdd"]))), n=len(sh))
# E6 主格歸零：不走 delta/rebuild，直接從月報酬手刻
w5, wM = E6.W["W2"][0][0], E6.W["W2"][1][0]; f50, fM, f2 = np.ones(N), np.ones(N), np.ones(N); c50, cM = Z0.close.to_numpy(), M.close.to_numpy(); mo = E6.mon
T5, Tm = E6.F["lag"]["TR"], E6.F["lag"]["PR"]; c2 = L0.close.to_numpy(); cum = cumM = cum2 = 1.0
for i in range(1, N):
    idx = np.flatnonzero(mo == mo[i]); s0 = max(idx[0] - 1, 0); q = []
    for c, T, w in ((c50, T5, w5), (cM, Tm, wM)):
        y = c[idx[-1]] / c[s0] - 1; t = np.prod(np.exp(T[idx])) - 1; ww = np.mean(w[idx]); q.append(((1 + (y - ww * t) / (1 - ww)) / (1 + y)) ** (1 / len(idx)))
    y1 = c50[i] / c50[i - 1]; yy = c2[i] / c2[i - 1]; cum *= q[0]; cumM *= q[1]; cum2 *= (yy + 2 * y1 * (q[0] - 1)) / yy; f50[i], fM[i], f2[i] = cum, cumM, cum2
mk = cM * fM; on, st = np.zeros(N, bool), False
for i in range(N):
    if i >= 199:
        a = mk[i - 199:i + 1].mean(); st = True if mk[i] > a * 1.02 else (False if mk[i] < a * .98 else st)
    on[i] = st
mul = lambda X, f: pd.DataFrame({"open": X.open.to_numpy() * f, "close": X.close.to_numpy() * f}, X.index)
add("E6_W2_month_歸零", loop(on, mul(L0, f2), mul(Z0, f50)), rr(P[6]["cells"]["W2|month|1.0"]))
# ---- 評分表：只算「真的有改到」的格子
base = P[1]["base"]; tab = {}
fam = {"E1 去掉最好k段": P[1]["E1"].items(), "E2 去掉最好/最差天": P[1]["E2"].items(), "E5 漏做/做反": P[1]["E5"].items(), "E6 台積電": P[6]["cells"].items()}
allc = {p: [] for p in PER}
for n, it in fam.items():
    it = [(k, v) for k, v in it if not (n.startswith("E1") and k.startswith("worst"))]
    for p in PER:
        c = [v[p]["fails"] for k, v in it if v[p]["rule"] != base[p]["rule"]]; allc[p] += c; tab[f"{n}|{p}"] = c
for p in PER: tab[f"E 合計|{p}"] = allc[p]
tab["E6 主格(W2,月)|全期"] = [P[6]["cells"][f"W2|month|{k}"]["全期"]["fails"] for k in (.5, 1.0)]; tab["E6 主格(W2,月)|2022-26"] = [P[6]["cells"][f"W2|month|{k}"]["2022-26"]["fails"] for k in (.5, 1.0)]; tab["E6 主格(W2,月)|2015-21"] = [P[6]["cells"][f"W2|month|{k}"]["2015-21"]["fails"] for k in (.5, 1.0)]
G = {k: dict(cells=len(c), **{f: dict(fail=sum(x[f] for x in c), share=round(sum(x[f] for x in c) / len(c), 3), grade=S.grade(sum(x[f] for x in c) / len(c))) for f in c[0]}) for k, c in tab.items() if c}
worst = {f"{p}|{m}": min(((v[p]["rule"][m] - (v[p]["b0050"][m]), n, k, v[p]["rule"][m], v[p]["b0050"][m]) for n, it in fam.items() for k, v in it if not (n[:2] == "E1" and k[:5] == "worst")), key=lambda x: x[0]) for p in PER for m in ("cagr", "sharpe", "mdd")}
dump_ = dict(note="E 族彙總；百分位＝亂擺比 R0 差的比例；報酬為還原價含成本；E6 為估計值", grades=G, worst=worst, verify=chk, segments_E1_E2_E5=P[1], permutation_E3_E4=P[2], edge_bias_check=P[3], tsmc_E6=P[6])
(OUT / "famE.json").write_text(json.dumps(dump_, ensure_ascii=False, indent=1, default=float))
print(json.dumps(chk, ensure_ascii=False, indent=0))
for k, v in G.items(): print(k, v["cells"], *[f"{f}:{v[f]['fail']}({v[f]['grade']})" for f in ("F1_return", "F2_sharpe", "F3_crash", "F4_timing")])
for k, v in worst.items(): print(k, v)
