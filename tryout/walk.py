"""用假資料真的走一遍：真的後端、真的網頁。WebKit（iPhone 的瀏覽器核心）和 Chrome 各一次，順便截圖。"""
import json, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright
OUT = Path("out"); OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:5173"
BANNER = """() => { const p = document.createElement('p'); p.textContent = '測試畫面，數字全是假的'; p.style.cssText = 'margin:0;padding:6px 16px;font:13px/1.5 sans-serif;background:#5b4300;color:#fff;text-align:center'; document.body.prepend(p); }"""
OVER = """() => { const w = document.documentElement.clientWidth, o = []; for (const e of document.querySelectorAll('.say *, .saybox *, .said *')) { const r = e.getBoundingClientRect(); if (r.width && (r.right > w + 1 || r.left < -1)) o.push(e.tagName + '.' + e.className + ' ' + Math.round(r.right)); } return [document.documentElement.scrollWidth, w, o]; }"""
bad = []
def check(name, ok, info=""):
    print("ok " if ok else "BAD", name, "" if ok else info)
    if not ok: bad.append(name)

def walk(p, engine, width, height):
    tag = f"{engine}-{width}"
    b = p.webkit.launch() if engine == "webkit" else p.chromium.launch(channel="chrome")
    ctx = b.new_context(viewport={"width": width, "height": height}, device_scale_factor=2, is_mobile=width < 500, has_touch=width < 500, locale="zh-TW", timezone_id="Asia/Taipei", service_workers="block")
    page = ctx.new_page(); errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" and "422" not in m.text and "409" not in m.text else None)
    api = ctx.request
    held = lambda: {h["stock_id"]: (h["shares"], h["cost"]) for h in api.get(URL + "/api/holdings").json()}
    cash = lambda: {c["bank"]: c["amount"] for c in api.get(URL + "/api/money").json()["cash"]}
    def shot(n):
        page.wait_for_timeout(350); page.screenshot(path=str(OUT / f"{tag}-{n}.png"))
        sw, w, o = page.evaluate(OVER); check(f"{tag} {n} 沒有超出畫面", sw <= w and not o, (sw, w, o))
    def open_(path):
        page.goto(URL + path); page.wait_for_selector(".saybox textarea"); page.wait_for_timeout(1200); page.evaluate(BANNER)
    def say(text, dictated=False):
        t = page.locator(".saybox textarea")
        if dictated:  # 語音輸入：字進去了，但沒有送出輸入事件
            t.evaluate("(e, v) => { e.focus(); e.value = v; }", text)
        else:
            t.fill(text)
        page.get_by_role("button", name="試算").click()
    card = page.locator("section.say")
    def press(name):
        btn = card.get_by_role("button", name=name, exact=True); page.wait_for_timeout(1100); btn.click()
    was, was_cash = held(), cash()

    open_("/holdings"); shot("1-持倉頁")
    say("買了 0050 一百股", dictated=True); page.wait_for_selector(".saybox .error"); check(f"{tag} 說缺什麼", "還缺成交價" in page.locator(".saybox .error").inner_text()); shot("2-少說價錢")
    check(f"{tag} 字還留著", page.locator(".saybox textarea").input_value() == "買了 0050 一百股")
    say("買了 0050 一百股，一百塊", dictated=True); card.wait_for(); page.wait_for_timeout(1100); shot("3-試算")
    check(f"{tag} 還沒寫", held() == was)
    card.get_by_role("button", name="甲銀行").click(); page.wait_for_function("document.querySelectorAll('section.say li').length === 2"); page.wait_for_timeout(1100); shot("4-選好銀行")
    press("寫進去"); page.wait_for_selector("p.said"); page.wait_for_timeout(900); page.evaluate("document.querySelector('body > p') || 0"); shot("5-寫好了")
    check(f"{tag} 寫進去了", held()["0050"][0] == was["0050"][0] + 100 and cash()["甲銀行"] == was_cash["甲銀行"] - 10000, (held(), cash()))
    check(f"{tag} 清空了", page.locator(".saybox textarea").input_value() == "")
    say("買了 0050 一百股，一百塊"); page.wait_for_selector(".saybox .again"); shot("6-可能記過了")
    check(f"{tag} 沒有第二份", card.count() == 0)
    page.locator("p.said").get_by_role("button", name="復原").click() if page.locator("p.said").count() else say("復原剛剛那筆")
    card.wait_for(); page.wait_for_timeout(1100); shot("7-復原"); press("復原"); page.wait_for_selector("p.said"); page.wait_for_timeout(500)
    check(f"{tag} 復原了", held() == was and cash() == was_cash, (held(), cash()))

    open_("/money"); shot("8-資產頁")
    say("甲銀行轉五千到乙郵局，丙銀行信貸還剩一百一十七萬"); card.wait_for(); page.wait_for_timeout(1100); shot("9-轉帳和信貸")
    press("不要"); page.wait_for_selector("p.said"); check(f"{tag} 不要就沒動", cash() == was_cash); check(f"{tag} 按不要字還在", "轉五千" in page.locator(".saybox textarea").input_value())
    page.locator(".saybox summary").click(); shot("10-可以怎麼說")
    say("買了0050100股八十九塊"); page.wait_for_selector(".saybox .error"); shot("11-黏在一起")
    # 連按、換一句：只留最後一份
    t = page.locator(".saybox textarea"); t.fill("甲銀行領出五百"); t.press("Enter"); t.press("Enter"); card.wait_for(); say("甲銀行領出六百"); page.wait_for_function("document.querySelector('section.say')?.innerText.includes('600')"); page.wait_for_timeout(1100)
    card.get_by_role("button", name="寫進去").dblclick(); page.wait_for_selector("p.said"); page.wait_for_timeout(500); check(f"{tag} 連按只寫一次", cash()["甲銀行"] == was_cash["甲銀行"] - 600, cash())
    say("復原剛剛那筆"); card.wait_for(); press("復原"); page.wait_for_selector("p.said"); page.wait_for_timeout(500); check(f"{tag} 又復原了", held() == was and cash() == was_cash, (held(), cash()))
    # 選的那家不夠扣：說出來，還能改選
    open_("/holdings"); say("買了 0050 五千股，一百塊"); card.wait_for(); page.wait_for_timeout(1100); card.get_by_role("button", name="乙郵局").click(); card.locator("p.error").wait_for()
    check(f"{tag} 不夠扣說出來", "負的" in card.locator("p.error").inner_text() and card.get_by_role("button", name="甲銀行").count() == 1); shot("12-不夠扣")
    # 沒按就講下一件：第二張要說前一份不會寫
    say("甲銀行存入三千"); page.wait_for_function("document.querySelector('section.say')?.innerText.includes('前一份還沒按')"); page.wait_for_timeout(1100); shot("13-前一份還沒按")
    # 按了「寫進去」、回應斷在半路：再切回來會自己問清楚，只寫一次
    cut = []
    def broken(route):
        if cut: route.continue_(); return
        cut.append(1); route.fetch(); route.abort()
    page.route("**/api/voice/confirm", broken); before = cash()["甲銀行"]
    card.get_by_role("button", name="寫進去").click(); card.locator("p.error").wait_for(); page.evaluate("window.dispatchEvent(new Event('focus'))"); page.wait_for_selector("p.said"); page.wait_for_timeout(500)
    check(f"{tag} 斷線也只寫一次", cash()["甲銀行"] == before + 3000 and "寫好了" in page.locator("p.said").inner_text(), cash()); page.unroute("**/api/voice/confirm")
    page.locator("p.said").get_by_role("button", name="復原").click(); card.wait_for(); press("復原"); page.wait_for_selector("p.said"); page.wait_for_timeout(500); check(f"{tag} 最後跟一開始一樣", held() == was and cash() == was_cash)
    errs[:] = [e for e in errs if "ERR_FAILED" not in e and "Failed to load resource" not in e and "access control" not in e]
    check(f"{tag} 沒有頁面錯誤", not errs, errs[:5])
    b.close()

with sync_playwright() as p:
    for engine, w, h in (("webkit", 390, 844), ("chrome", 390, 844), ("webkit", 320, 640), ("chrome", 1280, 860)):
        try: walk(p, engine, w, h)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{engine}-{w} 走到一半停了"); print("BAD", engine, w, repr(e)[:1500])
(OUT / "report.txt").write_text("\n".join(bad) or "全過")
print("結果", bad or "全過")
