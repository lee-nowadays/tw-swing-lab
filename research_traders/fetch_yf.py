"""在 GitHub Actions 用 yfinance 抓額外的美股 ETF（只存在 runner 暫存資料夾，不 commit 原始價格）。
用法：python research_traders/fetch_yf.py <out.csv.gz>"""
import sys
import time

import pandas as pd
import yfinance as yf

TICKERS = ["EFA", "AGG", "EEM", "LQD", "VNQ", "DBC", "SCZ", "TMF", "IJS", "VTI", "ACWX", "^VIX3M", "BND", "VSS"]
rows = []
for t in TICKERS:
    for k in range(3):
        try:
            d = yf.download(t, start="1995-01-01", auto_adjust=False, progress=False, actions=False)
            if len(d):
                break
        except Exception as e:  # noqa: BLE001
            print(t, "retry", e)
        time.sleep(5)
    if not len(d):
        print("缺", t)
        continue
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d = d.reset_index().rename(columns={"Date": "date", "Open": "open", "High": "high", "Low": "low",
                                        "Close": "close", "Adj Close": "adj_close"})
    d["ticker"] = t
    rows.append(d[["ticker", "date", "open", "high", "low", "close", "adj_close"]])
    print(t, d.date.min(), d.date.max(), len(d))
pd.concat(rows).to_csv(sys.argv[1], index=False)
