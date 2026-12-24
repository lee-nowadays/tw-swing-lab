"""持倉頁：手機 390×844 和電腦 1280×800 各登記 3 檔虛構 ETF、填一年前的日期、把成本改對，數每件事要幾個動作。
用法：python holdings_walk.py http://127.0.0.1:8000 out before|after
"""
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE, OUT, VER = sys.argv[1].rstrip("/"), Path(sys.argv[2]), sys.argv[3]
OUT.mkdir(parents=True, exist_ok=True)
SIZES = {"phone": (390, 844), "desktop": (1280, 800)}
DATES = [date.today() - timedelta(days=d) for d in (372, 640, 200)]  # 一年前、快兩年前、半年前
# 虛構的 3 檔：代號、股數、每股成本
ETFS = [("0056", 1000, 36.5), ("00878", 2000, 21.8), ("006208", 300, 120.0)]
log = []


class Hand:
    """數使用者要做幾個動作：點一下＝1，打一段字＝1，按一個鍵＝1。"""

    def __init__(self, page):
        self.p, self.n = page, 0

    def tap(self, loc):
        loc.click(timeout=5000)
        self.n += 1
        time.sleep(0.35)

    def type(self, loc, text):
        loc.fill(str(text), timeout=5000)
        self.n += 1

    def keys(self, text):
        self.p.keyboard.type(text)
        self.n += 1

    def press(self, key):
        self.p.keyboard.press(key)
        self.n += 1


def shot(page, size, name, full=True):
    page.screenshot(path=str(OUT / f"{VER}-{size}-{name}.png"), full_page=full)


def rec(size, what, **kw):
    log.append({"ver": VER, "size": size, "what": what, **kw})
    print(json.dumps(log[-1], ensure_ascii=False), flush=True)


def attempt(size, what, fn, page):
    h = Hand(page)
    try:
        extra = fn(h) or {}
        rec(size, what, ok=True, actions=h.n, **extra)
    except Exception as e:  # noqa: BLE001
        rec(size, what, ok=False, actions=h.n, error=str(e)[:500])
        shot(page, size, f"FAIL-{len(log)}")


def box(loc):
    b = loc.bounding_box()
    return None if b is None else {k: round(v) for k, v in b.items()}


if VER == "before":
    from holdings_before import walk
else:
    from holdings_after import walk

with sync_playwright() as pw:
    b = pw.chromium.launch()
    for size, (w, hgt) in SIZES.items():
        ctx = b.new_context(viewport={"width": w, "height": hgt}, locale="zh-TW", timezone_id="Asia/Taipei", color_scheme="dark",
                            is_mobile=size == "phone", has_touch=size == "phone", device_scale_factor=2)
        page = ctx.new_page()
        errs = []
        page.on("console", lambda m, e=errs: m.type == "error" and e.append(m.text[:200]))
        page.on("pageerror", lambda x, e=errs: e.append(str(x)[:300]))
        # 每個尺寸都從空的持倉開始
        for r in ctx.request.get(f"{BASE}/api/holdings").json():
            ctx.request.delete(f"{BASE}/api/holdings/{r['id']}")
        try:
            walk(page, size, ctx, BASE, ETFS, DATES, attempt, rec, shot, box)
        except Exception as e:  # noqa: BLE001
            rec(size, "fatal", ok=False, error=str(e)[:600])
            shot(page, size, "FATAL")
        rec(size, "console_errors", errors=errs[:20])
        ctx.close()
    b.close()
(OUT / f"{VER}-log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
