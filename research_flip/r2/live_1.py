"""探路 2：Yahoo 台股延遲多久、60 分 K 抓 420 檔要多久、上櫃除權息預告在哪、robots。不輸出價格。"""
import json, sys, time, urllib.request, sqlite3
UA = {"user-agent": "Mozilla/5.0 (tw-swing-lab research)"}
def get(u, t=25):
    s = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=t) as r:
            return r.status, r.read(), round(time.time() - s, 2)
    except Exception as e: return f"{type(e).__name__} {e}"[:150], b"", round(time.time() - s, 2)
O = {}
for nm, u in {"robots_yq1": "https://query1.finance.yahoo.com/robots.txt", "robots_yq2": "https://query2.finance.yahoo.com/robots.txt", "robots_twse": "https://www.twse.com.tw/robots.txt",
              "robots_tpex": "https://www.tpex.org.tw/robots.txt", "robots_openapi_twse": "https://openapi.twse.com.tw/robots.txt"}.items():
    st, b, t = get(u); O[nm] = [st, b[:500].decode("utf8", "replace")]
for nm in ("exDailyPre", "exDailyP", "exPre", "exForecast", "exDailyNotice", "exDaily"):
    st, b, t = get(f"https://www.tpex.org.tw/www/zh-tw/bulletin/{nm}?response=json"); O["tpex_" + nm] = [st, t, b[:200].decode("utf8", "replace")]; time.sleep(2)
for i in range(2):
    st, b, t = get("https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost", 60); O[f"tpex_openapi_{i}"] = [st, t, b[:400].decode("utf8", "replace")]
import yfinance as yf, pandas as pd
i = {}
for s in ("2330.TW", "6488.TWO"):
    try: x = yf.Ticker(s).info; i[s] = {k: x.get(k) for k in ("exchangeDataDelayedBy", "quoteSourceName", "marketState", "exchange", "sourceInterval")}
    except Exception as e: i[s] = str(e)[:200]
O["delay"] = i
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
d = con.execute("select max(date) from prices").fetchone()[0]
rows = con.execute("select p.stock_id, s.market, p.close from prices p join stocks s on s.stock_id=p.stock_id where p.date=? and p.stock_id glob '[1-9][0-9][0-9][0-9]' order by p.turnover desc limit 420", (d,)).fetchall()
tk = [s + (".TW" if m == "twse" else ".TWO") for s, m, _ in rows]
t0 = time.time()
z = yf.download(tk, interval="60m", period="3mo", auto_adjust=False, progress=False, threads=8, group_by="ticker", prepost=False)
O["yf60"] = {"sec": round(time.time() - t0, 1), "cols": len(set(c[0] for c in z.columns)), "rows": len(z), "last": str(z.index[-1]), "tz": str(z.index.tz)}
q = z.stack(level=0, future_stack=True) if hasattr(z, "stack") else None
q = q.dropna(subset=["Close"]); lt = q.index.get_level_values(0).tz_convert("Asia/Taipei")
O["yf60"]["bars_1224"] = pd.Series(lt[lt.strftime("%Y-%m-%d") == "2026-12-24"].strftime("%H:%M")).value_counts().to_dict()
O["yf60"]["tickers_ok_1224"] = int(q[lt.strftime("%Y-%m-%d") == "2026-12-24"].index.get_level_values(1).nunique())
O["yf60"]["dates_tail"] = sorted(set(lt.strftime("%Y-%m-%d")))[-6:]
json.dump(O, open(sys.argv[3], "w"), ensure_ascii=False, indent=1); print(json.dumps(O, ensure_ascii=False)[:5000])
