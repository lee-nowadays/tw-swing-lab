"""第二步：每家公司的 SEC 財報（companyfacts，含申報日 filed）和目前代號，再抓 Yahoo 日K。不算績效。
財報（公有領域）存進分支 out/facts.csv.gz；Yahoo 日K 只留在 Actions 快取。"""
import contextlib, io, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests, yfinance as yf
D, OUT = sys.argv[1], sys.argv[2]; od = os.path.dirname(OUT)
S = requests.Session(); S.headers["User-Agent"] = "long-hold-research/1.0"
M = pd.read_csv("research_us_long_hold/map.csv", keep_default_na=False)
CIK = sorted({int(c) for x in M.ciks for c in x.split()})
FLOW = ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet", "SalesRevenueServicesNet",
        "RevenuesNetOfInterestExpense", "NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations", "EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic", "GrossProfit", "WeightedAverageNumberOfDilutedSharesOutstanding"]
STOCK = ["Assets", "Liabilities", "StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "CommonStockSharesOutstanding"]
DEI = ["EntityPublicFloat", "EntityCommonStockSharesOutstanding"]
def get(u):
    for i in range(4):
        try:
            r = S.get(u, timeout=120)
            if r.status_code == 200: return r.json()
            if r.status_code == 404: return None
            print(r.status_code, u); time.sleep(10 * (i + 1))
        except Exception as e: print(type(e).__name__, u); time.sleep(5)
rows, sub = [], []
t0 = time.time()
def one(c):
    a = time.time(); f = get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c:010d}.json"); s = get(f"https://data.sec.gov/submissions/CIK{c:010d}.json"); r = []
    if f:
        for ns, tags in (("us-gaap", FLOW + STOCK), ("dei", DEI)):
            for tg in tags:
                for un, L in f["facts"].get(ns, {}).get(tg, {}).get("units", {}).items():
                    if un not in ("USD", "USD/shares", "shares"): continue
                    for e in L:
                        if not e["form"].startswith(("10-K", "10-Q" if tg in ("EntityCommonStockSharesOutstanding",) else "10-K", "20-F")): continue
                        if tg in FLOW:
                            if not e.get("start"): continue
                            n = (pd.Timestamp(e["end"]) - pd.Timestamp(e["start"])).days
                            if not 340 <= n <= 385: continue
                        r.append((c, tg, e.get("start", ""), e["end"], e["val"], e["form"], e["filed"], e["accn"]))
    q = (c, s and s.get("name"), s and " ".join(s.get("tickers") or []), s and s.get("sic"), s and s.get("sicDescription"), s and "; ".join(x["name"] for x in s.get("formerNames") or []), len(r))
    time.sleep(max(0, 1.0 - (time.time() - a))); return r, q     # 4 條線、每條每秒最多 2 次 → 低於 SEC 每秒 10 次的上限
with ThreadPoolExecutor(4) as ex:
    for r, q in ex.map(one, CIK): rows += r; sub.append(q)
F = pd.DataFrame(rows, columns=["cik", "tag", "start", "end", "val", "form", "filed", "accn"]).drop_duplicates(["cik", "tag", "start", "end", "val", "filed"])
F["accn"] = F.accn.str[-9:]; F.to_csv(f"{od}/facts.csv.gz", index=False)
U = pd.DataFrame(sub, columns=["cik", "name", "tickers", "sic", "sicdesc", "former", "nfacts"]); U.to_csv(f"{od}/companies.csv", index=False); print("facts", len(F), "ciks", len(CIK), round(time.time() - t0))
# Yahoo：成分股當時代號＋公司現在代號＋ETF
ETF = "SPY QQQ RSP MOAT QUAL SPHQ MTUM VLUE USMV SCHD VTV IWD VUG DVY VIG COWZ XLB XLE XLF XLI XLK XLP XLU XLV XLY TWD=X".split()
now = {int(r.cik): (r.tickers or "").split() for r in U.itertuples()}
want = set(ETF) | {t.replace(".", "-") for t in M.ticker} | {t for x in M.ciks for c in x.split() for t in now.get(int(c), []) if len(t) <= 6}
want = sorted(want); got = {}
def take(ids):
    for i in range(0, len(ids), 50):
        b = ids[i:i + 50]
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                raw = yf.download(b, start="1993-01-01", end="2026-12-31", auto_adjust=False, actions=True, progress=False, group_by="ticker", threads=4)
        except Exception as e: print("batch fail", i, type(e).__name__); continue
        for t in b:
            if t not in raw.columns.get_level_values(0): continue
            g = raw[t].dropna(subset=["Close"]); g = g[g["Close"] > 0]
            if len(g): got[t] = g
        time.sleep(1)
take(want)
for w in (20, 60):
    miss = [t for t in want if t not in got]; print("missing", len(miss)); time.sleep(w); take(miss)
P = pd.concat([pd.DataFrame({"sym": t, "date": g.index.strftime("%Y-%m-%d"), "close": g["Close"].values, "vol": g["Volume"].values, "div": g["Dividends"].fillna(0).values if "Dividends" in g else 0.0,
    "split": g["Stock Splits"].fillna(0).values if "Stock Splits" in g else 0.0}) for t, g in got.items()], ignore_index=True)
P.to_parquet(f"{D}/px.parquet", index=False)
cov = P.groupby("sym").date.agg(["min", "max", "size"]); cov.to_csv(f"{od}/px_cov.csv")
json.dump({"yfinance": yf.__version__, "ciks": len(CIK), "facts": len(F), "no_facts": [int(q[0]) for q in sub if not q[6]], "want": len(want), "got": len(got), "last": P.date.max()}, open(OUT, "w"), indent=1); print(open(OUT).read())
