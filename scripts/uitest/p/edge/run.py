"""edge 第三輪：確認、反證、補幾個沒走到的。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit import main_text, run_all

OK = "2026-12-16 21:30:00"
HTML502 = {"status": 502, "ctype": "text/html", "body": b"<html>Bad Gateway</html>"}


def seed(e, rows=(("0050", 3000, 60), ("00631L", 1000, 21.5), ("2330", 50, 1000))):
    for s, n, c in rows:
        e.api("POST", "/holdings", {"stock_id": s, "shares": n, "cost": c, "bought_on": "2026-11-02", "stop": None, "note": ""})


def hold(e, sid=None):
    return [{k: h.get(k) for k in ("id", "stock_id", "shares", "cost", "stop")} for h in e.api("GET", "/holdings") if sid in (None, h["stock_id"])]


def msgtext(p):
    return " ".join(p.locator(".msg, .hl .error, .hl [role=status]").all_inner_texts())


OVER = """() => ({iw: innerWidth, sw: document.documentElement.scrollWidth, bodyOverflow: getComputedStyle(document.body).overflowX + '/' + getComputedStyle(document.documentElement).overflowX, out: [...document.querySelectorAll('main *')].filter(e => { const r = e.getBoundingClientRect();
  return r.width && e.offsetParent && (r.right > innerWidth + 1 || r.left < -1) && !e.closest('.st,.metabs,.n-tabs,.plans,table,svg'); }).map(e => e.tagName + '.' + String(e.className?.baseVal ?? e.className).slice(0, 40) + ' ' + Math.round(e.getBoundingClientRect().right) + ' ' + (e.innerText || '').slice(0, 20)).slice(0, 8)})"""


def paper(e):
    for s in ("small", "phone", "tablet", "desktop"):
        with e.page(s) as p:
            def setup():
                e.go(p, "/paper")
                p.get_by_role("button", name="改開始日期或本金").click()
                p.wait_for_timeout(400)
                b = p.get_by_role("button", name="用這個設定重新開始").bounding_box()
                c = p.get_by_role("button", name="取消").bounding_box()
                e.shot(p, "setup")
                p.evaluate("scrollTo(400, 0)")
                p.wait_for_timeout(200)
                x = p.evaluate("scrollX")
                e.shot(p, "setup-scrolled")
                return {"重新開始": b, "取消": c, "能往右捲": x, **p.evaluate(OVER)}
            e.do(f"改開始日期或本金 {s}", setup, p)
    with e.page("desktop") as p:
        def restart():
            e.go(p, "/paper")
            p.get_by_role("button", name="改開始日期或本金").click()
            c = p.get_by_label("本金", exact=True)
            c.click(); c.fill("2,000,000"); c.press("Tab")
            out = []
            for k in range(2):
                e.px.rules = [{"p": "^/api/paper$", "m": "PUT", "after": True, **HTML502}] if k == 0 else []
                p.get_by_role("button", name="用這個設定重新開始").click()
                p.wait_for_timeout(500)
                p.locator(".n-dialog").get_by_role("button", name="重新開始", exact=True).click()
                p.wait_for_timeout(1500)
                out.append({"畫面": p.locator(".status").inner_text()[-160:], "設定": e.api("GET", "/paper")["config"]})
                e.shot(p, f"restart-{k}")
            return out
        e.do("重新開始：第一次後端存好但回 502，再按一次", restart, p)


def comma(e):
    seed(e)
    with e.page("desktop") as p:
        for lab, v in (("均價", "1,050"), ("股數", "17,280"), ("均價", "1,234.5")):
            def match(lab=lab, v=v):
                e.go(p, "/holdings")
                p.locator(".list .head1", has_text="2330").first.click()
                p.wait_for_timeout(900)
                p.locator(".hl").get_by_label(lab).click()
                p.keyboard.type(v, delay=40)
                e.shot(p, f"type-{lab}-{v}")
                p.keyboard.press("Enter")
                p.wait_for_timeout(1000)
                r = {"說": msgtext(p), "db": hold(e, "2330")}
                e.shot(p, f"typed-{lab}-{v}")
                return r
            e.do(f"電腦鍵盤一個字一個字打：{lab} {v} 按 Enter", match, p)

        def add():
            e.go(p, "/holdings")
            p.get_by_role("button", name="加入一檔").click()
            p.locator(".addcard .picker input").click()
            p.keyboard.type("2454", delay=40)
            p.wait_for_timeout(800)
            p.locator(".n-base-select-option", has_text="2454").first.click()
            p.locator(".addcard").get_by_label("股數").click()
            p.keyboard.type("1,500", delay=40)
            p.keyboard.press("Tab")
            p.keyboard.type("1,234", delay=40)
            e.shot(p, "add-typed")
            a = [p.locator(".addcard").get_by_label(x).input_value() for x in ("股數", "均價")]
            p.get_by_role("button", name="加入", exact=True).click()
            p.wait_for_timeout(1000)
            b = [p.locator(".addcard").get_by_label(x).input_value() for x in ("股數", "均價")] if p.locator(".addcard").count() else None
            e.shot(p, "add-typed-after")
            return {"按之前": a, "按之後": b, "說": msgtext(p), "db": hold(e, "2454")}
        e.do("加入一檔：股數打 1,500、均價打 1,234", add, p)

        def sell():
            h = hold(e, "0050")[0]
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="0050").first.click()
            p.wait_for_timeout(900)
            hl = p.locator(".hl")
            hl.get_by_text("賣出", exact=True).first.click()
            hl.get_by_label("賣了幾股").click(); p.keyboard.type("1,000", delay=40)
            hl.get_by_label("成交價").click(); p.keyboard.type("86.5", delay=40)
            hl.get_by_role("button", name="記下賣出").click()
            p.wait_for_timeout(1000)
            e.shot(p, "sell-typed")
            return {"說": msgtext(p), "前": h, "後": hold(e, "0050")}
        e.do("賣出：打 1,000 股", sell, p)

        def budget():
            e.go(p, "/today")
            b = p.get_by_label("今天要投入多少錢")
            b.click(); p.keyboard.type("50,000", delay=40)
            p.wait_for_timeout(300)
            e.shot(p, "budget-typed")
            a = p.locator(".invest .opt").all_inner_texts()
            p.keyboard.press("Tab"); p.wait_for_timeout(300)
            return {"打完時": a, "離開後": b.input_value(), "分法": p.locator(".invest .opt").all_inner_texts()}
        e.do("今天投入：鍵盤打 50,000", budget, p)


def misc(e):
    seed(e)
    e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330"]}]})
    with e.page("phone") as p:
        def early():
            e.px.rules = [{"p": "^/api/watchlists", "m": "GET", "delay": 5}]
            e.px.log.clear()
            e.go(p, "/stock/2412", 0, idle=False)
            p.locator(".star").wait_for()
            t0 = time.time()
            p.locator(".star").click()
            seen = []
            for _ in range(16):
                p.wait_for_timeout(500)
                x = p.locator("[class*=n-message__]").all_inner_texts()
                if x:
                    seen.append([round(time.time() - t0, 1), x[-1]])
            e.shot(p, "star-early")
            e.px.rules = []
            return {"提示": seen[:2] + seen[-1:], "PUT": [x for x in e.px.log if x["m"] == "PUT" and "watch" in x["p"]], "按的時間": round(t0, 1), "星": p.locator(".star").inner_text()}
        e.do("自選還沒載入就按 ☆（看 8 秒）", early, p)

        def pick():
            e.go(p, "/details")
            e.px.rules = [{"p": "^/api/portfolios/", **HTML502}]
            p.locator(".prow").nth(2).click()
            p.wait_for_timeout(900)
            e.shot(p, "details-pick-fail")
            e.px.rules = []
            return main_text(p, 200)
        e.do("策略回測：點一組看走勢，那一個請求失敗", pick, p)

        def vanish():
            e.go(p, "/holdings")
            e.px.rules = [{"p": "^/api/", "delay": 4, **HTML502}]
            e.go(p, "/holdings", 0, idle=False)
            out = []
            for _ in range(5):
                p.wait_for_timeout(2700)
                out.append(main_text(p, 100))
            e.shot(p, "holdings-vanish")
            e.px.rules = []
            return out
        e.do("持倉頁：後端醒不來（每個請求 4 秒後 502）", vanish, p)

        def slowsave():
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="2330").first.click()
            p.wait_for_timeout(900)
            p.locator(".hl").get_by_label("股數").fill("70")
            e.px.rules = [{"p": "/match$", "m": "PUT", "delay": 6}]
            p.locator(".hl").get_by_role("button", name="存", exact=True).click()
            p.wait_for_timeout(1500)
            e.shot(p, "slowsave")
            p.locator("nav.tabs a", has_text="市場").click()
            p.wait_for_timeout(800)
            p.locator("nav.tabs a", has_text="我的").click()
            p.locator(".metabs a", has_text="持倉").click()
            p.wait_for_timeout(1500)
            a = p.locator(".list .head1", has_text="2330").first.inner_text()
            p.wait_for_timeout(5000)
            e.px.rules = []
            return {"切回來": a, "再等 5 秒": p.locator(".list .head1", has_text="2330").first.inner_text(), "db": hold(e, "2330")}
        e.do("存檔很慢，等不及切走再切回來", slowsave, p)

        def trades():
            h = hold(e, "0050")[0]["id"]
            e.api("POST", f"/holdings/{h}/sell", {"shares": 100, "price": 86})
            e.px.rules = [{"p": "^/api/trades", "status": 500}]
            e.go(p, "/holdings")
            r = "賣出紀錄" in p.locator("main").inner_text()
            e.shot(p, "trades-fail", True)
            e.px.rules = []
            return {"有賣出紀錄這段": r, "有沒有提到讀不到": "讀不到" in p.locator("main").inner_text()}
        e.do("賣出紀錄讀不到", trades, p)


def opened(e):
    seed(e, (("0050", 17280, 60.25), ("00631L", 123456, 20.5), ("2330", 50, 1000), ("QQQ", 12, 500)))
    for s in ("small", "phone", "tablet"):
        with e.page(s) as p:
            for r in ("/", "/?tab=ch", "/?tab=sec", "/?tab=rev", "/screen?p=watch", "/stock/0050", "/stock/2330", "/today", "/holdings", "/paper", "/exposure", "/details"):
                def look(r=r):
                    e.go(p, r, 0.3)
                    p.evaluate("document.querySelectorAll('main details').forEach(d => d.open = true)")
                    if r == "/holdings":
                        p.locator(".list .head1").nth(1).click()
                    if r == "/today":
                        p.get_by_role("button", name="10 萬", exact=True).click()
                    p.wait_for_timeout(600)
                    p.evaluate("document.querySelectorAll('main details').forEach(d => d.open = true)")
                    o = p.evaluate(OVER)
                    return o if o["out"] or o["sw"] > o["iw"] else "ok"
                e.do(f"全部展開 {s} {r}", look, p)


def evening(e):
    seed(e)
    f = e.api("GET", "/freshness")
    with e.page("phone") as p:
        def t():
            out = {"應該要有": f["expected"]}
            for r in ("/", "/today", "/paper", "/exposure"):
                e.go(p, r)
                out[r] = p.locator(".stale-line").all_inner_texts() or [x for x in p.locator("main").inner_text().split("\n") if "資料到" in x]
            return out
        e.do("晚上 8～10 點之間各頁的說法", t, p)


run_all([(paper, "paper", OK), (comma, "comma", OK), (misc, "misc", OK), (opened, "opened", OK), (evening, "eve", "2026-12-17 20:30:00")])
