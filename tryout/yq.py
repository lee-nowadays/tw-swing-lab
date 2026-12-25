"""試 Yahoo 的季報：抓得到幾家、幾季、要多久。只印家數和幾家大公司的公開數字。"""
import time, collections, json, pathlib, io, contextlib, logging
from concurrent.futures import ThreadPoolExecutor
import yfinance as yf, pandas as pd
from twswing.data import us_universe as u
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
uni = [x["id"] for x in u.read_csv()]; t0 = time.time()
def one(t):
    for w in (0, 3):
        time.sleep(w)
        try:
            d = yf.Ticker(t).quarterly_income_stmt
            if d is not None and len(d):
                g = lambda k: {str(c.date()): (None if pd.isna(v) else float(v)) for c, v in d.loc[k].items()} if k in d.index else {}
                return t, {k: g(k) for k in ("Total Revenue", "Diluted EPS", "Net Income Common Stockholders", "Diluted Average Shares", "Net Income")}
        except Exception as e: err = type(e).__name__
    return t, None
with ThreadPoolExecutor(4) as ex: out = dict(ex.map(one, uni))
print("花了", round(time.time() - t0), "秒，抓不到", [k for k, v in out.items() if not v])
n = lambda k: collections.Counter(sum(x is not None for x in v[k].values()) for v in out.values() if v)
print("營收幾季", n("Total Revenue"), "EPS 幾季", n("Diluted EPS"))
print("最新一季", collections.Counter(max((d for d, x in v["Total Revenue"].items() if x is not None), default="") for v in out.values() if v).most_common(12))
for t in ("NVDA", "AAPL", "MSFT", "JPM", "WMT", "COST"): print(t, json.dumps(out.get(t))[:420])
pathlib.Path("out").mkdir(exist_ok=True); json.dump(out, open("out/yq.json", "w"))
