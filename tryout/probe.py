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

# 季報：抓一次、量時間、對帳
from twswing.web import us_fin as job
from twswing.data import us_fin as F
from concurrent.futures import ThreadPoolExecutor
raws = {}
def keep(t, c):
    raws[t] = F.fetch_yahoo(t, c); return raws[t]
print("fin", job.run(e, keep))
by = us_pages.fins(e); sp = [x["id"] for x in rows if x["sp"]]
print("沒有季報", [x["id"] for x in rows if x["id"] not in by])
print("沒年增", [t for t in by if by[t]["yoy"] is None])
print("外幣", {t: v["ccy"] for t, v in by.items() if v["ccy"] != "USD"})
print("EPS 被清掉", {t: [q["end"] for q, r in zip(sorted((q for q in raws[t]["q"] if q["rev"] is not None or q["eps"] is not None), key=lambda q: q["end"])[-5:], by[t]["q"]) if r["eps"] is None and q["eps"] is not None] for t in by if by[t]["ccy"] == "USD" and any(r["eps"] is None and q["eps"] is not None for q, r in zip(sorted((q for q in raws[t]["q"] if q["rev"] is not None or q["eps"] is not None), key=lambda q: q["end"])[-5:], by[t]["q"]))})
print("年增最多最少", sorted(((v["yoy"], t) for t, v in by.items() if v["yoy"] is not None))[:8], sorted(((v["yoy"], t) for t, v in by.items() if v["yoy"] is not None))[-14:])
print("季底最舊", sorted((v["q"][-1]["end"], t) for t, v in by.items())[:14])
def ccy_unused(t):
    try: return t, (yf.Ticker(t).info or {}).get("financialCurrency")
    except Exception: return t, "err"
for t in ("NVDA", "AAPL", "MSFT", "JPM", "WMT", "COST", "NKE", "MU", "TSLA", "TSM"): print(t, json.dumps(by.get(t)))
print("fin kb", len(json.dumps(by)) // 1024)
json.dump({"raw": raws, "by": by}, open(out / "fin.json", "w"))

# 模擬帳戶、本益比：對帳用
from twswing.web import us_paper as up
book = up.step(e)
print("PAPER 資料", len(book["rows"]), book["rows"][0]["d"], book["rows"][-1]["d"], "股息", book["divs"], "kb", len(json.dumps(book)) // 1024)
up.set_config(e, 30000, max("2026-01-02", book["rows"][0]["d"]))
v = up.view(e)
for k in ("rule", "hold"):
    r = v[k]; print("PAPER", k, {x: r[x] for x in ("started_on", "date", "equity", "return", "mdd", "cash", "position", "order", "fees_total", "dividends_total")}); print("PAPER", k, [(t["date"], t["side"], t["shares"], round(t["price"], 2), round(t["fee"], 2)) for t in r["trades"][:14]])
S = us_pages.screener(e); R = [dict(zip(S["cols"], x)) for x in S["data"]]
import collections
print("PE 原因", collections.Counter(x["pw"] for x in R))
print("PE 剛分割", [(x["id"], db.get_kv(e, "us_splits")[x["id"]]) for x in R if x["pw"] == "剛分割"])
print("PE 缺季", [x["id"] for x in R if x["pw"] == "缺季"])
q = sorted((x["pe"], x["id"]) for x in R if x["pe"] is not None); print("PE 最低", q[:12], "最高", q[-12:])
print("PE 類股", {i: us_pages.sector_pe(R, i) for i in sorted({x["ind"] for x in R if not x["etf"]})})

from twswing.web import us_soon as sn
t = time.time(); print("SOON", sn.run(e), round(time.time() - t), "秒")
K = db.get_kv(e, "us_soon"); X = us_pages.soon(e, S["date"])
print("SOON 有下次", sum(bool(x["next"]) for x in X.values()), "有放空", sum(bool(x["short"]) for x in X.values()), "有占比", sum(bool(x["short"] and x["short"]["pct"] is not None) for x in X.values()), "kb", len(json.dumps(K)) // 1024)
print("SOON 沒放空", [i for i in K["info"] if not X[i]["short"]], "沒占比", [i for i in X if X[i]["short"] and X[i]["short"]["pct"] is None])
print("SOON 占比高", sorted(((x["short"]["pct"], i) for i, x in X.items() if x["short"] and x["short"]["pct"] is not None), reverse=True)[:14])
print("SOON 變動大", sorted(((x["short"]["chg"], i) for i, x in X.items() if x["short"] and x["short"]["chg"] is not None), reverse=True)[:8])
print("SOON 例", {i: X.get(i) for i in ("NVDA", "NFLX", "SLB", "GM", "DAL", "JPM", "ALL", "ALB", "BRK-B", "BF-B", "TSM", "GOOGL", "GOOG", "FOXA")})
print("SOON 最近", sorted((x["next"]["day"], i, x["next"]["est"]) for i, x in X.items() if x["next"])[:25])
json.dump({"book": book, "view": v, "screener": R, "soon": X}, open(out / "paper.json", "w"))
