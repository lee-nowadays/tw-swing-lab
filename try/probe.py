"""公開網址各看一次：除權息預告有沒有今天的、新聞多久前的。只印日期和筆數。"""
import collections, datetime as dt, re, requests
from email.utils import parsedate_to_datetime
from twswing.web import overnight as ov
print("現在", dt.datetime.now(dt.timezone(dt.timedelta(hours=8))))
for m, x in ov.Sources().ex_lists().items():
    c = collections.Counter(d for d, _ in x or []); print("除權息預告", m, None if x is None else sorted(c.items())[:6])
for n, u in (("台股盤勢", "https://tw.stock.yahoo.com/rss?category=tw-market"), ("個股2330", "https://tw.stock.yahoo.com/rss?s=2330"), ("個股2603", "https://tw.stock.yahoo.com/rss?s=2603"), ("中央社", "https://feeds.feedburner.com/rsscna/finance")):
    try:
        r = requests.get(u, timeout=15, headers={"User-Agent": "Mozilla/5.0 (compatible; tw-swing-lab)"}); t = sorted((parsedate_to_datetime(z) for z in re.findall(r"<pubDate>(.*?)</pubDate>", r.text)), reverse=True)
        print(n, r.status_code, len(t), [str(z.astimezone(dt.timezone(dt.timedelta(hours=8))))[5:16] for z in t[:3]])
    except Exception as e: print(n, type(e).__name__)
