"""計分（代號 lock_ai…）。規則見 SPEC4.md；判定標準在交卷前寫死。輸出只有彙總數字。用法：ai_score.py <db> <root> <out> ，要讀 EXTRA/ai_key.npz。"""
import glob, json, os, sys
import numpy as np, pandas as pd
R4 = sys.argv[2] + "/research_flip/r4/"
z = np.load(os.environ["EXTRA"] + "/ai_key.npz")
F6, F1 = .001425 * .6, .001425
COST = {"c2": (F6 + .001, F6 + .004), "slip2": (F6 + .002, F6 + .005), "full": (F1 + .001, F1 + .004)}
net = lambda g, c="c2": (1 + g) * (1 - COST[c][1]) / (1 + COST[c][0]) - 1  # noqa: E731
LET = "ABCDEFGHIJ"
ID = {q: i for i, q in enumerate(z["id"])}
order = {q: d for q, d in zip(z["id"], z["date"])}
rng = np.random.default_rng(11)
P2 = lambda x, n=3: None if x is None or not np.isfinite(x) else round(100 * float(x), n)  # noqa: E731


def gross(i, c):
    """第 i 天挑 c：毛報酬；沒挑或收盤鎖漲停買不到＝nan。"""
    if c == "none":
        return np.nan
    j = LET.index(c)
    return z["raw"][i, j] if z["fill"][i, j] else np.nan


def ser(g, c="c2"):
    return np.nan_to_num(net(np.asarray(g, float), c), nan=0.)


def stat(g, dates):
    o = np.argsort(dates)
    g = np.asarray(g, float)[o]
    x = net(g)[np.isfinite(g)]
    r = {"days": len(g), "trades": len(x)}
    if len(x) == 0:
        return r
    r.update(per_trade=P2(x.mean()), gross_per_trade=P2(g[np.isfinite(g)].mean()), win=P2((x > 0).mean(), 1), avg_win=P2(x[x > 0].mean()), avg_loss=P2(x[x <= 0].mean()), t_trade=round(float(x.mean() / x.std(ddof=1) * len(x) ** .5), 2))
    for c in COST:
        s = ser(g, c)
        k = np.cumprod(1 + s)
        r[c] = {"day_mean": P2(s.mean(), 4), "total": P2(k[-1] - 1, 1), "mdd": P2((k / np.maximum(np.maximum.accumulate(k), 1) - 1).min(), 1)}
    r["day_sd"] = P2(ser(g).std())
    return r


def diff(a, b, B=20000):
    """每天差的平均；單邊 p＝抽樣裡差 ≤ 0 的比例（測試一每兩天取一天、批與批獨立，用逐日抽樣；另外給一段 5 天的）。"""
    d = a - b
    n = len(d)
    m = d[rng.integers(0, n, (B, n))].mean(1)
    st = rng.integers(0, n, (B, -(-n // 5)))
    m5 = d[((st[:, :, None] + np.arange(5)) % n).reshape(B, -1)[:, :n]].mean(1)
    return {"day_diff": P2(d.mean(), 4), "se": P2(d.std(ddof=1) / n ** .5, 4), "p": round(float((m <= 0).mean()), 4), "p_block5": round(float((m5 <= 0).mean()), 4), "ci90": [P2(np.quantile(m, .05)), P2(np.quantile(m, .95))]}


def rand(i, on, a, B=10000):
    """同一張名單隨便挑：on＝模型有出手的天才挑。"""
    i = np.asarray(i)
    G = np.where(z["fill"][i], z["raw"][i], np.nan)
    S = ser(G)
    s = np.zeros(B)
    for t in np.where(on)[0]:
        s += S[t][rng.integers(0, 10, B)]
    s /= len(i)
    return {"random_mean": P2(s.mean(), 4), "random_p95": P2(np.quantile(s, .95), 4), "beats_pct": round(100 * float((s < a.mean()).mean()), 1)}


def grade(A, tag):
    """A：{題號: 答案}。題號 N… 對到 R…。"""
    qs = sorted(A, key=lambda q: order["R" + q[1:] if q[0] == "N" else q])
    i = np.array([ID["R" + q[1:] if q[0] == "N" else q] for q in qs])
    dt = z["date"][i]
    g = {"ai": np.array([gross(k, A[q]["pick"]) for k, q in zip(i, qs)]), "ai_forced": np.array([gross(k, A[q]["forced"]) for k, q in zip(i, qs)]), "live": z["v0raw"][i], "vote": z["bagraw"][i]}
    on = np.array([A[q]["pick"] != "none" for q in qs])
    o = {"days": len(i), "stats": {k: stat(v, dt) for k, v in g.items()}}
    e = z["etf"][i]
    o["0050_close_to_close"] = {"day_mean": P2(np.nanmean(e), 4), "total": P2(np.prod(1 + np.nan_to_num(e)) - 1, 1)}
    o["list_avg_gross"], o["list_avg_net"] = P2(np.nanmean(np.where(z["fill"][i], z["raw"][i], np.nan))), P2(np.nanmean(ser(np.where(z["fill"][i], z["raw"][i], np.nan))))
    S = {k: ser(v) for k, v in g.items()}
    o["vs_live"] = {k: diff(S[k], S["live"]) for k in ("ai", "ai_forced", "vote")}
    o["vs_vote"] = {k: diff(S[k], S["vote"]) for k in ("ai", "ai_forced")}
    o["vs_live_slip2_day_diff"] = P2((ser(g["ai"], "slip2") - ser(g["live"], "slip2")).mean(), 4)
    o["random"] = {"ai": rand(i, on, S["ai"]), "ai_forced": rand(i, np.ones(len(i), bool), S["ai_forced"]), "live_picks": rand(i, z["v0"][i] >= 0, S["live"])}
    L = np.array([a and z["rows"][k, LET.index(A[q]["pick"])] == z["v0"][k] for a, k, q in zip(on, i, qs)])
    o["same_pick_as_live_pct"] = P2(L.sum() / max((on & (z["v0"][i] >= 0)).sum(), 1), 1)
    y = np.array([d[:4] for d in dt])
    o["by_year"] = {v: {k: P2(np.prod(1 + S[k][y == v]) - 1, 1) for k in S} | {"days": int((y == v).sum())} for v in np.unique(y)}
    # 不買的判斷準不準：沒出手的日子，forced 那檔扣成本後
    o["skipped_days_forced_net"] = P2(ser(g["ai_forced"])[~on].mean()) if (~on).any() else None
    es, tr = [], []
    for k, q in zip(i, qs):
        for t in A[q]["top3"]:
            v = gross(k, t["c"])
            try:
                es.append(float(str(t["est"]).strip("%+ ")))
                tr.append(100 * v)
            except ValueError:
                pass
    es, tr = np.array(es[:len(tr)]), np.array(tr)
    m = np.isfinite(tr)
    o["est_vs_real"] = {"n": int(m.sum()), "est_mean": round(float(es[m].mean()), 3), "real_mean": round(float(tr[m].mean()), 3), "corr": round(float(np.corrcoef(es[m], tr[m])[0, 1]), 3)}
    print(tag, json.dumps({k: {a: b for a, b in v.items() if a in ("trades", "per_trade", "win", "t_trade")} for k, v in o["stats"].items()}), o["vs_live"]["ai"], o["random"]["ai"], flush=True)
    return o, S, i, qs


def load(p):
    A = {}
    for f in sorted(glob.glob(R4 + "ans/" + p)):
        a = json.load(open(f))
        for x in (a if isinstance(a, list) else [a]):
            assert x["q"] not in A
            A[x["q"]] = x
    return A


H = load("h*.json")
assert len(H) == sum(q[0] == "H" for q in ID)
R = {}
R["test1"], S, i, qs = grade(H, "測試一")
# 拿掉可能認得出來的日子（看結果前寫的規則）
flag = {"H249", "H276", "H132", "H272"}
nd = pd.to_datetime(pd.Series(z["date"]))
con = __import__("sqlite3").connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
tx = pd.read_sql("SELECT date, close FROM prices WHERE stock_id='TAIEX' AND close > 0 ORDER BY date", con).set_index("date").close
r = tx.pct_change().abs()
gap = pd.Series((pd.to_datetime(tx.index[1:]) - pd.to_datetime(tx.index[:-1])).days, tx.index[:-1])
clean = {q: a for q, a in H.items() if q not in flag and r.get(order[q], 0) <= .04 and gap.get(order[q], 1) <= 4}
R["test1_clean"] = grade(clean, "測試一（拿掉認得出來的）")[0]
# 重複
xs = {r_: load(f"x{r_}?.json") for r_ in (2, 3)}
xs[1] = {q: H[q] for q in xs[2]}
rep = {f"run{r_}": grade(a, f"重複{r_}")[0] for r_, a in sorted(xs.items())}
R["repeat"] = {k: {"stats": v["stats"]["ai"], "vs_live": v["vs_live"]["ai"], "forced_vs_live": v["vs_live"]["ai_forced"]} for k, v in rep.items()}
q0 = list(xs[1])
pr = [(1, 2), (1, 3), (2, 3)]
R["repeat"]["agree"] = {"pick_same_pct": round(100 * float(np.mean([xs[a][q]["pick"] == xs[b][q]["pick"] for a, b in pr for q in q0])), 1), "forced_same_pct": round(100 * float(np.mean([xs[a][q]["forced"] == xs[b][q]["forced"] for a, b in pr for q in q0])), 1),
                        "buy_or_not_same_pct": round(100 * float(np.mean([(xs[a][q]["pick"] == "none") == (xs[b][q]["pick"] == "none") for a, b in pr for q in q0])), 1)}
# 認得出來嗎
ga = load("g?.json")
mm = lambda s: int(s[:4]) * 12 + int(s[5:7])  # noqa: E731
dm = np.array([mm(a["ym"]) - mm(order[q]) for q, a in ga.items()])
nm = [(str(n["id"]) == str(z["sid"][ID[q], LET.index(n["c"])]), n.get("sure", 0)) for q, a in ga.items() for n in a["names"]]
R["guess"] = {"n": len(ga), "month_exact": int((dm == 0).sum()), "month_within1": int((np.abs(dm) <= 1).sum()), "year_right": int(sum(a["ym"][:4] == order[q][:4] for q, a in ga.items())), "names_n": len(nm), "names_right": int(sum(a for a, _ in nm)), "names_right_sure60": [int(sum(a for a, s in nm if s >= 60)), sum(s >= 60 for _, s in nm)]}
hit = {q for q, a in ga.items() if abs(mm(a["ym"]) - mm(order[q])) <= 1}
k = {q: j for j, q in enumerate(qs)}
R["guess"]["ai_minus_live_day"] = {n: P2(np.mean([S["ai"][k[q]] - S["live"][k[q]] for q in s])) if s else None for n, s in (("hit", hit), ("miss", set(ga) - hit))}
for t, p in (("test2_masked", "r*.json"), ("test2_news", "n*.json")):
    a = load(p)
    if a:
        R[t] = grade(a, t)[0]
t = R["test1"]
c = {"beats_live_p05": t["vs_live"]["ai"]["p"] < .05 and t["vs_live"]["ai"]["day_diff"] > 0, "per_trade_pos": t["stats"]["ai"]["per_trade"] > 0, "beats_random95": t["random"]["ai"]["beats_pct"] >= 95,
     "slip2_not_worse": t["vs_live_slip2_day_diff"] >= 0, "repeat_same_sign": all(R["repeat"][f"run{r_}"]["vs_live"]["day_diff"] > 0 for r_ in (2, 3))}
R["criteria"] = c
R["verdict"] = "better" if all(c.values()) else "worth_tracking" if c["beats_random95"] and t["vs_live"]["ai"]["day_diff"] >= 0 else "not_better"
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump(R, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
print(R["criteria"], R["verdict"])
