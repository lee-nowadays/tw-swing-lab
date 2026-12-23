"""稽核用診斷（只輸出計數）：缺產業別的股票有多少、是不是多半是下市股、在每月成交金額前 300 名股票池裡佔多少。
用法：python research_desk/review/actions_review.py <twswing.sqlite> <repo_root> <out.json>"""
import json
import sqlite3
import sys

import pandas as pd

DB, REPO, OUT = sys.argv[1:4]
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
stk = pd.read_sql("SELECT stock_id, market, industry, delisted_on FROM stocks", c)
p = pd.read_sql("SELECT stock_id, date, turnover FROM prices WHERE date >= '2015-01-01'", c, parse_dates=["date"])
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}")]
last = p.groupby("stock_id").date.max()
end = p.date.max()
stk = stk[stk.stock_id.isin(last.index)].set_index("stock_id")
stk["noind"] = stk.industry.isna() | (stk.industry.fillna("").str.strip() == "")
stk["gone"] = last.reindex(stk.index) < end - pd.Timedelta(days=30)
out = {"stocks_with_prices": int(len(stk)),
       "no_industry": int(stk.noind.sum()),
       "no_industry_and_stopped_trading": int((stk.noind & stk.gone).sum()),
       "no_industry_still_trading": int((stk.noind & ~stk.gone).sum()),
       "stopped_trading_total": int(stk.gone.sum()),
       "stopped_trading_with_industry": int((~stk.noind & stk.gone).sum())}
TV = p.pivot(index="date", columns="stock_id", values="turnover")
liq = TV.rolling(60, min_periods=40).mean()
me = liq.index.to_series().groupby(liq.index.to_period("M")).max()
rows = []
for d in me[me >= pd.Timestamp("2016-01-01")]:
    u = liq.loc[d].dropna().nlargest(300).index
    rows.append({"y": d.year, "n": len(u), "noind": int(stk.noind.reindex(u).fillna(True).sum()),
                 "gone_later": int(stk.gone.reindex(u).fillna(False).sum())})
df = pd.DataFrame(rows)
out["universe_top300_by_year"] = df.groupby("y")[["n", "noind", "gone_later"]].mean().round(1).reset_index().to_dict("records")
out["universe_noind_share_pct"] = round(100 * df.noind.sum() / df.n.sum(), 2)
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False))
