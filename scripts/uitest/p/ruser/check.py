"""ruser 第二輪：把五份走查的高、中逐條照原本的步驟重做；同一支腳本 main 和 r30-overnight 各跑一次，截圖同名好對照。只用虛構持股。"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit import SITE, main_text, run_all  # noqa: E402

OK = "2026-12-16 21:30:00"
BAD = {"status": 502, "ctype": "text/html", "body": b"<html>Bad Gateway</html>"}
ETF3 = [("0050", 3000, 88.5, "2026-03-05"), ("0056", 5000, 36.5, "2025-12-16"), ("00878", 8000, 21.8, "2026-06-02")]
MIX = [("0050", 3000, 60, "2026-03-05"), ("00631L", 1000, 20.5, "2026-05-12"), ("2330", 60, 1480, "2026-06-01")]


def seed(e, rows, **s):
    for a, n, c, d in rows:
        e.api("POST", "/holdings", {"stock_id": a, "shares": n, "cost": c, "bought_on": d, "stop": None, "note": ""})
    if s:
        e.api("PUT", "/settings", s)


def wipe(e):
    for h in e.api("GET", "/holdings"):
        e.api("DELETE", f"/holdings/{h['id']}")


def holds(e, sid=None):
    return [(h["stock_id"], h["shares"], h["cost"], h.get("stop")) for h in e.api("GET", "/holdings") if sid in (None, h["stock_id"])]


def says(p):
    return [x.strip() for x in p.locator(".msg, .hl .error, .hl [role=status], .hl p.small, .n-message, .n-dialog__content").all_inner_texts() if x.strip()][:6]


def f(p, label, scope="main"):
    return p.locator(scope).get_by_label(label, exact=True).first


def typ(p, label, text, scope="main"):
    f(p, label, scope).click()
    p.keyboard.press("Control+a")
    p.keyboard.type(text, delay=20)


def btn(p, name, scope="main"):
    return p.locator(scope).get_by_role("button", name=name, exact=True).first


def add_open(p):
    p.get_by_role("button", name="加入一檔").first.click()
    p.wait_for_selector(".addcard")


def picker(p, t, choose=False):
    x = p.locator(".addcard .picker input")
    x.click()
    p.keyboard.type(t, delay=20)
    time.sleep(0.9)
    if choose:
        p.locator(".n-base-select-option").first.click()
        time.sleep(0.2)


def expand(p, sid):
    b = p.locator(".head1", has_text=sid).first
    if b.get_attribute("aria-expanded") != "true":
        b.click()
    p.wait_for_selector(".hl")
    time.sleep(0.7)


def mode(p, n):
    p.locator(".hl").get_by_text(n, exact=True).first.click()
    time.sleep(0.25)


def seen(p, sel, last=False):
    return p.evaluate("""([s, l]) => { const a = [...document.querySelectorAll(s)].filter(x => x.innerText.trim()); const e = l ? a.at(-1) : a[0]; if (!e) return '沒有'; const r = e.getBoundingClientRect();
      const x = r.left + Math.min(20, r.width / 2), y = r.top + r.height / 2, t = document.elementFromPoint(x, y);
      return { 字: e.innerText.slice(0, 80), 上: Math.round(r.top), 畫面高: innerHeight, 看得到: !!t && (e.contains(t) || t.contains(e)) }; }""", [sel, last])


def body(p):
    return p.locator("main").first.inner_text()


def tab(p, name):
    p.locator("main .n-tabs-tab", has_text=name).first.click()
    time.sleep(0.6)


def path(p):
    return p.evaluate("location.pathname + location.search")


# ---- A 輸入 ----
def g_input(e):
    seed(e, MIX, holdings_done=True)
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def comma():
                e.go(p, "/holdings")
                expand(p, "2330")
                typ(p, "均價", "1,050", ".hl")
                p.keyboard.press("Enter")
                time.sleep(1)
                r = {"db": holds(e, "2330"), "說": says(p)}
                e.shot(p, "comma")
                e.shot(p, "comma-full", True)
                typ(p, "股數", "17,280", ".hl")
                p.keyboard.press("Enter")
                time.sleep(1)
                r["改股數 17,280"] = holds(e, "2330")
                mode(p, "賣出")
                typ(p, "賣了幾股", "1,000", ".hl")
                typ(p, "成交價", "2,020", ".hl")
                btn(p, "記下賣出", ".hl").click()
                time.sleep(1.2)
                r["賣 1,000"] = [holds(e, "2330"), says(p)]
                return r
            e.do(f"edge高1 改均價 1,050 {size}", comma, p)

            def comma_add():
                e.go(p, "/holdings")
                add_open(p)
                picker(p, "00878", True)
                typ(p, "股數", "1,500", ".addcard")
                f(p, "均價", ".addcard").click()
                p.keyboard.insert_text("NT$1,234.5")
                p.keyboard.press("Enter")
                time.sleep(1.2)
                r = {"db": holds(e, "00878"), "說": says(p)}
                e.shot(p, "comma-add")
                return r
            e.do(f"edge高1/holder中5 加入 1,500 {size}", comma_add, p)

            def invest():
                e.go(p, "/today")
                i = p.get_by_label("今天要投入多少錢")
                i.click()
                p.keyboard.type("50,000", delay=30)
                time.sleep(0.4)
                a = [i.input_value(), p.locator(".opt").first.inner_text()[:120] if p.locator(".opt").count() else ""]
                p.get_by_role("button", name="3 萬", exact=True).click()
                i.click()
                p.keyboard.type("8000", delay=30)
                time.sleep(0.3)
                return {"打 50,000": a, "3 萬再打 8000": i.input_value()}
            e.do(f"edge高1/holder中4 投入金額 {size}", invest, p)

            def first():
                out = {}
                for n in ("加入", "存好再登一檔"):
                    e.go(p, "/holdings")
                    if not p.locator(".addcard").count():
                        add_open(p)
                    k = {"加入": "0056", "存好再登一檔": "00919"}[n]
                    picker(p, k, True)
                    typ(p, "股數", "100", ".addcard")
                    b = btn(p, n, ".addcard")
                    b.scroll_into_view_if_needed()
                    p.evaluate("(s) => { const b = [...document.querySelectorAll('.addcard button')].find(x => x.innerText.trim() === s); scrollBy(0, Math.max(0, b.getBoundingClientRect().bottom - innerHeight + 90)); }", n)
                    time.sleep(0.2)
                    r = b.bounding_box()
                    p.mouse.move(r["x"] + r["width"] / 2, r["y"] + 8)
                    p.mouse.down()
                    time.sleep(0.12)
                    p.mouse.up()
                    time.sleep(1.2)
                    out[n] = [holds(e, k), says(p)]
                    if p.locator(".addcard").count():
                        btn(p, "取消", ".addcard").click()
                return out
            e.do(f"newbie中1 填完股數第一下 {size}", first, p)
            wipe(e)
            seed(e, MIX)


def g_name(e):
    seed(e, [("00878", 2000, 21.8, "2026-06-02")], holdings_done=True)
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            for t in ("元大高股息", "台積電", "0O56", "９９９９", "00631l", "２３１７"):
                def one(t=t):
                    e.go(p, "/holdings")
                    if p.locator(".addcard").count():
                        btn(p, "取消", ".addcard").click()
                    add_open(p)
                    picker(p, t)
                    typ(p, "股數", "1000", ".addcard")
                    typ(p, "均價", "36.5", ".addcard")
                    btn(p, "加入", ".addcard").click()
                    time.sleep(1.2)
                    r = {"db": [h[0] for h in holds(e)], "說": says(p)}
                    e.shot(p, f"name-{t}")
                    if t == "元大高股息":
                        e.shot(p, "name-full", True)
                    if p.locator(".n-dialog").count():
                        p.locator(".n-dialog button").first.click()
                    return r
                e.do(f"newbie高1/holder高2/edge中3 打「{t}」 {size}", one, p)
            e.api("GET", "/holdings")
            for h in e.api("GET", "/holdings"):
                if h["stock_id"] != "00878":
                    e.api("DELETE", f"/holdings/{h['id']}")

            def find():
                out = {}
                for t in ("鴻海", "台灣50"):
                    e.go(p, "/stock")
                    i = p.locator(".find input").first
                    i.click()
                    p.keyboard.type(t, delay=20)
                    time.sleep(0.9)
                    p.locator(".gobtn").click()
                    time.sleep(1.2)
                    out[t] = [path(p), body(p)[:60].replace("\n", " "), says(p)]
                e.go(p, "/stock")
                i = p.locator(".find input").first
                i.click()
                p.keyboard.type("2330", delay=20)
                time.sleep(0.9)
                p.locator(".n-base-select-option").first.click()
                time.sleep(1)
                i.click()
                p.keyboard.type("2317", delay=20)
                time.sleep(0.4)
                out["接著打 2317"] = i.input_value()
                e.go(p, "/details")
                i = p.locator(".stock .search input").first
                i.click()
                p.keyboard.type("鴻海", delay=20)
                time.sleep(0.8)
                btn(p, "看圖", ".stock").click()
                time.sleep(1.2)
                out["策略回測打鴻海"] = p.locator(".stock").inner_text()[:80].replace("\n", " ")
                return out
            e.do(f"newbie中2中3 找股票 {size}", find, p)


# ---- B 存了但說沒存 ----
def g_lost(e):
    seed(e, [("00631L", 1000, 20.5, "2026-05-12"), ("0050", 3000, 60, "2026-03-05")], holdings_done=True)
    hid = {h["stock_id"]: h["id"] for h in e.api("GET", "/holdings")}
    with e.page("phone") as p:
        def sell():
            e.go(p, "/holdings")
            expand(p, "00631L")
            mode(p, "賣出")
            typ(p, "賣了幾股", "300", ".hl")
            btn(p, "收盤價", ".hl").click()
            e.px.rules = [{"p": f"^/api/holdings/{hid['00631L']}/entries$", "m": "GET", **BAD}]
            btn(p, "記下賣出", ".hl").click()
            time.sleep(2)
            e.shot(p, "sell-lie")
            r = {"說": says(p), "db": holds(e, "00631L")}
            e.px.rules = []
            return r
        e.do("edge高4 賣出後明細讀不到", sell, p)

        def add():
            e.go(p, "/holdings")
            add_open(p)
            picker(p, "2317", True)
            typ(p, "股數", "500", ".addcard")
            e.px.rules = [{"m": "POST", "p": r"/api/holdings$", "after": True, "times": 1, **BAD}]
            btn(p, "加入", ".addcard").click()
            time.sleep(2.5)
            r = {"第一次": says(p), "表單": p.locator(".addcard").count()}
            if p.locator(".addcard").count() and btn(p, "加入", ".addcard").count():
                btn(p, "加入", ".addcard").click()
                time.sleep(1.5)
            e.shot(p, "add-lost", True)
            r["db"] = holds(e, "2317")
            return r
        e.do("edge高5 加入存好但回 502，照說的再按", add, p)

        def buy():
            e.px.rules = []
            e.go(p, "/holdings")
            expand(p, "0050")
            mode(p, "加買")
            typ(p, "買了幾股", "100", ".hl")
            typ(p, "成交價", "86", ".hl")
            e.px.rules = [{"m": "POST", "p": r"/entries$", "after": True, "times": 1, "drop": True}]
            btn(p, "加買", ".hl").click()
            time.sleep(2.5)
            a = says(p)
            if any("沒存" in x for x in a):
                btn(p, "加買", ".hl").click()
                time.sleep(1.2)
            return {"說": a, "db": holds(e, "0050")}
        e.do("edge高5 加買斷線", buy, p)

        def stop():
            e.px.rules = []
            n = e.api("POST", "/holdings", {"stock_id": "2412", "shares": 100, "cost": 120, "bought_on": "2026-06-02", "stop": None, "note": ""})["id"]
            e.go(p, "/holdings")
            expand(p, "2412")
            e.api("PUT", f"/holdings/{n}/match", {"shares": 5000, "cost": 125})
            mode(p, "其他")
            typ(p, "停損價（只提醒）", "50", ".hl")
            btn(p, "存停損價", ".hl").click()
            time.sleep(1.3)
            return {"db": holds(e, "2412"), "說": says(p)}
        e.do("edge高7 舊畫面只存停損", stop, p)


# ---- C 明細 ----
def g_ledger(e):
    seed(e, ETF3, holdings_done=True, capital=500000)
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def stop():
                e.go(p, "/holdings")
                expand(p, "0056")
                mode(p, "其他")
                typ(p, "停損價（只提醒）", "36", ".hl")
                btn(p, "存停損價", ".hl").click()
                time.sleep(1.3)
                a = {"訊息": seen(p, ".hl .go p, .hl p.small, .hl [role=status]", True)}
                p.locator(".head1", has_text="0056").first.click()
                time.sleep(0.4)
                e.shot(p, "stop")
                a["持倉列"] = p.locator(".head1", has_text="0056").first.inner_text().replace("\n", " ")
                a["rules"] = [[x["stock_id"], x["lines"]] for x in e.api("GET", "/today")["holding_rules"]]
                return a
            e.do(f"holder高1/中1 停損到了 {size}", stop, p)

            def div():
                e.go(p, "/holdings")
                expand(p, "0050")
                mode(p, "其他")
                typ(p, "配息金額", "3210", ".hl")
                b = btn(p, "加一筆", ".hl")
                b.scroll_into_view_if_needed()
                b.click()
                time.sleep(1.2)
                e.shot(p, "div")
                return {"訊息": seen(p, ".hl .go p, .hl p.small, .hl [role=status]"), "都有": says(p), "已領配息": "已領配息" in p.locator(".hl").inner_text(), "連到個股": p.locator(".hl a[href^='/stock/']").count()}
            e.do(f"holder中1中10中11 配息 {size}", div, p)

            def draft():
                e.go(p, "/holdings")
                add_open(p)
                picker(p, "00919", True)
                typ(p, "股數", "2000", ".addcard")
                p.locator(".metabs a", has_text="部位分析").click()
                time.sleep(1.2)
                p.locator(".metabs a", has_text="持倉").click()
                time.sleep(1.2)
                r = {"加入表單": f(p, "股數", ".addcard").input_value() if p.locator(".addcard").count() else "不見了"}
                if p.locator(".addcard").count():
                    btn(p, "取消", ".addcard").click()
                expand(p, "0050")
                mode(p, "加買")
                typ(p, "買了幾股", "777", ".hl")
                p.locator(".head1", has_text="00878").first.click()
                time.sleep(0.6)
                p.locator(".head1", has_text="0050").first.click()
                time.sleep(0.8)
                r["明細加買"] = [p.locator(".hl input").first.get_attribute("aria-label"), p.locator(".hl input").first.input_value()]
                return r
            e.do(f"holder中3 填一半離開 {size}", draft, p)

    with e.page("phone") as p:
        def undo():
            wipe(e)
            seed(e, [("0056", 3000, 36.5, "2025-12-16"), ("00878", 8000, 21.8, "2026-06-02"), ("0050", 3000, 88.5, "2026-03-05")])
            e.go(p, "/holdings")
            expand(p, "0056")
            mode(p, "賣出")
            typ(p, "賣了幾股", "1000", ".hl")
            btn(p, "收盤價", ".hl").click()
            btn(p, "記下賣出", ".hl").click()
            time.sleep(1.5)
            r = {"賣出訊息": seen(p, ".msg")}
            e.shot(p, "sold")
            if p.get_by_role("button", name="不要").count():
                p.get_by_role("button", name="不要").first.click()
            expand(p, "0056")
            mode(p, "加買")
            typ(p, "買了幾股", "100", ".hl")
            typ(p, "成交價", "35", ".hl")
            btn(p, "加買", ".hl").click()
            time.sleep(1.2)
            p.get_by_role("button", name="刪掉這筆紀錄").first.click()
            time.sleep(0.5)
            p.locator(".n-dialog").get_by_role("button", name="刪掉").click()
            time.sleep(1.5)
            e.shot(p, "undone")
            e.shot(p, "undone-full", True)
            r["db"] = holds(e)
            r["刪完訊息"] = seen(p, ".msg")
            return r
        e.do("holder高3 賣出→加買→刪紀錄", undo, p)

        def nocost():
            wipe(e)
            seed(e, [("0050", 3000, 88.5, "2026-03-05"), ("2317", 1000, None, None), ("006208", 200, 150, "2026-01-05"), ("QQQ", 5, 594.2, "2026-07-01")])
            e.go(p, "/holdings")
            r = {"總計": p.locator(".total").inner_text().replace("\n", " "), "列": [x.replace("\n", " ") for x in p.locator(".head1").all_inner_texts()], "日期": p.locator(".tip").first.inner_text()}
            e.go(p, "/exposure")
            r["部位分析"] = body(p)[:900].replace("\n", " ")
            return r
        e.do("checker中3 沒填均價的湊不起來", nocost, p)


# ---- D 換得快 ----
def g_race(e):
    seed(e, [("2454", 100, 1200, "2026-06-02")])
    with e.page("phone") as p:
        def stock():
            e.go(p, "/stock/2330")
            e.px.rules = [{"p": "^/api/stock/2317", "delay": 3}]
            p.evaluate("history.pushState({}, '', '/stock/2317'); dispatchEvent(new PopStateEvent('popstate', {state: {}}))")
            time.sleep(0.4)
            p.evaluate("history.pushState({}, '', '/stock/2454'); dispatchEvent(new PopStateEvent('popstate', {state: {}}))")
            time.sleep(4.5)
            e.shot(p, "stock")
            return [path(p), body(p)[:200].replace("\n", " ")]
        e.do("edge高6 個股頁快速換兩檔", stock, p)

        def details():
            e.go(p, "/details")
            e.px.rules = [{"p": "^/api/chart/2317", "delay": 3}]
            for t in ("2317", "2454"):
                i = p.locator(".stock .search input").first
                i.click()
                p.keyboard.press("Control+a")
                p.keyboard.type(t, delay=10)
                time.sleep(0.7)
                p.keyboard.press("Enter")
                time.sleep(0.2)
            time.sleep(4.5)
            e.px.rules = []
            return p.locator(".stock").inner_text()[:80].replace("\n", " ")
        e.do("edge高6 策略回測快速換兩檔", details, p)

        def onefail():
            e.px.rules = [{"p": "^/api/portfolios/", **BAD}]
            e.go(p, "/details")
            if p.locator(".prow:not(.static)").count():
                p.locator(".prow:not(.static)").nth(1).click()
                time.sleep(1.2)
            e.shot(p, "details-fail")
            r = [body(p)[:120].replace("\n", " "), len(body(p)), p.get_by_role("button", name="再試一次").count()]
            e.px.rules = []
            return r
        e.do("edge中8 一組走勢讀不到", onefail, p)

        def words():
            out = {}
            for r in ("/holdings", "/details", "/exposure", "/stock/2330", "/screen", "/", "/today", "/paper", "/stock"):
                for k, rule in (("502", BAD), ("斷線", {"drop": True})):
                    e.px.rules = [{"p": "^/api/", **rule}]
                    e.go(p, r, 0.6)
                    out[f"{r} {k}"] = [body(p)[:110].replace("\n", " "), p.get_by_role("button", name="再試一次").count()]
            e.px.rules = []
            return out
        p.evaluate("localStorage.clear()")
        e.do("edge中9 壞掉時的字", words, p)

        def entries():
            e.px.rules = [{"p": "/entries$", **BAD}]
            e.go(p, "/holdings")
            expand(p, "2454")
            time.sleep(3)
            r = p.locator(".hl").inner_text()[:160].replace("\n", " ")
            e.shot(p, "entries-fail")
            e.px.rules = [{"p": "^/api/trades", **BAD}]
            e.go(p, "/holdings")
            r2 = body(p)[-120:].replace("\n", " ")
            e.px.rules = []
            return [r, r2]
        e.do("edge中9 明細、賣出紀錄讀不到", entries, p)


# ---- E 慢、睡著 ----
def g_slow(e):
    seed(e, MIX, holdings_done=True)
    with e.page("phone") as p:
        for r in ("/today", "/holdings", "/paper"):
            e.go(p, r)

        def cached(r):
            e.px.rules = [{"p": "^/api/", "delay": 13}]
            e.go(p, r, 0, idle=False)
            time.sleep(5)
            a = main_text(p, 220)
            e.shot(p, "cached" + r.replace("/", "_"))
            e.px.rules = []
            time.sleep(11)
            return {"5 秒": a, "醒來": main_text(p, 90)}
        for r in ("/today", "/holdings"):
            e.do(f"edge中1 後端 13 秒 {r}", lambda r=r: cached(r), p)

        def vanish():
            e.px.rules = [{"p": "^/api/", "delay": 4, **BAD}]
            e.go(p, "/paper", 0, idle=False)
            time.sleep(3.3)
            a = main_text(p, 60)
            time.sleep(7)
            e.shot(p, "vanish")
            b = main_text(p, 90)
            e.px.rules = []
            return {"等": a, "之後": b}
        e.do("edge中2 醒不來", vanish, p)

        def form():
            e.go(p, "/holdings")
            e.px.rules = [{"p": "^/api/", "delay": 7}]
            e.go(p, "/holdings", 0, idle=False)
            time.sleep(3.5)
            add_open(p)
            f(p, "股數", ".addcard").fill("123")
            f(p, "均價", ".addcard").fill("45.6")
            p.locator(".addcard strong").first.click()
            time.sleep(8)
            e.px.rules = []
            e.shot(p, "form")
            return {"還在": f(p, "股數", ".addcard").input_value() if p.locator(".addcard").count() else "不見了", "上面": main_text(p, 80)}
        e.do("edge中4a/holder中2 醒來時填一半", form, p)

        def away():
            e.go(p, "/holdings")
            if not p.locator(".addcard").count():
                add_open(p)
            f(p, "股數", ".addcard").fill("321")
            p.locator(".addcard strong").first.click()
            p.evaluate("Object.defineProperty(document, 'visibilityState', {value: 'hidden', configurable: true}); document.dispatchEvent(new Event('visibilitychange'))")
            p.context.clock.fast_forward("11:00")
            p.evaluate("Object.defineProperty(document, 'visibilityState', {value: 'visible', configurable: true}); document.dispatchEvent(new Event('visibilitychange'))")
            time.sleep(2)
            return {"還在": f(p, "股數", ".addcard").input_value() if p.locator(".addcard").count() else "不見了", "上面": main_text(p, 80)}
        e.do("edge中4b 離開 11 分鐘", away, p)


# ---- F 設定、紅點 ----
def g_set(e):
    seed(e, MIX, capital=500000)
    with e.page("phone") as p:
        def badge():
            e.go(p, "/today", 1)
            a = p.locator("nav.tabs .badge").all_inner_texts()
            p.get_by_role("button", name="台股都登記完了").click()
            time.sleep(0.3)
            p.get_by_role("button", name="都登記完了", exact=True).click()
            time.sleep(1.5)
            e.shot(p, "badge")
            return [a, p.locator("nav.tabs .badge").all_inner_texts(), p.locator("h1").inner_text()]
        e.do("holder中7/newbie中4 紅點", badge, p)

        def cap():
            e.go(p, "/today", 1)
            p.locator("details.more > summary").click()
            e.px.rules = [{"p": "^/api/settings", "m": "PUT", **BAD}]
            i = p.get_by_label("台股本金")
            i.fill("777000")
            p.keyboard.press("Tab")
            time.sleep(1.5)
            a = [x for x in body(p).split("\n") if "存" in x and ("網站" in x or "裝置" in x)][:3]
            e.px.rules = []
            p.reload()
            time.sleep(3)
            p.locator("details.more > summary").click()
            return {"說": a, "重新整理後": p.get_by_label("台股本金").input_value(), "db": e.api("GET", "/settings")["capital"]}
        e.do("edge中6 本金存失敗再重新整理", cap, p)

        def pnl():
            e.api("PUT", "/settings", {"capital": 500000})
            e.go(p, "/holdings")
            expand(p, "00631L")
            mode(p, "賣出")
            typ(p, "賣了幾股", "100", ".hl")
            btn(p, "收盤價", ".hl").click()
            btn(p, "記下賣出", ".hl").click()
            time.sleep(1.5)
            e.px.rules = [{"p": "^/api/settings", "m": "PUT", **BAD}]
            p.get_by_role("button", name="算進去").click()
            time.sleep(1.8)
            r = [says(p), e.api("GET", "/settings")["capital"]]
            e.px.rules = []
            time.sleep(7)
            return r + [e.api("GET", "/settings")["capital"], says(p)]
        e.do("edge中6 算進本金存失敗", pnl, p)

        def fee():
            out = {}
            for v in ("0.6", "60", "28", "2.8", "10"):
                e.go(p, "/today", 0.4)
                p.locator("details.more > summary").click()
                i = p.get_by_label("手續費折扣")
                i.click()
                p.keyboard.press("Control+a")
                p.keyboard.type(v, delay=30)
                p.keyboard.press("Tab")
                time.sleep(1.3)
                out[v] = [i.input_value(), e.api("GET", "/settings").get("fee_discount")]
            return out
        e.do("edge中7 手續費折扣", fee, p)

        def two():
            """checker 中1、中2：同一檔兩頁"""
            e.api("PUT", "/settings", {"fee_discount": 0.6})
            e.go(p, "/today", 0.6)
            p.locator("details.more > summary").click()
            t = [x for x in p.locator("details.more").inner_text().split("\n") if "收盤 " in x][:4]
            e.go(p, "/holdings")
            return {"今天更多": t, "持倉": [x.replace("\n", " ") for x in p.locator(".head1").all_inner_texts()]}
        e.do("checker中2/design M5 兩頁報酬率", two, p)

        def reg():
            e.api("PUT", "/settings", {"holdings_done": False})
            e.go(p, "/today", 1)
            p.get_by_role("button", name="照券商庫存登記").click()
            time.sleep(1.3)
            return [path(p), p.locator(".addcard").count(), p.locator(".addcard .picker input").input_value() if p.locator(".addcard").count() else ""]
        e.do("照券商庫存登記", reg, p)


# ---- G 模擬帳戶 ----
def g_paper(e):
    def diff(d):
        for i, a in enumerate(d["accounts"]):
            if a["id"] == "half":
                a["same_as"] = None
        return d
    for size in ("phone", "small", "desktop"):
        with e.page(size) as p:
            def blank():
                e.px.rules = [{"p": "^/api/paper$", "m": "GET", "fn": diff}]
                e.go(p, "/paper", 1)
                e.shot(p, "diff")
                e.px.rules = []
                return [len(body(p)), body(p)[:60].replace("\n", " ")]
            e.do(f"edge高2/newbie高3/design H1 同持股是空的 {size}", blank, p)

            def setup():
                e.go(p, "/paper", 0.8)
                p.get_by_role("button", name="改開始日期或本金").click()
                time.sleep(0.5)
                e.shot(p, "setup")
                r = {}
                for n in ("用這個設定重新開始", "取消"):
                    b = p.get_by_role("button", name=n).bounding_box()
                    r[n] = [round(b["x"]), round(b["x"] + b["width"]), "在畫面內" if b["x"] + b["width"] <= p.viewport_size["width"] else "畫面外"]
                btn(p, "取消").click(timeout=3000)
                return r
            e.do(f"edge高3/newbie高2/design H2 改開始日期 {size}", setup, p)

            def plans():
                e.go(p, "/paper", 0.8)
                p.get_by_text("看一個帳戶的持股").first.click()
                time.sleep(0.4)
                p.locator(".plans").first.scroll_into_view_if_needed()
                e.shot(p, "plans")
                return p.evaluate("""() => [...document.querySelectorAll('.plans button')].map(x => { const b = x.getBoundingClientRect(); return Math.round(Math.max(...[...x.children].map(c => { const r = document.createRange(); r.selectNodeContents(c); return r.getBoundingClientRect().right; })) - b.right); })""")
            e.do(f"design M12 帳戶按鈕字超出幾 px {size}", plans, p)


def g_real(e):
    e.api("PUT", "/paper", {"capital": 1000000, "start_on": "2026-08-03"})
    r = subprocess.run([sys.executable, "-c", "from twswing.web import daily, db\ne=db.get_engine()\nerr=[]\ndaily.compute_and_store(e,'2026-09-30',errors=err)\nprint(err)"],
                       cwd=str(SITE), env={**os.environ, "DATABASE_URL": f"sqlite:///{e.db}"}, capture_output=True, text=True, timeout=240)
    e.rec("算到 9/30", out=r.stdout[-200:], err=r.stderr[-200:])
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def go():
                e.go(p, "/paper", 1.3)
                e.shot(p, "real")
                for s in p.locator("main details > summary").all():
                    s.click()
                    time.sleep(0.2)
                t = body(p)
                e.shot(p, "real-full", True)
                return {"字數": len(t), "舊程式": "舊程式" in t, "補算": [x for x in t.split("\n") if "補算" in x][:2]}
            e.do(f"checker高1/中9 真的積極 {size}", go, p)


# ---- H 自選 ----
def g_watch(e):
    base = [{"name": "我的自選", "ids": ["2330", "2317"]}]
    with e.page("phone") as p:
        def over():
            e.api("PUT", "/watchlists", {"lists": base})
            e.go(p, "/stock/2412")
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2317", "0050", "0056"]}, {"name": "電腦新增的組", "ids": ["2454"]}]})
            p.locator("button.star").first.click()
            time.sleep(1.2)
            return e.api("GET", "/watchlists")
        e.do("edge中5 舊畫面點 ☆", over, p)

        def fail():
            e.px.rules = [{"p": "^/api/watchlists", **BAD}]
            e.go(p, "/stock")
            a = body(p)[:120].replace("\n", " ")
            e.go(p, "/screen?p=watch")
            b = body(p)[:260].replace("\n", " ")
            e.go(p, "/stock/2412")
            p.locator("button.star").first.click()
            time.sleep(1)
            c = says(p)
            e.px.rules = []
            return [a, b, c]
        e.do("edge中5 自選讀不到", fail, p)

        def early():
            e.px.rules = [{"p": "^/api/watchlists", "m": "GET", "delay": 3}]
            e.go(p, "/screen", 0.2, idle=False)
            p.locator(".st .cellbtn").first.click(timeout=8000)
            time.sleep(5)
            e.px.rules = []
            return [says(p), e.api("GET", "/watchlists")]
        e.do("edge中5 還沒載入就按 ☆", early, p)

        def many():
            e.api("PUT", "/watchlists", {"lists": [{"name": n, "ids": ["2330"]} for n in ("我的自選", "電腦新增的長名字組", "高股息觀察名單", "半導體設備")]})
            e.go(p, "/screen?p=watch")
            e.shot(p, "many")
            r = [body(p)[:120].replace("\n", " ")]
            p.locator("main .n-tabs-tab", has_text="半導體設備").first.click(timeout=3000)
            time.sleep(0.6)
            e.shot(p, "many-last")
            return r
        e.do("自選 4 組", many, p)


# ---- I 選股、市場、圖 ----
TABLES = """() => [...document.querySelectorAll('.st')].map((e) => ({ 表: (e.closest('.card, .sec')?.querySelector('h3')?.innerText || '').slice(0, 16), 寬: e.scrollWidth, 框: e.clientWidth, 藏列: e.scrollHeight - e.clientHeight, 首欄固定: getComputedStyle(e.querySelector('td') || e).position === 'sticky',
  排序欄右緣: (() => { const t = [...e.querySelectorAll('th')].find(x => /[↓↑]/.test(x.innerText)); return t ? Math.round(t.getBoundingClientRect().right - e.getBoundingClientRect().left) : null; })(), 淡: getComputedStyle(e).maskImage !== 'none' && getComputedStyle(e).maskImage !== '' }))"""
TABON = """() => { const a = document.querySelector('main .n-tabs-tab--active, .metabs .on'); if (!a) return null; const r = a.getBoundingClientRect(); return [a.innerText, Math.round(r.left), Math.round(r.right), r.left >= 0 && r.right <= innerWidth ? '看得到' : '畫面外']; }"""


def g_screen(e):
    def rows(p, n=4):
        return [x.replace("\n", " ").replace("\t", "|")[:80] for x in p.locator(".st tbody tr").all_inner_texts()[:n]]
    with e.page("phone") as p:
        def pick():
            e.go(p, "/screen")
            p.locator(".fq").click()
            p.keyboard.type("台積電")
            time.sleep(0.5)
            p.locator(".n-base-select-option").first.click()
            p.keyboard.press("Escape")
            time.sleep(0.3)
            tab(p, "強勢股")
            e.shot(p, "pick-strong")
            return [p.locator(".count").inner_text(), rows(p, 2)]
        e.do("newbie中5 選台積電再切強勢股", pick, p)

        def count():
            e.go(p, "/screen?p=strong")
            a = p.locator(".count").inner_text()
            tab(p, "自選")
            tab(p, "強勢股")
            b = p.locator(".count").inner_text()
            tab(p, "跌深")
            e.shot(p, "weak")
            return {"強勢股": a, "看過自選": b, "跌深": rows(p)}
        e.do("checker中8/edge低1 跌深、自選後檔數", count, p)

        def small():
            e.go(p, "/screen?p=watch")
            e.shot(p, "watch-full", True)
            e.go(p, "/screen?p=strong")
            e.shot(p, "strong-full", True)
            return p.evaluate("""() => { let n = 0; const t = document.createTreeWalker(document.querySelector('main'), 4); while (t.nextNode()) { const e = t.currentNode.parentElement; if (!e.offsetParent || e.closest('.st') || e.closest('details:not([open]) > :not(summary)')) continue; if (parseFloat(getComputedStyle(e).fontSize) <= 13.9) n += t.currentNode.data.trim().length; } return n; }""")
        e.do("newbie中7 選股小字數", small, p)

        def tabs():
            out = {}
            for u in ("/?tab=us", "/?tab=mv", "/screen?p=spike", "/screen?p=trust", "/details", "/exposure"):
                e.go(p, u, 0.7)
                out[u] = p.evaluate(TABON)
                if u in ("/details", "/?tab=mv"):
                    e.shot(p, "tab" + re.sub(r"\W", "_", u))
            for u in ("/stock/2330", "/stock"):
                e.go(p, u, 0.7)
                out["導覽 " + u] = p.locator("nav.tabs a.on").all_inner_texts()
            e.shot(p, "nav-stock")
            return out
        e.do("design M3 M4 分頁、導覽亮哪個", tabs, p)

        def tables():
            out = {}
            for t in ("sec", "fl", "mv", "rev"):
                e.go(p, f"/?tab={t}", 0.5)
                out[t] = p.evaluate(TABLES)
            e.shot(p, "rev")
            e.go(p, "/?tab=sec")
            e.shot(p, "sec")
            return out
        e.do("design M1 M2 表格 phone", tables, p)

        def chart():
            e.go(p, "/stock/2330", 0.8)
            t = p.evaluate("""() => { const x = [...document.querySelectorAll('.lb svg')][0]; const b = [...x.querySelectorAll('text')].filter(t => /\\d+\\/\\d+/.test(t.textContent)).map(t => t.getBoundingClientRect()); let o = 0; for (let i = 1; i < b.length; i++) if (b[i].left < b[i - 1].right) o++; return [b.length, o]; }""")
            b = p.locator(".lb svg").first.bounding_box()
            p.touchscreen.tap(b["x"] + b["width"] * 0.6, b["y"] + b["height"] / 2)
            time.sleep(0.4)
            e.shot(p, "tap")
            return {"日期刻度數、疊到": t, "點圖": p.locator(".lb .tip").all_inner_texts()}
        e.do("design M10 M11 圖 phone", chart, p)

        def tap():
            out = {}
            for u in ("/today", "/holdings", "/exposure", "/stock", "/stock/2330", "/screen", "/paper"):
                e.go(p, u, 0.6)
                out[u] = p.evaluate("""() => [...document.querySelectorAll('main button, main summary')].filter(e => e.offsetParent).map(e => { e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2; let u = 0, d = 0;
                  while (u < 40 && e.contains(document.elementFromPoint(x, y - u - 1))) u++; while (d < 40 && e.contains(document.elementFromPoint(x, y + d + 1))) d++; return [e.innerText.trim().slice(0, 10), u + d + 1]; }).filter(x => x[1] < 38 && x[0]).slice(0, 8)""")
            return out
        e.do("design M15 可按高度不到 38", tap, p)

    with e.page("desktop") as p:
        def d():
            out = {}
            e.go(p, "/screen")
            th = p.locator(".st th", has_text="距 200 日線")
            for k in (1, 2):
                th.click()
                time.sleep(0.4)
                i = p.evaluate("() => [...document.querySelectorAll('.st th')].findIndex(e => e.innerText.includes('距 200 日線'))")
                out[f"距200 點{k}次"] = p.evaluate("(i) => [...document.querySelectorAll('.st tbody tr')].slice(0, 4).map(r => r.children[i].innerText)", i)
            out["欄名"] = [x for x in p.locator(".st th").all_inner_texts() if "成交" in x]
            out["最右欄淡"] = p.evaluate(TABLES)[0]
            e.shot(p, "table")
            e.go(p, "/stock/2330")
            p.locator(".morebox summary").first.click()
            time.sleep(0.6)
            out["同產業欄名"] = [x for x in p.locator(".st th").all_inner_texts() if "成交" in x]
            return out
        e.do("checker中7 中4/design M7 選股表", d, p)

        def tb():
            out = {}
            for t in ("sec", "fl", "mv", "rev"):
                e.go(p, f"/?tab={t}", 0.5)
                out[t] = [[x["表"], x["藏列"]] for x in p.evaluate(TABLES) if x["藏列"] > 4]
            e.go(p, "/?tab=sec")
            e.shot(p, "sec")
            return out
        e.do("design M2 藏列 desktop", tb, p)

        def qqq():
            e.go(p, "/?tab=us")
            a = [x for x in body(p).split("\n") if "200 日線" in x][:3]
            t = e.api("GET", "/today")
            s = e.api("GET", "/screener")
            i, j = s["cols"].index("id"), s["cols"].index("d200")
            return {"市場頁": a, "今天頁": t["us"]["rule"]["line"], "00631L d200": [r[j] for r in s["data"] if r[i] == "00631L"], "detail 有 light_text": "light_text" in (t.get("detail") or {}), "外層": t.get("light_text")}
        e.do("checker中5 中6/newbie中8 QQQ、00631L、燈號", qqq, p)

        def det():
            e.go(p, "/details?stock=00631L", 1.5)
            p.locator(".stock").first.scroll_into_view_if_needed()
            time.sleep(0.6)
            e.shot(p, "chart-00631L")
            b = e.api("GET", "/chart/00631L")["bars"]
            r = {"最高": max(x["high"] for x in b if x["high"]), "最後": b[-1]["close"]}
            e.go(p, "/details", 1)
            e.shot(p, "details")
            r["標題對數字"] = p.evaluate("""() => [...document.querySelectorAll('.legend')].map(L => { const P = L.parentElement.querySelector('.prow:not(.wide)'); const f = e => [...e.children].map(x => Math.round(x.getBoundingClientRect().right)); return P ? [f(L), f(P)] : null; })""")
            q = p.locator(".ports .prow, .prow:not(.static)").nth(1)
            q.click()
            time.sleep(1.5)
            r["點一組後"] = p.evaluate("() => { const d = document.querySelector('.detail, canvas'); return d ? [Math.round(d.getBoundingClientRect().top), innerHeight] : null; }")
            return r
        e.do("checker高2/design M9/newbie低8 策略回測", det, p)

    with e.page("wide") as p:
        def w():
            e.go(p, "/today", 0.8)
            a = p.evaluate("() => [getComputedStyle(document.documentElement).fontSize, getComputedStyle(document.querySelector('main h1')).fontSize]")
            e.shot(p, "wide-today")
            e.go(p, "/screen", 0.8)
            e.shot(p, "wide-screen")
            return a
        e.do("design M8 1920 字", w, p)


# ---- J 部位分析、文字 ----
FORBID = ["待你確認", "等你回來", "燈號", "新買點", "規則版本", "research/us", "UTC", "我的操作", "今天不要買", "帳本切換日", "（B1）", "GitHub", "正二", "未實現損益", "損益 %", "網站新的卡片", "我的錢"]


def g_text(e):
    seed(e, ETF3, holdings_done=True)
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def exp():
                e.go(p, "/exposure", 1)
                e.shot(p, "exposure")
                e.shot(p, "exposure-full", True)
                t = body(p)
                return {"產業卡": "錢分在哪些產業" in t, "占台股部位": [x for x in t.split("\n") if "占台股部位" in x], "表": p.locator(".st th").all_inner_texts(), "開頭": t[:220].replace("\n", " ")}
            e.do(f"holder中8中9 部位分析只有 ETF {size}", exp, p)

            def words():
                out = {}
                for r in ("/", "/?tab=br", "/?tab=about", "/screen", "/stock/2330", "/stock/00631L", "/today", "/holdings", "/paper", "/exposure", "/details"):
                    e.go(p, r, 0.7)
                    e.shot(p, "page" + re.sub(r"\W", "_", r))
                    p.evaluate("document.querySelectorAll('main details').forEach(d => { d.open = true; })")
                    if r == "/today":
                        p.get_by_label("今天要投入多少錢").fill("50000")
                    time.sleep(0.5)
                    t = body(p)
                    out[r] = {"字數": len(t), "還有": {w: [x[:70] for x in t.split("\n") if w in x][:2] for w in FORBID if w in t}}
                return out
            e.do(f"newbie中6/checker中10/design M14 文字 {size}", words, p)

    with e.page("desktop") as p:
        def thru():
            e.api("POST", "/holdings", {"stock_id": "00631L", "shares": 2000, "cost": 20.5, "bought_on": "2026-05-12", "stop": None, "note": ""})
            e.api("POST", "/holdings", {"stock_id": "2330", "shares": 60, "cost": 1480, "bought_on": "2026-06-01", "stop": None, "note": ""})
            e.go(p, "/exposure", 1.2)
            e.shot(p, "thru")
            return p.evaluate("""() => { const r = document.querySelector('.thrubar'); if (!r) return '沒有'; return [r.innerText, [...r.querySelectorAll('*')].filter(x => x.scrollWidth > x.clientWidth + 1 && x.clientWidth).map(x => x.innerText + ' ' + x.clientWidth + '/' + x.scrollWidth)]; }""") if p.locator(".thrubar").count() else body(p)[200:700]
        e.do("design M13/checker低4 拆開 ETF", thru, p)

        def lose():
            """checker 中1（刻意不改）"""
            e.go(p, "/holdings")
            row = p.locator(".head1", has_text="00631L").first.inner_text().replace("\n", " ")
            expand(p, "00631L")
            mode(p, "賣出")
            btn(p, "全部", ".hl").click()
            btn(p, "收盤價", ".hl").click()
            btn(p, "記下賣出", ".hl").click()
            time.sleep(1.5)
            return [row, says(p)]
        e.do("checker中1 賣出賺賠", lose, p)


if __name__ == "__main__":
    run_all([(g_screen, "scr", OK), (g_text, "text", OK), (g_real, "real", OK), (g_slow, "slow", OK), (g_input, "input", OK), (g_name, "name", OK), (g_ledger, "led", OK), (g_race, "race", OK),
         (g_set, "set", OK), (g_lost, "lost", OK), (g_paper, "paper", OK), (g_watch, "watch", OK)])
