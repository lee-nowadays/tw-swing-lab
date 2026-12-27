"""抓 Yahoo 日 K 2005-10～2016-12（舊年段用，規則見 SPEC3.md）。只在 Actions 跑（代號 fetchold）。行情存到 $SAVE（流程會加密），輸出檔只有涵蓋率。"""
import json, logging, os, random, sqlite3, sys, time
import numpy as np, pandas as pd, yfinance as yf
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
db, root, out = sys.argv[1:4]
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
st = pd.read_sql("SELECT stock_id, market FROM stocks", con).drop_duplicates("stock_id")
st = st[st.stock_id.str.fullmatch(r"[1-9]\d{3}")]
first = pd.read_sql("SELECT stock_id, MIN(date) f, MAX(date) l FROM prices GROUP BY stock_id", con).set_index("stock_id")
lo = first.f.min()
ids = [s for s in st.stock_id if s in first.index and first.f[s] <= str((pd.Timestamp(lo) + pd.Timedelta(days=40)).date())]      # 研究資料庫一開始就有的
print("資料庫從", lo, "檔數", len(ids), flush=True)
mk = st.set_index("stock_id").market
sfx = {s: ([".TWO", ".TW"] if mk[s] == "tpex" else [".TW", ".TWO"]) for s in ids}


def grab(tk):
    try:
        q = yf.download(tk, start="2005-10-01", end="2026-12-26", progress=False, auto_adjust=False, actions=True, group_by="ticker", threads=4)
    except Exception as e:
        print("批次錯", type(e).__name__, flush=True)
        return {}
    r = {}
    for t in tk:
        try:
            d = q[t] if isinstance(q.columns, pd.MultiIndex) else q
            d = d.dropna(subset=["Open", "Close"])
            if len(d):
                r[t] = d
        except KeyError:
            pass
    return r


got = {}
for rnd, (b, x) in enumerate([(40, 0), (40, 0), (20, 1)]):
    miss = [s for s in ids if s not in got]
    for i in range(0, len(miss), b):
        m = {s + sfx[s][x]: s for s in miss[i:i + b]}
        for t, d in grab(list(m)).items():
            got[m[t]] = d
        time.sleep(1 + random.random())
    print("輪", rnd, len(got), "/", len(ids), flush=True)
idx = grab(["^TWII", "0050.TW", "^GSPC", "^IXIC", "^SOX", "^VIX", "TSM"])
rows = []
for s, d in {**got, **idx}.items():
    z = pd.DataFrame({k.lower().replace(" ", ""): d[k].values.astype(float) if k in d else 0. for k in ("Open", "High", "Low", "Close", "Adj Close", "Volume", "Dividends", "Stock Splits")})
    z.insert(0, "date", pd.DatetimeIndex(d.index).strftime("%Y-%m-%d"))
    z.insert(0, "sid", s)
    late = z[(z.date >= "2017-01-01") & (z.stocksplits > 0)]      # 2017 年以後只留分割、配股，用來還原當時的價格
    rows.append(pd.concat([z[z.date < "2017-01-01"], late]))
x = pd.concat(rows, ignore_index=True)
x.to_csv(os.environ["SAVE"] + "/old_daily.csv.gz", index=False)
f = x[x.sid.isin(got)].groupby("sid").date.min()
r = {"db_from": str(lo), "asked": len(ids), "got": len(got), "rows": len(x), "index": {k: [str(v.index[0].date()), len(v)] for k, v in idx.items()}, "stocks_by_first_year": {str(k): int(v) for k, v in f.str[:4].value_counts().sort_index().items()},
     "delisted_asked": int((first.l[ids] < "2026-12-01").sum()), "delisted_got": int((first.l[[s for s in ids if s in got]] < "2026-12-01").sum()), "div_rows": int((x.dividends > 0).sum()), "split_rows": int((x.stocksplits > 0).sum())}
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump(r, open(out, "w"), ensure_ascii=False, indent=1)
print(r)
