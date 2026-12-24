"""ruser 第三輪：每一頁能點的都點一次，記有沒有反應；加上第二輪看到的疑點逐一確認。只用虛構持股。"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import BAD, ETF3, MIX, OK, add_open, body, btn, expand, f, holds, mode, path, picker, says, seed, seen, typ  # noqa: E402
from kit import main_text, run_all  # noqa: E402

PRE = "2026-12-17 08:00:00"
LIST = """() => { let i = 0; const out = []; document.querySelectorAll('[data-r]').forEach(e => e.removeAttribute('data-r'));
  document.querySelectorAll('main button, main summary, main .n-tabs-tab, main a[href], main th.sortable, main .n-checkbox, main .n-base-selection, .tabs a').forEach(e => { if (!e.offsetParent || e.disabled) return;
    const r = e.getBoundingClientRect(); if (!r.width) return; e.setAttribute('data-r', i); out.push([i++, e.tagName + (e.classList.contains('n-tabs-tab') ? '.tab' : ''), (e.innerText || e.getAttribute('aria-label') || e.className).trim().replace(/\\s+/g, ' ').slice(0, 24)]); }); return out; }"""
SNAP = "() => [document.querySelector('main').innerHTML.replace(/data-r=\"\\d+\"/g, ''), location.pathname + location.search, document.querySelectorAll('.n-dialog, .n-popover, .n-base-select-menu, .n-date-panel, .n-message').length, scrollY]"
OPEN = {"/today": ["details.more > summary"], "/paper": [".card > summary"], "/holdings": [".head1"], "/stock/2330": [".morebox > summary"]}


def clicker(size, routes):
    def fn(e):
        seed(e, MIX + [("QQQ", 5, 594.2, "2026-07-01")], holdings_done=True, capital=500000)
        e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2317"]}, {"name": "觀察", "ids": ["0050"]}]})
        with e.page(size) as p:
            def ready(r):
                e.go(p, r, 0.7)
                for s in OPEN.get(r, []):
                    if p.locator(s).count():
                        p.locator(s).first.click()
                        time.sleep(0.6)
                return p.evaluate(LIST)
            for r in routes:
                def one(r=r):
                    L, done, odd, n = ready(r), set(), [], 0
                    for k in range(min(len(L), 70)):
                        i, tag, label = L[k]
                        key = (tag, re.sub(r"\d[\d.,]*|★|☆", "#", label)[:8])
                        if key in done or label in ("都登記完了",):
                            continue
                        done.add(key)
                        if len(done) > 32:
                            break
                        a = p.evaluate(SNAP)
                        m = len(p.errs)
                        try:
                            p.locator(f"[data-r='{i}']").first.click(timeout=2500)
                        except Exception as x:  # noqa: BLE001
                            odd.append([tag, label, "點不到：" + str(x).split("\n")[-3:][0][:120]])
                            L2 = ready(r)
                            continue
                        n += 1
                        time.sleep(0.55)
                        b = p.evaluate(SNAP)
                        if a[0] == b[0] and a[1] == b[1] and a[2] == b[2] and abs(a[3] - b[3]) < 3:
                            odd.append([tag, label, "沒反應"])
                        if len(p.errs) > m:
                            odd.append([tag, label, p.errs[m:][:2]])
                        if a[1] != b[1] or b[2] > a[2] or len(p.evaluate(LIST)) != len(L):
                            L2 = ready(r)
                            if len(L2) != len(L):  # 狀態變了（例如選了別組），照新的清單繼續
                                L = L2 if len(L2) > k else L
                    return {"點了": n, "怪的": odd}
                e.do(f"點遍 {size} {r}", one, p)
    return fn


def probes(e):
    seed(e, MIX, holdings_done=True, capital=500000)
    names = ("我的自選", "電腦新增的長名字組", "高股息觀察名單", "半導體設備")
    e.api("PUT", "/watchlists", {"lists": [{"name": n, "ids": ["2330"]} for n in names]})
    with e.page("phone") as p:
        def groups():
            out = {}
            for r in ("/screen?p=watch", "/stock"):
                e.go(p, r)
                Q = """() => { const w = document.querySelector('.wg'), b = w.querySelector('.v-x-scroll'), t = [...w.querySelectorAll('.n-tabs-tab')].at(-1).getBoundingClientRect(); return { 組列寬: Math.round(w.getBoundingClientRect().width), 捲動框: b && [b.clientWidth, b.scrollWidth], 最後一組: [Math.round(t.left), Math.round(t.right)], 畫面: innerWidth }; }"""
                a = p.evaluate(Q)
                b = p.locator(".wg .n-tabs-tab").first.bounding_box()
                c = p.context.new_cdp_session(p)
                y = b["y"] + b["height"] / 2
                c.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": 300, "y": y}]})
                for i in range(1, 13):
                    c.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": 300 - 20 * i, "y": y}]})
                    p.wait_for_timeout(16)
                c.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                p.wait_for_timeout(700)
                e.shot(p, "groups" + r[:6].replace("/", "_"))
                d = p.evaluate(Q)
                p.add_style_tag(content=".wg { grid-template-columns: minmax(0, 1fr); }")
                p.wait_for_timeout(500)
                e.shot(p, "groups-fix" + r[:6].replace("/", "_"))
                out[r] = {"一開始": a, "手指往左滑後": d, "加 minmax(0,1fr) 後": p.evaluate(Q)}
            return out
        e.do("自選 4 組滑得到嗎", groups, p)

        def three():
            e.api("PUT", "/watchlists", {"lists": [{"name": n, "ids": ["2330"]} for n in ("我的自選", "ETF 觀察名單", "半導體")]})
            e.go(p, "/screen?p=watch")
            e.shot(p, "groups3")
            return p.evaluate("() => [...document.querySelectorAll('.wg .n-tabs-tab')].map(x => [x.innerText, Math.round(x.getBoundingClientRect().left), Math.round(x.getBoundingClientRect().right)])")
        e.do("自選 3 組", three, p)

        def empty_time():
            e.go(p, "/holdings")
            e.px.rules = [{"p": "^/api/", "delay": 5}]
            e.go(p, "/holdings", 0, idle=False)
            out = []
            for _ in range(40):
                t = p.locator("p.waking").all_inner_texts()
                if t and (not out or out[-1][1] != t[0][:40]):
                    out.append([round(time.time() % 1000, 1), t[0][:40]])
                time.sleep(0.4)
            e.px.rules = []
            return out
        e.do("上次的數字（）是空的", empty_time, p)

        def lines():
            out = {}
            e.go(p, "/stock/2330")
            p.locator(".morebox > summary").click()
            time.sleep(0.6)
            t = p.locator(".sec", has_text="同產業比較").locator(".st")
            t.scroll_into_view_if_needed()
            t.screenshot(path=str(e.w.out / "probe-lines-before.png"))
            p.add_style_tag(content=".st th, .st td { background-clip: padding-box !important; }")
            time.sleep(0.3)
            t.screenshot(path=str(e.w.out / "probe-lines-after.png"))
            for u in ("/screen", "/?tab=rev", "/?tab=mv", "/exposure"):
                e.go(p, u)
                p.locator(".st").first.screenshot(path=str(e.w.out / f"probe-lines{re.sub(r'[^a-z]', '_', u)}.png"))
            return out
        e.do("表格第一欄的線", lines, p)

        def back():
            e.go(p, "/today")
            p.locator(".metabs a", has_text="持倉").click()
            time.sleep(0.8)
            expand(p, "2330")
            p.locator(".hl a[href^='/stock/']").click()
            time.sleep(1)
            a = path(p)
            p.go_back()
            time.sleep(1)
            r = [a, path(p), p.locator(".item.open strong").all_inner_texts()]
            p.locator(".metabs a", has_text="今天").click()
            time.sleep(0.8)
            e.api("PUT", "/settings", {"holdings_done": False})
            e.go(p, "/today")
            p.get_by_role("button", name="照券商庫存登記").click()
            time.sleep(1)
            r.append([path(p), "表單", p.locator(".addcard").count()])
            e.shot(p, "register-form")
            p.go_back()
            time.sleep(1)
            r.append(["上一頁", path(p)])
            p.go_forward()
            time.sleep(1)
            r.append(["下一頁", path(p), p.locator(".addcard").count()])
            return r
        e.do("來回", back, p)

        def trades():
            e.api("POST", f"/holdings/{e.api('GET', '/holdings')[0]['id']}/sell", {"shares": 100, "price": 86, "sold_on": "2026-12-15"})
            p.evaluate("localStorage.clear()")
            e.px.rules = [{"p": "^/api/trades", **BAD}]
            e.go(p, "/holdings")
            t = p.locator(".tip.error").all_inner_texts()
            e.px.rules = []
            btn(p, "再試一次").click()
            time.sleep(1)
            return [t, p.locator(".trade").count()]
        e.do("edge中9 賣出紀錄讀不到", trades, p)

        def bad_date():
            e.go(p, "/holdings")
            if not p.locator(".addcard").count():
                add_open(p)
            picker(p, "0056", True)
            typ(p, "股數", "100", ".addcard")
            i = f(p, "買進日期", ".addcard")
            out = {}
            for t in ("20251216", "2025/12/1", "114/12/20", "20301231", "abc"):
                i.click()
                p.keyboard.press("Control+a")
                p.keyboard.type(t, delay=15)
                p.keyboard.press("Tab")
                time.sleep(0.3)
                out[t] = i.input_value()
            btn(p, "加入", ".addcard").click()
            time.sleep(0.8)
            out["存"] = says(p)
            e.shot(p, "bad-date")
            btn(p, "取消", ".addcard").click()
            return out
        e.do("日期", bad_date, p)

    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def nums():
                """同一檔、總數在每一頁"""
                e.go(p, "/today")
                a = p.locator("a.mine").inner_text().replace("\n", " ")
                e.go(p, "/holdings")
                b = [p.locator(".total").inner_text().replace("\n", " ")] + [x.replace("\n", " ")[:90] for x in p.locator(".head1").all_inner_texts()]
                e.go(p, "/exposure")
                c = p.locator(".tiles").first.inner_text().replace("\n", " ")[:160]
                r = [x.replace("\n", " ") for x in p.locator(".st tbody tr").all_inner_texts()]
                d = []
                for s in ("0050", "00631L", "2330"):
                    e.go(p, f"/stock/{s}")
                    d.append(p.locator("a.mine").inner_text().replace("\n", " "))
                e.go(p, "/stock")
                h = p.evaluate("() => { const o = {}; return o; }")
                return {"今天": a, "持倉": b, "部位": [c, r], "個股": d}
            e.do(f"各頁數字 {size}", nums, p)

            def jumpy():
                out = {}
                for r in ("/today", "/paper", "/holdings", "/exposure", "/details", "/", "/?tab=sec", "/screen", "/stock/2330"):
                    e.go(p, r, 0.6)
                    out[r] = p.evaluate("() => { const h = document.querySelector('main h1').getBoundingClientRect(); return [Math.round(h.left), Math.round(h.top)]; }")
                return out
            e.do(f"標題位置 {size}", jumpy, p)

            def thru():
                """部位分析：拆開 ETF 晚到，下面的卡會不會往下跳"""
                e.px.rules = [{"p": "^/api/etf-lookthrough", "delay": 1.5}]
                e.go(p, "/exposure", 0, idle=False)
                p.wait_for_selector(".st")
                y = "() => Math.round([...document.querySelectorAll('h3')].find(x => x.innerText === '每一檔').getBoundingClientRect().top + scrollY)"
                a = p.evaluate(y)
                e.shot(p, "thru-before")
                time.sleep(2.5)
                b = p.evaluate(y)
                e.px.rules = []
                return [a, b]
            e.do(f"部位分析往下跳 {size}", thru, p)


R1, R2 = ["/today", "/holdings", "/paper", "/exposure"], ["/", "/?tab=sec", "/?tab=fl", "/?tab=rev", "/screen", "/screen?p=watch", "/stock", "/stock/2330", "/details"]
if __name__ == "__main__":
    run_all([(clicker("phone", R1), "ca", OK), (clicker("phone", R2), "cb", PRE), (clicker("desktop", R1), "cc", PRE), (clicker("desktop", R2), "cd", OK), (probes, "probe", OK)])
