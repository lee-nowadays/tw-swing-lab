"""E3 循環平移（每一個位移）、E4 隨機擺放 10,000 次、平行檢查（段落重排、行情區塊重排）。"""
from famE_core import *
NDRAW = 10_000
MET = ("cagr", "sharpe", "mdd")


def runs(x):
    c = np.flatnonzero(np.r_[True, x[1:] != x[:-1], True]); return [(bool(x[a]), int(b - a)) for a, b in zip(c[:-1], c[1:])]


def summarise(m, r0, th=None):
    """百分位＝多少比例的亂擺比 R0 差（MDD 以較淺為好）；p＝(1+贏或平的個數)/(1+次數)。"""
    o = {}
    for k in MET:
        v = m[k]; o[k] = dict(R0=float(r0[k]), pct=float((v < r0[k] - 1e-12).mean()), p=float((1 + (v >= r0[k] - 1e-12).sum()) / (1 + len(v))),
                              q={str(q): float(np.quantile(v, q / 100)) for q in (1, 5, 25, 50, 75, 95, 99)}, best=float(v.max()), worst=float(v.min()))
    if th:
        o["fail_share"] = {"F1": float((m["cagr"] <= th["z"]["cagr"]).mean()), "F2": float((m["sharpe"] < th["z"]["sharpe"]).mean()),
                           "F3": float(((m["mdd"] < th["z"]["mdd"] - .1) | (m["mdd"] < -.5)).mean()), "F4": float((m["cagr"] <= th["mix"]).mean())}
    return o


def batched(gen, D, dates, n, bs=500):
    ms = {k: [] for k in MET}; tr = []
    for s in range(0, n, bs):
        g, nt, _ = sim(gen(s, min(bs, n - s)), D); f = fast_metrics(g, dates); tr.append(nt)
        for k in MET: ms[k].append(f[k])
    return {k: np.concatenate(v) for k, v in ms.items()}, np.concatenate(tr)


def neff(v):
    """循環位移序列的有效獨立個數：n / (1+2Σρ)，Σ 到第一次變負為止；同時回報 ρ 掉到 0.5／0 的位移天數。"""
    x = v - v.mean(); n = len(x); f = np.fft.rfft(x); r = np.fft.irfft(f * np.conj(f), n) / (x @ x)
    z = int(np.argmax(r[: n // 2] < 0)) or n // 2; h = int(np.argmax(r[: n // 2] < .5))
    return dict(neff=float(n / (1 + 2 * r[1:z].sum())), lag_half=h, lag_zero=z)


def place(on_len, n, k, rng):
    """隨機順序＋隨機空檔（所有合法空檔組合機率相同；段與段之間至少 1 天）。"""
    m = len(on_len); free = n - sum(on_len) - (m - 1)
    order = np.argsort(rng.random((k, m)), 1); ln = np.asarray(on_len)[order]
    bars = np.sort(np.argsort(rng.random((k, free + m)), 1)[:, :m], 1)  # 隔板法
    g = np.diff(np.c_[-np.ones(k, int), bars], axis=1) - 1; g[:, 1:] += 1
    st = np.cumsum(g, 1) + np.c_[np.zeros(k, int), np.cumsum(ln, 1)[:, :-1]]
    d = np.zeros((k, n + 1), np.int16); r = np.arange(k)[:, None]
    np.add.at(d, (r, st), 1); np.add.at(d, (r, st + ln), -1)
    return np.cumsum(d, 1)[:, :n].astype(bool)


def permute_runs(rs, k, rng):
    onl = np.array([l for s, l in rs if s]); ofl = np.array([l for s, l in rs if not s]); n = sum(l for _, l in rs); out = np.zeros((k, n), bool)
    for q in range(k):
        a, b = iter(rng.permutation(onl)), iter(rng.permutation(ofl)); out[q] = np.concatenate([np.full(next(a) if s else next(b), s) for s, _ in rs])
    return out


res = {}
RNGS = {p: PER[p] for p in PER}; warm = int(np.flatnonzero(~M["close"].rolling(200).mean().isna())[0])
for name, sl in {"全期": (0, N), "2015-21": None, "2022-26": None, "全期去暖機": (warm, N)}.items():
    if sl is None:
        a, b = PER[name]; i0 = max(0, int(np.searchsorted(IDX, a)) - 1); sl = (i0, N if b is None else int(np.searchsorted(IDX, b, side="right")))
    A, B, on, dt = L.iloc[slice(*sl)], Z.iloc[slice(*sl)], ON[slice(*sl)], IDX[slice(*sl)]; n = len(on); D = day_arrays(A, B)
    g, nt, h = sim(on, D); r0 = {k: v[0] for k, v in fast_metrics(g, dt).items()}; w = float((h[0, 1:] == 1).mean())
    zm = S.metrics(S.hold_curve(B)); th = {"z": zm, "mix": S.metrics(S.mix_curve(w, A, B))["cagr"]}
    rs = runs(on); onl = [l for s, l in rs if s]; o = dict(n=n, first=dt[0], runs=rs, w=w, z=keep(zm), mix_cagr=th["mix"], R0={k: float(v) for k, v in r0.items()}, R0_trades=int(nt[0]))
    m, tr = batched(lambda s, k: np.stack([np.roll(on, q) for q in range(s, s + k)]), D, dt, n); o3 = summarise(m, r0, th)
    o3["trades"] = [int(tr.min()), int(tr.max())]; o3["neff"] = {k: neff(m[k]) for k in MET}; o3["neff_signal"] = neff(on.astype(float))
    # 附近位移的樣子、粗格位移（每 neff 間距）
    o3["near"] = {str(q): round(float(m["cagr"][q % n]), 4) for q in (-60, -40, -20, -10, -5, -3, -2, -1, 0, 1, 2, 3, 5, 10, 20, 40, 60)}
    far = np.array([min(q, n - q) > 60 for q in range(n)]); o3["exclude_within60"] = {k: float((m[k][far] < r0[k]).mean()) for k in MET}
    o3["best_shift"] = {k: int(m[k].argmax()) for k in MET}
    o["E3"] = o3
    rng = np.random.default_rng(20261225); m, tr = batched(lambda s, k: place(onl, n, k, rng), D, dt, NDRAW); o["E4"] = summarise(m, r0, th); o["E4"]["trades"] = [int(tr.min()), int(np.median(tr)), int(tr.max())]
    o["E4"]["beat_both_cagr_mdd"] = float(((m["cagr"] >= r0["cagr"]) & (m["mdd"] >= r0["mdd"])).mean())
    if name == "全期": np.savez(SCR / "e4.npz", **m)
    if len(rs) >= 6:
        m, tr = batched(lambda s, k: permute_runs(rs, k, rng), D, dt, NDRAW); o["E4_perm_runs"] = summarise(m, r0, th)
    # 行情區塊重排，訊號不動
    Dx = {k: v.copy() for k, v in D.items()}; bad = ~D["ok"]
    for k, src, c in (("ba", "aa", (1 - SELL) / (1 + BUY)), ("ab", "bb", (1 - SELL) / (1 + BUY)), ("ina", "aa", 1 / (1 + BUY)), ("inb", "bb", 1 / (1 + BUY))): Dx[k][bad] = Dx[src][bad] * c
    H = np.empty(n, int); H[0] = -1; H[1:] = on[:-1]; PV = np.r_[-1, H[:-1]]
    for Lb in (20, 60, 120):
        ms = {k: [] for k in MET}
        for s in range(0, NDRAW, 500):
            ix = np.empty((500, n), int); ix[:, 0] = 0
            for q in range(500):
                off = rng.integers(Lb); e = np.unique(np.r_[1, np.arange(1 + off, n, Lb), n]); bl = [np.arange(a, b) for a, b in zip(e[:-1], e[1:])]
                ix[q, 1:] = np.concatenate([bl[j] for j in rng.permutation(len(bl))])
            G = lambda k: Dx[k][ix]
            gg = np.where(H == 1, np.where(PV == 1, G("aa"), np.where(PV == 0, G("ba"), G("ina"))), np.where(PV == 0, G("bb"), np.where(PV == 1, G("ab"), G("inb")))); gg[:, 0] = 1
            f = fast_metrics(gg, dt)
            for k in MET: ms[k].append(f[k])
        o[f"block{Lb}"] = summarise({k: np.concatenate(v) for k, v in ms.items()}, r0)
    res[name] = o
    print("==", name, n, dt[0], "w", round(w, 3), "R0", o["R0"], "trades", o["R0_trades"], "z", o["z"], "mix", round(th["mix"], 4), rs)
    for k in ("E3", "E4", "E4_perm_runs", "block20", "block60", "block120"):
        if k in o:
            print(k, {x: (round(o[k][x]["pct"], 3), round(o[k][x]["p"], 3), round(o[k][x]["q"]["5"], 3), round(o[k][x]["q"]["50"], 3), round(o[k][x]["q"]["95"], 3)) for x in MET}, o[k].get("fail_share"), o[k].get("trades"))
    print(o3["neff"], o3["neff_signal"], o3["near"], o3["exclude_within60"], o3["best_shift"], o["E4"]["beat_both_cagr_mdd"])
dump("p2", res)
