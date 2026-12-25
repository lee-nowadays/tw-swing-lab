"""跑 PREREG.md 的 72 個設定。用法：python run.py tw｜us → results_tw.json、results_us.json（只有彙總數字）。
2003–2014 在 GitHub Actions 跑 run_old.py。"""
import json
import sys

from lib import *  # noqa: F403

OUT = Path(__file__).parent
SEL, VAL = (None, "2021-12-31"), ("2022-01-01", None)


def p13(T, A2, A1, share, start=0):
    """R0 (1-share)＋QQQ 200 日線±1% (share)，換成台幣。美股 d 日收盤要到台股 d+1 才看得到。"""
    tw, tt = simulate(r0(T), A2, A1, start=start)
    raw, _, Q = us_data("QQQ"); s = S(raw, 200, 0.01)
    W = np.column_stack([np.zeros(len(s)), s.astype(float)])
    us, ut = simulate(W, Q, Q, US_COST)
    fx = pd.read_csv(DATA / "usdtwd.csv").set_index("observation_date")["DEXTAUS"].astype(float)
    eq = (1 + us).cumprod() * fx.reindex(us.index.union(fx.index)).ffill().reindex(us.index)
    pos = np.searchsorted(eq.index, tw.index, side="left") - 1  # 最後一個 < 台股當天的美股日
    r = pd.Series(eq.to_numpy()[pos], index=tw.index).pct_change().fillna(0.0)
    m = mix(tw, r, 1 - share, 2 * 0.002)
    d = pd.Series(ut, index=us.index); usdays = int(d[(d.index > tw.index[0]) & (d.index <= tw.index[-1])].sum())
    return m, int(tt.sum()) - 1 + usdays + (len(set(x[:7] for x in tw.index)) - 1)


def pack_metrics(r, days, fl, fr=None, base=None):
    o = {"full": metrics(r), "sel": metrics(cut(r, *SEL)), "val": metrics(cut(r, *VAL))}
    yrs = (pd.Timestamp(r.index[-1]) - pd.Timestamp(r.index[0])).days / 365.25
    o["trade_days"] = int(days); o["trades_per_year"] = days / yrs
    o["falls"] = [window_ret(r, a, b) for a, b, _ in fl]
    if fr is not None:
        for k, p in (("full", (None, None)), ("sel", SEL), ("val", VAL)):
            o[k]["same_mdd_cagr"] = at_same_mdd(fr, o[k]["mdd"], *p); o[k]["edge"] = o[k]["cagr"] - o[k]["same_mdd_cagr"]
    return o


def tw():
    T, A2, A1 = tw_data(); n = len(T); z = np.zeros(n); one = np.ones(n, bool)
    fl = [f for f in falls(T) if f[0] > "2016"]
    ref = {"R0": r0(T), "0050": pack(z, z + 1, one), "00631L": pack(z + 1, z, one)}
    sim = {k: simulate(W, A2, A1) for k, W in ref.items()}
    fr = frontier(sim["R0"][0], sim["0050"][0])
    res = {"data": [T.index[0], T.index[-1]], "falls": fl,
           "ref": {k: pack_metrics(r, t.sum() - 1, fl) for k, (r, t) in sim.items()},
           "lines": {k: [dict(w=w, **{x: metrics(cut(r, *p)) for x, p in (("full", (None, None)), ("sel", SEL), ("val", VAL))},
                              falls=[window_ret(r, a, b) for a, b, _ in fl]) for w, r in L] for k, L in fr.items()}, "versions": {}}
    first = [int(np.searchsorted(T.index, f"{y}-01-01")) for y in range(2015, 2024)]
    def starts(W):
        return [metrics(simulate(W, A2, A1, start=i)[0]) for i in first]
    res["starts"] = {k: starts(W) for k, W in ref.items() if k != "00631L"}
    syn = synth_2x(A1, 0.025); c3 = dict(TW_COST, slip=0.003); i16 = int(np.searchsorted(T.index, "2016-01-01"))
    def extra(W):
        f = lambda **k: metrics(simulate(W, k.pop("A2", A2), A1, **k)[0])  # noqa: E731
        return {"slip0.3%": f(cost=c3), "synthetic2x": f(A2=syn), "one_day_late": f(delay=1), "from2016": f(start=i16)}
    res["extra_ref"] = {k: extra(W) for k, W in ref.items()}
    for k, L in versions().items():
        rows = []
        for j, (name, fn) in enumerate(L):
            W = fn(T); r, t = simulate(W, A2, A1); o = dict(name=name, **pack_metrics(r, t.sum() - 1, fl, fr))
            o["avg_exposure"] = float((2 * W[:, 0] + W[:, 1]).mean())
            if j == 0: o["starts"] = starts(W); o["extra"] = extra(W)
            rows.append(o)
        res["versions"][k] = rows
    rows = []
    for j, (name, sh) in enumerate((("主", .5), ("美股30%", .3), ("美股70%", .7))):
        r, d = p13(T, A2, A1, sh); o = dict(name=name, **pack_metrics(r, d, fl, fr))
        if j == 0: o["starts"] = [metrics(p13(T, A2, A1, sh, start=i)[0]) for i in first]
        rows.append(o)
    res["versions"]["P13"] = rows
    json.dump(res, open(OUT / "results_tw.json", "w"), ensure_ascii=False, indent=1)


def us():
    res = {}
    for tk in ("QQQ", "SPY", "IWM", "SMH", "DIA"):
        T, A2, A1 = us_data(tk); T.index = T.index.astype(str); n = len(T); z = np.zeros(n); one = np.ones(n, bool)
        g = lambda W: metrics(simulate(W, A2, A1, US_COST)[0])  # noqa: E731
        res[tk] = {"data": [T.index[0], T.index[-1]], "R0": g(r0(T)), "1x": g(pack(z, z + 1, one)), "2x": g(pack(z + 1, z, one)),
                   "versions": {k: [dict(name=nm, **g(fn(T))) for nm, fn in L] for k, L in versions().items()}}
    json.dump(res, open(OUT / "results_us.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    {"tw": tw, "us": us}[sys.argv[1]]()
