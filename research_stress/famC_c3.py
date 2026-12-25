"""C3 重抽樣：定常區塊拔靴（Politis–Romano，環狀），平均區塊 20/60/120 天，各 5,000 條、10 年＋200 天暖機。

同一天的四樣東西一起抽：加權收盤報酬、0050（隔夜、整天）、00631L（隔夜、整天）、當天能不能成交。
調報酬：0050 每天的簡單報酬加常數 d，d 解到「原始日報酬池的 平均 ln(1+r+d) × 每年交易日數 = ln(1+目標)」；
加權每天加同一個 d、00631L 每天加 2d；都加在盤中那段，隔夜缺口不動。五種報酬、同一個區塊長度共用同一組抽樣（共同亂數）。
用法：python famC_c3.py check | run [finer]
"""
import json
import sys
import famC_sim as F
import numpy as np
import pandas as pd
import stresslib as S

OUT = "/home/claude/scratch/famC/"
PATHS, CH = 5000, 1000
BUY, SELL = S.side_costs()
DR = {"原樣": None, "+10%": .10, "+5%": .05, "0%": 0.0, "-5%": -.05}
ACC = ("rule", "h0", "h2", "mix")


def pool():
    A = S.tw_assets(); T, B, L = A["TAIEX"], A["0050"], A["00631L"]
    c = lambda d: (d["close"] / d["close"].shift(1) - 1).to_numpy()[1:]
    g = lambda d: (d["open"] / d["close"].shift(1) - 1).to_numpy()[1:]
    ok = ~(np.isnan(g(B)) | np.isnan(g(L)))
    days = (pd.Timestamp(T.index[-1]) - pd.Timestamp(T.index[0])).days
    return dict(rt=c(T), g0=np.nan_to_num(g(B)), r0=c(B), g2=np.nan_to_num(g(L)), r2=c(L), ok=ok, ppy=len(ok) / (days / 365.25))


def solve_d(r, target, ppy):
    if target is None:
        return 0.0
    lo, hi = -.01, .01
    for _ in range(80):
        m = (lo + hi) / 2
        if np.log1p(r + m).mean() * ppy < np.log1p(target): lo = m
        else: hi = m
    return (lo + hi) / 2


def blocks(rng, n, D, P, L):
    new = rng.random((D, P)) < 1 / L; new[0] = True
    st = rng.integers(0, n, (D, P))
    out = np.empty((D, P), np.int32); cur = st[0]
    for i in range(D):
        cur = np.where(new[i], st[i], (cur + 1) % n); out[i] = cur
    return out


def inputs(p, ix, d):
    ix = ix.copy()
    rt = p["rt"][ix] + d; rt[0] = 0
    return np.cumprod(1 + rt, 0) * 100, p["g0"][ix], p["r0"][ix] + d, p["g2"][ix], p["r2"][ix] + 2 * d, p["ok"][ix]


def run(L, target, p, pre=F.PRE):
    H = round(10 * p["ppy"]); d = solve_d(p["r0"], target, p["ppy"]); res = []
    for k in range(PATHS // CH):
        rng = np.random.default_rng([20261225, L, k])
        ix = blocks(rng, len(p["rt"]), pre + H, CH, L)
        o = F.simulate(*inputs(p, ix, d), BUY, SELL, 10.0, pre=pre)
        fl = F.fail_flags(o)
        res.append({**{f"{a}_{m}": o[a][m] for a in ACC for m in ("cagr", "mdd", "sharpe")}, "w": o["w"], "trades": o["trades"], **fl})
    return d, {k: np.concatenate([r[k] for r in res]) for k in res[0]}


def check():
    p = pool(); A = S.tw_assets()
    print("每年交易日", p["ppy"], "池大小", len(p["rt"]), "不能成交日", int((~p["ok"]).sum()))
    # 1 真實路徑，全期
    on = S.on_signal(S.LIVE, A["TAIEX"]["close"]).to_numpy()
    T = A["TAIEX"]["close"].to_numpy()[:, None]
    col = lambda x: np.r_[0, x][:, None]
    X = (T, col(p["g0"]), col(p["r0"]), col(p["g2"]), col(p["r2"]), np.r_[True, p["ok"]][:, None])
    yrs = len(p["rt"]) / p["ppy"]
    o = F.simulate(*X, BUY, SELL, yrs, pre=1, on=on[:, None], curves=True)
    sc = S.switch_curve(on, A["00631L"], A["0050"]); m = S.metrics(sc["ret"])
    print("真實 向量版", {k: (round(float(v['cagr'][0]), 5), round(float(v['mdd'][0]), 5), round(float(v['sharpe'][0]), 4)) for k, v in o.items() if k in ACC}, o["trades"], o["w"])
    print("真實 stresslib", {k: m[k] for k in ("cagr", "mdd", "sharpe")}, int(sc.trade.sum()))
    print("狀態機一致", bool((F.states(T)[:, 0] == on).all()), "最大淨值差", float(np.abs(o["curves"]["rule"][:, 0] - (1 + sc.ret).cumprod().to_numpy()).max()))
    # 2 拔靴路徑 8 條，逐條和 stresslib 比
    worst = 0; rows = []
    for L in (20, 120):
        for tgt in (None, -.05):
            d = solve_d(p["r0"], tgt, p["ppy"]); rng = np.random.default_rng([20261225, L, 0])
            ix = blocks(rng, len(p["rt"]), F.PRE + 2437, CH, L)[:, :20]
            X = inputs(p, ix, d); o = F.simulate(*X, BUY, SELL, 10.0, curves=True)
            for j in range(0, 20, 5):
                Tc, g0, r0, g2, r2, ok = [x[:, j] for x in X]
                def df(g, r):
                    c = np.cumprod(1 + r); op = np.r_[np.nan, c[:-1]] * (1 + g); op[~ok] = np.nan
                    return pd.DataFrame({"open": op, "close": c}).iloc[F.PRE - 1:]
                n = len(Tc) - F.PRE + 1
                lab = [f"{(max(i - 1, -1)) // F.REB + 1:07d}-{i}" for i in range(n)]
                a, b = df(g2, r2), df(g0, r0); a.index = lab; b.index = lab
                on = S.on_signal(S.LIVE, pd.Series(Tc)).to_numpy()[F.PRE - 1:]
                sc = S.switch_curve(on, a, b)
                e = (1 + sc.ret).cumprod().to_numpy(); hc = (1 + S.hold_curve(b)).cumprod().to_numpy()
                mx = (1 + S.mix_curve(float((sc.held.iloc[1:] == 1).mean()), a, b)).cumprod().to_numpy()
                dif = [float(np.abs(np.log(o["curves"][k][:, j] / z)).max()) for k, z in (("rule", e), ("h0", hc), ("mix", mx))]
                rows.append((L, tgt, j, dif, int(sc.trade.sum()), int(o["trades"][j]))); worst = max(worst, *dif)
    for r in rows: print(r)
    print("最大 log 淨值差", worst)


if __name__ == "__main__":
    if sys.argv[1] == "check":
        check()
    else:
        p = pool(); tag = sys.argv[1]; L = int(sys.argv[2]); pre = int(sys.argv[3]) if len(sys.argv) > 3 else F.PRE
        T = DR if tag == "run" else {"原樣": None} if tag == "orig" else {f"{x:+.0%}": x for x in (.02, .03, .04, .06, .07, .08, .12, .14, .16)}
        for name, t in T.items():
            d, r = run(L, t, p, pre)
            np.savez_compressed(f"{OUT}c3_{tag}_{L}_{name}_{pre}.npz", d=d, **r)
            print(L, name, f"d={d:.6f} 0050中位={np.median(r['h0_cagr']):.4f} 規則={np.median(r['rule_cagr']):.4f} mix={np.median(r['mix_cagr']):.4f} F1..4={[round(float(r[f].mean()), 3) for f in ('F1', 'F2', 'F3', 'F4')]} w={r['w'].mean():.3f} tr={np.median(r['trades'])}", flush=True)
