"""獨立檢查：照 SPEC.md 自己重寫的選股和模擬（不 import lh.py／run.py）。"""
import os
import numpy as np, pandas as pd
B = "research_us_long_hold"
OVER = {"C30554": None, "C20171": None, "C53669": None}          # Yahoo 給的是同代號另一家（舊杜邦→陶氏、舊 Chubb→ACE、舊 Johnson Controls→Tyco）
BROKE = {"ANR": "2015-08-03", "BBBY": "2023-04-23", "BIG": "2024-09-09", "BTU": "2016-04-13", "CHK": "2020-06-29", "DF": "2019-11-12", "DNR": "2020-07-31", "DO": "2020-04-27", "ENDP": "2022-08-17", "ESV": "2020-08-20",
         "FTR": "2020-04-15", "JCP": "2020-05-18", "MNK": "2020-10-13", "NE": "2020-08-03", "RSH": "2015-02-05", "SHLD": "2018-10-15", "SIVB": "2023-03-10", "SBNY": "2023-03-10", "FRC": "2023-05-01", "WFR": "2016-04-21", "WIN": "2019-02-25"}
T1 = {"ni": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"], "as": ["Assets"], "cfo": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
      "li": ["Liabilities"], "eq": ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity"], "eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"]}
REV = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet", "RevenuesNetOfInterestExpense"]
day = lambda x: pd.Timestamp(x).toordinal()  # noqa: E731
class W:
    def __init__(s, D, true_mem=False, fix_co=False):
        P = pd.read_parquet(f"{D}/px.parquet").drop_duplicates(["sym", "date"], keep="last"); s.cal = np.array(sorted(P[P.sym == "SPY"].date.unique()), dtype=object); s.n = len(s.cal); P = P[P.date.isin(s.cal)]
        s.px = {}
        for y, g in P.groupby("sym"):
            i = np.searchsorted(s.cal, g.date.to_numpy()); c, d, k = np.full(s.n, np.nan), np.zeros(s.n), np.ones(s.n); c[i] = g.close; d[i] = g["div"].fillna(0); q = g.split.fillna(0).to_numpy(); k[i] = np.where(q > 0, q, 1)
            a = np.ones(s.n); a[:-1] = np.cumprod(k[::-1])[::-1][1:]                       # a[t]＝t 之後的分割倍數
            r = np.full(s.n, np.nan); r[1:] = (c[1:] + .7 * d[1:]) / c[:-1] - 1; s.px[y] = (c, r, a)
        M = pd.read_csv(f"{B}/map.csv", keep_default_na=False, dtype=str)
        if true_mem:
            iv = pd.read_csv(f"{B}/check/members_iv.csv", keep_default_na=False, dtype=str); z = []
            for t, a, b, f, e, c in M[["ticker", "from", "to", "fate", "ent", "ciks"]].itertuples(index=False):
                lim = iv[iv.ticker == t]
                nxt = b if b == M["to"].max() else None
                for x, y in zip(lim["from"], lim.to):
                    lo, hi = max(a, x), min(y, "9999" if nxt is None else b)
                    same = M[(M.ticker == t) & (M["from"] > a)]                              # 同代號的下一家公司從哪天開始
                    if len(same): hi = min(hi, (pd.Timestamp(same["from"].min()) - pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
                    if lo <= hi: z.append((t, lo, hi, f, e, c))
            M = pd.DataFrame(z, columns=["ticker", "from", "to", "fate", "ent", "ciks"])
        s.M = M; s.E = {e: g for e, g in M.groupby("ent")}; s.END = M["to"].max()
        F = pd.read_csv(f"{B}/out/facts.csv.gz", keep_default_na=False, dtype={"start": str, "end": str, "filed": str, "accn": str}); F["val"] = F.val.astype(float); by = {c: g for c, g in F.groupby("cik")}
        s.F = {}
        for e, g in s.E.items():
            c = sorted({int(x) for q in g.ciks for x in q.split()}); L = [by[x] for x in c if x in by]
            if L: s.F[e] = pd.concat(L).sort_values("filed", kind="stable")
        s.K = {}
        for e, f in s.F.items():                                                         # 年報數字：tag → [(filed, end, val)]
            f = f[f.form.str.match("10-K|20-F")]; o = {}
            for t, en, v, fi in zip(f.tag, f.end, f.val, f.filed): o.setdefault(t, []).append((fi, en, v))
            s.K[e] = o
        U = pd.read_csv(f"{B}/out/companies.csv").set_index("cik").tickers
        s.fate = {e: "B" if (g.fate == "B").any() else g.sort_values("to").fate.iloc[-1] for e, g in s.E.items()}
        s.ps = {e: s._pershare(e) for e in s.F}
        s.sym = {}; s.ratio = {}
        for e, g in s.E.items():
            c = sorted({int(x) for q in g.ciks for x in q.split()}); cand = list(g.sort_values("to", ascending=False).ticker.str.replace(".", "-")) + [U[x].split()[0] for x in c if x in U.index and isinstance(U[x], str)]; best = None
            for y in dict.fromkeys(cand):
                if y not in s.px: continue
                cl, _, a = s.px[y]; ok = np.flatnonzero(np.isfinite(cl)); lo, hi = np.searchsorted(s.cal, [max(g["from"].min(), "2011-05-01"), g["to"].max()]); ins = int(((ok >= lo) & (ok <= hi)).sum()); q = []
                if not ins: continue
                for fd, fl, sd, sh in s.ps.get(e, []):
                    i, j = np.searchsorted(s.cal, fd, side="right") - 1, min(np.searchsorted(s.cal, sd), s.n - 1)
                    if i >= 0 and np.isfinite(cl[i]): q.append(cl[i] * a[j] * sh / fl)
                m = np.median(q) if q else np.nan; s.ratio[e, y] = [round(float(x), 2) for x in q]
                good = (.5 <= m <= 3) if q else s.fate[e] == "L" and y == cand[0]
                if s.fate[e] == "L" and y == cand[0] and g["to"].max() == s.END: good = True   # 現任成分股、代號就是自己
                if good and (best is None or ins > best[1]): best = (y, ins)
            if best: s.sym[e] = best[0]
        if fix_co:
            for e in OVER: s.sym.pop(e, None)
            if "AA" in s.px and "HWM" in s.px:                                            # AA 2016-11 起是分出去的新美鋁，原公司改叫 ARNC／HWM
                k = np.searchsorted(s.cal, "2016-11-01"); s.px["C4281"] = tuple(np.r_[x[:k], y[k:]] for x, y in zip(s.px["AA"], s.px["HWM"])); s.sym["C4281"] = "C4281"
            c, r, a = s.px["DHR"]; r = r.copy(); i = np.searchsorted(s.cal, "2016-07-05"); r[i] = c[i] / c[i - 1] - 1; s.px["DHR"] = (c, r, a)   # Fortive 分拆被算兩次（分割＋股利）
        s.mem = {}
        for e, g in s.E.items():
            for a, b in zip(g["from"], g.to): s.mem.setdefault(e, []).append((a, b))
    def _pershare(s, e):
        """(公眾市值日, 公眾市值, 股數日, 股數)，單位錯的改回來。"""
        f = s.F[e]; fl = f[(f.tag == "EntityPublicFloat") & (f.val > 1e6)].groupby("end").val.last(); sh = f[(f.tag == "EntityCommonStockSharesOutstanding") & (f.val > 1e5)].groupby("end").val.last()
        if len(sh) < 3:
            w = f[(f.tag == "WeightedAverageNumberOfDilutedSharesOutstanding") & (f.val > 1e5)].groupby("end").val.last(); sh = w if len(w) > len(sh) else sh
        if not len(fl) or not len(sh): return []
        ms = sh.median(); sh = sh.map(lambda v: min((v * k for k in (1, 1e3, 1e-3, 1e6, 1e-6)), key=lambda z: abs(np.log(z / ms)))); sd = np.array([day(x) for x in sh.index]); o = []
        for d, v in fl.items():
            i = int(np.argmin(abs(sd - day(d))))
            if abs(sd[i] - day(d)) <= 300: o.append([d, v, sh.index[i], sh.iloc[i]])
        ok = [x[1] / x[3] for x in o if 2 <= x[1] / x[3] <= 1500]
        if not ok: return []
        m = np.median(ok)
        for x in o: x[1] = min((x[1] * k for k in (1, 1e3, 1e-3, 1e6, 1e-6)), key=lambda z: abs(np.log(z / x[3] / m)))
        return [x for x in o if 1 / 30 <= x[1] / x[3] / m <= 30]
    def members(s, d): return sorted(e for e, L in s.mem.items() if any(a <= d <= b for a, b in L))
    def row(s, e, d):
        K = s.K.get(e)
        if not K: return None
        def last(t): return {en: (v, fi) for fi, en, v in K.get(t, ()) if fi < d}
        def first(ts):
            o = {}
            for t in ts:
                for a, b in last(t).items(): o.setdefault(a, b)
            return o
        ni, A = first(T1["ni"]), first(T1["as"]); c = [x for x in ni if x in A]
        if not c: return None
        E0 = max(c)
        if (pd.Timestamp(d) - pd.DateOffset(months=18)) > pd.Timestamp(E0): return None
        def at(o, k):
            t = day(E0) - 365.25 * k; z = [(abs(day(x) - t), x) for x in o]
            return o[min(z)[1]][0] if z and min(z)[0] <= 25 else np.nan
        cfo, li, eq, eps = first(T1["cfo"]), first(T1["li"]), first(T1["eq"]), first(T1["eps"]); rv = {}
        for t in REV:
            for a, (b, f) in last(t).items():
                if a not in rv or b > rv[a][0]: rv[a] = (b, f)
        L = at(li, 0); r = dict(fy=E0, ni0=ni[E0][0], ni1=at(ni, 1), ni2=at(ni, 2), a0=A[E0][0], a1=at(A, 1), a2=at(A, 2), cfo=at(cfo, 0), li=L if np.isfinite(L) else A[E0][0] - at(eq, 0), r0=at(rv, 0), r2=at(rv, 2))
        r["eps"], r["epsf"] = eps.get(E0, (np.nan, A[E0][1])); fl = {a: b for a, (b, _) in last("EntityPublicFloat").items() if b > 0 and (pd.Timestamp(d) - pd.Timestamp(a)).days <= 760}
        f = s.F[e]; q = f[(f.tag == "EntityCommonStockSharesOutstanding") & (f.filed < d) & (f.val > 0)]; w = last("WeightedAverageNumberOfDilutedSharesOutstanding").get(E0, (np.nan, A[E0][1]))
        r["flt"] = fl[max(fl)] if fl else np.nan; r["sh"], r["shd"] = (np.nan, d); hist = q.val[q.val > 1e6]; md = hist.iloc[-6:].median() if len(hist) else w[0]
        if len(q): v = q.val.iloc[-1]; r["sh"], r["shd"] = min((v * k for k in (1, 1e3, 1e-3, 1e6, 1e-6)), key=lambda z: abs(np.log(z / md))) if md > 0 else v, q.filed.iloc[-1]
        elif np.isfinite(w[0]): r["sh"], r["shd"] = w
        return r
    def table(s, d):
        i = int(np.searchsorted(s.cal, d)); o = {}
        for e in s.members(d):
            r = s.row(e, d)
            if r is None: continue
            y = s.sym.get(e); p = s.px[y][0][i] if y else np.nan; a = s.px[y][2] if y else None; r["px"] = p; un = (1, 1e3, 1e-3, 1e6, 1e-6); cap = np.nan
            if np.isfinite(p) and r["sh"] > 0: cap = p * r["sh"] * a[min(np.searchsorted(s.cal, r["shd"]), s.n - 1)]
            if e == "C1067983": r["eps"] = r["sh"] = cap = np.nan                                  # 波克夏：EPS、股數是 A 股，股價是 B 股 → 用淨利÷公眾市值
            if np.isfinite(r["flt"]):                                                       # 公眾市值換單位：有市值就取最接近市值的，不然看每股合不合理；都沒有就要求 10 億～10 兆
                z = [r["flt"] * k for k in un]
                if np.isfinite(cap) and cap > 1e8: r["flt"] = min(z, key=lambda v: abs(np.log(v / cap)))
                elif r["sh"] > 0: z = [v for v in z if 2 <= v / r["sh"] <= 1500]; r["flt"] = min(z, key=lambda v: abs(np.log(v / r["sh"] / 40))) if z else np.nan
                if not 3e8 <= r["flt"] <= 1e13: r["flt"] = np.nan
            v = np.nan
            if np.isfinite(p) and np.isfinite(r["eps"]): v = r["eps"] / a[min(np.searchsorted(s.cal, r["epsf"]), s.n - 1)] / p
            alt = r["ni0"] / (cap if np.isfinite(cap) else r["flt"])
            if not np.isfinite(v) or (abs(v) > .5 and np.isfinite(alt) and abs(alt) < abs(v) / 3): v = alt
            r["ep"] = v; o[e] = r
        return pd.DataFrame.from_dict(o, orient="index")
    @staticmethod
    def rank(T):
        p3 = (T.ni0 > 0) & (T.ni1 > 0) & (T.ni2 > 0); roa = pd.DataFrame({k: T[f"ni{k}"] / T[f"a{k}"] for k in range(3)}); m = roa.mean(axis=1).where(roa.count(axis=1) >= 2)
        q = pd.DataFrame({"r": m, "c": T.cfo / T.a0, "l": -(T.li / T.a0)})[p3].dropna(); p1 = q.rank(pct=True).mean(axis=1); p2 = T.ep[(T.ni0 > 0) & (T.ep > 0)]; j = p1.index.intersection(p2.index)
        g = (T.r0 / T.r2)[p3 & (T.r0 > 0) & (T.r2 > 0)]; o = {"P1": p1, "P2": p2, "P3": p1[j].rank(pct=True) + p2[j].rank(pct=True), "P4": g, "P5": T.flt.dropna()}
        return {k: list(v.sort_values(ascending=False, kind="stable").index) for k, v in o.items()}
    # ---------- 報酬 ----------
    def paths(s, mode, path="min", broke="theirs"):
        """每家公司從某天收盤到某天收盤的日報酬；回傳 (r, 結束那天)。path：min＝和原程式同一條規則；ps＝每股價值、買回股票算進去。"""
        rr = np.full((s.n, len(s.E)), np.nan); mem = np.zeros_like(rr, bool); s.ents = sorted(s.E); s.end = {}
        for k, e in enumerate(s.ents):
            for a, b in s.mem[e]: mem[np.searchsorted(s.cal, a):np.searchsorted(s.cal, b, side="right"), k] = True
            if e in s.sym: rr[:, k] = s.px[s.sym[e]][1]
        z = np.where(mem & (np.abs(rr) < 1), rr, np.nan); has = np.isfinite(z).any(axis=1); s.pool = np.zeros(s.n); s.pool[has] = np.nanmean(z[has], axis=1); out = {}
        for e in s.ents:
            if e in s.sym:
                c, r, _ = s.px[s.sym[e]]; f = np.flatnonzero(np.isfinite(c)); q = np.where(np.isfinite(r), r, 0.0); q[:f[0] + 1] = np.nan; s.end[e] = f[-1] if f[-1] < s.n - 5 else None; out[e] = q; continue
            if mode == "a": continue
            r = s.pool.copy(); L = s.ps.get(e, []); f = s.F.get(e); lm = max(b for _, b in s.mem[e]); lf = f.filed.max() if f is not None else lm
            bk = next((BROKE[t] for t in s.E[e].ticker if t in BROKE), None) if broke == "real" and s.fate[e] == "B" else None
            if bk: L = [x for x in L if x[0] <= bk and x[2] <= bk]                                         # 破產重整後新公司的市值不能算給舊股東
            for (d0, f0, _, s0), (d1, f1, _, s1) in zip(L, L[1:]):
                i, j = np.searchsorted(s.cal, d0), np.searchsorted(s.cal, d1)
                if j - i < 100 or i >= s.n: continue
                g, h = np.log(f1 / f0), np.log(s1 / s0)
                if path == "min": q = g - h if abs(g - h) <= abs(g) else g
                else: q = g if abs(h) > .3 and abs(g) < abs(g - h) else g - h
                r[i + 1:j + 1] = np.exp(q / (j - i)) - 1 + .014 / 252
            end = lm if (pd.Timestamp(lf) - pd.Timestamp(lm)).days <= 200 else (pd.Timestamp(lf) + pd.Timedelta(days=60)).strftime("%Y-%m-%d"); fa = s.fate[e]
            if broke == "real":
                for t in s.E[e].ticker: end = BROKE.get(t, end) if fa == "B" else end
            b = min(int(np.searchsorted(s.cal, end)), s.n - 1)
            if bk and L: r[min(np.searchsorted(s.cal, L[-1][0]), s.n - 1) + 1:] = 0.0            # 最後一份年報到破產之間當成不動，再 −95%
            if mode == "c": r = r - .10 / 252
            if b < s.n - 5: r[b] = (1 + r[b]) * (.05 if fa == "B" else 1.2 if fa == "A" and mode == "b" else 1) - 1; s.end[e] = b
            else: s.end[e] = None
            out[e] = r
        return out
    def nav(s, R, e, t0, t1, after):
        """t0 收盤買 1 元 → 到 t1 每天的值。"""
        r = R[e][t0 + 1:t1 + 1].copy(); b = s.end[e]
        if b is not None and b < t1: k = max(b - t0, 0); r[k:] = s.px["SPY"][1][t0 + 1:t1 + 1][k:] if after == "spy" else 0.0
        return np.r_[1.0, np.cumprod(1 + r)]
    def can(s, R, e, t, d, mode):
        if e not in R: return False
        if mode == "a" and not np.isfinite(s.px[s.sym[e]][0][t]): return False
        return np.isfinite(R[e][t])
    def h1(s, R, L, d, mode, t1=None, n=20):
        t0 = int(np.searchsorted(s.cal, d)) + 1; t1 = s.n - 1 if t1 is None else t1; k = [e for e in L if s.can(R, e, t0, d, mode)][:n]; v = np.mean([s.nav(R, e, t0, t1, "spy") for e in k], axis=0); fee = (1 - .0008 - .00025) * (1 - .0015)
        v = v * fee; v[-1] *= fee; return t0, v, k
    def h2(s, R, RK, days, rule, mode, n=20):
        cash = 1 - .0015; hold = {}; V = []; S = []; new = []
        for q, d in enumerate(days):
            t0 = int(np.searchsorted(s.cal, d)) + 1; t1 = int(np.searchsorted(s.cal, days[q + 1])) + 1 if q + 1 < len(days) else s.n - 1; L = [e for e in RK[d][rule] if s.can(R, e, t0, d, mode)]
            keep = [e for e in hold if e in L[:2 * n]]; ks = keep + [e for e in L if e not in keep][:n - len(keep)]; new.append(n - len(keep)); tot = sum(hold.values()) if hold else cash
            trade = sum(abs((tot / n if e in ks else 0) - hold.get(e, 0)) for e in set(ks) | set(hold)); tot -= trade * .00105; paths = {e: tot / n * s.nav(R, e, t0, t1, "cash") for e in ks}; v = sum(paths.values()); hold = {e: p[-1] for e, p in paths.items()}; V.append(v if q == 0 else v[1:]); S.append(ks)
        v = np.concatenate(V); v[-1] *= (1 - .00105) * (1 - .0015); return int(np.searchsorted(s.cal, days[0])) + 1, v, S, new
    def etf(s, y, t0, t1=None):
        t1 = s.n - 1 if t1 is None else t1; f = (1 - .00085) * (1 - .0015); v = np.r_[1.0, np.cumprod(1 + np.nan_to_num(s.px[y][1][t0 + 1:t1 + 1]))] * f; v[-1] *= f; return v
    def days(s, mm): x = pd.Series(s.cal).groupby(pd.Series(s.cal).str[:7]).max(); return [x[k] for k in x.index if k[5:] == mm and k >= "2011-05" and x[k] < s.cal[-20]]
    def st(s, t0, v):
        w = np.r_[1.0, v[1:]]; hi = 1.0; dd = 0; last = 0; lg = 0
        for i, x in enumerate(w):
            if x >= hi: hi = x; lg = max(lg, i - last); last = i
            dd = min(dd, x / hi - 1)
        lg = max(lg, len(w) - 1 - last); j = int(np.searchsorted(s.cal, "2019-05-31")) - t0
        return dict(cagr=round(float(v[-1] ** (252 / (len(v) - 1)) - 1), 4), mdd=round(float(dd), 4), under=round(lg / 252, 2), front=round(float(w[j] ** (252 / j) - 1), 4), back=round(float((w[-1] / w[j]) ** (252 / (len(w) - 1 - j)) - 1), 4))
