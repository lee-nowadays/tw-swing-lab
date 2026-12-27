"""免費新聞來源抓不抓得到、多久更新、時間欄位長怎樣。只印統計，不印內容。"""
import collections, datetime as dt, email.utils, json, os, re, sys, requests
H = {"User-Agent": "Mozilla/5.0 (compatible; tw-swing-lab research)"}
now = dt.datetime.now(dt.timezone.utc)
R = {"now_utc": now.isoformat()[:19]}


def get(u):
    try:
        r = requests.get(u, headers=H, timeout=40)
        r.encoding = "utf-8"
        return r
    except Exception as e:  # noqa: BLE001
        return type(e).__name__


for h in ("tw.stock.yahoo.com", "openapi.twse.com.tw", "www.tpex.org.tw", "feeds.feedburner.com", "www.cna.com.tw"):
    r = get(f"https://{h}/robots.txt")
    t = "" if isinstance(r, str) else r.text
    R["robots " + h] = {"http": r if isinstance(r, str) else r.status_code, "star_rules": re.findall(r"(?im)^(?:disallow|allow):.*$", t.split("User-agent: *", 1)[-1])[:15], "mentions_rss": bool(re.search(r"(?i)rss", t))}
for n, u in {"上市重大訊息": "https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "上櫃重大訊息": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O"}.items():
    r = get(u)
    try:
        j = r.json()
        d = next(k for k in j[0] if "發言日期" in k or k == "Date" or "date" in k.lower())
        ks = list(j[0])
        tm = next((k for k in ks if "發言時間" in k or "Time" in k), None)
        R[n] = {"http": r.status_code, "n": len(j), "cols": ks, "last_modified": r.headers.get("Last-Modified"), "dates": collections.Counter(str(x[next((k for k in ks if "發言日期" in k), d)]) for x in j).most_common(6), "hours": dict(sorted(collections.Counter(str(x[tm]).zfill(6)[:2] for x in j).items())) if tm else None}
    except Exception as e:  # noqa: BLE001
        R[n] = {"err": type(e).__name__, "http": r if isinstance(r, str) else r.status_code}
for n, u in {"Yahoo 個股": "https://tw.stock.yahoo.com/rss?s=2330", "Yahoo 個股2": "https://tw.stock.yahoo.com/rss?s=2603", "Yahoo 台股盤勢": "https://tw.stock.yahoo.com/rss?category=tw-market", "中央社財經": "https://feeds.feedburner.com/rsscna/finance"}.items():
    r = get(u)
    if isinstance(r, str):
        R[n] = r
        continue
    p = [email.utils.parsedate_to_datetime(x).astimezone(dt.timezone.utc) for x in re.findall(r"<pubDate>(.*?)</pubDate>", r.text) if x.strip()]
    R[n] = {"http": r.status_code, "type": r.headers.get("Content-Type"), "items": r.text.count("<item>"), "raw_example": re.findall(r"<pubDate>(.*?)</pubDate>", r.text)[:1], "newest_min_ago": round((now - max(p)).total_seconds() / 60) if p else None, "oldest_hours_ago": round((now - min(p)).total_seconds() / 3600, 1) if p else None}
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump(R, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
