"""edge 第二輪：把第一輪可疑的地方再走一次。"""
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
    return " ".join(p.locator(".msg, .hl .error, .hl [role=status], .n-message").all_inner_texts())


def path(p):
    return p.evaluate("location.pathname + location.search + location.hash")


def slow(e):
    seed(e)
    with e.page("phone") as p:
        for r in ("/today", "/holdings", "/paper"):
            e.go(p, r)
        for r in ("/today", "/holdings", "/paper"):
            def cached(r=r):
                e.px.rules = [{"p": "^/api/", "delay": 14}]
                e.go(p, r, 0, idle=False)
                out = {}
                for t in (4, 10):
                    time.sleep(t - (0 if t == 4 else 4))
                    out[f"{t} 秒"] = main_text(p, 170)
                    e.shot(p, f"cached{r.replace('/', '_')}-{t}s")
                e.px.rules = []
                time.sleep(6)
                return out
            e.do(f"存過上次的數字、後端要 14 秒 {r}", cached, p)

        def vanish():
            e.px.rules = [{"p": "^/api/", "delay": 5, **HTML502}]
            e.go(p, "/paper", 0, idle=False)
            time.sleep(3.6)
            a = main_text(p, 110)
            time.sleep(6)
            b = main_text(p, 110)
            e.shot(p, "vanish")
            e.px.rules = []
            return {"等待中": a, "全部失敗之後": b}
        e.do("醒不來（5 秒後 502）：提示列會不會自己消失", vanish, p)

        def form(blur):
            e.go(p, "/today")
            e.px.rules = [{"p": "^/api/", "delay": 5}]
            e.go(p, "/holdings", 0, idle=False)
            time.sleep(3)
            p.get_by_role("button", name="加入一檔").click()
            p.get_by_label("股數").first.fill("123")
            p.get_by_label("均價").first.fill("45.6")
            if blur:
                p.locator(".addcard strong").first.click()
            e.shot(p, f"form-{blur}-1")
            n = []
            for _ in range(10):
                time.sleep(2)
                n.append(p.locator(".addcard").count())
            e.px.rules = []
            e.shot(p, f"form-{blur}-2")
            return {"表單還在": n, "文字": main_text(p, 150)}
        e.do("醒來時表單填一半、游標在欄位裡", lambda: form(False), p)
        e.do("醒來時表單填一半、收起鍵盤", lambda: form(True), p)

        def background(blur):
            e.go(p, "/holdings")
            p.get_by_role("button", name="加入一檔").click()
            p.locator(".addcard .picker input").fill("0056")
            p.get_by_label("股數").first.fill("123")
            p.locator(".addcard strong").first.click() if blur else None
            p.evaluate("Object.defineProperty(document, 'visibilityState', {value: 'hidden', configurable: true}); document.dispatchEvent(new Event('visibilitychange'))")
            p.context.clock.fast_forward("11:00")
            p.evaluate("Object.defineProperty(document, 'visibilityState', {value: 'visible', configurable: true}); document.dispatchEvent(new Event('visibilitychange'))")
            time.sleep(2)
            e.shot(p, f"background-{blur}")
            return {"表單還在": p.locator(".addcard").count(), "文字": main_text(p, 120)}
        e.do("表單填一半，切去看券商 App 11 分鐘再回來（鍵盤收起）", lambda: background(True), p)
        e.do("同上，游標還在欄位", lambda: background(False), p)


def saves(e):
    seed(e)
    with e.page("phone") as p:
        def comma():
            e.go(p, "/holdings")
            p.get_by_role("button", name="加入一檔").click()
            p.locator(".addcard .picker input").fill("2454")
            time.sleep(0.8)
            p.locator(".n-base-select-option", has_text="2454").first.click()
            p.locator(".addcard").get_by_label("股數").fill("10")
            b = p.locator(".addcard").get_by_label("均價")
            b.click()
            p.keyboard.insert_text("1,234.5")
            e.shot(p, "comma-1")
            p.get_by_role("button", name="加入", exact=True).click()
            time.sleep(1.2)
            e.shot(p, "comma-2", True)
            return {"說": msgtext(p), "db": hold(e, "2454")}
        e.do("加入一檔：均價貼上 1,234.5 直接按加入", comma, p)

        def comma2():
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="2330").first.click()
            time.sleep(1)
            b = p.locator(".hl").get_by_label("均價")
            b.click()
            p.keyboard.insert_text("1,050")
            e.shot(p, "comma-match-1")
            p.locator(".hl").get_by_role("button", name="存", exact=True).click()
            time.sleep(1.2)
            e.shot(p, "comma-match-2")
            return {"說": msgtext(p), "db": hold(e, "2330")}
        e.do("改股數均價：均價貼上 1,050 按存", comma2, p)

        def comma3():
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="0050").first.click()
            time.sleep(1)
            b = p.locator(".hl").get_by_label("股數")
            b.click()
            p.keyboard.insert_text("17,280")
            p.locator(".hl").get_by_role("button", name="存", exact=True).click()
            time.sleep(1.2)
            e.shot(p, "comma-match-3")
            return {"說": msgtext(p), "db": hold(e, "0050")}
        e.do("改股數均價：股數貼上 17,280 按存", comma3, p)

        def sell2():
            h = hold(e, "00631L")[0]["id"]
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="00631L").first.click()
            time.sleep(1)
            hl = p.locator(".hl")
            for k in (1, 2):
                hl.get_by_text("賣出", exact=True).first.click()
                hl.get_by_label("賣了幾股").fill("300")
                hl.get_by_role("button", name="收盤價").click()
                e.px.rules = [{"p": f"^/api/holdings/{h}/entries$", "m": "GET", **HTML502}] if k == 1 else []
                hl.get_by_role("button", name="記下賣出").click()
                time.sleep(1.5)
                if k == 1:
                    first = msgtext(p)
                    e.shot(p, "sell-lie")
            e.shot(p, "sell-twice", True)
            return {"第一次": first, "第二次": msgtext(p), "db": hold(e, "00631L"), "賣出紀錄": [(t["shares"], t["price"]) for t in e.api("GET", "/trades")]}
        e.do("賣 300 股：第一次說沒存成功，照著再按一次", sell2, p)

        def dlg():
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="00631L").first.click()
            time.sleep(1)
            hl = p.locator(".hl")
            hl.get_by_text("賣出", exact=True).first.click()
            hl.get_by_label("賣了幾股").fill("10")
            hl.get_by_label("成交價").fill("40")
            hl.get_by_role("button", name="記下賣出").dblclick()
            time.sleep(0.6)
            n = p.locator(".n-dialog").count()
            e.shot(p, "dlg2")
            return {"對話框數": n}
        e.do("成交價差很多時連點兩下記下賣出", dlg, p)

        def leave():
            e.api("PUT", "/settings", {"capital": 500000})
            e.go(p, "/today")
            p.locator("details.more > summary").click()
            c = p.get_by_label("台股本金")
            c.fill("888000")
            c.press("Tab")
            time.sleep(0.3)
            p.reload()
            time.sleep(2)
            p.locator("details.more > summary").click()
            return {"重新整理後": p.get_by_label("台股本金").input_value(), "網站": e.api("GET", "/settings")["capital"]}
        e.do("改本金後馬上重新整理（一切正常時）", leave, p)

        def done():
            e.go(p, "/today")
            e.px.rules = [{"p": "^/api/settings", "m": "PUT", **HTML502}]
            p.get_by_role("button", name="台股都登記完了").click()
            time.sleep(0.4)
            p.get_by_role("button", name="都登記完了", exact=True).click()
            time.sleep(1.8)
            a = main_text(p, 130)
            e.shot(p, "done-1")
            e.px.rules = []
            e.go(p, "/today")
            e.shot(p, "done-2")
            return {"按完": a, "重新整理": main_text(p, 130)}
        e.do("按「台股都登記完了」但存失敗", done, p)

        def paper():
            e.go(p, "/paper")
            p.get_by_role("button", name="改開始日期或本金").click()
            c = p.get_by_label("本金", exact=True)
            c.fill("50000")
            c.press("Tab")
            v = c.input_value()
            c.fill("2,000,000")
            e.px.rules = [{"p": "^/api/paper$", "m": "PUT", "after": True, "drop": True, "times": 1}]
            p.get_by_role("button", name="用這個設定重新開始").click()
            time.sleep(0.5)
            p.get_by_role("button", name="重新開始", exact=True).click()
            time.sleep(1.5)
            e.shot(p, "paper-restart")
            return {"50000 變成": v, "說": p.locator(".setup .small").all_inner_texts()[-1], "設定": e.api("GET", "/paper")["config"]}
        e.do("模擬帳戶重新開始：斷線", paper, p)


def watch(e):
    base = [{"name": "我的自選", "ids": ["2330", "2317"]}]
    e.api("PUT", "/watchlists", {"lists": base})
    with e.page("phone") as p:
        def toast():
            e.go(p, "/stock/2412")
            e.px.rules = [{"p": "^/api/watchlists", "m": "PUT", **HTML502}]
            p.locator(".star").click()
            seen = []
            for _ in range(6):
                p.wait_for_timeout(250)
                seen.append(" ".join(p.locator("[class*=n-message]").all_inner_texts())[:60])
            e.shot(p, "toast")
            e.px.rules = []
            return seen
        e.do("☆ 存失敗有沒有提示", toast, p)

        def early():
            e.px.rules = [{"p": "^/api/watchlists", "m": "GET", "delay": 5}]
            e.go(p, "/stock/2412", 0, idle=False)
            p.locator(".star").wait_for()
            p.locator(".star").click()
            seen = []
            for _ in range(6):
                p.wait_for_timeout(250)
                seen.append(" ".join(p.locator("[class*=n-message]").all_inner_texts())[:200])
            e.shot(p, "toast-early")
            e.px.rules = []
            return seen
        e.do("☆ 還沒載入就按，提示寫什麼", early, p)

        def devices():
            e.go(p, "/stock/2412")
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2317", "0050", "0056"]}, {"name": "電腦新增的組", "ids": ["2454"]}]})
            p.locator(".star").click()
            p.wait_for_timeout(1000)
            return e.api("GET", "/watchlists")["lists"]
        e.do("手機開著舊頁，電腦加了兩檔和一組，手機再點 ☆", devices, p)

        def liquid():
            e.go(p, "/screen?p=strong")
            a = p.locator(".count").first.inner_text().split("\n")[0]
            p.locator(".ntabs").get_by_text("★ 自選").click()
            p.wait_for_timeout(400)
            p.locator(".ntabs").get_by_text("強勢股", exact=True).click()
            p.wait_for_timeout(600)
            b = p.locator(".count").first.inner_text().split("\n")[0]
            e.shot(p, "liquid")
            return {"直接看強勢股": a, "看過自選再回來": b}
        e.do("強勢股檔數：看過自選之後", liquid, p)

        def scroll():
            e.go(p, "/screen")
            p.get_by_role("button", name="再顯示").click()
            p.wait_for_timeout(400)
            p.evaluate("scrollTo(0, 5200)")
            p.wait_for_timeout(300)
            y = p.evaluate("scrollY")
            p.evaluate("document.elementFromPoint(150, 400).closest('tr').querySelector('a').click()")
            p.wait_for_timeout(1500)
            u = path(p)
            p.go_back()
            p.wait_for_timeout(1500)
            return {"原本捲到": y, "去": u, "返回後": p.evaluate("scrollY"), "高": p.evaluate("document.documentElement.scrollHeight"), "url": path(p)}
        e.do("選股表捲到下面、點一檔、按返回", scroll, p)


def nav(e):
    seed(e)

    def diff(d):
        for a in d["accounts"]:
            a["same_as"] = None
        return d
    with e.page("phone") as p:
        def crash():
            e.px.rules = [{"p": "^/api/paper$", "m": "GET", "fn": diff}]
            e.go(p, "/paper")
            out = [main_text(p, 60)]
            for t in ("市場", "選股", "我的"):
                p.locator("nav.tabs a", has_text=t).click()
                p.wait_for_timeout(1200)
                out.append(path(p) + " " + main_text(p, 50))
            e.shot(p, "after-crash")
            e.px.rules = []
            return out
        e.do("模擬帳戶當掉之後，點其他頁還能不能用（只把 same_as 改成沒有）", crash, p)

        def foo():
            e.go(p, "/foo")
            p.locator("nav.tabs a", has_text="市場").click()
            p.wait_for_timeout(800)
            return main_text(p, 60)
        e.do("空白頁點市場", foo, p)
        for q in ("台積", "台積電", "2330", "鴻海"):
            def find(q=q):
                e.go(p, "/stock")
                p.locator(".find .picker input").click()
                p.keyboard.insert_text(q)
                p.wait_for_timeout(900)
                e.shot(p, f"find-{q}")
                p.keyboard.press("Enter")
                p.wait_for_timeout(1200)
                return {"url": path(p), "t": main_text(p, 90)}
            e.do(f"找股票打「{q}」等選單出來再按 Enter", find, p)

        def btn():
            e.go(p, "/stock")
            p.locator(".find .picker input").click()
            p.keyboard.insert_text("鴻海")
            p.wait_for_timeout(900)
            p.get_by_role("button", name="看這檔").click()
            p.wait_for_timeout(1200)
            e.shot(p, "find-btn")
            return {"url": path(p), "t": main_text(p, 90)}
        e.do("找股票打「鴻海」按放大鏡", btn, p)

        def details():
            e.go(p, "/details")
            p.locator(".search .picker input").click()
            p.keyboard.insert_text("鴻海")
            p.wait_for_timeout(900)
            p.get_by_role("button", name="看圖").click()
            p.wait_for_timeout(1200)
            return p.locator(".stock .card").first.inner_text()[:200]
        e.do("策略回測打「鴻海」按看圖", details, p)

        def quick():
            e.go(p, "/")
            for _ in range(3):
                for r in ("選股", "個股", "我的", "市場"):
                    p.locator("nav.tabs a", has_text=r).click()
            for r in ("模擬帳戶", "持倉", "部位分析", "策略回測"):
                p.locator("nav.tabs a", has_text="我的").click()
                p.locator(".metabs a", has_text=r).click()
            p.wait_for_timeout(2000)
            return {"url": path(p), "t": main_text(p, 80), "選中": p.locator(".metabs a.on").all_inner_texts()}
        e.do("快速切頁", quick, p)

        def bf():
            e.go(p, "/")
            out = []
            p.locator("nav.tabs a", has_text="選股").click(); p.wait_for_timeout(900)
            p.get_by_text("強勢股", exact=True).first.click(); p.wait_for_timeout(600)
            p.locator("td a").nth(2).click(); p.wait_for_timeout(1300); out.append(path(p))
            p.go_back(); p.wait_for_timeout(900); out.append(path(p))
            p.go_back(); p.wait_for_timeout(900); out.append(path(p))
            p.go_forward(); p.wait_for_timeout(900); out.append(path(p))
            p.go_forward(); p.wait_for_timeout(900); out.append(path(p))
            p.reload(); p.wait_for_timeout(1500); out.append(path(p) + " " + main_text(p, 60))
            return out
        e.do("返回、前進、重新整理", bf, p)

        def race():
            e.api("POST", "/holdings", {"stock_id": "2454", "shares": 100, "cost": 1200, "bought_on": "2026-11-02"})
            e.go(p, "/stock/2330")
            e.px.rules = [{"p": "^/api/stock/2317", "delay": 3}]
            box = p.locator(".find .picker input")
            for q in ("2317", "2454"):
                box.fill(q); p.wait_for_timeout(700); box.press("Enter"); p.wait_for_timeout(400)
            p.wait_for_timeout(4000)
            e.shot(p, "race")
            e.px.rules = []
            return {"網址": path(p), "畫面": main_text(p, 160)}
        e.do("個股快速換兩檔（2454 是我持有的）", race, p)


run_all([(slow, "slow", OK), (saves, "saves", OK), (watch, "watch", OK), (nav, "nav", OK)])
