"""試抓：在 GitHub 的機器上用暫存的 SQLite 跑一次美股市場頁，看抓不抓得齊、要多久。不碰正式資料庫。"""
import json, os, sys, time
from pathlib import Path
from twswing.web import db, us_market, us_daily, us_pages
from twswing.data import us_universe as uni
out = Path("out"); out.mkdir(exist_ok=True)
e = db.get_engine(os.environ["DATABASE_URL"]); db.init_db(e)
rows, note = uni.fetch(us_market.get_text, [])
print("名單", len(rows), sum(x["sp"] for x in rows), sum(x["nd"] for x in rows), note, sorted({x["ind"] for x in rows}), [x["id"] for x in rows if x["ind"] == "未分類"])
if not rows:
    for k, u in uni.WIKI.items():
        try:
            t = us_market.get_text(u); p = uni.parse_table(t); print(k, len(t), len(p), p[:2]); q = uni._Tables(); q.feed(t); print('表', [(len(x), x[0] if x else None) for x in q.tables][:12])
        except Exception as x: print(k, repr(x))
print("daily", us_daily.run(e))
import yfinance as yf
x = us_market.download(["NVDA"], "2024-01-01"); print("單檔", len(x), x["split"].max(), "volume")
for tw in ("2330", "2303", "3711", "2412"):  # 只給預覽用：ADR 要比的四檔台股真的收盤
    h = yf.Ticker(tw + ".TW").history(period="5d", auto_adjust=False)
    with e.begin() as x: x.execute(db.prices.insert(), [{"stock_id": tw, "date": str(h.index[-1].date()), "close": float(h["Close"].iloc[-1])}])
print("再跑一次要一樣")
t = time.time(); print("market", us_market.run(e), round(time.time() - t), "秒")
d, s = us_pages.dashboard(e), us_pages.screener(e)
print("沒抓到", d["missing"], "可疑", d["suspect"], "kb", len(json.dumps(d)) // 1024, len(json.dumps(s)) // 1024, d["fresh"])
json.dump(rows, open(out / "universe.json", "w"), ensure_ascii=False)
from sqlalchemy import select
json.dump({"dashboard": d, "screener": s, "series": us_pages.series(e, [x[0] for x in s["data"]])}, open(out / "us.json", "w"), ensure_ascii=False)

import csv
with open("out/us_universe.csv", "w", encoding="utf-8", newline="") as f:
    f.write("# 成分股名單：維基百科「List of S&P 500 companies」「List of NASDAQ-100 companies」（CC BY-SA 4.0），由 twswing.data.us_universe 整理\n")
    w = csv.writer(f); w.writerow(["id", "en", "ind", "sp", "nd"])
    for r in sorted(rows, key=lambda r: r["id"]): w.writerow([r["id"], r["en"], r["ind"], int(r["sp"]), int(r["nd"])])
