"""改版前的持倉頁（main）：照使用者會做的順序操作。"""
import time


def pick_date_before(h, page, inp, d):
    """唯讀日期欄：開日曆、按上一年、按上個月、點日子。"""
    h.tap(inp)
    panel = page.locator(".n-date-panel").last
    want = (d.year, d.month)
    from datetime import date
    t = date.today()
    for _ in range(t.year - d.year):
        h.tap(panel.locator(".n-date-panel-month__fast-prev"))
    cur = (d.year, t.month)
    while cur[1] > want[1]:
        h.tap(panel.locator(".n-date-panel-month__prev"))
        cur = (cur[0], cur[1] - 1)
    cells = panel.locator(".n-date-panel-date:not(.n-date-panel-date--excluded)")
    h.tap(cells.nth(d.day - 1))
    return {"cell": cells.nth(0).evaluate("e => { const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)] }") if cells.count() else None}


def walk(page, size, ctx, base, etfs, dates, attempt, rec, shot, box):
    page.goto(base + "/holdings", wait_until="networkidle")
    time.sleep(0.6)
    shot(page, size, "1-empty")
    for i, (sid, n, c) in enumerate(etfs):
        def add(h):
            h.tap(page.get_by_role("button", name="加入一檔"))
            card = page.locator(".addcard")
            h.type(card.locator(".picker input"), sid)
            time.sleep(0.9)
            h.tap(page.locator(".n-base-select-option", has_text=sid).first)
            if i == 0:
                shot(page, size, "2-add-form", False)
                di = card.locator(".n-date-picker input")
                rec(size, "日期欄", readonly=di.get_attribute("readonly") is not None, value=di.input_value(), box=box(di),
                    font=di.evaluate("e => getComputedStyle(e).fontSize"))
                di.click()
                page.keyboard.type("2025-01-02")
                time.sleep(0.3)
                rec(size, "日期欄直接打字", value=di.input_value())
                shot(page, size, "3-date-panel", False)
                page.keyboard.press("Escape")
                page.locator(".addcard strong").first.click()
                time.sleep(0.3)
            n0 = h.n
            pick_date_before(h, page, card.locator(".n-date-picker input"), dates[i])
            date_actions = h.n - n0
            h.type(card.get_by_label("股數"), n)
            h.type(card.get_by_label("每股成本"), c)
            if i == 0:
                shot(page, size, "4-add-filled", False)
            h.tap(card.get_by_role("button", name="加入", exact=True))
            time.sleep(1)
            return {"date_actions": date_actions}
        attempt(size, f"登記 {sid}（買進日 {dates[i]}）", add, page)
    shot(page, size, "5-list")
    h0 = page.evaluate("document.documentElement.scrollHeight")

    def open1(h):
        h.tap(page.locator(".list .head1").first)
        time.sleep(1)
    attempt(size, "展開第一檔", open1, page)
    shot(page, size, "6-expanded")
    rec(size, "展開後", page_height=[h0, page.evaluate("document.documentElement.scrollHeight")], ledger=box(page.locator(".hl")),
        controls=page.locator(".hl button:visible, .hl input:visible").count(), text=len(page.locator(".hl").inner_text()))

    # 券商上均價是 36.88、股數 1,050：改成一樣
    def cost(h):
        a = page.locator(".hl .add")
        h.type(a.get_by_label("價格"), 36.88)
        h.tap(a.get_by_role("button", name="加一筆"))
        time.sleep(1)
        return {"line": page.locator(".list .head1 .sub").first.inner_text()}
    attempt(size, "只改成本（加一筆「調整成本」）", cost, page)
    shot(page, size, "7-after-cost")

    def shares(h):
        h.tap(page.locator(".hl .erow .eb").first)
        shot(page, size, "8-edit-open")
        e = page.locator(".hl .edit")
        h.type(e.get_by_label("股數"), 1050)
        h.tap(e.get_by_role("button", name="存", exact=True))
        time.sleep(1)
        return {"line": page.locator(".list .head1 .sub").first.inner_text()}
    attempt(size, "再把股數改成 1,050（要去改「開帳」那一筆）", shares, page)
    shot(page, size, "9-done")
