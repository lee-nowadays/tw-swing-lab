"""E6 用台積電 ADR 估 0050／加權裡台積電的貢獻，超額報酬砍半／歸零後重建三條日線、重算訊號再比。全部是估計值。
主格（看結果前定）：權重＝W2（5 日重疊對數報酬、250 日往回看、控制 S&P500 與費半），月度超額平均攤到當月每天。
對齊：台灣第 t 天用「日期早於 t 的最近一個美股收盤」（美股 t-1 收盤在台灣 t 開盤前就知道）。"""
from famE_core import *
u = pd.read_csv(S.DATA / "us_prices.csv").pivot(index="date", columns="stock_id"); fx = pd.read_csv(S.DATA / "usdtwd.csv").set_index("observation_date").DEXTAUS.ffill()
ud = u.index.to_numpy(); FX = fx.reindex(fx.index.union(u.index)).ffill().reindex(u.index).to_numpy()
pos = {"lag": np.searchsorted(ud, IDX.to_numpy(), side="left") - 1, "same": np.searchsorted(ud, IDX.to_numpy(), side="right") - 1}
def al(x, how="lag"): return pd.Series(np.log(x[pos[how]]), IDX).diff().fillna(0).to_numpy()
get = lambda c, s: u[(c, s)].ffill().to_numpy(float)
lr = lambda X: pd.Series(np.log(X.close.to_numpy()), IDX).diff().fillna(0).to_numpy()
r50, rM, r2 = lr(Z), lr(M), lr(L)
F = {h: dict(TR=al(get("adj_close", "TSM") * FX, h), PR=al(get("close", "TSM") * FX, h), GSPC=al(get("adj_close", "^GSPC"), h), SOX=al(get("adj_close", "^SOX"), h)) for h in pos}


def rollw(y, xs, win=250, k=5):
    """滾動迴歸第一個係數＋標準誤（用不重疊有效樣本 win/k 估）。前 win 天用第一個完整窗回填（分解用，不是交易訊號）。"""
    Y = pd.Series(y).rolling(k).sum().to_numpy(); X = np.column_stack([pd.Series(x).rolling(k).sum() for x in xs]); w, se = np.full(N, np.nan), np.full(N, np.nan)
    for i in range(win + k, N):
        a = np.c_[np.ones(win), X[i - win + 1:i + 1]]; q = a.T @ a; b = np.linalg.solve(q, a.T @ Y[i - win + 1:i + 1]); e = Y[i - win + 1:i + 1] - a @ b
        w[i] = b[1]; se[i] = np.sqrt((e @ e) / (win - a.shape[1]) * np.linalg.inv(q)[1, 1] * k)
    f = win + k; w[:f] = w[f]; se[:f] = se[f]; return np.clip(w, .05, .85), se


def drift(w0, T, y):  # W3：市值加權自然漂移（w0 是憑記憶的起點，未查證 → 登記外）
    v = w0 * np.exp(np.cumsum(T - y)); return np.clip(np.r_[w0, v[:-1]], .05, .85)


H = "lag"; W = {}
W["W1"] = [rollw(r50, [F[H]["TR"]]), rollw(rM, [F[H]["PR"]])]; W["W2"] = [rollw(r50, [F[H][c] for c in ("TR", "GSPC", "SOX")]), rollw(rM, [F[H][c] for c in ("PR", "GSPC", "SOX")])]
HC = 0.015 / 245  # ADR 溢價擴大的折減（登記外；每年 1.5% 是假設）
W["W3"] = [(drift(.21, F[H]["TR"] - HC, r50), None), (drift(.14, F[H]["PR"] - HC, rM), None)]
mon = np.asarray(IDX.str[:7]); yr = np.asarray(IDX.str[:4])


def delta(y, T, w, k, smooth):
    """回傳要加到對數報酬上的每日調整量：r' = r - k·w·(T-R)，R=(r-wT)/(1-w)。"""
    if smooth == "daily":
        ys, Ts = np.expm1(y), np.expm1(T); R = (ys - w * Ts) / (1 - w); n_ = np.maximum(ys - k * w * (Ts - R), -.5); return np.log1p(n_) - y
    d = np.zeros(N)
    for m in np.unique(mon):
        i = np.flatnonzero(mon == m); ys, Ts, ww = np.expm1(y[i].sum()), np.expm1(T[i].sum()), w[i].mean(); R = (ys - ww * Ts) / (1 - ww)
        d[i] = (np.log1p(max(ys - k * ww * (Ts - R), -.9)) - y[i].sum()) / len(i)
    d[0] = 0; return d


def rebuild(X, d):
    f = np.exp(np.cumsum(d)); return pd.DataFrame({"open": X.open.to_numpy() * f, "close": X.close.to_numpy() * f}, X.index)


def cf(wn, k, smooth, how="lag", hc=0.0, w=None):
    a, b = w or (W[wn][0][0], W[wn][1][0]); d50, dM = delta(r50, F[how]["TR"] - hc, a, k, smooth), delta(rM, F[how]["PR"] - hc, b, k, smooth)
    d2 = np.log1p(np.maximum(np.expm1(r2) + 2 * (np.expm1(r50 + d50) - np.expm1(r50)), -.9)) - r2
    Z_, M_, L_ = rebuild(Z, d50), rebuild(M, dM), rebuild(L, d2); on = S.on_signal(S.LIVE, M_["close"]); c = S.switch_curve(on, L_, Z_); zz = S.hold_curve(Z_)
    o = evaluate(c["ret"], c["held"], zz, L_, Z_); o["info"] = dict(trades=int(c["trade"].sum()), hold2x=keep(S.metrics(S.hold_curve(L_))), taiex_cagr=round(S.metrics(M_["close"].pct_change())["cagr"], 4),
        signal_same=round(float((on.to_numpy() == ON).mean()), 4), vol0050=round(S.metrics(zz)["vol"], 4), log_excess=round(float(np.log1p(c["ret"]).sum() - np.log1p(zz).sum()), 4))
    return o


if __name__ == "__main__":
    res = {"weights": {}, "contrib": {}, "cells": {}, "X": {}}
    for n_, ((a, sa), (b, sb)) in W.items():
        g = lambda v: None if v is None else {y: round(float(v[yr == y].mean()), 3) for y in np.unique(yr)}
        res["weights"][n_] = dict(w0050=g(a), se0050=g(sa), wTAIEX=g(b), seTAIEX=g(sb)); T = F[H]["TR"] - (HC if n_ == "W3" else 0)
        res["contrib"][n_] = dict(tsmc_ann_log=float(T.sum() / 11.95), share_of_0050_log=float((a * T).sum() / r50.sum()), rest_ann_log=float(((r50 - a * T) / (1 - a)).sum() / 11.95))
    assert np.allclose(evaluate(*(lambda c: (c["ret"], c["held"]))(S.switch_curve(ON, L, Z)), S.hold_curve(Z))["全期"]["rule"]["cagr"], cf("W2", 0.0, "month")["全期"]["rule"]["cagr"])
    for n_ in ("W2", "W1"):
        for sm in ("month", "daily"):
            for k in (.5, 1.0): res["cells"][f"{n_}|{sm}|{k}"] = cf(n_, k, sm)
    for k in (.5, 1.0):
        res["X"][f"W3漂移權重+溢價折減|month|{k}"] = cf("W3", k, "month", hc=HC); res["X"][f"W2+溢價折減|month|{k}"] = cf("W2", k, "month", hc=HC); res["X"][f"W2同日對齊|month|{k}"] = cf("W2", k, "month", how="same")
        for fac in (.7, 1.3): res["X"][f"W2權重×{fac}|month|{k}"] = cf("", k, "month", w=tuple(np.clip(W["W2"][q][0] * fac, .02, .85) for q in (0, 1)))
    dump("p6", res); print(json.dumps(res["weights"], ensure_ascii=False)); print(res["contrib"])
    for sec in ("cells", "X"):
        for k, v in res[sec].items(): print(k, v["info"], *[f"\n   {p} rule {v[p]['rule']} z {v[p]['b0050']} mix {v[p]['mix']['cagr']} " + "".join(str(int(x)) for x in v[p]["fails"].values()) for p in PER])
