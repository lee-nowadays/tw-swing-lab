"""試抓證管會的季報數字：看連不連得上、要多久、幾家抓得到。公開資料，不碰資料庫。"""
import json, time, collections, pathlib, requests
from twswing.data import us_fin as f, us_universe as u
S = requests.Session(); S.headers.update({"User-Agent": "daily-market-page/1.0", "Accept-Encoding": "gzip"})
def get(url):
    r = S.get(url, timeout=60); return r.status_code, r.text
c, t = get(f.TICKERS); print("tickers", c, len(t), __import__("re").sub(r"<[^>]+>|\s+", " ", t)[:1200] if c != 200 else "")
if c != 200: raise SystemExit(0)
ids = f.ciks(t); uni = u.read_csv(); want = {x["id"]: ids.get(x["id"]) for x in uni}; print("沒有編號", [k for k, v in want.items() if not v])
who = set(want.values()); out = {}; t0 = time.time(); n = collections.Counter(); size = 0
qs, ys = f.periods("2026-12-25")
for tag in f.TAGS:
    for p in [*qs, *ys]:
        c, t = get(f.BASE.format(tag=tag, unit=f.UNITS.get(tag, "USD"), period=p)); n[c] += 1; size += len(t); time.sleep(0.12)
        if c == 200: out[f"{tag}|{p}"] = {k: [v["start"], v["end"], v["val"]] for k, v in f.rows(t).items() if k in who}
print("請求", n, round(time.time() - t0), "秒", size // 2**20, "MB")
for tag in f.TAGS: print(tag, [len(out.get(f"{tag}|{p}", {})) for p in [*qs, *ys]])
pathlib.Path("out").mkdir(exist_ok=True); json.dump({"ids": want, "raw": out}, open("out/sec.json", "w"), separators=(",", ":"))
