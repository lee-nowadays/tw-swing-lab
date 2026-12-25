"""F 族自我核對：不用 stresslib／famF 的模擬函式，直接讀原始檔、逐日用股數和現金記帳重算幾個數字。"""
import csv, gzip, json, datetime as dt
from pathlib import Path
D = "/home/claude/data/"
px = {}
for r in csv.DictReader(gzip.open(D + "etf.csv.gz", "rt")):
    if r["ticker"] in ("SPY", "QQQ", "SMH"):
        px.setdefault(r["ticker"], []).append((r["date"], float(r["open"]), float(r["close"]), float(r["adj_close"])))
rf = [(r["date"], float(r["dtb3"]) / 100) for r in csv.DictReader(gzip.open(D + "rates.csv.gz", "rt"))]
BUY, SELL = .001 + .001425 * .6, .001 + .001425 * .6 + .001


def run(t, band, lev, start_i=199, end=None):
    p = sorted(px[t]); n = len(p); f = [x[3] / x[2] for x in p]
    o1 = [x[1] * a for x, a in zip(p, f)]; c1 = [x[3] for x in p]; raw = [x[2] for x in p]
    j, cur, o2, c2 = 0, rf[0][1], [100.], [100.]
    for i in range(n):
        while j < len(rf) and rf[j][0] <= p[i][0]:
            cur = rf[j][1]; j += 1
        if i:
            o2.append(c2[-1] * (1 + 2 * (o1[i] / c1[i - 1] - 1))); c2.append(c2[-1] * (1 + 2 * (c1[i] / c1[i - 1] - 1) - .01 / 252 - cur / 252))
    HI = (o2, c2) if lev == 2 else (o1, c1); LO = (o1, c1) if lev == 2 else None
    state = False; cash, sh, what = 1., 0., None; eq = []
    for i in range(n):
        want = "H" if state else "L"
        if i >= 1 and what != want:  # 開盤換
            if what == "H" or (what == "L" and LO):
                cash = sh * (HI if what == "H" else LO)[0][i] * (1 - SELL); sh = 0.
            if want == "H" or LO:
                sh = cash / ((HI if want == "H" else LO)[0][i] * (1 + BUY)); cash = 0.
            what = want
        eq.append(cash + (sh * (HI if what == "H" else LO)[1][i] if sh else 0.))
        if i >= 199:
            ma = sum(raw[i - 199:i + 1]) / 200
            state = True if raw[i] > ma * (1 + band) else False if raw[i] < ma * (1 - band) else state
    return [x[0] for x in p], eq, c1


def stat(d, e, a, b):
    y = (dt.date.fromisoformat(d[b]) - dt.date.fromisoformat(d[a])).days / 365.25; pk = m = 0
    for x in e[a:b + 1]:
        pk = max(pk, x); m = min(m, x / pk - 1)
    return round((e[b] / e[a]) ** (1 / y) - 1, 4), round(m, 4)


J = json.load(open(Path(__file__).parent / "out" / "famF.json")); g = lambda c, k="rule": (c[k]["cagr"], c[k]["mdd"])
d, e, c = run("SPY", .02, 2); print("SPY R0 全期", stat(d, e, 199, len(d) - 1), g(J["R0"]["full"]["by_ticker"]["SPY"]))
d, e, c = run("QQQ", .02, 2); print("QQQ R0 全期", stat(d, e, 199, len(d) - 1), g(J["R0"]["full"]["by_ticker"]["QQQ"])); a = next(i for i, x in enumerate(d) if x >= "2000-03-01") - 1; b = max(i for i, x in enumerate(d) if x <= "2002-10-31")
print("QQQ R0 2000-02", stat(d, e, a, b), g(J["R0"]["periods"]["2000-03~2002-10"]["by_ticker"]["QQQ"]))
d, e, c = run("QQQ", .01, 1); print("QQQ R3 1%", stat(d, e, 199, len(d) - 1), g(J["F4"]["key"]["QQQ"]["網站實際_緩衝1%"]["base|cash0"]["full"])); print("QQQ 1倍", stat(d, c, 199, len(d) - 1))
d, e, c = run("QQQ", 0, 1); print("QQQ R3 0%", stat(d, e, 199, len(d) - 1), g(J["F4"]["key"]["QQQ"]["R3登記_緩衝0"]["base|cash0"]["full"]))
w = J["R0"]["windows"]["worst_vs_hold"]; d, e, c = run("SMH", .02, 2); a = next(i for i, x in enumerate(d) if x >= w["start"]) - 1; b = d.index(w["end"]); print("SMH 最差窗", stat(d, e, a, b), g(w))
