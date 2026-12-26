"""暫時：分割的先後順序，用瀏覽器照著畫面做一遍（假資料）。"""
import base64, os, sys
from datetime import datetime
import requests
from playwright.sync_api import sync_playwright
from twswing.web import db
WEB, API = "http://127.0.0.1:8080", "http://127.0.0.1:8001"
D, T = "2026-12-22", "2026-12-23"
bad, errs = [], []
def A(m, p, **k):
    r = requests.request(m, API + "/api" + p, headers={"X-Api-Key": "k"}, timeout=60, **k); assert r.ok, (p, r.text); return r.json()
def say(ok, what, more=""): print("OK " if ok else "XX ", what, str(more)[:300], flush=True); ok or bad.append(what)
H = lambda: {x["stock_id"]: x for x in A("GET", "/holdings")}["00631L"]
e = db.get_engine(os.environ["DATABASE_URL"])
with sync_playwright() as pw:
    br = pw.chromium.launch(channel="chrome")
    c = br.new_context(viewport={"width": 390, "height": 844}, locale="zh-TW", timezone_id="Asia/Taipei", has_touch=True, color_scheme="dark"); c.set_default_timeout(12000)
    p = c.new_page(); p.on("pageerror", lambda x: errs.append(str(x)[:200]))
    shot = lambda n: print("PNG", n, base64.b64encode(p.screenshot(type="jpeg", quality=70)).decode(), flush=True)
    text = lambda: p.inner_text("body").replace("\n", " ")
    def go(): p.goto(WEB + "/holdings"); p.wait_for_selector(".stock"); p.wait_for_timeout(1500)
    def fill(label, v): p.get_by_label(label, exact=True).last.fill(str(v)); p.wait_for_timeout(300)
    def form(kind):
        p.get_by_role("button", name="記一筆").last.click(); p.wait_for_timeout(500)
        b = p.get_by_role("button", name=kind)
        if not b.count(): p.get_by_role("button", name="別的").last.click(); p.wait_for_timeout(300)
        p.get_by_role("button", name=kind).last.click(); p.wait_for_timeout(500); p.locator(".rec .pick", has_text="00631L").first.click(); p.wait_for_timeout(700)
    # 白天：網站還不知道分割，先記賣出
    A("POST", f"/holdings/{H()['id']}/sell", json={"shares": 100, "price": 40, "sold_on": T})
    # 晚上：網站有了分割的資料
    with e.begin() as k: k.execute(db.holdings.update().values(created_at=datetime(2026, 3, 3)))
    db.upsert(e, db.corporate_actions, [{"stock_id": "00631L", "date": D, "kind": "split", "before_price": 160.0, "after_price": 40.0}])
    print(H())
    go(); shot("1-remind"); t = text(); say("的賣出比分割先記了，要先刪掉那筆" in t, "提醒說清楚", t[:400])
    p.locator(".todo button").first.click(); p.wait_for_timeout(1000); shot("2-note"); say("先到賣出紀錄刪掉那筆，回來記分割，再記賣出" in text(), "按進去也說")
    A("DELETE", f"/trades/{A('GET', '/trades')[0]['id']}")
    go(); p.locator(".todo button", has_text="記分割").click(); p.wait_for_timeout(1000); shot("3-split"); say("20,000" in text(), "分割先算好 20,000 股", text()[-300:])
    p.get_by_role("button", name="記下來").click(); p.wait_for_timeout(2500); say((H()["shares"], H()["cost"]) == (20000, 11.25), "分割記好", H())
    # 補記分割前的買進
    go(); form("買了"); fill("買了幾股", 1000); fill("成交價", 160); fill("日期", "20261201"); p.wait_for_timeout(700); shot("4-late-buy"); t = text()
    say("2026/12/22 的分割也照著重算了" in t and "24,000" in t, "補記分割前的買進：先給你看", t[-400:])
    p.get_by_role("button", name="記下來").click(); p.wait_for_timeout(2500); say(H()["shares"] == 24000, "存進去一樣", H())
    shot("5-done"); p.get_by_role("button", name="復原").first.click(); p.wait_for_timeout(2500); say((H()["shares"], H()["cost"]) == (20000, 11.25), "復原：分割也算回去", H())
    # 先後不對的，存之前就說
    go(); form("分割"); fill("分割後一共幾股", 80000); fill("日期", D.replace("-", "")); p.wait_for_timeout(700); say("已經記過分割了" in text(), "同一天再記分割：存之前就說", text()[-300:]); shot("6-twice")
print("頁面錯誤", errs); say(not errs, "頁面沒有錯誤"); print("壞的：", bad); sys.exit(bool(bad))
