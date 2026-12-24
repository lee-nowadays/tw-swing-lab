"""新手走查第三輪：按一次有沒有反應、策略回測找股票、紅點。只用虛構持股。"""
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



def swallow(p):
    for last in ("股數最後填", "均價最後填"):
        for btn in ("加入", "存好再登一檔"):
            def f(last=last, btn=btn):
                clear(p)
                w.go(p, "/holdings")
                click(p, p.get_by_role("button", name="加入一檔"))
                click(p, p.locator(".addcard .picker input"))
                p.keyboard.type("0050", delay=60)
                time.sleep(1)
                click(p, p.locator(".n-base-select-option").first)
                time.sleep(.5)
                click(p, p.get_by_label("股數"))
                p.keyboard.type("100", delay=60)
                if last[0] == "均":
                    click(p, p.get_by_label("均價"))
                    p.keyboard.type("80", delay=60)
                time.sleep(.5)
                b = p.locator(".addcard").get_by_role("button", name=btn, exact=True)
                y0 = b.bounding_box()["y"]
                click(p, b)
                time.sleep(1.3)
                n1 = len(w.api(p, "GET", "/holdings"))
                r = {"按之前按鈕 y": y0, "按一次後筆數": n1, "msg": p.locator(".msg").all_inner_texts()}
                w.shot(p, f"F-{last[0]}-{btn}-1", False)
                if not n1 and b.count():
                    r["按之後按鈕 y"] = b.bounding_box()["y"]
                    click(p, b)
                    time.sleep(1.3)
                    r["再按一次後筆數"] = len(w.api(p, "GET", "/holdings"))
                return r
            w.attempt(p, f"{last}，按「{btn}」", f)


def details(p):
    def f():
        w.go(p, "/details")
        inp = p.locator(".stock .picker input")
        inp.scroll_into_view_if_needed()
        click(p, inp)
        p.keyboard.type("鴻海", delay=60)
        time.sleep(1)
        p.keyboard.press("Escape")
        click(p, p.get_by_role("button", name="看圖"))
        time.sleep(1.5)
        w.shot(p, "G1-details-name", False)
        return p.locator(".stock").inner_text()[:300]
    w.attempt(p, "策略回測 打名字按看圖", f)

    def g():
        w.go(p, "/details")
        r = p.evaluate("""() => { const o = {}; for (const s of ['stock','rules','ports','us','pats']) o[s] = Math.round(document.querySelector('.stack .' + s).getBoundingClientRect().top + scrollY); o.h = document.documentElement.scrollHeight; o.chars = document.querySelector('main').innerText.length; return o }""")
        click(p, p.locator(".prow").nth(2))
        time.sleep(1)
        w.shot(p, "G2-details-pick", False)
        r["按第三組後 scrollY"] = p.evaluate("scrollY")
        r["明細卡位置"] = p.evaluate("""() => { const e = document.querySelector('.ports > .card:last-child'); return e.innerText.slice(0,60) + ' top=' + Math.round(e.getBoundingClientRect().top) }""")
        return r
    w.attempt(p, "策略回測 各段位置、點一組", g)


def words(p):
    """各頁一打開看得到幾個字、幾個小字"""
    out = {}
    for r in ("/", "/screen", "/stock/2330", "/today", "/paper", "/holdings", "/exposure", "/details"):
        w.go(p, r)
        out[r] = p.evaluate("""() => { let all = 0, small = 0; const t = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
          while (t.nextNode()) { const n = t.currentNode, e = n.parentElement; if (!e.getClientRects().length || e.closest('table,svg,details:not([open])')) continue; const c = n.textContent.trim().length; all += c; if (parseFloat(getComputedStyle(e).fontSize) <= 13.1) small += c; } return [all, small] }""")
    w.rec("字數（全部、13px 以下）", size=str(p.size), out=out)


def today_on(p):
    """規則轉成積極（拿 00631L）那天，今天頁和 1 萬會寫什麼"""
    def fix(route):
        r = route.fetch()
        d = r.json()
        d["core"]["target"] = d["detail"]["etf_target"] = "00631L"
        d["light"], d["light_text"] = "green", "大盤偏強"
        d["etf_rule"].update(state="積極", line="規則目前是積極狀態（規則的做法是拿 00631L）。")
        route.fulfill(response=r, body=json.dumps(d), headers={"content-type": "application/json"})

    def f():
        p.route(re.compile(r"/api/today$"), fix)
        w.go(p, "/today")
        click(p, p.get_by_role("button", name="1 萬", exact=True))
        time.sleep(.8)
        w.shot(p, "H1-today-on")
        p.unroute(re.compile(r"/api/today$"))
        return p.locator(".invest").inner_text()
    w.attempt(p, "規則轉積極時的今天頁", f)


with w.page("phone") as p:
    swallow(p)
    details(p)
    words(p)
    today_on(p)
    clear(p)
with w.page("desktop") as p:
    swallow(p)
    details(p)
    words(p)
    clear(p)
