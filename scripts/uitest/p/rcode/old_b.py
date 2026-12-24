"""fixb：今天頁、模擬帳戶、網站外殼修好之後，照原本的步驟再走一次。只用虛構持股。"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit import REPO, SITE, main_text, run_all

OK = "2026-12-16 21:30:00"
HTML502 = {"status": 502, "ctype": "text/html", "body": b"<html><body>Bad Gateway</body></html>"}
TABS = ["/today", "/paper", "/holdings", "/exposure", "/details"]
OUT = """() => { const w = innerWidth; return [...document.querySelectorAll('main *')].filter(e => { const r = e.getBoundingClientRect(); return r.width && e.offsetParent && (r.right > w + 1 || r.left < -1) && !e.closest('.metabs,.plans,.tablewrap,.scroll'); })
  .map(e => e.tagName + '.' + String(e.className?.baseVal ?? e.className).slice(0, 40) + ' ' + (e.innerText || '').slice(0, 20)).slice(0, 8) }"""


def seed(e, rows=(("0050", 3000, 60), ("00631L", 1000, 20.5), ("2330", 50, 1000))):
    for s, n, c in rows:
        e.api("POST", "/holdings", {"stock_id": s, "shares": n, "cost": c, "bought_on": "2026-11-02", "stop": None, "note": ""})


def path(p):
    return p.evaluate("location.pathname + location.search + location.hash")


def bar(p):
    return p.locator("p.waking").all_inner_texts()


def badge(p):
    return p.locator(".tabs .badge").all_inner_texts()


# ---------- 模擬帳戶 ----------
def paper(e):
    def mk(same, back):
        def fn(d):
            for i, a in enumerate(d["accounts"]):
                a.update(started_on="2026-10-01", equity=1010000 - i * 100, capital=1000000, **{"return": 0.01 - i / 1e4})
                a["same_as"] = same if a["id"] == "half" else None
                a["backfill"] = {"from": "2026-10-01", "to": "2026-12-16"} if back else None
                a["ledger"] = {"switch_on": "2026-12-16", "changes": [], "purged": [], "text": "12/16 起換成修正後的算法和成本；10/1 到 12/16 前那段是舊程式算的，少算股利。"}
                d["detail"][a["id"]] = {"date": "2026-12-16", "equity": 1010000, "cash": 1000, "orders": [], "trades": [], "skipped": [], "trade_count": 0, "fees_total": 0,
                                        "dividends_total": 0, "positions": []}
            return d
        return fn
    raw = e.api("GET", "/paper")
    bench = next(a["id"] for a in raw["accounts"] if a.get("benchmark"))
    for size in ("phone", "small", "desktop"):
        with e.page(size) as p:
            def on():
                e.px.rules = [{"p": "^/api/paper$", "m": "GET", "fn": mk(None, True)}]
                e.go(p, "/paper", 1)
                e.shot(p, "on-top")
                p.get_by_text("看一個帳戶的持股").click()
                p.get_by_text("模擬怎麼算、數字從哪來").click()
                time.sleep(0.4)
                t = p.locator("main").inner_text()
                o = p.evaluate("""() => { const b = [...document.querySelectorAll('.plans button')].map(x => ({r: x.getBoundingClientRect().right, l: x.getBoundingClientRect().left,
                    in: Math.max(...[...x.children].map(c => c.getBoundingClientRect().right))})); return b.map((x, i) => ({字超出按鈕: Math.round(x.in - x.r), 疊到下一顆: b[i + 1] ? x.r > b[i + 1].l : false})) }""")
                e.shot(p, "on-open", True)
                return {"字數": len(t), "切換日打架": "舊程式" in t, "補算": "一次補算" in t, "按鈕": o, "超出": p.evaluate(OUT)}
            e.do(f"規則轉積極（same_as 全空）、有一次補算 {size}", on, p)

            def setup():
                e.px.rules = [{"p": "^/api/paper$", "m": "GET", "fn": mk(bench, False)}]
                e.go(p, "/paper", 0.8)
                y = p.evaluate("""() => { const s = document.querySelector('.status .top strong').getBoundingClientRect(), b = document.querySelector('.status .top button').getBoundingClientRect(); return {字: Math.round(s.top), 鈕: Math.round(b.top)} }""")
                e.shot(p, "row")
                p.get_by_role("button", name="改開始日期或本金").click()
                time.sleep(0.4)
                e.shot(p, "setup")
                r = {}
                for n in ("用這個設定重新開始", "取消"):
                    b = p.get_by_role("button", name=n).bounding_box()
                    r[n] = [round(b["x"]), round(b["x"] + b["width"])]
                r["超出"] = p.evaluate(OUT)
                p.get_by_role("button", name="取消").click()
                r["同一行"] = y
                p.get_by_text("模擬怎麼算、數字從哪來").click()
                r["沒補算時照舊說"] = "舊程式算的" in p.locator(".how").inner_text()
                return r
            e.do(f"改開始日期或本金 {size}", setup, p)

            def fwd():
                e.go(p, "/paper#forward", 1.6)
                e.shot(p, "forward")
                return main_text(p, 0) or p.locator("#forward").inner_text()[:500]
            e.do(f"前瞻 {size}", fwd, p)
    e.px.rules = []


def paperreal(e):
    """真的把帳戶從 8/3 重開、算到 9/30（那時規則拿 00631L），不改 API"""
    e.api("PUT", "/paper", {"capital": 1000000, "start_on": "2026-08-03"})
    r = subprocess.run([sys.executable, "-c", "from twswing.web import daily, db\ne=db.get_engine()\nerr=[]\ndaily.compute_and_store(e,'2026-09-30',errors=err)\nprint(err)"],
                       cwd=str(SITE), env={**os.environ, "DATABASE_URL": f"sqlite:///{e.db}"}, capture_output=True, text=True, timeout=240)
    e.rec("算到 9/30", out=r.stdout[-300:], err=r.stderr[-300:])
    d = e.api("GET", "/paper")
    e.rec("帳戶", a=[{k: a.get(k) for k in ("id", "same_as", "return", "backfill", "ledger")} for a in d["accounts"]])
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            e.do(f"真的積極狀態 {size}", lambda: (e.go(p, "/paper", 1.2), e.shot(p, "real"), main_text(p, 300))[2], p)
            e.do("展開", lambda: (p.get_by_text("看一個帳戶的持股").click(), p.get_by_text("模擬怎麼算、數字從哪來").click(), time.sleep(0.5), e.shot(p, "real-open", True),
                                "舊程式" in p.locator("main").inner_text())[4], p)


# ---------- 今天頁、分頁、導覽 ----------
def today(e):
    with e.page("phone") as p:
        e.do("沒持股：今天頁", lambda: (e.go(p, "/today", 1), e.shot(p, "empty"), main_text(p, 500), badge(p))[2:], p)
    seed(e)
    for size in ("phone", "small", "desktop"):
        with e.page(size) as p:
            def look():
                e.go(p, "/today", 1)
                e.shot(p, "top", True)
                p.locator("details.more > summary").click()
                time.sleep(0.3)
                e.shot(p, "more", True)
                t = p.locator("main").inner_text()
                return {"字數": len(t), "還在的": [x for x in ("規則版本", "待你確認", "等你回來", "你不在的時候", "燈號", "40.", "QQQ 200 日線") if x in t], "美股行": p.locator(".rules p").count(), "超出": p.evaluate(OUT)}
            e.do(f"今天頁 {size}", look, p)

            def invest():
                e.go(p, "/today", 0.8)
                p.get_by_role("button", name="3 萬", exact=True).click()
                i = p.get_by_label("今天要投入多少錢")
                i.click()
                p.keyboard.type("8000", delay=40)
                time.sleep(0.3)
                v = i.input_value()
                sums = []
                for b in ("50000", "100000", "300000"):
                    i.fill(b)
                    time.sleep(0.2)
                    m = re.search(r"共 NT\$([\d,]+).*剩 ([\d,]+) 元", p.locator(".opt").first.inner_text())
                    sums.append(int(m[1].replace(",", "")) + int(m[2].replace(",", "")))
                p.locator(".opt summary").first.click()
                e.shot(p, "invest", True)
                return {"3 萬再打 8000": v, "共＋剩": sums, "輸入框寬": round(p.locator(".amt .n-input").bounding_box()["width"]), "下單說明": p.locator(".opt ol").first.inner_text()[-60:]}
            e.do(f"投入金額 {size}", invest, p)

            def tabs():
                out = {}
                for r in TABS:
                    e.go(p, r, 0.5)
                    out[r] = p.evaluate("""() => { const b = document.querySelector('.metabs'), a = b.querySelector('.on').getBoundingClientRect(); return {字: b.querySelector('.on').innerText, 左右: [Math.round(a.left), Math.round(a.right)], 寬: innerWidth, 放得下: b.scrollWidth <= b.clientWidth, 淡出: b.classList.contains('more')} }""")
                e.shot(p, "tabs-details")
                return out
            e.do(f"我的分頁 {size}", tabs, p)

            def nav():
                out = {}
                for r in ("/stock", "/stock/2330", "/foo", "/holdings/xx"):
                    e.go(p, r, 0.8)
                    out[r] = {"亮的": p.locator(".tabs a.on").all_inner_texts(), "網址": path(p)}
                    if r == "/stock/2330":
                        e.shot(p, "nav-stock")
                return out
            e.do(f"導覽、打錯網址 {size}", nav, p)

    with e.page("desktop") as p:
        def invest3():
            e.px.rules = [{"p": "^/api/today$", "fn": lambda d: {**d, "core": {**(d.get("core") or {}), "target": "00631L"}, "etf_rule": None}}]
            e.go(p, "/today", 0.8)
            p.get_by_label("今天要投入多少錢").fill("100000")
            time.sleep(0.4)
            e.shot(p, "invest3", True)
            e.px.rules = []
        e.do("規則積極時三張配法卡", invest3, p)

        def fee():
            out = {}
            for v in ("0.6", "60", "6", "2.8", "28", "10", "1.8"):
                e.go(p, "/today", 0.4)
                p.locator("details.more > summary").click()
                i = p.get_by_label("手續費折扣")
                i.click()
                p.keyboard.press("Control+a")
                p.keyboard.type(v, delay=30)
                p.keyboard.press("Tab")
                time.sleep(1.4)
                out[v] = [i.input_value(), e.api("GET", "/settings").get("fee_discount")]
            return out
        e.do("手續費折扣", fee, p)

        def us():
            e.api("POST", "/holdings", {"stock_id": "QQQ", "shares": 3, "cost": 600, "bought_on": "2026-11-02", "stop": None, "note": ""})
            e.go(p, "/today", 0.8)
            return p.locator(".rules").inner_text()
        e.do("有登記美股：QQQ 那行回來", us, p)

    with e.page("phone") as p:
        def done():
            e.go(p, "/today", 1)
            a = badge(p)
            p.get_by_role("button", name="台股都登記完了").click()
            p.get_by_role("button", name="都登記完了", exact=True).click()
            time.sleep(1.5)
            e.shot(p, "badge-done")
            return {"之前": a, "之後": badge(p), "標題": p.locator("h1").inner_text(), "db": e.api("GET", "/settings").get("holdings_done")}
        e.do("登記完：紅點馬上消失", done, p)


# ---------- 設定存失敗 ----------
def saves(e):
    seed(e)
    e.api("PUT", "/settings", {"capital": 500000, "plan": "half"})
    with e.page("phone") as p:
        def fail_done():
            e.go(p, "/today", 1)
            e.px.rules = [{"p": "^/api/settings", "m": "PUT", **HTML502}]
            p.get_by_role("button", name="台股都登記完了").click()
            p.get_by_role("button", name="都登記完了", exact=True).click()
            time.sleep(1.8)
            e.shot(p, "done-fail")
            a = {"畫面": main_text(p, 160), "db": e.api("GET", "/settings").get("holdings_done")}
            e.px.rules = []
            p.reload()
            time.sleep(3)
            a["重新整理後"] = {"畫面": main_text(p, 100), "db": e.api("GET", "/settings").get("holdings_done")}
            return a
        e.do("「都登記完了」存失敗，再重新整理", fail_done, p)

        def cap():
            e.go(p, "/today", 1)
            p.locator("details.more > summary").click()
            e.px.rules = [{"p": "^/api/settings", "m": "PUT", **HTML502}]
            i = p.get_by_label("台股本金")
            i.click(); i.fill("777000"); p.keyboard.press("Tab")
            time.sleep(1.5)
            p.locator(".money").scroll_into_view_if_needed()
            e.shot(p, "cap-fail")
            a = {"說": p.locator(".money .error").all_inner_texts(), "db": e.api("GET", "/settings").get("capital")}
            time.sleep(1)
            e.px.rules = []
            time.sleep(5)
            a["幾秒後自己再存"] = [e.api("GET", "/settings").get("capital"), p.locator(".money .error").count()]
            return a
        e.do("本金存失敗", cap, p)

        def quick():
            e.go(p, "/today", 1)
            p.locator("details.more > summary").click()
            i = p.get_by_label("台股本金")
            i.click(); i.fill("888000"); p.keyboard.press("Tab")
            p.reload()
            time.sleep(3)
            return e.api("GET", "/settings").get("capital")
        e.do("改完馬上重新整理", quick, p)


# ---------- 慢、斷線 ----------
def slow(e):
    seed(e)
    with e.page("phone") as p:
        for r in ("/today", "/holdings", "/paper"):
            e.go(p, r)

        def cached(r):
            e.px.rules = [{"p": "^/api/", "delay": 12}]
            e.go(p, r, 0, idle=False)
            time.sleep(4)
            a = main_text(p, 200)
            e.shot(p, "cached" + r.replace("/", "_"))
            e.px.rules = []
            time.sleep(11)
            return {"4 秒": a, "醒了之後": [bar(p), main_text(p, 80)]}
        for r in ("/today", "/holdings"):
            e.do(f"存過上次的、後端 12 秒 {r}", lambda r=r: cached(r), p)

        def vanish(r):
            e.px.rules = [{"p": "^/api/", "delay": 5, **HTML502}]
            e.go(p, r, 0, idle=False)
            time.sleep(3.6)
            a = bar(p)
            time.sleep(6)
            b = bar(p)
            e.shot(p, "failed" + r.replace("/", "_"))
            p.get_by_role("button", name="再試一次").first.click()
            time.sleep(1)
            c = bar(p)
            time.sleep(6)
            d = bar(p)
            e.px.rules = []
            p.get_by_role("button", name="再試一次").first.click()
            time.sleep(2.5)
            return {"等": a, "失敗": b, "再試中": c, "又失敗": d, "好了": bar(p), "畫面": main_text(p, 100)}
        for r in ("/today", "/holdings", "/paper"):
            e.do(f"醒不來（5 秒後 502）{r}", lambda r=r: vanish(r), p)

        def fast():
            e.px.rules = [{"p": "^/api/", **HTML502}]
            e.go(p, "/today", 1, idle=False)
            a = [bar(p), main_text(p, 120)]
            e.shot(p, "fast502")
            p.goto(e.base + "/exposure"); time.sleep(1.5)
            b = main_text(p, 120)
            e.px.rules = [{"p": "^/api/", "drop": True}]
            p.goto(e.base + "/details"); time.sleep(1.5)
            c = main_text(p, 120)
            e.px.rules = []
            return {"今天": a, "部位分析": b, "策略回測斷線": c}
        e.do("馬上 502／斷線", fast, p)

        def paperform():
            e.go(p, "/today")
            e.px.rules = [{"p": "^/api/", "delay": 6}]
            e.go(p, "/paper", 0, idle=False)
            time.sleep(3.2)
            p.get_by_role("button", name="改開始日期或本金").click()
            i = p.get_by_label("本金", exact=True)
            i.click(); i.fill("2345000"); p.keyboard.press("Tab")
            p.locator(".setup .muted").click()
            time.sleep(7)
            e.shot(p, "form-kept")
            a = {"提示": bar(p), "還在": i.input_value() if i.count() else None}
            e.px.rules = []
            p.get_by_role("button", name="更新畫面").click()
            time.sleep(1.5)
            a["按了更新"] = [bar(p), p.locator(".setup").count()]
            return a
        e.do("醒來時模擬帳戶設定填一半", paperform, p)

        def back():
            e.go(p, "/paper", 1)
            p.get_by_role("button", name="改開始日期或本金").click()
            i = p.get_by_label("本金", exact=True)
            i.click(); i.fill("1234000"); p.keyboard.press("Tab")
            p.locator(".setup .muted").click()
            for st, step in (("hidden", True), ("visible", False)):
                p.evaluate(f"Object.defineProperty(document, 'visibilityState', {{value: '{st}', configurable: true}}); document.dispatchEvent(new Event('visibilitychange'))")
                if step:
                    p.context.clock.fast_forward("11:00")
            time.sleep(2)
            a = {"還在": i.input_value() if i.count() else None, "提示": bar(p)}
            p.get_by_role("button", name="取消").click()
            p.locator(".metabs a", has_text="今天").click()
            time.sleep(1.5)
            a["換頁後提示"] = bar(p)
            return a
        e.do("填一半離開 11 分鐘再回來", back, p)

        def budget():
            e.go(p, "/today", 1)
            p.get_by_label("今天要投入多少錢").fill("50000")
            p.locator("h1").click()
            p.evaluate("window.dispatchEvent(new Event('api-fresh'))")
            time.sleep(1.5)
            return p.get_by_label("今天要投入多少錢").input_value()
        e.do("投入金額打好後畫面自動更新", budget, p)

    with e.page("phone") as p:
        def nohold():
            e.px.rules = [{"p": "^/api/holdings", "status": 500, "body": b"Internal Server Error", "ctype": "text/plain"}]
            e.go(p, "/", 1.5)
            a = {"今天卡": p.locator(".todaycard").all_inner_texts(), "紅點": badge(p)}
            e.shot(p, "nohold-home")
            e.go(p, "/today", 1)
            a["今天頁"] = main_text(p, 100)
            e.px.rules = []
            return a
        e.do("讀不到持倉", nohold, p)


def sw(e):
    seed(e)
    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def off():
            e.go(p, "/holdings", 1.5)
            p.reload(); time.sleep(2)
            e.go(p, "/today", 1.5)
            old = e.api("GET", "/holdings")[0]
            e.api("PUT", f"/holdings/{old['id']}/match", {"shares": 8888, "cost": 61})
            e.px.rules = [{"p": "^/api/", "drop": True}]
            e.go(p, "/holdings", 1.5, idle=False)
            a = [bar(p), main_text(p, 160)]
            e.shot(p, "drop")
            e.px.rules = []
            p.get_by_role("button", name="再試一次").first.click()
            time.sleep(2)
            a2 = [bar(p), "8,888" in p.locator("main").inner_text()]
            c.set_offline(True)
            p.reload(); time.sleep(2.5)
            e.shot(p, "offline")
            b = {"提示": bar(p), "蓋住分頁": p.locator("body > div[role=status]").count(), "舊橫條": p.get_by_text("離線中，顯示的是").count()}
            p.locator(".metabs a", has_text="今天").click(); time.sleep(2)
            b["換到今天"] = [bar(p), main_text(p, 80)]
            e.shot(p, "offline-today")
            c.set_offline(False); time.sleep(3)
            return {"有 sw": p.evaluate("!!navigator.serviceWorker.controller"), "有網路但連不到 /api": a, "再試一次": a2, "離線": b, "連回來": bar(p)}
        e.do("service worker", off, p)


run_all([(paper, "paper", OK), (paperreal, "real", OK), (today, "today", OK), (saves, "saves", OK), (slow, "slow", OK), (sw, "sw", OK)])
