"""famA 的獨立驗算：直接讀原始 csv，自己還原、自己逐日算錢（不用 stresslib、不用 famA 的函式）；另用正式引擎對兩格、用逐一組合的寫法重算 PBO。"""
import json, math, sys
from itertools import combinations
from pathlib import Path
import numpy as np, pandas as pd
sys.dont_write_bytecode = True
HERE = Path(__file__).parent; D = Path("/home/claude/data")
J = json.loads((HERE / "out/famA.json").read_text())
p = pd.read_csv(D / "prices.csv", dtype={"stock_id": str}); a = pd.read_csv(D / "corporate_actions.csv", dtype={"stock_id": str})
days = sorted(p[p.stock_id == "TAIEX"].date); tw = p[p.stock_id == "TAIEX"].set_index("date").close.to_dict()


def series(s):  # {日期:(還原開, 還原收)}；停牌日不在字典裡
    ev = [(r.date, r.after_price / r.before_price) for r in a[a.stock_id == s].itertuples()]
    return {r.date: tuple(x * math.prod(k for d, k in ev if d > r.date) for x in (r.open, r.close)) for r in p[(p.stock_id == s) & (p.volume > 0)].itertuples()}


S = {s: series(s) for s in ("0050", "00631L")}
FEE = .001425 * .6; BUY = 1 + .001 + FEE; SELL = 1 - .001 - FEE - .001


def signal(px, n, b):
    st, out = "0050", []
    for i in range(len(px)):
        if i >= n - 1:
            m = sum(px[i - n + 1:i + 1]) / n
            st = "00631L" if px[i] > m * (1 + b) else "0050" if px[i] < m * (1 - b) else st
        out.append(st)
    return out


def nav(want, i0=0):
    cash, sh, h, last, eq, tr = 1.0, 0.0, None, {}, [1.0], []
    for i in range(i0, len(days)):
        d = days[i]
        if i > i0 and want[i - 1] != h and all(d in S[s] for s in S):
            if h: cash = sh * S[h][d][0] * SELL
            h = want[i - 1]; sh = cash / S[h][d][0] / BUY; tr.append(d)
        for s in S:
            if d in S[s]: last[s] = S[s][d][1]
        if i > i0: eq.append(sh * last[h] if h else cash)
    return np.array(eq), tr


def stat(eq, d0, d1):
    y = (pd.Timestamp(d1) - pd.Timestamp(d0)).days / 365.25; r = eq[1:] / eq[:-1] - 1
    return (eq[-1] / eq[0]) ** (1 / y) - 1, (eq / np.maximum.accumulate(eq) - 1).min(), r.mean() / r.std(ddof=1) * 250 ** .5


tx = [tw[d] for d in days]; c5, l = [], None
for d in days: l = S["0050"].get(d, (0, l))[1]; c5.append(l)
j21 = max(i for i, d in enumerate(days) if d < "2022")
for name, px, n, b, key in (("R0", tx, 200, .02, "A1:n200_b2%"), ("最深一格", tx, 250, .05, "A1:n250_b5%"), ("報酬最差", tx, 50, 0, "A1:n50_b0%"), ("0050 還原價訊號", c5, 200, .02, "A4:0050adj_n200")):
    e, tr = nav(signal(px, n, b))
    for per, x, y in (("full", 0, len(days) - 1), ("2015-21", 0, j21), ("2022-26", j21, len(days) - 1)):
        m = stat(e[x:y + 1], days[x], days[y]); g = J["cells"][per][key]
        print(name, per, "驗算 %.4f %.4f %.3f" % m, "| famA %.4f %.4f %.3f" % (g["cagr"], g["mdd"], g["sharpe"]), "換手", len(tr), g["trades"] if per == "full" else "")
# 共同起點（第 300 天）R0 與手寫每月調回的固定比例
k = 299; sg = signal(tx, 200, .02); e, tr = nav(sg, k); q = j21 - k; w = np.mean([s == "00631L" for s in sg[k:j21]])
v = np.array([w, 1 - w]); eqm = [1.0]; lc = lambda s, i: next(S[s][days[z]][1] for z in range(i, -1, -1) if days[z] in S[s])
for i in range(k + 1, j21 + 1):
    v = v * np.array([lc(s, i) / lc(s, i - 1) for s in ("00631L", "0050")])
    if i < j21 and days[i + 1][:7] != days[i][:7]:
        t = v.sum(); t -= abs(v[0] - w * t) * ((BUY - 1) + (1 - SELL)); v = np.array([w, 1 - w]) * t
    eqm.append(v.sum())
g = J["common_start"]["A1_heatmap"]["2015-21"]; x, y = g["rows_n"].index(200), g["cols_band"].index(.02)
print("共同起點 2015-21 R0 / 固定比例", "驗算 %.4f %.4f" % (stat(e[:q + 1], days[k], days[j21])[0], stat(np.array(eqm), days[k], days[j21])[0]), "| famA %.4f %.4f" % (g["cagr"][x][y], g["cagr"][x][y] - g["excess_mix"][x][y]))
# 正式引擎 + PBO（逐一組合，直接用每日報酬算夏普，不用區段加總）
sys.path.insert(0, str(HERE)); import famA as F; from stresslib import run_engine, metrics  # noqa: E402,E702
for kw, key in ((dict(), "A1:n200_b2%"), (dict(n=100, up=.04, dn=.04), "A1:n100_b4%")):
    e, _ = run_engine(pd.Series(np.where(F.sig(F.SRC, **kw), "00631L", "0050"), index=F.P.dates), capital=500_000); m = metrics(e.pct_change())
    print("引擎", key, "%.4f %.4f" % (m["cagr"], m["mdd"]), "| famA %.4f %.4f" % (J["cells"]["full"][key]["cagr"], J["cells"]["full"][key]["mdd"]))
from scipy.stats import rankdata  # noqa: E402
R = np.array([F.simulate(kw, None, F.SRC, F.L2, F.L1)[0].to_numpy()[1:] for f, _, kw, _ in F.cells() if f == "A1"]).T; B = np.array_split(np.arange(len(R)), 16)
bad = {"sharpe": 0, "cagr": 0}; tot = 0
for c in combinations(range(16), 8):
    a_ = np.concatenate([B[z] for z in c]); b_ = np.concatenate([B[z] for z in range(16) if z not in c]); tot += 1
    for kind, f in (("sharpe", lambda z: z.mean(0) / z.std(0)), ("cagr", lambda z: np.log1p(z).sum(0))):
        if kind == "cagr" or tot % 10 == 0:
            bad[kind] += rankdata(f(R[b_]))[np.argmax(f(R[a_]))] / 67 <= .5
print("PBO 驗算 cagr %.4f（全部組合） sharpe %.4f（每 10 個抽 1）" % (bad["cagr"] / tot, bad["sharpe"] / (tot // 10)), "| famA", J["A7_cscv"]["full"]["cagr"]["PBO"], J["A7_cscv"]["full"]["sharpe"]["PBO"])
