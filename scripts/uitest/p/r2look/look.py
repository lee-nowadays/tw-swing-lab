"""r2look：第一輪之後改的地方，逐一在各種寬度看。main 和 r30 都能跑（15-自選四組要改前）。只用虛構持股。"""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import BAD, ETF3, OK, body, seed  # noqa: E402
from kit import main_text, run_all  # noqa: E402
from sheet5 import NOCOST  # noqa: E402

N4 = ("我的自選", "電腦新增的長名字組", "高股息觀察名單", "半導體設備")
SETS = {1: ("我的自選",), 3: ("我的自選", "觀察中", "ETF"), 4: N4, 6: N4 + ("美股", "等跌深再看的幾檔")}
IDS = (["2330", "2317", "0050"], ["2454"], ["0056", "00878"], ["2330", "2454", "3711"], ["2308"], ["2412", "2881"])
Q = """() => { const w = document.querySelector('.wg'); if (!w) return null; const b = w.querySelector('.v-x-scroll') || w.querySelector('.n-tabs-rail') || w; const bb = b.getBoundingClientRect(); const R = e => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.right), Math.round(r.top), Math.round(r.bottom)]; };
  const a = w.querySelector('.n-tabs-tab--active'), bar = w.querySelector('.n-tabs-bar');
  return { 組: [...w.querySelectorAll('.n-tabs-tab')].map(x => [x.innerText.replace(/\\n/g, ' '), ...R(x).slice(0, 2)]), 框: [...R(b).slice(0, 2), b.scrollLeft, b.clientWidth, b.scrollWidth], 選中: a && [a.innerText.replace(/\\n/g, ' '), ...R(a)], 底線: bar && R(bar), 選中看得到: a && a.getBoundingClientRect().left >= bb.left - 1 && a.getBoundingClientRect().right <= bb.right + 1,
    淡: !!w.querySelector('.tabbar.fade'), 高: Math.round(w.getBoundingClientRect().height), 橫捲: document.documentElement.scrollWidth > innerWidth }; }"""


def swipe(p, sel, dx=-240):
    b = p.locator(sel).first.bounding_box()
    y = b["y"] + b["height"] / 2
    c = p.context.new_cdp_session(p)
    x0 = 320 if dx < 0 else 60
    c.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y}]})
    for i in range(1, 13):
        c.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + dx * i / 12, "y": y}]})
        p.wait_for_timeout(16)
    c.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    p.wait_for_timeout(700)


def lists(e, n):
    e.api("PUT", "/watchlists", {"lists": [{"name": a, "ids": i} for a, i in zip(SETS[n], IDS)]})


def groups(size):
    def fn(e):
        for n in (1, 3, 4, 6):
            with e.page(size) as p:
                def one():
                    lists(e, n)
                    e.go(p, "/screen?p=watch")
                    r = {"開": p.evaluate(Q)}
                    e.shot(p, f"g{n}-open")
                    if n >= 4 and p.viewport_size["width"] < 900:
                        for _ in range(3):
                            swipe(p, ".wg .n-tabs-tab")
                        r["滑到底"] = p.evaluate(Q)
                        e.shot(p, f"g{n}-swiped")
                    p.locator(".wg .n-tabs-tab").last.click(timeout=4000)
                    time.sleep(0.7)
                    r["點最後一組"] = p.evaluate(Q)
                    e.shot(p, f"g{n}-last")
                    p.reload()
                    time.sleep(1.5)
                    r["重新打開"] = p.evaluate(Q)
                    e.shot(p, f"g{n}-reload")
                    e.go(p, "/stock")
                    r["個股頁"] = p.evaluate(Q)
                    e.shot(p, f"g{n}-stock")
                    return r
                e.do(f"自選 {n} 組 {size}", one, p)
        with e.page(size) as p:
            def ren():
                lists(e, 4)
                e.go(p, "/screen?p=watch")
                r = {}
                for i, nm in ((1, "短"), (1, "改成一個非常長的組名看看會怎樣"), (3, "半導體設備和材料")):
                    p.locator(".wg .n-tabs-tab").nth(i).click(timeout=4000)
                    time.sleep(0.5)
                    p.locator(".ops").get_by_text("改名", exact=True).click()
                    p.locator(".edit input").fill(nm)
                    if nm == "短":
                        e.shot(p, "ren-edit")
                    p.locator(".edit button").first.click()
                    time.sleep(1.2)
                    r[nm] = p.evaluate(Q)
                    e.shot(p, f"ren-{i}-{len(nm)}")
                return r
            e.do(f"改名 {size}", ren, p)

            def three():
                lists(e, 3)
                p.evaluate("localStorage.clear()")
                e.go(p, "/screen?p=watch")
                r = {"3": p.evaluate(Q)}
                p.locator(".ops").get_by_text("新的一組").click()
                p.locator(".edit input").fill("新加的第四組")
                p.locator(".edit button").first.click()
                time.sleep(1.2)
                r["加到 4"] = p.evaluate(Q)
                e.shot(p, "add4")
                p.locator(".ops").get_by_text("刪掉這組").click()
                time.sleep(0.5)
                e.shot(p, "del-ask")
                p.locator(".n-popconfirm__action button, .n-popconfirm button").last.click()
                time.sleep(1.2)
                r["刪回 3"] = p.evaluate(Q)
                e.shot(p, "del3")
                r["庫"] = [x["name"] for x in e.api("GET", "/watchlists")["lists"]]
                return r
            e.do(f"3→4→3 {size}", three, p)
    return fn


def g15(e):
    """15-自選四組：兩版同一個狀態——選的是最後一組，打開選股的自選"""
    lists(e, 4)
    with e.page("phone") as p:
        def f():
            e.go(p, "/screen?p=watch")
            p.evaluate("localStorage.setItem('watch_cur', '3')")
            p.reload()
            time.sleep(1.8)
            e.shot(p, "g15")
            return p.evaluate(Q)
        e.do("自選四組、選最後一組", f, p)


ALIGN = """() => [...document.querySelectorAll('main table')].map(t => { const h = [...t.querySelectorAll('thead th')], out = []; const rng = e => { const r = document.createRange(); r.selectNodeContents(e); return Math.round(r.getBoundingClientRect().right * 10) / 10; };
  const rows = [...t.querySelectorAll('tbody tr')].slice(0, 15); const w = t.closest('.card, .sec'); h.forEach((c, i) => { const xs = rows.map(r => r.children[i]).filter(x => x && x.classList.contains('num')).map(rng); if (xs.length > 1) { const s = Math.max(...xs) - Math.min(...xs); if (s > 1.5 || Math.abs(rng(c) - xs[0]) > 14) out.push([c.innerText, rng(c), xs.slice(0, 6)]); } }); return { 表: (w?.querySelector('h3,summary')?.innerText || '').slice(0, 14), 行高: [...new Set(rows.map(r => Math.round(r.getBoundingClientRect().height)))], 歪: out }; })"""


def el(e, p, sel, name, i=0):
    x = p.locator(sel).nth(i)
    if not x.count():
        return "沒有"
    x.scroll_into_view_if_needed()
    p.wait_for_timeout(200)
    x.screenshot(path=str(e.w.out / f"{e.name}-{name}-{p.size}.png"))
    return True


def losing(d):
    for i, a in enumerate(d["accounts"]):
        k = [-0.2092, -0.0512, 0.0134, -0.1099, -0.0021][i % 5]
        a.update(started_on="2026-10-01", equity=1000000 * (1 + k), capital=1000000, **{"return": k})
        a["same_as"] = None
        d["detail"][a["id"]] = {"date": "2026-12-16", "equity": 1000000 * (1 + k), "cash": 123456, "orders": [], "trades": [], "skipped": [], "trade_count": 0, "fees_total": 0, "dividends_total": 0,
                                "positions": []}
    return d


def rest(sizes):
    def fn(e):
        seed(e, NOCOST, holdings_done=True, capital=500000)
        for size in sizes:
            with e.page(size) as p:
                def home():
                    e.go(p, "/")
                    e.shot(p, "home")
                    return [p.locator(".todaycard").inner_text() if p.locator(".todaycard").count() else "沒有", p.evaluate("() => { const a = document.querySelector('.todaycard'); if (!a) return; const b = a.getBoundingClientRect(), n = a.nextElementSibling?.getBoundingClientRect(); return [Math.round(b.top), Math.round(b.bottom), n && Math.round(n.top)]; }")]
                e.do(f"首頁今天卡 {size}", home, p)

                def today():
                    e.go(p, "/today")
                    e.shot(p, "today")
                    e.shot(p, "today-full", True)
                    el(e, p, "a.mine", "mine")
                    return p.evaluate("""() => { const d = document.querySelector('.dates').getBoundingClientRect(), n = [...document.querySelectorAll('main .card')][0].getBoundingClientRect(), h = document.querySelector('main h1').getBoundingClientRect(); return { 標題到日期: Math.round(d.top - h.bottom), 日期到卡: Math.round(n.top - d.bottom), 卡和卡: [...document.querySelectorAll('main .card')].slice(0, 5).map(x => { const r = x.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom)]; }), 持倉卡: document.querySelector('a.mine')?.innerText }; }""")
                e.do(f"今天頁 {size}", today, p)

                def expo():
                    e.go(p, "/exposure", 1)
                    e.shot(p, "expo-full", True)
                    el(e, p, ".tiles", "expo-tiles")
                    return [p.locator(".tiles").first.inner_text().replace("\n", " "), p.evaluate(ALIGN)]
                e.do(f"部位分析 {size}", expo, p)

                def det():
                    e.go(p, "/details", 1)
                    e.shot(p, "det-v")
                    el(e, p, ".pats .card.list", "det-pats")
                    el(e, p, ".prow.ref", "det-ref")
                    el(e, p, ".ports", "det-ports")
                    return p.evaluate("""() => [...document.querySelectorAll('.legend')].map(L => { const f = e => [...e.children].map(x => { const r = document.createRange(); r.selectNodeContents(x); const b = r.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.right), Math.round(b.height)]; }); return { 標題: f(L), 字: L.innerText.replace(/\\n/g, ' | '), 列: [...L.parentElement.querySelectorAll('.prow:not(.wide)')].slice(0, 7).map(f) }; })""")
                e.do(f"策略回測表 {size}", det, p)

                def paper():
                    e.px.rules = [{"p": "^/api/paper$", "m": "GET", "fn": losing}]
                    e.go(p, "/paper", 1)
                    el(e, p, ".status", "paper-lose")
                    r = p.evaluate(ALIGN)[:1]
                    p.locator("details.card > summary").first.click()
                    time.sleep(0.5)
                    e.shot(p, "paper-full", True)
                    e.px.rules = []
                    return r
                e.do(f"模擬帳戶有賠 {size}", paper, p)

                def tables():
                    out = {}
                    for k, u in (("weak", "/screen?p=weak"), ("scr", "/screen"), ("rev", "/?tab=rev"), ("mv", "/?tab=mv"), ("sec", "/?tab=sec"), ("fl", "/?tab=fl"), ("us", "/?tab=us")):
                        e.go(p, u)
                        out[k] = p.evaluate(ALIGN)
                        e.shot(p, "t-" + k)
                        if k == "rev":
                            for i in range(p.locator(".st").count()):
                                el(e, p, ".st", f"t-rev-{i}", i)
                                out[f"rev{i}"] = p.locator(".st").nth(i).evaluate("e => [e.clientWidth, e.scrollWidth, [...e.querySelectorAll('th')].map(x => x.innerText)]")
                        elif p.locator(".st").count():
                            s = p.locator(".st").first
                            s.scroll_into_view_if_needed()
                            s.evaluate("e => { e.scrollLeft = 130; }")
                            time.sleep(0.3)
                            e.shot(p, f"t-{k}-scrolled")
                    e.go(p, "/stock/2330")
                    p.locator(".morebox > summary").click()
                    time.sleep(0.6)
                    el(e, p, ".morebox .st", "t-peer")
                    e.shot(p, "s2330-full", True)
                    out["peer"] = p.evaluate(ALIGN)
                    return out
                e.do(f"表格 {size}", tables, p)

                def terms():
                    e.go(p, "/screen")
                    p.locator(".terms summary").first.click()
                    time.sleep(0.4)
                    p.locator(".terms").first.scroll_into_view_if_needed()
                    e.shot(p, "terms")
                    el(e, p, ".terms", "terms-el")
                    return p.locator(".terms").first.inner_text()[:400]
                e.do(f"名詞解析 {size}", terms, p)
    return fn


def etf(e):
    seed(e, ETF3, holdings_done=True)
    for size in ("phone", "small", "tablet", "desktop", "wide"):
        with e.page(size) as p:
            def f():
                e.go(p, "/exposure", 1)
                e.shot(p, "expo", True)
                r = p.locator(".tiles").first.inner_text().replace("\n", " ")
                b = p.locator(".whybtn")
                if b.count():
                    b.first.click()
                    time.sleep(0.4)
                    e.shot(p, "expo-more", True)
                return r
            e.do(f"只有 ETF {size}", f, p)


def lines(e):
    """第一欄的線放大看：放大 3 倍"""
    seed(e, NOCOST, holdings_done=True)
    for size in ((390, 844), (1280, 800)):
        with e.ctx(size) as c:
            p = e.tab(c)

            def f():
                for k, u in (("scr", "/screen"), ("rev", "/?tab=rev"), ("mv", "/?tab=mv"), ("expo", "/exposure")):
                    e.go(p, u)
                    t = p.locator(".st").first
                    t.scroll_into_view_if_needed()
                    b = t.bounding_box()
                    p.screenshot(path=str(e.w.out / f"line-{k}-{size[0]}.png"), clip={"x": b["x"], "y": max(0, b["y"]), "width": min(300, b["width"]), "height": 200})
            e.do(f"線 {size[0]}", f, p)


def waking(e):
    seed(e, NOCOST, holdings_done=True)
    for clear in (True, False):
        with e.page("phone") as p:
            def f():
                out = []
                e.go(p, "/holdings")
                e.go(p, "/today")
                if clear:  # 後端回應沒有 date 的時候存的那份不知道是幾點
                    p.evaluate("localStorage.removeItem('api_at'); localStorage.removeItem('saved_at')")
                out.append(p.evaluate("Object.entries(localStorage).map(([k, v]) => k + '=' + v.slice(0, 40)).slice(0, 12)"))
                e.px.rules = [{"p": "^/api/", "delay": 5}]
                e.go(p, "/holdings", 0, idle=False)
                n = 0
                for _ in range(45):
                    t = p.locator("p.waking").all_inner_texts()
                    if t and (not out or out[-1] != t[0]):
                        out.append(t[0])
                        e.shot(p, f"wake{n}-{clear}")
                        n += 1
                    time.sleep(0.35)
                e.px.rules = [{"p": "^/api/", "delay": 4, **BAD}]
                e.go(p, "/today", 0, idle=False)
                for _ in range(40):
                    t = p.locator("p.waking").all_inner_texts()
                    if t and out[-1] != t[0]:
                        out.append(t[0])
                        e.shot(p, f"wake{n}-{clear}")
                        n += 1
                    time.sleep(0.35)
                e.px.rules = []
                return out
            e.do(f"醒來的提示 {clear}", f, p)


if __name__ == "__main__":
    import os
    ONLY = os.environ.get("LOOK", "")
    G = [(rest(("phone", "small")), "r", OK), (rest(("tablet", "desktop")), "r2", OK), (rest(("wide",)), "r3", OK), (groups("phone"), "g", OK), (groups("small"), "gs", OK), (groups("desktop"), "gd", OK), (groups("tablet"), "gt", OK),
         (g15, "pair", OK), (etf, "etf", OK), (lines, "ln", OK), (waking, "wk", OK)]
    if os.environ.get("ONLY15"): G = [(g15, "pair", OK), (groups("small"), "gs", OK), (rest(("small",)), "rs", OK)]
    run_all([g for g in G if not ONLY or g[1] in ONLY.split(",")])
