"""edge 第四輪：策略回測單一請求失敗；順便用注入的方式試兩個小修法有沒有用。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit import main_text, run_all

HTML502 = {"status": 502, "ctype": "text/html", "body": b"<html>Bad Gateway</html>"}
FIX = """() => document.addEventListener('input', (ev) => { const t = ev.target; if (t.tagName !== 'INPUT' || !t.closest('.n-input-number')) return;
  const v = t.value.normalize('NFKC').replace(/[,，\\s]/g, ''); if (v !== t.value) t.value = v; }, true)"""


def last(e):
    for s, n, c in (("0050", 3000, 60), ("2330", 50, 1000)):
        e.api("POST", "/holdings", {"stock_id": s, "shares": n, "cost": c, "bought_on": "2026-11-02"})
    with e.page("phone") as p:
        def pick():
            e.go(p, "/details")
            e.px.rules = [{"p": "^/api/portfolios/", **HTML502}]
            p.locator("button.prow").nth(1).click()
            p.wait_for_timeout(900)
            e.shot(p, "details-pick-fail")
            e.px.rules = []
            return main_text(p, 200)
        e.do("點一組看走勢，那一個請求失敗", pick, p)

        def first():
            e.px.rules = [{"p": "^/api/portfolios/", **HTML502}]
            e.go(p, "/details")
            e.px.rules = []
            return main_text(p, 200)
        e.do("打開策略回測時第一組的走勢失敗", first, p)

        def css():
            e.go(p, "/paper")
            p.add_style_tag(content=".status{grid-template-columns:minmax(0,1fr)}")
            p.get_by_role("button", name="改開始日期或本金").click()
            p.wait_for_timeout(400)
            e.shot(p, "paper-css-fix")
            return p.get_by_role("button", name="用這個設定重新開始").bounding_box()
        e.do("試修：.status 加 grid-template-columns: minmax(0, 1fr)", css, p)

        for v in ("17,280", "１７２８０"):
            def js(v=v):
                e.go(p, "/holdings")
                p.evaluate(FIX)
                p.locator(".list .head1", has_text="0050").first.click()
                p.wait_for_timeout(900)
                p.locator(".hl").get_by_label("股數").click()
                p.keyboard.type(v, delay=30)
                p.locator(".hl").get_by_label("均價").click()
                p.keyboard.type("1,234.5", delay=30)
                p.locator(".hl").get_by_role("button", name="存", exact=True).click()
                p.wait_for_timeout(900)
                return [(h["stock_id"], h["shares"], h["cost"]) for h in e.api("GET", "/holdings")]
            e.do(f"試修：輸入時先拿掉逗號和全形（{v}、1,234.5）", js, p)


run_all([(last, "last", "2026-12-16 21:30:00")])
