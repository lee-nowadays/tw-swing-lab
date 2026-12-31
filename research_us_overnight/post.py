"""看完結果才加的檢查（不改判定，只用來打折）。用法同 usov.py。"""
import io, os, sys, json, time, contextlib
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "usov.py")).read()
exec(src[:src.index("# ---- ETF ----")])
from sklearn.ensemble import HistGradientBoostingRegressor
import warnings; warnings.simplefilter("ignore")
RESULT = {}
kb = seg_mask["back"].copy(); kb[-1] = False; kf = seg_mask["front"].copy()
# 1. 同樣用 200 日線（前一天的訊號），但整天都抱、不做隔日沖；換手一次收一趟成本的一半
q = C["QQQ"]; sig = (q > q.rolling(200, min_periods=200).mean()).shift(1).fillna(False).astype(float).to_numpy()
h = HOLD["QQQ"].to_numpy(); hh = np.where(np.isfinite(h), h, 0) * sig - np.abs(np.diff(np.r_[0, sig])) * 0.6 / 1e4
RESULT["qqq200_hold_allday"] = {"front": perf(hh[kf]), "back": perf(hh[kb]), "switches_back": int(np.abs(np.diff(sig[kb])).sum())}
ov = np.where(np.isfinite(R["QQQ"]), R["QQQ"], 0) * sig - sig * 1.2 / 1e4
RESULT["qqq200_overnight_A"] = {"front": perf(ov[kf]), "back": perf(ov[kb])}
# 2. 機器學習：不同種子、不同檔數、不同滑價、開盤剛好在最高的比例
F = [r1, r5, r20, r60, r252, OV, ov20, intra, vol20, vol60, cloc, vr, d60, dvr]
yr = np.array([d[:4] for d in idx]); Rv = Rs.to_numpy(float); ev = ELIG.to_numpy()
y = np.where(ev, np.clip(Rv, -.05, .05), np.nan); y = y - np.nanmean(y, 1, keepdims=True)
X = np.stack([f.shift(1).to_numpy(np.float32) for f in F], -1); X[~np.isfinite(X)] = np.nan
def score(seed):
    S = np.full(Rv.shape, np.nan)
    for Y in range(2005, int(idx[-1][:4]) + 1):
        tr = (yr >= "2001") & (yr < str(Y)); tr[np.where(tr)[0][-1]] = False; m_ = tr[:, None] & ev & np.isfinite(y)
        mdl = HistGradientBoostingRegressor(max_iter=200, learning_rate=.05, max_leaf_nodes=31, min_samples_leaf=500, l2_regularization=1.0, random_state=seed, early_stopping=False).fit(X[m_], y[m_])
        te = (yr == str(Y))[:, None] & ev; S[te] = mdl.predict(X[te])
    return S
def port(W, slip, k, fee=0.2):
    ok = np.isfinite(Rv); return ((np.where(ok, W, 0) * np.where(ok, Rv, 0)).sum(1) - np.where(ok, W, 0).sum(1) * (fee + slip) / 1e4)[k]
S0 = None; ml = {}
for seed in (0, 1):
    S = score(seed); S0 = S if S0 is None else S0
    for n in ((5, 10, 20) if seed == 0 else (10,)):
        W = picks(pd.DataFrame(S), n); ml[f"seed{seed}_n{n}"] = {"front": perf(port(W, 5, kf)), "back": perf(port(W, 5, kb))}
W = picks(pd.DataFrame(S0)); ml["slip"] = {s: perf(port(W, s, kb)) for s in (0, 5, 10, 14, 20)}
for a, b in (("2016", "2020"), ("2021", "2026"), ("2022", "2026"), ("2024", "2026")):
    k = (yr >= a) & (yr <= b); k[-1] = False; ml[f"{a}-{b}"] = {"ml": perf(port(W, 5, k)), "SPY": perf(HOLD["SPY"].to_numpy()[k]), "QQQ": perf(HOLD["QQQ"].to_numpy()[k])}
Wn = W[:-1] > 0; o1, h1, l1, c0 = (Z.to_numpy(float) for Z in (Os.shift(-1), Hs.shift(-1), Ls.shift(-1), Cs)); E = ev[:-1]; kk = kb[:-1][:, None]
rate = lambda A, M: round(float(A[:-1][M & kk].mean()) * 100, 2)  # noqa: E731
ml["next_open_is_high_pct"] = {"ml": rate(o1 >= h1 * .99999, Wn), "all": rate(o1 >= h1 * .99999, E)}; ml["next_open_is_low_pct"] = {"ml": rate(o1 <= l1 * 1.00001, Wn), "all": rate(o1 <= l1 * 1.00001, E)}
v60 = vol60.shift(1).to_numpy(); ml["median_daily_vol_pct"] = {"ml": round(float(np.nanmedian(v60[:-1][Wn & kk])) * 100, 2), "all": round(float(np.nanmedian(v60[:-1][E & kk])) * 100, 2)}
ml["top_names_share_pct"] = [round(float(x) * 100, 1) for x in np.sort((W * kb[:, None]).sum(0) / (W * kb[:, None]).sum())[::-1][:10]]
x_ = port(W, 5, kb); b_ = np.where(np.isfinite(R["SPY"]), R["SPY"], 0)[kb]; s7 = port(picks(vol60.shift(1).where(ELIG)), 5, kb)
def reg(yy, Zs):
    A = np.column_stack([np.ones(len(yy))] + Zs); co = np.linalg.lstsq(A, yy, rcond=None)[0]; e_ = yy - A @ co; se = np.sqrt(np.diag(np.linalg.inv(A.T @ A)) * (e_ @ e_) / (len(yy) - A.shape[1])); return {"alpha_bps": round(co[0] * 1e4, 2), "t": round(co[0] / se[0], 2), "beta": [round(z, 2) for z in co[1:]]}
ml["reg_on_spy_overnight"] = reg(x_, [b_]); ml["reg_on_S7"] = reg(x_, [s7])
RESULT["ml"] = ml
# 3. 開盤價可不可靠：真的 60 分、5 分、1 分線（最近 730、60、28 天）
import yfinance as yf
def bars(ids, **kw):
    out = {}
    for i in range(0, len(ids), 40):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try: raw = yf.download(ids[i:i+40], auto_adjust=False, progress=False, group_by="ticker", threads=4, prepost=False, **kw)
            except Exception: continue
        for t in ids[i:i+40]:
            if t in raw.columns.get_level_values(0):
                g = raw[t].dropna(subset=["Close"])
                if len(g): g.index = g.index.tz_convert("America/New_York"); out[t] = g
        time.sleep(1)
    return out
def compare(ids, P_, kw, times, start):
    """P_：{代號: 買進日清單}；times：{名稱: (那根開始的時間, 欄位)}。回每筆報酬（bps）用不同賣價。"""
    B_ = bars(ids, **kw); rows = []
    for t, days in P_.items():
        if t not in B_: continue
        g = B_[t]; dd = g.index.strftime("%Y-%m-%d"); tm = g.index.strftime("%H:%M"); px = {n: dict(zip(dd[tm == a], g[f].to_numpy()[tm == a])) for n, (a, f) in times.items()}
        for d in days:
            i = idx.get_loc(d)
            if i + 1 >= len(idx) or d < start: continue
            nx = idx[i + 1]; c = C[t].iloc[i]; o = O[t].iloc[i + 1]; dv = .7 * DV[t].iloc[i + 1]; p = {n: px[n].get(nx) for n in times}
            if any(v is None or not np.isfinite(v) for v in p.values()) or not np.isfinite(o): continue
            if abs(p[list(times)[0]] / o - 1) > .1: continue
            rows.append([t, d, (o + dv) / c - 1] + [(v + dv) / c - 1 for v in p.values()])
    if not rows: return None
    z = pd.DataFrame(rows, columns=["t", "d", "daily_open"] + list(times)); nd = z.groupby("d")[["daily_open"] + list(times)].mean()
    res = {"trades": len(z), "nights": len(nd), "from": nd.index.min(), "to": nd.index.max()}
    for c_ in nd: res[c_] = {"bps": round(nd[c_].mean() * 1e4, 2), "se": round(nd[c_].std() / np.sqrt(len(nd)) * 1e4, 2)}
    for c_ in times: x = nd[c_] - nd["daily_open"]; res[c_ + "_minus_daily"] = {"bps": round(x.mean() * 1e4, 2), "se": round(x.std() / np.sqrt(len(x)) * 1e4, 2)}
    return res
sets_ = {"ML": W, "S7": picks(vol60.shift(1).where(ELIG))}; iv = {}
cut = {"60m": str((pd.Timestamp(idx[-1]) - pd.Timedelta(days=725)).date()), "5m": str((pd.Timestamp(idx[-1]) - pd.Timedelta(days=57)).date()), "1m": str((pd.Timestamp(idx[-1]) - pd.Timedelta(days=6)).date())}
for nme in ("ML", "S7", "QQQ", "SPY", "IWM"):
    for itv, kw, times in (("60m", dict(interval="60m", period="729d"), {"o930": ("09:30", "Open"), "p1030": ("09:30", "Close")}),
                           ("5m", dict(interval="5m", period="59d"), {"o930": ("09:30", "Open"), "p935": ("09:30", "Close"), "p1000": ("09:55", "Close")}),
                           ("1m", dict(interval="1m", period="7d"), {"o930": ("09:30", "Open"), "p931": ("09:30", "Close")})):
        if nme in sets_:
            w_ = sets_[nme]; P_ = {stk[j]: [idx[i] for i in np.where(w_[:, j] > 0)[0] if idx[i] >= cut[itv]] for j in range(len(stk))}; P_ = {a: b for a, b in P_.items() if b}
        else: P_ = {nme: [d for d in idx if d >= cut[itv]]}
        iv[f"{nme}|{itv}"] = compare(sorted(P_), P_, kw, times, cut[itv]); print(nme, itv, iv[f"{nme}|{itv}"], flush=True)
RESULT["intraday"] = iv
json.dump(RESULT, open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in RESULT.items() if k != "intraday"}, ensure_ascii=False, indent=1))
