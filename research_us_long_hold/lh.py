"""共用：讀資料、身分檢查、選股（只用選股日前已申報的年報）、報酬矩陣。規則見 SPEC.md。"""
import os
from datetime import date
import numpy as np, pandas as pd
H = "research_us_long_hold"
HOLD0 = "2011-05-01"
DIVNET = 0.7
ETFS = "SPY QQQ RSP MOAT QUAL SPHQ MTUM VLUE USMV SCHD VTV IWD VUG DVY VIG COWZ XLB XLE XLF XLI XLK XLP XLU XLV XLY TWD=X".split()

class Data:
    def __init__(s, D, base=H):
        s.M = pd.read_csv(f"{base}/map.csv", keep_default_na=False, dtype={"from": str, "to": str})
        U = pd.read_csv(f"{base}/out/companies.csv").set_index("cik"); s.U = U
        F = pd.read_csv(f"{base}/out/facts.csv.gz", keep_default_na=False, dtype={"start": str, "end": str, "filed": str})
        F["val"] = pd.to_numeric(F.val, errors="coerce")
        P = pd.read_parquet(f"{D}/px.parquet").drop_duplicates(["sym", "date"], keep="last")
        cal = pd.Index(sorted(P.loc[P.sym == "SPY", "date"].unique())); s.cal = cal
        P = P[P.date.isin(cal)]
        s.C, s.DV, sp = (P.pivot(index="date", columns="sym", values=k).reindex(cal) for k in ("close", "div", "split"))
        s.DV = s.DV.fillna(0.0); sp = sp.fillna(0.0); sp = sp.where(sp > 0, 1.0)
        s.FUT = sp.iloc[::-1].cumprod().iloc[::-1].shift(-1).fillna(1.0)      # t 之後的分割倍數；當時股價＝C×FUT
        s.R = ((s.C + DIVNET * s.DV) / s.C.shift(1) - 1)                      # 稅後含息日報酬
        s.ents = sorted(s.M.ent.unique()); s.eM = {e: g for e, g in s.M.groupby("ent")}
        c2e = {}
        for e, g in s.eM.items():
            for c in g.ciks.iloc[0].split() if len(g) == 1 else sorted({c for x in g.ciks for c in x.split()}): c2e.setdefault(int(c), []).append(e)
        s.F = {}
        for c, g in F.groupby("cik"):
            for e in c2e.get(int(c), []): s.F.setdefault(e, []).append(g)
        s.F = {e: pd.concat(v).sort_values(["filed", "end"], kind="stable") for e, v in s.F.items()}
        s.fate = {e: ("B" if "B" in set(g.fate) else g.sort_values("to").fate.iloc[-1]) for e, g in s.eM.items()}
        s.last = {e: g["to"].max() for e, g in s.eM.items()}
        s.END = s.M['to'].max(); s.G = {}; s._float(); s._match(); s._fix()

    # ---- 年報上的公眾持股市值、股數 ----
    def _float(s):
        """每年公眾市值和股數（下市股推價用）；單位打錯的先改回來。"""
        s.FL = {}
        for e, f in s.F.items():
            fl = f[(f.tag == "EntityPublicFloat") & (f.val > 1e7)].drop_duplicates("end", keep="last").set_index("end").val.sort_index()
            sh = f[(f.tag == "EntityCommonStockSharesOutstanding") & (f.val > 1e6)].groupby("end").val.last().sort_index()
            if len(sh) < 3:
                w = f[(f.tag == "WeightedAverageNumberOfDilutedSharesOutstanding") & (f.val > 1e6)].drop_duplicates("end", keep="last").set_index("end").val.sort_index()
                if len(w) > len(sh): sh = w
            rows = []
            for d, v in fl.items():
                if not len(sh): break
                i = int(np.argmin(np.abs((pd.to_datetime(sh.index) - pd.Timestamp(d)).days)))
                if abs((pd.Timestamp(sh.index[i]) - pd.Timestamp(d)).days) <= 300: rows.append((d, v, sh.index[i], sh.iloc[i]))
            r = pd.DataFrame(rows, columns=["d", "float", "sd", "sh"])
            if len(r):
                k = r["float"] / r["sh"]; k2 = k.where(k.between(2, 1500)); base = k2.median()
                for z in (1e3, 1e6, 1e-3, 1e-6): r["float"] = r["float"].where((r["float"] / r["sh"] / base).between(1 / 30, 30), r["float"].where(~(r["float"] / z / r["sh"] / base).between(1 / 30, 30), r["float"] / z))
                r = r[(r["float"] / r["sh"] / base).between(1 / 30, 30)]
            s.FL[e] = r.reset_index(drop=True)

    # ---- Yahoo 代號的身分檢查 ----
    def _match(s):
        s.sym, s.chk = {}, []
        for e, g in s.eM.items():
            ciks = sorted({int(c) for x in g.ciks for c in x.split()}); cand = [t.replace(".", "-") for t in g.sort_values("to", ascending=False).ticker]
            for c in ciks:                                                       # 公司現在的主要代號（SEC 列的第一個；特別股、債不要）
                t = s.U.tickers.get(c) if c in s.U.index else None
                if isinstance(t, str) and "-P" not in t.split()[0] and t.split()[0] not in cand: cand.append(t.split()[0])
            r = s.FL.get(e); best = None
            for y in dict.fromkeys(cand):
                if y not in s.C.columns: continue
                c = s.C[y].dropna()
                if not len(c) or c.index[0] > s.last[e]: continue
                q = []
                if r is not None:
                    for d, v, sd, sh in r.itertuples(index=False):
                        i, j = s.cal.searchsorted(d, side="right") - 1, min(s.cal.searchsorted(sd), len(s.cal) - 1)
                        if i < 0 or not np.isfinite(s.C[y].iloc[i]): continue
                        q.append(s.C[y].iloc[i] * sh * s.FUT[y].iloc[j] / v)
                m = float(np.median(q)) if q else np.nan; inside = c[(c.index >= g["from"].min()) & (c.index <= g["to"].max()) & (c.index >= HOLD0)].size
                now = s.fate[e] == "L" and y == cand[0] and s.last[e] == s.END      # 現在還在指數裡、代號就是它自己
                ok = now or (0.5 <= m <= 3 if q else (s.fate[e] == "L" and y == cand[0]))
                s.chk.append((e, y, len(q), None if not q else round(m, 2), inside, ok, c.index[0], c.index[-1]))
                if ok and inside and (best is None or inside > best[1]): best = (y, inside)
            if best: s.sym[e] = best[0]

    def _fix(s):
        """檢查後修正：舊杜邦、舊 Chubb、舊 Johnson Controls 的代號現在是別家公司；AA 2016-11 起接 HWM；DHR 分拆那天股利重複算；TECH 只剩一天股價。"""
        for e in ("C30554", "C20171", "C53669"): s.sym.pop(e, None)
        k = s.cal.searchsorted("2016-11-01")
        for M in (s.C, s.R, s.FUT, s.DV): a = M["AA"].to_numpy().copy(); a[k:] = M["HWM"].to_numpy()[k:]; M["AAx"] = a
        s.sym["C4281"] = "AAx"; i = s.cal.get_loc("2016-07-05"); s.R.loc["2016-07-05", "DHR"] = s.C["DHR"].iloc[i] / s.C["DHR"].iloc[i - 1] - 1
        for e in [e for e, y in s.sym.items() if s.C[y].notna().sum() < 50 and s.C[y].first_valid_index() < s.cal[-60]]: s.sym.pop(e)

    # ---- 選股日 d：只看 filed < d ----
    def members(s, d):
        m = s.M[(s.M["from"] <= d) & (s.M["to"] >= d)]; return sorted(m.ent.unique())

    def annual(s, e, d):
        """只用 filed < d 的年報；同一年度有多個版本取 d 之前最後申報的。"""
        if e not in s.G:
            g = {}; f = s.F.get(e)
            if f is not None:
                f = f[f.form.str.startswith(("10-K", "20-F"))]
                for tg, en, v, fi in zip(f.tag, f.end, f.val, f.filed): g.setdefault(tg, []).append((fi, en, v))      # 已照 filed 排好
            s.G[e] = g
        g = s.G[e]
        if not g: return None
        lim = (pd.Timestamp(d) - pd.Timedelta(days=548)).strftime("%Y-%m-%d")
        def one(tg):
            o = {}
            for fi, en, v in g.get(tg, ()):
                if fi >= d: break
                o[en] = (v, fi)
            return o
        def ser(tags, how="first"):
            out = {}
            for tg in tags:
                for a, (b, _) in one(tg).items():
                    if how == "first": out.setdefault(a, b)
                    else: out[a] = max(out.get(a, -np.inf), b)
            return out
        ni = ser(["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"]); A = ser(["Assets"])
        ends = sorted(set(ni) & set(A))
        if not ends or ends[-1] < lim: return None
        E0 = ends[-1]; q0 = date.fromisoformat(E0)
        def back(k, S):
            t = q0.toordinal() - round(365.25 * k); c = [x for x in S if abs(date.fromisoformat(x).toordinal() - t) <= 25]; return S[min(c, key=lambda x: abs(date.fromisoformat(x).toordinal() - t))] if c else np.nan
        rev = ser(["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet", "RevenuesNetOfInterestExpense"], "max")
        cfo = ser(["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"])
        li = ser(["Liabilities"]); eq = ser(["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity"])
        o = {"fy": E0, "ni": ni[E0], "as": A[E0]}
        for k in (1, 2): o[f"ni{k}"], o[f"as{k}"] = back(k, ni), back(k, A)
        L0 = back(0, li); o["cfo"] = back(0, cfo); o["li"] = L0 if np.isfinite(L0) else A[E0] - back(0, eq); o["rev"], o["rev2"] = back(0, rev), back(2, rev)
        o["eps"], o["epsf"] = np.nan, ""
        for tg in ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"):
            y = one(tg).get(E0)
            if y: o["eps"], o["epsf"] = y; break
        if not o["epsf"]: o["epsf"] = one("Assets")[E0][1]                          # 沒有 EPS：記下年報申報日，之後用淨利÷市值
        o["wsh"] = one("WeightedAverageNumberOfDilutedSharesOutstanding").get(E0, (np.nan,))[0]
        fl = {a: b for a, (b, _) in one("EntityPublicFloat").items() if b > 1e6}; o["flt"] = np.nan
        if fl and max(fl) >= (pd.Timestamp(d) - pd.Timedelta(days=760)).strftime("%Y-%m-%d"): o["flt"] = fl[max(fl)]
        return o

    def table(s, d):
        t = {}
        for e in s.members(d):
            o = s.annual(e, d)
            if o: t[e] = o
        T = pd.DataFrame(t).T; num = [c for c in T.columns if c not in ("fy", "epsf")]; T[num] = T[num].astype(float); i = s.cal.get_loc(d)
        px, ep = [], []
        for e, r in T.iterrows():
            y = s.sym.get(e); p = s.C[y].iloc[i] if y else np.nan; px.append(p); v = np.nan; raw = r.flt
            if np.isfinite(r.eps) and np.isfinite(r.wsh) and r.eps and r.ni:         # 股數單位打錯（少寫千、百萬）：用 EPS×股數≈淨利改回來
                z = [k for k in (1, 1e3, 1e6, 1e-3, 1e-6) if 1 / 3 <= abs(r.eps * r.wsh * k / r.ni) <= 3]; T.at[e, "wsh"] = r.wsh * z[0] if z else np.nan; r = T.loc[e]
            cap = p * r.wsh * s.FUT[y].iloc[min(s.cal.searchsorted(r.epsf), len(s.cal) - 1)] if np.isfinite(p) and np.isfinite(r.wsh) and r.epsf else np.nan
            if np.isfinite(r.flt) and np.isfinite(r.wsh):                       # 公眾市值單位打錯（多或少乘 1,000、1,000,000）：用股價或每股合理範圍改回來
                k = [r.flt / z for z in (1, 1e3, 1e6, 1e-3, 1e-6)]
                if np.isfinite(cap): fx = [z for z in k if .15 <= z / cap <= 4]; T.at[e, "flt"] = fx[0] if fx else (r.flt if e == "C1067983" else cap)
                else: fx = [z for z in k if 2 <= z / r.wsh <= 1500]; T.at[e, "flt"] = fx[0] if fx else np.nan
                r = T.loc[e]
            if np.isfinite(p) and np.isfinite(r.eps):
                j = min(s.cal.searchsorted(r.epsf), len(s.cal) - 1); v = r.eps / (s.FUT[y].iloc[j] * p)
            if not np.isfinite(v): v = r.ni / cap if np.isfinite(cap) and cap > 0 else r.ni / r.flt
            alt = r.ni / r.flt if np.isfinite(r.flt) else np.nan
            if np.isfinite(v) and abs(v) > 1 and np.isfinite(alt) and abs(alt) < abs(v) / 4: v = alt      # EPS 單位打錯
            if np.isfinite(v) and abs(v) > 1 and np.isfinite(raw):                # 還是不合理：公眾市值原始數字換單位再試，換不到就照舊（例：AIG 2010 一次性獲利）
                z = [r.ni / (raw / k) for k in (1, 1e3, 1e6, 1e-3, 1e-6) if abs(r.ni / (raw / k)) <= .6 and 1e9 <= raw / k <= 5e12]; v = z[0] if z else v
            ep.append(v)
        T["px"], T["ep"] = px, ep; T.loc[T.flt > 1e13, "flt"] = np.nan          # 超過 10 兆美元一定是打錯
        return T

    @staticmethod
    def ranks(T):
        """回傳 {挑法: 由好到壞的公司清單}。"""
        pos3 = (T.ni > 0) & (T.ni1 > 0) & (T.ni2 > 0); out = {}
        roa = pd.concat([T.ni / T["as"], T.ni1 / T.as1, T.ni2 / T.as2], axis=1); roa = roa.mean(axis=1).where(roa.notna().sum(axis=1) >= 2); q = pd.DataFrame({"a": roa, "b": T.cfo / T["as"], "c": -T.li / T["as"]})[pos3].dropna()
        sc = q.rank(pct=True).mean(axis=1); out["P1 賺錢穩"] = sc
        ep = T.ep[(T.ni > 0) & (T.ep > 0)]; out["P2 便宜"] = ep
        b = pd.DataFrame({"s": sc, "e": ep}).dropna(); out["P3 好又便宜"] = b.rank(pct=True).mean(axis=1)
        g = (T.rev / T.rev2)[pos3 & (T.rev2 > 0) & (T.rev > 0)].dropna(); out["P4 成長"] = g
        out["P5 最大20家"] = T.flt.dropna()
        return {k: list(v.sort_values(ascending=False, kind="stable").index) for k, v in out.items()}
