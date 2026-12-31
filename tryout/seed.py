"""真的 Yahoo 價格 → 暫存 SQLite（和正式網站同一套程式），沒有任何使用者資料。"""
import json, sys
from datetime import date, timedelta
import pandas as pd
from twswing.web import db, us_daily, us_paper
O = sys.argv[1]; S = us_daily.last_session()
df = us_paper.fetch_yahoo(); df.to_csv("/tmp/px.csv", index=False)
print(df.groupby("stock_id").agg(n=("date", "size"), a=("date", "min"), b=("date", "max"), d=("div", lambda x: (x > 0).sum())))
def base(name, mix):
    e = db.get_engine(f"sqlite:///{O}/{name}.sqlite"); db.init_db(e)
    q = us_daily.fetch_yfinance(["QQQ", "SPY"], us_daily.full_start(S)); us_daily.store(e, q, S); us_daily.compute_and_store(e)
    d = df[(df.stock_id == "QQQ") & (df["div"] > 0) & (df.date >= (date.fromisoformat(S) - timedelta(days=800)).isoformat())]
    db.set_kv(e, "us_dividends", {"QQQ": dict(zip(d.date, d["div"].round(6)))})
    db.set_kv(e, "us_paper", {"capital": 30000, "start_on": "2026-12-24"})
    us_paper.step(e)
    if mix: print(us_paper.step_mix(e, lambda: df, us_paper.fetch_backup, S))
    return e
base("old", False); e = base("new", True)
import time
out = {}
for n, start in (("今年", "2026-01-02"), ("5年", "2021-12-30"), ("10年", "2016-12-30"), ("2008", None)):
    v = us_paper.view(e); start = start or v["config"]["earliest_start"]
    us_paper.set_config(e, 30000, start); us_paper.set_mix(e, {"VT": 50, "SPY": 50})
    t = time.time(); v = us_paper.view(e); t = time.time() - t
    out[n] = {a["id"]: {k: a[k] for k in ("name", "started_on", "date", "equity", "return", "vs", "mdd", "fees_total", "dividends_total", "cash", "orders", "short")} | {"held": {p["sid"]: p["shares"] for p in a["positions"]}, "deals": sum(t["side"] != "dividend" for t in a["trades"])} for a in v["accounts"]}
    print(n, round(t, 2), "秒", len(json.dumps(v)), "bytes", v["data_date"], v["stale"])
    for k, a in out[n].items(): print(f"  {k:7} {a['return']:+8.2%} vs {a['vs']:+8.2%} mdd {a['mdd']:7.2%} fee {a['fees_total']:.0f} deals {a['deals']} {a['held']} cash {a['cash']:.0f} {a['orders']}")
json.dump(out, open("out/numbers.json", "w"), ensure_ascii=False, indent=1)
print("mix kv", len(json.dumps(db.get_kv(e, "us_mix_bars"))))
json.dump({k: db.get_kv(e, k) for k in ("us_paper_bars", "us_mix_bars")}, open("/tmp/book.json", "w"))
db.set_kv(e, "us_paper", {"capital": 30000, "start_on": "2026-12-24"})
with e.begin() as c: c.execute(db.kv.delete().where(db.kv.c.key == "us_paper_mix"))
