"""一次性、只讀：12/16 起每一筆 reference 前後的成交日，分辨「前一天沒成交」和真的事件。不印任何持倉。"""
import sys
sys.path.insert(0, "scripts")
from check_corporate_actions import read_only
from sqlalchemy import select
from twswing.web import db

e = db.get_engine()
ca, p = db.corporate_actions, db.prices
refs = read_only(e, select(ca).where(ca.c.kind == "reference", ca.c.date >= "2026-12-01")).sort_values(["date", "stock_id"])
days = sorted(read_only(e, select(p.c.date).where(p.c.date >= "2026-11-20").distinct())["date"].astype(str))
print("reference 共", len(refs))
px = read_only(e, select(p.c.stock_id, p.c.date, p.c.close, p.c.volume).where(p.c.stock_id.in_(sorted(set(refs["stock_id"]))), p.c.date >= "2026-11-20"))
for r in refs.itertuples():
    d = str(r.date)
    h = px[(px["stock_id"] == r.stock_id)].assign(date=lambda x: x["date"].astype(str)).sort_values("date")
    before, now = h[h["date"] < d], h[h["date"] == d]
    last = before.iloc[-1] if len(before) else None
    prev = max((x for x in days if x < d), default=None)
    print(f"R {d} {r.stock_id} {r.before_price:g}→{r.after_price:g} ({(r.after_price/r.before_price-1)*100:+.1f}%)",
          f"當天收 {now.iloc[0].close:g} 量 {now.iloc[0].volume:g}" if len(now) else "當天沒行情",
          f"前一筆 {last.date} 收 {last.close:g}" if last is not None else "前面沒行情",
          "前一天有成交" if last is not None and last.date == prev else "前一天沒成交")
