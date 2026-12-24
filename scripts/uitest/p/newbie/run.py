"""新手走查第二輪：把第一輪可疑的地方一個一個確認。只用虛構持股。"""
import json
import re
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk

w = Walk()


def click(p, loc):
    (loc.tap if p.size in ("phone", "small", "tablet") else loc.click)()


def clear(p, done=False):
    for h in w.api(p, "GET", "/holdings"):
        w.api(p, "DELETE", f"/holdings/{h['id']}")
    s = {k: v for k, v in w.api(p, "GET", "/settings").items() if k[0] != "_"}
    w.api(p, "PUT", "/settings", {**s, "holdings_done": done})


def url(p):
    p.wait_for_timeout(50)
    return p.evaluate("location.pathname + location.search")


def stock_search(p):
    for how in ("Enter", "按鈕"):
        for word in ("鴻海", "2317", "台積", "台灣50"):
            def f(word=word, how=how):
                w.go(p, "/stock")
                click(p, p.locator(".find input"))
                p.keyboard.type(word, delay=60)
                time.sleep(1)
                if how == "Enter":
                    p.keyboard.press("Enter")
                else:
                    p.keyboard.press("Escape")
                    click(p, p.locator(".find .gobtn"))
                time.sleep(1.8)
                w.shot(p, f"A-{how}-{word}", False)
                return {"url": url(p), "input": p.locator(".find input").input_value(), "text": w.text(p)[:160]}
            w.attempt(p, f"找股票 打「{word}」{how}", f)

    def after():
        w.go(p, "/stock")
        click(p, p.locator(".find input"))
        p.keyboard.type("台積", delay=60)
        time.sleep(1)
        click(p, p.locator(".n-base-select-option").first)
        time.sleep(1.8)
        left = p.locator(".find input").input_value()
        click(p, p.locator(".find input"))
        p.keyboard.type("2317", delay=60)
        time.sleep(1)
        v = p.locator(".find input").input_value()
        opts = p.locator(".n-base-select-option").all_inner_texts()
        w.shot(p, "A2-second-search", False)
        p.keyboard.press("Enter")
        time.sleep(1.8)
        return {"選完輸入框還留著": left, "再打 2317 後": v, "建議": opts, "url": url(p), "text": w.text(p)[:120]}
    w.attempt(p, "選了一檔之後再找下一檔", after)

    def us():
        w.go(p, "/stock/QQQ")
        w.shot(p, "A3-QQQ", False)
        return w.text(p)[:200]
    w.attempt(p, "個股頁 QQQ", us)


def screen(p):
    def liquid():
        w.go(p, "/screen?p=strong")
        a = p.locator(".count").first.inner_text()
        click(p, p.locator(".ntabs .n-tabs-tab", has_text="自選").first)
        time.sleep(.5)
        click(p, p.locator(".ntabs .n-tabs-tab", has_text="強勢股").first)
        time.sleep(.5)
        w.shot(p, "B1-strong-after-watch", False)
        return {"直接看強勢股": a, "看過自選再回強勢股": p.locator(".count").first.inner_text()}
    w.attempt(p, "看過自選之後 5,000 萬門檻被關掉", liquid)

    def picks():
        w.go(p, "/screen")
        click(p, p.locator(".fq"))
        p.keyboard.type("台積電")
        time.sleep(.6)
        click(p, p.locator(".n-base-select-option").first)
        time.sleep(.4)
        p.keyboard.press("Escape")
        click(p, p.locator(".head h1"))
        time.sleep(.3)
        click(p, p.locator(".ntabs .n-tabs-tab", has_text="強勢股").first)
        time.sleep(.6)
        w.shot(p, "B2-pick-then-strong", False)
        return {"count": p.locator(".count").first.inner_text(), "row": p.locator("tbody tr").first.inner_text(), "why": p.locator(".mk > .why").first.inner_text()}
    w.attempt(p, "選了台積電再切到強勢股", picks)

    def ind():
        w.go(p, "/screen")
        click(p, p.locator(".fsel"))
        time.sleep(.5)
        w.shot(p, "B3-ind-open", False)
        click(p, p.locator(".n-base-select-option:visible", has_text="半導體業").first)
        time.sleep(.4)
        click(p, p.locator(".head h1"))
        time.sleep(.4)
        w.shot(p, "B4-ind-picked", False)
        return p.locator(".count").first.inner_text()
    w.attempt(p, "選產業半導體", ind)

    def back():
        w.go(p, "/screen?p=high")
        p.evaluate("window.scrollTo(0, 700)")
        time.sleep(.3)
        y = p.evaluate("scrollY")
        click(p, p.locator("tbody tr td.stack a").nth(9))
        time.sleep(1.8)
        u = url(p)
        p.go_back()
        time.sleep(1.8)
        w.shot(p, "B5-back", False)
        return {"y": y, "stock": u, "back": url(p), "y2": p.evaluate("scrollY")}
    w.attempt(p, "選股點進個股再按上一頁", back)


def paper(p):
    def setup():
        w.go(p, "/paper")
        click(p, p.get_by_role("button", name="改開始日期或本金"))
        time.sleep(.5)
        r = p.evaluate("""() => { const f = (s) => { const b = document.querySelector(s).getBoundingClientRect(); return [Math.round(b.left), Math.round(b.right)] };
          return { vw: innerWidth, card: f('.status'), form: f('.setup'), btn: f('.setbtns button'), cancel: f('.setbtns button:last-child'), th: f('.stbl th:last-child') } }""")
        p.evaluate("window.scrollTo(500, 0)")
        r["scrollX"] = p.evaluate("scrollX")
        w.shot(p, "C1-setup", False)
        return r
    w.attempt(p, "模擬帳戶 改開始日期或本金 的按鈕在哪", setup)

    def nosame():
        errs0 = len(p.errs)

        def fix(route):
            r = route.fetch()
            d = r.json()
            for a in d["accounts"]:
                if a["id"] == "half":
                    a["same_as"] = None
            route.fulfill(response=r, body=json.dumps(d), headers={"content-type": "application/json"})
        p.route(re.compile(r"/api/paper$"), fix)
        w.go(p, "/paper")
        w.shot(p, "C2-half-differs", False)
        p.unroute(re.compile(r"/api/paper$"))
        return {"text": w.text(p, "body")[:400], "errs": p.errs[errs0:]}
    w.attempt(p, "一半一半持股和 0050 不同時（規則轉積極）打開模擬帳戶", nosame)


def journey(p):
    def exposure():
        w.go(p, "/exposure")
        a = w.text(p)
        click(p, p.get_by_role("button", name="看更多數字和說明"))
        time.sleep(.5)
        w.shot(p, "D1-exposure-more", False)
        b = w.text(p)
        click(p, p.get_by_role("button", name="收起"))
        return {"按之前": a, "按之後": b}
    w.attempt(p, "部位分析 沒持倉按看更多", exposure)

    def tabs():
        w.go(p, "/details")
        return p.evaluate("""() => { const b = document.querySelector('.metabs a.on').getBoundingClientRect(); return { left: b.left, right: b.right, vw: innerWidth, scroll: document.querySelector('.metabs').scrollLeft } }""")
    w.attempt(p, "策略回測 分頁有沒有捲進來", tabs)

    def zero():
        clear(p)
        w.go(p, "/today")
        click(p, p.get_by_role("button", name="台股都登記完了"))
        time.sleep(.6)
        t = p.locator(".n-dialog").inner_text()
        w.shot(p, "D2-zero-confirm", False)
        click(p, p.locator(".n-dialog").get_by_role("button", name="都登記完了"))
        time.sleep(1.2)
        w.shot(p, "D3-zero-done", False)
        a = {"dialog": t, "h1": p.locator("h1").inner_text(), "badge": p.locator("nav.tabs .badge").all_inner_texts()}
        click(p, p.locator("nav.tabs a").first)
        time.sleep(1.5)
        a["首頁今天卡"] = p.locator(".todaycard").inner_text()
        a["換頁後紅點"] = p.locator("nav.tabs .badge").all_inner_texts()
        w.shot(p, "D4-home-badge", False)
        w.go(p, "/")
        a["重新整理後紅點"] = p.locator("nav.tabs .badge").all_inner_texts()
        w.go(p, "/today")
        a["today"] = w.text(p)[:300]
        return a
    w.attempt(p, "0 檔就按登記完了", zero)

    def unknown():
        out = {}
        for word in ("9999", "鴻 海", "元大台灣50", "00631l"):
            clear(p)
            w.go(p, "/holdings")
            click(p, p.get_by_role("button", name="加入一檔"))
            click(p, p.locator(".addcard .picker input"))
            p.keyboard.type(word, delay=40)
            time.sleep(.9)
            o = p.locator(".n-base-select-option").all_inner_texts()
            click(p, p.locator(".addcard strong").first)
            p.get_by_label("股數").fill("10")
            p.get_by_label("均價").fill("50")
            click(p, p.get_by_role("button", name="加入", exact=True))
            time.sleep(1.2)
            w.shot(p, f"D5-{word.replace(' ', '')}", False)
            out[word] = {"建議": o[:3], "存成": [(h["stock_id"], h["market"], h.get("close")) for h in w.api(p, "GET", "/holdings")], "msg": p.locator(".msg").all_inner_texts()}
        return out
    w.attempt(p, "登記時沒點建議、直接打字就按加入", unknown)

    def today_bad():
        clear(p)
        w.api(p, "POST", "/holdings", {"stock_id": "台積電", "shares": 50, "cost": 1000, "bought_on": "2026-12-01"})
        w.go(p, "/today")
        w.shot(p, "D6-today-bad", False)
        t = w.text(p)[:500]
        w.go(p, "/exposure")
        w.shot(p, "D7-exposure-bad", False)
        return {"today": t, "exposure": w.text(p)[:400]}
    w.attempt(p, "只打名字存進去之後的今天頁、部位分析", today_bad)

    def nocost():
        clear(p)
        w.go(p, "/holdings")
        click(p, p.get_by_role("button", name="加入一檔"))
        click(p, p.locator(".addcard .picker input"))
        p.keyboard.type("0050", delay=40)
        time.sleep(.9)
        click(p, p.locator(".n-base-select-option").first)
        p.get_by_label("股數").fill("100")
        click(p, p.get_by_role("button", name="存好再登一檔"))
        time.sleep(1.2)
        w.shot(p, "D8-again", False)
        a = w.text(p)
        click(p, p.get_by_role("button", name="取消"))
        time.sleep(.4)
        w.shot(p, "D9-nocost", False)
        return {"再登一檔後": a, "取消後": w.text(p)}
    w.attempt(p, "均價空白、存好再登一檔", nocost)
    clear(p)


with w.page("phone") as p:
    stock_search(p)
    screen(p)
    paper(p)
    journey(p)
with w.page("small") as p:
    paper(p)
    for path, n in (("/", "home"), ("/today", "today"), ("/holdings", "holdings"), ("/stock/2330", "stock")):
        w.attempt(p, "360 " + path, lambda path=path, n=n: (w.go(p, path), w.shot(p, "E-" + n, False), w.outside(p))[-1])
with w.page("tablet") as p:
    paper(p)
with w.page("desktop") as p:
    stock_search(p)
    screen(p)
    journey(p)
