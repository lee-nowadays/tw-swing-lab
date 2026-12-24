"""新手走查：第一次打開、沒有持股，每一頁、每個分頁走一遍，再從「還沒登記」走到登記好回今天頁。只用虛構持股。"""
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk

w = Walk()


def click(p, loc):
    (loc.tap if p.size == "phone" else loc.click)()


def pages(p):
    A = lambda name, fn: w.attempt(p, name, fn)

    def first(path, name):
        def f():
            w.go(p, path)
            w.shot(p, name + "-top", False)
            w.shot(p, name + "-full")
            return {"text": w.text(p, "main")[:2500], "h": p.evaluate("document.documentElement.scrollHeight"), "outside": w.outside(p)[:4]}
        return f
    A("市場首頁", first("/", "10market"))

    def more():
        click(p, p.get_by_role("button", name="看更多數字和說明"))
        time.sleep(.6)
        w.shot(p, "11market-more")
        click(p, p.get_by_role("button", name="收起").first)
    A("首頁看更多", more)
    for i, t in enumerate(["市場寬度", "類股", "三大法人", "籌碼", "異常個股", "月營收", "美股", "說明"]):
        def tab(t=t, i=i):
            click(p, p.locator(".ntabs .n-tabs-tab", has_text=t).first)
            time.sleep(.6)
            w.shot(p, f"12tab{i}")
            return {"url": p.url, "scrollY": p.evaluate("scrollY"), "h": p.evaluate("document.documentElement.scrollHeight"), "text": w.text(p, ".mk section")[:900]}
        A(f"首頁分頁 {t}", tab)
    A("選股", first("/screen", "20screen"))
    for i, t in enumerate(["自選", "強勢股", "接近新高", "營收創新高", "投信連買", "外資大買", "借券大增", "借券回補", "軋空候選", "融資退場", "爆量", "跌深"]):
        def tab(t=t, i=i):
            click(p, p.locator(".ntabs .n-tabs-tab", has_text=t).first)
            time.sleep(.5)
            if i in (0, 1, 5, 7):
                w.shot(p, f"21screen{i}", False)
            return {"count": p.locator(".count").first.inner_text(), "why": [x.inner_text() for x in p.locator(".mk > .why").all()], "warn": p.locator(".why.warn").count()}
        A(f"選股分頁 {t}", tab)

    def search():
        w.go(p, "/screen")
        box = p.locator(".fq")
        click(p, box)
        p.keyboard.type("台積電")
        time.sleep(.6)
        w.shot(p, "22screen-search", False)
        opts = p.locator(".n-base-select-option").all_inner_texts()[:8]
        click(p, p.locator(".n-base-select-option").first)
        time.sleep(.5)
        p.keyboard.press("Escape")
        w.shot(p, "23screen-picked", False)
        return {"opts": opts, "count": p.locator(".count").first.inner_text()}
    A("選股搜尋台積電", search)

    def nohit():
        w.go(p, "/screen")
        click(p, p.locator(".fq"))
        p.keyboard.type("0050")
        time.sleep(.6)
        o = p.locator(".n-base-select-option").all_inner_texts()[:8]
        p.keyboard.press("Escape")
        click(p, p.locator(".fsel"))
        time.sleep(.5)
        w.shot(p, "24screen-ind", False)
        p.keyboard.type("半導體")
        time.sleep(.4)
        click(p, p.locator(".n-base-select-option").first)
        time.sleep(.4)
        p.keyboard.press("Escape")
        time.sleep(.3)
        w.shot(p, "25screen-ind-picked", False)
        return {"0050": o, "count": p.locator(".count").first.inner_text()}
    A("選股產業", nohit)

    def star():
        w.go(p, "/screen")
        click(p, p.locator("tbody .cellbtn").first)
        time.sleep(.6)
        w.shot(p, "26screen-star", False)
        click(p, p.locator(".ntabs .n-tabs-tab", has_text="自選").first)
        time.sleep(.6)
        w.shot(p, "27screen-watch", False)
        return {"count": p.locator(".count").first.inner_text(), "wg": p.locator(".wg").inner_text()}
    A("加一檔自選", star)

    def sort():
        w.go(p, "/screen")
        click(p, p.locator("th", has_text="今天 %").first)
        time.sleep(.4)
        w.shot(p, "28screen-sort", False)
        return p.locator("tbody tr").first.inner_text()
    A("選股點欄位排序", sort)

    A("個股頁沒選股票", first("/stock", "30stock-empty"))

    def find():
        w.go(p, "/stock")
        inp = p.locator(".find input")
        click(p, inp)
        p.keyboard.type("台積")
        time.sleep(1)
        w.shot(p, "31stock-suggest", False)
        click(p, p.locator(".n-base-select-option").first)
        time.sleep(1.8)
        w.shot(p, "32stock-2330", False)
        w.shot(p, "32stock-2330-full")
        return {"url": p.url, "text": w.text(p)[:900]}
    A("個股搜尋台積", find)

    def typed():
        inp = p.locator(".find input")
        click(p, inp)
        p.keyboard.type("鴻海")
        p.keyboard.press("Enter")
        time.sleep(2)
        w.shot(p, "33stock-typed-name", False)
        return {"url": p.url, "text": w.text(p)[:500]}
    A("打中文名字直接按 Enter（鴻海）", typed)

    def bad():
        w.go(p, "/stock/9999")
        w.shot(p, "34stock-9999", False)
        return w.text(p)[:300]
    A("打不存在的代號 9999", bad)

    def stockmore():
        w.go(p, "/stock/2330")
        click(p, p.get_by_role("button", name="20、50 日線和成交值"))
        time.sleep(.4)
        click(p, p.locator(".morebox > summary"))
        time.sleep(1)
        w.shot(p, "35stock-more")
        return {"t": p.locator(".morebox").inner_text()[:2500]}
    A("個股看更多", stockmore)
    A("0050 個股頁", first("/stock/0050", "36stock-0050"))
    A("今天頁", first("/today", "40today"))

    def todaymore():
        click(p, p.locator(".more > summary"))
        time.sleep(.6)
        w.shot(p, "41today-more")
        return p.locator(".more").inner_text()[:4000]
    A("今天頁更多", todaymore)

    def invest():
        w.go(p, "/today")
        click(p, p.get_by_role("button", name="1 萬"))
        time.sleep(.8)
        w.shot(p, "42today-invest")
        return p.locator(".invest").inner_text()
    A("1 萬照規則買什麼", invest)
    A("模擬帳戶", first("/paper", "50paper"))

    def paperopen():
        for s in p.locator(".paper > details > summary").all():
            click(p, s)
            time.sleep(.4)
        w.shot(p, "51paper-open")
        return w.text(p)[:4000]
    A("模擬帳戶全部打開", paperopen)

    def papersetup():
        w.go(p, "/paper")
        click(p, p.get_by_role("button", name="改開始日期或本金"))
        time.sleep(.5)
        w.shot(p, "52paper-setup", False)
    A("模擬帳戶設定", papersetup)
    A("持倉", first("/holdings", "60holdings"))
    A("部位分析", first("/exposure", "70exposure"))
    A("策略回測", first("/details", "80details"))
    A("舊網址 /forward", first("/forward", "81forward"))
    A("不存在的頁 /login", first("/login", "90login"))


def journey(p):
    """從市場首頁的今天卡開始：照畫面上的按鈕一路走"""
    A = lambda name, fn: w.attempt(p, name, fn)

    def s1():
        w.go(p, "/")
        click(p, p.locator(".todaycard"))
        time.sleep(1)
        u1 = p.url
        click(p, p.get_by_role("button", name="照券商庫存登記"))
        time.sleep(1)
        w.shot(p, "J1-holdings", False)
        return {"after_card": u1, "after_btn": p.url}
    A("J1 首頁→今天→登記", s1)

    def s2():
        click(p, p.get_by_role("button", name="加入一檔"))
        time.sleep(.5)
        w.shot(p, "J2-form", False)
        click(p, p.get_by_role("button", name="加入", exact=True))
        time.sleep(.6)
        w.shot(p, "J3-empty-submit", False)
        return w.text(p)[:400]
    A("J2 空白直接按加入", s2)

    def s3():
        inp = p.locator(".addcard .picker input")
        click(p, inp)
        p.keyboard.type("台積電")
        time.sleep(1)
        w.shot(p, "J4-suggest", False)
        # 不點建議，直接填股數
        p.keyboard.press("Escape")
        s = p.get_by_label("股數")
        click(p, s)
        p.keyboard.type("50")
        click(p, p.get_by_label("均價"))
        p.keyboard.type("1000")
        click(p, p.get_by_role("button", name="加入", exact=True))
        time.sleep(1.2)
        w.shot(p, "J5-name-only", False)
        return {"msg": p.locator(".msg").all_inner_texts(), "holdings": [(h["stock_id"], h["shares"]) for h in w.api(p, "GET", "/holdings")]}
    A("J3 只打名字沒點建議就存", s3)

    def s4():
        if not p.locator(".addcard").count():
            w.rec("表單關掉了")
            for h in w.api(p, "GET", "/holdings"):
                w.api(p, "DELETE", f"/holdings/{h['id']}")
            w.go(p, "/holdings")
            click(p, p.get_by_role("button", name="加入一檔"))
        inp = p.locator(".addcard .picker input")
        inp.fill("")
        click(p, inp)
        p.keyboard.type("2330")
        time.sleep(1)
        click(p, p.locator(".n-base-select-option").first)
        time.sleep(.4)
        p.get_by_label("股數").fill("50")
        p.get_by_label("均價").fill("1000")
        w.shot(p, "J6-filled", False)
        click(p, p.get_by_role("button", name="加入", exact=True))
        time.sleep(1.2)
        w.shot(p, "J7-saved", False)
        return {"text": w.text(p)[:600], "buttons": [b.inner_text() for b in p.locator("main button:visible").all()], "holdings": [(h["stock_id"], h["shares"]) for h in w.api(p, "GET", "/holdings")]}
    A("J4 選建議登記 2330", s4)

    def s5():
        badge = p.locator("nav.tabs .badge").all_inner_texts()
        click(p, p.locator(".metabs a").first)
        time.sleep(1.2)
        w.shot(p, "J8-today-partial", False)
        w.shot(p, "J8-today-partial-full")
        return {"badge": badge, "text": w.text(p)[:900]}
    A("J5 回今天頁", s5)

    def s6():
        click(p, p.get_by_role("button", name="台股都登記完了"))
        time.sleep(.6)
        w.shot(p, "J9-confirm", False)
        t = p.locator(".n-dialog").inner_text()
        click(p, p.get_by_role("button", name="都登記完了", exact=True).last)
        time.sleep(1)
        w.shot(p, "J10-done", False)
        return {"dialog": t, "text": w.text(p)[:600], "badge": p.locator("nav.tabs .badge").all_inner_texts()}
    A("J6 按台股都登記完了", s6)

    def s7():
        click(p, p.locator(".more > summary"))
        time.sleep(.5)
        w.shot(p, "J11-more")
        w.go(p, "/")
        w.shot(p, "J12-home", False)
        w.go(p, "/exposure")
        w.shot(p, "J13-exposure")
        w.go(p, "/stock/2330")
        w.shot(p, "J14-stock", False)
        return p.locator(".mine").inner_text()
    A("J7 登記完看其他頁", s7)


def reset(p):
    for h in w.api(p, "GET", "/holdings"):
        w.api(p, "DELETE", f"/holdings/{h['id']}")
    s = w.api(p, "GET", "/settings")
    w.rec("設定", s=s)
    r = w.api(p, "PUT", "/settings", {**{k: v for k, v in (s.get("settings") or s).items()}, "holdings_done": False, "watch": []})
    w.rec("設定改回", r=r)


with w.page("phone") as p:
    t = w.api(p, "GET", "/today")
    w.rec("today api", light=t["light"], light_text=t["light_text"], summary=t["summary"], detail=t["detail"], etf_rule=t["etf_rule"], us=(t.get("us") or {}).get("summary"),
          picks=[(x["stock_id"], x["kind"], x["reason"]) for x in t["picks"]], decisions=t["decisions"])
    pages(p)
    journey(p)
    reset(p)
with w.page("desktop") as p:
    pages(p)
    journey(p)
