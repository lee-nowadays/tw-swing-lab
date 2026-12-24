"""走查共用：開瀏覽器、記每一步、截圖。每個角色一個資料夾 scripts/uitest/p/<角色>/run.py，執行方式 python run.py BASE OUT。
資料都在 runner 的暫存 sqlite，跑完就丟；只用虛構的持股。"""
import contextlib
import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

SIZES = {"phone": (390, 844), "small": (360, 640), "tablet": (820, 1180), "desktop": (1280, 800), "wide": (1920, 1000)}
ROUTES = ["/", "/screen", "/stock/2330", "/today", "/holdings", "/paper", "/exposure", "/details", "/login"]


class Walk:
    def __init__(self):
        self.base, self.out = sys.argv[1].rstrip("/"), Path(sys.argv[2])
        self.out.mkdir(parents=True, exist_ok=True)
        self.log = []
        self.now = os.environ.get("FAKE_NOW") or None  # 伺服器的假時間，瀏覽器跟著用

    @contextlib.contextmanager
    def page(self, size="phone", clock=True, **kw):
        """新的瀏覽器視窗（localStorage 是空的）。clock=False 就用真的時間。"""
        w, h = SIZES[size] if isinstance(size, str) else size
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            touch = w < 900
            ctx = b.new_context(viewport={"width": w, "height": h}, locale="zh-TW", timezone_id="Asia/Taipei", color_scheme="dark",
                                is_mobile=touch, has_touch=touch, device_scale_factor=2 if touch else 1, service_workers="block", **kw)
            if self.now and clock:
                ctx.clock.install(time=self.now.replace(" ", "T") + "+08:00")
            p = ctx.new_page()
            p.set_default_timeout(8000)
            p.size = size
            p.errs = []
            p.on("console", lambda m: m.type == "error" and p.errs.append(m.text[:300]))
            p.on("pageerror", lambda x: p.errs.append("PAGEERROR " + str(x)[:300]))
            p.on("response", lambda r: r.status >= 400 and p.errs.append(f"HTTP {r.status} {r.request.method} {r.url.replace(self.base, '')}"))
            try:
                yield p
            finally:
                self.rec("errors", size=str(size), errors=p.errs[:40])
                b.close()

    def go(self, p, path, wait=0.8):
        p.goto(self.base + path, wait_until="networkidle")
        time.sleep(wait)

    def shot(self, p, name, full=True):
        f = self.out / f"{p.size if isinstance(p.size, str) else 'x'.join(map(str, p.size))}-{name}.png"
        p.screenshot(path=str(f), full_page=full)
        return f.name

    def rec(self, what, **kw):
        self.log.append({"what": what, **kw})
        print(json.dumps(self.log[-1], ensure_ascii=False, default=str)[:3000], flush=True)
        (self.out / "log.json").write_text(json.dumps(self.log, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    def attempt(self, p, what, fn):
        """做一件事；失敗不會中斷，會記錯誤和截圖。"""
        try:
            r = fn()
            self.rec(what, size=str(p.size), ok=True, result=r if isinstance(r, (dict, list, str, int, float, bool)) else None)
        except Exception as e:  # noqa: BLE001
            with contextlib.suppress(Exception):
                self.shot(p, f"FAIL-{len(self.log)}")
            self.rec(what, size=str(p.size), ok=False, error=str(e)[:700])

    def api(self, p, method, path, body=None):
        r = p.request.fetch(self.base + "/api" + path, method=method, data=body)
        return r.json() if "json" in r.headers.get("content-type", "") else r.text()

    def text(self, p, sel="main"):
        return p.locator(sel).first.inner_text()

    OUTSIDE = """() => [...document.querySelectorAll('main *')].filter(e => { const r = e.getBoundingClientRect(); return r.width && e.offsetParent && (r.right > innerWidth + 1 || r.left < -1); })
      .map(e => e.tagName + '.' + String(e.className?.baseVal ?? e.className).slice(0, 50) + ' ' + (e.innerText || '').slice(0, 30)).slice(0, 12)"""

    def outside(self, p):
        """跑出畫面左右邊的元素（橫向捲動的表格、分頁列會列進來，自己判斷）"""
        return p.evaluate(self.OUTSIDE)
