"""C1 事後分段、C2 事前狀態。"""
import json
import numpy as np
import pandas as pd
import stresslib as S

A = S.tw_assets(); TX = A["TAIEX"]["close"]; IDX = TX.index
ON = S.on_signal(S.LIVE, TX)
SC = S.switch_curve(ON.to_numpy(), A["00631L"], A["0050"])
BUY, SELL = S.side_costs()
C = {"rule": SC["ret"], "h0": S.hold_curve(A["0050"]), "h2": S.hold_curve(A["00631L"])}
W_ALL = float((SC.held.iloc[1:] == 1).mean())
f = lambda x: None if x is None or not np.isfinite(x) else round(float(x), 4)


def zigzag(c, th):
    """收盤轉折：從高點跌 ≥th 才算確認高點；從低點漲 ≥th 才算確認低點。起點當作在漲勢裡。"""
    piv, mode, ext = [(0, "起")], 1, 0
    for i in range(1, len(c)):
        if mode == 1:
            if c[i] > c[ext]: ext = i
            elif c[i] <= c[ext] * (1 - th): piv.append((ext, "高")); mode = -1; ext = i
        else:
            if c[i] < c[ext]: ext = i
            elif c[i] >= c[ext] * (1 + th): piv.append((ext, "低")); mode = 1; ext = i
    piv.append((ext, "未確認")); 
    if ext != len(c) - 1: piv.append((len(c) - 1, "最後一天"))
    return [p for k, p in enumerate(piv) if k == 0 or p[0] != piv[k - 1][0]]


def seg(a, b):
    r = {k: v.iloc[a:b + 1] for k, v in C.items()}
    h = SC.held.iloc[a + 1:b + 1]; w = float((h == 1).mean())
    sl = lambda d: d.iloc[a:b + 1]
    r["mix"] = S.mix_curve(w, sl(A["00631L"]), sl(A["0050"]))
    r["mixall"] = S.mix_curve(W_ALL, sl(A["00631L"]), sl(A["0050"]))
    m = {}
    for k, x in r.items():
        x = x.copy(); x.iloc[0] = 0
        m[k] = S.metrics(x)
    fl = S.fails(m["rule"], m["h0"], m["mix"])
    if w in (0.0, 1.0): fl["F4_timing"] = True  # 全程同一檔＝沒有擇時，平手照 ≤ 算失效
    if abs(m["rule"]["total"] - m["h0"]["total"]) < 1e-9: fl["F1_return"] = True
    tie = {"F1": abs(m["rule"]["total"] - m["h0"]["total"]) < 1e-9, "F4": w in (0.0, 1.0)}
    return {"start": IDX[a], "end": IDX[b], "days": b - a, "taiex": f(TX.iloc[b] / TX.iloc[a] - 1), "w": round(w, 3), "switches": int(SC.trade.iloc[a + 1:b + 1].sum()),
            **{k: f(m[k]["total"]) for k in r}, "mdd": {k: f(m[k]["mdd"]) for k in ("rule", "h0")}, "sharpe": {k: f(m[k]["sharpe"]) for k in ("rule", "h0")}, "fail": fl, "tie": tie}


def c1():
    out = {}
    for th in (.20, .10):
        p = zigzag(TX.to_numpy(), th); rows = []
        for (a, ka), (b, kb) in zip(p[:-1], p[1:]):
            s = seg(a, b); s["kind"] = "跌" if s["taiex"] < 0 else "漲"; s["confirmed"] = kb in ("高", "低"); rows.append(s)
        out[f"{th:.0%}"] = rows
        print(th)
        for s in rows: print(s["kind"], s["start"], s["end"], s["days"], "TX", s["taiex"], "R", s["rule"], "0050", s["h0"], "2x", s["h2"], "mix", s["mix"], "mixall", s["mixall"], "w", s["w"], "sw", s["switches"], [k for k, v in s["fail"].items() if v], s["tie"], s["confirmed"])
    return out


def boot(I, d, reps=2000, L=60, seed=20261225):
    """定常區塊拔靴的 平均差 95% 區間（狀態指標和 20 日差一起抽）。"""
    rng = np.random.default_rng(seed); n = len(I); r = []
    for _ in range(reps):
        new = rng.random(n) < 1 / L; new[0] = True
        s = np.where(new, rng.integers(0, n, n), 0); g = np.maximum.accumulate(np.where(new, np.arange(n), 0))
        ix = (s[g] + np.arange(n) - g) % n
        k = I[ix].sum()
        if k: r.append((I[ix] * d[ix]).sum() / k)
    return [f(v) for v in np.quantile(r, [.025, .975])]


def c2():
    n = len(TX); K = 20
    lr = {k: np.log1p(v.to_numpy()) for k, v in C.items()}
    lr["h0"] = np.log(A["0050"]["close"]).diff().fillna(0).to_numpy(); lr["h2"] = np.log(A["00631L"]["close"]).diff().fillna(0).to_numpy()
    cs = {k: np.r_[0, np.cumsum(v)] for k, v in lr.items()}
    fw = {k: np.array([v[i + 1 + K] - v[i + 1] if i + K < n else np.nan for i in range(n)]) for k, v in cs.items()}
    hc = np.r_[0, np.cumsum((SC.held == 1).to_numpy())]
    ex = np.array([(hc[i + 1 + K] - hc[i + 1]) / K if i + K < n else np.nan for i in range(n)])
    vol = np.log(TX).diff().rolling(20).std().to_numpy() * np.sqrt(250)
    ma = TX.rolling(200).mean().to_numpy(); dist = TX.to_numpy() / ma - 1
    ok = np.isfinite(dist) & np.isfinite(ex) & np.isfinite(vol)
    st = {}
    ve = np.full(n, -1); 
    for i in np.flatnonzero(ok):
        a, b = np.nanquantile(vol[: i + 1], [1 / 3, 2 / 3]); ve[i] = 0 if vol[i] <= a else (1 if vol[i] <= b else 2)
    a, b = np.nanquantile(vol[ok], [1 / 3, 2 / 3]); vf = np.where(vol <= a, 0, np.where(vol <= b, 1, 2))
    for j, nm in enumerate(("低", "中", "高")):
        st[f"波動{nm}（只用當時以前的分界）"] = ve == j
        st[f"波動{nm}（全期分界，對照）"] = vf == j
    ed = [-np.inf, -.05, -.02, .02, .05, .10, .20, np.inf]; nm = ["<-5%", "-5~-2%", "-2~+2%", "+2~+5%", "+5~+10%", "+10~+20%", ">+20%"]
    for j in range(7): st[f"離200日線 {nm[j]}"] = (dist > ed[j]) & (dist <= ed[j + 1])
    out = {}
    for per, (s, e) in {"全期": (None, None), "2015–21": S.IS, "2022–26": S.OOS}.items():
        m = ok.copy(); ix = IDX.to_numpy().astype(str)
        if s: m &= ix >= s
        if e: m &= np.r_[ix[K:], np.repeat("9999", K)] <= e
        out[per] = {}
        for k, z in st.items():
            I = z & m; c = int(I.sum())
            if c < 20: out[per][k] = {"n": c, "skip": "少於 20 天不評"}; continue
            R, B, L2 = fw["rule"][I], fw["h0"][I], fw["h2"][I]; w = float(ex[I].mean())
            M = np.log(w * np.exp(L2) + (1 - w) * np.exp(B))
            fl = {"F1": R.mean() <= B.mean() + 1e-9, "F2": R.mean() / R.std() < B.mean() / B.std(), "F3": np.expm1(R.min()) < np.expm1(B.min()) - .10 or np.expm1(R.min()) < -.5, "F4": R.mean() <= M.mean() + 1e-9}
            d = np.where(I, fw["rule"] - fw["h0"], 0)
            d4 = np.zeros(n); d4[I] = R - M
            ii = np.flatnonzero(m); eps = int(((I[1:]) & (~I[:-1])).sum() + I[0])
            out[per][k] = {"n": c, "n_eff": round(c / K, 1), "episodes": eps, "w": round(w, 3), "rule": f(np.expm1(R.mean())), "h0": f(np.expm1(B.mean())), "h2": f(np.expm1(L2.mean())), "mix": f(np.expm1(M.mean())),
                           "diff": f(R.mean() - B.mean()), "diff_ci": boot(I[ii], d[ii]), "diff_mix": f(R.mean() - M.mean()), "diff_mix_ci": boot(I[ii], d4[ii]), "p_lose": f((R < B - 1e-12).mean()), "worst": [f(np.expm1(R.min())), f(np.expm1(B.min()))], "fail": {a: bool(b) for a, b in fl.items()}}
        print(per)
        for k, v in out[per].items(): print(k, v)
    return out


if __name__ == "__main__":
    r = {"C1": c1(), "C2": c2(), "R0": {k: S.metrics(v) for k, v in C.items()}, "w_all": W_ALL}
    json.dump(r, open("/home/claude/scratch/famC/c12.json", "w"), ensure_ascii=False, indent=1)
