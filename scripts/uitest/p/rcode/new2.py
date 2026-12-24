"""rcode 新找的：設定補送、快取旗標、自選股合併、升級。只用虛構持股。"""
import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit import LOGIN, REPO, SITE, Proxy, main_text, run_all

NOW = "2026-12-16 21:30:00"
BAD = {"status": 502, "ctype": "text/html", "body": b"<html><body>Bad Gateway</body></html>"}
HTML = {"status": 200, "ctype": "text/html; charset=utf-8", "body": b"<!doctype html><html><body>index</body></html>"}


def seed(e, rows=(("0050", 3000, 60), ("00631L", 1000, 20.5), ("2330", 50, 1000))):
    for s, n, c in rows:
        e.api("POST", "/holdings", {"stock_id": s, "shares": n, "cost": c, "bought_on": "2026-11-02", "stop": None, "note": ""})


def bar(p):
    return p.locator("p.waking").all_inner_texts()


def ff(p, *secs):
    for s in secs:
        p.context.clock.fast_forward(s * 1000)
        time.sleep(1.2)


def cap(p, v):
    if not p.locator("details.more").get_attribute("open") and p.locator("details.more").get_attribute("open") != "":
        p.locator("details.more > summary").click()
    i = p.get_by_label("台股本金")
    i.click()
    i.fill(str(v))
    p.keyboard.press("Tab")


def getcap(e):
    return e.api("GET", "/settings").get("capital")


def tabto(p, name, t=1.2):
    p.locator(".metabs a", has_text=name).first.click()
    time.sleep(t)


def ls(p, k):
    return p.evaluate("(k) => localStorage.getItem(k)", k)


def said(p):
    return p.locator(".money .error").all_inner_texts() + [x for x in p.locator(".stale-line").all_inner_texts() if "存" in x]



def lists(e):
    return {x["name"]: x["ids"] for x in e.api("GET", "/watchlists")["lists"]}


NTAB = """() => { const w = document.querySelector('.wg .n-tabs'), a = w.querySelector('.n-tabs-tab--active').getBoundingClientRect(), b = w.querySelector('.n-tabs-bar')?.getBoundingClientRect(), box = w.getBoundingClientRect(), s = w.querySelector('.v-x-scroll');
  return { 型: w.className.includes('line') ? 'line' : 'segment', 選中: w.querySelector('.n-tabs-tab--active').innerText, 左右: [Math.round(a.left), Math.round(a.right)], 底線: b && [Math.round(b.left), Math.round(b.right)], 框: [Math.round(box.left), Math.round(box.right)], 可捲: s && [s.scrollLeft, s.clientWidth, s.scrollWidth], 頁寬: [document.documentElement.scrollWidth, innerWidth], 每個: [...w.querySelectorAll('.n-tabs-tab')].map(x => Math.round(x.getBoundingClientRect().left)) } }"""


def groups(e):
    nm = [("我的自選", "2330"), ("電腦新增的組", "2317"), ("高股息觀察名單", "0056"), ("半導體設備", "3711"), ("長期存股", "0050")]
    five = [{"name": n, "ids": [i]} for n, i in nm]
    for size in ("phone", "small"):
        with e.page(size) as p:
            def cannot():
                out = {}
                for k in (3, 4, 5):
                    e.api("PUT", "/watchlists", {"lists": five[:k]})
                    e.go(p, "/screen?p=watch", 1)
                    out[f"{k} 組"] = p.evaluate(NTAB)
                    e.shot(p, f"g{k}")
                    cdp = p.context.new_cdp_session(p)
                    b = p.locator(".wg .n-tabs").bounding_box()
                    cdp.send("Input.synthesizeScrollGesture", {"x": 200, "y": b["y"] + 15, "xDistance": -250, "gestureSourceType": "touch"}); time.sleep(0.5)
                    out[f"{k} 組 往左滑"] = p.evaluate(NTAB)["每個"]
                e.go(p, "/stock", 1)
                e.shot(p, "g5-stock")
                out["個股頁 5 組"] = p.evaluate(NTAB)
                return out
            e.do(f"多組滑不滑得到 {size}", cannot, p)

            def fixed():
                """.wg 加 grid-template-columns: minmax(0, 1fr) 之後"""
                out = {}
                css = ".wg { grid-template-columns: minmax(0, 1fr) !important }"
                e.api("PUT", "/watchlists", {"lists": five})
                e.go(p, "/screen?p=watch", 1)
                p.add_style_tag(content=css); time.sleep(0.5)
                out["打開"] = p.evaluate(NTAB)
                p.locator(".wg .n-tabs-tab").nth(4).click(); time.sleep(0.8)
                out["點第五組"] = p.evaluate(NTAB)
                e.shot(p, "g5-fixed")
                p.evaluate("(c) => { const s = document.createElement('style'); s.textContent = c; document.head.append(s); }", css)
                p.locator(".tabs a", has_text="個股").click(); time.sleep(1.2)
                out["到個股頁（記得第五組）"] = p.evaluate(NTAB)
                e.shot(p, "g5-fixed-stock")
                return out
            e.do(f"只加一行 CSS {size}", fixed, p)


def misc(e):
    seed(e)
    base = {"capital": 500000, "plan": "half", "holdings_done": True}
    with e.page() as p:
        def older():
            e.api("PUT", "/settings", base)
            e.go(p, "/today", 1)
            e.px.rules = [{"p": "^/api/settings", "m": "PUT", **BAD}]
            cap(p, 644000)
            time.sleep(1.5)
            e.go(p, "/screen", 0.5)
            e.api("PUT", "/settings", {**base, "capital": 900000})
            e.px.rules = []
            p.context.clock.fast_forward(72 * 3600 * 1000)
            e.go(p, "/today", 2.5)
            return {"三天前沒存到 644000、之後電腦改成 900000，手機再打開": getcap(e)}
        e.do("舊的補送蓋掉別台新的", older, p)

        def sold():
            e.api("PUT", "/settings", base)
            e.go(p, "/holdings", 1)
            p.locator(".head1", has_text="0050").first.click()
            p.wait_for_selector(".hl"); time.sleep(0.6)
            p.locator(".hl .n-tabs-tab", has_text="賣出").first.click()
            p.locator(".hl").get_by_label("賣了幾股").fill("100")
            p.locator(".hl").get_by_label("成交價").fill("70")
            p.get_by_role("button", name="記下賣出").click()
            time.sleep(1.5)
            q = p.locator("main").inner_text()[:260]
            e.px.rules = [{"p": "^/api/settings", "delay": 5, "times": 2, **BAD}]
            b = p.get_by_role("button", name="算進去")
            b.click(); time.sleep(1.5)
            a = {"問": q, "按了 1.5 秒": p.locator(".msg").all_inner_texts(), "問題還在": b.count()}
            e.shot(p, "sold-wait")
            time.sleep(5)
            a["失敗後"] = p.locator(".msg").all_inner_texts()
            e.px.rules = []
            ff(p, 6, 6)
            a["db"] = getcap(e)
            a["最後說"] = p.locator(".msg").all_inner_texts()
            e.shot(p, "sold")
            return a
        e.do("賣出算進本金、存很慢又失敗", sold, p)

        def flags():
            def wake():
                p.locator("h1").first.click()
                p.evaluate("document.activeElement?.blur()")
                p.evaluate("window.dispatchEvent(new Event('api-fresh'))"); time.sleep(1.2)
            out = {}
            e.go(p, "/paper", 1)
            for _ in range(4):
                p.get_by_role("button", name="改開始日期或本金").click()
                tabto(p, "持倉", 0.8)
                if not p.locator(".addcard").count():
                    p.get_by_role("button", name="加入一檔").first.click()
                p.locator(".addcard").get_by_label("股數", exact=True).fill("12")
                tabto(p, "模擬帳戶", 0.8)
            tabto(p, "部位分析", 1)
            wake()
            out["開著表單離開 4 次後，別頁會自動更新（應該沒有提示）"] = bar(p)
            tabto(p, "持倉", 1)
            out["草稿還在"] = p.locator(".addcard").count()
            wake()
            out["表單開著：有提示"] = [bar(p), p.locator(".addcard").count()]
            p.locator(".addcard").get_by_role("button", name="取消").click()
            time.sleep(0.4)
            out["取消後"] = bar(p)
            wake()
            out["取消後又更新一次（畫面已經重畫）"] = bar(p)
            tabto(p, "今天", 0.5); tabto(p, "持倉", 0.8)
            p.locator(".head1", has_text="0050").first.click(); time.sleep(0.8)
            p.locator(".hl .n-tabs-tab", has_text="加買").first.click()
            p.locator(".hl").get_by_label("買了幾股").fill("77"); time.sleep(0.2)
            wake()
            out["明細打一半"] = [bar(p), p.locator(".hl").get_by_label("買了幾股").input_value()]
            p.locator(".head1", has_text="0050").first.click(); time.sleep(0.5)
            wake()
            out["收起來後"] = bar(p)
            tabto(p, "今天", 0.8); wake()
            out["到今天頁"] = bar(p)
            return out
        e.do("editing 旗標", flags, p)

        def leave():
            e.px.rules = [{"p": "^/api/holdings", "delay": 7, **BAD}, {"p": "^/api/(today|paper|freshness|forward|trades)", "delay": 4}]
            e.go(p, "/holdings", 0, idle=False)
            time.sleep(3.3)
            a = bar(p)
            p.locator(".tabs a", has_text="選股").click()
            time.sleep(16)
            b = {"等": a, "換到選股 16 秒後": bar(p), "選股畫面": main_text(p, 90)}
            e.shot(p, "left")
            e.px.rules = []
            return b
        e.do("等的時候換到選股，前一頁的失敗了", leave, p)

        def byname():
            out = {}
            for t in ("統一", "神達", "好樂迪"):
                e.go(p, "/holdings", 1)
                if p.locator(".addcard").count():
                    p.locator(".addcard").get_by_role("button", name="取消").click()
                p.get_by_role("button", name="加入一檔").first.click()
                x = p.locator(".addcard .picker input")
                x.click(); x.fill(t); time.sleep(1)
                opts = p.locator(".n-base-select-option").all_inner_texts()
                p.keyboard.press("Escape")
                p.locator(".addcard").get_by_label("股數", exact=True).fill("10")
                p.locator(".addcard").get_by_label("均價", exact=True).fill("50")
                time.sleep(0.3)
                p.locator(".addcard").get_by_role("button", name=re.compile("^加入")).last.click(); time.sleep(1.5)
                e.shot(p, "name-" + t)
                out[t] = {"清單": [o.replace("\n", " ") for o in opts], "說": p.locator(".msg").all_inner_texts(), "db": [[h["stock_id"], h["name"], h["close"]] for h in e.api("GET", "/holdings")][3:]}
                e.go(p, "/stock", 1)
                p.locator(".find .picker input").fill(t); time.sleep(0.6); p.locator(".gobtn").click(); time.sleep(1.5)
                out[t]["個股頁"] = [p.evaluate("location.pathname"), p.locator(".n-message").all_inner_texts(), main_text(p, 60)]
            return out
        e.do("打完整名字", byname, p)


def login(e):
    """密碼門（functions/_middleware.js）：登入過期時 /assets 也回密碼頁（200、HTML），/api 回 401"""
    e.px.pages = True
    seed(e)
    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def go():
            e.go(p, "/today", 1.5); p.reload(); time.sleep(2)
            L = {"status": 200, "ctype": "text/html; charset=utf-8", "body": LOGIN}
            e.px.rules = [{"p": "^/api/", "status": 401, "body": json.dumps({"detail": "需要登入"}).encode()}, {"p": "^/(assets/.*|today|holdings|)$", **L}]
            tabto(p, "持倉", 2)
            a = {"登出後點持倉": [p.evaluate("location.pathname"), p.locator("body").inner_text()[:50]]}
            p.reload(); time.sleep(1.5)
            a["重開"] = p.locator("body").inner_text()[:50]
            e.px.rules = []
            e.go(p, "/today", 2)
            a["登入後今天頁"] = main_text(p, 40)
            tabto(p, "持倉", 2)
            a["登入後點持倉"] = [p.evaluate("location.pathname"), main_text(p, 60)]
            e.go(p, "/holdings", 2)
            a["直接開 /holdings"] = p.locator("body").inner_text()[:60]
            e.shot(p, "after-login")
            return a
        e.do("登入過期時點了沒開過的頁", go, p)


run_all([(groups, "groups", NOW), (misc, "misc", NOW), (login, "login", NOW)])
