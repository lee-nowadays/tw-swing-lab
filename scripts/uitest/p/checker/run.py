"""數字核對第二輪：從資料庫的原始價格重算、兩頁對不上的地方、規則轉積極時的畫面。只寫 runner 的暫存 sqlite。"""
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pandas as pd
from lib import Walk

DB = "/tmp/web.sqlite"
w = Walk()
q = lambda s, *a: pd.read_sql_query(s, sqlite3.connect(DB), params=a)
kv = lambda k: json.loads(q("SELECT * FROM kv WHERE key=?", k).iloc[0]["value"])


def raw(name, x):
    (w.out / "raw").mkdir(exist_ok=True)
    (w.out / "raw" / f"{name}.json").write_text(json.dumps(x, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def safe(name, fn):
    try:
        w.rec(name, r=fn())
    except Exception as e:  # noqa: BLE001
        w.rec(name, error=repr(e)[:600])


# ---------- 從原始價格重算 ----------
D = "2026-12-16"
px = q("SELECT stock_id,date,close,volume,turnover FROM prices WHERE date>='2025-10-01'")
C = px.pivot(index="date", columns="stock_id", values="close").sort_index()
T = px.pivot(index="date", columns="stock_id", values="turnover").sort_index()
acts = q("SELECT DISTINCT stock_id FROM corporate_actions WHERE date>='2025-10-01'")["stock_id"].tolist()


def turnover():
    t = T.loc[D]
    etf = t[[c for c in t.index if c.startswith("00")]].sum()
    tx = t.get("TAIEX")
    inst = q("SELECT i.stock_id,i.foreign_net,p.close FROM institutional i JOIN prices p ON p.stock_id=i.stock_id AND p.date=i.date WHERE i.date=?", D)
    f = (inst.foreign_net * inst.close).sum()
    rest = t.sum() - tx - etf
    return {"TAIEX那列(億)": tx / 1e8, "ETF(億)": etf / 1e8, "個股(億)": rest / 1e8, "全部加起來(億)": t.sum() / 1e8, "外資(億)": f / 1e8,
            "占比_含TAIEX列": f / t.sum() * 100, "占比_不含TAIEX列": f / (t.sum() - tx) * 100, "占比_只算個股": f / rest * 100}


def screener():
    s = kv("screener")
    R = pd.DataFrame(s["data"], columns=s["cols"]).set_index("id")
    ids = [i for i in R.index if i in C.columns and i not in acts]
    c = C[ids].ffill()
    out = {"檔數": len(R), "沒有除權息可直接核對": len(ids)}
    chk = {"c": c.iloc[-1], "r1": (c.iloc[-1] / c.iloc[-2] - 1) * 100, "r5": (c.iloc[-1] / c.iloc[-6] - 1) * 100, "r20": (c.iloc[-1] / c.iloc[-21] - 1) * 100,
           "r60": (c.iloc[-1] / c.iloc[-61] - 1) * 100, "to": T[ids].iloc[-20:].mean() / 1e8, "vr": T[ids].iloc[-1] / T[ids].iloc[-21:-1].mean(),
           "d50": (C[ids].iloc[-1] / C[ids].iloc[-50:].mean() - 1) * 100}
    for k, v in chk.items():
        a = pd.to_numeric(R.loc[ids, k], errors="coerce")
        d = (a - v).abs()
        bad = d[d > (0.11 if k in ("r5", "r20", "r60", "vr", "d50") else 0.011)]
        out[k] = {"對不上": int(len(bad)), "例": {i: [float(a[i]), round(float(v[i]), 3)] for i in bad.index[:4]}}
    liq = R[(R.to >= 0.5) & (R.etf == False)]  # noqa: E712
    n = C.notna().iloc[-200:].sum()
    nul = [i for i in liq.index if pd.isna(liq.loc[i, "d200"])]
    out["日均5000萬以上"] = len(liq)
    out["d200 空白"] = len(nul)
    out["d200 空白但最近 200 天只缺幾天"] = {i: int(200 - n[i]) for i in nul if n[i] >= 180}
    out["d50 空白"] = {i: int(50 - C[i].iloc[-50:].notna().sum()) for i in liq.index if pd.isna(liq.loc[i, "d50"])}
    out["RS90以上、站上50日線、200日線空白（強勢股漏掉的）"] = [i for i in liq.index if pd.isna(liq.loc[i, "d200"]) and (liq.loc[i, "rs"] or 0) >= 90 and (liq.loc[i, "d50"] or 0) > 0]
    out["00631L 最近200天"] = {"有價天數": int(n.get("00631L", 0)), "缺": [d for d in C.index[-200:] if pd.isna(C.at[d, "00631L"])]}
    return out


safe("外資占成交值", turnover)
safe("選股表重算", screener)
safe("停在比較早那天的股票", lambda: q("SELECT stock_id, MAX(date) d FROM prices GROUP BY stock_id HAVING d<'2026-12-16' AND d>='2026-11-01' LIMIT 8").to_dict("records"))

# 假的已發行股數（只為了看透視那張卡的算法）
top = T.loc[D].drop("TAIEX").sort_values(ascending=False)
shares = {i: float(3_000_000_000 - 40_000_000 * k) for k, i in enumerate([i for i in top.index if len(i) == 4][:60])}
c = sqlite3.connect(DB)
cols = [r[1] for r in c.execute("PRAGMA table_info(kv)")]
w.rec("kv 欄位", cols=cols)
code = f"""
import json,sys
from twswing.web import db
e=db.get_engine()
db.set_kv(e,'shares_issued',{{'at':'2026-12-16T12:00:00+00:00','shares':json.loads(sys.argv[1])}})
"""
r = subprocess.run([sys.executable, "-c", code, json.dumps(shares)], env={**os.environ, "DATABASE_URL": f"sqlite:///{DB}"}, capture_output=True, text=True)
w.rec("假股數", err=r.stderr[-300:])

with w.page("desktop") as p:
    add = lambda sid, n, cost: w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": cost, "bought_on": "2026-11-05", "stop": None, "note": ""})["id"]
    a, b, d = add("0050", 3456, 91.02), add("00631L", 17280, 19.14), add("2330", 57, 1434.2)
    add("QQQ", 12, 594.21)
    s = w.api(p, "GET", "/settings")
    w.api(p, "PUT", "/settings", {**{k: v for k, v in s.items() if k != "_stored"}, "capital": 1_000_000, "holdings_done": True})

    def see(path, name, size=None):
        w.go(p, path)
        p.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)"); time.sleep(0.4)
        w.shot(p, name)
        return w.text(p, "main")
    w.attempt(p, "今天頁", lambda: see("/today", "r2-today")[:900])
    w.attempt(p, "持倉頁", lambda: see("/holdings", "r2-holdings"))
    w.attempt(p, "部位分析（有透視）", lambda: see("/exposure", "r2-exposure")[:2500])
    lt = w.api(p, "GET", "/etf-lookthrough")
    raw("lookthrough", {k: {**v, "n": len(v["holdings"]), "sum": sum(h["w"] for h in v["holdings"]), "holdings": v["holdings"][:10]} for k, v in lt["etfs"].items()})

    def us():
        w.go(p, "/")
        p.locator(".ntabs .n-tabs-tab", has_text="美股").first.click(); time.sleep(0.6)
        w.shot(p, "r2-us")
        t = w.api(p, "GET", "/today")["us"]
        return {"今天頁": t["rule"]["line"], "date": t["date"], "detail": t["detail"], "市場頁": w.text(p, "main")[-900:]}
    w.attempt(p, "QQQ 距 200 日線兩頁", us)

    def flows():
        p.locator(".ntabs .n-tabs-tab", has_text="三大法人").first.click(); time.sleep(0.5)
        w.shot(p, "r2-flows", False)
        return p.locator(".tiles").first.inner_text()
    w.attempt(p, "三大法人", flows)

    # 照收盤價賣光 00631L：畫面上的賺賠和記下來的賺賠
    def sell():
        w.go(p, "/holdings")
        row = " ".join(p.locator(".list .head1").nth(1).inner_text().split())
        p.locator(".list .head1").nth(1).click(); time.sleep(0.4)
        hl = p.locator(".hl")
        hl.get_by_text("賣出", exact=True).first.click()
        hl.get_by_role("button", name="全部").click()
        hl.get_by_role("button", name="收盤價").click()
        w.shot(p, "r2-sell-form", False)
        hl.get_by_role("button", name="記下賣出").click(); time.sleep(1.2)
        w.shot(p, "r2-sold", False)
        return {"賣之前": row, "賣之後": p.locator(".msg").inner_text(), "trade": w.api(p, "GET", "/trades")[0]}
    w.attempt(p, "照收盤價全賣", sell)

    def weak():
        w.go(p, "/screen?p=weak")
        w.shot(p, "r2-weak", False)
        t = p.locator(".st tbody tr")
        return [" ".join(t.nth(i).inner_text().split()) for i in (0, 1, 2)]
    w.attempt(p, "跌深的排序", weak)

    def nulls():
        w.go(p, "/screen")
        h = p.locator(".st th", has_text="距 200 日線")
        h.click(); h.click(); time.sleep(0.4)
        w.shot(p, "r2-null-first", False)
        t = p.locator(".st tbody tr")
        return [" ".join(t.nth(i).inner_text().split()) for i in range(4)]
    w.attempt(p, "由小到大時空白在最上面", nulls)

    def watch():
        w.go(p, "/screen?p=strong")
        a = p.locator(".count").inner_text()
        for t in ("自選", "強勢股"):
            p.locator(".ntabs .n-tabs-tab", has_text=t).first.click(); time.sleep(0.5)
        return {"一開始": a, "看過自選再回來": p.locator(".count").inner_text()}
    w.attempt(p, "看過自選之後", watch)

    # 積極狀態時的投入金額（只改 API 回來的 target）
    def invest():
        def h(route):
            r = route.fetch(); j = r.json(); j["core"]["target"] = "00631L"; route.fulfill(response=r, json=j)
        p.route("**/api/today", h)
        w.go(p, "/today")
        out = {}
        for amt in (50000, 300000):
            p.get_by_label("今天要投入多少錢").fill(str(amt)); time.sleep(0.4)
            p.evaluate("document.querySelectorAll('.invest details').forEach(d => d.open = true)")
            out[amt] = p.locator(".invest .cards").inner_text()
        w.shot(p, "r2-invest-on")
        p.unroute("**/api/today")
        return out
    w.attempt(p, "積極時的投入金額", invest)

# ---------- 真的跑一次「規則積極」的模擬帳戶：從 8/3 開始、只算到 9/30 ----------
with w.page("desktop") as p:
    w.rec("重開", r=w.api(p, "PUT", "/paper", {"capital": 1_000_000, "start_on": "2026-08-03"}))
r = subprocess.run([sys.executable, "-c", "from twswing.web import daily, db\ne=db.get_engine()\nerr=[]\ndaily.compute_and_store(e,'2026-09-30',errors=err)\nprint(err)"],
                   env={**os.environ, "DATABASE_URL": f"sqlite:///{DB}"}, capture_output=True, text=True, timeout=400)
w.rec("算到 9/30", out=r.stdout[-900:], err=r.stderr[-500:])
for size in ("desktop", "phone"):
    with w.page(size) as p:
        def paper():
            d = w.api(p, "GET", "/paper")
            w.go(p, "/paper", 1.5)
            w.shot(p, "r2-paper-on", False)
            return {"accounts": [(a["id"], a["started_on"], a["updated_on"], a["return"], a["same_as"]) for a in d["accounts"]],
                    "half": [(x["stock_id"], x["weight"]) for x in d["detail"]["half"]["positions"]], "ledger": d["accounts"][1]["ledger"]["text"], "body": w.text(p, "body")[:300]}
        w.attempt(p, "規則積極時的模擬帳戶頁", paper)
