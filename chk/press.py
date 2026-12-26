"""暫時：真的後端＋真的網頁，用瀏覽器按「寫進去」走一遍（假資料）。"""
import base64, sys, time
import requests
from playwright.sync_api import sync_playwright
WEB, API = "http://127.0.0.1:8080", "http://127.0.0.1:8001"
bad, errs = [], []
def A(m, p, **k):
    r = requests.request(m, API + "/api" + p, headers={"X-Api-Key": "k"}, timeout=60, **k); assert r.ok, (p, r.text); return r.json()
def say(ok, what, more=""):
    print("OK " if ok else "XX ", what, str(more)[:300], flush=True); ok or bad.append(what)
def prep(*c): return A("POST", "/voice/prepare", json={"changes": list(c), "areas": ["holdings", "money"]})
shares = lambda s: next(x["shares"] for x in A("GET", "/holdings") if x["stock_id"] == s)
cash = lambda: {(c["bank"], c["ccy"]): c["amount"] for c in A("GET", "/money")["cash"] or []}
BUY = {"kind": "buy", "stock": "五零", "shares": 100, "price": 100, "date": "2026-12-24"}
with sync_playwright() as pw:
    br = pw.chromium.launch(channel="chrome")
    def page(w, h, scheme="dark"):
        c = br.new_context(viewport={"width": w, "height": h}, locale="zh-TW", timezone_id="Asia/Taipei", has_touch=w < 600, color_scheme=scheme); c.set_default_timeout(12000)
        p = c.new_page(); p.on("pageerror", lambda e: errs.append(str(e)[:200])); return p
    def shot(p, n): print("PNG", n, base64.b64encode(p.screenshot(type="jpeg", quality=70)).decode(), flush=True)
    def wake(p): p.evaluate("window.dispatchEvent(new Event('focus'))"); p.wait_for_timeout(1800)
    text = lambda p: p.inner_text("main")
    A("PUT", "/money", json={"cash": [{"bank": "甲銀行", "amount": 300000, "on": "2026-12-20"}, {"bank": "乙銀行", "amount": 7000, "on": "2026-12-20"}], "loans": [], "rev": A("GET", "/money")["rev"]})
    p = page(390, 844)
    p.goto(WEB + "/money"); p.wait_for_selector(".card"); p.wait_for_timeout(1500)
    say("要寫進去嗎" not in text(p), "沒有東西在等：不顯示")
    n = shares("0050"); r = prep(BUY); say(shares("0050") == n, "準備好還沒按：持倉沒變", r.get("cash"))
    p.wait_for_selector(".say", timeout=25000); say(True, "網站開著、不用碰，二十秒內自己跳出來")
    say(p.get_by_role("button", name="寫進去").is_disabled(), "剛跳出來先不能按")
    p.wait_for_timeout(1300); t = text(p); shot(p, "1-buy"); say("3,000 → 3,100" in t.replace("\n", " ") or ("3,000" in t and "3,100" in t), "卡片寫原本和之後", t[:200])
    p.get_by_role("button", name="寫進去").click(); p.wait_for_timeout(2500); t = text(p); shot(p, "2-done")
    say(shares("0050") == n + 100 and "寫好了" in t, "按了才寫"); say("現金跟著改了嗎" in t, "資產頁馬上問現金", t[:200])
    prep({"kind": "cash", "bank": "甲", "delta": -10000, "paid": True}); wake(p); shot(p, "3-paid")
    p.get_by_role("button", name="寫進去").click(); p.wait_for_timeout(2500); t = text(p); say(cash()[("甲銀行", "TWD")] == 290000 and "現金跟著改了嗎" not in t and "290,000" in t, "補講那筆的錢：畫面換成新的、不再問", t[:200])
    rid = prep({"kind": "cash", "bank": "乙", "amount": 0})["id"]; wake(p); t = text(p); shot(p, "4-zero"); say("這次變成 0" in t, "改成 0 有提醒")
    p.get_by_role("button", name="不要", exact=True).click(); p.wait_for_timeout(1200); say(cash()[("乙銀行", "TWD")] == 7000 and "沒有動" in text(p), "按不要：沒寫")
    say(requests.post(API + "/api/voice/confirm", headers={"X-Api-Key": "k"}, json={"id": rid}).status_code == 409, "按過不要的不能再寫")
    prep({"kind": "cash", "bank": "乙", "amount": 8000}); wake(p); m = A("GET", "/money")
    A("PUT", "/money", json={"cash": [{**c, "amount": 7500} if c["bank"] == "乙銀行" else c for c in m["cash"]], "loans": [], "lines": m["lines"], "rev": m["rev"]})
    p.get_by_role("button", name="寫進去").click(); p.wait_for_timeout(1500); say(cash()[("乙銀行", "TWD")] == 7500 and "數字又變了" in text(p), "看完之後別的地方改過：不寫", text(p)[:120])
    got = prep({"kind": "cash", "bank": "乙", "delta": 500}); wake(p); cut = {"n": 0}
    def drop(route):
        if cut["n"]: route.continue_()
        else: cut["n"] = 1; route.fetch(); route.abort()
    p.route("**/api/voice/confirm", drop); p.get_by_role("button", name="寫進去").click(); p.wait_for_timeout(1500); t = text(p); shot(p, "5-cut"); say("再按一次就好，不會寫兩次" in t, "回應斷掉：叫他再按一次", t[:200])
    b = p.get_by_role("button", name="寫進去"); b.is_visible() and b.click(); p.wait_for_timeout(1500); say(cash()[("乙銀行", "TWD")] == 8000 and "寫好了" in text(p), "再按一次：只寫一次", cash())
    A("POST", "/voice/prepare-undo", json={"id": got["id"], "areas": ["holdings", "money"]}); wake(p); shot(p, "6-undo"); p.get_by_role("button", name="復原", exact=True).click(); p.wait_for_timeout(1500); say(cash()[("乙銀行", "TWD")] == 7500 and "復原好了" in text(p), "復原")
    p.goto(WEB + "/money"); p.wait_for_timeout(1500); p.get_by_role("button", name="改 甲銀行").click(); p.get_by_label("金額", exact=True).last.fill("123"); rid = prep({"kind": "cash", "bank": "乙", "amount": 9000})["id"]; wake(p); A("POST", "/voice/confirm", json={"id": rid}); wake(p)  # 表單開著（蓋在上面），在另一台按了
    say(p.get_by_label("金額", exact=True).last.input_value().replace(",", "") == "123", "表單填到一半：跳出來、寫進去都不會清掉"); shot(p, "7-form")
    p.get_by_role("button", name="存", exact=True).click(); p.wait_for_timeout(1500); say(cash()[("乙銀行", "TWD")] == 9000, "那張舊表單存檔不會蓋掉剛寫的", cash())
    big = [{**BUY, "shares": 1000, "price": 999}, {"kind": "sell", "stock": "正二", "shares": 5000, "price": 41, "date": "2026-12-24"}, {"kind": "cash", "bank": "甲", "amount": 5}, {"kind": "loan", "bank": "很長名字的測試商業銀行", "amount": 500000, "rate": 2.5, "monthly": 9000, "end": "2031-05", "new": True}]
    prep(*big)
    for w, h, path, scheme, name in ((390, 844, "/today", "dark", "8-many-phone"), (1280, 860, "/us", "dark", "9-many-desktop")):
        q = page(w, h, scheme); q.goto(WEB + path); q.wait_for_selector(".say"); q.wait_for_timeout(1800); shot(q, name)
        say(q.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{path} {w} 沒有超出畫面")
    keep = p.evaluate("JSON.stringify(localStorage)"); say("290000" not in keep and "voice" not in keep, "手機裡沒留金額")
print("頁面錯誤", errs); say(not errs, "頁面沒有錯誤"); print("壞的：", bad); sys.exit(bool(bad))
