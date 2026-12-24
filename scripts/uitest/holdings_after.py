"""改版後的持倉頁（r29-holdings）：做和改版前一樣的事，再多看幾個畫面。"""
import time


def pick_calendar(h, page, box, d):
    """不打字、用月曆按到那一天（月曆從欄位現在的日期開始）。"""
    from datetime import datetime
    t = datetime.strptime(box.get_by_label("買進日期", exact=True).input_value(), "%Y/%m/%d").date()
    h.tap(box.locator(".cal").first)
    panel = page.locator(".n-date-panel").last
    for _ in range(t.year - d.year):
        h.tap(panel.locator(".n-date-panel-month__fast-prev"))
    for _ in range(max(0, t.month - d.month)):
        h.tap(panel.locator(".n-date-panel-month__prev"))
    h.tap(panel.locator(".n-date-panel-date:not(.n-date-panel-date--excluded)").nth(d.day - 1))


OUTSIDE = """() => [...document.querySelectorAll('.addcard *, .list *')].filter(e => { const r = e.getBoundingClientRect(); return r.width && (r.right > innerWidth - 16 || r.left < 16); })
  .map(e => e.tagName + '.' + String(e.className?.baseVal ?? e.className).slice(0, 40)).slice(0, 5)"""


def row(page, i=0):
    return " ".join(page.locator(".list .head1").nth(i).inner_text().split())


def walk(page, size, ctx, base, etfs, dates, attempt, rec, shot, box):
    page.goto(base + "/holdings", wait_until="networkidle")
    time.sleep(0.6)
    page.get_by_role("button", name="加入一檔").click()
    for i, (sid, n, c) in enumerate(etfs):
        def add(h):
            card = page.locator(".addcard")
            h.type(card.locator(".picker input"), sid)
            time.sleep(0.9)
            h.tap(page.locator(".n-base-select-option", has_text=sid).first)
            focus = page.evaluate("document.activeElement?.getAttribute('aria-label')")
            if i == 0:
                shot(page, size, "2-add-form", False)
                di = card.get_by_label("買進日期", exact=True)
                rec(size, "日期欄", readonly=di.get_attribute("readonly") is not None, box=box(di), outside=page.evaluate(OUTSIDE), font=di.evaluate("e => getComputedStyle(e).fontSize"))
                card.locator(".cal").first.click()
                time.sleep(0.4)
                shot(page, size, "3-date-panel", False)
                rec(size, "按月曆圖示後的焦點", focus=page.evaluate("document.activeElement?.tagName"))
                page.keyboard.press("Escape")
                page.locator(".addcard strong").first.click()
                time.sleep(0.3)
            h.type(card.get_by_label("股數"), n)
            h.type(card.get_by_label("均價"), c)
            n0 = h.n
            if i == 1:
                pick_calendar(h, page, card, dates[i])
            else:
                h.type(card.get_by_label("買進日期", exact=True), dates[i].strftime("%Y%m%d"))
            date_actions = h.n - n0
            shown = card.get_by_label("買進日期", exact=True).input_value()
            if i == 0:
                shot(page, size, "4-add-filled", False)
            h.tap(card.get_by_role("button", name="存好再登一檔" if i < 2 else "加入", exact=True))
            time.sleep(1)
            return {"date_actions": date_actions, "way": "月曆" if i == 1 else "打字", "shown": shown, "focus_after_pick": focus}
        attempt(size, f"登記 {sid}（買進日 {dates[i]}）", add, page)
    rec(size, "登記的資料", rows=[{k: r[k] for k in ("stock_id", "shares", "cost", "bought_on")} for r in ctx.request.get(f"{base}/api/holdings").json()])
    shot(page, size, "5-list")
    h0 = page.evaluate("document.documentElement.scrollHeight")

    def open1(h):
        h.tap(page.locator(".list .head1").first)
        time.sleep(1)
    attempt(size, "展開第一檔", open1, page)
    shot(page, size, "6-expanded")
    rec(size, "展開後", page_height=[h0, page.evaluate("document.documentElement.scrollHeight")], ledger=box(page.locator(".hl")),
        controls=page.locator(".hl button:visible, .hl input:visible").count(), text=len(page.locator(".hl").inner_text()),
        outside=page.evaluate(OUTSIDE))
    hl = page.locator(".hl")

    def match(h):
        h.type(hl.get_by_label("股數"), 1050)
        h.type(hl.get_by_label("均價"), 36.88)
        h.tap(hl.get_by_role("button", name="存", exact=True))
        time.sleep(1)
        return {"line": row(page), "msg": hl.locator("[role=status]").inner_text()}
    attempt(size, "把股數改成 1,050、均價改成 36.88", match, page)
    shot(page, size, "7-after-match")

    def enter(h):
        hl.get_by_label("均價").click()
        page.keyboard.type("36.9")
        page.keyboard.press("Enter")
        time.sleep(1)
        assert abs(ctx.request.get(f"{base}/api/holdings").json()[0]["cost"] - 36.9) < 1e-6, "沒有蓋掉舊的數字"
        return {"line": row(page), "cost": ctx.request.get(f"{base}/api/holdings").json()[0]["cost"]}
    attempt(size, "點進均價直接打、按 Enter 存", enter, page)

    def buy(h):
        h.tap(hl.get_by_text("加買", exact=True).first)
        h.type(hl.get_by_label("買了幾股"), 500)
        h.type(hl.get_by_label("成交價"), 40)
        h.type(hl.get_by_label("買進日期", exact=True), "3/7")
        shot(page, size, "8-buy")
        h.tap(hl.get_by_role("button", name="加買", exact=True))
        time.sleep(1)
        return {"line": row(page), "rows": hl.locator(".erow").all_inner_texts()}
    attempt(size, "加買 500 股（日期打 3/7）", buy, page)

    def match2(h):
        h.tap(hl.get_by_text("改股數均價", exact=True))
        h.type(hl.get_by_label("均價"), 37.5)
        h.tap(hl.get_by_role("button", name="存", exact=True))
        time.sleep(1)
        a = row(page)
        h.type(hl.get_by_label("股數"), 1500)
        h.tap(hl.get_by_role("button", name="存", exact=True))
        time.sleep(1)
        return {"cost_only": a, "both": row(page), "rows": hl.locator(".erow").all_inner_texts()}
    attempt(size, "有明細時：先只改均價，再改股數", match2, page)
    shot(page, size, "9-ledger")

    def edit(h):
        h.tap(hl.locator(".erow .eb").first)
        shot(page, size, "10-edit-entry")
        h.type(hl.locator(".erow.editing").get_by_label("日期", exact=True), "亂打")
        h.tap(hl.locator(".erow.editing").get_by_role("button", name="存", exact=True))
        bad = hl.locator("[role=alert]").inner_text()
        h.type(hl.locator(".erow.editing").get_by_label("日期", exact=True), "114/11/3")
        h.tap(hl.locator(".erow.editing").get_by_role("button", name="存", exact=True))
        time.sleep(1)
        return {"bad": bad, "msg": hl.locator("[role=status]").inner_text(), "first": hl.locator(".erow").first.inner_text()}
    attempt(size, "改明細的日期（先亂打、再打民國年）", edit, page)

    def other(h):
        h.tap(hl.get_by_text("其他", exact=True).first)
        time.sleep(0.3)
        shot(page, size, "11-other")
        out = page.evaluate(OUTSIDE)
        h.type(hl.get_by_label("配息金額"), 1200)
        h.tap(hl.get_by_role("button", name="加一筆", exact=True))
        time.sleep(1)
        h.type(hl.get_by_label("停損價（只提醒）"), 30)
        h.tap(hl.get_by_role("button", name="存停損價", exact=True))
        time.sleep(1)
        return {"msg": hl.locator("[role=status]").inner_text(), "outside": out, "stop": ctx.request.get(f"{base}/api/holdings").json()[0]["stop"]}
    attempt(size, "記配息、存停損價", other, page)

    def sell(h):
        h.tap(hl.get_by_text("賣出", exact=True).first)
        h.type(hl.get_by_label("賣了幾股"), 500)
        h.tap(hl.get_by_role("button", name="收盤價"))
        shot(page, size, "12-sell")
        h.tap(hl.get_by_role("button", name="記下賣出"))
        time.sleep(1.2)
        return {"line": row(page), "msg": page.locator(".msg").inner_text()}
    attempt(size, "賣 500 股", sell, page)
    shot(page, size, "13-after-sell")

    def again(h):
        page.reload(wait_until="networkidle")
        h.tap(page.get_by_role("button", name="加入一檔"))
        card = page.locator(".addcard")
        h.type(card.locator(".picker input"), "00878")
        time.sleep(0.9)
        h.tap(page.locator(".n-base-select-option", has_text="00878").first)
        h.type(card.get_by_label("股數"), 2500)
        h.type(card.get_by_label("均價"), 22)
        time.sleep(0.3)
        shot(page, size, "14-same-holding", False)
        h.tap(card.get_by_role("button", name="改成 2,500 股"))
        time.sleep(1)
        return {"line": row(page, 1), "msg": page.locator(".msg").inner_text(), "n": page.locator(".list .head1").count()}
    attempt(size, "已經有的那檔再登一次，選「改成」", again, page)

    # 股數和賺賠都很長的時候：不跑出卡片、不蓋到箭頭
    def long(h):
        hs = ctx.request.get(f"{base}/api/holdings").json()
        for r, n, c in ((hs[2], 17280, 20.35), (hs[1], 123456, 12.34)):
            ctx.request.put(f"{base}/api/holdings/{r['id']}/match", data={"shares": n, "cost": c})
        page.reload(wait_until="networkidle")
        time.sleep(0.8)
        shot(page, size, "15-long-numbers")
        hit = page.evaluate("""() => [...document.querySelectorAll('.head1')].map(e => {
            const r = s => e.querySelector(s).getBoundingClientRect();
            const xs = ['.c1 b', '.c2 b', '.c3 b', '.pl b'].map(r);
            return xs.slice(1).every((b, i) => b.left > xs[i].left + 20) && r('.pl b').right <= r('.chev').left + 1 && e.querySelector('.facts').scrollWidth <= e.querySelector('.facts').clientWidth + 1; })""")
        out = page.evaluate(OUTSIDE)
        assert not out, out
        return {"rows": [row(page, i) for i in range(3)], "fits": hit}
    attempt(size, "很長的數字", long, page)
