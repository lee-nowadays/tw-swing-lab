"""隔日沖的特徵：某一天每檔股票的數字，給凍結的模型預測「隔天開盤會漲多少」。

照研究分支 research/overnight-flip 的 research_flip/r2/（lib.py、select_1.py 的 B 組、minute_lib.py、exec_lib.py 的 At1324）搬過來，
算式不能自己改：模型是用那套算式訓練的，改了就不是同一個模型。對帳見研究分支的 research_flip/r2/recon_1.py（真資料 16 天，每檔預測差 <1e-16、每天挑同一檔）。
差別只有兩個：資料從 DataFrame 來、只算最後一天；「下一個交易日除權息」由外面用預告表給（研究時是事後知道的）。

    F = compute(day, prices, actions, inst, stocks, us, bars)
    F.close：用收盤資料（對照 close_info）   F.cut：用 13:24 以前的資料（主角）
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

EPS = 1e-6
MIN_ADV = 2e7  # 進面板的門檻（大盤漲停家數要用）；真的能買的是 POOL
POOL = 1e8
US = ("TSM", "^GSPC", "^IXIC", "^SOX", "^VIX")
RECENT = 100  # 只留最近幾個交易日的列：20 日平均、60 日迴歸夠用
COMMON = r"[1-9]\d{3}"
CUTOFF = 1325  # 13:25 起是收盤集合競價，不能用


# ---------- lib.py ----------

def tick(p):
    return np.select([p < 10, p < 50, p < 100, p < 500, p < 1000], [0.01, 0.05, 0.1, 0.5, 1.0], 5.0)


def floor_tick(p):
    t = tick(p)
    return np.round(np.floor(p / t + 1e-6) * t, 2)


def ceil_tick(p):
    t = tick(p)
    return np.round(np.ceil(p / t - 1e-6) * t, 2)


def lag(x, k=1):
    y = np.full(len(x), np.nan)
    if len(x) > k:
        y[k:] = x[:-k]
    return y


def roll(x, n, f="mean"):
    return getattr(pd.Series(x).rolling(n, min_periods=n), f)().values


def _ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().values


def base(d: pd.DataFrame, ca: pd.DataFrame | None) -> dict:
    """一檔股票自己的日 K（照日期排好）：參考價 ref、漲跌停 LU／LD、還原係數 F。賣出也用這個（book.sell）。"""
    O, C = d["open"].values.astype(float), d["close"].values.astype(float)
    n, dt = len(C), d["date"].values
    ref, ev, step = lag(C), np.zeros(n, bool), np.ones(n)
    if ca is not None:
        k = np.searchsorted(dt, ca["date"].values)
        for kk, b, a in zip(k, ca["before_price"].values, ca["after_price"].values):
            if 0 < kk < n and 0.02 < a / b < 50:
                ref[kk] = ref[kk] * a / b if ev[kk] else a
                step[kk] *= a / b
                ev[kk] = True
    F = np.r_[np.cumprod(step[::-1])[::-1][1:], 1.0]
    LU, LD = floor_tick(np.nan_to_num(ref * 1.1)), ceil_tick(np.nan_to_num(ref * 0.9))
    LU[~np.isfinite(ref)] = np.nan
    LD[~np.isfinite(ref)] = np.nan
    return {"date": dt, "O": O, "C": C, "ref": ref, "F": F, "LU": LU, "LD": LD}


def _one(d, ca):
    f = base(d, ca)
    O, C, ref, F, LU = (f[k] for k in ("O", "C", "ref", "F", "LU"))
    H, L, TV, VO = (d[k].values.astype(float) for k in ("high", "low", "turnover", "volume"))
    n = len(C)
    AO, AH, AC = O * F, H * F, C * F
    adv20, adv60, v60 = lag(roll(TV, 20)), lag(roll(TV, 60)), lag(roll(VO, 60))
    r, on, dy = C / ref - 1, O / ref - 1, C / O - 1
    rng = H - L
    lu = (C >= LU - EPS).astype(float)
    ma20, sd20 = roll(AC, 20), roll(AC, 20, "std")
    dif = _ema(AC, 12) - _ema(AC, 26)
    osc = dif - _ema(dif, 9)
    f.update({"H": H, "L": L, "V": VO, "AO": AO, "AC": AC,
              "adv20": adv20, "adv60": adv60, "v60": v60, "vmax20": lag(roll(VO, 20, "max")),
              "age": np.arange(n, dtype=float), "pc": lag(C),
              "r": r, "on": on, "dy": dy, "pos": np.where(rng > EPS, (C - L) / np.where(rng > EPS, rng, 1), 1.0),
              "vr": TV / adv20, "vr60": VO / v60,
              "body": (C - O) / ref, "upsh": (H - np.maximum(C, O)) / ref, "lu": lu, "plu": lag(lu), "pr": lag(r),
              "pvr": lag(TV / adv20),
              "nlu20": lag(roll(lu, 20, "sum")), "nlu5": lag(roll(lu, 5, "sum")),
              "rng20": lag(roll(AC, 20, "max") / roll(AC, 20, "min")) - 1,
              "maxr20": lag(roll(r, 20, "max")), "maxr10": lag(roll(r, 10, "max")), "vol20": roll(r, 20, "std"),
              "ma5": roll(AC, 5), "ma10": roll(AC, 10), "ma20": ma20, "ma60": roll(AC, 60), "ma200": roll(AC, 200),
              "bbu": ma20 + 2 * sd20, "pbbu": lag(ma20 + 2 * sd20), "osc": osc, "posc": lag(osc)})
    for k in (20, 60, 120, 240):
        f[f"hc{k}"] = lag(roll(AC, k, "max"))  # 前 k 日最高收盤（不含今天）
    for k in (3, 5, 10, 20, 60):
        f[f"ret{k}"] = AC / lag(AC, k) - 1
    for k in (5, 20, 60):
        f[f"on{k}"], f[f"dy{k}"] = roll(on, k), roll(dy, k)
    fv, tv, dv = (d[k].values.astype(float) * C for k in ("foreign_net", "trust_net", "dealer_net"))
    f["pfv"], f["ptv"], f["pdv"] = lag(fv) / adv20, lag(tv) / adv20, lag(dv) / adv20  # 只用前一天的：今天的收盤後才公布
    f["pfv5"], f["ptv5"] = lag(roll(fv, 5, "sum")) / adv20, lag(roll(tv, 5, "sum")) / adv20
    return f


def clean(prices, actions, inst):
    """照 lib.load 篩：四位數普通股、有成交；日期轉成 datetime64、照代號和日期排好。"""
    p = prices[["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]].copy()
    p["date"] = pd.to_datetime(p["date"])
    ix = p[p["stock_id"] == "TAIEX"]
    p = p[p["stock_id"].str.fullmatch(COMMON) & (p["open"] > 0) & (p["close"] > 0) & (p["high"] > 0) & (p["low"] > 0)]
    ca = actions[["stock_id", "date", "before_price", "after_price"]].copy()
    ca["date"] = pd.to_datetime(ca["date"])
    ca = ca[(ca["before_price"] > 0) & (ca["after_price"] > 0)].sort_values("date", kind="stable")
    it = inst[["stock_id", "date", "foreign_net", "trust_net", "dealer_net"]].copy()
    it["date"] = pd.to_datetime(it["date"])
    p = p.merge(it, on=["stock_id", "date"], how="left").sort_values(["stock_id", "date"], kind="stable")
    return p.reset_index(drop=True), {s: g for s, g in ca.groupby("stock_id")}, ix


def load(prices, actions, inst, stocks, us):
    """lib.load：D＝最近 RECENT 個交易日、每檔每天一列；M＝每個交易日一格的大盤。"""
    p, cby, ix = clean(prices, actions, inst)
    cal = np.sort(p["date"].unique())
    start = cal[max(len(cal) - RECENT, 0)]
    parts, sids = {}, []
    for sid, d in p.groupby("stock_id", sort=True):
        if len(d) < 130 or d["date"].values[-1] < start:
            continue
        f = _one(d, cby.get(sid))
        k = (f["age"] >= 120) & (f["date"] >= start) & (f["adv20"] >= MIN_ADV) & (f["pc"] >= 5)
        if k.any():
            for a, v in f.items():
                parts.setdefault(a, []).append(v[k])
            sids.append((sid, int(k.sum())))
    if not sids:
        raise ValueError("資料不夠：沒有一檔算得出特徵")
    D = {a: np.concatenate(v) for a, v in parts.items()}
    names = np.array([s for s, _ in sids])
    D["sid"] = np.repeat(np.arange(len(names)), [n for _, n in sids])
    o = np.lexsort((D["sid"], D["date"]))
    D = {a: v[o] for a, v in D.items()}
    D["di"] = np.searchsorted(cal, D["date"])
    st = stocks.drop_duplicates("stock_id").set_index("stock_id")
    ind = pd.Series(names).map(st["industry"]).fillna("無").values
    D["ind"] = pd.factorize(ind)[0][D["sid"]]
    D["tpex"] = (pd.Series(names).map(st["market"]).values == "tpex")[D["sid"]]
    ct = pd.DatetimeIndex(cal)
    T = len(ct)
    M = {"date": ct}
    tx = ix.set_index("date").sort_index()
    for a in ("open", "high", "low", "close"):
        M["tx_" + a] = tx[a].astype(float).replace(0, np.nan).reindex(ct).ffill().values
    c = pd.Series(M["tx_close"])
    M["tx_r"] = (c / c.shift(1) - 1).values
    for k in (5, 10, 20, 60, 200):
        M[f"tx_ma{k}"] = c.rolling(k).mean().values
    U = D["adv20"] >= POOL
    den = np.maximum(np.bincount(D["di"][U], minlength=T), 1)
    bc = lambda m: np.bincount(D["di"][m & U], minlength=T) / den  # noqa: E731
    M["breadth20"], M["breadth5"] = bc(D["AC"] > D["ma20"]), bc(D["AC"] > D["ma5"])
    M["adv_ratio"] = bc(D["r"] > 0)
    M["n_lu"] = np.bincount(D["di"][D["C"] >= D["LU"] - EPS], minlength=T).astype(float)
    M["u_r"] = np.bincount(D["di"][U], weights=np.nan_to_num(D["r"][U]), minlength=T) / den
    M["u_on"] = np.bincount(D["di"][U], weights=np.nan_to_num(D["on"][U]), minlength=T) / den
    # 美股：第 t 天台股開盤前已知（美國日期 < t）的最後一天漲跌
    for s in US:
        g = us[us["stock_id"] == s]
        q = g.set_index(pd.to_datetime(g["date"]))["adj_close"].astype(float).sort_index()
        q = q[q > 0]
        rr = q.pct_change()
        k = q.index.searchsorted(ct, side="left") - 1
        M[f"us_prev_{s}"] = np.where(k >= 1, rr.values[np.maximum(k, 0)], np.nan) if len(q) else np.full(T, np.nan)
    key = D["di"].astype(np.int64) * 1000 + D["ind"]
    strong = (D["r"] >= .05) & U
    s = pd.Series(strong.astype(int)).groupby(key).transform("sum").values
    D["ind_n5"] = s - strong
    D["ind_r"] = pd.Series(np.where(U, D["r"], np.nan)).groupby(key).transform("mean").values
    return D, M, names, U, key


# ---------- select_1.py 的 B 組 ----------

def close_features(D, M, U, key, gap_next: float):
    di, N, T = D["di"], len(D["di"]), len(M["date"])
    dt = M["date"]
    o = np.lexsort((di, D["sid"]))
    prev = np.full(N, -1)
    same = (D["sid"][o][1:] == D["sid"][o][:-1]) & (di[o][1:] - di[o][:-1] <= 5)
    prev[o[1:][same]] = o[:-1][same]
    P1 = lambda x: np.where(prev >= 0, np.asarray(x, float)[np.maximum(prev, 0)], np.nan)  # noqa: E731
    lg = lambda x: np.r_[np.nan, np.asarray(x, float)[:-1]]  # noqa: E731
    AC, AO = D["AC"], D["AO"]
    bar = {k: D[k] for k in ("r", "dy", "pos", "vr", "vr60", "body", "upsh", "lu", "vol20", "ret3", "ret5", "ret10",
                             "ret20", "ret60", "dy5", "dy20", "dy60", "ind_n5", "ind_r")}
    bar["amp"] = (D["H"] - D["L"]) / D["ref"]
    bar["touch"] = (D["H"] >= D["LU"] - EPS).astype(float)
    bar["vmax"] = D["V"] / D["vmax20"]
    for k in ("ma5", "ma10", "ma20", "ma60", "ma200", "bbu"):
        bar["c_" + k] = AC / D[k] - 1
    bar["bbw"] = D["bbu"] / D["ma20"] - 1
    bar["osc"], bar["dosc"] = D["osc"] / AC, (D["osc"] - D["posc"]) / AC
    for k in (20, 60, 120, 240):
        bar[f"c_hc{k}"] = AC / D[f"hc{k}"] - 1
    bar["r_x"] = D["r"] - M["u_r"][di]
    bar["r_ind"] = D["r"] - D["ind_r"]
    ind_on = pd.Series(np.where(U, D["on"], np.nan)).groupby(key).transform("mean").values
    both = {k: D[k] for k in ("on", "on5", "on20", "on60", "nlu20", "nlu5", "rng20", "maxr20", "maxr10", "pfv", "ptv",
                              "pdv", "pfv5", "ptv5")}
    both.update(ladv=np.log(D["adv20"]), lpx=np.log(D["ref"]), advch=D["adv20"] / D["adv60"],
                on_x=D["on"] - M["u_on"][di], ind_on=ind_on,
                o_hc20=AO / D["hc20"] - 1, o_hc60=AO / D["hc60"] - 1, o_bb=AO / D["pbbu"] - 1,
                o_ma20=AO / P1(D["ma20"]) - 1)
    uon = M["u_on"]
    m_close = {"tx_r": M["tx_r"], "tx_dy": M["tx_close"] / M["tx_open"] - 1, "b20": M["breadth20"],
               "b5": M["breadth5"], "advr": M["adv_ratio"], "nlu": np.log1p(M["n_lu"]), "u_r": M["u_r"],
               **{f"tx_{k}": M["tx_close"] / M[f"tx_ma{k}"] - 1 for k in (5, 20, 60, 200)},
               "txvol": roll(M["tx_r"], 20, "std"), "tx_ret5": M["tx_close"] / lag(M["tx_close"], 5) - 1}
    gapdays = np.r_[np.diff(dt.values).astype("timedelta64[D]").astype(float), gap_next]  # 到下一個交易日幾天（日曆先知道）
    m_open = {"tx_on": M["tx_open"] / lg(M["tx_close"]) - 1, "u_on": uon, "u_on5": roll(uon, 5),
              "u_on20": roll(uon, 20), "gap": gapdays, "dow": dt.dayofweek.values.astype(float)}
    m_open.update({f"us_prev_{s}": M[f"us_prev_{s}"] for s in US})
    MB = {**m_open, **m_close}
    fB = {**both, **bar, "pr": D["pr"], "pvr": D["pvr"], "plu": D["plu"]}
    assert T == len(MB["dow"])
    return bar, fB, MB


# ---------- minute_lib.py ----------

def bars60(y: pd.DataFrame, prices: pd.DataFrame) -> dict:
    """Yahoo 60 分 K（sid 整數、ymd、hm、o h l c v）對到日 K：缺的補、比例不同的縮放、和日 K 最高最低對不上的不用。"""
    y = y.rename(columns={"h": "h_"})
    y = y[(y["hm"] >= 900) & (y["hm"] < CUTOFF)].copy()
    y["h"] = y["hm"] // 100 - 9
    y["key"] = y["sid"].astype(np.int64) * 100000000 + y["ymd"]
    y = y.drop_duplicates(["key", "h"])
    ky, row = np.unique(y["key"].values, return_inverse=True)
    A = {}
    for a, b in (("BO", "o"), ("BH", "h_"), ("BL", "l"), ("BC", "c"), ("BV", "v")):
        m = np.full((len(ky), 5), np.nan)
        m[row, y["h"].values] = y[b].values
        A[a] = m
    p = prices[prices["stock_id"].str.fullmatch(COMMON) & (prices["open"] > 0) & (prices["close"] > 0)].copy()
    p["key"] = (p["stock_id"].astype(np.int64) * 100000000
                + p["date"].astype(str).str[:10].str.replace("-", "").astype(np.int64))
    p = p.set_index("key").reindex(ky)
    O, H, L, V = (p[k].values.astype(float) for k in ("open", "high", "low", "volume"))
    fo = np.full(len(ky), np.nan)
    for h in range(4, -1, -1):
        fo = np.where(np.isfinite(A["BO"][:, h]), A["BO"][:, h], fo)
    k = O / fo
    sc = np.abs(k - 1) > .003
    for a in ("BO", "BH", "BL", "BC"):
        x = np.where(sc[:, None], A[a] * k[:, None], A[a])
        t = tick(np.nan_to_num(x, nan=1.0))
        A[a] = np.where(sc[:, None], np.round(np.round(x / t) * t, 2), np.round(x, 2))
    A["BV"] = np.nan_to_num(A["BV"]) / np.where(sc, k, 1)[:, None]
    yh, yl = np.nanmax(A["BH"], 1), np.nanmin(A["BL"], 1)
    has = np.isfinite(O)
    t13 = np.isfinite(A["BC"][:, 4])
    good = (yh <= H * 1.002) & (yh >= H * .97) & (yl >= L * .998) & (yl <= L * 1.03)
    ok = has & t13 & good
    for h in range(1, 5):  # 中間缺的小時補前一根收盤
        pc = A["BC"][:, h - 1]
        for a in ("BO", "BH", "BL", "BC"):
            A[a][:, h] = np.where(np.isfinite(A[a][:, h]), A[a][:, h], pc)
    return {**A, "key": ky, "sid": ky // 100000000, "ymd": ky % 100000000, "V": V, "ok": ok}


def add_trailing(Y: dict) -> dict:
    """前 20 天的量校正（不含今天）。Yahoo 9 點那根大多沒有量，所以只用 10 點以後的。"""
    Y["BV"][:, 0] = 0
    cv = np.cumsum(Y["BV"], 1)
    s = pd.Series(Y["sid"])
    Y["CV"] = np.c_[np.zeros(len(cv)), cv]
    x = pd.Series(np.where((cv[:, 4] > 0) & Y["ok"], Y["V"] / np.where(cv[:, 4] > 0, cv[:, 4], 1), np.nan))
    Y["cal"] = x.groupby(s).transform(lambda q: q.shift(1).rolling(20, min_periods=5).median()).values
    tp = (Y["BH"] + Y["BL"] + Y["BC"]) / 3
    w = np.nansum(tp * Y["BV"], 1) / np.where(cv[:, 4] > 0, cv[:, 4], np.nan)
    Y["estTV"] = cv[:, 4] * Y["cal"] * w  # 13:24 時估的全天成交金額
    return Y


def find(Y, key):
    i = np.minimum(np.searchsorted(Y["key"], key), len(Y["key"]) - 1)
    return np.where(Y["key"][i] == key, i, -1)


# ---------- exec_lib.At1324：把今天的價量換成 13:24 看得到的 ----------

def cut_features(D, M, names, U, key, bar, fB, MB, Y, day: int):
    """回傳（個股特徵、大盤特徵、13:24 的價 P、有合格分 K 而且估得出量的 has）。只有第 day 格算出來的能用。"""
    di, T = D["di"], len(M["date"])
    dt = pd.DatetimeIndex(D["date"])
    nm = pd.Series(names).astype(np.int64).values
    i = find(Y, nm[D["sid"]] * 100000000 + (dt.year * 10000 + dt.month * 100 + dt.day).values.astype(np.int64))
    okb = (i >= 0) & Y["ok"][i]
    C, F, O, ref, LU, AC = (D[k] for k in ("C", "F", "O", "ref", "LU", "AC"))
    w = lambda a, z: np.where(okb, a[i], z)  # noqa: E731
    P = w(Y["BC"][:, 4], C)  # 沒有分 K 的用收盤（只影響大盤、產業平均；自己不會被選）
    H = np.maximum(w(np.nanmax(Y["BH"], 1), D["H"]), np.maximum(P, O))
    L = np.minimum(w(np.nanmin(Y["BL"], 1), D["L"]), np.minimum(P, O))
    cv = np.where(okb, Y["CV"][i, 5] * Y["cal"][i], np.nan)  # 估的全日量（股）
    tv = np.where(okb, Y["estTV"][i], np.nan)
    has = okb & np.isfinite(tv) & (tv > 0)
    A, e = P * F, P / C - 1
    r = P / ref - 1
    dA = A - AC
    den = np.maximum(np.bincount(di[U], minlength=T), 1)
    bc = lambda v: np.bincount(di[U], weights=np.nan_to_num(np.asarray(v, float)[U]), minlength=T) / den  # noqa: E731
    ma = {k: D[f"ma{k}"] + dA / k for k in (5, 10, 20, 60, 200)}
    u_r = bc(r)
    g2 = {"b20": bc(A > ma[20]), "b5": bc(A > ma[5]), "advr": bc(r > 0),
          "nlu": np.log1p(np.bincount(di[P >= LU - EPS], minlength=T).astype(float)), "u_r": u_r}
    strong = (r >= .05) & U
    n5 = pd.Series(strong.astype(int)).groupby(key).transform("sum").values - strong
    ind_r = pd.Series(np.where(U, r, np.nan)).groupby(key).transform("mean").values
    # 加權指數在 13:24 的估計：前 60 天的迴歸係數 × 13:24 到收盤的個股漲跌
    tsmc, tx_r = nm[D["sid"]] == 2330, M["tx_r"]
    oth = ~tsmc & ~D["tpex"] & U
    adv = np.where(np.isfinite(D["adv20"]), D["adv20"], 0)
    wav = lambda x: (np.bincount(di[oth], weights=(x * adv)[oth], minlength=T)  # noqa: E731
                     / np.maximum(np.bincount(di[oth], weights=adv[oth], minlength=T), 1))
    one = lambda x: np.bincount(di[tsmc], weights=np.asarray(x, float)[tsmc], minlength=T)  # noqa: E731
    cr = np.nan_to_num(D["r"])
    x1, x2 = np.c_[one(cr), wav(cr)], np.c_[one(C / P - 1), wav(C / P - 1)]
    sh = np.zeros(T)
    q = slice(max(day - 60, 0), day)
    b = np.linalg.lstsq(np.c_[x1[q], np.ones(day - q.start)], np.nan_to_num(tx_r[q]), rcond=None)[0]
    sh[day] = b[:2] @ x2[day]
    c0 = M["tx_close"]
    c1 = c0 / (1 + sh)
    txr = c1 / np.r_[np.nan, c0[:-1]] - 1
    txvol = np.full(T, np.nan)
    txvol[day] = np.std(np.r_[tx_r[day - 19:day], txr[day]], ddof=1)
    g2.update(tx_r=txr, tx_dy=c1 / M["tx_open"] - 1, txvol=txvol, tx_ret5=c1 / lag(c0, 5) - 1,
              **{f"tx_{k}": c1 / (M[f"tx_ma{k}"] + (c1 - c0) / k) - 1 for k in (5, 20, 60, 200)})
    assert set(g2) <= set(MB)
    rg = H - L
    b = {"r": r, "dy": P / O - 1, "pos": np.where(rg > EPS, (P - L) / np.where(rg > EPS, rg, 1), 1.),
         "vr": tv / D["adv20"], "vr60": cv / D["v60"], "vmax": cv / D["vmax20"],
         "body": (P - O) / ref, "upsh": (H - np.maximum(P, O)) / ref, "amp": rg / ref,
         "touch": (H >= LU - EPS).astype(float), "lu": (P >= LU - EPS).astype(float), "ind_n5": n5, "ind_r": ind_r}
    for k in (3, 5, 10, 20, 60):
        b[f"ret{k}"] = (1 + D[f"ret{k}"]) * (1 + e) - 1
    for k in (5, 20, 60):
        b[f"dy{k}"] = D[f"dy{k}"] + (b["dy"] - D["dy"]) / k
    for k in (5, 10, 20, 60, 200):
        b[f"c_ma{k}"] = A / ma[k] - 1
    rest = 19 * ((D["bbu"] - D["ma20"]) / 2) ** 2 + 20 * D["ma20"] ** 2 - AC ** 2  # 其他 19 天的平方和
    sd = np.sqrt(np.maximum(rest + A ** 2 - 20 * ma[20] ** 2, 0) / 19)
    b["c_bbu"], b["bbw"] = A / (ma[20] + 2 * sd) - 1, 2 * sd / ma[20]
    m0 = np.log1p(np.maximum(D["ret20"], -.99)) / 20 + D["vol20"] ** 2 / 2  # 20 日平均日報酬（近似）
    m1 = m0 + (r - D["r"]) / 20
    b["vol20"] = np.sqrt(np.maximum(19 * D["vol20"] ** 2 + 20 * m0 ** 2 - D["r"] ** 2 + r ** 2 - 20 * m1 ** 2, 0) / 19)
    osc = D["osc"] + dA * (2 / 13 - 2 / 27) * .8
    b["osc"], b["dosc"] = osc / A, (osc - D["posc"]) / A
    for k in (20, 60, 120, 240):
        b[f"c_hc{k}"] = A / D[f"hc{k}"] - 1
    b["r_x"], b["r_ind"] = r - u_r[di], r - ind_r
    assert set(b) == set(bar), set(b) ^ set(bar)
    return {**fB, **b}, {**MB, **g2}, P, has


# ---------- 對外 ----------

@dataclass
class Side:
    """一種資訊（收盤或 13:24）的輸入：X 每列一檔、照 stock_id 排；g 是當天大盤那一列。"""
    X: np.ndarray
    x_names: list[str]
    g: np.ndarray
    g_names: list[str]
    can: np.ndarray  # 可以選的（還沒看除權息預告）


@dataclass
class DayFeatures:
    day: str
    stock_id: np.ndarray
    pool: np.ndarray  # 前 20 日平均成交金額 1 億以上
    price: np.ndarray  # 13:24 的價；沒有分 K 的是收盤
    has: np.ndarray  # 有合格的分 K
    close_px: np.ndarray
    limit_up: np.ndarray  # 收盤鎖漲停
    close: Side
    cut: Side | None

    @property
    def usable(self) -> float:
        return float((self.pool & self.has).sum() / max(self.pool.sum(), 1))

    @property
    def same_as_close(self) -> float:
        """13:24 的價和收盤一模一樣的比例。平常三四成；快 100% 代表來源把收盤價混進 13 點那根，不能用。"""
        m = self.pool & self.has
        return float((np.abs(self.price - self.close_px)[m] < EPS).mean()) if m.any() else 0.0


def _side(f, m, rows, day, can) -> Side:
    X = np.column_stack([np.asarray(v, float)[rows] for v in f.values()]
                        + [np.full(len(rows), np.asarray(v, float)[day]) for v in m.values()]).astype(np.float32)
    X[~np.isfinite(X)] = np.nan
    g = np.array([np.asarray(v, float)[day] for v in m.values()])
    g[~np.isfinite(g)] = np.nan
    return Side(X, [*f, *m], g, list(m), can)


def pool_ids(day: str, prices: pd.DataFrame) -> tuple[list[str], list[str]]:
    """day 這天要抓分 K 的代號：（能買的那些，其他曾經到過 1 億的）。後面那些只影響大盤漲停家數，抓不到也沒關係。"""
    p = prices[prices["stock_id"].str.fullmatch(COMMON) & (prices["open"] > 0) & (prices["close"] > 0)
               & (prices["high"] > 0) & (prices["low"] > 0)].sort_values(["stock_id", "date"])
    a = p.groupby("stock_id")["turnover"].transform(lambda x: x.astype(float).rolling(20).mean())
    g = p.assign(a=a, prev=a.groupby(p["stock_id"]).shift(1), date=p["date"].astype(str).str[:10])
    now = g[(g["date"] == day)].set_index("stock_id")
    first = sorted(now.index[now["prev"] >= POOL])
    ever = set(g.loc[g["a"] >= POOL, "stock_id"])
    return first, sorted((ever & set(now.index[now["prev"] >= MIN_ADV])) - set(first))


def compute(day: str, next_day: str, prices, actions, inst, stocks, us, bars=None) -> DayFeatures:
    """day 這天的特徵。prices 等只能有 day 以前（含）的列；next_day＝下一個交易日（照日曆）。"""
    with np.errstate(all="ignore"):
        for t, k in ((prices, "行情"), (actions, "公司行動"), (inst, "法人")):
            if len(t) and str(t["date"].max())[:10] > day:
                raise ValueError(f"{k}有 {day} 以後的資料")
        D, M, names, U, key = load(prices, actions, inst, stocks, us)
        d = len(M["date"]) - 1
        if str(M["date"][d].date()) != day:
            raise ValueError(f"沒有 {day} 的行情")
        gap = (pd.Timestamp(next_day) - pd.Timestamp(day)).days
        bar, fB, MB = close_features(D, M, U, key, float(gap))
        rows = np.where(D["di"] == d)[0]
        lu = D["C"] >= D["LU"] - EPS
        close = _side(fB, MB, rows, d, (U & (D["C"] < D["LU"] - EPS))[rows])
        P, has, cut = D["C"], np.zeros(len(D["di"]), bool), None
        if bars is not None and len(bars):
            Y = add_trailing(bars60(bars, prices))
            f24, m24, P, has = cut_features(D, M, names, U, key, bar, fB, MB, Y, d)
            cut = _side(f24, m24, rows, d, (U & has & (P < D["LU"] - EPS))[rows])
        return DayFeatures(day, names[D["sid"][rows]], U[rows], P[rows], has[rows], D["C"][rows], lu[rows], close, cut)
