import pandas as pd, yfinance as yf
T = ["VT","SPY","QQQ","GLD","IEF","TLT","BND","AGG","SHY","XLP","XLV","VTI","IWM","VYM","LQD","IAU"]
raw = yf.download(T, start="2004-11-01", auto_adjust=False, actions=True, progress=False, group_by="ticker", threads=False)
o = []
for t in T:
    g = raw[t].dropna(subset=["Close"])
    o.append(pd.DataFrame({"stock_id": t, "date": [d.strftime("%Y-%m-%d") for d in g.index], "open": g["Open"].to_numpy(float), "close": g["Close"].to_numpy(float), "adj": g["Adj Close"].to_numpy(float), "div": g["Dividends"].fillna(0).to_numpy(float), "split": g["Stock Splits"].fillna(0).to_numpy(float)}))
pd.concat(o).to_csv("/tmp/cand.csv", index=False)
