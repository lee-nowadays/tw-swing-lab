"""建議的修法試一次：onError、sw、部位分析、買進日期。SITE 是套了 site.patch 的版本"""
import sys, time, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from load import load
B = load("r2code/b.py", r"^(run_all\(|G = \[)")
import kit
from kit import run_all
globals().update({k: B[k] for k in ("NOW", "seed", "NEW", "look", "docs", "cap", "ff", "VIS", "tabto", "BAD")})
LT = {"at": "2026-12-16", "date": "2026-12-16", "etfs": {"0050": {"leverage": 1, "holdings": [{"id": "2330", "name": "台積電", "w": 0.6}, {"id": "2317", "name": "鴻海", "w": 0.05}]}, "00631L": {"leverage": 2, "holdings": [{"id": "2330", "name": "台積電", "w": 0.6}, {"id": "2317", "name": "鴻海", "w": 0.05}]}}}


def expo(e):
    seed(e, (("0050", 1000, 60), ("00631L", 5000, 20.5), ("2317", 300, None)))
    e.px.rules = [{"p": "^/api/etf-lookthrough", "fn": lambda d: LT}]
    for s in ("phone", "desktop"):
        with e.page(s) as p:
            def go():
                e.go(p, "/exposure", 1.2); e.shot(p, "through", True); t = p.locator("main").inner_text()
                return {"那句": [x for x in t.split("\n") if "右邊的百分比" in x], "賺賠": p.locator(".tile", has_text="賺賠").first.inner_text(), "加起來": p.locator(".thru, .trow, .through").all_inner_texts()[:4]}
            e.do(f"{s} 有成分資料、持有 00631L", go, p)


def many(e):
    seed(e)
    with e.page() as p:
        def go():
            e.go(p, "/today", 1); e.px.rules = [{"p": "^/api/settings", **BAD}]; n = len(e.px.log); cap(p, 622000); time.sleep(1)
            o = []
            c = lambda: sum(x["p"].startswith("/api/settings") for x in e.px.log[n:])  # noqa: E731
            o.append(["改完", c()]); ff(p, 6, 21, 61); o.append(["重試完", c()]); ff(p, 300, 300); o.append(["再 10 分鐘", c()])
            for _ in range(5): p.evaluate(VIS, "hidden"); p.evaluate(VIS, "visible"); time.sleep(0.6)
            o.append(["切換五次", c()]); ff(p, 6); o.append(["+6 秒", c()]); ff(p, 21); o.append(["+21 秒", c()]); ff(p, 61); o.append(["+61 秒", c()]); ff(p, 300, 300, 300); o.append(["再 15 分鐘", c()])
            return o
        e.do("後端壞著時設定打了幾次", go, p)


def dates(e):
    with e.page() as p:
        def go():
            i = e.api("POST", "/holdings", {"stock_id": "0056", "shares": 3000, "cost": 36.5, "bought_on": "2025-12-01"})["id"]
            e.go(p, "/holdings", 1); p.locator(".head1").first.click(); p.wait_for_selector(".hl"); time.sleep(0.6)
            e.api("PUT", f"/holdings/{i}/match", {"shares": 3000, "cost": 36.5, "bought_on": "2024-03-04"})
            p.locator(".hl").get_by_label("均價", exact=True).fill("36.1"); p.locator(".hl").get_by_role("button", name="存", exact=True).click(); time.sleep(1.5)
            return [(h["cost"], h["bought_on"]) for h in e.api("GET", "/holdings")]
        e.do("別台改日期、這台只改均價", go, p)


run_all([(B["onerr"], "onerr", NOW), (B["swver"], "swver", NOW), (B["rev"], "rev", NOW), (B["N"]["upgrade"], "upgrade", NOW), (B["N2"]["login"], "login", NOW), (expo, "expo", NOW), (many, "many", NOW), (dates, "dates", NOW)])
