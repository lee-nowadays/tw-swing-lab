"""看到六關結果後才加的檢查（只會讓結論更嚴，不拿來挑新版本）→ results_posthoc.json。用法：python posthoc.py grid｜boot｜misc｜ends"""
import json
import sys

from lib import *  # noqa: F403

OUT = Path(__file__).parent
T, A2, A1 = tw_data(); n0 = len(T); z = np.zeros(n0); one = np.ones(n0, bool)
OFF = {"R0": ((1, 0), (0, 1)), "P2": ((.5, .5), (0, .5)), "P3": ((1, 0), (0, 0))}


def sw(T, k, n=200, b=.02):
    s = S(T, n, b); on, off = OFF[k]
    return pack(np.where(s, on[0], off[0]), np.where(s, on[1], off[1]), ~np.isnan(ma(T, n)))


def save(k, v):
    json.dump(v, open(OUT / f"results_posthoc_{k}.json", "w"), ensure_ascii=False, indent=1)


def grid():
    """均線天數 50～300 × 緩衝 0～5% 共 66 格：P2 和同一格的 R0 比（登記的鄰近設定只動比例，沒動均線）。"""
    rows = []; r1 = simulate(pack(z, z + 1, one), A2, A1)[0]
    for n in range(50, 301, 25):
        for b in range(6):
            a, c = (simulate(sw(T, k, n, b / 100), A2, A1)[0] for k in ("R0", "P2"))
            fr = {"x": [(w, mix(a, r1, w, .0047)) for w in (0, .2, .4, .6, .8, 1)], "y": [(w, mix(a, None, w, .0024)) for w in (0, .2, .4, .6, .8, 1)]}
            m, q = metrics(a), metrics(c)
            rows.append({"n": n, "b": b, "R0": [m["cagr"], m["mdd"]], "P2": [q["cagr"], q["mdd"]], "edge": q["cagr"] - at_same_mdd(fr, q["mdd"]),
                         "val_edge": metrics(cut(c, "2022-01-01"))["cagr"] - at_same_mdd(fr, metrics(cut(c, "2022-01-01"))["mdd"], "2022-01-01")})
    save("grid", rows)
    d = pd.DataFrame(rows); s = np.array([p[1] - r[1] for p, r in zip(d.P2, d.R0)]); c = np.array([p[0] - r[0] for p, r in zip(d.P2, d.R0)])
    print(len(d), "跌幅淺", np.percentile(s, [0, 25, 50, 75, 100]).round(3), "≥10點", (s >= .1).mean().round(2), "年化差", np.percentile(c, [0, 50, 100]).round(3),
          "edge", np.percentile(d.edge, [0, 10, 25, 50, 75, 100]).round(3), "edge≥1點", (d.edge >= .01).mean().round(2), "P2 年化中位", np.median([p[0] for p in d.P2]).round(3),
          "跌幅中位", np.median([p[1] for p in d.P2]).round(3), "P2 贏 0050", np.mean([p[0] > .1836 for p in d.P2]).round(2))


def boot(N=2000, L=60, years=10):
    """定常區塊重抽三檔同一天的報酬，10 年 2,000 條。均線用重抽出來的加權重算（前面接 300 天暖機，不算績效）。"""
    rng = np.random.default_rng(20261225); H = 300 + years * 245
    t = T.pct_change().to_numpy()[1:]; X = {}
    for k, A in (("a2", A2), ("a1", A1)):
        c = A["close"].to_numpy(); o = A["open"].to_numpy(); X[k] = c[1:] / c[:-1] - 1; X[k + "o"] = np.where(np.isnan(o[1:]), 0, o[1:] / c[:-1] - 1)
    m = len(t); out = []; ix = pd.date_range("2000-01-03", periods=H + 1, freq=pd.offsets.CustomBusinessDay()).strftime("%Y-%m-%d")
    for _ in range(N):
        new = rng.random(H) < 1 / L; st = rng.integers(0, m, H); j = np.empty(H, int); cur = 0
        for i in range(H): cur = st[i] if new[i] or i == 0 else (cur + 1) % m; j[i] = cur
        f = lambda r: np.r_[1.0, np.cumprod(1 + r[j])]  # noqa: E731
        TT = pd.Series(f(t), index=ix); s = S(TT, 200, .02)[300:]; row = []
        cc = {k: f(X[k])[300:] for k in ("a2", "a1")}; oo = {k: np.r_[1.0, (f(X[k])[:-1] * (1 + X[k + "o"][j]))][300:] for k in ("a2", "a1")}
        AA = {k: pd.DataFrame({"open": oo[k], "close": cc[k]}, index=ix[300:]) for k in cc}
        for on, off in (OFF["R0"], OFF["P2"], ((0, 1), (0, 1))):
            W = np.column_stack([np.where(s, on[0], off[0]), np.where(s, on[1], off[1])]).astype(float)
            q = metrics(simulate(W, AA["a2"], AA["a1"])[0]); row += [q["cagr"], q["mdd"]]
        out.append(row)
    a = np.array(out); r = {"N": N, "P2比R0淺": float((a[:, 3] > a[:, 1]).mean()), "P2比R0淺10點以上": float((a[:, 3] - a[:, 1] >= .1).mean()),
         "跌幅差中位": float(np.median(a[:, 3] - a[:, 1])), "年化差中位": float(np.median(a[:, 2] - a[:, 0])), "年化差5_95": np.percentile(a[:, 2] - a[:, 0], [5, 95]).tolist(),
         "跌超過一半 R0/P2/0050": [(a[:, k] < -.5).mean().item() for k in (1, 3, 5)], "年化中位 R0/P2/0050": [np.median(a[:, k]).item() for k in (0, 2, 4)],
         "跌幅中位 R0/P2/0050": [np.median(a[:, k]).item() for k in (1, 3, 5)], "P2年化贏0050": float((a[:, 2] > a[:, 4]).mean())}
    save("boot", r); print(json.dumps(r, ensure_ascii=False, indent=1))


def misc():
    res = {}
    rR, rP, r1, rq = (simulate(W, A2, A1)[0] for W in (sw(T, "R0"), sw(T, "P2"), pack(z, z + 1, one), sw(T, "P3")))
    eq = lambda r: (1 + r).cumprod()  # noqa: E731
    res["final_multiple"] = {k: float(eq(r).iloc[-1]) for k, r in (("R0", rR), ("P2", rP), ("0050", r1))}
    res["years"] = {k: {y: float((1 + g).prod() - 1) for y, g in r.groupby(r.index.str[:4])} for k, r in (("R0", rR), ("P2", rP), ("0050", r1))}
    # 同樣平均比例、不看訊號（分開「少槓桿」和「抓時機」）
    s = S(T, 200, .02); p = float(np.r_[False, s[:-1]].mean()); W = np.tile([.5 * p, .5], (n0, 1))
    # 每月調回、沒有 5 點門檻的差別很小，照同一個模擬器
    f = simulate(W, A2, A1)[0]; res["同平均比例固定不動"] = {"w2": .5 * p, **metrics(f), "val": metrics(cut(f, "2022-01-01")), "from2016": metrics(simulate(W, A2, A1, start=int(np.searchsorted(T.index, "2016-01-01")))[0])}
    # 換任何終點、任何一段 3 年
    ends = [d for d in T.index if d > "2018"][::21]; e = []
    for d in ends:
        a, b, c = (metrics(cut(r, None, d)) for r in (rR, rP, r1)); e.append([d, b["mdd"] - a["mdd"], b["cagr"] - a["cagr"], b["cagr"] - c["cagr"]])
    res["ends"] = {"n": len(e), "mdd_diff_min_med": [min(x[1] for x in e), float(np.median([x[1] for x in e]))], "beat0050": sum(x[3] > 0 for x in e) / len(e), "cagr_diff_range": [min(x[2] for x in e), max(x[2] for x in e)]}
    w = []
    for i in range(0, n0 - 735, 21):
        a, b, c = (metrics(r.iloc[i:i + 736].where(lambda x: np.arange(len(x)) > 0, 0.0)) for r in (rR, rP, r1)); w.append([b["mdd"] - a["mdd"], b["cagr"] - a["cagr"], b["cagr"] - c["cagr"]])
    w = np.array(w); res["3y"] = {"n": len(w), "shallower": float((w[:, 0] > 0).mean()), "mdd_diff_med": float(np.median(w[:, 0])), "less_return": float((w[:, 1] < 0).mean()), "beat0050": float((w[:, 2] > 0).mean())}
    save("misc", res); print(json.dumps(res, ensure_ascii=False)[:3000])


def ends():
    """結束日換成 2019-04 起每個月底，台股全期那幾關（1 最大跌幅、2 年化、3 全期、6 套牢）有幾個月同時過。"""
    rR, rP, r1 = (simulate(W, A2, A1)[0] for W in (sw(T, "R0"), sw(T, "P2"), pack(z, z + 1, one))); fr = frontier(rR, r1); ok = []
    late = pd.Series(T.index[T.index >= "2019-04"]); L = late.groupby(late.str[:7]).last().tolist()
    for e in L:
        a, b, c = (metrics(cut(r, None, e)) for r in (rR, rP, r1))
        if b["mdd"] - a["mdd"] >= .1 and b["cagr"] - a["cagr"] >= -.06 and b["cagr"] > c["cagr"] and b["underwater_days"] <= a["underwater_days"] \
                and b["cagr"] - at_same_mdd(fr, b["mdd"], None, e) >= .01: ok.append(e)
    save("ends", {"n": len(L), "pass": len(ok), "which": ok}); print(len(L), len(ok))


{"grid": grid, "boot": boot, "misc": misc, "ends": ends}[sys.argv[1]]()
