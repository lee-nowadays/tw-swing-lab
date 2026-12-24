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
    p.route(lambda u, path=path: u.split("?")[0].endswith("/api" + path), lambda r, body=body: r.fulfill(status=200, content_type="application/json", body=json.dumps(body, ensure_ascii=False)))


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


for sz in ("phone", "small", "tablet", (430, 932)):
    with w.page(sz) as p:
        seed(p)
        w.attempt(p, "模擬帳戶按改開始日期", lambda: paper_setup(p, "a"))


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

with w.page("phone") as p:
    def tabs():
        out = []
        for path, sel in (("/?tab=us", ".ntabs .n-tabs-tab--active"), ("/?tab=mv", ".ntabs .n-tabs-tab--active"), ("/screen?p=spike", ".ntabs .n-tabs-tab--active"), ("/screen?p=trust", ".ntabs .n-tabs-tab--active"), ("/details", ".metabs a.on"), ("/exposure", ".metabs a.on")):
            w.go(p, path, 0.6)
            out.append({path: p.evaluate(VIS, sel)})
        w.shot(p, "tabs-details", False)
        w.go(p, "/", 0.5)
        p.locator(".ntabs .n-tabs-tab", has_text="籌碼").click()
        time.sleep(0.8)
        out.append({"點籌碼後": p.evaluate(VIS, ".ntabs .n-tabs-tab--active"), "下一個分頁": p.evaluate("() => { const t = [...document.querySelectorAll('.ntabs .n-tabs-tab')]; return t.map(x => x.innerText + ' ' + Math.round(x.getBoundingClientRect().left) + '-' + Math.round(x.getBoundingClientRect().right)); }")})
        return out
    w.attempt(p, "分頁列看不看得到選中的那個", tabs)

    def fixtab():
        w.go(p, "/today", 0.4)
        p.evaluate("() => { document.querySelector('.metabs a').textContent = '今天'; }")
        w.shot(p, "tabs-today-short", False)
        return p.evaluate("() => { const n = document.querySelector('.metabs'); return [n.scrollWidth, n.clientWidth]; }")
    w.attempt(p, "第一個分頁改叫「今天」放不放得下", fixtab)

    def nav():
        out = {}
        for path in ("/stock", "/stock/2330", "/stock/0050"):
            w.go(p, path, 0.4)
            out[path] = p.evaluate("() => [...document.querySelectorAll('nav.tabs a')].map(a => a.innerText.trim() + (a.classList.contains('on') ? '●' : ''))")
        return out
    w.attempt(p, "個股頁下面導覽有沒有亮", nav)

    def inner():
        out = []
        for t in ("sec", "fl", "mv", "rev"):
            w.go(p, f"/?tab={t}", 0.4)
            out += p.evaluate("""(t) => [...document.querySelectorAll('.st')].map(e => ({ tab: t, 標題: e.closest('.card')?.querySelector('h3')?.innerText.slice(0, 18), 高: [e.clientHeight, e.scrollHeight], 寬: [e.clientWidth, e.scrollWidth], 列數: e.querySelectorAll('tbody tr').length, 排序欄: (() => { const th = e.querySelector('th.on'); return th ? th.innerText + ' 右緣' + Math.round(th.getBoundingClientRect().right - e.getBoundingClientRect().left) + '/' + e.clientWidth : null; })() }))""", t)
        return out
    w.attempt(p, "手機上的表格：寬、高、排序欄看不看得到", inner)

    def scrolled(path, i, name):
        w.go(p, path, 0.5)
        e = p.locator(".st").nth(i)
        e.scroll_into_view_if_needed()
        e.evaluate("(x) => { x.scrollLeft = 9999; }")
        time.sleep(0.3)
        w.shot(p, name, False)
    w.attempt(p, "部位分析每一檔 捲到右邊", lambda: scrolled("/exposure", 0, "scrolled-exposure"))
    w.attempt(p, "漲幅前十 捲到右邊", lambda: scrolled("/?tab=mv", 2, "scrolled-up"))
    w.attempt(p, "選股 捲到最右邊", lambda: scrolled("/screen", 0, "scrolled-screen"))

    def dialog():
        w.go(p, "/holdings", 0.4)
        p.locator(".list .head1").first.click()
        time.sleep(0.6)
        p.locator(".hl .n-tabs-tab", has_text="其他").click()
        p.get_by_text("移出這檔").click()
        time.sleep(0.6)
        w.shot(p, "dialog-remove", False)
    w.attempt(p, "移出的對話框", dialog)

    def cal():
        w.go(p, "/paper", 0.4)
        p.get_by_role("button", name="改開始日期或本金").click()
        p.locator(".setup .n-date-picker").click()
        time.sleep(0.6)
        w.shot(p, "paper-calendar", False)
    w.attempt(p, "模擬帳戶的月曆", cal)

    def ticks():
        w.go(p, "/stock/0050", 0.5)
        return p.evaluate("() => [...document.querySelectorAll('.lb svg')].slice(0, 1).map(s => [...s.querySelectorAll('text')].slice(-6).map(t => { const r = t.getBoundingClientRect(); return t.textContent + ' ' + Math.round(r.left) + '-' + Math.round(r.right); }))")
    w.attempt(p, "圖表日期刻度的位置", ticks)

    def touch():
        w.go(p, "/stock/2330", 0.6)
        b = p.locator(".lb svg").first.bounding_box()
        p.touchscreen.tap(b["x"] + b["width"] * 0.6, b["y"] + 90)
        time.sleep(0.4)
        w.shot(p, "chart-tap", False)
        return {"點一下後有沒有數字框": p.locator(".lb .tip").count()}
    w.attempt(p, "手機點一下圖", touch)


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
        w.attempt(p, "登記完的今天頁", lambda: (w.go(p, "/today", 0.6), w.shot(p, "today-done", False))[-1])
