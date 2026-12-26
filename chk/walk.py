"""獨立檢查：真的後端＋真的網頁，用瀏覽器從頭走一遍。數字先在這裡手算好再比。"""
import json, os, re, sys, time, traceback
import requests
from pathlib import Path
from playwright.sync_api import sync_playwright
VER, WEB, API = sys.argv[1], sys.argv[2], sys.argv[3]; NEW = VER not in ("main", "cash")
OUT = Path("out") / VER; OUT.mkdir(parents=True, exist_ok=True); K = {"X-Api-Key": "k"}
A = lambda m, p, **k: requests.request(m, API + "/api" + p, headers=K, timeout=60, **k)
res, errs = [], []
def say(ok, what, more=""): res.append((ok, what, str(more)[:400])); print("OK " if ok else "XX ", what, str(more)[:400], flush=True)
def has(t, *w): 
    miss = [x for x in w if x not in t]; return not miss, f"少了 {miss}" if miss else ""
with sync_playwright() as pw:
    br = pw.chromium.launch(channel="chrome")
    def ctx(w=390, h=844): 
        c = br.new_context(viewport={"width": w, "height": h}, device_scale_factor=2 if w < 600 else 1, locale="zh-TW", timezone_id="Asia/Taipei", has_touch=w < 600)
        c.set_default_timeout(12000); return c
    def page(c):
        p = c.new_page(); p.on("pageerror", lambda e: errs.append(("pageerror", p.url, str(e)[:200]))); p.on("console", lambda m: m.type == "error" and errs.append(("console", p.url, m.text[:200]))); return p
    def go(p, path, wait=".mk, .card, h1"): p.goto(WEB + path); p.wait_for_selector(wait, state="attached"); p.wait_for_timeout(1500)
    def text(p): return p.inner_text("main") if p.query_selector("main") else p.inner_text("body")
    def shot(p, n, full=True): p.screenshot(path=str(OUT / f"{n}.png"), full_page=full)
    def fill(p, label, v): p.get_by_label(label, exact=True).last.fill(str(v))
    ONLY = os.environ.get("ONLY", "").split(",") if os.environ.get("ONLY") else None
    def step(name):
        def deco(f):
            if ONLY and name not in ONLY: return f
            try: f()
            except Exception as x: say(False, f"{name}：走不下去", repr(x)[:300]); shot(p, f"fail-{name}", False)
            return f
        return deco
    c = ctx(); p = page(c)

    @step("空白")
    def _():
        go(p, "/money"); t = text(p); shot(p, "01-empty"); say(*(lambda r: (r[0], "還沒填時", r[1]))(has(t, "還沒填現金和信貸")))
    @step("填現金信貸")
    def _():
        p.get_by_role("button", name="加一筆現金").click(); fill(p, "銀行", "甲銀行"); fill(p, "金額", 300000); shot(p, "02-form", False); p.get_by_role("button", name="存", exact=True).click(); p.wait_for_timeout(900)
        p.get_by_role("button", name="加一筆現金").click(); fill(p, "銀行", "乙銀行"); p.get_by_role("button", name="美元", exact=True).click(); fill(p, "金額", 1000); p.get_by_role("button", name="存", exact=True).click(); p.wait_for_timeout(900)
        p.get_by_role("button", name="加一筆信貸").click(); fill(p, "銀行", "丙銀行"); fill(p, "還剩多少本金", 200000); fill(p, "每月還多少", 5000); fill(p, "年利率", 3); fill(p, "還到哪個月", "118/5"); p.get_by_role("button", name="存", exact=True).click(); p.wait_for_timeout(1200)
        t = text(p); shot(p, "03-filled")
        # 手算：台股 300000+200000、美股 10*500*32=160000、現金 300000+32000；資產 992000、欠 200000、淨 792000；曝險 860000＝108.6%；跌三成少 258000（33%）、剩 534000；332000/5000=66.4
        say(*(lambda r: (r[0], "淨資產、曝險、大跌、月數和手算一樣", r[1]))(has(t, "792,000", "992,000", "109%", "860,000", "258,000", "33%", "534,000", "夠全部還清", "2029/5")))
        if NEW: say(*(lambda r: (r[0], "保守：上限 100%、超過、多 68,000", r[1]))(has(t, "108.6%", "100%", "超過", "68,000", "6 個月")))
        m = A("GET", "/money").json(); say(m["cash"][1]["ccy"] == "USD" and m["loans"][0]["end"] == "2029-05", "資料庫存的對", m)
    @step("今天頁")
    def _():
        go(p, "/today"); t = text(p); shot(p, "04-today"); say("不一致" in t, "今天頁提醒正二和規則不一致"); 
        if NEW: say("超過暫定的上限 100%" in t, "今天頁提醒超過上限", t[:200])
    @step("同一天買進、現金沒改")
    def _():
        ASKT = "的買賣，現金跟著改了嗎"; hid = next(x["id"] for x in A("GET", "/holdings").json() if x["stock_id"] == "0050"); day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 28800))
        buy = lambda **k: A("POST", f"/holdings/{hid}/entries", json={"kind": "buy", "date": day, "shares": 1000, "price": 100, **k})
        def drop(): e = A("GET", f"/holdings/{hid}/entries").json()["entries"][-1]; A("DELETE", f"/holdings/{hid}/entries/{e['id']}")
        go(p, "/money"); say(ASKT not in text(p), "第一次填完、沒買賣：不問")
        buy(); go(p, "/money"); t = text(p); shot(p, "05-bought-same-day"); say("記過 0050 " + ASKT in t and "892,000" in t, "同一天買 10 萬、現金沒扣：有問", t[:160])
        say("才扣或入帳，照銀行餘額填的話，要先自己加減" in t, "寫了哪一天才扣款"); go(p, "/today"); say(ASKT in text(p), "今天頁也問"); shot(p, "05b-today-ask")
        if NEW: say(A("GET", "/money/log").json()["days"][-1:] == [] or A("GET", "/money/log").json()["days"][-1]["tw"] != 600000, "沒改現金時變化圖不記多出來的錢", A("GET", "/money/log").json()["days"][-1:])
        go(p, "/money"); p.get_by_role("button", name="加一筆現金").click(); fill(p, "銀行", "戊銀行"); fill(p, "金額", 1); p.get_by_role("button", name="存", exact=True).click(); p.wait_for_timeout(1000); say(ASKT in text(p), "只加別家銀行：還是問")
        buy(shares=1); p.get_by_role("button", name="現金改好了").click(); p.wait_for_timeout(1200); say(ASKT in text(p), "畫面開著時又買一筆，按改好了：那筆還會問")
        p.get_by_role("button", name="現金改好了").click(); p.wait_for_timeout(1200); say(ASKT not in text(p) and not p.get_by_role("button", name="現金改好了").count(), "再按一次就不問了"); go(p, "/today"); say(ASKT not in text(p), "今天頁也不問了")
        drop(); go(p, "/money"); say(ASKT not in text(p), "刪掉買進：不問（現金要自己改回來）"); drop()
        m = A("GET", "/money").json(); A("PUT", "/money", json={"cash": m["cash"][:-1], "loans": m["loans"], "lines": m["lines"], "rev": m["rev"]})
        go(p, "/money"); p.get_by_role("button", name="加一筆現金").click(); p.wait_for_timeout(400); say("兩個交易日後才扣或入帳，先自己加減" in p.inner_text("body"), "填現金的地方有寫先自己加減"); shot(p, "05d-form", False); go(p, "/money")
        n = next(x for x in A("GET", "/holdings").json() if x["stock_id"] == "00631L"); assert A("PUT", f"/holdings/{n['id']}/match", json={"shares": 5100, "cost": 45}).ok; go(p, "/money"); say("記過 00631L " + ASKT in text(p), "照券商改股數：有問"); p.get_by_role("button", name="現金改好了").click(); p.wait_for_timeout(1000)
        assert A("PUT", f"/holdings/{n['id']}/match", json={"shares": 5000, "cost": 45}).ok; go(p, "/money"); p.get_by_role("button", name="現金改好了").click(); p.wait_for_timeout(1000); say(ASKT not in text(p), "改回來再按一次：不問")
        # 斷線：按「現金改好了」沒存到，要講
        buy(); go(p, "/money"); p.route("**/api/money/settled", lambda x: x.abort()); p.get_by_role("button", name="現金改好了").click(); p.wait_for_timeout(1200); t = text(p); say(ASKT in t and "連不上" in t, "按的時候斷線：講沒存到、還在問", t[:200]); p.unroute("**/api/money/settled"); drop()
    @step("新舊版混著")
    def _():
        if VER not in ("cash", "voice", "more"): return
        ASKT = "現金跟著改了嗎"; hid = next(x["id"] for x in A("GET", "/holdings").json() if x["stock_id"] == "0050"); day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 28800))
        A("POST", f"/holdings/{hid}/entries", json={"kind": "buy", "date": day, "shares": 10, "price": 100})
        k = ctx(); q = page(k); n0 = len(errs)
        for port, who in ((8081, "舊頁面配新後端"), (8082, "新頁面配舊後端")):
            q.goto(f"http://127.0.0.1:{port}/money"); q.wait_for_selector(".mk, .card"); q.wait_for_timeout(1800); t = q.inner_text("main"); say("淨資產" in t and "NaN" not in t and "undefined" not in t and (ASKT in t) == (VER == "more"), who + "：頁面正常", t[:120])
            q.get_by_role("button", name="改 甲銀行").click(); fill(q, "金額", 300500 + port); q.get_by_role("button", name="存", exact=True).click(); q.wait_for_timeout(1200); m = A("GET", "/money").json(); say(m["cash"][0]["amount"] == 300500 + port and len(m["cash"]) == 2 and m["loans"][0]["monthly"] == 5000, who + "：改現金存得到、別的沒動", m["cash"]); say(bool(m["unsettled"]), who + "：存過之後，新版還是會問")
            q.goto(f"http://127.0.0.1:{port}/holdings"); q.wait_for_timeout(1500); q.goto(f"http://127.0.0.1:{port}/today"); q.wait_for_timeout(1500)
        say(len(errs) == n0, "混著用沒有程式錯誤", errs[n0:][:3]); k.close()
        e = A("GET", f"/holdings/{hid}/entries").json()["entries"][-1]; A("DELETE", f"/holdings/{hid}/entries/{e['id']}"); m = A("GET", "/money").json(); m["cash"][0]["amount"] = 300000; A("PUT", "/money", json={"cash": m["cash"], "loans": m["loans"], "lines": m["lines"], "rev": m["rev"]})
    @step("風險線的字")
    def _():
        if not NEW: return
        go(p, "/money"); p.get_by_text("為什麼是這個數字").first.click(); p.wait_for_timeout(400); t = text(p); shot(p, "05c-why"); say(*(lambda r: (r[0], "2008、借錢、暫定、多久調一次都寫了", r[1]))(has(t, "暫定", "64.7%", "55.8%", "2008", "借錢買 0050", "43%", "60.6%", "大約 84%", "大約 70%", "你有信貸，所以先用 100%")))
        i = t.find("風險線\n"); print("TEXT", t[i:i + 1800].replace("\n", " / "))
    @step("回應斷掉再按一次")
    def _():
        go(p, "/money"); n0 = len(A("GET", "/money").json()["cash"]); cut = {"n": 0}
        def drop(route):
            if route.request.method == "PUT" and "/money/log" not in route.request.url and not cut["n"]:
                cut["n"] = 1; route.fetch(); route.abort()
            else: route.continue_()
        p.route("**/api/money*", drop); p.get_by_role("button", name="加一筆現金").click(); fill(p, "銀行", "丁銀行"); fill(p, "金額", 5000); b = p.get_by_role("button", name="存", exact=True); b.click(); p.wait_for_timeout(1500); shot(p, "06-cut", False)
        if b.is_visible(): b.click()
        p.wait_for_timeout(1500); p.unroute("**/api/money*"); m = A("GET", "/money").json(); say(len(m["cash"]) == n0 + 1, "存到一半斷線再按：只多一筆", len(m["cash"]) - n0)
    @step("兩台一起改")
    def _():
        go(p, "/money"); q = page(c); go(q, "/money")
        q.get_by_role("button", name="改 甲銀行").click(); fill(q, "金額", 310000)
        p.get_by_role("button", name="改 丁銀行").click(); fill(p, "金額", 7000); p.get_by_role("button", name="存", exact=True).click(); p.wait_for_timeout(900)
        b = q.get_by_role("button", name="存", exact=True); b.click(); q.wait_for_timeout(1200); shot(q, "07-two-devices", False); said = "別台裝置剛改過" in q.inner_text("body"); 
        if b.is_visible(): b.click(); q.wait_for_timeout(1200)
        x = {i["bank"]: i["amount"] for i in A("GET", "/money").json()["cash"]}; say(said and x["甲銀行"] == 310000 and x["丁銀行"] == 7000, "兩台一起改：先擋、再存，兩筆都在", x); q.close()
    @step("規則轉積極")
    def _():
        if not NEW: return
        from twswing.web import db
        e = db.get_engine(os.environ["DATABASE_URL"]); D = {"summary": "假資料", "etf_target": "00631L"}
        def rule(day, tg): db.upsert(e, db.market_daily, [{"date": day, "light": "green", "score": 80.0, "exposure": 1.0, "stock_exposure": 1.0, "etf_on": tg != "0050", "detail": {**D, "etf_target": tg}}])
        rule("2026-12-23", "00631L"); rule("2026-12-24", "00631L"); go(p, "/money"); p.get_by_text("為什麼是這個數字").first.click(); t = text(p); shot(p, "08a-loan-aggressive"); say("規則積極時也一樣" in t and "超過暫定的上限 100%" in t, "有信貸、規則積極：上限還是 100%", t[:200]); rule("2026-12-23", "0050")
        m0 = A("GET", "/money").json(); assert A("PUT", "/money", json={"cash": m0["cash"], "loans": [], "lines": m0["lines"], "rev": m0["rev"]}).ok
        rule("2026-12-24", "00631L"); go(p, "/money"); p.get_by_text("為什麼是這個數字").first.click(); t = text(p); shot(p, "08-flip-day"); say("規則剛換" in t and "150%" in t and "不一致" not in t.split("淨資產")[0], "翻積極當天：上限先維持 100%、寫明下個交易日改 150%", t[:260])
        rule("2026-12-23", "00631L"); go(p, "/money"); p.get_by_text("為什麼是這個數字").first.click(); t = text(p); shot(p, "09-aggressive"); say("規則現在積極" in t and "在線內" in t, "積極之後：上限 150%、在線內", t[:260])
        go(p, "/today"); shot(p, "10-today-aggressive"); say("超過暫定" not in text(p), "積極時今天頁不再說超過")
        rule("2026-12-23", "0050"); rule("2026-12-24", "0050"); m1 = A("GET", "/money").json(); assert A("PUT", "/money", json={"cash": m1["cash"], "loans": m0["loans"], "lines": m1["lines"], "rev": m1["rev"]}).ok
    @step("自己改線、清空")
    def _():
        if not NEW: return
        go(p, "/money"); p.get_by_role("button", name="自己改數字").click(); fill(p, "實際曝險上限", 200); fill(p, "現金最少占總資產", 50); p.locator("form.setlines").get_by_role("button", name="存", exact=True).click(); p.wait_for_timeout(1000); t = text(p); shot(p, "11-own-lines")
        say("你改的" in t and "低於你改的 50%" in t, "自己改的線蓋過策略", t[:200])
        p.get_by_role("button", name="自己改數字").click(); fill(p, "實際曝險上限", ""); fill(p, "現金最少占總資產", ""); p.locator("form.setlines").get_by_role("button", name="存", exact=True).click(); p.wait_for_timeout(1000)
        say(A("GET", "/money").json()["lines"] == {"exposure_max": None, "cash_min": None, "months_min": None}, "清空就回到照策略")
    @step("一次更新全部")
    def _():
        if not NEW: return
        go(p, "/money"); p.get_by_role("button", name="一次更新金額").click(); p.wait_for_timeout(600); shot(p, "12-all", False); fill(p, "甲銀行", 123456); p.get_by_role("button", name="全部存成今天的").click(); p.wait_for_timeout(1200)
        m = A("GET", "/money").json(); say(m["cash"][0]["amount"] == 123456 and m["loans"][0]["left"] == 200000 and m["loans"][0]["monthly"] == 5000, "一次更新：改的改、沒改的都留著", m["cash"][:1])
    @step("用講的")
    def _():
        if VER not in ("voice", "more"): return
        from sqlalchemy import update
        from twswing.web import db, voice
        B = ["holdings", "money"]; prep = lambda *ch: A("POST", "/voice/prepare", json={"changes": list(ch), "areas": B}).json()
        snap = lambda: ({x["stock_id"]: x["shares"] for x in A("GET", "/holdings").json()}, [(x["bank"], x["amount"]) for x in A("GET", "/money").json()["cash"]])
        BUY = {"kind": "buy", "stock": "0050", "shares": 100, "price": 100, "date": "2026-12-24", "again": True}; CASH = {"kind": "cash", "bank": "甲", "delta": -10000, "again": True}
        wake = lambda: (p.evaluate("window.dispatchEvent(new Event('focus'))"), p.wait_for_timeout(700))
        card = lambda: p.inner_text("section.say") if p.query_selector("section.say") else ""
        yes = lambda: p.locator("section.say").get_by_role("button", name=re.compile("寫進去|復原")); no = lambda: p.locator("section.say").get_by_role("button", name="不要")
        go(p, "/today"); say(not card(), "沒有準備：網站上沒東西"); was = snap(); r = prep(BUY, CASH); wake(); t = card(); say(all(x in t for x in ("買進 0050", "100 股", "3,000 → 3,100", "減少 10,000", "123,456 → 113,456", "不是你講的")), "卡片寫了原本、改後", t.replace("\n", " / ")); say(yes().is_disabled(), "剛跳出來一秒內按不到"); p.wait_for_timeout(1100); shot(p, "13-voice-card", False)
        say(snap() == was, "沒按之前什麼都沒寫"); no().click(); p.wait_for_timeout(900); say(snap() == was and not card() and "沒有動" in text(p), "按不要：沒寫")
        r = prep(BUY, CASH); go(p, "/money"); p.wait_for_timeout(1300); yes().dblclick(); p.wait_for_timeout(2000); t = text(p); shot(p, "13b-written", False); now = snap(); say(now[0]["0050"] == 3100 and dict(now[1])["甲銀行"] == 113456, "連點兩下寫進去：只寫一次", now); say("113,456" in t and "寫好了" in t, "寫完資產頁自己更新"); say("現金跟著改了嗎" not in t, "買賣和現金一起講：不再問")
        A("POST", "/voice/prepare-undo", json={"id": r["id"], "areas": B}); wake(); p.wait_for_timeout(1100); t = card(); shot(p, "13c-undo", False); say("要復原這一筆嗎" in t and "3,100 → 3,000" in t, "復原也要按", t[:120].replace("\n", " / ")); yes().click(); p.wait_for_timeout(1500); say(snap() == was, "復原回原樣")
        prep(BUY); wake(); p.wait_for_timeout(1100); A("PUT", "/holdings/%d/match" % next(x["id"] for x in A("GET", "/holdings").json() if x["stock_id"] == "0050"), json={"shares": 3001, "cost": 90}); w2 = snap(); yes().click(); p.wait_for_timeout(1200); say(snap() == w2 and "數字又變了" in text(p), "期間網站上改過：不寫、有講"); A("PUT", "/holdings/%d/match" % next(x["id"] for x in A("GET", "/holdings").json() if x["stock_id"] == "0050"), json={"shares": 3000, "cost": 90})
        r = prep(BUY); wake(); p.wait_for_timeout(1100); e = db.get_engine(os.environ["DATABASE_URL"])
        with e.begin() as k: k.execute(update(voice.voice_changes).where(voice.voice_changes.c.id == r["id"]).values(at=time.time() - 1000))
        yes().click(); p.wait_for_timeout(1200); say(snap() == was and "超過 15 分鐘" in text(p), "過期才按：不寫、有講")
        prep(BUY); wake(); p.wait_for_timeout(1100); prep({**BUY, "shares": 777}); yes().click(); p.wait_for_timeout(1200); say(snap() == was, "看著前一份時換成新的：按下去不會寫到新的"); wake(); say("777" in card(), "再跳出來的是新的那份"); p.wait_for_timeout(1100); no().click(); p.wait_for_timeout(600)
        prep(BUY); wake(); p.wait_for_timeout(1100); cut = {"n": 0}
        def drop(route): cut["n"] += 1; route.fetch() if cut["n"] == 1 else None; route.abort() if cut["n"] == 1 else route.continue_()
        p.route("**/api/voice/confirm", drop); yes().click(); p.wait_for_timeout(1300); say("不確定有沒有寫到" in card(), "寫到一半斷線：有講"); print("DBG 斷線後", snap()[0]["0050"], A("GET", "/voice/log?areas=holdings,money").json()["latest"], card()[:60].replace("\n", "/")); yes().click(); p.wait_for_timeout(1500); print("DBG 再按後", snap()[0]["0050"], A("GET", "/voice/log?areas=holdings,money").json()["latest"], "呼叫次數", cut, text(p)[:120].replace("\n", "/")); p.unroute("**/api/voice/confirm"); say(snap()[0]["0050"] == 3100, "再按一次：還是只寫一次"); go(p, "/money"); say("現金跟著改了嗎" in text(p), "只講買進沒講現金：資產頁會問")
        last = A("GET", "/voice/log?areas=holdings,money").json()["latest"]["id"]; r = A("POST", "/voice/prepare-undo", json={"id": last, "areas": B}).json(); wake(); p.wait_for_timeout(1100); yes().click(); p.wait_for_timeout(1500); say(snap() == was, "斷線那筆也能復原")
        prep(CASH); k = ctx(1280, 860); q = page(k); go(q, "/us"); q.wait_for_timeout(1300); shot(q, "13d-desktop", False); say(q.locator("section.say").count() == 1 and q.evaluate("document.documentElement.scrollWidth-document.documentElement.clientWidth") <= 1, "電腦、美股頁也看得到卡片"); q.locator("section.say").get_by_role("button", name="不要").click(); q.wait_for_timeout(500); k.close()
    @step("三組新的")
    def _():
        if VER != "more": return
        B = ["holdings", "money"]; prep = lambda *ch: A("POST", "/voice/prepare", json={"changes": list(ch), "areas": B}).json()
        card = lambda: p.inner_text("section.say") if p.query_selector("section.say") else ""
        yes = lambda: (p.wait_for_timeout(1100), p.locator("section.say").get_by_role("button", name=re.compile("寫進去|復原")).click(), p.wait_for_timeout(1600))
        wake = lambda: (p.evaluate("window.dispatchEvent(new Event('focus'))"), p.wait_for_timeout(700)); H = lambda s: next(x for x in A("GET", "/holdings").json() if x["stock_id"] == s)
        def undo(r): A("POST", "/voice/prepare-undo", json={"id": r["id"], "areas": B}); wake(); yes()
        go(p, "/holdings"); w0 = H("0050"); r = prep({"kind": "stop", "stock": "0050", "price": 105}); wake(); t = card(); shot(p, "20-stop", False); say(all(x in t for x in ("停損價設成 105", "不會自動賣", "沒設 → 105", "還高")), "停損卡片：寫只是提醒、原本沒設", t.replace("\n", " / ")); say(H("0050")["stop"] is None, "停損沒按不寫"); yes(); say(H("0050")["stop"] == 105 and H("0050")["shares"] == w0["shares"], "停損寫好、股數沒動")
        go(p, "/today"); say("已到你設的停損價 105" in text(p), "今天頁提醒到停損價"); undo(r); say(H("0050")["stop"] is None, "停損復原")
        go(p, "/screen"); shot(p, "21-screen", False); L = lambda: A("GET", "/watchlists").json()["lists"]; l0 = L(); p.evaluate("window.__w = 1"); p.locator('a[href="/screen"], a').first
        r = prep({"kind": "watch", "stock": "00631L"}); wake(); t = card(); say("加到自選股" in t and "沒有 → 有" in t, "自選卡片", t.replace("\n", " / ")); yes(); say("00631L" in L()[0]["ids"], "自選寫好", L()); go(p, "/stock/00631L"); shot(p, "22-watch", False); say("★" in text(p) or "已在" in text(p) or "自選" in text(p), "個股頁看得到自選"); undo(r); say(L() == l0, "自選復原", L())
        A("POST", "/holdings", json={"stock_id": "00675L", "shares": 300, "cost": 40, "bought_on": "2026-06-01"}); h = H("00675L"); go(p, "/holdings"); r = prep({"kind": "split", "stock": "00675L", "ratio": 4, "date": "2026-12-24"}); wake(); t = card(); shot(p, "23-split", False); say(f"{h['shares']:,} → {h['shares'] * 4:,}" in t and "一股變 4 股" in t and "跟" in t, "分割卡片", t.replace("\n", " / ")); yes(); x = H("00675L"); say(x["shares"] == h["shares"] * 4 and abs(x["cost"] * 4 - h["cost"]) < .01, "分割寫好：股數乘 4、均價除 4", (h["shares"], h["cost"], x["shares"], x["cost"])); undo(r); x = H("00675L"); say((x["shares"], x["cost"]) == (h["shares"], h["cost"]), "分割復原"); A("DELETE", f"/holdings/{x['id']}")
        v = H("VOO"); r = prep({"kind": "transfer_in", "stock": "VOO", "shares": 5}); wake(); t = card(); shot(p, "24-transfer", False); say("先算不出來" in t, "轉入沒均價：卡片有講", t.replace("\n", " / ")); yes(); x = H("VOO"); say(x["shares"] == v["shares"] + 5 and x["cost"] is None, "轉入寫好"); go(p, "/holdings"); say("NaN" not in text(p), "均價不知道時持倉頁沒怪字"); go(p, "/money"); say("NaN" not in text(p), "資產頁也沒有"); undo(r); x = H("VOO"); say((x["shares"], x["cost"]) == (v["shares"], v["cost"]), "轉入復原")
        for q in ("stock?q=0050", "us", "paper", "sold", "worth"): r = A("GET", "/look/" + q); say(r.ok, "查 " + q, r.text[:160])
    @step("負的、缺價")
    def _():
        m = A("GET", "/money").json(); was = {k: m[k] for k in ("cash", "loans", "lines")}
        A("PUT", "/money", json={**was, "loans": [{**was["loans"][0], "left": 5000000}], "rev": m["rev"]}); go(p, "/money"); t = text(p); shot(p, "14-negative"); say("NaN" not in t and "Infinity" not in t and "−" in t, "淨資產負的：沒有怪字", t[:220])
        m = A("GET", "/money").json(); A("PUT", "/money", json={**was, "rev": m["rev"]})
        h = A("POST", "/holdings", json={"stock_id": "00675L", "shares": 1000, "cost": 10, "bought_on": "2026-12-01"}).json()["id"]; go(p, "/money"); t = text(p); shot(p, "15-no-price"); say("00675L 還沒有收盤價" in t, "缺價：說沒算進去", t[:200]); A("DELETE", f"/holdings/{h}")
    @step("持倉頁記一筆、賣出、復原")
    def _():
        go(p, "/holdings"); shot(p, "16-holdings"); t = text(p); say("折合台幣" in t and "660,000" in t, "持倉頁台股加美股 660,000", t[:200])
        p.get_by_role("button", name="記一筆").last.click(); p.get_by_role("button", name=re.compile("^賣了")).click(); p.wait_for_timeout(500); p.locator(".rec .pick", has_text="0050").first.click(); p.wait_for_timeout(1200); fill(p, "賣了幾股", 1000); fill(p, "成交價", 100); shot(p, "17-sell", False); p.get_by_role("button", name="記下來", exact=True).click(); p.wait_for_timeout(1500); shot(p, "18-sold", False)
        q = page(c); go(q, "/money"); say("現金跟著改了嗎" in text(q), "網頁上賣出後：另開的資產頁有問"); q.close()
        n = next(x["shares"] for x in A("GET", "/holdings").json() if x["stock_id"] == "0050"); p.get_by_role("button", name="復原").first.click(); p.wait_for_timeout(1500); n2 = next(x["shares"] for x in A("GET", "/holdings").json() if x["stock_id"] == "0050"); say((n, n2) == (2000, 3000), "網頁上賣 1000 股再復原", (n, n2))
    @step("不重開網頁，直接切過去")
    def _():
        x = A("GET", "/money").json()["unsettled"]; x and A("POST", "/money/settled", json={"upto": x["upto"]}); go(p, "/money"); say("現金跟著改了嗎" not in text(p), "切之前：沒在問"); p.evaluate("window.__same = 1"); p.locator('a[href="/holdings"]').first.click(); p.wait_for_timeout(1500)
        p.get_by_role("button", name="記一筆").last.click(); p.get_by_role("button", name=re.compile("^賣了")).click(); p.wait_for_timeout(500); p.locator(".rec .pick", has_text="0050").first.click(); p.wait_for_timeout(1200); fill(p, "賣了幾股", 1); fill(p, "成交價", 100); p.get_by_role("button", name="記下來", exact=True).click(); p.wait_for_timeout(1800)
        p.evaluate("(document.querySelector('a[href=\"/money\"]')).click()"); p.wait_for_timeout(2000); t = text(p); shot(p, "19-switch", False); say(p.evaluate("window.__same") == 1 and "現金跟著改了嗎" in t, "網頁上賣完直接切到資產頁：馬上問", t[:120])
        if NEW:
            p.get_by_role("button", name="一次更新金額").first.click(); p.wait_for_timeout(600); p.get_by_role("button", name="全部存成今天的").click(); p.wait_for_timeout(1500); say("現金跟著改了嗎" not in text(p) and A("GET", "/money").json()["unsettled"] is None, "一次更新全部存好：就不再問")
        else: p.get_by_role("button", name="現金改好了").click(); p.wait_for_timeout(1200)
        A("DELETE", f"/trades/{A('GET', '/trades').json()[0]['id']}")
    @step("分割順序")
    def _():
        import datetime as dt
        from twswing.web import db
        e = db.get_engine(os.environ["DATABASE_URL"]); D = "2026-12-15"; day = [d.strftime("%Y-%m-%d") for d in __import__("pandas").bdate_range("2026-05-25", "2026-12-24")]
        def stock(i, act=True):
            db.upsert(e, db.stocks, [{"stock_id": i, "name": "假分割" + i[-1], "market": "twse"}]); db.upsert(e, db.prices, [{"stock_id": i, "date": d, "open": x, "high": x, "low": x, "close": x, "volume": 1000} for d in day for x in [100. if d < D else 25.]])
            h = A("POST", "/holdings", json={"stock_id": i, "shares": 300, "cost": 100, "bought_on": "2026-06-01"}).json()["id"]
            with e.begin() as k: k.execute(db.holdings.update().where(db.holdings.c.id == h).values(created_at=dt.datetime(2026, 6, 2)))
            if act: known(i)
            return h
        known = lambda i: db.upsert(e, db.corporate_actions, [{"stock_id": i, "date": D, "kind": "split", "before_price": 100., "after_price": 25.}])
        S = lambda i: next((x["shares"], x["cost"]) for x in A("GET", "/holdings").json() if x["stock_id"] == i); T = lambda: A("GET", "/trades").json()
        k = ctx(); q = page(k)
        def form(kind, i): go(q, "/holdings"); q.get_by_role("button", name="記一筆").last.click(); q.wait_for_timeout(400); x = q.get_by_role("button", name=re.compile("^其他")); x.count() and kind not in ("買了", "賣了") and x.first.click(); q.get_by_role("button", name=re.compile("^" + kind)).first.click(); q.wait_for_timeout(500); q.locator(".rec .pick", has_text=i).first.click(); q.wait_for_timeout(1200)
        date = lambda d: (q.get_by_label("日期", exact=True).last.fill(d.replace("-", "")), q.wait_for_timeout(300)); sure = lambda: (lambda b: b.count() and b.first.click())(q.get_by_role("button", name="沒打錯")); keep = lambda: (q.get_by_role("button", name="記下來", exact=True).click(), q.wait_for_timeout(700), sure(), q.wait_for_timeout(1500)); body = lambda: q.inner_text("body")
        a = stock("8881"); form("賣了", "8881"); fill(q, "賣了幾股", 100); fill(q, "成交價", 30); date(D); t = body(); shot(q, "30-sell-first", False); say("先記「分割」" in t and "再記賣出" in t, "沒登記分割就記賣出：先說", q.locator(".rec").last.inner_text().replace("\n", " / ")); n = len(T()); keep(); say(len(T()) == n and S("8881") == (300, 100), "硬按也沒寫進去", S("8881"))
        form("分割", "8881"); fill(q, "分割後一共幾股", 1200); date(D); shot(q, "31-split", False); keep(); say(S("8881") == (1200, 25), "記分割：1200@25", S("8881"))
        form("賣了", "8881"); fill(q, "賣了幾股", 100); fill(q, "成交價", 30); date(D); keep(); x = T()[0]; say(S("8881") == (1100, 25) and x["stock_id"] == "8881" and abs(x["pnl"] - 486.3) < .1, "再記賣出：1100@25、賺 486", (S("8881"), x["pnl"]))
        form("買了", "8881"); fill(q, "買了幾股", 100); fill(q, "成交價", 100); date("2026-07-01"); t = body(); shot(q, "32-late-buy", False); say("2026/12/15 的分割也照著重算了" in t and "1,500" in t, "補記分割前的買進：存之前看得到 1,500 股", q.locator(".rec").last.inner_text().replace("\n", " / ")); keep(); say(S("8881")[0] == 1500 and abs(S("8881")[1] - 25) < .001, "存好：1500@25", S("8881")); q.get_by_role("button", name="復原").first.click(); q.wait_for_timeout(1500); say(S("8881") == (1100, 25), "按復原：回到 1100@25", S("8881"))
        b = stock("8882", False); A("POST", f"/holdings/{b}/sell", json={"shares": 100, "price": 30, "sold_on": D}); known("8882"); go(q, "/holdings"); t = body(); shot(q, "33-sold-first"); say("賣出比分割先記了，要先刪掉那筆" in t, "先賣後知道分割：持倉頁說先刪那筆", t[:600].replace("\n", " / "))
        form("分割.*好幾股", "8882"); fill(q, "分割後一共幾股", 800); date(D); t = body(); shot(q, "34-split-late", False); keep(); t = body(); shot(q, "35-split-refused", False); say(S("8882") == (200, 100) and "先到賣出紀錄刪掉那筆" in t, "照樣記分割：擋下來、說怎麼做、沒寫", q.locator(".rec").last.inner_text().replace("\n", " / "))
        w = ctx(1280, 860); z = page(w); go(z, "/today"); shot(z, "36-today"); say("NaN" not in text(z), "今天頁有分割提醒時正常"); w.close(); k.close()
        for i in (a, b): A("DELETE", f"/holdings/{i}")
    @step("每一頁")
    def _():
        for w, dev in ((390, "phone"), (1280, "desktop")):
            k = ctx(w, 844 if w == 390 else 860); q = page(k)
            for path in ("/", "/screen", "/stock/0050", "/today", "/paper", "/holdings", "/money", "/exposure", "/details", "/us", "/us/screen", "/us/screen?p=pe", "/us/stock/VOO"):
                n0 = len(errs); go(q, path); t = text(q); over = q.evaluate("document.documentElement.scrollWidth-document.documentElement.clientWidth"); al = [x.inner_text()[:80] for x in q.query_selector_all("[role=alert], .error") if x.is_visible()]
                shot(q, f"p-{dev}{path.replace('/', '_').replace('?', '_')}"); say(over <= 1 and len(t) > 60 and len(errs) == n0 and not al and "NaN" not in t and "undefined" not in t, f"{dev} {path}", f"超寬 {over}、字 {len(t)}、錯 {errs[n0:][:2]}、紅字 {al[:2]}")
            k.close()
    br.close()
json.dump({"res": res, "errs": errs}, open(OUT / "report.json", "w"), ensure_ascii=False, indent=1)
print("== ", VER, sum(r[0] for r in res), "過", sum(not r[0] for r in res), "沒過")
