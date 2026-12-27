"""隔日沖第二輪共用程式（規則見 SPEC2.md）。台股個股日 K 面板＋評估函式。
    from lib import *          # research_flip/r2 要在 sys.path
    D, M, X = load(db)         # D：每列＝某檔某個有成交日；M：大盤（用 D["di"] 對）；X：雜項
    L = Log(D, M, X); L.ev("名稱", sel, ...); L.save(out)
預設只看得到 2024-12-31 以前（買進和賣出都在這之前）；2025 起是鎖住的驗證段，只有環境變數 LOCKBOX=1 才讀得到。
"""
import json
import os
import sqlite3
import time

import numpy as np
import pandas as pd

LOCK = pd.Timestamp("2025-01-01")
SEG = {"dev": ("2016-01-01", "2022-01-01"), "val": ("2022-01-01", "2025-01-01"), "lock": ("2025-01-01", "2100-01-01")}
F6, F1 = 0.001425 * 0.6, 0.001425
# (買方成本, 賣方成本)；c2 是主成本。c3＝手續費不打折＋每邊 0.1% 滑價；cf＝個股期貨假設
COST = {"c0": (0, 0), "c1": (F6, F6 + .003), "c2": (F6 + .001, F6 + .004), "c3": (F1 + .001, F1 + .004), "cf": (.00122, .00122)}
EPS = 1e-6
T0 = time.time()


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


def lead(x, k=1):
    y = np.full(len(x), np.nan)
    if len(x) > k:
        y[:-k] = x[k:]
    return y


def roll(x, n, f="mean"):
    return getattr(pd.Series(x).rolling(n, min_periods=n), f)().values


def _ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().values


def _one(d, ca):
    O, H, L, C, TV, VO = (d[k].values.astype(float) for k in ("open", "high", "low", "close", "turnover", "volume"))
    n, dt = len(C), d.date.values
    ref, ev, step, yld = lag(C), np.zeros(n, bool), np.ones(n), np.zeros(n)
    if ca is not None:
        k = np.searchsorted(dt, ca.date.values)
        for kk, b, a, kind in zip(k, ca.before_price.values, ca.after_price.values, ca.kind.values):
            if 0 < kk < n and 0.02 < a / b < 50:
                ref[kk] = ref[kk] * a / b if ev[kk] else a
                step[kk] *= a / b
                if kind == "dividend":
                    yld[kk] += 1 - a / b
                ev[kk] = True
    F = np.r_[np.cumprod(step[::-1])[::-1][1:], 1.0]
    LU, LD = floor_tick(np.nan_to_num(ref * 1.1)), ceil_tick(np.nan_to_num(ref * 0.9))
    LU[~np.isfinite(ref)] = np.nan
    LD[~np.isfinite(ref)] = np.nan
    AO, AH, AL, AC = O * F, H * F, L * F, C * F
    ook, cok = O > LD + EPS, C > LD + EPS
    first = np.where(ook, AO, np.where(cok, AC, np.nan))
    sell = first.copy()
    for k in range(1, 10):
        sell = np.where(np.isnan(sell), np.r_[first[k:], np.full(min(k, n), np.nan)][:n], sell)
    sell = np.where(np.isnan(sell), np.r_[AC[9:], np.full(min(9, n), AC[-1])][:n], sell)   # 從這天開盤開始賣
    sellc = np.where(cok, AC, np.r_[sell[1:], AC[-1]])                                       # 從這天收盤開始賣
    adv20, adv60, v20, v60 = lag(roll(TV, 20)), lag(roll(TV, 60)), lag(roll(VO, 20)), lag(roll(VO, 60))
    r, on, dy = C / ref - 1, O / ref - 1, C / O - 1
    rng = H - L
    lu = (C >= LU - EPS).astype(float)
    ma20, sd20 = roll(AC, 20), roll(AC, 20, "std")
    dif = _ema(AC, 12) - _ema(AC, 26)
    osc = dif - _ema(dif, 9)
    f = {"date": dt, "O": O, "H": H, "L": L, "C": C, "V": VO, "TV": TV, "ref": ref, "LU": LU, "LD": LD, "F": F, "AO": AO, "AH": AH, "AL": AL, "AC": AC,
         "ev1": lead(ev.astype(float)) == 1, "ev2": lead(ev.astype(float), 2) == 1, "ev3": lead(ev.astype(float), 3) == 1, "yld1": np.nan_to_num(lead(yld)),
         "adv20": adv20, "adv60": adv60, "v20": v20, "v60": v60, "vmax20": lag(roll(VO, 20, "max")), "age": np.arange(n, dtype=float), "pc": lag(C),
         "r": r, "on": on, "dy": dy, "pos": np.where(rng > EPS, (C - L) / np.where(rng > EPS, rng, 1), 1.0), "vr": TV / adv20, "vr60": VO / v60,
         "body": (C - O) / ref, "upsh": (H - np.maximum(C, O)) / ref, "lu": lu, "plu": lag(lu), "pr": lag(r), "pvr": lag(TV / adv20),
         "nlu20": lag(roll(lu, 20, "sum")), "nlu5": lag(roll(lu, 5, "sum")), "rng20": lag(roll(AC, 20, "max") / roll(AC, 20, "min")) - 1,
         "maxr20": lag(roll(r, 20, "max")), "maxr10": lag(roll(r, 10, "max")), "vol20": roll(r, 20, "std"),
         "ma5": roll(AC, 5), "ma10": roll(AC, 10), "ma20": ma20, "ma60": roll(AC, 60), "ma200": roll(AC, 200),
         "bbu": ma20 + 2 * sd20, "pbbu": lag(ma20 + 2 * sd20), "osc": osc, "posc": lag(osc)}
    for k in (20, 60, 120, 240):
        f[f"hc{k}"], f[f"hh{k}"] = lag(roll(AC, k, "max")), lag(roll(AH, k, "max"))     # 前 k 日最高收盤／最高價（不含今天）
    for k in (1, 3, 5, 10, 20, 60):
        f[f"ret{k}"] = AC / lag(AC, k) - 1
    for k in (5, 20, 60):
        f[f"on{k}"], f[f"dy{k}"] = roll(on, k), roll(dy, k)
    for k in (1, 2, 3):
        f[f"O{k}"], f[f"H{k}"], f[f"L{k}"], f[f"C{k}"] = lead(AO, k), lead(AH, k), lead(AL, k), lead(AC, k)
        f[f"so{k}"], f[f"sc{k}"] = lead(sell, k), lead(sellc, k)          # 第 t+k 天開盤／收盤開始賣，考慮跌停賣不掉
    f["LU1"], f["LD1"] = lead(LU * F), lead(LD * F)
    f["stuck1"] = lead((~ook).astype(float)) == 1
    fv, tv, dv = (d[k].values * C for k in ("foreign_net", "trust_net", "dealer_net"))
    f["fv"], f["ttv"], f["dv"] = fv / adv20, tv / adv20, dv / adv20      # 今天的，收盤後才公布！買進時不能用
    f["pfv"], f["ptv"], f["pdv"] = lag(fv) / adv20, lag(tv) / adv20, lag(dv) / adv20
    f["pfv5"], f["ptv5"] = lag(roll(fv, 5, "sum")) / adv20, lag(roll(tv, 5, "sum")) / adv20
    dts = pd.DatetimeIndex(dt)
    f["nd"] = lead(dts.values.astype("datetime64[D]").astype(float))    # 下一個有成交日（天數）
    return f


def load(db, min_adv=2e7, start="2015-07-01"):
    unlocked = os.environ.get("LOCKBOX") == "1"
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    cut = "2100-01-01" if unlocked else "2025-01-01"
    p = pd.read_sql("SELECT stock_id, date, open, high, low, close, volume, turnover FROM prices WHERE date >= '2014-06-01' AND date < ?", con, params=(cut,))
    p["date"] = pd.to_datetime(p.date)
    ix = p[p.stock_id.isin(["TAIEX", "0050", "00631L"])].copy()
    p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}") & (p.open > 0) & (p.close > 0) & (p.high > 0) & (p.low > 0)]
    ca = pd.read_sql("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions", con)
    ca["date"] = pd.to_datetime(ca.date)
    ca = ca[(ca.before_price > 0) & (ca.after_price > 0)].sort_values("date", kind="stable")
    inst = pd.read_sql("SELECT stock_id, date, foreign_net, trust_net, dealer_net FROM institutional WHERE date >= '2015-01-01' AND date < ?", con, params=(cut,))
    inst["date"] = pd.to_datetime(inst.date)
    st = pd.read_sql("SELECT stock_id, name, market, industry FROM stocks", con).set_index("stock_id")
    us = pd.read_sql("SELECT stock_id, date, adj_close FROM us_prices WHERE date < ?", con, params=(cut,))
    con.close()
    p = p.merge(inst, on=["stock_id", "date"], how="left").sort_values(["stock_id", "date"], kind="stable").reset_index(drop=True)
    cal = np.sort(p.date.unique())
    cby = {s: g for s, g in ca.groupby("stock_id")}
    parts, sids = {}, []
    for sid, d in p.groupby("stock_id", sort=True):
        if len(d) < 130:
            continue
        f = _one(d, cby.get(sid))
        k = (f["age"] >= 120) & (f["date"] >= np.datetime64(start)) & (f["adv20"] >= min_adv) & (f["pc"] >= 5)
        if k.any():
            for a, v in f.items():
                parts.setdefault(a, []).append(v[k])
            sids.append((sid, int(k.sum())))
    D = {a: np.concatenate(v) for a, v in parts.items()}
    names = np.array([s for s, _ in sids])
    D["sid"] = np.repeat(np.arange(len(names)), [n for _, n in sids])
    o = np.lexsort((D["sid"], D["date"]))
    D = {a: v[o] for a, v in D.items()}
    D["di"] = np.searchsorted(cal, D["date"])
    ind = pd.Series(names).map(st.industry).fillna("無").values
    D["ind"] = pd.factorize(ind)[0][D["sid"]]
    nm = pd.Series(names).map(st.name).fillna("").astype(str)
    D["ky"] = nm.str.contains("KY").values[D["sid"]]
    D["tpex"] = (pd.Series(names).map(st.market).values == "tpex")[D["sid"]]
    ct = pd.DatetimeIndex(cal)
    T = len(ct)
    M = {"date": ct}
    tx = ix[ix.stock_id == "TAIEX"].set_index("date").sort_index()
    for a in ("open", "high", "low", "close"):
        M["tx_" + a] = tx[a].astype(float).replace(0, np.nan).reindex(ct).ffill().values
    c = pd.Series(M["tx_close"])
    M["tx_r"] = (c / c.shift(1) - 1).values
    for k in (5, 10, 20, 60, 200):
        M[f"tx_ma{k}"] = c.rolling(k).mean().values
    U = D["adv20"] >= 1e8
    den = np.maximum(np.bincount(D["di"][U], minlength=T), 1)
    bc = lambda m: np.bincount(D["di"][m & U], minlength=T) / den  # noqa: E731
    M["breadth20"], M["breadth5"] = bc(D["AC"] > D["ma20"]), bc(D["AC"] > D["ma5"])    # 站上 20／5 日線的比例（今天收盤）
    M["adv_ratio"] = bc(D["r"] > 0)
    M["n_lu"] = np.bincount(D["di"][D["C"] >= D["LU"] - EPS], minlength=T).astype(float)
    M["u_r"] = np.bincount(D["di"][U], weights=np.nan_to_num(D["r"][U]), minlength=T) / den
    M["u_on"] = np.bincount(D["di"][U], weights=np.nan_to_num(D["on"][U]), minlength=T) / den
    # 美股：us_prev＝第 t 天台股開盤前已知（美國日期 < t）的最後一天報酬；us_next＝買進之後才發生的那一晚（進場不能用，出場可以）
    X = {"cal": cal, "names": names, "us": {}, "index_px": ix}
    for s, g in us.groupby("stock_id"):
        q = g.set_index(pd.to_datetime(g.date)).adj_close.astype(float).sort_index()
        q = q[q > 0]
        rr = q.pct_change()
        k = q.index.searchsorted(ct, side="left") - 1
        lv = np.where(k >= 0, q.values[np.maximum(k, 0)], np.nan)
        M[f"us_prev_{s}"] = np.where(k >= 1, rr.values[np.maximum(k, 0)], np.nan)
        nx = np.r_[lv[1:], np.nan]
        M[f"us_next_{s}"] = nx / lv - 1       # 台股 t 收盤到 t+1 開盤之間美股新增的報酬
        X["us"][s] = len(q)
    M["gapdays"] = np.r_[np.diff(ct.values).astype("timedelta64[D]").astype(float), np.nan]     # 到下一個交易日幾天（3＝一般週末）
    key = D["di"].astype(np.int64) * 1000 + D["ind"]
    strong = (D["r"] >= .05) & U
    s = pd.Series(strong.astype(int)).groupby(key).transform("sum").values
    D["ind_n5"] = s - strong                                                                     # 同產業「其他」漲 5% 以上的檔數
    D["ind_r"] = pd.Series(np.where(U, D["r"], np.nan)).groupby(key).transform("mean").values
    D["notlu"] = D["C"] < D["LU"] - EPS
    X["locked"] = not unlocked
    print(f"[lib] {len(D['di'])} 列 {ct[0].date()}～{ct[-1].date()} 鎖住={not unlocked} us={X['us']} {time.time()-T0:.0f}s", flush=True)
    return D, M, X


def net(g, c):
    b, s = COST[c]
    return (1 + g) * (1 - s) / (1 + b) - 1


def nw_t(x, L=5):
    x = np.asarray(x, float)
    n = len(x)
    if n < 20:
        return None
    e = x - x.mean()
    v = e @ e / n
    for k in range(1, min(L, n - 1) + 1):
        v += 2 * (1 - k / (L + 1)) * (e[k:] @ e[:-k]) / n
    return round(float(x.mean() / np.sqrt(v / n)), 2) if v > 0 else None


_p = lambda x: None if x is None or not np.isfinite(x) else round(100 * float(x), 3)  # noqa: E731


def topn(D, score, n, base):
    """每天在 base 裡取 score 最高 n 檔。"""
    m = np.zeros(len(score), bool)
    k = np.where(base & np.isfinite(score))[0]
    if len(k) == 0:
        return m
    o = k[np.lexsort((D["sid"][k], -score[k], D["di"][k]))]
    st = np.r_[0, np.where(np.diff(D["di"][o]))[0] + 1]
    rk = np.arange(len(o)) - np.repeat(st, np.diff(np.r_[st, len(o)]))
    m[o[rk < n]] = True
    return m


class Log:
    def __init__(self, D, M, X, tag=""):
        self.D, self.M, self.X, self.tag, self.R, self.TR = D, M, X, tag, {}, {}
        self.dt = pd.DatetimeIndex(X["cal"])

    def seg_stats(self, g, di):
        o = {"n": len(g), "days": int(len(np.unique(di))), "gross": _p(g.mean()), "gross_win": round(100 * float((g > 0).mean()), 1)}
        for c in ("c1", "c2", "c3", "cf"):
            x = net(g, c)
            dm = pd.Series(x).groupby(di).mean().values
            o[c] = {"mean": _p(x.mean()), "win": round(100 * float((x > 0).mean()), 1), "day_mean": _p(dm.mean()), "t": nw_t(dm)}
        x = net(g, "c2")
        w = x > 0
        o["avg_win"], o["avg_loss"] = _p(x[w].mean()) if w.any() else None, _p(x[~w].mean()) if (~w).any() else None
        o["worst1"] = _p(np.quantile(x, .01))
        return o

    def ev(self, name, sel, entry=None, exit_=None, univ=None, no_event=True, hold=1, keep=False, allow_lu=False, note=None):
        """sel：布林，第 t 天買的列。entry：還原後買價（預設今天收盤，且自動剔除收盤鎖漲停；allow_lu=True 才不剔）。
        exit_：還原後賣價（預設 so1＝隔天開盤，已含跌停賣不掉）。no_event：剔除持有期間有除權息的。"""
        D = self.D
        s = sel & ((D["adv20"] >= 1e8) if univ is None else univ) & (D["date"] >= np.datetime64("2016-01-01"))
        if entry is None and not allow_lu:
            s = s & D["notlu"]
        if no_event:
            for h in range(1, hold + 1):
                s = s & ~D[f"ev{h}"]
        e = D["AC"] if entry is None else entry
        x = D["so1"] if exit_ is None else exit_
        k = np.where(s & np.isfinite(e) & np.isfinite(x) & (e > 0))[0]
        g, di = x[k] / e[k] - 1, D["di"][k]
        bad = np.abs(g) > .25 * hold                    # 資料錯（漏掉的分割減資）才會超過
        k, g, di = k[~bad], g[~bad], di[~bad]
        out = {"note": note} if note else {}
        for q, (a, b) in SEG.items():
            m = (D["date"][k] >= np.datetime64(a)) & (D["date"][k] < np.datetime64(b))
            if m.any():
                out[q] = self.seg_stats(g[m], di[m])
        if len(k):
            y = self.dt.year.values[di]
            nt = net(g, "c2")
            out["by_year"] = {int(v): [int((y == v).sum()), _p(g[y == v].mean()), _p(nt[y == v].mean())] for v in np.unique(y)}
            out["stuck_pct"] = round(100 * float(D["stuck1"][k].mean()), 2)
        self.R[name] = out
        if keep:
            self.TR[name] = (k, g, di)
        z = lambda q: (f"{q}: n{out[q]['n']} 毛{out[q]['gross']} c2 {out[q]['c2']['mean']} 勝{out[q]['c2']['win']} t{out[q]['c2']['t']} cf{out[q]['cf']['mean']}" if q in out else f"{q}: 0")  # noqa: E731
        print(f"{name[:46]:<46} | {z('dev')} | {z('val')}" + (f" | {z('lock')}" if "lock" in out else ""), flush=True)
        return out

    def save(self, path, **extra):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        json.dump({"tag": self.tag, "locked": self.X["locked"], "n_trials": len(self.R), **extra, "results": self.R}, open(path, "w"), ensure_ascii=False, indent=1)
        print(f"[lib] 存 {path}：{len(self.R)} 個設定 {time.time()-T0:.0f}s")


def account(D, dt, trades, capital, slots, lot, fee=F1, minfee=20, slip=.001, tax=.003, rank=None, seed=0):
    """小資金模擬。trades＝(k, g, di)（Log.ev(keep=True)）。每天最多 slots 檔、每檔 capital/slots 元。
    lot="board" 只買整張（1,000 股），錢不夠買一張就跳過；"odd" 零股。手續費每筆有低消 minfee。隔天賣掉，錢可再用（T+2 淨額交割）。
    rank：k 對應的排序分數（大的先買）；沒給就隨機。回傳年化、最大跌幅、交易次數、手續費占比等。"""
    k, g, di = trades
    rng = np.random.default_rng(seed)
    sc = rng.random(len(k)) if rank is None else rank[k]
    o = np.lexsort((-sc, di))
    k, g, di = k[o], g[o], di[o]
    eq, curve, nt, skip, feesum, wins = float(capital), [], 0, 0, 0.0, 0
    st = np.r_[0, np.where(np.diff(di))[0] + 1, len(di)]
    first, last = dt[di[0]], dt[di[-1]]
    for a, b in zip(st[:-1], st[1:]):
        cash, pnl, used = eq, 0.0, 0
        for j in range(a, b):
            if used >= slots:
                break
            px = D["C"][k[j]]
            sh = int((eq / slots) // (px * (1 + fee + slip)))
            sh = sh // 1000 * 1000 if lot == "board" else min(sh, 999) if lot == "odd1" else sh
            if sh <= 0 or sh * px > cash:
                skip += 1
                continue
            buy, sell = sh * px, sh * px * (1 + g[j])
            f = max(minfee, buy * fee) + max(minfee, sell * fee)
            p_ = sell - buy - f - sell * tax - (buy + sell) * slip
            feesum += f
            cash -= buy
            pnl += p_
            wins += p_ > 0
            nt += 1
            used += 1
        eq += pnl
        curve.append(eq)
        if eq < capital * .05:
            break
    c = np.array(curve)
    y = max((last - first).days / 365.25, .1)
    pk = np.maximum.accumulate(np.r_[capital, c])[1:]
    return {"end": round(eq), "cagr": round(100 * ((max(eq, 1) / capital) ** (1 / y) - 1), 1), "mdd": round(100 * float((c / pk - 1).min()), 1), "trades": nt, "skipped": skip,
            "win": round(100 * wins / max(nt, 1), 1), "fee_pct_of_capital_per_year": round(100 * feesum / capital / y, 1), "years": round(y, 2)}
