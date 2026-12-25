"""G2 彙總與 G3（拿掉最賺的幾筆、隨機漏訊號）。用法：famG_3.py summary｜g3｜skip｜extra"""
import json
import pickle
import sys

import numpy as np
import pandas as pd

import famG_core as G
import stresslib as S
from twswing.sim.engine import LEGACY_FIXES

J = lambda o, f: json.dump(o, open(f"{G.SCR}/{f}", "w"), ensure_ascii=False, indent=1, default=float)
KEYS = ("F1_return", "F2_sharpe", "F3_crash")


def bench():
    b, _ = pickle.load(open(f"{G.SCR}/bench.pkl", "rb"))
    return {k: {n: S.metrics(S.cut(b[k], *w)) for n, w in G.PERIODS.items()} for k in ("SPY", "池250等權")}, b


def gr(cells):
    return {k: dict(fail=int(sum(c[k] for c in cells)), n=len(cells), share=round(float(np.mean([c[k] for c in cells])), 3), grade=S.grade(float(np.mean([c[k] for c in cells])))) for k in KEYS}


def summary():
    B, _ = bench(); rows = sum((pickle.load(open(f"{G.SCR}/grid{i}.pkl", "rb")) for i in range(3)), [])
    assert len(rows) == 1296
    out = {"n_runs": len(rows)}
    sel = {"81格(5檔,0.1%)": lambda r: r["pos"] == 5 and r["cost"] == .001, "81格×4種檔數(0.1%)": lambda r: r["cost"] == .001,
           "81格×4種成本(5檔)": lambda r: r["pos"] == 5, "全部1296": lambda r: True}
    base = lambda r: (r["n"], r["vol"], r["trail"], r["stop"]) == (60, 1.5, 50, 0.10)
    for nm, f in sel.items():
        rr = [r for r in rows if f(r)]; o = {}
        for p in G.PERIODS:
            ca = np.array([r["per"][p]["cagr"] for r in rr])
            o[p] = {"對SPY": gr([S.fails(r["per"][p], B["SPY"][p]) for r in rr]), "對池等權": gr([S.fails(r["per"][p], B["池250等權"][p]) for r in rr]),
                    "cagr_min_med_max": [round(float(x), 4) for x in (ca.min(), np.median(ca), ca.max())],
                    "mdd_med": round(float(np.median([r["per"][p]["mdd"] for r in rr])), 3), "mdd_worst": round(float(min(r["per"][p]["mdd"] for r in rr)), 3), "mdd_best": round(float(max(r["per"][p]["mdd"] for r in rr)), 3)}
        w = min(rr, key=lambda r: r["per"]["全期"]["cagr"]); o["worst"] = {k: w[k] for k in ("n", "vol", "trail", "stop", "pos", "cost", "trades", "pf")} | {("年波動" if a == "vol" else a): round(float(v), 4) for a, v in w["per"]["全期"].items()}
        out[nm] = o
    g81 = [r for r in rows if sel["81格(5檔,0.1%)"](r)]
    b0 = next(r for r in g81 if base(r)); out["R1原參數"] = b0
    out["R1在81格的百分位"] = {p: {k: round(float(np.mean([r["per"][p][k] < b0["per"][p][k] for r in g81])), 3) for k in ("cagr", "sharpe", "mdd")} for p in G.PERIODS}
    out["R1原參數_檔數x成本"] = [{**{k: r[k] for k in ("pos", "cost", "trades", "pf")}, **{p: {k: round(v, 4) for k, v in r["per"][p].items()} for p in G.PERIODS}, "F": S.fails(r["per"]["全期"], B["SPY"]["全期"])} for r in rows if base(r)]
    m = {}
    for ax in ("n", "vol", "trail", "stop"):
        m[ax] = {str(v): round(float(np.median([r["per"]["全期"]["cagr"] for r in g81 if r[ax] == v])), 4) for v in sorted({r[ax] for r in g81})}
    for ax in ("pos", "cost"):
        m[ax] = {str(v): round(float(np.median([r["per"]["全期"]["cagr"] for r in rows if r[ax] == v and (r["cost"] == .001 if ax == "pos" else r["pos"] == 5)])), 4) for v in sorted({r[ax] for r in rows})}
    out["各軸中位年化"] = m
    # 存活者偏差扣多少會改變結論
    hc = {}
    for h in (0, 0.01, 0.02, 0.025, 0.03, 0.05):
        hc[h] = {"81格": int(sum(r["per"]["全期"]["cagr"] - h > B["SPY"]["全期"]["cagr"] for r in g81)), "1296": int(sum(r["per"]["全期"]["cagr"] - h > B["SPY"]["全期"]["cagr"] for r in rows))}
    out["扣h後還贏SPY的格數"] = hc
    out["R1原參數_離SPY"] = {p: round(b0["per"][p]["cagr"] - B["SPY"][p]["cagr"], 4) for p in G.PERIODS}
    out["R1原參數_離池等權"] = {p: round(b0["per"][p]["cagr"] - B["池250等權"][p]["cagr"], 4) for p in G.PERIODS}
    J(out, "g2.json"); print(json.dumps(out, ensure_ascii=False, indent=None, default=float))


def attribution(L, c, tr):
    """每一筆（買到賣）每天對淨值的貢獻；加總 = 淨值變動（驗帳）。回傳 trades DataFrame、每天貢獻矩陣（稀疏 dict）。"""
    days = list(c.index); off = L.book.index[days[0]]; E = np.r_[G.CAPITAL, c.to_numpy()]
    openp, done = {}, []
    for t in tr:
        i = L.book.index[t.date] - off
        if t.side == "buy": openp[t.sid] = dict(sid=t.sid, i0=i, q=t.shares, px=t.price)
        else:
            d = openp.pop(t.sid); d.update(i1=i, out=t.price, pnl=t.pnl); done.append(d)
    for d in openp.values(): d.update(i1=None, out=None); done.append(d)
    tot = np.zeros(len(days))
    for d in done:
        j = L.book.col[d["sid"]]; last = d["i1"] if d["i1"] is not None else len(days) - 1
        px = L.book.close_ffill[off + d["i0"]:off + last + 1, j].copy()
        if d["i1"] is not None: px[-1] = d["out"]
        prev = np.r_[d["px"], px[:-1]]; d["pnl_d"] = d["q"] * (px - prev); d["last"] = last
        tot[d["i0"]:last + 1] += d["pnl_d"]
        d["contrib"] = float((d["pnl_d"] / E[d["i0"]:last + 1]).sum()); d["ret"] = float(px[-1] / d["px"] - 1)
        d["entry"] = days[d["i0"]]; d["dollar"] = float(d["pnl_d"].sum())
    assert abs(tot - np.diff(E)).max() < 1e-3, abs(tot - np.diff(E)).max()
    return done, E, days


def g3():
    L = G.Lab(); c, tr = L.run(); done, E, days = attribution(L, c, tr); B, _ = bench()
    out = {"base": {p: S.metrics(S.cut(G.rets(c), *w)) for p, w in G.PERIODS.items()} | G.tstats(tr), "skipped": dict(L.last.skipped)}
    r = G.rets(c)
    out["最大單日"] = [[d, round(float(v), 3)] for d, v in pd.concat([r.nsmallest(5), r.nlargest(5)]).items()]
    held = np.zeros(len(days))
    for d in done: held[d["i0"]:d["last"] + 1] += np.array([d["q"]]) * L.book.close_ffill[L.book.index[days[0]] + d["i0"]:L.book.index[days[0]] + d["last"] + 1, L.book.col[d["sid"]]]
    out["平均投入比例"] = round(float(np.minimum(held / c.to_numpy(), 1.0).mean()), 3)
    e_ = out["平均投入比例"]; pool = pd.read_pickle(f"{G.SCR}/bench.pkl")[0]["池250等權"]
    mx = S.metrics(pool * e_); out["同投入比例的池等權加現金(現金0息)"] = {a: round(mx[a], 4) for a in ("cagr", "mdd", "sharpe")}
    for rank in ("contrib", "dollar"):
        s = sorted(done, key=lambda d: -d[rank]); out[f"top10_{rank}"] = [dict(sid=d["sid"], entry=d["entry"], days=d["last"] - d["i0"], ret=round(d["ret"], 3), contrib=round(d["contrib"], 4)) for d in s[:10]]
        o = {}
        for k in (0, 1, 3, 5, 10, 20):
            x = np.array(r)
            for d in s[:k]: x[d["i0"]:d["last"] + 1] -= d["pnl_d"] / E[d["i0"]:d["last"] + 1]
            m = S.metrics(pd.Series(x, index=days)); o[k] = {a: round(m[a], 4) for a in ("cagr", "mdd", "sharpe")} | S.fails(m, B["SPY"]["全期"])
        out[f"拿掉最賺k筆_{rank}"] = o
        s2 = s[::-1]; o = {}
        for k in (1, 3, 5, 10):
            x = np.array(r)
            for d in s2[:k]: x[d["i0"]:d["last"] + 1] -= d["pnl_d"] / E[d["i0"]:d["last"] + 1]
            o[k] = round(S.metrics(pd.Series(x, index=days))["cagr"], 4)
        out[f"拿掉最賠k筆_{rank}"] = o
    # 另一種：那筆的訊號不給買，格子讓給下一檔，重跑引擎（路徑會變）
    st = L.strat(); base = st.entry; s = sorted(done, key=lambda d: -d["contrib"]); o = {}; off = L.book.index[days[0]]
    for k in (1, 3, 5, 10):
        e = base.copy()
        for d in s[:k]: e[off + d["i0"] - 1:off + d["last"] + 1, L.book.col[d["sid"]]] = False
        cc, tt = L.run(entry=e); m = S.metrics(G.rets(cc)); o[k] = {a: round(m[a], 4) for a in ("cagr", "mdd", "sharpe")} | S.fails(m, B["SPY"]["全期"])
    out["不給買最賺k筆_重跑"] = o
    x = np.sort([d["ret"] for d in done]); out["單筆報酬"] = dict(n=len(x), mean=round(float(x.mean()), 4), median=round(float(np.median(x)), 4), p5=round(float(np.quantile(x, .05)), 4), p95=round(float(np.quantile(x, .95)), 4), t=round(float(x.mean() / x.std() * len(x) ** .5), 2))
    pnl = np.array(sorted((d["contrib"] for d in done), reverse=True)); out["前10筆佔全部獲利貢獻"] = round(float(pnl[:10].sum() / pnl[pnl > 0].sum()), 3); out["淨貢獻_全部_前10筆"] = [round(float(pnl.sum()), 3), round(float(pnl[:10].sum()), 3)]
    J(out, "g3.json"); print(json.dumps(out, ensure_ascii=False, default=float))


def skip():
    L = G.Lab(); st = L.strat(); base = st.entry; B, _ = bench(); rng = np.random.default_rng(20261225)
    out = {}
    for p in (0.10,):
        M = {k: [] for k in G.PERIODS}; pf = []; paths = []
        for _ in range(200):
            c, tr = L.run(entry=base & (rng.random(base.shape) >= p)); r = G.rets(c)
            for k, w in G.PERIODS.items(): M[k].append(S.metrics(S.cut(r, *w)))
            pf.append(G.tstats(tr)["pf"]); paths.append(r.groupby(pd.Index(r.index).str[:4]).apply(lambda x: (1 + x).prod() - 1))
        o = {}
        for k in G.PERIODS:
            for a in ("cagr", "mdd", "sharpe"):
                x = np.array([m[a] for m in M[k]]); o.setdefault(k, {})[a] = {q: round(float(np.quantile(x, v)), 4) for q, v in (("min", 0), ("p5", .05), ("p25", .25), ("p50", .5), ("p75", .75), ("p95", .95), ("max", 1))} | {"sd": round(float(x.std()), 4)}
            o[k]["對SPY"] = gr([S.fails(m, B["SPY"][k]) for m in M[k]]); o[k]["終值倍數_p5_p95比"] = round(float(np.quantile([1 + m["total"] for m in M[k]], .95) / np.quantile([1 + m["total"] for m in M[k]], .05)), 2)
        o["pf"] = {q: round(float(np.quantile(pf, v)), 3) for q, v in (("min", 0), ("p5", .05), ("p50", .5), ("p95", .95), ("max", 1))}
        o["corr_pf_cagr"] = round(float(np.corrcoef(pf, [m["cagr"] for m in M["全期"]])[0, 1]), 3)
        y = pd.DataFrame(paths); o["同一年報酬的標準差_中位"] = round(float(y.std().median()), 4)
        bc, _ = L.run(); bm = S.metrics(G.rets(bc)); o["原本的百分位"] = round(float(np.mean([m["cagr"] < bm["cagr"] for m in M["全期"]])), 3)
        # 任意 11.9 年窗（跟台股回測一樣長）：同一條規則漏 10% 訊號，年化散開多少
        out[f"p={p}"] = o
    J(out, "g3skip.json"); print(json.dumps(out, ensure_ascii=False, default=float))


def extra():
    """登記外。"""
    L = G.Lab(); B, b = bench(); out = {}; f = lambda r: {p: {a: round(S.metrics(S.cut(r, *w))[a], 4) for a in ("cagr", "mdd", "sharpe")} for p, w in G.PERIODS.items()}
    c0, _ = L.run(); r0 = G.rets(c0)
    out["盤中停損"] = f(G.rets(L.run(stop_mode="intraday")[0]))
    st = L.strat(); out["停損太遠不買"] = f(G.rets(L.run(entry=st.entry & ~st.capped)[0]))
    out["0成本"] = f(G.rets(L.run(cost=0.0)[0]))
    # 12 年窗的起點錯開（每季起點，資金重來）：跟台股回測同長度，R1 贏 SPY 的比例
    ds = L.book.dates; w = []
    for y in range(2000, 2016):
        for m in ("01", "04", "07", "10"):
            s = f"{y}-{m}-01"; e = f"{y + 11}-{m}-28"
            if e > "2026-12-17": continue
            m1 = S.metrics(S.cut(r0, s, e)); m2 = S.metrics(S.cut(b["SPY"], s, e)); w.append((m1["cagr"] - m2["cagr"], S.fails(m1, m2)))
    out["每季起點11年窗"] = dict(n=len(w), median_excess=round(float(np.median([x[0] for x in w])), 4), best=round(max(x[0] for x in w), 4), worst=round(min(x[0] for x in w), 4), **gr([x[1] for x in w]))
    # 美股版 R2：^GSPC 200 日線 ±2%，上＝2 倍 SPY（合成）、下＝SPY；七三不再平衡
    A = S.us_asset("SPY"); idx = pd.Index(ds)
    sp = S.us_asset("^GSPC")["raw_close"]; ma = sp.rolling(200).mean(); on = np.zeros(len(sp), bool); cur = False
    for i, (x, m) in enumerate(zip(sp, ma)):
        if x > m * 1.02: cur = True
        elif x < m * 0.98: cur = False
        on[i] = cur
    on = pd.Series(on, index=sp.index); idx = idx[idx >= G.START]
    X2 = S.synth_lev(A).reindex(idx); r = S.switch_curve(on.reindex(idx).to_numpy(), X2, A.reindex(idx), buy=.001, sell=.001)["ret"]
    e0 = (1 + r).cumprod(); e1 = c0 / c0.iloc[0]
    out["R0式(SPY)"] = f(r)
    for k, s in (("R1美股", e1), ("SPY", (1 + b["SPY"]).cumprod()), ("現金", e1 * 0 + 1)): out[f"七成R0式+三成{k}"] = f(G.rets(0.7 * e0 + 0.3 * s.reindex(e0.index)))
    old = G.Lab(LEGACY_FIXES); out["舊引擎修正(LEGACY)"] = f(G.rets(old.run()[0]))
    out["月報酬相關_R1對SPY_R0式"] = [round(float(np.corrcoef(*[(1 + x).groupby(pd.Index(x.index).str[:7]).prod().to_numpy() for x in (r0, y)])[0, 1]), 3) for y in (b["SPY"], r)]
    out["R1對池等權_日相關"] = round(float(np.corrcoef(r0, b["池250等權"])[0, 1]), 3)
    J(out, "extra.json"); print(json.dumps(out, ensure_ascii=False, default=float))


if __name__ == "__main__":
    globals()[sys.argv[1]]()
