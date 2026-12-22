"""三個試用角色用 headless Chromium 實際操作網站（手機 390×844、電腦 1280×800），存截圖、量頁首高度、記錄每一步。
資料都在 runner 的暫存 sqlite，跑完就丟。用法：python scripts/uitest/walk.py http://127.0.0.1:8000 out/
"""
import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
ROUTES = ["/", "/screen", "/stock/2330", "/today", "/holdings", "/paper", "/forward", "/exposure", "/details"]
SIZES = {"phone": (390, 844), "desktop": (1280, 800), "wide": (1920, 1000)}
log: list[dict] = []

MEASURE = """() => {
  const out = [];
  for (const el of document.querySelectorAll('body *')) {
    const s = getComputedStyle(el);
    if (s.position === 'sticky' || s.position === 'fixed') {
      const r = el.getBoundingClientRect();
      out.push({tag: el.tagName.toLowerCase(), cls: el.className && String(el.className).slice(0, 60),
                top: Math.round(r.top), h: Math.round(r.height), w: Math.round(r.width),
                text: (el.innerText || '').replace(/\\s+/g, ' ').slice(0, 160)});
    }
  }
  const small = [...document.querySelectorAll('.muted, .small, .note, .chip, small, .help, .caution, .sub, .legend')]
    .filter(e => e.offsetParent !== null).map(e => (e.innerText || '').replace(/\\s+/g, ' ').trim()).filter(Boolean);
  return {fixed: out, smallNotes: small.length, smallSample: small.slice(0, 40),
          scrollH: document.documentElement.scrollHeight, words: (document.body.innerText || '').length};
}"""


def step(persona, size, what, page, shot=None, **extra):
    rec = {"persona": persona, "size": size, "step": what, "url": page.url.replace(BASE, ""), **extra}
    try:
        rec["measure"] = page.evaluate(MEASURE)
    except Exception as e:  # noqa: BLE001
        rec["measure_error"] = str(e)
    if shot:
        p = OUT / f"{persona}-{size}-{shot}.png"
        page.screenshot(path=str(p), full_page=True)
        rec["shot"] = p.name
    log.append(rec)
    print(json.dumps({k: v for k, v in rec.items() if k != "measure"}, ensure_ascii=False), flush=True)


def go(page, path):
    page.goto(BASE + path, wait_until="networkidle")
    time.sleep(0.6)


def try_(persona, size, what, page, fn):
    try:
        fn()
        step(persona, size, what, page, ok=True, msg=_msg(page))
    except Exception as e:  # noqa: BLE001
        step(persona, size, what, page, ok=False, error=str(e)[:300], msg=_msg(page))


def _msg(page):
    try:
        return page.locator(".msg, .error, .card.error").all_inner_texts()[:3]
    except Exception:  # noqa: BLE001
        return []


def add_holding(page, sid, shares, cost):
    go(page, "/holdings")
    page.get_by_role("button", name="＋ 加入").click()
    page.get_by_label("股票代號").fill(sid)
    page.get_by_label("股數").fill(str(shares))
    page.get_by_label("每股成本").fill(str(cost))
    page.get_by_role("button", name="加入", exact=True).click()
    time.sleep(1)


def add_one(page, sid, shares, cost):
    page.get_by_role("button", name="加入一檔").click()
    page.locator(".addcard .picker input").fill(sid)
    time.sleep(0.8)
    page.locator(".addcard").get_by_label("股數").fill(str(shares))
    page.locator(".addcard").get_by_label("每股成本").fill(str(cost))
    page.keyboard.press("Tab")
    page.locator(".addcard").get_by_role("button", name="加入", exact=True).click()
    time.sleep(0.8)
    # 已經有這一檔：會先問要不要記成一筆買進
    again = page.get_by_role("button", name="記成買進")
    if again.count():
        again.first.click()
    time.sleep(1.2)


def persona_tour(p, persona, size):
    """每頁都看一次：截圖＋量固定區塊。"""
    for r in ROUTES:
        go(p, r)
        step(persona, size, f"看 {r}", p, shot="page" + r.replace("/", "_"))


def newbie(p, size):
    # 小資新手：第一次打開，只想知道今天能不能買、該做什麼
    persona = "newbie"
    persona_tour(p, persona, size)
    go(p, "/")
    for name in ["我的", "選股", "個股", "市場"]:
        go(p, "/today")
        try_(persona, size, f"點底下分頁「{name}」", p, lambda n=name: p.get_by_role("link", name=n).first.click())
    go(p, "/today")
    try_(persona, size, "打開更多", p, lambda: (p.locator("details.more > summary").click(), time.sleep(0.3)))
    try_(persona, size, "打開代定清單", p, lambda: p.locator("details.decide summary").click())
    step(persona, size, "代定清單打開後", p, shot="today-decide-open")
    try_(persona, size, "按「照券商庫存登記」", p, lambda: p.get_by_role("button", name="照券商庫存登記").click())


def holder(p, size):
    # 已經有持股的人：一次貼上全部（虛構的示範數字），再改一筆、記賣出、看各頁
    persona = "holder"
    go(p, "/holdings")
    # 一次貼上已經拿掉（使用者 12/22）：一檔一檔加
    for sid, n, c in (("2330", 1500, 800), ("0056", 3000, 30), ("2317", 20, 150), ("QQQ", 2, 400)):
        try_(persona, size, f"加入 {sid}", p, lambda sid=sid, n=n, c=c: add_one(p, sid, n, c))
    step(persona, size, "加完持倉", p, shot="holdings-after-add")
    # 加入一檔：打代號挑選單
    try_(persona, size, "按加入一檔", p, lambda: p.get_by_role("button", name="加入一檔").click())
    try_(persona, size, "打 11", p, lambda: (p.locator(".addcard .picker input").fill("11"), time.sleep(1.5)))
    step(persona, size, "代號選單", p, shot="picker-menu")
    try_(persona, size, "選第一個", p, lambda: (p.locator(".n-base-select-option").first.click(), time.sleep(0.5)))
    try_(persona, size, "填股數成本", p, lambda: (p.locator(".addcard").get_by_label("股數").fill("1280"), p.locator(".addcard").get_by_label("每股成本").fill("45.6"), p.keyboard.press("Tab")))
    step(persona, size, "加入表單填好", p, shot="add-form-filled")
    try_(persona, size, "取消", p, lambda: p.locator(".addcard").get_by_role("button", name="取消").click())
    # 點第一檔：往下展開明細；加一筆轉入、一筆調整成本；改開帳那筆
    try_(persona, size, "點第一檔", p, lambda: (p.locator(".list .item .head1").first.click(), time.sleep(1.5)))
    step(persona, size, "展開明細", p, shot="holdings-expand")
    try_(persona, size, "明細選轉入", p, lambda: (p.locator(".hl .kindsel").click(), time.sleep(0.4),
                                               p.locator(".n-base-select-option", has_text="轉入").first.click()))
    try_(persona, size, "填轉入股數", p, lambda: p.locator(".hl .add").get_by_label("股數").fill("500"))
    try_(persona, size, "加轉入", p, lambda: (p.locator(".hl").get_by_role("button", name="加一筆").click(), time.sleep(2)))
    try_(persona, size, "明細選調整成本", p, lambda: (p.locator(".hl .kindsel").click(), time.sleep(0.4),
                                                 p.locator(".n-base-select-option", has_text="調整成本").first.click()))
    try_(persona, size, "填調整後成本", p, lambda: p.locator(".hl .add").get_by_label("價格").fill("812.5"))
    try_(persona, size, "加調整成本", p, lambda: (p.locator(".hl").get_by_role("button", name="加一筆").click(), time.sleep(2)))
    step(persona, size, "調整成本之後", p, shot="ledger-after-adjust")
    try_(persona, size, "改開帳", p, lambda: (p.locator(".hl .erow").first.get_by_role("button", name="改").click(), time.sleep(0.5)))
    step(persona, size, "改一筆明細", p, shot="ledger-edit-row")
    go(p, "/today")
    try_(persona, size, "填今天要投入 50000", p, lambda: (p.get_by_placeholder("例如 50000").fill("50000"), time.sleep(2)))
    step(persona, size, "今天頁", p, shot="today")
    go(p, "/screen?p=watch")
    step(persona, size, "自選分組", p, shot="screen-watch")
    go(p, "/exposure")
    step(persona, size, "部位分析", p, shot="exposure-with-holdings")
    go(p, "/paper")
    try_(persona, size, "改開始日期或本金", p, lambda: (p.get_by_role("button", name="改開始日期或本金").click(), time.sleep(0.5)))
    step(persona, size, "模擬帳戶", p, shot="paper")
    go(p, "/stock/2330")
    step(persona, size, "個股 2330（有持有）", p, shot="stock-2330-held")
    try_(persona, size, "個股看更多", p, lambda: (p.locator("details.morebox > summary").click(), time.sleep(0.8)))
    step(persona, size, "個股 2330 看更多", p, shot="stock-2330-more")
    try_(persona, size, "股價圖加均線", p, lambda: (p.get_by_role("button", name="＋ 20、50 日線和成交值").click(), time.sleep(0.5)))
    # 同一檔再加一次：要變成明細裡的一筆買進，不是第二列
    go(p, "/holdings")
    try_(persona, size, "同一檔再加一次", p, lambda: add_one(p, "0056", "1000", "31"))
    step(persona, size, "持倉（同一檔再加一次）", p, shot="holdings-add-same")


def dark(p, size):
    # 深色模式（Naive UI 換上之後）：幾個主要頁面看顏色對不對
    persona = "dark"
    for r, shot in [("/today", "today"), ("/holdings", "holdings"), ("/screen", "screen"), ("/stock/2330", "stock"), ("/", "market")]:
        go(p, r)
        step(persona, size, f"深色 {r}", p, shot=shot)


def checker(p, size):
    # 每天收盤後都會看的謹慎型：比對各頁數字、日期、看規則狀態、看個股圖
    persona = "checker"
    for sid in ["0050", "00631L", "2330", "QQQ"]:
        go(p, f"/stock/{sid}")
        step(persona, size, f"個股 {sid}", p, shot=f"stock-{sid}")
    go(p, "/screen")
    step(persona, size, "選股", p, shot="screen")
    # 代號和產業都能多選（12/22）
    try_(persona, size, "選股多選代號", p, lambda: (p.get_by_label("代號或名稱").click(), p.keyboard.type("2330"), time.sleep(0.8),
                                                  p.keyboard.press("Enter"), p.keyboard.type("0050"), time.sleep(0.8), p.keyboard.press("Enter"),
                                                  p.keyboard.press("Escape"), time.sleep(0.5)))
    step(persona, size, "選股多選兩檔", p, shot="screen-multi")
    go(p, "/")
    step(persona, size, "市場（熱圖）", p, shot="market")
    go(p, "/paper")
    step(persona, size, "模擬帳戶", p, shot="paper")
    go(p, "/forward")
    step(persona, size, "前瞻檢查", p, shot="forward")
    go(p, "/details")
    step(persona, size, "策略回測", p, shot="details")
    for r in ROUTES:  # 來回切頁量頁首
        go(p, r)
        step(persona, size, f"切頁量頁首 {r}", p)


with sync_playwright() as pw:
    b = pw.chromium.launch()
    for size, (w, h) in SIZES.items():
        for fn in ((checker,) if size == "wide" else (newbie, holder, checker)):
            ctx = b.new_context(viewport={"width": w, "height": h}, locale="zh-TW", timezone_id="Asia/Taipei",
                                color_scheme="dark" if fn is dark else "light",
                                is_mobile=size == "phone", has_touch=size == "phone", device_scale_factor=1)
            page = ctx.new_page()
            errs: list[str] = []
            page.on("console", lambda m, e=errs: m.type == "error" and e.append(m.text[:200]))
            page.on("pageerror", lambda x, e=errs: e.append(str(x)[:200]))
            try:
                fn(page, size)
            except Exception as e:  # noqa: BLE001
                log.append({"persona": fn.__name__, "size": size, "fatal": str(e)[:400]})
            log.append({"persona": fn.__name__, "size": size, "console_errors": errs[:30]})
            ctx.close()
    b.close()
(OUT / "log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
print("done", len(log))
