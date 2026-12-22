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
SIZES = {"phone": (390, 844), "desktop": (1280, 800)}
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
    try_(persona, size, "按一次貼上全部", p, lambda: p.get_by_role("button", name="一次貼上全部").click())
    try_(persona, size, "貼上 4 行", p, lambda: p.locator(".bulk textarea").fill("2330 1500 800\n0056 3張 30\n2317 20 150\nQQQ 2 400"))
    step(persona, size, "一次貼上預覽", p, shot="bulk-preview")
    try_(persona, size, "存起來", p, lambda: (p.get_by_role("button", name=re.compile("存起來")).click(), time.sleep(3)))
    step(persona, size, "加完持倉", p, shot="holdings-after-add")
    # 再貼一次同樣的：應該是改成這次的，不會變兩倍
    try_(persona, size, "再按一次貼上全部", p, lambda: p.get_by_role("button", name="一次貼上全部").click())
    try_(persona, size, "再貼 2 行", p, lambda: p.locator(".bulk textarea").fill("2330 1600\n0056 3張 31"))
    step(persona, size, "重貼預覽", p, shot="bulk-again-preview")
    try_(persona, size, "重貼存起來", p, lambda: (p.get_by_role("button", name=re.compile("存起來")).click(), time.sleep(3)))
    step(persona, size, "重貼之後", p, shot="holdings-after-again")
    # 加入一檔：打代號挑選單
    try_(persona, size, "按加入一檔", p, lambda: p.get_by_role("button", name="＋ 加入一檔").click())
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
        for fn in (newbie, holder, checker, dark):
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
