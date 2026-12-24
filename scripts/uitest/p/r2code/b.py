import sys, time, re, json, os, shutil, contextlib, subprocess
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from load import load
N = load("rcode/new.py")   # 會順便 build 舊版（origin/main）
import kit  # rcode/kit.py
from kit import SITE, LOGIN, main_text, run_all
N2, N3 = load("rcode/new2.py"), load("rcode/new3.py")
globals().update({k: N[k] for k in ("NOW", "BAD", "HTML", "seed", "bar", "ff", "cap", "getcap", "tabto", "ls", "said", "lists", "old")})
NEW = SITE / "frontend/dist"


def docs(e, n=0):
    """整頁重新打開幾次（代理看到的 html 請求）"""
    return [x["p"] for x in e.px.log[n:] if x["m"] == "GET" and not re.match(r"/(api|assets|icons|sw\.js|manifest)", x["p"])]


def look(p):
    with contextlib.suppress(Exception):
        return [p.url.split("/", 3)[-1], main_text(p, 70) if p.locator("main").count() else "沒有 main：" + p.locator("body").inner_text()[:80]]
    return [p.url, "讀不到畫面"]


VIS = """(v) => { Object.defineProperty(document, 'visibilityState', {value: v, configurable: true}); document.dispatchEvent(new Event('visibilitychange')); }"""


def onerr(e):
    """main.js 的 router.onError"""
    seed(e)
    A = r"^/assets/{}.*js"
    for sw in ("allow", "block"):
        tag = "有 sw" if sw == "allow" else "沒 sw"
        with e.ctx("phone", sw=sw) as c:
            p = e.tab(c)

            def start(r="/today"):
                e.px.rules = []
                p.goto(e.base + r, wait_until="domcontentloaded"); time.sleep(1.5)
                p.evaluate("sessionStorage.clear()")
                if sw == "allow":
                    p.evaluate("async () => { for (const k of await caches.keys()) if (k.includes('assets')) { const c = await caches.open(k); for (const r of await c.keys()) if (/HoldingsView|PaperView|ExposureView|DetailsView/.test(r.url)) await c.delete(r); } }")
                p.goto(e.base + r, wait_until="domcontentloaded"); time.sleep(1.8)
                p.evaluate("sessionStorage.clear()")
                return len(e.px.log)

            def once():
                n = start(); e.px.rules = [{"p": A.format("PaperView"), "times": 1, "drop": True}]
                tabto(p, "模擬帳戶", 3); return [look(p), docs(e, n)]
            e.do(f"{tag} 檔案斷一次", once, p)

            def html():
                n = start(); e.px.rules = [{"p": A.format("PaperView"), **HTML}]
                tabto(p, "模擬帳戶", 4); a = [look(p), docs(e, n)]; e.shot(p, f"html-{sw}")
                time.sleep(3); a.append(["再等 3 秒", docs(e, n)])
                if p.locator(".tabs a").count():
                    p.locator(".tabs a", has_text="我的").click(); time.sleep(1.5); a.append(["點我的", look(p)])
                    ff(p, 30)
                    if p.locator(".metabs a").count():
                        tabto(p, "模擬帳戶", 2); a.append(["30 秒後再點", look(p), docs(e, n)])
                    ff(p, 61)
                    if p.locator(".metabs a").count():
                        tabto(p, "模擬帳戶", 3); a.append(["過一分鐘再點", look(p), docs(e, n)])
                e.px.rules = []
                p.reload(); time.sleep(2); a.append(["好了之後重新整理", look(p)])
                return a
            e.do(f"{tag} 檔案一直拿到網頁（會不會一直重來）", html, p)

            def down():
                n = start(); e.px.rules = [{"p": ".*", "drop": True}]
                before = look(p); tabto(p, "部位分析", 4)
                a = {"之前": before, "點了沒開過的頁（onLine 是 true，其實網路不通）": look(p), "整頁重開": docs(e, n)}; e.shot(p, f"down-{sw}")
                if p.locator(".tabs a").count():
                    p.locator(".tabs a", has_text="我的").click(); time.sleep(2); a["再點我的"] = look(p); e.shot(p, f"down2-{sw}")
                e.px.rules = []; time.sleep(3); a["網路好了，不動它"] = look(p)
                if p.locator(".tabs a").count():
                    p.locator(".tabs a", has_text="我的").click(); time.sleep(2); a["網路好了點我的"] = look(p)
                return a
            e.do(f"{tag} 訊號爛（onLine 是 true）點沒開過的頁", down, p)

            def assetsdown():
                n = start(); e.px.rules = [{"p": "^/assets/", "status": 503, "ctype": "text/plain", "body": b"x"}]
                tabto(p, "部位分析", 4); a = [look(p), docs(e, n)]; e.shot(p, f"a503-{sw}")
                e.px.rules = []; return a
            e.do(f"{tag} 檔案暫時 503", assetsdown, p)

            def offline():
                n = start(); c.set_offline(True); before = look(p)
                tabto(p, "部位分析", 2); a = [before, look(p)]; c.set_offline(False); time.sleep(2)
                tabto(p, "部位分析", 3); a += ["連回來再點", look(p), docs(e, n)]; return a
            e.do(f"{tag} 離線（onLine 是 false）", offline, p)

            def direct():
                n = start(); e.px.rules = [{"p": A.format("HoldingsView"), "times": 1, "drop": True}]
                p.goto(e.base + "/holdings", wait_until="domcontentloaded"); time.sleep(3.5); return [look(p), docs(e, n)]
            e.do(f"{tag} 直接開持倉，檔案斷一次", direct, p)

            def redirect():
                n = start(); e.px.rules = [{"p": A.format("PaperView"), "times": 1, "drop": True}]
                p.goto(e.base + "/forward", wait_until="domcontentloaded"); time.sleep(3.5); a = [look(p), docs(e, n)]
                p.evaluate("sessionStorage.clear()"); e.px.rules = [{"p": A.format("PaperView"), "times": 1, "drop": True}]; n = len(e.px.log)
                if sw == "allow": p.evaluate("async () => { for (const k of await caches.keys()) if (k.includes('assets')) { const c = await caches.open(k); for (const r of await c.keys()) if (/PaperView/.test(r.url)) await c.delete(r); } }")
                p.goto(e.base + "/paper#forward", wait_until="domcontentloaded"); time.sleep(3.5); return [a, "直接開 /paper#forward", look(p), docs(e, n)]
            e.do(f"{tag} 帶 # 的網址", redirect, p)


def swap_to(src, live):
    t = Path(str(live) + "-next"); shutil.rmtree(t, ignore_errors=True); shutil.copytree(src, t)
    b = Path(str(live) + "-old"); shutil.rmtree(b, ignore_errors=True); Path(live).rename(b); t.rename(live)


def rev(e):
    """新版開著時又換版（這次的 onError 在別的版本上線時救不救得到）"""
    e.px.pages = True; seed(e)
    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def go():
            e.go(p, "/today", 1.5); p.reload(); time.sleep(2); a = {"現在": p.evaluate("[...document.scripts].map(s => s.src.split('/').pop())")}
            swap_to(old, e.live); n = len(e.px.log)
            tabto(p, "持倉", 3.5); a["換版後點持倉"] = [look(p), docs(e, n), p.evaluate("[...document.scripts].map(s => s.src.split('/').pop())")]
            tabto(p, "部位分析", 2); a["接著點部位分析"] = look(p)
            return a
        e.do("新版開著時換成別的版本", go, p)


def swver(e):
    """sw v2 → v3：第一次開之後馬上離線；第一次裝；升級時的設定和資料"""
    e.px.pages = True; seed(e)
    K = "async () => { const o = {}; for (const k of await caches.keys()) o[k] = (await (await caches.open(k)).keys()).length; return o; }"
    R = ("/today", "/holdings", "/", "/paper", "/exposure", "/screen", "/stock/2330")

    def off(p, c):
        c.set_offline(True); o = {}
        for r in R:
            with contextlib.suppress(Exception): p.goto(e.base + r, wait_until="domcontentloaded")
            time.sleep(1.2); o[r] = look(p)
        c.set_offline(False); return o
    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def up():
            for r in R: e.go(p, r, 0.8)
            e.go(p, "/today", 0.8); cap(p, 543210); time.sleep(1.5)
            a = {"舊版離線": off(p, c), "舊快取": p.evaluate(K)}
            swap_to(NEW, e.live)
            e.go(p, "/today", 2.5); a["新版開一次（只開今天頁）"] = [look(p), p.evaluate(K), getcap(e)]
            a["接著離線"] = off(p, c); e.shot(p, "up-offline")
            e.go(p, "/today", 2); a["再上線開第二次"] = p.evaluate(K)
            for r in R: e.go(p, r, 0.8)
            a["每頁都開過後"] = p.evaluate(K); a["再離線"] = off(p, c)
            return a
        e.do("舊版 → 新版", up, p)
    with e.ctx("phone", sw="allow") as c:
        p = e.tab(c)

        def first():
            e.go(p, "/today", 2.5); a = {"第一次開": [look(p), p.evaluate(K)]}; a["馬上離線"] = off(p, c)
            e.go(p, "/today", 2); a["第二次"] = p.evaluate(K); a["再離線"] = off(p, c); return a
        e.do("第一次裝新版", first, p)


def resend(e):
    seed(e)
    base = {"capital": 500000, "plan": "half", "holdings_done": True, "fee_discount": 0.6}
    st = lambda n: [f"{x['m']} {x.get('st')}" for x in e.px.log[n:] if x["p"].startswith("/api/settings")]  # noqa: E731
    with e.page() as p:
        def fresh():
            e.px.rules = []; e.api("PUT", "/settings", base); p.evaluate("() => { try { localStorage.clear() } catch {} }"); e.go(p, "/today", 1)
        e.go(p, "/today", 1)

        def quick():
            fresh(); p.context.set_offline(True); cap(p, 611000); time.sleep(1.2); ff(p, 6, 21, 61, 200); n = len(e.px.log)
            p.context.set_offline(False); time.sleep(2.5); a = {"3 秒內": [getcap(e), said(p), st(n)]}
            ff(p, 300); a["5 分鐘後共打"] = st(n)
            for _ in range(3): p.evaluate(VIS, "hidden"); p.evaluate(VIS, "visible"); time.sleep(0.5)
            a["存好後切換三次"] = st(n); return a
        e.do("離線改、連回來馬上送", quick, p)

        def vis():
            fresh(); e.px.rules = [{"p": "^/api/settings", **BAD}]; cap(p, 622000); time.sleep(1.2); ff(p, 6, 21, 61, 200); n = len(e.px.log)
            for _ in range(5): p.evaluate(VIS, "hidden"); p.evaluate(VIS, "visible"); time.sleep(0.6)
            a = {"還是 502，切換五次": st(n)}; ff(p, 6, 21, 61, 300); a["之後 6 分鐘"] = st(n)
            e.px.rules = []; n = len(e.px.log); p.evaluate(VIS, "hidden"); p.evaluate(VIS, "visible"); time.sleep(1.5)
            a["好了，切回來"] = [getcap(e), said(p), st(n)]; return a
        e.do("後端壞著時一直切換", vis, p)

        def r422():
            fresh(); e.px.rules = [{"p": "^/api/settings", "m": "PUT", "status": 422, "body": b'{"detail":"x"}'}]; cap(p, 633000); time.sleep(1.2); n = len(e.px.log)
            for _ in range(4): p.evaluate(VIS, "hidden"); p.evaluate(VIS, "visible"); time.sleep(0.6)
            a = {"網站不收的值，切換四次": st(n), "說": said(p)}; e.px.rules = []; return a
        e.do("422 之後切換", r422, p)

        def other():
            fresh(); p.context.set_offline(True); cap(p, 644000); time.sleep(1)
            e.api("PUT", "/settings", {**base, "fee_discount": 0.28, "capital": 900000})
            p.context.set_offline(False); time.sleep(2.5); s = e.api("GET", "/settings")
            return {"別台改了本金 900000 和折扣 0.28；這台離線改本金 644000，連回來": [s["capital"], s["fee_discount"]]}
        e.do("別台同時改", other, p)

        def long():
            fresh(); p.context.set_offline(True); cap(p, 655000); time.sleep(1); p.evaluate(VIS, "hidden"); ff(p, 900); p.context.set_offline(False); n = len(e.px.log); p.evaluate(VIS, "visible"); time.sleep(3)
            if p.locator("details.more").get_attribute("open") is None: p.locator("details.more > summary").click()
            a = [getcap(e), p.get_by_label("台股本金").input_value(), st(n)]
            e.px.rules = [{"p": "^/api/settings", "m": "GET", "delay": 1.5}]
            return a
        e.do("背景 15 分鐘回來（同時整頁重抓和補送）", long, p)

        def race():
            """補送的 PUT 先好、整頁重抓的 GET 後到，畫面會不會跳回舊的"""
            fresh(); p.context.set_offline(True); cap(p, 666000); time.sleep(1); p.evaluate(VIS, "hidden"); ff(p, 900)
            k = {"n": 0}

            def fn(d): return d
            e.px.rules = [{"p": "^/api/settings", "m": "GET", "times": 1, "after": True, "delay": 0.1}, {"p": "^/api/settings", "m": "GET", "times": 1, "after": True, "delay": 2.5}]
            p.context.set_offline(False); n = len(e.px.log); time.sleep(0.1); p.evaluate(VIS, "visible"); time.sleep(5)
            e.px.rules = []
            if p.locator("details.more").get_attribute("open") is None: p.locator("details.more > summary").click()
            return {"db": getcap(e), "畫面": p.get_by_label("台股本金").input_value(), "請求": st(n)}
        e.do("補送和重抓撞在一起", race, p)

    with e.page() as p:
        def late():
            e.px.rules = []; e.api("PUT", "/settings", base); e.go(p, "/holdings", 1)
            p.locator(".head1", has_text="0050").first.click(); p.wait_for_selector(".hl"); time.sleep(0.6)
            p.locator(".hl .n-tabs-tab", has_text="賣出").first.click()
            p.locator(".hl").get_by_label("賣了幾股").fill("100"); p.locator(".hl").get_by_label("成交價").fill("86"); p.get_by_role("button", name="記下賣出").click(); time.sleep(1.5)
            e.px.rules = [{"p": "^/api/settings", "times": 1, **BAD}]; p.get_by_role("button", name="算進去").click(); time.sleep(1.5); a = [p.locator(".msg").all_inner_texts()]
            e.px.rules = []; ff(p, 6); time.sleep(1); return a + [p.locator(".msg").all_inner_texts(), getcap(e)]
        e.do("本金晚一點才存到，那句有跟著變", late, p)


def tabbar(e):
    """自選多組：改用 TabBar 之後"""
    five = [{"name": n, "ids": [i]} for n, i in (("我的自選", "2330"), ("電腦新增的組", "2317"), ("高股息觀察名單", "0056"), ("半導體設備", "3711"), ("長期存股", "0050"))]
    J = """() => { const w = document.querySelector('.wg .n-tabs'), a = w.querySelector('.n-tabs-tab--active').getBoundingClientRect(), b = w.querySelector('.n-tabs-bar')?.getBoundingClientRect(), s = w.querySelector('.v-x-scroll');
      return { 選中: w.querySelector('.n-tabs-tab--active').innerText, 左右: [Math.round(a.left), Math.round(a.right)], 底線: b && [Math.round(b.left), Math.round(b.right)], 捲: s && [s.scrollLeft, s.clientWidth, s.scrollWidth], 頁寬: [document.documentElement.scrollWidth, innerWidth], 說: document.querySelector('.wg .ops .muted').innerText, 表: [...document.querySelectorAll('.st tbody tr')].map(r => r.innerText.replace(/\\s+/g, ' ').slice(0, 14)) } }"""
    for size in ("phone", "small", "desktop"):
        with e.page(size) as p:
            def go():
                e.api("PUT", "/watchlists", {"lists": five}); e.go(p, "/screen?p=watch", 1); o = {"打開": p.evaluate(J)}
                p.locator(".wg .n-tabs-tab").nth(3).click(); time.sleep(0.8); o["點第四組"] = p.evaluate(J)
                if size != "desktop":
                    b = p.locator(".wg .n-tabs").bounding_box(); p.context.new_cdp_session(p).send("Input.synthesizeScrollGesture", {"x": 200, "y": b["y"] + 15, "xDistance": -300, "gestureSourceType": "touch"}); time.sleep(0.5)
                p.locator(".wg .n-tabs-tab").nth(4).click(); time.sleep(0.8); o["滑過去點第五組"] = p.evaluate(J); e.shot(p, "wg5")
                p.reload(); time.sleep(1.8); o["重新打開"] = p.evaluate(J)
                e.go(p, "/stock", 1.2); o["個股頁"] = p.evaluate(J); e.shot(p, "wg5-stock")
                p.get_by_role("button", name="改名").first.click(); p.locator(".edit input").fill("短"); p.keyboard.press("Enter"); time.sleep(1.2); o["改名"] = p.evaluate(J)
                for k in range(3):
                    p.get_by_role("button", name="刪掉這組").click(); time.sleep(0.4); p.locator(".n-popconfirm").get_by_role("button", name="刪掉").click(); time.sleep(1.1); o[f"刪 {k + 1} 組"] = p.evaluate(J)
                p.get_by_role("button", name="＋ 新的一組").click(); p.locator(".edit input").fill("名字很長很長很長的一組喔"); p.keyboard.press("Enter"); time.sleep(1.2); o["加長名字"] = p.evaluate(J)
                o["db"] = lists(e); return o
            e.do(f"自選 {size}", go, p)


E1 = kit.Env


class Env3(E1):
    def __init__(self, w, name, now=None):
        if name in ("rev", "swver"):
            self.live = f"/tmp/live-{name}"; shutil.copytree(NEW if name == "rev" else old, self.live)
            N["Env0"].__init__(self, w, name, now, dist=self.live); self.old = old
        else:
            super().__init__(w, name, now)


kit.Env = Env3
print(subprocess.run(["git", "-C", str(SITE), "log", "--oneline", "-1"], capture_output=True, text=True).stdout, flush=True)
G = [(N["caches"], "caches", NOW), (onerr, "onerr", NOW), (resend, "resend", NOW), (N["sets"], "sets", NOW), (N["upgrade"], "upgrade", NOW), (swver, "swver", NOW), (rev, "rev", NOW), (tabbar, "tabbar", NOW),
     (N["watchs"], "watchs", NOW), (N["names"], "names", NOW), (N2["misc"], "misc2", NOW), (N2["login"], "login", NOW), (N3["misc"], "misc3", NOW), (N3["online"], "online", NOW)]
run_all(G)
