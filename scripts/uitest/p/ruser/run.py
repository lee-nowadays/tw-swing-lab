"""ruser 第四輪：模擬帳戶點遍、幾個疑點最後確認。"""
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import BAD, ETF3, MIX, OK, btn, expand, mode, says, seed, typ  # noqa: E402
from kit import run_all  # noqa: E402

def go(e):
    seed(e, MIX, holdings_done=True, capital=500000)
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def paper():
                e.go(p, "/paper", 1)
                r = []
                for s in p.locator("main > details > summary, main .card > summary").all():
                    if not s.is_visible():
                        continue
                    n = len(p.locator("main").inner_text())
                    s.click(timeout=3000)
                    time.sleep(0.4)
                    r.append([s.inner_text()[:20], len(p.locator("main").inner_text()) - n])
                for i in range(p.locator(".plans button").count()):
                    b = p.locator(".plans button").nth(i)
                    b.click(timeout=3000)
                    time.sleep(0.8)
                    r.append([b.inner_text()[:14].replace("\n", " "), p.locator(".plans button").nth(i).get_attribute("class"), p.locator("main .tiles, main .tile").first.inner_text()[:40].replace("\n", " ") if p.locator("main .tile").count() else ""])
                e.shot(p, "paper-acc", True)
                p.get_by_role("button", name="改開始日期或本金").click()
                btn(p, "用這個設定重新開始").click()
                time.sleep(0.8)
                e.shot(p, "paper-restart")
                r.append([p.locator(".n-dialog").all_inner_texts(), says(p)])
                return r
            e.do(f"模擬帳戶點遍 {size}", paper, p)

            def caution():
                e.go(p, "/today", 0.8)
                gap = p.evaluate("() => { const d = document.querySelector('.dates').getBoundingClientRect(), n = [...document.querySelectorAll('main > .card, main > a.card')][0].getBoundingClientRect(); return Math.round(n.top - d.bottom); }")
                p.locator("details.more > summary").click()
                time.sleep(0.4)
                s = p.locator(".caution > summary")
                s.scroll_into_view_if_needed()
                s.click(timeout=3000)
                time.sleep(0.4)
                return {"日期到第一張卡": gap, "打開了": p.locator(".caution").evaluate("e => e.open")}
            e.do(f"今天頁 回測跌幅點得開、日期間距 {size}", caution, p)

            def jump():
                e.px.rules = [{"p": "^/api/etf-lookthrough", "delay": 1.5}]
                e.go(p, "/exposure", 0, idle=False)
                p.wait_for_selector(".st")
                y = "() => Math.round([...document.querySelectorAll('h3')].find(x => x.innerText === '每一檔').getBoundingClientRect().top + scrollY)"
                a = p.evaluate(y)
                time.sleep(2.5)
                e.px.rules = []
                return [a, p.evaluate(y)]
            e.do(f"部位分析往下跳 {size}", jump, p)

            def rev():
                e.go(p, "/stock/2330", 0.8)
                p.locator(".morebox > summary").click()
                time.sleep(0.6)
                p.locator(".sec", has_text="月營收").first.scroll_into_view_if_needed()
                e.shot(p, "rev")
                e.go(p, "/?tab=rev")
                return p.evaluate("() => [...document.querySelectorAll('.st')].map(t => [...t.querySelectorAll('tbody tr')].slice(0, 4).map(r => Math.round(r.getBoundingClientRect().height)))")
            e.do(f"營收圖、列高 {size}", rev, p)

            def shadow():
                e.go(p, "/holdings")
                expand(p, "0050")
                e.shot(p, "expand")
                return p.evaluate("() => [document.activeElement.tagName, document.activeElement.getAttribute('aria-label')]")
            e.do(f"展開 {size}", shadow, p)

run_all([(go, "last", OK)])
