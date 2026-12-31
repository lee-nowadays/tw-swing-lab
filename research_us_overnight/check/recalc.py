"""獨立重算（只看 SPEC.md 寫的，沒看過主程式）。長表、逐檔算訊號，不組寬表。
用法：python -u recalc.py <data_dir> <out.json>；只輸出彙總數字。"""
import json, os, sys, time
import numpy as np, pandas as pd

T0 = time.time()
np.seterr(all="ignore")
ETFS = ["SPY", "QQQ", "IWM", "SMH", "TQQQ"]
VIX = "^VIX"
FEE = {"A": 0.2, "E": 16.2}
SLIP = {"SPY": (1, 3), "QQQ": (1, 3), "ETF": (2, 5), "STK": (5, 10)}      # (主成本, 壓力)
PERIODS = {"front": ("2005-01-01", "2015-12-31"), "back": ("2016-01-01", "2099-12-31")}
STK = ["S2", "S3", "S5", "S7", "S8"]
NPICK, SEED, NCHECK = 10, 20261231, 30

CHOICES = [
 "交易日曆＝SPY 有資料的日子；個股的「下一個交易日」必須是日曆上的下一天，沒有（停牌、下市）就那筆不算，該格放現金、不收成本，另列筆數",
 "先挑滿 10 檔再看隔天資料好不好；壞資料那格放現金，不遞補（遞補等於先知道隔天）",
 "壞資料看的是賣出日（t+1）的開盤和高低點；隔夜報酬 <-60% 或 >+100% 用含 0.7 股利的 R；ETF 同樣處理，那晚算 0",
 "a 版：訊號、成分股名單、>=5 元、>=252 根K棒全用 t-1（前一個日曆日必須有資料），只額外要求 t 當天有收盤價；b 版全用 t",
 ">=5 美元做兩套：actual＝用 split 欄把分割還原倒回當時真正的股價（照字面意思，為主）；adjusted＝直接拿 Yahoo 還原後收盤比 5 元。主程式若用後者請跟 adjusted 比",
 "至少 252 天歷史＝到訊號日（含）為止該檔有 >=252 根日K；資料用到 1993 起的K棒暖身",
 "S1：t-1 母體裡、隔天資料正常的全部等權重；每筆平均＝所有筆合併平均，另列每晚平均",
 "S2：最近 20 個隔夜 R（含 0.7 股利，賣出日在訊號日或以前）平均，壞的略過、至少要 15 個",
 "S3/S5 漲跌＝收盤比前一根收盤（不含股利）；20 日均量不含當天；收在上面 20%＝(C-L)/(H-L)>=0.8，H=L 不算",
 "S7：60 個收盤到收盤日報酬的標準差（ddof=1，要滿 60）；S8：C(t)/C(t-20)-1",
 "同分照代號字母順序；門檻都含等號（>=、<=），E6/E7/E8 用嚴格 > 或 <",
 "E6 的 200 日均線含訊號日當天，要滿 200；E8 的 VIX 缺值用前一個值補",
 "TQQQ 前段晚數從 2010-06-01 起算，不是把前面當 0",
 "淨報酬＝R 減成本（直接相減）；沒買的晚上 0、不收成本；個股每檔固定 10%",
 "年化＝累積^(252/晚數)-1（另附用日曆年數算的）；夏普＝平均/標準差(ddof=1)*sqrt(252)；最大跌幅從 1 開始、每晚結一次",
 "Newey-West t：每晚淨報酬（含沒買的 0）、Bartlett 權重 1-k/6、k=1..5、不做小樣本修正",
 "一直抱：C(t+1)+0.7*股利(t+1) 比 C(t)，照買進日歸段、不扣成本、不做壞資料過濾",
 "成分股：用日期 <= 當天的最後一列；代號 . 換成 -；日期重複取最後一列",
]


def log(*a): print(f"[{time.time()-T0:6.1f}s]", *a, flush=True)


def r_(x, k=4):
    x = float(x)
    return round(x, k) if np.isfinite(x) else None


# ---------- 讀資料成長表 ----------
def load(d):
    b = pd.read_csv(os.path.join(d, "bars.csv.gz"), dtype={"ticker": "category", "date": "category",
        **{k: "float64" for k in ("open", "high", "low", "close", "volume", "div", "split")}}, keep_default_na=False, na_values=[""])
    raw_rows = len(b)
    cats = b["ticker"].cat.categories
    cal = np.sort(b.loc[b["ticker"] == "SPY", "date"].astype(str).unique())
    pos = pd.Series(np.arange(len(cal)), index=cal)
    dmap = pos.reindex(b["date"].cat.categories.astype(str)).fillna(-1).to_numpy().astype(np.int64)
    b["d"] = dmap[b["date"].cat.codes.to_numpy()]
    b["k"] = b["ticker"].cat.codes.to_numpy().astype(np.int64)
    off = int((b["d"] < 0).sum())
    b = b[(b["d"] >= 0) & (b["close"] > 0)].drop(columns=["ticker", "date"])
    b = b.sort_values(["k", "d"], kind="stable")
    dup = b.duplicated(["k", "d"], keep="last"); ndup = int(dup.sum())
    b = b[~dup]
    A = {c: b[c].to_numpy() for c in b.columns}
    A["div"] = np.nan_to_num(A["div"]); A["split"] = np.nan_to_num(A["split"])
    starts = np.flatnonzero(np.r_[True, A["k"][1:] != A["k"][:-1]])
    A["starts"], A["ends"] = starts, np.r_[starts[1:], len(b)]
    return A, np.array(cats.astype(str)), cal, {"rows_raw": raw_rows, "rows_off_spy_calendar": off, "dup_rows": ndup, "rows_used": len(b), "tickers": len(starts)}


def membership(d, names, cal, A):
    m = pd.read_csv(os.path.join(d, "members.csv"), dtype=str)
    m["date"] = pd.to_datetime(m["date"]).dt.strftime("%Y-%m-%d")
    m = m.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    snap = np.searchsorted(m["date"].to_numpy().astype(str), cal.astype(str), side="right") - 1
    code = {n: i for i, n in enumerate(names)}
    K = len(names)
    need = set(snap[snap >= 0].tolist())
    keys, size = [], np.zeros(len(m), int)
    for s in sorted(need):
        ts = {t.strip().replace(".", "-") for t in m["tickers"].iat[s].split(",") if t.strip()}
        size[s] = len(ts)
        keys.extend(s * K + code[t] for t in ts if t in code)
    keys = np.unique(np.array(keys, dtype=np.int64))
    q = snap[A["d"]].astype(np.int64) * K + A["k"]
    p = np.minimum(np.searchsorted(keys, q), len(keys) - 1)
    mem = (keys[p] == q) & (snap[A["d"]] >= 0)
    memsize = np.where(snap >= 0, size[np.maximum(snap, 0)], 0)
    return mem, memsize


# ---------- 逐檔算 ----------
def overnight(A):
    """列 i 的隔夜報酬（前一列收盤買、這一列開盤賣）；壞的是 NaN。"""
    o, h, l, c, d = A["open"], A["high"], A["low"], A["close"], A["d"]
    n = len(c); first = np.zeros(n, bool); first[A["starts"]] = True
    pc = np.r_[np.nan, c[:-1]]; pc[first] = np.nan
    contig = np.r_[False, d[1:] == d[:-1] + 1] & ~first
    with np.errstate(all="ignore"):
        r = (o + 0.7 * A["div"]) / pc - 1
        b_open = ~(o > 0)
        b_range = ~b_open & ((o > h * 1.001) | (o < l * 0.999))
        b_ext = ~b_open & ((r < -0.6) | (r > 1.0))
    bad = b_open | b_range | b_ext
    return np.where(contig & ~bad, r, np.nan), contig, pc, {"open_le0_or_nan": b_open, "open_outside_range": b_range, "extreme": b_ext}


def signals(A, on, which):
    """回傳各買法分數（越大越優先、NaN＝不符合），只用該列（含）以前的資料。"""
    n = len(A["close"]); S = {w: np.full(n, np.nan) for w in which}
    for a, z in zip(A["starts"], A["ends"]):
        c = pd.Series(A["close"][a:z]); ret = c / c.shift(1) - 1
        if "S2" in S: S["S2"][a:z] = pd.Series(on[a:z]).rolling(20, min_periods=15).mean().to_numpy()
        if "S7" in S: S["S7"][a:z] = ret.rolling(60, min_periods=60).std(ddof=1).to_numpy()
        if "S8" in S: S["S8"][a:z] = (c / c.shift(20) - 1).to_numpy()
        if "S5" in S: S["S5"][a:z] = (-ret).where(ret <= -0.05).to_numpy()
        if "S3" in S:
            v = pd.Series(A["volume"][a:z]); av = v.shift(1).rolling(20, min_periods=20).mean()
            hh, ll = A["high"][a:z], A["low"][a:z]
            with np.errstate(all="ignore"):
                loc = np.where(hh > ll, (c.to_numpy() - ll) / (hh - ll), np.nan)
                ok = (ret.to_numpy() >= 0.04) & (av.to_numpy() > 0) & (v.to_numpy() >= 2 * av.to_numpy()) & (loc >= 0.8)
            S["S3"][a:z] = np.where(ok, ret.to_numpy(), np.nan)
    return S


def future_split_factor(A):
    """這列之後（不含當天）所有分割比例相乘；還原價 × 它＝當時真正的價格。"""
    out = np.ones(len(A["close"]))
    s = np.where(A["split"] > 0, A["split"], 1.0)
    for a, z in zip(A["starts"], A["ends"]):
        rev = np.cumprod(s[a:z][::-1])[::-1]
        out[a:z] = np.r_[rev[1:], 1.0]
    return out


def lag(A, x):
    """同一檔前一個日曆日的值；前一天沒資料就 NaN/False。"""
    ok = np.r_[False, (A["k"][1:] == A["k"][:-1]) & (A["d"][1:] == A["d"][:-1] + 1)]
    y = np.r_[x[:1], x[:-1]]
    return (y & ok) if x.dtype == bool else np.where(ok, y, np.nan)


def pick(A, score, elig, only_day=None, n=NPICK):
    m = elig & np.isfinite(score)
    if only_day is not None: m &= A["d"] == only_day
    idx = np.flatnonzero(m)
    t = pd.DataFrame({"i": idx, "d": A["d"][idx], "k": A["k"][idx], "s": score[idx]})
    t = t.sort_values(["d", "s", "k"], ascending=[True, False, True], kind="stable")
    return t.groupby("d", sort=False).head(n)["i"].to_numpy()


# ---------- 統計 ----------
def nw_t(x, L=5):
    x = np.asarray(x, float); n = len(x); e = x - x.mean()
    v = e @ e / n
    for k in range(1, L + 1): v += 2 * (1 - k / (L + 1)) * (e[k:] @ e[:-k]) / n
    return x.mean() / np.sqrt(v / n) if v > 0 else np.nan


def curve(x, years):
    q = np.cumprod(1 + x); pk = np.maximum.accumulate(np.r_[1.0, q])[1:]
    sd = x.std(ddof=1)
    return {"ann": r_(q[-1] ** (252 / len(x)) - 1), "ann_calendar": r_(q[-1] ** (1 / years) - 1), "mdd": r_((q / pk - 1).min()),
            "sharpe": r_(x.mean() / sd * np.sqrt(252) if sd > 0 else np.nan, 3), "nw_t": r_(nw_t(x), 3), "mean_night_bps": r_(x.mean() * 1e4, 3)}


class Cal:
    def __init__(s, cal):
        s.cal = cal; s.dt = pd.to_datetime(pd.Series(cal)); s.N = len(cal)
    def nights(s, p, start=None):
        lo, hi = PERIODS[p]; lo = max(lo, start or lo)
        m = (s.cal >= lo) & (s.cal <= hi); m[-1] = False      # 最後一天沒有隔天
        return np.flatnonzero(m)
    def years(s, ix): return max((s.dt.iloc[ix[-1] + 1] - s.dt.iloc[ix[0]]).days / 365.25, 1e-9)


def report(C, day, R, w, slip, start=None, invested_equal=False):
    """day,R：每一筆的買進日和毛報酬（NaN＝那筆不算）；w：每筆資金比例；invested_equal＝當晚等權重。"""
    out = {}
    ok = np.isfinite(R)
    for p in PERIODS:
        ix = C.nights(p, start)
        if len(ix) < 30: out[p] = None; continue
        inp = np.zeros(C.N, bool); inp[ix] = True
        m = ok & inp[day]; dd, rr = day[m], R[m]
        cnt = np.bincount(dd, minlength=C.N).astype(float)
        gs = np.bincount(dd, rr, minlength=C.N)
        o = {"nights": len(ix), "nights_held": int((cnt[ix] > 0).sum()), "trades": int(m.sum()), "dropped": int((~ok & inp[day]).sum())}
        if m.sum():
            nm = gs[ix][cnt[ix] > 0] / cnt[ix][cnt[ix] > 0]
            o |= {"gross_bps_per_trade": r_(rr.mean() * 1e4, 3), "gross_bps_per_held_night": r_(nm.mean() * 1e4, 3), "win": r_((rr > 0).mean()),
                  "p01": r_(np.quantile(rr, .01)), "worst": r_(rr.min()), "best": r_(rr.max()), "gross_bps_drop_top_0.1pct": r_(np.sort(rr)[:max(1, int(len(rr) * .999))].mean() * 1e4, 3)}
        def net(cost):
            c = cost / 1e4
            if invested_equal: x = np.where(cnt > 0, gs / np.maximum(cnt, 1) - c, 0.0)
            else: x = w * (gs - c * cnt)
            return x[ix]
        y = C.years(ix)
        for nme, cost in (("gross", 0), ("A", FEE["A"] + slip[0]), ("E", FEE["E"] + slip[0]), ("A_stress", FEE["A"] + slip[1]), ("E_stress", FEE["E"] + slip[1])):
            o[nme] = curve(net(cost), y)
        out[p] = o
    return out


def main(d, outp):
    A, names, cal, info = load(d); C = Cal(cal); log("bars", info)
    mem, memsize = membership(d, names, cal, A); log("members")
    code = {n: i for i, n in enumerate(names)}
    on, contig, pc, bads = overnight(A)
    n = len(on); k, dd = A["k"], A["d"]
    # 每列當買進日：隔天那列的隔夜報酬（隔天必須是日曆下一天）
    nxt_same = np.r_[(k[1:] == k[:-1]) & (dd[1:] == dd[:-1] + 1), False]
    R = np.where(nxt_same, np.r_[on[1:], np.nan], np.nan)
    hist = np.arange(n) - np.repeat(A["starts"], A["ends"] - A["starts"]) + 1
    factor = future_split_factor(A)
    isetf = np.isin(k, [code[x] for x in ETFS + [VIX] if x in code])
    base = mem & (hist >= 252) & ~isetf
    elig = {"actual": base & (A["close"] * factor >= 5 - 1e-9), "adjusted": base & (A["close"] >= 5)}

    # --- ETF ---
    res = {"etf": {}, "hold": {}}
    ser = {}
    for x in ETFS + [VIX]:
        if x not in code: continue
        m = k == code[x]; f = pd.DataFrame({"d": dd[m], "c": A["close"][m], "R": R[m], "div": A["div"][m]}).set_index("d").reindex(np.arange(len(cal)))
        ser[x] = f
    for nm, x in zip(["E1", "E2", "E3", "E4", "E5"], ETFS):
        if x not in ser: continue
        f = ser[x]; has = np.flatnonzero(f["c"].notna().to_numpy())
        res["etf"][nm] = report(C, has, f["R"].to_numpy()[has], 1.0, SLIP.get(x, SLIP["ETF"]), start="2010-06-01" if x == "TQQQ" else None)
    q = ser["QQQ"]; qc = q["c"].dropna()
    cond = {"E6": (qc > qc.rolling(200, min_periods=200).mean()), "E7": (qc < qc.shift(1))}
    if VIX in ser: cond["E8"] = ser[VIX]["c"].ffill() > 20
    for nm, s in cond.items():
        b = s.reindex(np.arange(len(cal))).fillna(False).to_numpy().astype(bool)
        for ver, z in (("a", np.r_[False, b[:-1]]), ("b", b)):
            z = z & q["c"].notna().to_numpy(); day = np.flatnonzero(z)
            res["etf"][f"{nm}{ver}"] = report(C, day, q["R"].to_numpy()[day], 1.0, SLIP["QQQ"])
    for x in ("SPY", "QQQ", "TQQQ", "IWM", "SMH"):
        if x not in ser: continue
        f = ser[x]; c = f["c"].to_numpy(); g = np.r_[(c[1:] + 0.7 * np.nan_to_num(f["div"].to_numpy()[1:])) / c[:-1] - 1, np.nan]
        res["hold"][x] = {}
        for p in PERIODS:
            ix = C.nights(p, "2010-06-01" if x == "TQQQ" else None); y = g[ix]; good = np.isfinite(y)
            if good.sum() < 30: continue
            res["hold"][x][p] = {"nights": len(ix), "missing": int((~good).sum()), "mean_bps": r_(np.nanmean(y) * 1e4, 3), "win": r_((y[good] > 0).mean()), "p01": r_(np.quantile(y[good], .01))} | curve(np.where(good, y, 0), C.years(ix))
    log("etf done")

    # --- 個股 ---
    S = signals(A, on, STK); log("signals")
    lagS = {w: lag(A, S[w]) for w in STK}
    picks = {}
    for bas, e in elig.items():
        ea = lag(A, e); g = {}
        ix = np.flatnonzero(ea)
        g["S1"] = report(C, dd[ix], R[ix], None, SLIP["STK"], invested_equal=True)
        for w in STK:
            for ver, sc, el in (("a", lagS[w], ea), ("b", S[w], e)):
                i = pick(A, sc, el); picks[bas, w + ver] = i
                g[w + ver] = report(C, dd[i], R[i], 1 / NPICK, SLIP["STK"])
        res["stocks_" + bas] = g; log("stocks", bas)
    ov = {}
    for w in STK:
        x, y = picks["actual", w + "a"], picks["adjusted", w + "a"]
        lo = np.searchsorted(cal, "2005-01-01"); x, y = x[dd[x] >= lo], y[dd[y] >= lo]
        ov[w + "a"] = r_(len(np.intersect1d(x, y)) / max(1, len(x)))
    res["pick_overlap_actual_vs_adjusted"] = ov

    # --- 偷看未來檢查：D（含）以後價格改亂數，重跑同一套函式 ---
    rng = np.random.default_rng(SEED)
    lo = max(np.searchsorted(cal, "2005-01-01"), 300)
    haveday = np.zeros(len(cal), bool); haveday[dd[picks["actual", "S2a"]]] = True; haveday[dd[picks["actual", "S7a"]]] = True
    pool = np.arange(lo, len(cal) - 1); pool = pool[haveday[pool]]
    days = np.sort(rng.choice(pool, min(NCHECK, len(pool)), replace=False))
    chk = {"dates_tested": len(days), "seed": SEED}
    for w in ("S2", "S7"):
        for ver in "ab": chk[f"{w}{ver}_same"] = 0
        chk[w + "a_full10"] = 0
    for D in days:
        B = dict(A); fut = dd >= D; nf = int(fut.sum())
        for col in ("open", "high", "low", "close"):
            z = A[col].copy(); z[fut] = rng.uniform(5, 500, nf); B[col] = z
        z = A["div"].copy(); z[fut] = rng.uniform(0, 3, nf) * (rng.random(nf) < .02); B["div"] = z
        z = A["volume"].copy(); z[fut] = rng.uniform(1e4, 1e8, nf); B["volume"] = z
        on2 = overnight(B)[0]; S2 = signals(B, on2, ["S2", "S7"])
        e2 = base & (B["close"] * factor >= 5 - 1e-9); ea2 = lag(B, e2)
        for w in ("S2", "S7"):
            for ver in "ab":
                old = picks["actual", w + ver]; old = old[dd[old] == D]
                new = pick(B, lag(B, S2[w]) if ver == "a" else S2[w], ea2 if ver == "a" else e2, only_day=D)
                chk[f"{w}{ver}_same"] += int(np.array_equal(old, new))
                if w + ver in ("S2a", "S7a"): chk[w + "a_full10"] += int(len(new) == NPICK)
    chk["pass"] = bool(len(days) and chk["S2a_same"] == chk["S7a_same"] == len(days))
    chk["note"] = "b 版是對照組，本來就該變（_same 應接近 0），用來證明這個檢查抓得到偷看；_full10＝該日真的挑滿 10 檔的日期數"
    log("lookahead", chk)

    # --- 資料體檢 ---
    yr = np.array([int(x[:4]) for x in cal]); ry = yr[dd]
    o, h, l, c = A["open"], A["high"], A["low"], A["close"]
    eqpc = np.isclose(o, pc, rtol=1e-6, atol=0); eqh = np.isclose(o, h, rtol=1e-6, atol=0); eql = np.isclose(o, l, rtol=1e-6, atol=0)
    flat = np.isclose(h, l, rtol=1e-6, atol=0)
    def q_(m): return {"rows": int(m.sum()), "open_eq_prev_close": r_(eqpc[m].mean()), "open_eq_high_or_low": r_((eqh | eql)[m].mean()), "high_eq_low": r_(flat[m].mean()), "zero_volume": r_((~(A["volume"][m] > 0)).mean())} if m.sum() else None
    dq = {"load": info, "stocks_by_year": {}, "etf_by_period": {}, "spy_qqq_by_year": {}}
    stk = mem & ~isetf
    cover = np.bincount(dd[stk], minlength=len(cal))
    for y in range(max(2001, yr.min()), yr.max() + 1):
        m = stk & (ry == y); dy = (yr == y) & (memsize > 0)
        if not m.sum(): continue
        dq["stocks_by_year"][str(y)] = q_(m) | {"coverage": r_((cover[dy] / memsize[dy]).mean()) if dy.any() else None, "mean_overnight_bps": r_(np.nanmean(np.where(m & np.isfinite(on), on, np.nan)) * 1e4, 2) if (m & np.isfinite(on)).any() else None,
            "mean_intraday_bps": r_(np.mean((c / o - 1)[m & (o > 0)]) * 1e4, 2), "gap_rows": int((m & ~contig).sum()), "abs_overnight_gt20pct": int((m & (np.abs(np.nan_to_num(on)) > .2)).sum())} | {f"bad_{a}": int((m & b).sum()) for a, b in bads.items()}
    for x in ETFS:
        if x not in code: continue
        for p, (a, z) in PERIODS.items():
            m = (k == code[x]) & (cal[dd] >= a) & (cal[dd] <= z)
            if m.sum(): dq["etf_by_period"][f"{x}_{p}"] = q_(m) | {f"bad_{s}": int((m & b).sum()) for s, b in bads.items()} | {"gap_rows": int((m & ~contig).sum()), "mean_intraday_bps": r_(np.nanmean((c / o - 1)[m & (o > 0)]) * 1e4, 2), "dividends": int((A["div"][m] > 0).sum())}
        if x in ("SPY", "QQQ"):
            dq["spy_qqq_by_year"][x] = {str(y): [r_(eqpc[m].mean()), r_((eqh | eql)[m].mean()), r_(np.nanmean(on[m]) * 1e4, 2)] for y in range(yr.min(), yr.max() + 1) if (m := (k == code[x]) & (ry == y)).sum() > 20}
    dq["spy_qqq_by_year_fields"] = ["open_eq_prev_close", "open_eq_high_or_low", "mean_overnight_bps"]
    post = stk & (ry >= 2005)
    sp = (A["split"] > 0) & (A["split"] != 1) & post
    rawon = np.where(contig, o / pc - 1, np.nan)
    dq["splits"] = {"n": int(sp.sum()), "overnight_abs_gt20pct_on_split_day": int((sp & (np.abs(np.nan_to_num(rawon)) > .2)).sum())}
    dq["price_filter"] = {"member_rows_2005on": int(post.sum()), "adjusted_below5_but_actual_ge5": int((post & (c < 5) & (c * factor >= 5)).sum()), "adjusted_ge5_but_actual_below5": int((post & (c >= 5) & (c * factor < 5)).sum())}
    dq["member_last_bar_no_next_day"] = int((stk & (ry >= 2005) & ~nxt_same & (dd < len(cal) - 1)).sum())
    dq["huge_div_gt10pct"] = int((post & (A["div"] > .1 * pc)).sum())
    dq["period_last_day"] = str(cal[-1])
    json.dump({"choices": CHOICES, "results": res, "lookahead": chk, "data_quality": dq, "seconds": r_(time.time() - T0, 1)}, open(outp, "w"), ensure_ascii=False, indent=1, allow_nan=False)
    log("wrote", outp)


if __name__ == "__main__": main(sys.argv[1], sys.argv[2])
