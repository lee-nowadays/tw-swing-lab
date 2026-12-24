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



def misc(e):
    seed(e)
    base = {"capital": 500000, "plan": "half", "holdings_done": True}
    with e.page() as p:
        def sold():
            e.api("PUT", "/settings", base)
            e.go(p, "/holdings", 1)
            p.locator(".head1", has_text="0050").first.click()
            p.wait_for_selector(".hl"); time.sleep(0.6)
            p.locator(".hl .n-tabs-tab", has_text="賣出").first.click()
            p.locator(".hl").get_by_label("賣了幾股").fill("100")
            p.locator(".hl").get_by_label("成交價").fill("86")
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
                out[t] = {"清單": [o.replace("\n", " ") for o in opts], "說": p.locator(".msg").all_inner_texts(), "db": [[h["stock_id"], h["name"], h.get("close")] for h in e.api("GET", "/holdings")][3:]}
                e.go(p, "/stock", 1)
                p.locator(".find .picker input").fill(t); time.sleep(0.6); p.locator(".gobtn").click(); time.sleep(1.5)
                out[t]["個股頁"] = [p.evaluate("location.pathname"), p.locator(".n-message").all_inner_texts(), main_text(p, 60)]
            return out
        e.do("打完整名字", byname, p)



        def repaint():
            e.go(p, "/holdings", 1)
            p.get_by_role("button", name="加入一檔").first.click()
            wake = lambda: (p.evaluate("document.activeElement?.blur()"), p.evaluate("window.dispatchEvent(new Event('api-fresh'))"), time.sleep(1.2))
            n = len(e.px.log); wake()
            a = {"表單開著": [bar(p), sum(x["p"] == "/api/trades" for x in e.px.log[n:])]}
            p.locator(".addcard").get_by_role("button", name="取消").click(); time.sleep(0.4)
            n = len(e.px.log); wake()
            a["取消後再更新"] = [bar(p), sum(x["p"] == "/api/trades" for x in e.px.log[n:])]
            return a
        e.do("取消表單後畫面有重畫、提示還在嗎", repaint, p)

        def noold():
            e.go(p, "/stock", 0.5)
            p.context.set_offline(True)
            p.locator(".tabs a", has_text="選股").click(); time.sleep(1.5)
            a = [main_text(p, 80)]
            p.context.set_offline(False); time.sleep(4)
            return {"離線點選股": a, "連回來 4 秒": main_text(p, 80)}
        e.do("離線時打開沒存過的頁，再連線", noold, p)


def online(e):
    seed(e)
    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def go():
            out = []
            for r in ("/today", "/holdings", "/paper"):
                e.go(p, r, 0.8)
            for k in range(8):
                r = ("/today", "/holdings")[k % 2]
                c.set_offline(True)
                p.goto(e.base + r, wait_until="domcontentloaded"); time.sleep(1.8)
                a = bar(p)
                n = len(e.px.log)
                c.set_offline(False); time.sleep(4)
                out.append([r, a, bar(p), [f"{x['p']}" for x in e.px.log[n:]][:6]])
            return {"八次": out}
        e.do("離線開頁再連線", go, p)


run_all([(misc, "misc", NOW), (online, "online", NOW)])
