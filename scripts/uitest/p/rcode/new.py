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


# ---------- 設定 ----------
def sets(e):
    seed(e)
    e.api("PUT", "/settings", {"capital": 500000, "plan": "half", "holdings_done": True})

    with e.page() as p:
        def gaveup():
            e.go(p, "/today", 1)
            p.context.set_offline(True)
            cap(p, 611000)
            time.sleep(1.5)
            a = {"離線時說": said(p), "頂": bar(p)}
            ff(p, 6, 21, 61, 200)
            a["試完四次後"] = said(p)
            n = len(e.px.log)
            p.context.set_offline(False)
            time.sleep(3)
            ff(p, 300)
            a["連回來 5 分鐘"] = {"db": getcap(e), "說": said(p), "頂": bar(p), "期間的請求": [f"{x['m']} {x['p']}" for x in e.px.log[n:]]}
            e.shot(p, "gaveup")
            tabto(p, "持倉"); tabto(p, "今天")
            a["換頁再回來"] = getcap(e)
            p.reload(); time.sleep(3)
            a["重新整理"] = getcap(e)
            return a
        e.do("離線改本金、試完四次、再連線", gaveup, p)

    with e.page() as p:
        def expired():
            e.api("PUT", "/settings", {"capital": 500000, "plan": "half", "holdings_done": True})
            e.go(p, "/today", 1)
            e.px.rules = [{"p": "^/api/", "status": 401, "body": json.dumps({"detail": "需要登入"}).encode()}, {"p": "^/(today)?$", "status": 200, "ctype": "text/html; charset=utf-8", "body": LOGIN}]
            cap(p, 622000)
            time.sleep(3)
            a = {"畫面": p.locator("body").inner_text()[:80], "未存記號": ls(p, "settings_unsaved"), "這台存的": json.loads(ls(p, "settings") or "{}").get("capital")}
            e.px.rules = []
            e.go(p, "/today", 2)
            p.locator("details.more > summary").click()
            a["登入後"] = {"db": getcap(e), "畫面": p.get_by_label("台股本金").input_value()}
            return a
        e.do("登入過期時改本金", expired, p)

    with e.page() as p:
        def rate():
            e.api("PUT", "/settings", {"capital": 500000, "plan": "half", "holdings_done": True})
            e.go(p, "/today", 1)
            e.px.rules = [{"p": "^/api/settings", "status": 429, "ctype": "text/plain", "body": b"Too Many Requests"}]
            cap(p, 633000)
            time.sleep(1.5)
            a = {"說": said(p), "未存記號": ls(p, "settings_unsaved")}
            e.px.rules = []
            ff(p, 6, 21, 61)
            a["過 90 秒"] = [getcap(e), said(p)]
            p.reload(); time.sleep(2.5)
            a["重新整理"] = getcap(e)
            return a
        e.do("429 時改本金", rate, p)

    with e.page() as p:
        def older():
            e.api("PUT", "/settings", {"capital": 500000, "plan": "half", "holdings_done": True})
            e.go(p, "/today", 1)
            e.px.rules = [{"p": "^/api/settings", "m": "PUT", **BAD}]
            cap(p, 644000)
            time.sleep(1.5)
            e.go(p, "/screen", 0.5)
            e.api("PUT", "/settings", {"capital": 900000, "plan": "half", "holdings_done": True})  # 三天後在電腦改的
            e.px.rules = []
            p.context.clock.fast_forward("72:00:00")
            e.go(p, "/today", 2.5)
            return {"三天前沒存到 644000、之後電腦改成 900000，手機再打開": getcap(e)}
        e.do("舊的補送蓋掉別台新的", older, p)

    with e.page() as p:
        def both():
            e.api("PUT", "/settings", {"capital": 500000, "plan": "half", "holdings_done": False, "fee_discount": 0.6})
            e.go(p, "/today", 1)
            q = e.tab(p.context)
            e.go(q, "/today", 1)
            cap(p, 655000)
            q.locator("details.more > summary").click()
            i = q.get_by_label("手續費折扣"); i.click(); i.fill("2.8"); q.keyboard.press("Tab")
            time.sleep(2.5)
            s = e.api("GET", "/settings")
            n = len(e.px.log)
            time.sleep(5)
            return {"兩邊都在": [s["capital"], s["fee_discount"]], "之後 5 秒還在打": len(e.px.log) - n}
        e.do("兩個分頁改不同欄", both, p)

        def sold():
            e.api("PUT", "/settings", {"capital": 500000, "plan": "half", "holdings_done": True})
            e.go(p, "/holdings", 1)
            p.locator(".head1", has_text="0050").first.click()
            p.wait_for_selector(".hl"); time.sleep(0.6)
            p.locator(".hl .n-tabs-tab", has_text="賣出").first.click()
            for lab, v in (("股數", "100"), ("成交價", "70")):
                x = p.locator(".hl").get_by_label(lab, exact=False).first
                x.click(); x.fill(v)
            btns = p.locator(".hl button").all_inner_texts()
            p.locator(".hl").get_by_role("button", name=re.compile("記.*賣|賣出|記下")).last.click()
            time.sleep(1.5)
            e.px.rules = [{"p": "^/api/settings", "delay": 5, "times": 2, **BAD}]
            b = p.get_by_role("button", name="算進去")
            b.click(); time.sleep(1.5)
            a = {"按鈕": btns, "按了 1.5 秒": p.locator(".msg").all_inner_texts(), "問題還在": b.count()}
            time.sleep(5)
            a["失敗後"] = p.locator(".msg").all_inner_texts()
            e.px.rules = []
            ff(p, 6, 6)
            a["db"] = getcap(e)
            a["最後說"] = p.locator(".msg").all_inner_texts()
            e.shot(p, "sold")
            return a
        e.do("賣出算進本金、存很慢又失敗", sold, p)


# ---------- 快取和提示 ----------
def caches(e):
    seed(e)
    e.api("PUT", "/settings", {"capital": 500000, "plan": "half", "holdings_done": True})
    with e.page() as p:
        def warm():
            for r in ("/today", "/holdings", "/paper", "/screen", "/stock/2330"):
                e.go(p, r, 0.3)
        warm()

        def one():
            e.px.rules = [{"p": "^/api/forward", **BAD}]
            out = {}
            for r in ("/", "/screen", "/stock/2330", "/details", "/exposure"):
                e.go(p, r, 1)
                out[r] = bar(p)
            e.shot(p, "one-fails")
            e.px.rules = []
            return out
        e.do("只有 /forward 一支 502", one, p)

        def leave():
            e.px.rules = [{"p": "^/api/holdings", "delay": 7, **BAD}, {"p": "^/api/(today|paper|freshness|forward|trades)", "delay": 4}]
            e.go(p, "/holdings", 0, idle=False)
            time.sleep(3.3)
            a = bar(p)
            p.locator(".tabs a", has_text="選股").click()
            time.sleep(6.5)
            b = {"等": a, "換到選股後": bar(p), "選股畫面": main_text(p, 120)}
            e.shot(p, "left")
            e.px.rules = []
            return b
        e.do("等的時候換到選股，前一頁的失敗了", leave, p)

        def storm():
            out = {}
            for name, rule in (("全部 502", [{"p": "^/api/", **BAD}]), ("只有 /holdings 502", [{"p": "^/api/holdings", **BAD}]), ("/holdings 慢 4 秒 502", [{"p": "^/api/holdings", "delay": 4, **BAD}])):
                e.px.rules = [dict(r) for r in rule]
                for r in ("/today", "/holdings", "/screen", "/exposure"):
                    e.go(p, r, 0, idle=False)
                    time.sleep(6)
                    n = len(e.px.log)
                    ff(p, 30, 30, 60, 300)
                    out[f"{name} {r}"] = dict(Counter(x["p"] for x in e.px.log[n:]))
            e.px.rules = []
            return out
        e.do("失敗後放著 7 分鐘打了幾次", storm, p)

        def flags():
            def wake():
                p.evaluate("window.dispatchEvent(new Event('api-fresh'))"); time.sleep(1.2)
            out = {}
            e.go(p, "/paper", 1)
            for _ in range(4):
                p.get_by_role("button", name="改開始日期或本金").click()
                tabto(p, "持倉", 0.5)
                p.get_by_role("button", name="加入一檔").first.click()
                p.locator(".addcard").get_by_label("股數", exact=True).fill("12")
                tabto(p, "模擬帳戶", 0.5)
            tabto(p, "部位分析", 1)
            wake()
            out["開著表單離開 4 次後，別頁會自動更新（應該沒有提示）"] = bar(p)
            tabto(p, "持倉", 1)
            out["草稿還在"] = p.locator(".addcard").count()
            p.locator("h1").first.click()
            wake()
            out["表單開著：有提示"] = [bar(p), p.locator(".addcard").count()]
            p.locator(".addcard").get_by_role("button", name="取消").click()
            time.sleep(0.4)
            out["取消後"] = bar(p)
            p.locator("h1").first.click()
            wake()
            out["取消後又更新一次"] = bar(p)
            # 展開一檔、打一半、收起來
            tabto(p, "今天", 0.5); tabto(p, "持倉", 0.8)
            p.locator(".head1", has_text="0050").first.click(); time.sleep(0.8)
            x = p.locator(".hl").get_by_label("股數", exact=False).first
            x.fill("77"); time.sleep(0.2)
            p.locator(".head1", has_text="0050").first.click(); time.sleep(0.5)
            p.locator("h1").first.click()
            wake()
            out["明細打一半再收起來"] = bar(p)
            tabto(p, "今天", 0.8); wake()
            out["到今天頁"] = bar(p)
            return out
        e.do("editing 旗標", flags, p)

        def add1():
            out = {}
            e.api("PUT", "/settings", {"capital": 500000, "plan": "half", "holdings_done": False})
            p.context.clear_cookies()
            p.evaluate("localStorage.removeItem('settings')")
            e.go(p, "/today", 1)
            p.get_by_role("button", name="照券商庫存登記").click(); time.sleep(1.2)
            out["點了"] = [p.url.replace(e.base, ""), p.locator(".addcard").count(), p.locator(".msg").all_inner_texts()]
            e.shot(p, "add1")
            p.go_back(); time.sleep(1)
            out["上一頁"] = [p.url.replace(e.base, ""), main_text(p, 30)]
            p.go_forward(); time.sleep(1)
            out["下一頁"] = [p.url.replace(e.base, ""), p.locator(".addcard").count()]
            p.locator(".addcard").get_by_role("button", name="取消").click()
            # 後端睡著時
            e.go(p, "/today", 1)
            e.px.rules = [{"p": "^/api/", "delay": 5}]
            e.go(p, "/today", 0, idle=False)
            time.sleep(3.2)
            p.get_by_role("button", name="照券商庫存登記").click(); time.sleep(0.8)
            p.locator(".addcard").get_by_label("股數", exact=True).fill("33")
            p.locator("h1").first.click()
            time.sleep(8)
            out["睡著時點"] = [bar(p), p.locator(".addcard").count(), p.locator(".addcard").get_by_label("股數", exact=True).input_value()]
            e.px.rules = []
            return out
        e.do("今天頁→照券商庫存登記", add1, p)

        def invest():
            e.px.rules = [{"p": "^/api/stocks", "times": 2, **BAD}]
            e.go(p, "/today", 1)
            p.get_by_label("今天要投入多少錢").fill("50000"); time.sleep(0.4)
            a = [p.locator(".invest").inner_text()[-120:], bar(p)]
            time.sleep(5)
            e.px.rules = []
            tabto(p, "持倉"); tabto(p, "今天")
            return {"收盤價那次剛好失敗": a, "過 5 秒": a, "換頁回來": p.locator(".opt").count()}
        e.do("投入金額：收盤價讀一次失敗", invest, p)

        def offname():
            out = {}
            e.go(p, "/stock", 1)
            e.px.rules = [{"p": "^/api/stocks", "drop": True}]
            p.locator(".find .picker input").fill("鴻海"); p.locator(".gobtn").click(); time.sleep(1)
            out["個股頁"] = p.locator(".n-message").all_inner_texts()
            e.go(p, "/details", 1)
            p.locator(".stock input").fill("鴻海"); p.locator(".stock").get_by_role("button", name="看圖").click(); time.sleep(1)
            out["策略回測"] = p.locator(".stock .error").all_inner_texts()
            e.px.rules = []
            return out
        e.do("斷線時打名字", offname, p)

        def choose():
            e.go(p, "/paper", 1)
            e.px.rules = [{"p": "^/api/paper", "m": "GET", **BAD}]
            tabto(p, "今天")
            tabto(p, "模擬帳戶")
            a = [bar(p), main_text(p, 100)]
            e.px.rules = []
            return a
        e.do("模擬帳戶 502 給上次的", choose, p)

    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def minus():
                def fn(d):
                    for i, a in enumerate(d["accounts"]):
                        a.update(started_on="2026-10-01", equity=988000 - i * 700, capital=1000000, **{"return": -0.012 - i * 7e-4})
                        a["same_as"] = None
                    return d
                e.px.rules = [{"p": "^/api/paper$", "m": "GET", "fn": fn}]
                e.go(p, "/paper", 1)
                e.shot(p, "minus")
                e.px.rules = []
                return p.locator(".stbl tbody tr").all_inner_texts()
            e.do(f"負號 {size}", minus, p)


# ---------- 自選股 ----------
NTAB = """() => { const w = document.querySelector('.wg .n-tabs'), a = w.querySelector('.n-tabs-tab--active').getBoundingClientRect(), b = w.querySelector('.n-tabs-bar')?.getBoundingClientRect(), box = w.getBoundingClientRect();
  return { 型: w.className.includes('line') ? 'line' : 'segment', 選中: w.querySelector('.n-tabs-tab--active').innerText, 左右: [Math.round(a.left), Math.round(a.right)], 底線: b && [Math.round(b.left), Math.round(b.right)], 框: [Math.round(box.left), Math.round(box.right)], 頁寬: [document.documentElement.scrollWidth, innerWidth] } }"""


def lists(e):
    return {x["name"]: x["ids"] for x in e.api("GET", "/watchlists")["lists"]}


def watchs(e):
    five = [{"name": n, "ids": [i]} for n, i in (("我的自選", "2330"), ("電腦新增的組", "2317"), ("高股息觀察名單", "0056"), ("半導體設備", "3711"), ("長期存股", "0050"))]
    for size in ("phone", "small", "desktop"):
        with e.page(size) as p:
            def many():
                out = {}
                e.api("PUT", "/watchlists", {"lists": five})
                e.go(p, "/screen?p=watch", 1)
                out["打開"] = p.evaluate(NTAB)
                t = p.locator(".wg .n-tabs-tab")
                t.nth(4).click(); time.sleep(0.8)
                out["點第五組"] = p.evaluate(NTAB)
                e.shot(p, "many-5")
                e.go(p, "/stock", 1)
                out["換到個股頁"] = p.evaluate(NTAB)
                e.shot(p, "many-stock")
                p.get_by_role("button", name="＋ 新的一組").click()
                p.locator(".edit input").fill("剛剛新增的一組"); p.keyboard.press("Enter"); time.sleep(1.2)
                out["新增一組"] = p.evaluate(NTAB)
                e.shot(p, "many-6")
                p.get_by_role("button", name="改名").first.click()
                p.locator(".edit input").fill("短"); p.keyboard.press("Enter"); time.sleep(1.2)
                out["改名"] = p.evaluate(NTAB)
                for _ in range(3):
                    p.get_by_role("button", name="刪掉這組").click(); time.sleep(0.4)
                    p.locator(".n-popconfirm").get_by_role("button", name="刪掉").click(); time.sleep(1)
                out["刪三組後"] = [p.evaluate(NTAB), list(lists(e))]
                e.shot(p, "many-3")
                p.get_by_role("button", name="＋ 新的一組").click()
                p.locator(".edit input").fill("又加回第四組了"); p.keyboard.press("Enter"); time.sleep(1.2)
                out["三組變四組"] = p.evaluate(NTAB)
                e.shot(p, "many-4")
                return out
            e.do(f"多組 {size}", many, p)

    with e.page() as p:
        def fast():
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330"]}]})
            e.px.rules = [{"p": "^/api/watchlists", "delay": 0.8}]
            e.go(p, "/stock/2412", 1)
            s = p.locator("button.star")
            seen = []
            for _ in range(5):
                s.click(); time.sleep(0.25); seen.append(s.inner_text())
            time.sleep(10)
            a = {"連點 5 下": seen, "最後畫面": s.inner_text(), "db": lists(e)}
            e.px.rules = []
            return a
        e.do("慢的時候連點 ☆", fast, p)

        def lost():
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330"]}]})
            e.go(p, "/stock/2412", 1)
            e.px.rules = [{"p": "^/api/watchlists", "m": "PUT", "after": True, "times": 1, **BAD}]
            s = p.locator("button.star"); s.click(); time.sleep(1.2)
            a = {"其實存到了": lists(e), "畫面": s.inner_text(), "說": p.locator(".n-message").all_inner_texts()}
            s.click(); time.sleep(1.2)
            a["再點一次"] = [lists(e), s.inner_text()]
            return a
        e.do("存到了但回應丟掉", lost, p)

        def two():
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330"]}, {"name": "第二組", "ids": ["0050"]}]})
            q = e.tab(p.context)
            e.go(p, "/stock/2412", 1); e.go(q, "/stock/2317", 1)
            p.locator("button.star").click(); q.locator("button.star").click(); time.sleep(1.5)
            a = {"同時點": lists(e)}
            # 別台刪掉現在這一組
            e.go(q, "/stock", 1)
            q.locator(".wg .n-tabs-tab").nth(1).click(); time.sleep(0.3)
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2412", "2317"]}]})
            q.locator(".st .cellbtn").first.click(); time.sleep(1.2)
            a["別台刪掉這組後點 ★"] = [q.locator(".n-message").all_inner_texts(), q.evaluate(NTAB), lists(e), q.locator(".st tbody tr").count()]
            # 記得第二組、第一次讀失敗、馬上點 ☆
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330"]}, {"name": "第二組", "ids": ["0050"]}]})
            q.evaluate("localStorage.setItem('watch_cur', '1')")
            e.px.rules = [{"p": "^/api/watchlists", "m": "GET", "times": 1, **BAD}]
            e.go(q, "/stock/2454", 1)
            q.locator("button.star").click(); time.sleep(1.2)
            a["第一次讀失敗、記得第二組"] = [lists(e), q.locator("h1").inner_text()]
            return a
        e.do("兩個分頁、別台刪組", two, p)

    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def stale():
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330"]}]})
            e.go(p, "/stock/2412", 1.5); p.reload(); time.sleep(2.5)
            e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "0050", "0056"]}, {"name": "電腦加的組", "ids": ["2454"]}]})
            e.px.rules = [{"p": "^/api/watchlists", "m": "GET", "times": 1, "drop": True}]
            p.locator("button.star").click(); time.sleep(2)
            return {"sw": p.evaluate("!!navigator.serviceWorker.controller"), "電腦加的還在嗎": lists(e), "說": p.locator(".n-message").all_inner_texts(), "log": [f"{x['m']} {x.get('st')}" for x in e.px.log if "watchlists" in x["p"]][-6:]}
        e.do("自選：重讀斷線一次，service worker 給舊的", stale, p)


# ---------- 名字、分割 ----------
def names(e):
    s = e.api("GET", "/screener")
    i, n = s["cols"].index("id"), s["cols"].index("n")
    rows = [(r[i], r[n]) for r in s["data"] if r[n]]
    dup = {k for k, v in Counter(x[1] for x in rows).items() if v > 1}

    def one(x):
        r = e.api("GET", "/stocks?q=" + quote(x[1].upper()))
        if not isinstance(r, list):
            return [*x, r]
        hit = next((y["stock_id"] for y in r if (y["name"] or "").upper() == x[1].upper()), None)
        return None if hit == x[0] else [*x, len(r), hit]
    with ThreadPoolExecutor(8) as ex:
        bad = [x for x in ex.map(one, rows) if x]
    e.rec("打完整名字找不找得到", n=len(rows), 同名=sorted(dup)[:20], 找不到=bad[:40], 找不到幾檔=len(bad))
    q = sqlite3.connect(e.db)
    last = q.execute("select max(date) from prices").fetchone()[0]
    e.rec("分割資料", kinds=q.execute("select kind, count(*), sum(before_price is null or before_price = 0 or after_price is null) from corporate_actions group by 1").fetchall(),
          future=q.execute("select stock_id, date, kind, before_price, after_price from corporate_actions where date > ? limit 10", (last,)).fetchall(), last=last)
    out = []
    for (sid,) in q.execute("select distinct stock_id from corporate_actions where kind != 'dividend' and date > '2025-12-01'").fetchall():
        c = e.api("GET", f"/chart/{sid}")
        if "bars" not in c:
            out.append([sid, str(c)[:120]])
            continue
        b = [x["close"] for x in c["bars"] if x["close"]]
        raw = q.execute("select close from prices where stock_id = ? and close > 0 order by date desc limit 1", (sid,)).fetchone()[0]
        jump = max(abs(y / x - 1) for x, y in zip(b, b[1:]))
        if abs(b[-1] - raw) > 1e-6 or jump > 0.25 or any(x is None for x in b):
            out.append([sid, "末日", b[-1], raw, "最大一天", round(jump, 3)])
    e.rec("有分割減資的圖", 怪的=out[:30], n=len(out))


# ---------- 升級：舊版開著、換成新版 ----------
def upgrade(e):
    live = Path("/tmp/live-dist")
    new = SITE / "frontend/dist"
    e.px.pages = True
    old = e.old
    e.rec("檔案數", old=len(list((old / "assets").iterdir())), new=len(list((new / "assets").iterdir())))

    def swap(src):
        tmp = Path("/tmp/live-next"); shutil.rmtree(tmp, ignore_errors=True); shutil.copytree(src, tmp)
        bak = Path("/tmp/live-old"); shutil.rmtree(bak, ignore_errors=True)
        live.rename(bak); tmp.rename(live)

    LINKS = [("今天", "/today"), ("模擬帳戶", "/paper"), ("持倉", "/holdings"), ("部位分析", "/exposure"), ("策略回測", "/details")]
    CACHE = "async () => { const o = {}; for (const k of await caches.keys()) { const c = await caches.open(k); const ks = await c.keys(); const bad = []; for (const r of ks) { const x = await c.match(r); if (k.includes('assets') && (x.headers.get('content-type') || '').includes('html')) bad.push(new URL(r.url).pathname); } o[k] = [ks.length, bad]; } return o; }"
    seed(e)
    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def go():
            out = {}
            e.go(p, "/today", 1.5); p.reload(); time.sleep(2)
            out["舊版 index"] = p.evaluate("[...document.scripts].map(s => s.src.split('/').pop())")
            swap(new)
            n = len(p.errs)
            tabto(p, "持倉", 2)
            out["換版後，開著的舊畫面點持倉"] = [p.url.replace(e.base, ""), main_text(p, 60), p.errs[n:][:3]]
            e.shot(p, "old-tap")
            p.locator(".tabs a", has_text="市場").click(); time.sleep(1.5)
            out["再點市場"] = [p.url.replace(e.base, ""), main_text(p, 60)]
            out["快取"] = p.evaluate(CACHE)
            n = len(p.errs)
            e.go(p, "/today", 1.5)
            out["重開後 index"] = p.evaluate("[...document.scripts].map(s => s.src.split('/').pop())")
            for name, path in LINKS:
                tabto(p, name, 1.5)
                out["新 " + path] = [p.url.replace(e.base, ""), main_text(p, 50)]
            for r in ("/", "/screen", "/stock/2330"):
                e.go(p, r, 0.8)
            out["新版錯誤"] = p.errs[n:][:8]
            out["快取2"] = p.evaluate(CACHE)
            c.set_offline(True)
            for r in ("/", "/today", "/holdings", "/paper", "/exposure", "/details", "/screen", "/stock/2330"):
                with contextlib.suppress(Exception):
                    p.goto(e.base + r, wait_until="domcontentloaded")
                time.sleep(1.5)
                out["離線 " + r] = [bar(p), main_text(p, 60) if p.locator("main").count() else p.locator("body").inner_text()[:60]]
            c.set_offline(False)
            return out
        e.do("舊版開著時換成新版", go, p)

    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def poison():
            out = {}
            e.go(p, "/today", 1.5); p.reload(); time.sleep(2)
            e.px.rules = [{"p": "^/assets/HoldingsView.*js", "times": 1, **HTML}]
            n = len(p.errs)
            tabto(p, "持倉", 2)
            out["那一次拿到 HTML"] = [p.url.replace(e.base, ""), main_text(p, 40), p.errs[n:][:2], "規則用掉" if not e.px.rules[0]["times"] else "沒用到"]
            e.px.rules = []
            for k in (1, 2):
                p.reload(); time.sleep(2)
                tabto(p, "持倉", 2)
                out[f"好了之後第 {k} 次重開再點"] = [p.url.replace(e.base, ""), main_text(p, 40)]
            e.go(p, "/holdings", 2)
            out["直接開持倉網址"] = p.locator("body").inner_text()[:80]
            e.shot(p, "poison")
            out["快取"] = p.evaluate(CACHE)
            return out
        e.do("一個檔案被存成 HTML", poison, p)

        def flaky():
            e.go(p, "/today", 1.5)
            e.px.rules = [{"p": "^/assets/PaperView.*js", "times": 1, "drop": True}]
            tabto(p, "模擬帳戶", 2)
            a = [p.url.replace(e.base, ""), main_text(p, 40)]
            tabto(p, "模擬帳戶", 2)
            return {"換頁那一下斷線": a, "再點一次": [p.url.replace(e.base, ""), main_text(p, 40)]}
        e.do("換頁時網路斷一下", flaky, p)


def with_old():
    """舊版（origin/main）也 build 一份"""
    d = Path("/tmp/oldsite")
    r = subprocess.run(f"git worktree add -q --detach {d} origin/main && ln -s {SITE}/frontend/node_modules {d}/frontend/node_modules && cd {d}/frontend && npx vite build --logLevel warn",
                       shell=True, cwd=str(REPO), capture_output=True, text=True, timeout=240)
    print(r.stdout[-300:], r.stderr[-600:], flush=True)
    return d / "frontend/dist"


import kit  # noqa: E402

old = with_old()
if (old / "index.html").exists():
    shutil.copytree(old, "/tmp/live-dist")
Env0 = kit.Env


class Env2(Env0):
    def __init__(self, w, name, now=None):
        super().__init__(w, name, now, dist="/tmp/live-dist" if name == "upgrade" else None)
        self.old = old


kit.Env = Env2
G = [(sets, "sets", NOW), (caches, "caches", NOW), (watchs, "watchs", NOW), (names, "names", NOW), (upgrade, "upgrade", NOW)]
only = os.environ.get("ONLY")
run_all([g for g in G if not only or g[1] in only.split(",")])
