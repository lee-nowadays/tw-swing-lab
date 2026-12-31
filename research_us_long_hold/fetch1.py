"""第一步：成分股歷史、維基百科名稱和 CIK、SEC frames 公司名稱、French 資料庫、ETF 日K。只看資料夠不夠，不算績效。"""
import io, json, os, re, sys, time, zipfile
import pandas as pd, requests
D, OUT = sys.argv[1], sys.argv[2]; os.makedirs(D, exist_ok=True); od = os.path.dirname(OUT)
S = requests.Session(); S.headers["User-Agent"] = "long-hold-research/1.0"
def get(u, n=3):
    for i in range(n):
        try:
            r = S.get(u, timeout=120)
            if r.status_code == 200: return r
            print(r.status_code, u)
            if r.status_code in (403, 404): return None
        except Exception as e: print(type(e).__name__, u)
        time.sleep(5 * (i + 1))
info = {}
# 成分股
ls = get("https://api.github.com/repos/fja05680/sp500/contents/").json(); best = None
for f in ls:
    print(f["name"], f["size"])
    if f["name"].endswith(".csv") and "Historical Components" in f["name"]:
        x = pd.read_csv(io.StringIO(get(f["download_url"]).text)); x["date"] = pd.to_datetime(x["date"]).dt.strftime("%Y-%m-%d")
        if best is None or x["date"].max() > best["date"].max(): best = x
best.to_csv(f"{D}/members.csv", index=False)
h = best[best.date >= "2009-12-01"]
rows = {}
for d, s in zip(h.date, h.tickers):
    for t in s.split(","):
        t = t.strip(); a = rows.setdefault(t, [d, d]); a[1] = d
mem = pd.DataFrame([(t, a[0], a[1]) for t, a in sorted(rows.items())], columns=["ticker", "first", "last"]); info["members_since_2010"] = len(mem); info["members_last"] = best.date.max()
mem.to_csv(f"{od}/members_2010.csv", index=False)
# 維基百科
T = pd.read_html(io.StringIO(get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies").text)); print([list(map(str, t.columns))[:8] for t in T[:4]])
for t in T:
    c = [" ".join(dict.fromkeys(map(str, x))) if isinstance(x, tuple) else str(x) for x in t.columns]; t.columns = c
    if "CIK" in c: t[["Symbol", "Security", "GICS Sector", "CIK"]].to_csv(f"{od}/wiki_now.csv", index=False)
    elif any("Reason" in x for x in c): t.to_csv(f"{od}/wiki_changes.csv", index=False); info["wiki_changes"] = len(t)
# SEC frames：公司名稱＋CIK（總資產，各年底）
names = {}
for y in range(2009, 2026):
    for q in ("Q2I", "Q4I"):
        r = get(f"https://data.sec.gov/api/xbrl/frames/us-gaap/Assets/USD/CY{y}{q}.json"); time.sleep(.4)
        if r is None: continue
        for e in r.json()["data"]:
            if e["val"] >= 3e8:
                a = names.setdefault(e["cik"], [e["entityName"], y, y, 0]); a[2] = y; a[3] = max(a[3], e["val"])
pd.DataFrame([(k, *v) for k, v in names.items()], columns=["cik", "name", "y0", "y1", "max_assets"]).to_csv(f"{od}/sec_names.csv.gz", index=False); info["sec_names"] = len(names)
# French
B = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
os.makedirs(f"{D}/french", exist_ok=True); info["french"] = {}
pg = get("https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html").text; av = re.findall(r'ftp/([^"]+_CSV\.zip)', pg)
for n in ["F-F_Research_Data_Factors_CSV.zip", "6_Portfolios_ME_OP_2x3_CSV.zip", "25_Portfolios_ME_OP_5x5_CSV.zip", "6_Portfolios_2x3_CSV.zip", "25_Portfolios_5x5_CSV.zip", "32_Portfolios_ME_BEME_OP_2x4x4_CSV.zip", "6_Portfolios_ME_INV_2x3_CSV.zip"]:
    r = get(B + n) if n in av else None
    if r is None: info["french"][n] = None; continue
    z = zipfile.ZipFile(io.BytesIO(r.content)); t = z.read(z.namelist()[0]).decode("latin1"); open(f"{D}/french/{n[:-8]}.csv", "w").write(t)
    info["french"][n] = [len(t), re.search(r"using the (\d+) CRSP", t).group(1) if re.search(r"using the (\d+) CRSP", t) else None]
json.dump(info, open(OUT, "w"), ensure_ascii=False, indent=1); print(info)
