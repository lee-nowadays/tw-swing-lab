"""rtext 第二輪：部位分析、個股頁用全新的瀏覽器量小字；規則轉積極時今天頁的字；沒填均價那檔的說明。"""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk
w = Walk()
src = (Path(__file__).parent / "run1.py").read_text(encoding="utf-8")
SMALL = src.split('SMALL = """')[1].split('"""')[0].replace("\\\\s", "\\s")
with w.page("desktop") as p:
    for sid, n, c, stop in (("0050", 5000, 95.5, None), ("00631L", 7280, 19.14, 25.0), ("2330", 57, 2612.5, None), ("2317", 300, None, None)):
        w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": c, "bought_on": "2026-11-05", "stop": stop, "note": ""})
for size in ("phone", "desktop"):
    for name, path in (("exposure", "/exposure"), ("stock-2330", "/stock/2330"), ("home", "/"), ("mk-br", "/?tab=br"), ("mk-fl", "/?tab=fl"), ("details", "/details"), ("paper", "/paper")):
        with w.page(size) as p:
            def f():
                w.go(p, path, 0.9)
                w.shot(p, "f-" + name)
                a = p.evaluate(SMALL)
                return {k: a[k] for k in ("small", "smallNoTable", "all")} | {"notes": a["notes"][:14]}
            w.attempt(p, f"{size} {name}", f)
with w.page("phone") as p:
    t = w.api(p, "GET", "/today")
    (t.get("core") or {}).update(target="00631L")
    t["detail"].update(etf_target="00631L")
    t["etf_rule"] = {"title": "x", "state": "積極", "line": "規則目前是積極狀態（規則的做法是拿 00631L）。", "date": t["date"], "note": "這是規則的狀態，不是對你真錢的建議。"}
    p.route("**/api/today", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(t, ensure_ascii=False)))

    def g():
        w.go(p, "/today", 0.9)
        p.get_by_role("button", name="10 萬", exact=True).click()
        time.sleep(0.5)
        w.shot(p, "f-today-on")
        return p.locator(".invest").inner_text()
    w.attempt(p, "積極狀態的投入試算", g)
