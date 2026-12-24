"""ruser 第一輪：每一頁、五種寬度、三種資料、三個時間，整頁截圖＋自動量（疊字、切字、跳動、太小）。只用虛構持股。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit import main_text, run_all  # noqa: E402

OK, PRE = "2026-12-16 21:30:00", "2026-12-17 08:00:00"
ETF3 = [("0050", 3000, 88.5, "2026-03-05"), ("0056", 5000, 36.5, "2025-12-16"), ("00878", 8000, 21.8, "2026-06-02")]
NOCOST = [("0050", 3000, 88.5, "2026-03-05"), ("00631L", 2000, 25.5, "2026-05-12"), ("2330", 60, 1480, "2026-06-01"), ("2317", 1000, None, None), ("006208", 200, 150, "2026-01-05"), ("2454", 100, 4200, "2026-06-01"), ("QQQ", 5, 794.2, "2026-07-01"), ("AAPL", 3, 210, "2026-08-03")]
MIX = [("0050", 3000, 88.5, "2026-03-05"), ("00631L", 2000, 20.5, "2026-05-12"), ("2330", 60, 1480, "2026-06-01"), ("QQQ", 5, 594.2, "2026-07-01"), ("AAPL", 3, 210, "2026-08-03")]

AUDIT = """() => {
  const vis = e => e.offsetParent && e.getBoundingClientRect().width > 0 && getComputedStyle(e).visibility !== 'hidden';
  const own = e => [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
  const T = [...document.querySelectorAll('main *, nav.tabs *')].filter(e => own(e) && vis(e) && !e.closest('svg') && !e.closest('.st') && !e.closest('.n-tabs-pane'));
  const nm = e => (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 26);
  const box = e => { const r = document.createRange(); r.selectNodeContents(e); return [...r.getClientRects()].filter(b => b.width > 1 && b.height > 1); };
  const B = T.map(e => [e, box(e)]);
  const over = [];
  for (let i = 0; i < B.length && over.length < 12; i++) for (let j = i + 1; j < B.length && j < i + 40; j++) {
    const [a, ra] = B[i], [b, rb] = B[j]; if (a.contains(b) || b.contains(a)) continue; if (a.closest('nav.tabs') !== b.closest('nav.tabs')) continue;
    if (ra.some(x => rb.some(y => Math.min(x.right, y.right) - Math.max(x.left, y.left) > 3 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 5))) over.push(nm(a) + ' ✕ ' + nm(b)); }
  const clip = T.filter(e => { const s = getComputedStyle(e); return (s.overflowX !== 'visible') && e.scrollWidth > e.clientWidth + 2; }).map(e => nm(e) + ` (${e.clientWidth}/${e.scrollWidth})`).slice(0, 12);
  const tiny = [...new Set(T.filter(e => parseFloat(getComputedStyle(e).fontSize) < 12).map(e => nm(e) + ' ' + getComputedStyle(e).fontSize))].slice(0, 8);
  const out = [...document.querySelectorAll('main *')].filter(e => { const r = e.getBoundingClientRect(); return r.width && e.offsetParent && (r.right > innerWidth + 1 || r.left < -1) && !e.closest('.metabs,.tabbar,.st,.plans,.tablewrap,.wg,.n-tabs'); }).map(e => e.tagName + '.' + String(e.className?.baseVal ?? e.className).slice(0, 30) + ' ' + nm(e)).slice(0, 8);
  return { 疊: over, 切: clip, 小: tiny, 出界: out, 高: document.documentElement.scrollHeight, 橫捲: document.documentElement.scrollWidth > innerWidth, 跳: window.__cls || [] };
}"""
CLS = """new PerformanceObserver(l => { window.__cls = window.__cls || []; for (const x of l.getEntries()) if (x.value > 0.02) window.__cls.push([Math.round(x.value * 1000) / 1000, Math.round(x.startTime), (x.sources || []).slice(0, 3).map(s => (s.node?.innerText || s.node?.className || '').toString().trim().slice(0, 20) + ' ' + Math.round(s.previousRect.top) + '→' + Math.round(s.currentRect.top))]); }).observe({ type: 'layout-shift', buffered: true })"""


def seed(e, rows, done=True):
    for s, n, c, d in rows:
        e.api("POST", "/holdings", {"stock_id": s, "shares": n, "cost": c, "bought_on": d, "stop": None, "note": ""})
    if rows:
        e.api("PUT", "/settings", {"holdings_done": done, "fee_discount": 0.6})
    e.api("PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2317", "0050"]}]})


def openall(p):
    p.evaluate("document.querySelectorAll('main details').forEach(d => { d.open = true; })")
    time.sleep(0.6)


def pages(p):
    """(名字, 網址, 進去之後做什麼)"""
    def exp(p):
        if p.locator(".head1").count():
            p.locator(".head1").first.click()
            time.sleep(1)

    def more(p):
        b = p.locator(".whybtn")
        if b.count():
            b.first.click()
        openall(p)

    def det(p):
        openall(p)
        p.locator(".ports .prow").nth(0).click()
        time.sleep(1)
    L = [("home", "/", None)] + [(f"mk-{t}", f"/?tab={t}", None) for t in ("br", "sec", "fl", "ch", "mv", "rev", "us", "about")]
    L += [("screen", "/screen", None), ("screen-watch", "/screen?p=watch", None), ("screen-strong", "/screen?p=strong", None), ("screen-sbl", "/screen?p=sbl", None),
          ("stocklist", "/stock", None), ("s2330", "/stock/2330", None), ("s2330open", "/stock/2330", openall), ("s0050", "/stock/0050", None), ("s0056", "/stock/0056", openall),
          ("today", "/today", None), ("todayopen", "/today", openall), ("holdings", "/holdings", None), ("holdopen", "/holdings", exp), ("paper", "/paper", None), ("paperopen", "/paper", openall),
          ("exposure", "/exposure", None), ("expomore", "/exposure", more), ("details", "/details", None), ("detopen", "/details?stock=00631L", det)]
    return L


def mk(rows, sizes, only=None, done=True):
    def fn(e):
        seed(e, rows, done)
        f = e.api("GET", "/freshness")
        e.rec("freshness", now=e.now, expected=f.get("expected"), stale=f.get("stale"))
        for size in sizes:
            with e.page(size) as p:
                p.add_init_script(CLS)
                for name, path, act in pages(p):
                    if only and name not in only:
                        continue

                    def look():
                        e.go(p, path, 0.6)
                        if act:
                            act(p)
                        e.shot(p, name, True)
                        r = p.evaluate(AUDIT)
                        r["字"] = main_text(p, 160)
                        return r
                    e.do(f"{size} {name}", look, p)
    return fn


CORE = ("home", "today", "todayopen", "holdings", "holdopen", "exposure", "expomore", "stocklist", "s2330", "paper", "details")
if __name__ == "__main__":
    run_all([
        (mk(ETF3, ("phone", "small")), "etfa", OK), (mk(ETF3, ("desktop", "wide")), "etfb", OK), (mk(ETF3, ("tablet",)), "etfc", OK),
        (mk(NOCOST, ("phone", "small", "tablet"), CORE), "ncm", OK), (mk(NOCOST, ("desktop", "wide"), CORE), "ncd", OK),
        (mk([], ("small", "wide"), CORE), "none", "2026-12-17 08:00:00"),
    ])
