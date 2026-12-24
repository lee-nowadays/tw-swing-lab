"""edge 第一輪：後端壞掉、存檔失敗、時間、快切頁、怪輸入、鍵盤、寬度。"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit import LOGIN, main_text, run_all

OK = "2026-12-16 21:30:00"
ROUTES = ["/", "/screen", "/stock", "/stock/2330", "/today", "/holdings", "/paper", "/exposure", "/details"]
HTML502 = {"status": 502, "ctype": "text/html", "body": b"<html><body>Bad Gateway</body></html>"}


def seed(e, rows=(("0050", 3000, 60), ("00631L", 1000, 200.5), ("2330", 50, 1000))):
    for s, n, c in rows:
        e.api("POST", "/holdings", {"stock_id": s, "shares": n, "cost": c, "bought_on": "2026-11-02", "stop": None, "note": ""})


def times(e):
    seed(e)
    pat = re.compile(r"停在|應該|還沒更新|沒有成功|收盤|資料到|現在看到|還在更新|過期|沒有更新|才公布")
    f = e.api("GET", "/freshness")
    e.rec("freshness", now=e.now, expected=f.get("expected"), stale=f.get("stale"), prices=f["datasets"].get("prices"), last=f.get("last_run"))
    with e.page("phone") as p:
        for r in ROUTES:
            def look(r=r):
                e.go(p, r)
                t = p.locator("main").first.inner_text().split("\n")
                return [x.strip()[:130] for x in t if pat.search(x)][:9]
            e.do(f"{r} 日期的說法", look, p)
            if r in ("/", "/today", "/holdings", "/stock/2330", "/exposure"):
                e.shot(p, "t" + r.replace("/", "_"))


def broken(e):
    seed(e)
    faults = {"500": {"status": 500, "body": b'{"detail":"Internal Server Error"}'}, "502html": HTML502, "drop": {"drop": True},
              "empty": {"status": 200, "body": b"{}"}, "blank": {"status": 200, "body": b""}}
    used = {}
    for r in ROUTES:
        with e.page("phone") as p:
            n = len(e.px.log)
            e.do(f"正常 {r}", lambda r=r: (e.go(p, r), main_text(p, 120))[1], p)
            used[r] = sorted({x["p"].split("?")[0] for x in e.px.log[n:] if x["p"].startswith("/api")})
    e.rec("每頁用到的 API", used=used)
    for k, f in faults.items():
        with e.page("phone") as p:
            for r in ROUTES:
                e.px.rules = [{"p": "^/api/", **f}]
                e.do(f"全部壞 {k} {r}", lambda r=r: (e.go(p, r, 0.4), main_text(p))[1], p)
                if k in ("500", "drop"):
                    e.shot(p, f"{k}{r.replace('/', '_')}")
    with e.page("phone") as p:
        for r, apis in used.items():
            for a in apis:
                e.px.rules = [{"p": "^" + re.escape(a) + r"(\?|$)", "status": 500, "body": b'{"detail":"Internal Server Error"}'}]
                e.do(f"只壞 {a} 在 {r}", lambda r=r: (e.go(p, r, 0.3), main_text(p, 330))[1], p)
    e.px.rules = []


def papercrash(e):
    def mk(same):
        def fn(d):
            for a in d["accounts"]:
                a.update(started_on="2026-12-01", equity=1010000, capital=1000000, **{"return": 0.01})
                a["same_as"] = same if a["id"] == "half" else None
            return d
        return fn
    raw = e.api("GET", "/paper")
    e.rec("paper 現在", accounts=[{k: a.get(k) for k in ("id", "name", "started_on", "same_as", "return", "benchmark")} for a in raw["accounts"]],
          cfg=raw["config"], data_date=raw.get("data_date"))
    bench = next(a["id"] for a in raw["accounts"] if a.get("benchmark"))
    for label, same in (("一半一半和 0050 一樣", bench), ("一半一半和別的都不同（規則轉 00631L 時）", None)):
        with e.page("phone") as p:
            e.px.rules = [{"p": "^/api/paper$", "m": "GET", "fn": mk(same)}]
            e.do(f"模擬帳戶 {label}", lambda: (e.go(p, "/paper", 1), main_text(p, 400))[1], p)
            e.shot(p, "paper-" + ("same" if same else "diff"))


def slow(e):
    seed(e)
    with e.page("phone") as p:
        for r in ("/today", "/holdings", "/paper"):
            e.go(p, r)
        old = e.api("GET", "/holdings")
        e.api("PUT", f"/holdings/{old[0]['id']}/match", {"shares": 9999, "cost": 61})  # 別台裝置改過

        def waking(after, fault=None):
            e.px.rules = [{"p": "^/api/", "delay": 7, **(fault or {})}]
            e.go(p, "/holdings", 0, idle=False)
            time.sleep(3.6)
            a = main_text(p)
            e.shot(p, f"wake-{after}-1")
            time.sleep(9)
            b = main_text(p)
            e.shot(p, f"wake-{after}-2")
            e.px.rules = []
            return {"等待中": a, "之後": b}
        e.do("後端 7 秒後回 502：先給舊數字，之後呢", lambda: waking("502", HTML502), p)
        e.do("後端 7 秒後斷線", lambda: waking("drop", {"drop": True}), p)

        def typing(blur):
            e.go(p, "/today")
            e.px.rules = [{"p": "^/api/", "delay": 7}]
            e.go(p, "/holdings", 0, idle=False)
            time.sleep(3.3)
            p.get_by_role("button", name="加入一檔").click()
            p.get_by_label("股數").first.fill("123")
            p.get_by_label("均價").first.fill("45.6")
            if blur:
                p.locator(".addcard strong").first.click()
            e.shot(p, f"typing-{blur}-1")
            time.sleep(8)
            e.px.rules = []
            e.shot(p, f"typing-{blur}-2")
            return {"表單還在": p.locator(".addcard").count(), "文字": main_text(p, 200)}
        e.do("醒來時表單填到一半、游標還在欄位", lambda: typing(False), p)
        e.do("醒來時表單填到一半、已經點到別的地方", lambda: typing(True), p)
    with e.page("phone") as p:
        e.px.rules = [{"p": "^/api/", "delay": 9}]

        def first(r):
            e.go(p, r, 0, idle=False)
            time.sleep(2)
            a = main_text(p, 120)
            time.sleep(4)
            return {"2秒": a, "6秒": main_text(p, 160)}
        for r in ("/", "/holdings", "/stock/2330", "/stock"):
            e.do(f"第一次開（沒有存過）很慢 {r}", lambda r=r: first(r), p)
        e.shot(p, "first-slow-stock")
        e.px.rules = []


def add_form(p, sid, n, c, pick=True):
    p.get_by_role("button", name="加入一檔").click()
    p.locator(".addcard .picker input").fill(sid)
    time.sleep(0.8)
    if pick:
        p.locator(".n-base-select-option", has_text=sid).first.click()
    p.locator(".addcard").get_by_label("股數").fill(str(n))
    p.locator(".addcard").get_by_label("均價").fill(str(c))
    p.locator(".addcard strong").first.click()


def msgtext(p):
    return " ".join(p.locator(".msg, .hl .error, .hl [role=status], .n-message").all_inner_texts())


def hold(e):
    return [{k: h.get(k) for k in ("id", "stock_id", "shares", "cost", "stop")} for h in e.api("GET", "/holdings")]


def saves(e):
    with e.page("phone") as p:
        def dbl():
            e.go(p, "/holdings")
            add_form(p, "0056", 1000, 35)
            e.px.rules = [{"p": "^/api/holdings$", "m": "POST", "delay": 1.5}]
            b = p.get_by_role("button", name="加入", exact=True)
            b.dblclick(force=True)
            time.sleep(0.4)
            e.shot(p, "saving")
            p.keyboard.press("Enter")
            time.sleep(3)
            e.px.rules = []
            return {"writes": e.px.writes(), "db": hold(e), "msg": msgtext(p)}
        e.do("連點兩下加入", dbl, p)

        def lost():
            e.px.log.clear()
            e.go(p, "/holdings")
            add_form(p, "2317", 500, 180)
            e.px.rules = [{"p": "^/api/holdings$", "m": "POST", "after": True, **HTML502, "times": 1}]
            p.get_by_role("button", name="加入", exact=True).click()
            time.sleep(1.5)
            m1 = msgtext(p)
            e.shot(p, "lost-1")
            rows = p.locator(".list .head1").all_inner_texts()
            p.get_by_role("button", name="加入", exact=True).click()
            time.sleep(1.8)
            e.shot(p, "lost-2", True)
            return {"第一次": m1, "清單": rows, "第二次": msgtext(p), "db": hold(e)}
        e.do("加入：後端存好了但回應 502，使用者再按一次", lost, p)

        def buylost():
            h = e.api("POST", "/holdings", {"stock_id": "2412", "shares": 1000, "cost": 120, "bought_on": "2026-11-02"})["id"]
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="2412").first.click()
            time.sleep(0.8)
            p.locator(".hl").get_by_text("加買", exact=True).first.click()
            hl = p.locator(".hl")
            hl.get_by_label("買了幾股").fill("100")
            hl.get_by_label("成交價").fill("121")
            e.px.rules = [{"p": f"^/api/holdings/{h}/entries$", "m": "POST", "after": True, "drop": True, "times": 1}]
            hl.get_by_role("button", name="加買", exact=True).click()
            time.sleep(1.5)
            m1 = msgtext(p)
            e.shot(p, "buylost-1")
            hl.get_by_role("button", name="加買", exact=True).click()
            time.sleep(1.5)
            return {"第一次": m1, "第二次": msgtext(p), "db": [x for x in hold(e) if x["stock_id"] == "2412"]}
        e.do("加買：後端存好了但連線斷掉，再按一次", buylost, p)

        def sellhalf():
            h = e.api("POST", "/holdings", {"stock_id": "2454", "shares": 300, "cost": 1000, "bought_on": "2026-11-02"})["id"]
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="2454").first.click()
            time.sleep(0.8)
            hl = p.locator(".hl")
            hl.get_by_text("賣出", exact=True).first.click()
            hl.get_by_label("賣了幾股").fill("100")
            hl.get_by_role("button", name="收盤價").click()
            e.px.rules = [{"p": f"^/api/holdings/{h}/entries$", "m": "GET", **HTML502}]
            hl.get_by_role("button", name="記下賣出").click()
            time.sleep(1.8)
            r = {"msg": msgtext(p), "畫面這檔": p.locator(".list .head1", has_text="2454").first.inner_text(), "db": [x for x in hold(e) if x["stock_id"] == "2454"],
                 "trades": len(e.api("GET", "/trades"))}
            e.shot(p, "sellhalf")
            e.px.rules = []
            return r
        e.do("賣出成功、但接著讀明細失敗", sellhalf, p)

        def ledgerfail():
            e.go(p, "/holdings")
            e.px.rules = [{"p": "/entries$", "m": "GET", "status": 500, "body": b'{"detail":"Internal Server Error"}'}]
            p.locator(".list .head1").first.click()
            time.sleep(5)
            t = p.locator(".hl").inner_text()
            e.shot(p, "ledgerfail")
            e.px.rules = []
            return t[:300]
        e.do("明細讀不到", ledgerfail, p)

        def capital():
            e.go(p, "/today")
            p.locator("details.more > summary").click()
            c = p.get_by_label("台股本金")
            c.fill("777000")
            e.px.rules = [{"p": "^/api/settings", "status": 502, "ctype": "text/html", "body": b"x"}]
            c.press("Tab")
            time.sleep(2)
            t = [x for x in p.locator(".money").first.inner_text().split("\n") if "本金" in x][:6]
            e.shot(p, "capital-fail")
            e.px.rules = []
            e.go(p, "/today")
            p.locator("details.more > summary").click()
            return {"失敗時": t, "重新整理後欄位": p.get_by_label("台股本金").input_value(), "網站": e.api("GET", "/settings")["capital"]}
        e.do("還沒存過本金：存失敗，重新整理", capital, p)
        time.sleep(1.5)
        e.api("PUT", "/settings", {"capital": 500000, "fee_discount": 0.6})

        def capital2():
            e.go(p, "/today")
            e.go(p, "/today")
            r = capital()
            return r
        e.do("網站上本來有 500,000：改 777,000 存失敗，重新整理", capital2, p)

        def pnlask():
            e.go(p, "/holdings")
            p.locator(".list .head1", has_text="2412").first.click()
            time.sleep(0.8)
            hl = p.locator(".hl")
            hl.get_by_text("賣出", exact=True).first.click()
            hl.get_by_label("賣了幾股").fill("50")
            hl.get_by_role("button", name="收盤價").click()
            hl.get_by_role("button", name="記下賣出").click()
            time.sleep(1.5)
            q = p.locator(".ask").inner_text()
            e.px.rules = [{"p": "^/api/settings", **HTML502}]
            p.get_by_role("button", name="算進去").click()
            time.sleep(1.8)
            r = {"問": q, "說": msgtext(p), "網站本金": e.api("GET", "/settings")["capital"]}
            e.shot(p, "pnl-saved-lie")
            e.px.rules = []
            return r
        e.do("賺賠算進本金：存失敗會說什麼", pnlask, p)


def watch(e):
    e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2317"]}, {"name": "觀察", "ids": ["2454"]}]})
    wl = lambda: e.api("GET", "/watchlists")["lists"]  # noqa: E731
    with e.page("phone") as p:
        def early():
            e.px.rules = [{"p": "^/api/watchlists", "m": "GET", "delay": 6}]
            e.go(p, "/stock/2412", 0, idle=False)
            p.locator(".star").wait_for()
            p.locator(".star").click()
            time.sleep(1)
            r = {"提示": p.locator(".n-message").all_inner_texts(), "星": p.locator(".star").inner_text(), "writes": e.px.writes()[-1:], "網站": wl()}
            e.shot(p, "star-early")
            e.px.rules = []
            time.sleep(6)
            return {**r, "載入後星": p.locator(".star").inner_text()}
        e.do("自選還沒載入就按 ☆", early, p)

        def dbl():
            e.go(p, "/stock/2412")
            e.px.log.clear()
            e.px.rules = [{"p": "^/api/watchlists", "m": "PUT", "delay": 1.2}]
            s = p.locator(".star")
            s.click(); s.click()
            seq = []
            for _ in range(8):
                time.sleep(0.4)
                seq.append(s.inner_text())
            e.px.rules = []
            return {"星的變化": seq, "PUT": len(e.px.writes()), "網站": wl()}
        e.do("☆ 連點兩下", dbl, p)

        def swap():
            e.go(p, "/stock/2412")
            e.px.rules = [{"p": "^/api/watchlists", "m": "PUT", "delay": 2.5, "times": 1}]
            s = p.locator(".star")
            s.click()
            time.sleep(0.4)
            s.click()
            time.sleep(4)
            r = {"畫面": s.inner_text(), "網站有 2412": any("2412" in x["ids"] for x in wl())}
            e.px.rules = []
            return r
        e.do("☆ 加了又取消，第一個請求比較慢（後到）", swap, p)
        e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2317"]}, {"name": "觀察", "ids": ["2454"]}]})

        def fail():
            e.px.rules = [{"p": "^/api/watchlists", "m": "GET", "status": 500}]
            e.go(p, "/stock")
            a = main_text(p, 300)
            e.shot(p, "watch-fail")
            e.go(p, "/screen?p=watch")
            b = main_text(p, 500)
            e.shot(p, "watch-fail-screen")
            e.px.rules = []
            return {"個股頁": a, "選股頁": b}
        e.do("自選讀不到", fail, p)
    with e.ctx("phone") as c:
        a, b = e.tab(c), e.tab(c)

        def two():
            e.go(a, "/stock/2412"); e.go(b, "/stock/1301")
            a.locator(".star").click(); time.sleep(0.8)
            b.locator(".star").click(); time.sleep(0.8)
            return wl()
        e.do("兩個分頁各加一檔自選", two, a)


def tabs(e):
    seed(e)
    with e.ctx("phone") as c:
        a, b = e.tab(c), e.tab(c)

        def stop():
            e.go(a, "/holdings"); e.go(b, "/holdings")
            for p in (a, b):
                p.locator(".list .head1", has_text="0050").first.click()
            time.sleep(1)
            a.locator(".hl").get_by_label("股數").fill("5000")
            a.locator(".hl").get_by_label("均價").fill("65")
            a.locator(".hl").get_by_role("button", name="存", exact=True).click()
            time.sleep(1)
            mid = hold(e)
            b.locator(".hl").get_by_text("其他", exact=True).first.click()
            b.locator(".hl").get_by_label("停損價").fill("50")
            b.locator(".hl").locator("label", has_text="停損價").click()
            b.locator(".hl").get_by_role("button", name="存停損價").click()
            time.sleep(1.2)
            r = {"A 改完": mid[0], "B 只存停損價之後": hold(e)[0], "B 說": msgtext(b)}
            e.shot(b, "tabs-stop")
            return r
        e.do("A 分頁改股數、B 分頁只存停損價", stop, b)

        def add2():
            e.go(a, "/holdings"); e.go(b, "/holdings")
            for p in (a, b):
                add_form(p, "0056", 1000, 35)
                p.get_by_role("button", name="加入", exact=True).click()
                time.sleep(1)
            r = {"db": [x for x in hold(e) if x["stock_id"] == "0056"], "B 說": msgtext(b)}
            e.shot(b, "tabs-add", True)
            return r
        e.do("兩個分頁各登記同一檔", add2, b)

        def removed():
            e.go(a, "/holdings"); e.go(b, "/holdings")
            for x in hold(e):
                if x["stock_id"] == "2330":
                    e.api("DELETE", f"/holdings/{x['id']}")
            b.locator(".list .head1", has_text="2330").first.click()
            time.sleep(1.5)
            t = b.locator(".hl").inner_text()
            e.shot(b, "tabs-removed")
            return t[:200]
        e.do("A 移出一檔、B 才點開", removed, b)


def nav(e):
    seed(e)
    with e.page("phone") as p:
        def race():
            e.go(p, "/stock/2330")
            e.px.rules = [{"p": "^/api/stock/2317", "delay": 3}]
            p.evaluate("""() => { history.pushState }""")
            box = p.locator(".find .picker input")
            box.fill("2317"); time.sleep(0.7); box.press("Enter")
            time.sleep(0.5)
            box.fill("2454"); time.sleep(0.7); box.press("Enter")
            time.sleep(0.8)
            a = {"網址": p.url[-12:], "標題": p.locator("h1").first.inner_text()}
            time.sleep(3)
            b = {"網址": p.url[-12:], "標題": p.locator("h1").first.inner_text()}
            e.shot(p, "race-stock")
            e.px.rules = []
            return {"剛切": a, "3 秒後": b}
        e.do("個股快速換兩檔，前一檔回應較慢", race, p)

        def chart():
            e.go(p, "/details?stock=2330")
            e.px.rules = [{"p": "^/api/chart/2317", "delay": 3}]
            box = p.locator(".search .picker input")
            btn = p.get_by_role("button", name="看圖")
            box.fill("2317"); time.sleep(0.6); btn.click(); time.sleep(0.3)
            box.fill("2454"); time.sleep(0.6); btn.click(); time.sleep(4)
            r = {"輸入框": box.input_value(), "圖": p.locator(".stock .sub strong").first.inner_text()}
            e.shot(p, "race-chart")
            e.px.rules = []
            return r
        e.do("策略回測的個股圖快速換兩檔", chart, p)
        for u in ("/stock/9999", "/stock/00631l", "/stock/aapl", "/stock/%20", "/stock/台積電", "/stock/２３３０", "/stock/2330abc", "/stock/a%2Fb",
                  "/foo", "/holdings/xx", "/details?p=nope", "/details?stock=9999", "/screen?p=nope&v=zz", "/?tab=zz", "/holdings?add=0050&shares=abc&cost=-3",
                  "/login", "/forward", "/stock/2330/"):
            def bad(u=u):
                e.go(p, u, 1.2 if u == "/forward" else 0.5)
                return {"url": p.url.replace(e.base, ""), "t": main_text(p, 200)}
            e.do(f"網址直接打 {u}", bad, p)
            if u in ("/foo", "/stock/9999", "/details?p=nope", "/stock/台積電"):
                e.shot(p, "url-" + re.sub(r"\W", "_", u))
        for q in ("台積電", "台積", "2330 ", "ｎｖｄａ", "qqq", "２３３０", "0050,", "xyz"):
            def find(q=q):
                e.go(p, "/stock")
                box = p.locator(".find .picker input")
                box.click()
                p.keyboard.insert_text(q)
                p.keyboard.press("Enter")
                time.sleep(1.6)
                return {"url": p.url.replace(e.base, ""), "t": main_text(p, 130)}
            e.do(f"找股票打「{q}」馬上按 Enter", find, p)

        def back():
            e.go(p, "/")
            seq = []
            p.locator("nav.tabs a", has_text="選股").click(); time.sleep(1)
            p.get_by_text("強勢股", exact=True).first.click(); time.sleep(0.6)
            p.locator("table a").nth(2).click(); time.sleep(1.2)
            seq.append(p.url.replace(e.base, ""))
            p.go_back(); time.sleep(1); seq.append(p.url.replace(e.base, "") + " " + str(p.evaluate("scrollY")))
            p.go_back(); time.sleep(1); seq.append(p.url.replace(e.base, ""))
            p.go_forward(); time.sleep(1); seq.append(p.url.replace(e.base, ""))
            p.reload(); time.sleep(1); seq.append(p.url.replace(e.base, "") + " " + main_text(p, 60))
            return seq
        e.do("返回、前進、重新整理", back, p)

        def quick():
            e.go(p, "/")
            for _ in range(3):
                for r in ("選股", "個股", "我的", "市場"):
                    p.locator("nav.tabs a", has_text=r).click()
            time.sleep(1.5)
            for r in ("模擬帳戶", "持倉", "部位分析", "策略回測"):
                p.locator("nav.tabs a", has_text="我的").click()
                p.locator(".metabs a", has_text=r).click()
            time.sleep(1.5)
            return {"url": p.url.replace(e.base, ""), "t": main_text(p, 80)}
        e.do("快速切頁", quick, p)


def inputs(e):
    seed(e)
    vals = ["１２３４", "1,234.5", "17,280", "-5", "99999999999999999999", " 1234 ", "1234股", "abc", "1.5", "0", "1e5", "NT$36.88"]
    with e.page("phone") as p:
        for lab in ("股數", "均價"):
            for v in vals:
                def one(lab=lab, v=v):
                    e.go(p, "/holdings", 0.2)
                    p.get_by_role("button", name="加入一檔").click()
                    b = p.locator(".addcard").get_by_label(lab)
                    b.click()
                    p.keyboard.insert_text(v)
                    a = b.input_value()
                    if v == "17,280" and lab == "股數":
                        e.shot(p, "paste-comma-1")
                    p.locator(".addcard strong").first.click()
                    time.sleep(0.25)
                    if v == "17,280" and lab == "股數":
                        e.shot(p, "paste-comma-2")
                    return f"{v!r} → 打完 {a!r} → 離開 {b.input_value()!r}"
                e.do(f"加入一檔 {lab}", one, p)
        for v in ("２０２５１２０１", "2025/12/1", "114.12.1", "12/1", "2027-01-01", "1201", "昨天", "20251301"):
            def day(v=v):
                e.go(p, "/holdings", 0.2)
                p.get_by_role("button", name="加入一檔").click()
                b = p.get_by_label("買進日期", exact=True)
                b.click(); p.keyboard.insert_text(v); p.locator(".addcard strong").first.click(); time.sleep(0.2)
                return f"{v!r} → {b.input_value()!r} 標題 {p.locator('.addcard .f').last.locator('span').first.inner_text()!r}"
            e.do("買進日期", day, p)
        for v in ("qqq", "QQQ ", "00631l", "台積電", "２３３０", "9999", "2330"):
            def sid(v=v):
                e.go(p, "/holdings", 0.2)
                p.get_by_role("button", name="加入一檔").click()
                b = p.locator(".addcard .picker input")
                b.click(); p.keyboard.insert_text(v); time.sleep(0.7)
                opts = p.locator(".n-base-select-option").all_inner_texts()[:3]
                p.locator(".addcard").get_by_label("股數").fill("10")
                p.locator(".addcard").get_by_label("均價").fill("100")
                p.locator(".addcard strong").first.click()
                p.get_by_role("button", name="加入", exact=True).click(timeout=2500)
                time.sleep(1)
                return {"選單": opts, "說": msgtext(p), "db": hold(e)[-1:]}
            e.do(f"不點選單、直接用「{v}」登記", sid, p)
        e.shot(p, "weird-ids", True)

        def disc():
            out = []
            for v in ("6", "0.6", "1", "2.8", "28", "60", "0", "10"):
                e.go(p, "/today", 0.3)
                p.locator("details.more > summary").click()
                b = p.get_by_label("手續費折扣")
                b.fill(v); b.press("Tab"); time.sleep(1.2)
                out.append(f"{v} → 顯示 {b.input_value()} 存 {e.api('GET', '/settings')['fee_discount']}")
            return out
        e.do("手續費折扣", disc, p)

        def cap():
            out = []
            for v in ("１００００００", "1,234,567.8", "-5", "100萬", "1e30", " 500000 "):
                e.go(p, "/today", 0.3)
                p.locator("details.more > summary").click()
                b = p.get_by_label("台股本金")
                b.click(); b.fill(v); b.press("Tab"); time.sleep(1.2)
                out.append(f"{v} → 顯示 {b.input_value()} 存 {e.api('GET', '/settings')['capital']}")
            return out
        e.do("台股本金", cap, p)

        def bud():
            out = []
            for v in ("５００００", "50,000", "-5", "10", "99999999999999"):
                e.go(p, "/today", 0.3)
                b = p.get_by_label("今天要投入多少錢")
                b.click(); p.keyboard.insert_text(v); time.sleep(0.3)
                a = b.input_value()
                p.locator(".invest .ttl").evaluate("() => document.activeElement.blur()"); time.sleep(0.2)
                out.append(f"{v} → 打完 {a!r} 離開 {b.input_value()!r}；{' '.join(p.locator('.invest .opt').all_inner_texts())[:140]}")
                if v in ("10", "99999999999999"):
                    e.shot(p, f"budget-{v}")
            return out
        e.do("今天投入多少", bud, p)


def keys(e):
    seed(e)
    with e.page("desktop") as p:
        for r in ("/", "/screen", "/today", "/holdings", "/paper", "/stock/2330"):
            def walk(r=r):
                e.go(p, r)
                out = []
                for _ in range(22):
                    p.keyboard.press("Tab")
                    out.append(p.evaluate("""() => { const a = document.activeElement; const c = getComputedStyle(a); const b = a.getBoundingClientRect();
                      const f = a.closest('.n-input--focus,.n-base-selection--focus,.n-base-selection--active,.n-checkbox--focus');
                      return `${a.tagName}:${(a.getAttribute('aria-label') || a.innerText || a.placeholder || '').replace(/\\s+/g, ' ').slice(0, 18)}|${c.outlineStyle !== 'none' ? 'ring' : f ? 'nfocus' : c.boxShadow !== 'none' ? 'shadow' : 'NONE'}|${Math.round(b.x)},${Math.round(b.y)}`; }"""))
                return out
            e.do(f"Tab 順序 {r}", walk, p)

        def esc():
            out = {}
            e.go(p, "/holdings")
            p.locator(".list .head1").first.click(); time.sleep(0.8)
            p.locator(".hl").get_by_text("其他", exact=True).first.click()
            p.get_by_role("button", name="移出這檔").click(); time.sleep(0.5)
            out["對話框開"] = p.locator(".n-dialog").count()
            out["焦點"] = p.evaluate("document.activeElement.innerText")
            e.shot(p, "dialog")
            p.keyboard.press("Escape"); time.sleep(0.5)
            out["Esc 後對話框"] = p.locator(".n-dialog").count()
            out["持倉還在"] = len(hold(e))
            p.get_by_role("button", name="加入一檔").click()
            p.locator(".addcard .cal").click(); time.sleep(0.4)
            out["月曆"] = p.locator(".n-date-panel").count()
            p.keyboard.press("Escape"); time.sleep(0.4)
            out["Esc 後月曆"] = p.locator(".n-date-panel:visible").count()
            e.shot(p, "cal-esc")
            return out
        e.do("Esc", esc, p)

        def kbadd():
            e.go(p, "/holdings")
            p.get_by_role("button", name="加入一檔").focus(); p.keyboard.press("Enter"); time.sleep(0.3)
            out = [p.evaluate("document.activeElement.tagName + (document.activeElement.getAttribute('aria-label')||'')")]
            p.locator(".addcard .picker input").focus()
            p.keyboard.type("0056"); time.sleep(0.8)
            p.keyboard.press("ArrowDown"); p.keyboard.press("Enter"); time.sleep(0.4)
            out.append(p.evaluate("document.activeElement.getAttribute('aria-label')"))
            p.keyboard.type("1000"); p.keyboard.press("Tab")
            out.append(p.evaluate("document.activeElement.getAttribute('aria-label')"))
            p.keyboard.type("35.5"); p.keyboard.press("Enter"); time.sleep(1.2)
            return {"焦點": out, "說": msgtext(p), "db": hold(e)[-1:]}
        e.do("整個用鍵盤加入一檔", kbadd, p)


def widths(e):
    seed(e, (("0050", 17280, 60.25), ("00631L", 123456, 200.5), ("2330", 50, 1000), ("QQQ", 12, 500)))
    for s in ("small", "phone", "tablet", "desktop", "wide"):
        with e.page(s) as p:
            for r in ROUTES:
                def look(r=r):
                    e.go(p, r, 0.4)
                    o = p.evaluate("""() => ({sw: document.documentElement.scrollWidth, iw: innerWidth, out: [...document.querySelectorAll('main *')].filter(e => { const r = e.getBoundingClientRect();
                      return r.width && e.offsetParent && (r.right > innerWidth + 1 || r.left < -1) && !e.closest('.st,.metabs,.n-tabs,.plans'); }).map(e => e.tagName + '.' + String(e.className?.baseVal ?? e.className).slice(0, 40)).slice(0, 5)})""")
                    return o if (o["out"] or o["sw"] > o["iw"]) else "ok"
                e.do(f"寬度 {s} {r}", look, p)
                if s in ("small", "tablet", "wide"):
                    e.shot(p, "w" + r.replace("/", "_"))


def auth(e):
    seed(e)
    with e.page("phone") as p:
        def expire():
            e.go(p, "/holdings")
            e.px.log.clear()
            e.px.rules = [{"p": "^/api/", "status": 401, "body": '{"detail":"需要登入"}'.encode()}, {"p": "^/(?!assets|api)", "status": 200, "ctype": "text/html", "body": LOGIN}]
            p.locator(".metabs a", has_text="部位分析").click()
            time.sleep(2.5)
            r = {"畫面": p.locator("body").inner_text()[:80], "網址": p.url.replace(e.base, ""), "頁面載入幾次": sum(1 for x in e.px.log if not x["p"].startswith(("/api", "/assets", "/icons", "/manifest", "/sw")))}
            e.px.rules = []
            return r
        e.do("登入過期後切頁", expire, p)

        def expire2():
            e.go(p, "/holdings")
            add_form(p, "0056", 1000, 35)
            e.px.rules = [{"p": "^/api/", "status": 401, "body": '{"detail":"需要登入"}'.encode()}, {"p": "^/(?!assets|api)", "status": 200, "ctype": "text/html", "body": LOGIN}]
            p.get_by_role("button", name="加入", exact=True).click()
            time.sleep(2)
            r = {"畫面": p.locator("body").inner_text()[:80], "db": len(hold(e))}
            e.px.rules = []
            return r
        e.do("登入過期時按加入", expire2, p)


def sw(e):
    seed(e)
    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def off():
            e.go(p, "/holdings", 1.5)
            p.reload(); time.sleep(2)
            e.go(p, "/today", 1)
            e.go(p, "/holdings", 1)
            old = hold(e)[0]
            e.api("PUT", f"/holdings/{old['id']}/match", {"shares": 8888, "cost": 61})
            e.px.rules = [{"p": "^/api/", "drop": True}]
            p.reload(); time.sleep(2.5)
            a = main_text(p, 300)
            e.shot(p, "sw-drop")
            ctl = p.evaluate("!!navigator.serviceWorker.controller")
            e.px.rules = []
            c.set_offline(True)
            p.reload(); time.sleep(2.5)
            b = {"t": main_text(p, 200), "bar": p.locator("body > div[role=status]").all_inner_texts()}
            e.shot(p, "sw-offline")
            p.get_by_role("button", name="加入一檔").click()
            time.sleep(0.3)
            c.set_offline(False)
            return {"有 sw": ctl, "API 連不上但手機有網路": a, "離線": b}
        e.do("service worker：連不上時給舊資料，有沒有講", off, p)

        def offsave():
            e.go(p, "/holdings", 1)
            p.locator(".list .head1").first.click(); time.sleep(0.8)
            c.set_offline(True)
            p.locator(".hl").get_by_label("均價").fill("77")
            p.locator(".hl").get_by_role("button", name="存", exact=True).click(); time.sleep(1)
            r = msgtext(p)
            e.shot(p, "offline-save")
            c.set_offline(False)
            return r
        e.do("離線時按存", offsave, p)


run_all([(times, "now", None), (times, "sat", "2026-12-19 12:00:00"), (times, "am", "2026-12-17 08:00:00"), (times, "pm", "2026-12-17 19:10:00"),
         (times, "ok", OK), (broken, "broken", OK), (papercrash, "paper", OK), (slow, "slow", OK), (saves, "saves", OK), (watch, "watch", OK),
         (tabs, "tabs", OK), (nav, "nav", OK), (inputs, "inputs", OK), (keys, "keys", OK), (widths, "widths", OK), (auth, "auth", OK), (sw, "sw", OK)])
