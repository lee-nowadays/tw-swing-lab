"""數字核對：登記虛構持股，把各頁文字和 API 原始數字一起記下來，本機再重算比對。只寫 runner 的暫存 sqlite。"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk

DB = "/tmp/web.sqlite"
w = Walk()

# 美股資料是真的今天抓的，會比假時間還晚：拿掉 12/16 以後的，看起來才像當天
import sqlite3
c = sqlite3.connect(DB)
for t in ("us_daily", "us_prices"):
    c.execute(f"DELETE FROM {t} WHERE date > '2026-12-16'")
c.commit(); c.close()


def raw(name, x):
    (w.out / "raw").mkdir(exist_ok=True)
    (w.out / "raw" / f"{name}.json").write_text(json.dumps(x, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def tail(x, n=6):
    """長陣列只留最後幾個"""
    if isinstance(x, dict):
        return {k: tail(v, n) for k, v in x.items()}
    if isinstance(x, list) and len(x) > 40:
        return [f"…共 {len(x)}"] + [tail(v, n) for v in x[-n:]]
    if isinstance(x, list):
        return [tail(v, n) for v in x]
    return x


SORT_JS = """async () => {
  const out = [];
  for (const [ti, box] of [...document.querySelectorAll('.st')].entries()) {
    const title = (box.closest('.card')?.querySelector('h3')?.innerText || '');
    const heads = () => [...box.querySelectorAll('thead th')];
    const col = (i) => [...box.querySelectorAll('tbody tr')].map(r => r.children[i]?.innerText.replace(/\\n/g, ' '));
    const rec = { title, init: heads().map(h => h.innerText.trim()), first: [...box.querySelectorAll('tbody tr')].slice(0, 3).map(r => [...r.children].map(c => c.innerText.replace(/\\n/g, ' '))), cols: [] };
    for (let i = 0; i < heads().length; i++) {
      if (!heads()[i].classList.contains('sortable')) continue;
      heads()[i].click(); await new Promise(r => setTimeout(r, 60));
      const a = col(i), ha = heads()[i].innerText.trim();
      heads()[i].click(); await new Promise(r => setTimeout(r, 60));
      const b = col(i), hb = heads()[i].innerText.trim();
      rec.cols.push({ h: ha, h2: hb, n: a.length, first: a.slice(0, 4), last: a.slice(-2), again: b.slice(0, 4), all1: a, all2: b });
    }
    out.push(rec);
  }
  return out;
}"""


def num(s):
    m = re.match(r"[+−-]?[\d,]*\.?\d+", (s or "").replace("−", "-").strip())
    return float(m.group().replace(",", "")) if m else None


def sorts(p, name):
    res = p.evaluate(SORT_JS)
    for t in res:
        for k in t["cols"]:
            for key, sgn in (("all1", -1), ("all2", 1)):
                v = [num(x) for x in k[key]]
                vv = [x for x in v if x is not None]
                k["ok_" + key] = all((b - a) * sgn >= 0 for a, b in zip(vv, vv[1:]))
                k["blank_top_" + key] = next((i for i, x in enumerate(v) if x is not None), len(v))
            if not k["ok_all1"] or not k["ok_all2"]:
                k["sample"] = [k["all1"][:12], k["all2"][:12]]
            del k["all1"], k["all2"]
    raw("sort-" + name, res)
    return [{"表": t["title"], "不順": [(k["h"], k.get("sample")) for k in t["cols"] if not (k["ok_all1"] and k["ok_all2"])],
             "空白在上": [(k["h"], k["blank_top_all1"], k["h2"], k["blank_top_all2"]) for k in t["cols"] if k["blank_top_all1"] or k["blank_top_all2"]]} for t in res]


# ---------- 模擬帳戶：重開一輪，從 10/1 補算到 12/16，才有像樣的數字 ----------
with w.page("desktop") as p:
    raw("paper-before", tail(w.api(p, "GET", "/paper")))
    w.rec("設定模擬帳戶", r=w.api(p, "PUT", "/paper", {"capital": 1_000_000, "start_on": "2026-10-01"}))
t0 = time.time()
r = subprocess.run([sys.executable, "-c", "from twswing.web import daily, db\ne=db.get_engine()\nerr=[]\ndaily.compute_and_store(e,'2026-12-16',errors=err)\nprint(err)"],
                   env={**os.environ, "DATABASE_URL": f"sqlite:///{DB}"}, capture_output=True, text=True, timeout=400)
w.rec("補算", sec=round(time.time() - t0), out=r.stdout[-1500:], err=r.stderr[-800:])

with w.page("desktop") as p:
    def close(sid):
        x = next((s for s in w.api(p, "GET", f"/stocks?q={sid}") if s["stock_id"] == sid), {})
        return x.get("close")

    def seed():
        px = {s: close(s) for s in ("0050", "00631L", "2330", "00878", "0056", "2317", "2412", "QQQ", "AAPL")}
        w.rec("收盤價", px=px, etf=[x for q in ("005", "006", "008", "009") for x in w.api(p, "GET", f"/stocks?q={q}") if x.get("close")])
        add = lambda sid, n, cost, day="2026-11-05": w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": cost, "bought_on": day, "stop": None, "note": ""})["id"]
        add("0050", 3456, round(px["0050"] * 1.0523, 2))
        a = add("00631L", 17380, round(px["00631L"] * 0.87, 2))
        add("2330", 57, round(px["2330"] * 0.71, 2))
        b = add("2454", 2500, 1001, "2026-09-10")
        w.api(p, "POST", f"/holdings/{b}/entries", {"kind": "buy", "date": "2026-10-20", "shares": 500, "price": 1102.5})
        w.api(p, "POST", f"/holdings/{b}/entries", {"kind": "cash_dividend", "date": "2026-11-20", "amount": 1234})
        w.api(p, "POST", f"/holdings/{b}/entries", {"kind": "stock_dividend", "date": "2026-11-21", "shares": 33})
        add("2317", 1000, None)
        add("2412", 1000, px["2412"])
        q = add("QQQ", 14, round(px["QQQ"] * 0.93, 2))
        add("AAPL", 3, 200)
        w.api(p, "POST", f"/holdings/{a}/sell", {"shares": 100, "price": round(px["00631L"] * 1.01, 2), "sold_on": "2026-12-15"})
        w.api(p, "POST", f"/holdings/{q}/sell", {"shares": 2, "price": round(px["QQQ"] * 1.01, 2), "sold_on": "2026-12-15"})
        s = w.api(p, "GET", "/settings")
        w.api(p, "PUT", "/settings", {**{k: v for k, v in s.items() if k != "_stored"}, "capital": 1_000_000, "holdings_done": True})
        return px
    w.attempt(p, "登記", seed)
    for n in ("today", "holdings", "trades", "freshness", "settings", "forward"):
        raw(n, w.api(p, "GET", "/" + n))
    raw("entries", [w.api(p, "GET", f"/holdings/{h['id']}/entries") for h in w.api(p, "GET", "/holdings")])
    raw("paper", tail(w.api(p, "GET", "/paper"), 12))
    pf = w.api(p, "GET", "/portfolios"); raw("portfolios", pf)
    us = w.api(p, "GET", "/us"); us["history"] = us["history"][-3:]; raw("us", us)
    raw("dashboard", tail(w.api(p, "GET", "/dashboard"), 7))
    lt = w.api(p, "GET", "/etf-lookthrough")
    raw("lookthrough", {**lt, "etfs": {k: {**v, "sum": sum(h["w"] for h in v["holdings"]), "n": len(v["holdings"]), "holdings": v["holdings"][:12]} for k, v in lt["etfs"].items()}})
    s = w.api(p, "GET", "/screener")
    rows = [dict(zip(s["cols"], v)) for v in s["data"]]
    raw("screener", {**{k: v for k, v in s.items() if k != "data"}, "n": len(rows), "etf": sum(r["etf"] for r in rows),
                     "sample": [r for r in rows if r["id"] in ("0050", "00631L", "2330", "2454", "2317", "2412")]})
    for sid in ("0050", "00631L", "2330"):
        d = w.api(p, "GET", f"/stock/{sid}")
        raw("stock-" + sid, {**tail({k: v for k, v in d.items() if k != "peers"}, 7), "peers_n": len(d["peers"])})

    for n in ("today", "holdings", "exposure", "paper", "details", "", "screen"):
        def see(n=n):
            w.go(p, "/" + n)
            p.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
            for t in ("看更多數字和說明",):
                b = p.get_by_role("button", name=t)
                if b.count():
                    b.first.click()
            time.sleep(0.5)
            w.shot(p, "a-" + (n or "market"))
            raw("text-" + (n or "market"), w.text(p, "body").split("\n"))
        w.attempt(p, f"看 /{n}", see)

    def rows_open():
        w.go(p, "/holdings")
        for i in range(p.locator(".list .head1").count()):
            p.locator(".list .head1").nth(i).click(); time.sleep(0.4)
            w.rec("展開", i=i, text=p.locator(".hl").first.inner_text())
            if i == 3:
                w.shot(p, "b-ledger")
    w.attempt(p, "明細", rows_open)

    def invest():
        out = {}
        w.go(p, "/today")
        for amt in (10000, 50000, 100000, 1234567):
            p.get_by_label("今天要投入多少錢").fill(str(amt)); time.sleep(0.4)
            p.evaluate("document.querySelectorAll('.invest details').forEach(d => d.open = true)")
            out[amt] = p.locator(".invest").inner_text()
        w.shot(p, "c-invest")
        return out
    w.attempt(p, "投入金額", invest)

    w.go(p, "/exposure")
    w.attempt(p, "部位分析表格", lambda: sorts(p, "exposure"))
    for sid in ("0050", "00631L", "2330", "2412"):
        def st(sid=sid):
            w.go(p, "/stock/" + sid)
            p.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)"); time.sleep(0.5)
            w.shot(p, "d-stock-" + sid)
            raw("text-stock-" + sid, w.text(p, "main").split("\n")[:160])
        w.attempt(p, "個股 " + sid, st)
    for sid in ("0050", "00631L"):
        w.attempt(p, "回測頁看圖 " + sid, lambda sid=sid: (w.go(p, "/details?stock=" + sid, 1.5), w.shot(p, "e-chart-" + sid, False))[-1])

    w.go(p, "/")
    tabs = ["總覽", "市場寬度", "類股", "三大法人", "籌碼", "異常個股", "月營收", "美股", "這頁的資料", "說明"]
    if p.get_by_role("button", name="看更多數字和說明").count():
        p.get_by_role("button", name="看更多數字和說明").click()
    for t in tabs:
        def tab(t=t):
            loc = p.locator(".ntabs .n-tabs-tab", has_text=t)
            if not loc.count():
                return "沒有這個分頁"
            loc.first.click(); time.sleep(0.6)
            w.shot(p, "f-" + t)
            raw("text-market-" + t, w.text(p, "main").split("\n"))
            return sorts(p, "market-" + t)
        w.attempt(p, "市場 " + t, tab)

    for k in ("all", "strong", "high", "revhigh", "trust", "foreign", "sbl", "cover", "squeeze", "mout", "spike", "weak"):
        def scr(k=k):
            w.go(p, "/screen?p=" + k, 0.4)
            out = {"head": p.locator(".st thead").first.inner_text() if p.locator(".st").count() else None, "count": p.locator(".count").inner_text(),
                   "warn": p.locator(".warn").all_inner_texts()}
            if k in ("all", "weak", "trust", "squeeze", "revhigh"):
                w.shot(p, "g-" + k, False)
            if p.locator(".st").count():
                out["sort"] = sorts(p, "screen-" + k)
            return out
        w.attempt(p, "選股 " + k, scr)

with w.page("phone") as p:
    for n in ("today", "holdings", "exposure", "paper", "", "stock/00631L", "screen"):
        w.attempt(p, "手機 " + n, lambda n=n: (w.go(p, "/" + n), w.shot(p, "a-" + (n.replace("/", "_") or "market")))[-1])

# 規則轉積極時：一半一半不再和一直拿 0050 一樣（只改 API 回來的 same_as，不動資料庫）
with w.page("desktop") as p:
    def twin():
        def h(route):
            r = route.fetch(); d = r.json()
            for a in d["accounts"]:
                a["same_as"] = None
            route.fulfill(response=r, json=d)
        p.route("**/api/paper", h)
        w.go(p, "/paper", 1.5)
        w.shot(p, "h-paper-nosame")
        return w.text(p, "body")[:800]
    w.attempt(p, "模擬帳戶：same_as 都沒有", twin)
