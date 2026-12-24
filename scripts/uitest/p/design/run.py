"""設計走查：每頁、每個分頁、每個展開的區塊；沒持股和有持股；量對比、點的大小、重疊、切掉、行寬、小字。只用虛構持股。"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from lib import Walk

w = Walk()
AUDIT = (HERE / "audit.js").read_text(encoding="utf-8")
SZ = os.environ.get("RUN_SIZES", "phone desktop").split()
audits = {}


def snap(p, name, view=False, full=True):
    if view:
        w.shot(p, name + "-v", False)
    if full:
        w.shot(p, name)
    audits[f"{p.size}-{name}"] = p.evaluate(AUDIT)
    (w.out / "audit.json").write_text(json.dumps(audits, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def at(p, name, path, view=False, full=True, before=None, wait=0.35):
    def f():
        w.go(p, path, wait)
        if before:
            before()
            time.sleep(0.5)
        return snap(p, name, view, full)
    w.attempt(p, name, f)


def open_all(p):
    p.evaluate("() => document.querySelectorAll('main details').forEach(d => { d.open = true; })")


TABS = ["ov", "br", "sec", "fl", "ch", "mv", "rev", "us", "about"]


def empty(p):
    at(p, "e-market", "/", True)
    at(p, "e-today", "/today", True)
    at(p, "e-holdings", "/holdings")
    at(p, "e-exposure", "/exposure")
    at(p, "e-paper-notstarted", "/paper")
    at(p, "e-stock-list", "/stock")
    at(p, "e-screen-watch", "/screen?p=watch")
    at(p, "e-stock-0050", "/stock/0050")


def filled(p):
    phone = p.size == "phone"
    for t in TABS:
        at(p, f"mk-{t}", f"/?tab={t}", view=t in ("ov", "fl"))
    at(p, "today", "/today", True)
    at(p, "today-open", "/today", before=lambda: (open_all(p), p.get_by_label("今天要投入多少錢").fill("50000"), [b.click() for b in p.locator(".mrow").all()[:1]]))
    at(p, "holdings", "/holdings", True)

    def expand(mode=None):
        def f():
            p.locator(".list .head1").first.click()
            time.sleep(0.6)
            if mode:
                p.locator(".hl .n-tabs-tab", has_text=mode).click()
        return f
    at(p, "holdings-match", "/holdings", before=expand())
    for k, m in (("buy", "加買"), ("sell", "賣出"), ("other", "其他")):
        at(p, f"holdings-{k}", "/holdings", full=False, view=True, before=expand(m))

    def add():
        p.get_by_role("button", name="加入一檔").click()
        p.locator(".addcard .picker input").fill("0050")
        time.sleep(0.9)
        p.locator(".n-base-select-option", has_text="0050").first.click()
        p.locator(".addcard").get_by_label("股數").fill("1200")
        p.locator(".addcard").get_by_label("均價").fill("60")
        p.locator(".addcard strong").first.click()
    at(p, "holdings-add", "/holdings", full=False, view=True, before=add)
    at(p, "exposure", "/exposure", True)
    at(p, "paper", "/paper", True)
    at(p, "paper-open", "/paper", before=lambda: (p.get_by_role("button", name="改開始日期或本金").click(), open_all(p)))
    at(p, "details", "/details", True)
    at(p, "details-open", "/details?stock=0050", before=lambda: (time.sleep(0.8), open_all(p)))
    at(p, "screen", "/screen", True, full=False)
    if phone:
        at(p, "screen-allcols", "/screen", True, full=False, before=lambda: p.locator(".allcols").click())
        at(p, "screen-scrolled", "/screen", True, full=False, before=lambda: (p.locator(".allcols").click(), p.evaluate("() => { document.querySelector('.st').scrollLeft = 260; }")))
    for v in ("flow", "cr", "rev"):
        at(p, f"screen-{v}", f"/screen?v={v}", True, full=False)
    at(p, "screen-watch", "/screen?p=watch", True)
    at(p, "stock-list", "/stock", True)
    for s in ("2330", "0050", "00631L"):
        at(p, f"stock-{s}", f"/stock/{s}", True)
    at(p, "stock-2330-open", "/stock/2330", before=lambda: (open_all(p), p.get_by_role("button", name="20、50 日線").click()))
    at(p, "stock-0050-open", "/stock/0050", before=lambda: open_all(p))
    at(p, "stock-us", "/stock/QQQ")
    at(p, "stock-none", "/stock/9999")
    at(p, "nopage", "/nopage")
    # 看更多數字和說明
    p.evaluate("() => localStorage.setItem('show_why', '1')")
    for t in TABS[:-1]:
        at(p, f"why-{t}", f"/?tab={t}", before=lambda: open_all(p))
    at(p, "why-exposure", "/exposure", before=lambda: open_all(p))


for s in SZ:
    with w.page(s) as p:
        empty(p)

# 虛構持股：三檔 ETF、一檔個股、一檔美股，一筆加買、一筆賣出、自選股兩組
with w.page("desktop") as p:
    for sid, n, c, d in (("0050", 3500, 58.2, "2026-03-05"), ("00631L", 1200, 25.4, "2026-05-12"), ("00981A", 6400, 14.35, "2026-08-20"), ("2330", 60, 1480, "2026-06-01"), ("QQQ", 5, 560, "2026-04-02")):
        w.rec("存", r=str(w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": c, "bought_on": d}))[:200])
    h = w.api(p, "GET", "/holdings")
    w.rec("持股", h=str(h)[:900])
    w.rec("加買", r=str(w.api(p, "POST", f"/holdings/{h[0]['id']}/entries", {"kind": "buy", "date": "2026-10-08", "shares": 500, "price": 71.5}))[:200])
    w.rec("賣", r=str(w.api(p, "POST", f"/holdings/{h[2]['id']}/sell", {"shares": 400, "price": 15.9, "sold_on": "2026-12-10"}))[:200])
    w.rec("自選", r=str(w.api(p, "PUT", "/watchlists", {"lists": [{"name": "我的自選", "ids": ["2330", "2317", "2454", "0050", "2881"]}, {"name": "觀察中", "ids": ["3008"]}]}))[:200])
    w.rec("模擬設定", r=str(w.api(p, "PUT", "/paper", {"capital": 1000000, "start_on": "2026-09-01"}))[:300])
t0 = time.time()
r = subprocess.run([sys.executable, "-c", "from twswing.web import daily, db\ne=[]\ndaily.compute_and_store(db.get_engine(), '2026-12-16', errors=e)\nprint(e)"],
                   cwd=str(Path.cwd().parent / "site"), env={**os.environ, "DATABASE_URL": "sqlite:////tmp/web.sqlite"}, capture_output=True, text=True, timeout=240)
w.rec("模擬帳戶補算", sec=round(time.time() - t0), code=r.returncode, out=r.stdout[-1200:], err=r.stderr[-1200:])
with w.page("desktop") as p:
    (w.out / "paper.json").write_text(json.dumps(w.api(p, "GET", "/paper"), ensure_ascii=False), encoding="utf-8")
for s in SZ:
    with w.page(s) as p:
        filled(p)
