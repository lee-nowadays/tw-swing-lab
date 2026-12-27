"""探一下免費資料拿不拿得到（只印欄位、筆數、期間，不印行情）。FinMind 用免費額度，總共不到 15 次。"""
import os, sys, sqlite3, time
import pandas as pd, requests
class T:
    def __init__(s, f): s.f = open(f, "w"); s.o = sys.stdout
    def write(s, x): s.f.write(x); s.o.write(x)
    def flush(s): s.f.flush(); s.o.flush()
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True); sys.stdout = T(sys.argv[3])
API = "https://api.finmindtrade.com/api/v4/data"; TK = os.environ["FINMIND_TOKEN"]
def fm(**k):
    r = requests.get(API, params=k, headers={"Authorization": f"Bearer {TK}"}, timeout=120)
    try: j = r.json()
    except Exception: return r.status_code, r.text[:200], pd.DataFrame()
    return r.status_code, j.get("msg"), pd.DataFrame(j.get("data", []))
s, m, d = fm(dataset="TaiwanFutOptDailyInfo"); print("info", s, m, len(d), list(d.columns))
if len(d):
    print(d.groupby(d.columns[1]).size().to_dict() if len(d.columns) > 1 else "")
    x = d[d.astype(str).apply(lambda r: r.str.contains("台積|聯電|鴻海").any(), axis=1)]; print(x.head(12).to_string())
for c in ("CDF", "QFF", "DHF", "TX", "TMF"):
    s, m, d = fm(dataset="TaiwanFuturesDaily", data_id=c, start_date="2015-01-01", end_date="2026-12-24")
    print(c, s, m, len(d), list(d.columns))
    if len(d):
        print("  ", d.date.min(), d.date.max(), d.trading_session.value_counts().to_dict() if "trading_session" in d else "", d.contract_date.nunique())
        z = d[(d.date == d.date.max())]; print("   每天幾列", len(z), "盤別/月份", z.groupby("trading_session").size().to_dict())
s, m, d = fm(dataset="TaiwanStockMarginPurchaseShortSale", data_id="2330", start_date="2015-01-01", end_date="2026-12-24"); print("margin", s, m, len(d), list(d.columns), d.date.min() if len(d) else "")
s, m, d = fm(dataset="TaiwanStockShareholding", data_id="2330", start_date="2015-01-01", end_date="2026-12-24"); print("share", s, m, len(d), list(d.columns))
s, m, d = fm(dataset="TaiwanStockDispositionSecuritiesPeriod", start_date="2024-01-01", end_date="2024-02-01"); print("disp", s, m, len(d))
import yfinance as yf
print("yf", yf.__version__)
con = sqlite3.connect(sys.argv[1])
for t, sid in (("2330.TW", "2330"), ("3105.TWO", "3105"), ("2603.TW", "2603")):
    for iv, per in (("60m", "730d"), ("5m", "60d"), ("1m", "7d")):
        q = yf.download(t, interval=iv, period=per, progress=False, auto_adjust=False, actions=False)
        if isinstance(q.columns, pd.MultiIndex): q.columns = q.columns.get_level_values(0)
        if not len(q): print(t, iv, "空"); continue
        i = q.index.tz_convert("Asia/Taipei"); q["d"] = i.strftime("%Y-%m-%d"); q["h"] = i.strftime("%H:%M")
        n = q.groupby("d").size(); print(t, iv, len(q), q.d.min(), q.d.max(), "每天根數", n.value_counts().head(4).to_dict(), "時間", sorted(q.h.unique())[:3], sorted(q.h.unique())[-4:])
        a = q.groupby("d").agg(o=("Open", "first"), h=("High", "max"), l=("Low", "min"), c=("Close", "last"), v=("Volume", "sum"))
        b = pd.read_sql("SELECT date, open, high, low, close, volume FROM prices WHERE stock_id=?", con, params=(sid,)).set_index("date")
        j = a.join(b, how="inner")
        for x, y in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close")):
            e = (j[x] / j[y] - 1).abs(); print("   ", y, "一致%", round(100 * (e < 1e-4).mean(), 1), "差均%", round(100 * e.mean(), 3), end=";")
        print("  量比中位", round((j.v / j.volume).median(), 3), "天數", len(j))
print(pd.read_sql("SELECT MIN(date) a, MAX(date) b, COUNT(*) n FROM prices", con).to_dict("records"), pd.read_sql("SELECT stock_id, MIN(date) a, MAX(date) b FROM us_prices GROUP BY stock_id", con).to_dict("records"))
print(pd.read_sql("SELECT market, COUNT(*) n, COUNT(industry) i FROM stocks GROUP BY market", con).to_dict("records"))
