"""探路：GitHub 的機器能不能免費拿到證交所盤中快照（MIS）、除權息預告表、注意處置名單。今天休市，只看連不連得到、欄位和數量。不輸出價格。"""
import json, sys, time, urllib.request, sqlite3, re
UA = {"user-agent": "Mozilla/5.0 (tw-swing-lab research)", "accept": "application/json"}
def get(u, t=20):
    s = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=t) as r:
            b = r.read(); return r.status, b, round(time.time() - s, 2)
    except Exception as e:
        return f"{type(e).__name__} {e}"[:150], b"", round(time.time() - s, 2)
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
d = con.execute("select max(date) from prices").fetchone()[0]
rows = con.execute("select p.stock_id, s.market from prices p join stocks s on s.stock_id=p.stock_id where p.date=? and length(p.stock_id)=4 and p.stock_id glob '[1-9]*' order by p.turnover desc limit 600", (d,)).fetchall()
O = {"db_last": d, "n": len(rows)}
ch = [("tse" if m == "twse" else "otc") + f"_{s}.tw" for s, m in rows if m in ("twse", "tpex")]
for size in (50, 100, 200):
    st, b, t = get("https://mis.twse.com.tw/stock/api/getStockInfo.jsp?json=1&delay=0&ex_ch=" + "%7C".join(ch[:size]))
    r = {"status": st, "sec": t, "bytes": len(b)}
    try:
        j = json.loads(b); a = j.get("msgArray", []); r.update(rows=len(a), keys=sorted(a[0]) if a else [], sys={k: v for k, v in j.items() if k != "msgArray"},
            have={k: sum(1 for x in a if x.get(k) not in (None, "", "-")) for k in ("z", "o", "h", "l", "y", "u", "w", "v", "tlong", "t", "d", "a", "b", "pz", "ps", "oa", "ob")}, days=sorted({x.get("d") for x in a}), times=sorted({x.get("t") for x in a})[-3:])
    except Exception as e: r["err"] = str(e)[:200] + " | " + b[:150].decode("utf8", "replace")
    O[f"mis_{size}"] = r; time.sleep(4)
tot, ok, t0 = 0, 0, time.time()
for i in range(0, len(ch), 100):
    st, b, t = get("https://mis.twse.com.tw/stock/api/getStockInfo.jsp?json=1&delay=0&ex_ch=" + "%7C".join(ch[i:i+100]))
    try: n = len(json.loads(b)["msgArray"])
    except Exception: n = -1
    tot += max(n, 0); ok += n > 0; time.sleep(1.5)
O["mis_all"] = {"batches_ok": ok, "rows": tot, "asked": len(ch), "sec": round(time.time() - t0, 1)}
st, b, t = get("https://mis.twse.com.tw/stock/api/getStockInfo.jsp?json=1&delay=0&ex_ch=tse_t00.tw%7Cotc_o00.tw")
try: O["mis_index"] = [{k: bool(x.get(k) not in (None, "", "-")) for k in ("z", "o", "h", "l", "y")} | {"n": x.get("n")} for x in json.loads(b)["msgArray"]]
except Exception as e: O["mis_index"] = [str(st), str(e)[:100]]
for nm, u in {"twse_exright_forecast": "https://www.twse.com.tw/rwd/zh/exRight/TWT48U?response=json",
              "twse_exright_openapi": "https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL",
              "tpex_exright_forecast": "https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyPre?response=json",
              "tpex_exright_openapi": "https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost",
              "yahoo_1m": "https://query1.finance.yahoo.com/v8/finance/chart/2330.TW?interval=1m&range=1d",
              "robots_mis": "https://mis.twse.com.tw/robots.txt"}.items():
    st, b, t = get(u); r = {"status": st, "sec": t, "bytes": len(b)}
    try:
        j = json.loads(b)
        if isinstance(j, list): r.update(rows=len(j), keys=list(j[0]) if j else [])
        elif "tables" in j: r.update(fields=j["tables"][0].get("fields"), rows=len(j["tables"][0].get("data") or []))
        elif "fields" in j: r.update(fields=j["fields"], rows=len(j.get("data") or []), title=j.get("title"))
        else: r["keys"] = list(j)[:5]
    except Exception: r["head"] = b[:300].decode("utf8", "replace")
    O[nm] = r; time.sleep(3)
json.dump(O, open(sys.argv[3], "w"), ensure_ascii=False, indent=1); print(json.dumps(O, ensure_ascii=False)[:6000])
