"""抓 Yahoo 日K 和標普 500 歷史成分，存到 $DATA（只放 Actions 快取，不 commit、不上傳）。"""
import io, json, os, re, sys, time, urllib.parse
import pandas as pd, requests, yfinance as yf
D, OUT = os.environ["DATA"], sys.argv[1]
os.makedirs(D, exist_ok=True); os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
LS = requests.get("https://api.github.com/repos/fja05680/sp500/contents/", timeout=60); print("contents", LS.status_code)
best = None
for f in LS.json() if LS.ok else []:
    print(f["name"], f["size"])
    if f["name"].endswith(".csv") and "Historical Components" in f["name"]:
        x = pd.read_csv(io.StringIO(requests.get(f["download_url"], timeout=60).text))
        if {"date", "tickers"} <= set(x.columns):
            x["date"] = pd.to_datetime(x["date"]).dt.strftime("%Y-%m-%d")
            if best is None or x["date"].max() > best[1]["date"].max(): best = (f["name"], x)
if best is None: sys.exit("沒有成分股檔")
h = best[1]; h.to_csv(f"{D}/members.csv", index=False)
h = h[h["date"] >= "2000-12-01"]
tick = sorted({t.strip() for s in h["tickers"] for t in s.split(",") if t.strip()})
ymap = {t: t.replace(".", "-") for t in tick}
ETF = ["SPY", "QQQ", "IWM", "SMH", "TQQQ", "^VIX"]
allt = ETF + sorted(set(ymap.values()))
got = {}
def take(ids):
    for i in range(0, len(ids), 50):
        b = ids[i:i+50]
        try:
            raw = yf.download(b, start="1993-01-01", end="2026-12-31", auto_adjust=False, actions=True, progress=False, group_by="ticker", threads=4)
        except Exception as e:
            print("batch fail", i, type(e).__name__); continue
        for t in b:
            if t not in raw.columns.get_level_values(0): continue
            g = raw[t].dropna(subset=["Close"])
            g = g[g["Close"] > 0]
            if len(g): got[t] = g
        time.sleep(1)
take(allt)
for w in (20, 60):
    miss = [t for t in allt if t not in got]; print("missing", len(miss)); time.sleep(w); take(miss)
rows = []
for t, g in got.items():
    g = g.reset_index()
    rows.append(pd.DataFrame({"ticker": t, "date": pd.to_datetime(g["Date"]).dt.strftime("%Y-%m-%d"), "open": g["Open"], "high": g["High"], "low": g["Low"],
        "close": g["Close"], "volume": g["Volume"], "div": g["Dividends"].fillna(0) if "Dividends" in g else 0.0, "split": g["Stock Splits"].fillna(0) if "Stock Splits" in g else 0.0}))
b = pd.concat(rows, ignore_index=True); b.to_csv(f"{D}/bars.csv.gz", index=False)
info = {"members_file": best[0], "yfinance": yf.__version__, "members_last": str(h["date"].max()), "tickers_wanted": len(tick), "tickers_got": len([t for t in ymap.values() if t in got]),
        "rows": len(b), "last": b["date"].max(), "etf_first": {t: got[t].index.min().strftime("%Y-%m-%d") for t in ETF if t in got}}
json.dump(info, open(OUT, "w"), ensure_ascii=False, indent=1); print(info)
