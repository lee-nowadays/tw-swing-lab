"""用 main 那一版的程式存一份舊資料（VT、SPY、QQQ、SHY），給「改前」截圖和換標的那一刻的測試用。"""
import sys
from datetime import date, timedelta
from twswing.web import db, us_daily, us_paper
O = sys.argv[1]; S = us_daily.last_session(); df = us_paper.fetch_yahoo()
e = db.get_engine(f"sqlite:///{O}/old.sqlite"); db.init_db(e)
q = us_daily.fetch_yfinance(["QQQ", "SPY"], us_daily.full_start(S)); us_daily.store(e, q, S); us_daily.compute_and_store(e)
d = df[(df.stock_id == "QQQ") & (df["div"] > 0) & (df.date >= (date.fromisoformat(S) - timedelta(days=800)).isoformat())]
db.set_kv(e, "us_dividends", {"QQQ": dict(zip(d.date, d["div"].round(6)))})
db.set_kv(e, "us_paper", {"capital": 30000, "start_on": "2026-12-24"})
us_paper.step(e); print("舊版", us_paper.step_mix(e, lambda: df, us_paper.fetch_backup, S), [a["name"] for a in us_paper.view(e)["accounts"]])
