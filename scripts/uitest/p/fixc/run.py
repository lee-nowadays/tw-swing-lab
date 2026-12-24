"""fixc：選股、個股、市場、圖表、表格的修正，在真的瀏覽器裡重做一次原本的步驟。只用虛構持股。"""
import json
import math
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk

w = Walk()
TABS = ["ov", "br", "sec", "fl", "ch", "mv", "rev", "us", "about"]
TABINFO = """() => { const b = document.querySelector('.tabbar .v-x-scroll'), a = document.querySelector('.tabbar .n-tabs-tab--active');
  if (!b || !a) return { box: !!b, active: !!a, html: document.querySelector('.tabbar')?.innerHTML.slice(0, 600) };
  const r = a.getBoundingClientRect(); return { text: a.innerText, left: Math.round(r.left), right: Math.round(r.right), vw: innerWidth, fade: document.querySelector('.tabbar').classList.contains('fade'), over: b.scrollWidth - b.clientWidth }; }"""
TABLES = """() => [...document.querySelectorAll('.st')].map((e) => ({ h: e.closest('.card, .sec')?.querySelector('h3')?.innerText || '', w: e.scrollWidth, box: e.clientWidth, cls: e.className, rows: e.querySelectorAll('tbody tr').length, more: e.nextElementSibling?.innerText || '', vh: e.scrollHeight - e.clientHeight }))"""
HEAD = "() => [document.querySelector('main h1')?.innerText, document.querySelectorAll('.todaycard').length, Math.round(document.querySelector('main h1')?.getBoundingClientRect().top)]"


def J(p, path):
    return p.request.get(w.base + "/api" + path).json()


def chips(p):
    d = J(p, "/dashboard")
    dates = d["dates"][-60:]
    f = lambda a, b: [round(a + b * math.sin(i / 7)) for i in range(60)]
    rows = [{"id": i, "name": n, "ind": g, "v": 12.3 - k * 2.1, "ld5": 12345 - k * 900, "lb": 98765, "md5": 12345 - k * 900, "mp5": 11.2} for k, (i, n, g) in enumerate([("2330", "台積電", "半導體業"), ("2317", "鴻海", "其他電子業"), ("2383", "台光電", "電子零組件業"), ("3711", "日月光投控", "半導體業")])]
    d["chips"] = {"dates": dates, "credit_date": dates[-2], "credit_run": 40, "taiex": d["taiex"]["close"][-60:], "fut_f": f(-32000, 9000), "fut_f_amt": f(-1200, 300), "fut_t": f(21000, 3000), "fut_d": f(-900, 700),
                  "opt_f_call": f(5, 3), "opt_f_put": f(4, 3), "pcr_oi": f(95, 20), "pcr_vol": f(90, 15), "margin_amt": f(5000, 200), "sbl_total": {"dates": dates, "v": f(900, 40)},
                  "sbl_up": rows, "sbl_down": rows, "margin_up": rows, "margin_down": rows}
    return json.dumps(d, ensure_ascii=False)


def market(p):
    out = {}
    body = chips(p)
    p.route("**/api/dashboard", lambda r: r.fulfill(status=200, content_type="application/json", body=body))
    for t in (TABS if p.size == "phone" else ["ov", "sec", "mv"]):
        w.go(p, "/" if t == "ov" else f"/?tab={t}", 0.5)
        w.shot(p, f"mk-{t}")
        out[t] = {"tab": p.evaluate(TABINFO), "head": p.evaluate(HEAD), "tables": p.evaluate(TABLES), "outside": [x for x in w.outside(p) if "TD" not in x and "TH" not in x and "n-tabs" not in x][:4]}
    if p.size == "phone":
        out["about"]["text"] = [x for x in w.text(p).split("\n") if "算好時間" in x]
    p.unroute("**/api/dashboard")
    return out


def swipe(p, cdp, x, y, dx, dy):
    """真的手指：按下、移動、放開"""
    y0 = p.evaluate("scrollY")
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for i in range(1, 13):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x + dx * i / 12, "y": y + dy * i / 12}]}); p.wait_for_timeout(16)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}); p.wait_for_timeout(700)
    return {"捲之前": y0, "之後": p.evaluate("scrollY"), "數字框": p.locator(".tip").count()}


def tap(p):
    out = {}
    cdp = p.context.new_cdp_session(p)
    w.go(p, "/stock/2330")
    p.evaluate("scrollTo(0, 250)"); p.wait_for_timeout(300)
    c = p.locator(".lb svg").first
    b = c.bounding_box()
    out["圖的位置"] = b
    out["對照：從文字往上滑"] = swipe(p, cdp, 200, 200, 0, -120)
    x, y = b["x"] + b["width"] * 0.6, b["y"] + b["height"] / 2
    p.evaluate("scrollTo(0, 0)"); p.wait_for_timeout(300)
    out["股價圖往上滑"] = swipe(p, cdp, x, y + 126, 0, -200)
    p.evaluate("scrollTo(0, 250)"); p.wait_for_timeout(300)
    out["股價圖往下滑"] = swipe(p, cdp, x, y, 0, 150)
    p.evaluate("scrollTo(0, 250)"); p.wait_for_timeout(300)
    out["股價圖橫著拖"] = [swipe(p, cdp, x, y, -120, 0), p.locator(".lb .tip").all_inner_texts()]
    p.touchscreen.tap(x, y); p.wait_for_timeout(300)
    out["點股價圖"] = p.locator(".lb .tip").all_inner_texts()
    w.shot(p, "tap-chart", False)
    p.touchscreen.tap(x, b["y"] - 30); p.wait_for_timeout(300)
    out["點別的地方"] = p.locator(".lb .tip").count()
    w.go(p, "/")
    h = p.locator(".hm td.c").nth(40)
    h.scroll_into_view_if_needed(); p.evaluate("scrollBy(0, 200)"); p.wait_for_timeout(300)
    b = h.bounding_box()
    out["熱圖往下滑"] = swipe(p, cdp, b["x"] + 30, b["y"], 0, 200)
    b = h.bounding_box()
    p.touchscreen.tap(b["x"] + 2, b["y"] + 8); p.wait_for_timeout(300)
    out["點熱圖"] = p.locator(".hm .tip").all_inner_texts()
    w.shot(p, "tap-heat", False)
    return out


def rows(p, n=3):
    return [x.replace("\n", " ").replace("\t", "|")[:90] for x in p.locator(".st tbody tr").all_inner_texts()[:n]]


def tab(p, name):
    p.locator(".tabbar .n-tabs-tab", has_text=name).first.click(); time.sleep(0.6)


def screen(p):
    out = {}
    w.go(p, "/screen?p=spike")
    out["直接開爆量"] = p.evaluate(TABINFO)
    w.go(p, "/screen")
    w.shot(p, "screen-all", False)
    out["表"] = p.evaluate(TABLES)
    out["欄名"] = p.locator(".st th").all_inner_texts()
    p.locator(".fq").click(); p.keyboard.type("台積電"); time.sleep(0.4)
    p.locator(".n-base-select-option").first.click(); p.keyboard.press("Escape"); time.sleep(0.3)
    out["選台積電"] = [p.locator(".count").inner_text(), rows(p)]
    tab(p, "強勢股")
    out["切強勢股"] = [p.locator(".count").inner_text(), rows(p), p.evaluate(TABINFO)]
    w.shot(p, "screen-strong", False)
    tab(p, "自選"); out["自選"] = [p.locator(".count").inner_text(), rows(p), p.locator(".filters .n-checkbox").count()]
    w.shot(p, "screen-watch")
    tab(p, "強勢股"); out["看過自選回強勢股"] = p.locator(".count").inner_text()
    tab(p, "跌深"); out["跌深"] = rows(p, 4)
    w.shot(p, "screen-weak", False)
    # 照現在排序的欄再點一次兩次：空的都在最後
    tab(p, "全部")
    if p.locator(".allcols").count():
        p.locator(".allcols").click()
    th = p.locator(".st th", has_text="距 200 日線")
    for k in (1, 2):
        th.click(); time.sleep(0.4)
        i = p.evaluate("() => [...document.querySelectorAll('.st th')].findIndex((e) => e.innerText.includes('距 200 日線'))")
        out[f"距200日線 點{k}次"] = p.evaluate("(i) => [...document.querySelectorAll('.st tbody tr')].slice(0, 5).map((r) => r.children[i].innerText)", i)
    s = p.locator(".st").first
    s.evaluate("e => e.scrollLeft = 160"); time.sleep(0.3)
    w.shot(p, "screen-scrolled", False)
    s.evaluate("e => e.scrollLeft = 99999"); time.sleep(0.3)
    out["捲到底"] = p.evaluate(TABLES)
    w.shot(p, "screen-scrolled-end", False)
    p.locator(".howto summary").click(); time.sleep(0.2)
    w.shot(p, "screen-howto", False)
    # 再顯示 → 點一檔 → 返回
    w.go(p, "/screen")
    for _ in range(2):
        p.locator(".more").last.scroll_into_view_if_needed(); p.locator(".n-button.more").click(); time.sleep(0.4)
    a = p.locator(".st tbody tr td a").nth(230); a.scroll_into_view_if_needed(); time.sleep(0.3)
    y0, name = p.evaluate("scrollY"), a.inner_text()
    a.click(); p.wait_for_timeout(1500)
    at = p.url.replace(w.base, "") + " " + w.text(p)[:40]
    p.go_back(); p.wait_for_timeout(1500)
    out["再顯示後返回"] = {"原本": y0, "去了": at, "回來": p.evaluate("scrollY"), "列數": p.locator(".st tbody tr").count(), "股票": name}
    w.go(p, "/screen?p=sbl"); w.shot(p, "screen-credit")
    return out


def stock(p):
    out = {}
    for sid in ("00631l", "2330", "0050", "9999", "00878"):
        w.go(p, f"/stock/{sid}", 1)
        w.shot(p, f"stock-{sid}")
        if p.locator(".morebox summary").count():
            p.locator(".morebox summary").first.click(); time.sleep(0.6)
            w.shot(p, f"stock-{sid}-more")
            out[sid + " 表"] = p.evaluate(TABLES)
        out[sid] = w.text(p)[:260]
    box = p.locator(".find .picker input")
    w.go(p, "/stock/2330")
    for q in ("鴻海", "台灣50", "００５０", "沒有這檔", "8888", "2454聯"):
        box.fill(q); time.sleep(0.7)
        p.locator(".gobtn").click(); time.sleep(1.2)
        out[f"打{q}按放大鏡"] = [p.url.replace(w.base, ""), w.text(p)[:70], box.input_value(), p.locator(".n-message").all_inner_texts()]
        if q == "沒有這檔":
            w.shot(p, "stock-noname", False)
    w.go(p, "/stock")
    w.shot(p, "stock-list")
    box.click(); p.keyboard.type("2330"); time.sleep(0.8)
    p.locator(".n-base-select-option").first.click(); time.sleep(1)
    out["點建議後框裡"] = [p.url.replace(w.base, ""), box.input_value()]
    box.click(); p.keyboard.type("2317"); time.sleep(0.8)
    out["接著打 2317"] = box.input_value()
    p.keyboard.press("Enter"); time.sleep(1.2)
    out["按 Enter"] = [p.url.replace(w.base, ""), w.text(p)[:40]]
    # 2317 回得慢，馬上換 2454（我持有的）
    slow = lambda r: (time.sleep(0), p.wait_for_timeout(2500), r.continue_())
    p.route("**/api/stock/2317", slow)
    w.go(p, "/stock/2330")
    for q in ("2317", "2454"):
        box.fill(q); p.wait_for_timeout(600); box.press("Enter"); p.wait_for_timeout(200)
    p.wait_for_timeout(4000)
    out["快速換兩檔"] = [p.url.replace(w.base, ""), w.text(p)[:120]]
    w.shot(p, "stock-race", False)
    p.unroute("**/api/stock/2317")
    return out


def watchlist(p):
    out = {}
    base = [{"name": "我的自選", "ids": ["2330", "2317"]}]
    w.api(p, "PUT", "/watchlists", {"lists": base})
    w.go(p, "/stock/2412")
    more = [{"name": "我的自選", "ids": ["2330", "2317", "0050", "0056"]}, {"name": "電腦新增的組", "ids": ["2454"]}]
    w.api(p, "PUT", "/watchlists", {"lists": more})
    p.locator("button.star").click(); time.sleep(1)
    out["舊畫面點 ☆ 之後"] = w.api(p, "GET", "/watchlists")
    p.route("**/api/watchlists", lambda r: r.fulfill(status=502, content_type="application/json", body='{"detail":"x"}'))
    w.go(p, "/stock")
    out["讀不到"] = w.text(p)[:200]
    w.shot(p, "watch-fail", False)
    w.go(p, "/stock/2412"); p.locator("button.star").click(); time.sleep(0.6)
    out["讀不到時點 ☆"] = p.locator(".n-message").all_inner_texts()
    p.unroute("**/api/watchlists")
    out["資料沒變"] = w.api(p, "GET", "/watchlists")
    w.go(p, "/stock"); w.shot(p, "watch-ok")
    out["刪掉一檔"] = (p.locator(".st .cellbtn").first.click(), time.sleep(0.8), rows(p, 9))[-1]
    return out


def details(p):
    w.go(p, "/details?stock=00631L", 1.2)
    p.locator(".stock .chart").scroll_into_view_if_needed(); time.sleep(0.5)
    w.shot(p, "details-00631L", False)
    out = {}
    for sid in ("00631L", "2330", "0050"):
        b = w.api(p, "GET", f"/chart/{sid}")["bars"]
        out[sid] = {"n": len(b), "首": b[0], "末": b[-1], "最高": max(x["high"] for x in b if x["high"])}
    return out


BAR = """() => { const r = (q) => { const b = document.querySelector('.tabbar ' + q).getBoundingClientRect(); return [Math.round(b.left), Math.round(b.right)]; }; return { bar: r('.n-tabs-bar'), text: r('.n-tabs-tab--active') }; }"""


def last(p):
    out = {}
    body = json.dumps({**J(p, "/screener"), "credit_date": "2026-12-15"})
    p.route("**/api/screener", lambda r: r.fulfill(status=200, content_type="application/json", body=body))
    for q in ("sbl", "strong", "weak", "watch"):
        w.go(p, f"/screen?p={q}"); out[q] = p.evaluate(BAR)
    w.go(p, "/screen?v=cr"); w.shot(p, "last-credit", False)
    out["信用日期"] = [x for x in w.text(p).split("\n") if "信用資料" in x]
    w.go(p, "/?tab=rev"); out["rev"] = p.evaluate(BAR)
    w.go(p, "/?tab=sec"); w.shot(p, "last-sec", False)
    return out


for size in ("phone", "tablet", "desktop"):
    with w.page(size) as p:
        w.api(p, "PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2317", "0050"]}]})
        w.attempt(p, "最後看一次", lambda: last(p))
