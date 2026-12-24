"""第三輪：針對第一輪看到的疑點，一個一個重現；用攔截 /api 的回應做出正式站會有、測試庫沒有的畫面。只用虛構數字。"""
import json
import math
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk

w = Walk()


def J(p, path):
    return p.request.get(w.base + "/api" + path).json()


def mock(p, path, body):
    text = json.dumps(body, ensure_ascii=False)

    def handle(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    p.route("**/api" + path, handle)


def seed(p):
    if w.api(p, "GET", "/holdings"):
        return
    for sid, n, c, d in (("0050", 3500, 58.2, "2026-03-05"), ("00631L", 1200, 25.4, "2026-05-12"), ("2330", 60, 1480, "2026-06-01")):
        w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": c, "bought_on": d})


def paper_body(p, twin=True):
    d = J(p, "/paper")
    if not twin:
        for a in d["accounts"]:
            a["same_as"] = None
    return d


CLIP = """() => [...document.querySelectorAll('.status *')].filter(e => { const r = e.getBoundingClientRect(); return r.width && r.right > innerWidth + 1; }).map(e => e.tagName + ' ' + (e.innerText || e.getAttribute('aria-label') || '').slice(0, 20) + ' 右緣' + Math.round(e.getBoundingClientRect().right)).slice(0, 12)"""
VIS = """(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect(); return { text: e.innerText.trim(), left: Math.round(r.left), right: Math.round(r.right), width: innerWidth, visible: r.left >= 0 && r.right <= innerWidth }; }"""


def paper_setup(p, tag):
    w.go(p, "/paper", 0.4)
    p.get_by_role("button", name="改開始日期或本金").click()
    time.sleep(0.4)
    w.shot(p, f"paper-setup-{tag}", False)
    a = p.evaluate(CLIP)
    p.add_style_tag(content=".status { grid-template-columns: minmax(0, 1fr) !important; }")
    time.sleep(0.3)
    w.shot(p, f"paper-setup-{tag}-fix", False)
    return {"切掉": a, "加一行 CSS 後": p.evaluate(CLIP)}


with w.page("phone") as p:
    seed(p)


def paper_twin(p, twin):
    mock(p, "/paper", paper_body(p, twin))
    p.errs.clear()
    w.go(p, "/paper", 0.8)
    w.shot(p, f"paper-twin-{twin}", False)
    return {"twin": twin, "主畫面字數": len(w.text(p)), "文字": w.text(p)[:160], "錯誤": [e for e in p.errs if "TypeError" in e or "PAGEERROR" in e][:3]}


for tw in (True, False):
    with w.page("phone") as p:
        w.attempt(p, f"模擬帳戶 same_as={'有' if tw else '沒有'}", lambda: paper_twin(p, tw))
        # 從別的頁點過去
        if not tw:
            w.attempt(p, "從今天頁點模擬帳戶", lambda: (w.go(p, "/today"), p.locator(".metabs a", has_text="模擬帳戶").click(), time.sleep(1.2), w.shot(p, "paper-twin-False-nav", False), {"字": w.text(p)[:120], "錯": p.errs[-3:]})[-1])

# 正式站會有的畫面：ETF 成分、籌碼、正二狀態、資料過期、登記完
def lt_body(p):
    names = [("2330", "台積電", .58), ("2454", "聯發科", .05), ("2308", "台達電", .045), ("2317", "鴻海", .035), ("3711", "日月光投控", .02), ("2383", "台光電", .018), ("2345", "智邦", .015), ("2382", "廣達", .014), ("2881", "富邦金", .013), ("2412", "中華電", .012), ("2882", "國泰金", .011), ("3017", "奇鋐", .01)]
    h = [{"id": a, "name": b, "w": c} for a, b, c in names]
    return {"at": "2026-12-16", "date": "2026-12-16", "etfs": {"0050": {"leverage": 1, "holdings": h}, "00631L": {"leverage": 2, "holdings": h}}}


def chips(p):
    d = J(p, "/dashboard")
    dates = d["dates"][-60:]
    n = len(dates)
    f = lambda a, b, k=5: [round(a + b * math.sin(i / k), 2) for i in range(n)]
    row = lambda i: {"id": str(2300 + i), "name": ["台積電", "智邦", "日月光投控", "電子零組件測試"][i % 4], "ind": ["半導體業", "電腦及週邊設備業"][i % 2], "v": 12.3 - i, "ld5": 5210 - i * 300, "lb": 82100 - i * 2000, "md5": 3100 - i * 200, "mp5": 6.2 - i}
    rows = [row(i) for i in range(10)]
    d["chips"] = {"dates": dates, "credit_date": dates[-2], "credit_run": 40, "taiex": d["taiex"]["close"][-60:], "fut_f": f(-32000, 9000), "fut_f_amt": f(-1200, 300), "fut_t": f(21000, 3000), "fut_d": f(-900, 700),
                  "opt_f_call": f(12, 6), "opt_f_put": f(-8, 5), "pcr_oi": f(105, 15), "pcr_vol": f(92, 9), "margin_amt": f(3350, 80), "sbl_total": {"dates": dates, "v": f(210, 12)},
                  "sbl_up": rows, "sbl_down": rows, "margin_up": rows, "margin_down": rows}
    return d


for sz in ("phone", "desktop"):
    with w.page(sz) as p:
        mock(p, "/etf-lookthrough", lt_body(p))
        w.attempt(p, "ETF 透視", lambda: (w.go(p, "/exposure", 0.8), w.shot(p, "thru"), w.go(p, "/stock/00631L", 0.6), p.evaluate("() => document.querySelectorAll('main details').forEach(d => { d.open = true; })"), w.shot(p, "thru-stock"))[-1])
        mock(p, "/dashboard", chips(p))
        w.attempt(p, "籌碼", lambda: (w.go(p, "/?tab=ch", 0.8), w.shot(p, "chips"))[-1])
        t = J(p, "/today")
        w.rec("today 的 core", core=str(t.get("core"))[:300], keys=list(t)[:40])
        t2 = json.loads(json.dumps(t))
        (t2.get("core") or {}).update(target="00631L")
        (t2.get("detail") or {}).update(etf_target="00631L")
        mock(p, "/today", t2)
        w.attempt(p, "正二狀態的投入試算", lambda: (w.go(p, "/today", 0.6), p.get_by_label("今天要投入多少錢").fill("100000"), time.sleep(0.5), p.locator(".how summary").first.click(), p.locator(".bt summary").click(), time.sleep(0.4), w.shot(p, "invest-631"))[-1])
        t3 = json.loads(json.dumps(t))
        t3.update(stale=True, expected="2026-12-18")
        p.unroute_all()
        mock(p, "/today", t3)
        w.api(p, "PUT", "/settings", {**w.api(p, "GET", "/settings"), "holdings_done": True})
        w.attempt(p, "資料過期＋登記完", lambda: (w.go(p, "/today", 0.6), w.shot(p, "today-stale", False), p.locator(".stalebox summary").click(), time.sleep(0.3), w.shot(p, "today-stale-open", False))[-1])
        p.unroute_all()
        w.api(p, "PUT", "/settings", {**w.api(p, "GET", "/settings"), "holdings_done": False})
        w.attempt(p, "登記前的今天頁", lambda: (w.go(p, "/today", 0.6), w.shot(p, "today-done", False))[-1])
