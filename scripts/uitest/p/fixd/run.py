"""d 的修改：策略回測、部位分析、共用樣式。只用虛構持股。"""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import ROUTES, Walk

w = Walk()
ALL = ("phone", "tablet", "desktop", "wide")


def mock(p, path, body, status=200):
    p.route("**/api" + path, lambda r: r.fulfill(status=status, content_type="application/json", body=json.dumps(body, ensure_ascii=False)))


def lt_body():
    names = [("2330", "台積電", .58), ("2454", "聯發科", .05), ("2308", "台達電", .045), ("2317", "鴻海", .035), ("3711", "日月光投控", .02), ("2383", "台光電", .018),
             ("2345", "智邦", .015), ("2382", "廣達", .014), ("2881", "富邦金", .013), ("2412", "中華電", .012)]
    h = [{"id": a, "name": b, "w": c} for a, b, c in names]
    return {"at": "2026-12-16", "date": "2026-12-16", "etfs": {"0050": {"leverage": 1, "holdings": h}, "00631L": {"leverage": 2, "holdings": h}}}


def add(p, *rows):
    for sid, n, c, d in rows:
        w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": c, "bought_on": d})


def look(p, path, name):
    w.go(p, path, 0.5)
    w.shot(p, name + "-v", False)
    w.shot(p, name)
    return {"outside": w.outside(p), "h1": p.evaluate("() => { const e = document.querySelector('main h1'); if (!e) return null; const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top + scrollY), getComputedStyle(e).fontSize]; }"),
            "scroll": p.evaluate("() => [document.documentElement.scrollWidth, innerWidth]"), "small": p.evaluate(SMALL)}


SMALL = """() => { let n = 0; const t = document.createTreeWalker(document.querySelector('main'), 4); while (t.nextNode()) { const e = t.currentNode.parentElement; if (!e.offsetParent || e.closest('details:not([open]) > :not(summary)')) continue; if (parseFloat(getComputedStyle(e).fontSize) <= 13.9) n += t.currentNode.data.trim().length; } return n; }"""
TAP = """() => { const out = []; document.querySelectorAll('main summary, main .n-button, main .n-tabs-tab').forEach((e) => { if (!e.offsetParent) return;
  e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2; let up = 0, dn = 0;
  while (up < 60 && e.contains(document.elementFromPoint(x, y - up - 1))) up++; while (dn < 60 && e.contains(document.elementFromPoint(x, y + dn + 1))) dn++;
  out.push([e.tagName + (e.classList.contains('n-tabs-tab') ? '.tab' : ''), e.innerText.trim().slice(0, 14), Math.round(r.height), up + dn + 1, e.tagName === 'BUTTON' ? getComputedStyle(e, '::after').content + (e.getAttribute('style') || '').includes('--n-height: initial') : '']); }); return out; }"""
ALIGN = """() => [...document.querySelectorAll('.card.list')].map((c) => { const L = c.querySelector('.legend'); const P = c.querySelector('.prow:not(.wide)'); if (!L || !P) return null; const f = (e) => [...e.children].map((x) => Math.round(x.getBoundingClientRect().right)); return { legend: f(L), row: f(P) }; })"""

with w.page("phone") as p:
    w.rec("存", r=w.api(p, "PUT", "/watchlists", {"lists": [{"name": n, "ids": ["2330"]} for n in ("我的自選", "電腦新增的長名字組", "高股息觀察名單", "半導體設備")]}))
    w.attempt(p, "自選多組", lambda: (w.go(p, "/screen?p=watch"), w.shot(p, "watch", False), p.evaluate(TAP))[-1])
    w.attempt(p, "首頁", lambda: (w.go(p, "/"), p.evaluate(TAP))[-1])
