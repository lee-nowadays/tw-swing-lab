"""抓 Yahoo 60 分 K（約 730 個交易日）和 5 分 K（約 60 天）。只在 Actions 跑（工作代號 fetchminute）。
股票清單：2024-01-01 以後任一天「前 20 日平均成交金額 ≥ 1 億」的普通股；5 分 K 取最近 60 日均額最大的 400 檔。
行情存到 $SAVE（流程會加密），輸出檔只有涵蓋率，沒有代號或價格。"""
import json, logging, os, random, sqlite3, sys, time
import numpy as np, pandas as pd, yfinance as yf
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
db, root, out = sys.argv[1:4]
SAVE = os.environ["SAVE"]
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
p = pd.read_sql("SELECT stock_id, date, turnover FROM prices WHERE date >= '2023-11-15' AND close > 0", con)
st = pd.read_sql("SELECT stock_id, market FROM stocks", con).drop_duplicates("stock_id").set_index("stock_id").market
p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}")].sort_values(["stock_id", "date"])
p["a"] = p.groupby("stock_id").turnover.transform(lambda x: x.rolling(20).mean())
u24 = set(p[(p.date >= "2024-01-01") & (p.date < "2025-01-01") & (p.a >= 1e8)].stock_id)
u = sorted(set(p[(p.date >= "2024-01-01") & (p.a >= 1e8)].stock_id))
last = p[p.date >= p.date.drop_duplicates().nlargest(60).min()].groupby("stock_id").turnover.mean().sort_values(ascending=False)
top5 = [s for s in last.index if s in set(u)][:400]
lastday = p.groupby("stock_id").date.max()
cands = lambda s: {"twse": [".TW", ".TWO"], "tpex": [".TWO", ".TW"]}.get(st.get(s), [".TW", ".TWO"])  # noqa: E731


def grab(tk, iv, per):
    """一批代號 → {ticker: df}"""
    try:
        q = yf.download(tk, interval=iv, period=per, progress=False, auto_adjust=False, actions=False, group_by="ticker", threads=4)
    except Exception as e:
        print("  批次錯", type(e).__name__, flush=True)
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


def run(sids, iv, per, batch):
    got, todo = {}, {s: cands(s) for s in sids}
    for rnd in range(4):
        miss = [s for s in sids if s not in got]
        if not miss:
            break
        b = [batch, batch, 10, 5][rnd]
        sfx = [0, 0, 1, 0][rnd]                       # 第 3 輪試另一個字尾（換過市場的）
        for i in range(0, len(miss), b):
            m = {s + todo[s][sfx]: s for s in miss[i:i + b]}
            for t, d in grab(list(m), iv, per).items():
                got[m[t]] = d
            time.sleep(1.5 + random.random() * 1.5)
        print(iv, "輪", rnd, "拿到", len(got), "/", len(sids), flush=True)
        time.sleep(20)
    rows = []
    for s, d in got.items():
        ix = d.index.tz_convert("Asia/Taipei")
        rows.append(pd.DataFrame({"sid": int(s), "ymd": (ix.year * 10000 + ix.month * 100 + ix.day).values, "hm": (ix.hour * 100 + ix.minute).values,
                                  **{k[0].lower(): d[k].values.astype(float) for k in ("Open", "High", "Low", "Close", "Volume")}}))
    x = pd.concat(rows, ignore_index=True).sort_values(["sid", "ymd", "hm"], kind="stable")
    np.savez_compressed(f"{SAVE}/yf_{iv}.npz", **{c: x[c].values for c in x.columns})
    dl = [s for s in sids if lastday[s] < "2026-12-01"]
    f = x.groupby("sid").ymd.min()
    return {"asked": len(sids), "got": len(got), "rows": len(x), "first": int(x.ymd.min()), "last": int(x.ymd.max()), "days": int(x.ymd.nunique()),
            "asked_u2024": len([s for s in sids if s in u24]), "got_u2024": len([s for s in got if s in u24]), "asked_delisted": len(dl), "got_delisted": len([s for s in dl if s in got]),
            "first_before_2024_02": int((f < 20240201).sum()), "bars_per_day": {int(k): int(v) for k, v in x.groupby(["sid", "ymd"]).size().value_counts().head(8).items()},
            "vol0_pct_by_hm": {int(k): round(100 * float(v), 1) for k, v in (x.v == 0).groupby(x.hm).mean().head(12).items()}}


r = {"60m": run(u, "60m", "730d", 40)}
print(r, flush=True)
r["5m"] = run(top5, "5m", "60d", 40)
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump(r, open(out, "w"), ensure_ascii=False, indent=1)
print(r["5m"])
