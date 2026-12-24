import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk

w = Walk()


def tap(p, loc):
    loc.scroll_into_view_if_needed()
    (loc.tap if (p.viewport_size["width"] < 900) else loc.click)()
    time.sleep(0.25)


def typ(p, loc, s):
    tap(p, loc)
    p.keyboard.type(str(s))
    time.sleep(0.1)


def seen(p, loc):
    """這個元素現在在畫面上看得到嗎（扣掉上面分頁列、下面導覽列）"""
    if not loc.count():
        return "沒有這個元素"
    return loc.first.evaluate("e => { const r = e.getBoundingClientRect(); return { top: Math.round(r.top), bottom: Math.round(r.bottom), vh: innerHeight, scroll: Math.round(scrollY), seen: r.top >= 40 && r.bottom <= innerHeight - 60, text: e.innerText.slice(0,120) } }")


def pick(p, sid):
    c = p.locator(".addcard")
    typ(p, c.locator(".picker input"), sid)
    time.sleep(0.9)
    o = p.locator(".n-base-select-option", has_text=sid)
    if o.count():
        tap(p, o.first)
        return True
    return False


def add(p, sid, n, c, d=None, btn="加入", shot=None):
    card = p.locator(".addcard")
    hit = pick(p, sid)
    foc = p.evaluate("document.activeElement?.getAttribute('aria-label')")
    typ(p, card.get_by_label("股數"), n)
    typ(p, card.get_by_label("均價"), c)
    if d:
        typ(p, card.get_by_label("買進日期", exact=True), d)
    if shot:
        w.shot(p, shot, False)
    tap(p, card.get_by_role("button", name=btn, exact=True))
    time.sleep(1)
    return {"hit": hit, "focus": foc, "msg": seen(p, p.locator(".msg"))}


ACT = "document.activeElement ? document.activeElement.tagName + ' ' + (document.activeElement.getAttribute('aria-label') || '') : ''"
with w.page("phone") as p:
    def probe():
        out = {}
        for s in ("0056", "00878", "006208", "00919", "0050", "00981A", "00"):
            r = w.api(p, "GET", f"/stocks?q={s}")
            out[s] = [(x["stock_id"], x["name"], x.get("close"), x.get("close_date")) for x in r][:20 if s == "00" else 2]
        return out
    w.attempt(p, "有哪些 ETF", probe)
    for r in ("/today", "/holdings", "/exposure"):
        w.attempt(p, f"空的 {r}", lambda r=r: (w.go(p, r), w.shot(p, "00-empty" + r.replace("/", "-")), w.text(p, "main")[:700])[-1])

    def a1():
        w.go(p, "/holdings")
        tap(p, p.get_by_role("button", name="加入一檔"))
        w.shot(p, "01-add-empty", False)
        return p.evaluate(ACT)
    w.attempt(p, "打開加入表單（焦點）", a1)
    w.attempt(p, "登 0056 一年前打字", lambda: add(p, "0056", 3000, 36.5, "20251216", "存好再登一檔", "02-add-0056"))
    w.shot(p, "03-after-first", False)

    def cal():
        card = p.locator(".addcard")
        pick(p, "00878")
        typ(p, card.get_by_label("股數"), 5000)
        typ(p, card.get_by_label("均價"), 21.8)
        v0 = card.get_by_label("買進日期", exact=True).input_value()
        tap(p, card.locator(".cal").first)
        time.sleep(0.4)
        w.shot(p, "04-calendar", False)
        pan = p.locator(".n-date-panel").last
        tap(p, pan.locator(".n-date-panel-month__month-year").first)
        time.sleep(0.5)
        w.shot(p, "05-calendar-title-tapped", False)
        p.keyboard.press("Escape")
        time.sleep(0.4)
        tap(p, card.locator("strong").first)
        typ(p, card.get_by_label("買進日期", exact=True), "114/12/20")
        tap(p, card.get_by_role("button", name="加入", exact=True))
        time.sleep(1)
        return {"第二檔日期預設": v0, "msg": seen(p, p.locator(".msg")), "form_open": card.count()}
    w.attempt(p, "登 00878 用月曆看看", cal)
    w.shot(p, "06-two", False)

    def bad():
        tap(p, p.get_by_role("button", name="加入一檔"))
        r = add(p, "00999", 1000, 10, None, "加入", "07-unknown-filled")
        w.shot(p, "08-unknown-saved")
        return r
    w.attempt(p, "登一個查不到的代號 00999", bad)

    def third():
        tap(p, p.get_by_role("button", name="加入一檔"))
        return add(p, "006208", 200, 150, "20260105", "加入")
    w.attempt(p, "登 006208", third)
    w.shot(p, "09-list")
    w.rec("持倉", rows=w.api(p, "GET", "/holdings"), text=w.text(p))
    for r in ("/today", "/exposure", "/stock/0056", "/stock/00878", "/stock/006208", "/stock/00999", "/paper", "/"):
        w.attempt(p, f"登記後 {r}", lambda r=r: (w.go(p, r, 1.5), w.shot(p, "10-reg" + r.replace("/", "-")), w.text(p, "main")[:2500])[-1])

    def rm():
        w.go(p, "/holdings")
        tap(p, p.locator(".head1", has_text="00999"))
        time.sleep(0.8)
        w.shot(p, "11-unknown-open", False)
        tap(p, p.locator(".hl").get_by_text("其他", exact=True))
        b = p.get_by_role("button", name="移出這檔")
        s0 = seen(p, b)
        tap(p, b)
        time.sleep(0.5)
        w.shot(p, "12-remove-ask", False)
        tap(p, p.locator(".n-dialog").get_by_role("button", name="移出"))
        time.sleep(1)
        w.shot(p, "13-removed", False)
        return {"btn": s0, "msg": seen(p, p.locator(".msg"))}
    w.attempt(p, "移出 00999", rm)

    def done():
        w.go(p, "/today")
        b0 = p.locator(".badge").all_inner_texts()
        tap(p, p.get_by_role("button", name="台股都登記完了"))
        time.sleep(0.5)
        w.shot(p, "14-done-ask", False)
        tap(p, p.locator(".n-dialog").get_by_role("button", name="都登記完了"))
        time.sleep(1.5)
        w.shot(p, "15-done")
        b1 = p.locator(".badge").all_inner_texts()
        head = p.locator(".verdict h1").inner_text()
        tap(p, p.locator(".tabs a").first)
        time.sleep(1.5)
        card = p.locator(".todaycard").all_inner_texts()
        b2 = p.locator(".badge").all_inner_texts()
        w.shot(p, "16-market-after-done", False)
        p.reload(wait_until="networkidle")
        time.sleep(1)
        return {"badge": [b0, b1, b2, p.locator(".badge").all_inner_texts()], "head": head, "card": card}
    w.attempt(p, "台股都登記完了", done)

    def inv():
        w.go(p, "/today")
        tap(p, p.locator(".invest .quick").get_by_role("button", name="3 萬"))
        time.sleep(0.4)
        a = p.evaluate(ACT)
        w.shot(p, "17-invest-3")
        t = w.text(p, ".invest")
        typ(p, p.get_by_label("今天要投入多少錢"), "8000")
        t2 = w.text(p, ".invest")
        return {"active": a, "text": t, "8000之後": p.get_by_label("今天要投入多少錢").input_value(), "t2": t2[:500]}
    w.attempt(p, "投入 3 萬", inv)

    def more():
        w.go(p, "/today")
        tap(p, p.locator("details.more > summary"))
        time.sleep(0.5)
        w.shot(p, "18-today-more")
        return w.text(p, "details.more")[:3500]
    w.attempt(p, "今天頁 更多", more)

    def openrow(i=0):
        w.go(p, "/holdings")
        tap(p, p.locator(".list .head1").nth(i))
        time.sleep(0.9)
    hl = p.locator(".hl")

    def buy():
        openrow(0)
        w.shot(p, "20-open", False)
        tap(p, hl.get_by_text("加買", exact=True).first)
        typ(p, hl.get_by_label("買了幾股"), 500)
        typ(p, hl.get_by_label("成交價"), 38.2)
        w.shot(p, "21-buy-filled", False)
        tap(p, hl.get_by_role("button", name="加買", exact=True))
        time.sleep(1)
        w.shot(p, "22-bought", False)
        return {"ok": seen(p, hl.locator("[role=status]")), "head": seen(p, p.locator(".item.open .head1"))}
    w.attempt(p, "加買 500", buy)

    def cost():
        tap(p, hl.get_by_text("改股數均價", exact=True))
        typ(p, hl.get_by_label("均價"), 36.8)
        tap(p, hl.get_by_role("button", name="存", exact=True))
        time.sleep(1)
        w.shot(p, "23-cost", False)
        return {"ok": seen(p, hl.locator("[role=status]")), "head": seen(p, p.locator(".item.open .head1"))}
    w.attempt(p, "調整均價", cost)

    def div():
        before = p.locator(".item.open .head1").inner_text()
        tap(p, hl.get_by_text("其他", exact=True))
        w.shot(p, "24-other", False)
        typ(p, hl.get_by_label("配息金額"), 3210)
        tap(p, hl.get_by_role("button", name="加一筆", exact=True))
        time.sleep(1)
        w.shot(p, "25-div", False)
        w.shot(p, "25-div-full")
        return {"ok": seen(p, hl.locator("[role=status]")), "same_head": before == p.locator(".item.open .head1").inner_text(), "head": before}
    w.attempt(p, "記配息", div)

    def stop():
        typ(p, hl.get_by_label("停損價（只提醒）"), 34)
        tap(p, hl.get_by_role("button", name="存停損價", exact=True))
        time.sleep(1)
        w.shot(p, "26-stop", False)
        return {"ok": seen(p, hl.locator("[role=status]"))}
    w.attempt(p, "設停損", stop)

    def sell():
        tap(p, hl.get_by_text("賣出", exact=True).first)
        typ(p, hl.get_by_label("賣了幾股"), 1000)
        tap(p, hl.get_by_role("button", name="收盤價"))
        a = p.evaluate(ACT)
        w.shot(p, "27-sell-filled", False)
        tap(p, hl.get_by_role("button", name="記下賣出"))
        time.sleep(1.2)
        w.shot(p, "28-sold", False)
        w.shot(p, "28-sold-full")
        return {"active": a, "msg": seen(p, p.locator(".msg")), "hl_ok": seen(p, hl.locator("[role=status]"))}
    w.attempt(p, "賣 1000", sell)

    def undo():
        b = p.get_by_role("button", name="刪掉這筆紀錄")
        tap(p, b)
        time.sleep(0.5)
        w.shot(p, "29-undo-ask", False)
        tap(p, p.locator(".n-dialog").get_by_role("button", name="刪掉"))
        time.sleep(1.2)
        w.shot(p, "30-undone", False)
        return {"msg": seen(p, p.locator(".msg")), "rows": [(r["stock_id"], r["shares"], r["cost"], r["stop"]) for r in w.api(p, "GET", "/holdings")], "hl": hl.count() and hl.inner_text()}
    w.attempt(p, "刪賣出紀錄", undo)
    w.shot(p, "30-undone-full")
    for r in ("/today", "/exposure", "/stock/0056", "/paper"):
        w.attempt(p, f"做完之後 {r}", lambda r=r: (w.go(p, r, 1.5), w.shot(p, "31-after" + r.replace("/", "-")), w.text(p, "main")[:2500])[-1])
    w.attempt(p, "更多裡的停損", lambda: (w.go(p, "/today"), tap(p, p.locator("details.more > summary")), w.text(p, "details.more")[:900])[-1])

    def links():
        openrow(0)
        return {"holdings 裡連到個股頁的連結": p.locator("main a[href^='/stock/']").count()}
    w.attempt(p, "持倉到個股", links)

    def back():
        w.go(p, "/today")
        tap(p, p.locator(".metabs a", has_text="持倉"))
        time.sleep(1)
        tap(p, p.get_by_role("button", name="加入一檔"))
        pick(p, "00919")
        typ(p, p.locator(".addcard").get_by_label("股數"), 2000)
        p.go_back()
        time.sleep(1)
        u = p.url
        p.go_forward()
        time.sleep(1.2)
        return {"back": u, "form": p.locator(".addcard").count()}
    w.attempt(p, "填到一半按返回", back)

for size in ((390, 480),):
    with w.page(size) as p:
        def small():
            w.go(p, "/holdings")
            tap(p, p.get_by_role("button", name="加入一檔"))
            card = p.locator(".addcard")
            pick(p, "00919")
            w.shot(p, "40-picked", False)
            out = {}
            for lab, v in (("股數", 2000), ("均價", 22.5), ("買進日期", "20251216")):
                card.get_by_label(lab, exact=True).tap()
                p.keyboard.type(str(v))
                time.sleep(0.3)
                w.shot(p, f"41-{lab}", False)
                out[lab] = {"欄": seen(p, card.get_by_label(lab, exact=True)), "鈕": seen(p, card.get_by_role("button", name="加入", exact=True))}
            card.locator(".cal").first.tap()
            time.sleep(0.5)
            w.shot(p, "42-cal", False)
            return out
        w.attempt(p, "矮視窗 加入", small)

        def small2():
            w.go(p, "/holdings")
            tap(p, p.locator(".list .head1").first)
            time.sleep(0.8)
            w.shot(p, "43-open", False)
            hl = p.locator(".hl")
            tap(p, hl.get_by_text("賣出", exact=True).first)
            w.shot(p, "44-sell", False)
            tap(p, hl.get_by_text("其他", exact=True).first)
            tap(p, hl.locator(".kindsel"))
            time.sleep(0.4)
            w.shot(p, "45-kind", False)
        w.attempt(p, "矮視窗 明細", small2)

with w.page("desktop") as p:
    for r in ("/today", "/holdings", "/exposure", "/stock/0056", "/paper"):
        w.attempt(p, f"電腦 {r}", lambda r=r: (w.go(p, r, 1.5), w.shot(p, "50" + r.replace("/", "-")), {"outside": w.outside(p)})[-1])

    def dopen():
        w.go(p, "/holdings")
        tap(p, p.locator(".list .head1").first)
        time.sleep(0.9)
        w.shot(p, "51-open")
        tap(p, p.locator(".hl").get_by_text("其他", exact=True))
        w.shot(p, "52-other")
    w.attempt(p, "電腦 展開", dopen)
