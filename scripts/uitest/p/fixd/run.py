"""d 的修改：策略回測、部位分析、共用樣式。只用虛構持股。"""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import ROUTES, Walk

w = Walk()
ALL = ("phone", "tablet", "desktop", "wide")


def mock(p, path, body, status=200):
    p.route("**/api" + path, lambda r: r.fulfill(status=status, content_type="application/json", body=json.dumps(body, ensure_ascii=False)))


def lt_body():
    names = [("2330", "台積電", .58), ("2454", "聯發科", .05), ("2308", "台達電", .045), ("2317", "鴻海", .035), ("3711", "日月光投控", .02), ("2383", "台光電", .018),
             ("2345", "智邦", .015), ("2382", "廣達", .014), ("2881", "富邦金", .013), ("2412", "中華電", .012)]
    h = [{"id": a, "name": b, "w": c} for a, b, c in names]
    return {"at": "2026-12-16", "date": "2026-12-16", "etfs": {"0050": {"leverage": 1, "holdings": h}, "00631L": {"leverage": 2, "holdings": h}}}


def add(p, *rows):
    for sid, n, c, d in rows:
        w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": c, "bought_on": d})


def look(p, path, name):
    w.go(p, path, 0.5)
    w.shot(p, name + "-v", False)
    w.shot(p, name)
    return {"outside": w.outside(p), "h1": p.evaluate("() => { const e = document.querySelector('main h1'); if (!e) return null; const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top + scrollY), getComputedStyle(e).fontSize]; }"),
            "scroll": p.evaluate("() => [document.documentElement.scrollWidth, innerWidth]"), "small": p.evaluate(SMALL)}


SMALL = """() => { let n = 0; const t = document.createTreeWalker(document.querySelector('main'), 4); while (t.nextNode()) { const e = t.currentNode.parentElement; if (!e.offsetParent || e.closest('details:not([open]) > :not(summary)')) continue; if (parseFloat(getComputedStyle(e).fontSize) <= 13.9) n += t.currentNode.data.trim().length; } return n; }"""
TAP = """() => { const out = []; document.querySelectorAll('main summary, main .n-button, main .n-tabs-tab').forEach((e) => { if (!e.offsetParent) return;
  e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2; let up = 0, dn = 0;
  while (up < 60 && e.contains(document.elementFromPoint(x, y - up - 1))) up++; while (dn < 60 && e.contains(document.elementFromPoint(x, y + dn + 1))) dn++;
  out.push([e.tagName + (e.classList.contains('n-tabs-tab') ? '.tab' : ''), e.innerText.trim().slice(0, 14), Math.round(r.height), up + dn + 1, e.tagName === 'BUTTON' ? getComputedStyle(e, '::after').content + (e.getAttribute('style') || '').includes('--n-height: initial') : '']); }); return out; }"""
ALIGN = """() => [...document.querySelectorAll('.card.list')].map((c) => { const L = c.querySelector('.legend'); const P = c.querySelector('.prow:not(.wide)'); if (!L || !P) return null; const f = (e) => [...e.children].map((x) => Math.round(x.getBoundingClientRect().right)); return { legend: f(L), row: f(P) }; })"""

# 沒持股
for sz in ("phone", "desktop"):
    with w.page(sz) as p:
        w.attempt(p, "空的部位分析", lambda: (look(p, "/exposure", "empty-exposure"), w.text(p))[1])

# 只有 ETF
with w.page("phone") as p:
    add(p, ("0050", 3500, 58.2, "2026-03-05"), ("00631L", 1200, 25.4, "2026-05-12"), ("00981A", 1000, 12.3, "2026-06-01"))
for sz in ("phone", "desktop"):
    with w.page(sz) as p:
        w.attempt(p, "只有 ETF", lambda: (look(p, "/exposure", "etf-exposure"), w.text(p))[1])
        mock(p, "/etf-lookthrough", {}, 502)
        w.attempt(p, "成分讀取失敗", lambda: (look(p, "/exposure", "etf-ltfail"), [x for x in w.text(p).split("\n") if "ETF" in x])[1])
        p.unroute_all()
        mock(p, "/etf-lookthrough", lt_body())
        w.attempt(p, "按再試一次", lambda: (p.get_by_role("button", name="再試一次").click(), time.sleep(0.6), w.shot(p, "etf-thru"), p.locator(".thru").count())[-1])

with w.page("phone") as p:
    add(p, ("2330", 60, 1480, "2026-06-01"), ("QQQ", 5, 560, "2026-04-01"), ("AAPL", 3, 200, "2026-04-01"))

for sz in ALL:
    with w.page(sz) as p:
        mock(p, "/etf-lookthrough", lt_body())
        for r in ROUTES[:-1] + ["/?tab=us", "/?tab=ch", "/?tab=rev", "/stock"]:
            w.attempt(p, f"看 {r}", lambda r=r: look(p, r, "page" + r.replace("/", "_").replace("?", "-").replace("=", "-")))
            if sz == "phone":
                w.attempt(p, f"可點高度 {r}", lambda: p.evaluate(TAP))
        w.attempt(p, "部位分析看更多", lambda: (w.go(p, "/exposure"), p.locator(".whybtn").click(), time.sleep(0.3), w.shot(p, "exposure-more"), p.locator(".whybtn").click())[-1])
        w.attempt(p, "策略回測欄位", lambda: (w.go(p, "/details"), p.evaluate(ALIGN))[1])
        w.attempt(p, "點第三組", lambda: (p.locator(".ports button.prow").nth(2).click(), time.sleep(1), w.shot(p, "details-pick3", False), p.evaluate("() => { const r = document.querySelector('.detail').getBoundingClientRect(); return [Math.round(r.top), innerHeight]; }"))[-1])
        w.attempt(p, "全部展開", lambda: (p.evaluate("() => document.querySelectorAll('main details').forEach((d) => { d.open = true; })"), time.sleep(0.3), w.shot(p, "details-open"), w.text(p))[-1])

with w.page("phone") as p:
    def led(tab):
        w.go(p, "/holdings")
        p.locator(".head1").first.click()
        time.sleep(0.8)
        p.locator(".modes .n-tabs-tab", has_text=tab).click()
        time.sleep(0.4)
        w.shot(p, "ledger-" + tab)
        return p.evaluate(TAP)
    for t in ("加買", "賣出", "其他"):
        w.attempt(p, "可點高度 持倉 " + t, lambda t=t: led(t))
    w.attempt(p, "小分頁樣式", lambda: (w.go(p, "/?tab=ov"), p.evaluate("() => { let e = document.querySelector('.n-tabs-rail .n-tabs-tab:not(:empty)'); e = [...document.querySelectorAll('.n-tabs-rail .n-tabs-tab')].find((x) => x.innerText.trim()); const out = []; for (let i = 0; i < 5 && e; i++, e = e.parentElement) { const s = getComputedStyle(e); out.push([e.className, s.overflow, s.position, s.zIndex, Math.round(e.getBoundingClientRect().height)]); } return out; }"))[-1])
    w.attempt(p, "可點高度 今天更多", lambda: (w.go(p, "/today"), p.locator(".more > summary").click(), time.sleep(0.3), w.shot(p, "today-more"), p.evaluate(TAP))[-1])
    w.attempt(p, "可點高度 自選", lambda: (w.go(p, "/screen?p=watch"), w.shot(p, "watch", False), p.evaluate(TAP))[-1])

# 失敗與快速切換
for sz in ("phone", "desktop"):
    with w.page(sz) as p:
        def fail_one():
            w.go(p, "/details")
            mock(p, "/portfolios/*", {}, 502)
            p.locator(".ports button.prow").nth(0).click()
            time.sleep(0.6)
            w.shot(p, "fail-detail", False)
            t = p.locator(".detail").inner_text()
            p.unroute_all()
            p.locator(".detail").get_by_role("button", name="再試一次").click()
            time.sleep(1)
            return [t, p.locator(".detail canvas").count()]
        w.attempt(p, "走勢 502 再試", fail_one)

        def fail_all():
            mock(p, "/portfolios", {}, 502)
            mock(p, "/us", {}, 502)
            w.go(p, "/details")
            w.shot(p, "fail-all", False)
            t = w.text(p)
            p.unroute_all()
            p.get_by_role("button", name="再試一次").click()
            time.sleep(1)
            u = p.locator(".us").inner_text()
            p.locator(".us").get_by_role("button", name="再試一次").click()
            time.sleep(1)
            return [t, u, p.locator(".us .prow").count(), p.locator(".ports .prow").count()]
        w.attempt(p, "整頁 502 再試", fail_all)

        def race():
            def slow(route):
                time.sleep(2)
                route.continue_()
            w.go(p, "/details")
            box = p.locator(".stock input")
            # 先查 2317（慢 2 秒）再查 2454：用頁面自己的 fetch 延遲，才不會擋住第二個請求
            p.evaluate("() => { const f = window.fetch; window.fetch = (u, o) => String(u).includes('/chart/2317') ? new Promise((ok) => setTimeout(() => ok(f(u, o)), 2500)) : f(u, o); }")
            btn = p.locator(".stock").get_by_role("button", name="看圖")
            box.fill("2317"); btn.click(); time.sleep(0.8)
            box.fill("2454"); btn.click(); time.sleep(4)
            w.shot(p, "race", False)
            return p.locator(".stock strong").inner_text()
        w.attempt(p, "快速換兩檔", race)

        def byname(t):
            w.go(p, "/details")
            p.locator(".stock input").fill(t)
            p.locator(".stock").get_by_role("button", name="看圖").click()
            time.sleep(1.5)
            w.shot(p, "name-" + t, False)
            return p.locator(".stock").inner_text()
        for t in ("鴻海", "沒有這家", "QQQ"):
            w.attempt(p, f"打 {t} 按看圖", lambda t=t: byname(t))
        w.attempt(p, "?stock=00631L", lambda: look(p, "/details?stock=00631L", "details-stock"))

        def cards():
            w.go(p, "/paper")
            s = p.locator("details.card > summary").first
            b = s.bounding_box()
            c = p.locator("details.card").first.bounding_box()
            p.mouse.click(c["x"] + c["width"] - 6, c["y"] + 5)
            time.sleep(0.4)
            opened = p.evaluate("() => document.querySelector('details.card').open")
            w.shot(p, "paper-fold", False)
            return [opened, b, c]
        w.attempt(p, "點卡片右上角邊緣也會展開", cards)
