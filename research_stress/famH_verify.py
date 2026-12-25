"""自己驗一次：關鍵數字用另一種寫法重算（不用 stresslib 的 switch_curve／metrics、不用 repo 的 on_signal）。"""
import csv, json, math, sys
from collections import defaultdict
from datetime import date
D = "/home/claude/data/"
px = defaultdict(dict)
for r in csv.DictReader(open(D + "prices.csv")):
    px[r["stock_id"]][r["date"]] = (float(r["open"]), float(r["close"]))
act = defaultdict(list)
for r in csv.DictReader(open(D + "corporate_actions.csv")):
    act[r["stock_id"]].append((r["date"], float(r["after_price"]) / float(r["before_price"])))
days = sorted(px["TAIEX"]); T = [px["TAIEX"][d][1] for d in days]
def on_sig(T, n=200, b=.02):
    s, out = False, []
    for i in range(len(T)):
        if i >= n - 1:
            m = sum(T[i - n + 1:i + 1]) / n
            if T[i] > m * (1 + b): s = True
            elif T[i] < m * (1 - b): s = False
        out.append(s)
    return out
def run(on, lag=1, how="open", a=None, z=None):
    """實際股數帳本：用未還原價、除息日把配息換成更多股（再投入），分割調股數。"""
    v, held, sh, cash, hist, n = 0, None, 0.0, 1.0, [], 0
    last = {}
    for i, d in enumerate(days):
        if held:
            for dd, q in act[held]:
                if dd == d: sh /= q
        j = i - lag
        w = None if j < 0 else ("00631L" if on[j] else "0050")
        if w and w != held and d in px["0050"] and d in px["00631L"]:
            k = 0 if how == "open" else 1
            if held: cash = sh * px[held][d][k] * (1 - .001 - .001425 * .6 - .001)
            sh = cash / (px[w][d][k] * (1 + .001 + .001425 * .6)); held = w; n += 1
        if held:
            if d in px[held]: last[held] = px[held][d][1]; v = sh * last[held]
            # 停牌日：照前一天
        else: v = cash
        hist.append((d, v))
    return hist, n
def stat(h, a="2015-01-05", z="9999"):
    i0 = max(0, next(i for i, x in enumerate(h) if x[0] >= a) - 1); h = [x for x in h[i0:] if x[0] <= z]
    y = (date.fromisoformat(h[-1][0]) - date.fromisoformat(h[0][0])).days / 365.25; pk = dd = 0
    for _, v in h: pk = max(pk, v); dd = min(dd, v / pk - 1)
    return round((h[-1][1] / h[0][1]) ** (1 / y) - 1, 5), round(dd, 5)
on = on_sig(T); out = {}
for nm, lag, how in (("隔天開盤", 1, "open"), ("隔天收盤", 1, "close"), ("晚一天開盤", 2, "open"), ("當天收盤", 0, "close")):
    h, n = run(on, lag, how); out[nm] = {"全期": stat(h), "2015–21": stat(h, z="2021-12-31"), "2022–26": stat(h, a="2022-01-01"), "次": n}
# 200 日線±2% 在 88 條裡的樣本內／外名次另算 3 條來對：200/1%、20×60 交叉
for nm, o in (("200日±1%", on_sig(T, 200, .01)), ("120日±2%", on_sig(T, 120, .02))):
    h, n = run(o); out[nm] = {"2015–21": stat(h, z="2021-12-31"), "2022–26": stat(h, a="2022-01-01")}
print(json.dumps(out, ensure_ascii=False, indent=0)); json.dump(out, open("/home/claude/scratch/famH/verify.json", "w"), ensure_ascii=False)
