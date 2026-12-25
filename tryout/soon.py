"""試抓財報日期和放空餘額：抓得到幾家、新不新、和別的公開來源合不合。公開資料，不碰資料庫。"""
import collections
import csv
import io
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests
import yfinance as yf

from twswing.data import us_universe as u

logging.getLogger("yfinance").setLevel(logging.CRITICAL)
UA = {"User-Agent": "daily-market-page/1.0"}
ids = [x["id"] for x in u.read_csv()] + list(u.ADRS)
KEYS = ("earningsTimestamp", "earningsTimestampStart", "earningsTimestampEnd", "isEarningsDateEstimate", "sharesShort", "shortPercentOfFloat",
        "shortRatio", "dateShortInterest", "sharesShortPriorMonth", "floatShares", "earningsCallTimestampStart")
day = lambda t: datetime.fromtimestamp(t, timezone.utc).date().isoformat() if t else None  # noqa: E731


def one(t):
    try:
        i = yf.Ticker(t).info or {}
        return t, {k: i.get(k) for k in KEYS}
    except Exception as e:  # noqa: BLE001
        return t, {"err": type(e).__name__}


t0 = time.time()
with ThreadPoolExecutor(4) as ex:
    out = dict(ex.map(one, ids))
print("INFO 花了", round(time.time() - t0), "秒，錯", collections.Counter(v.get("err") for v in out.values()))
now = "2026-12-26"
start = {t: day(v.get("earningsTimestampStart")) for t, v in out.items()}
end = {t: day(v.get("earningsTimestampEnd")) for t, v in out.items()}
print("INFO 有日期", sum(x is not None for x in start.values()), "未來的", sum((x or "") >= now for x in start.values()), "是區間", sum(start[t] != end[t] for t in ids),
      "估計", collections.Counter(out[t].get("isEarningsDateEstimate") for t in ids if (start[t] or "") >= now))
print("INFO 已經過去的", [(t, start[t]) for t in ids if start[t] and start[t] < now][:60])
print("INFO 未來分布", sorted(collections.Counter((x or "")[:7] for x in start.values()).items()))
print("SHORT 日期", collections.Counter(day(v.get("dateShortInterest")) for v in out.values()), "有占比", sum(v.get("shortPercentOfFloat") is not None for v in out.values()))
top = sorted(((v.get("shortPercentOfFloat") or 0, t) for t, v in out.items()), reverse=True)[:12]
print("SHORT 最高", top)

# 對照一：那斯達克公開的財報日曆（不讓抓就算了）
cal = {}
d = datetime(2026, 12, 28)
codes = collections.Counter()
while d < datetime(2027, 2, 13):
    if d.weekday() < 5:
        try:
            r = requests.get("https://api.nasdaq.com/api/calendar/earnings", params={"date": d.strftime("%Y-%m-%d")}, headers=UA, timeout=20)
            codes[r.status_code] += 1
            if r.ok:
                for x in (r.json().get("data") or {}).get("rows") or []:
                    cal.setdefault(x["symbol"].replace(".", "-").replace("/", "-"), (d.strftime("%Y-%m-%d"), x.get("time")))
            elif codes[r.status_code] >= 2:
                break
        except Exception as e:  # noqa: BLE001
            codes[type(e).__name__] += 1
            if codes[type(e).__name__] >= 2:
                break
        time.sleep(0.4)
    d += timedelta(days=1)
print("CAL 狀態", codes, "家數", len(cal))
both = [(t, start[t], cal[t][0], out[t].get("isEarningsDateEstimate")) for t in ids if t in cal and (start[t] or "") >= now]
gap = lambda a, b: abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).days)  # noqa: E731
for est in (True, False, None):
    g = [gap(a, b) for _, a, b, e in both if e is est]
    print("CAL 估計" if est else "CAL 已確認" if est is False else "CAL 沒說", len(g), "同一天", sum(x == 0 for x in g), "差一天", sum(x == 1 for x in g), "差兩到七天", sum(1 < x <= 7 for x in g), "更多", sum(x > 7 for x in g))
print("CAL 確認但不同天", [x for x in both if x[3] is False and x[1] != x[2]][:30])
print("CAL 已確認清單", [(t, start[t]) for t in ids if out[t].get("isEarningsDateEstimate") is False and (start[t] or "") >= now][:80])

# 對照二：FINRA 官方的放空餘額檔（每月兩次，全部股票一個檔）
fin = {}
for back in range(8, 60):
    dd = (datetime(2026, 12, 26) - timedelta(days=back)).strftime("%Y%m%d")
    r = requests.get(f"https://cdn.finra.org/equity/otcmarket/biweekly/shrt{dd}.csv", headers=UA, timeout=60)
    if r.ok and len(r.text) > 10000:
        rows = list(csv.DictReader(io.StringIO(r.text), delimiter="|"))
        print("FINRA", dd, len(rows), "欄位", list(rows[0]))
        fin = {x["symbolCode"].replace(".", "-").replace("/", "-"): x for x in rows}
        break
    time.sleep(0.2)
else:
    print("FINRA 抓不到", r.status_code)
if fin:
    c = [(t, out[t].get("sharesShort"), int(float(fin[t]["currentShortPositionQuantity"])), day(out[t].get("dateShortInterest"))) for t in ids if t in fin and out[t].get("sharesShort")]
    print("FINRA 對到", len(c), "差 1% 以內", sum(abs(a / b - 1) < .01 for _, a, b, _ in c if b), "差多的", [x for x in c if x[2] and abs(x[1] / x[2] - 1) > .01][:15], "沒對到", [t for t in ids if t not in fin])
for t in ("NVDA", "AAPL", "TSLA", "JPM", "NKE", "COST", "MU", "TSM"):
    print("EX", t, start[t], end[t], cal.get(t), {k: out[t].get(k) for k in ("isEarningsDateEstimate", "sharesShort", "shortPercentOfFloat", "shortRatio")}, day(out[t].get("dateShortInterest")))
