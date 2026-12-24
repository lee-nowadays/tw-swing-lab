import sys, time, re, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from load import load
R = load("rdata/run.py")
import kit  # edge/kit.py
from kit import main_text, run_all
globals().update({k: R[k] for k in ("SITE", "OLD", "NOW", "btn", "typ", "f", "mode", "expand", "yes", "picker", "holds", "msg", "small", "Mix", "sh")})


def ledger(e):
    """這次改的 saveMatch、sendOnce、訊息"""
    A = lambda m, u, b=None: e.api(m, u, b)  # noqa: E731
    Rl = e.px.rules

    def clean():
        Rl[:] = []
        for _ in range(2):
            for h in A("GET", "/holdings"): A("DELETE", f"/holdings/{h['id']}")
            for t in A("GET", "/trades"): A("DELETE", f"/trades/{t['id']}")
    full = lambda: [(h["shares"], h["cost"], h["bought_on"], h["stop"]) for h in A("GET", "/holdings")]  # noqa: E731
    kinds = lambda i: [(x["kind"], x["shares"], x["price"]) for x in A("GET", f"/holdings/{i}/entries")["entries"]]  # noqa: E731
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def start(entries=False, **b):
                clean()
                i = A("POST", "/holdings", {"stock_id": "0056", "shares": 3000, "cost": 36.5, "bought_on": "2025-12-01", **b})["id"]
                if entries: A("POST", f"/holdings/{i}/entries", {"kind": "cash_dividend", "date": "2026-01-10", "amount": 500})
                e.go(p, "/holdings"); expand(p, "0056")
                return i
            other_buy = lambda i, n=1000: A("POST", f"/holdings/{i}/entries", {"kind": "buy", "date": "2026-12-16", "shares": n, "price": 35})  # noqa: E731

            def save(): btn(p, "存", ".hl").click()
            def words(): return {"畫面說": small(p), "列": p.locator(".head1").first.inner_text().replace("\n", " ")[:80], "欄": p.locator(".hl .box input").evaluate_all("a => a.map(x => x.value)")}

            def costonly(entries):
                i = start(entries); other_buy(i); typ(p, "均價", "36.1"); save(); time.sleep(0.35); a = small(p); time.sleep(1.5)
                r = {"0.35 秒": a, **words(), "db": full(), "明細": kinds(i), "shot": e.shot(p, f"costonly{int(entries)}")}
                time.sleep(3); r["3 秒後還在"] = small(p); return r
            for en in (False, True):
                e.do(f"{size} 別台加買，這台只改均價（原本{'有' if en else '沒'}明細）", lambda en=en: costonly(en), p)

            def bothshares():
                i = start(); other_buy(i); typ(p, "股數", "3600"); save(); time.sleep(1.5)
                r = {**words(), "db": full(), "shot": e.shot(p, "both")}
                time.sleep(3); r["3 秒後"] = small(p)
                typ(p, "股數", "4600"); save(); time.sleep(1.5); r["照新的再改 4600"] = [words(), full()]
                return r
            e.do(f"{size} 兩邊都改股數", bothshares, p)

            def sharesonly():
                i = start(); A("PUT", f"/holdings/{i}/match", {"shares": 3000, "cost": 40}); typ(p, "股數", "3600"); save(); time.sleep(1.5)
                return {**words(), "db 應 3600@40": full()}
            e.do(f"{size} 別台改均價，這台改股數", sharesonly, p)

            def same():
                i = start(); A("PUT", f"/holdings/{i}/match", {"shares": 3600, "cost": 36.5}); typ(p, "股數", "3600"); typ(p, "均價", "35"); save(); time.sleep(1.5)
                return {**words(), "db 應 3600@35": full()}
            e.do(f"{size} 兩邊改成一樣的股數", same, p)

            def dateonly():
                i = start(); A("PUT", f"/holdings/{i}/match", {"shares": 3000, "cost": 36.5, "bought_on": "2024-03-04"}); typ(p, "均價", "36.1"); save(); time.sleep(1.5)
                return {**words(), "db 日期該是別台改的 2024-03-04": full()}
            e.do(f"{size} 別台改買進日期，這台只改均價", dateonly, p)

            def gone():
                i = start(); A("DELETE", f"/holdings/{i}"); typ(p, "均價", "36.1"); save(); time.sleep(1.5)
                return {**words(), "db": full(), "shot": e.shot(p, "gone")}
            e.do(f"{size} 別台移出了，這台改均價", gone, p)

            def readfail():
                i = start(); Rl[:] = [dict(m="GET", p=r"/holdings\?t=", status=502, body=b"x", times=1)]
                typ(p, "均價", "36.1"); save(); time.sleep(1.5); n = [x["m"] for x in e.px.log if x["m"] == "PUT"]
                a = {**words(), "db": full()}; save(); time.sleep(1.5); a["再按"] = [small(p), full()]; return a
            e.do(f"{size} 先讀那一下失敗", readfail, p)

            def lost(after, date):
                i = start(); typ(p, "均價", "36.1")
                if date: typ(p, "買進日期", "20250601")
                Rl[:] = [dict(m="PUT", p=r"/match$", status=502, body=b"x", times=1, after=after)]
                save(); time.sleep(2.3); return {**words(), "db": full()}
            for af in (True, False):
                for dt in (True, False):
                    e.do(f"{size} 改均價{'和日期' if dt else ''}，回 502，其實{'有' if af else '沒'}存到", lambda af=af, dt=dt: lost(af, dt), p)

            def twice():
                i = start(True); typ(p, "均價", "36.1"); btn(p, "存", ".hl").dblclick(); time.sleep(2)
                return {**words(), "db": full(), "明細": kinds(i)}
            e.do(f"{size} 連點兩下存", twice, p)

            def nochange():
                i = start(True); save(); time.sleep(1.2); return {**words(), "db": full(), "明細": kinds(i)}
            e.do(f"{size} 沒改就按存", nochange, p)

            def decimals():
                i = start(cost=36.123456789); typ(p, "股數", "3001"); save(); time.sleep(1.2); return {**words(), "db 均價不能動": full()}
            e.do(f"{size} 均價很多位小數、只改股數", decimals, p)

            def nocost():
                i = start(cost=None); typ(p, "股數", "3001"); save(); time.sleep(1.2); a = [words(), full()]
                p.locator(".hl").get_by_label("均價", exact=True).first.fill("30"); save(); time.sleep(1.2); return [a, words(), full()]
            e.do(f"{size} 沒填均價那檔", nocost, p)

            def stopstale():
                i = start(); other_buy(i); mode(p, "其他"); typ(p, "停損價（只提醒）", "30"); btn(p, "存停損價", ".hl").click()
                seen = []
                for _ in range(12): seen.append(tuple(small(p))); time.sleep(0.15)
                time.sleep(1); return {"訊息變化": list(dict.fromkeys(seen)), "最後": small(p), "db": full(), "shot": e.shot(p, "stopstale")}
            e.do(f"{size} 別台加買，這台存停損價，訊息留著嗎", stopstale, p)

            def stopfresh():
                i = start(); mode(p, "其他"); typ(p, "停損價（只提醒）", "30"); btn(p, "存停損價", ".hl").click(); time.sleep(1.5); return [small(p), full()]
            e.do(f"{size} 平常存停損價", stopfresh, p)

            def buythenundo():
                i = start(); mode(p, "賣出"); typ(p, "賣了幾股", 1000); typ(p, "成交價", "35.4"); btn(p, "記下賣出", ".hl").click(); time.sleep(1.2); yes(p, "沒打錯")
                mode(p, "加買"); typ(p, "買了幾股", 100); typ(p, "成交價", "35"); btn(p, "加買", ".hl").click(); time.sleep(1.2); a = small(p)
                p.get_by_role("button", name="刪掉這筆紀錄").first.click(); yes(p, "刪掉"); time.sleep(1.5)
                return {"加買後": a, "刪紀錄後（舊的「記好了」要不見）": small(p), "上面": msg(p), "db": full()}
            e.do(f"{size} 加買後刪前面的賣出", buythenundo, p)

            def r429():
                i = start(); o = {}
                for st in (429, 403, 408):
                    Rl[:] = [dict(m="POST", p=r"/entries$", status=st, ctype="text/plain", body=b"Too Many", times=1)]
                    mode(p, "加買"); typ(p, "買了幾股", 100); typ(p, "成交價", "35"); btn(p, "加買", ".hl").click(); time.sleep(1.3); o[st] = [small(p), full()]
                return o
            e.do(f"{size} 加買時 429／403／408", r429, p)
            clean()


def pages(e):
    """部位分析、今天頁這次改的字；全站負號；ETF 的策略選過"""
    import sqlite3
    for s, n, c, d in (("0050", 5000, 95.6, "2026-10-02"), ("00631L", 7280, 19.1, "2026-03-05"), ("2330", 57, 2600, "2026-10-01"), ("2317", 300, None, None), ("QQQ", 5, 700, "2026-07-01")):
        e.api("POST", "/holdings", {"stock_id": s, "shares": n, "cost": c, "bought_on": d, "stop": None, "note": ""})
    e.api("PUT", "/settings", {"capital": 1000000, "plan": "half", "holdings_done": True})
    con = sqlite3.connect(e.db)
    cols = [r[1] for r in con.execute("pragma table_info(picks)")]
    e.rec("picks 欄位、種類", cols=cols, kinds=con.execute("select kind, count(*), min(date), max(date) from picks group by 1").fetchall())
    for d in ("2026-11-16", "2026-12-16"):
        con.execute("insert or replace into picks (date, stock_id, rank, kind, pattern, reason, close, stop) values (?, '00631L', 0, 'etf', 'etf', 'ETF 新買點：測試', 22, null)", (d,))
    con.execute("insert or replace into picks (date, stock_id, rank, kind, pattern, reason, close, stop) values ('2026-12-10', '2330', 1, 'stock', 'breakout', '測試選過', 2000, 1900)")
    con.commit(); con.close()
    e.rec("API 選過", etf=e.api("GET", "/stock/00631L").get("picks"), tsmc=e.api("GET", "/stock/2330").get("picks"))
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def expo():
                e.go(p, "/exposure", 1.2); t = p.locator("main").inner_text(); e.shot(p, "exposure", True)
                return {"賺賠卡": p.locator(".tile", has_text="賺賠").first.inner_text(), "00631L 那句": [x for x in t.split("\n") if "右邊的百分比" in x], "要注意": p.locator("ul.list li").all_inner_texts()}
            e.do(f"{size} 部位分析的字", expo, p)

            def today():
                e.go(p, "/today", 1); e.shot(p, "today"); return p.locator("main > a.card").first.inner_text()
            e.do(f"{size} 今天頁持倉卡", today, p)

            def etf():
                o = {}
                for s in ("00631L", "2330"):
                    e.go(p, f"/stock/{s}", 1); [x.click() for x in p.locator("main details > summary").all() if x.is_visible()]; time.sleep(0.5)
                    o[s] = [x for x in p.locator("main").inner_text().split("\n") if "選過" in x or "新買點" in x]
                return o
            e.do(f"{size} 策略選過", etf, p)

            def minus():
                o = {}
                for r in ("/", "/?tab=sector", "/?tab=inst", "/?tab=flow", "/?tab=rev", "/?tab=odd", "/screen", "/screen?p=cr", "/stock/2330", "/stock/00631L", "/today", "/holdings", "/paper", "/exposure", "/details"):
                    e.go(p, r, 0.8)
                    for x in p.locator("main details > summary").all():
                        if x.is_visible() and not x.evaluate("e => e.parentElement.open"): x.click()
                    if "/?tab" in r or r == "/":  # 走過每一個分頁
                        tabs = p.locator("main .tabbar .n-tabs-tab")
                        for k in range(tabs.count() if r == "/" else 0):
                            tabs.nth(k).click(); time.sleep(0.8)
                            t = p.locator("main").inner_text(); o[f"/ 分頁 {k} {tabs.nth(k).inner_text()[:6]}"] = [len(re.findall(r"−\d", t)), [m.group(0) for m in re.finditer(r"[^\n]{0,14}(?<![\d\w])-\d[^\n]{0,10}", t)][:5]]
                        if r != "/": continue
                    t = p.locator("main").inner_text()
                    o[r] = [len(re.findall(r"−\d", t)), [m.group(0) for m in re.finditer(r"[^\n]{0,14}(?<![\d\w])-\d[^\n]{0,10}", t)][:5]]
                return o
            e.do(f"{size} 負號：[−的個數, 還是 - 的例子]", minus, p)

            def sort():
                o = {}
                for r, h in (("/screen", "今天 %"), ("/screen", "20 日 %"), ("/exposure", "賺賠"), ("/screen", "距一年高點")):
                    e.go(p, r, 1); th = p.locator("main table th", has_text=h).first
                    if not th.count(): o[h] = "沒這欄"; continue
                    th.scroll_into_view_if_needed()
                    i = th.evaluate("e => [...e.parentElement.children].indexOf(e)"); vs = []
                    for _ in range(2):
                        th.click(); time.sleep(0.5)
                        v = th.evaluate("(e, i) => [...e.closest('table').querySelectorAll('tbody tr')].slice(0, 30).map(r => r.children[i]?.innerText)", i)
                        n = [float(re.sub(r"[^\d.−-]", "", x).replace("−", "-") or "nan") for x in v if x and re.search(r"\d", x)]
                        vs.append([v[:4], "順" if n == sorted(n) or n == sorted(n, reverse=True) else "沒排好"])
                    o[r + " " + h] = vs
                return o
            e.do(f"{size} 有負數的欄位排序", sort, p)

            def inputs():
                o = {}
                for r in ("/today", "/holdings", "/paper", "/screen", "/exposure", "/details"):
                    e.go(p, r, 0.7)
                    [x.click() for x in p.locator("main details > summary").all() if x.is_visible() and not x.evaluate("e => e.parentElement.open")]
                    if r == "/holdings": expand(p, "0050")
                    if r == "/screen":
                        for x in ("條件", "篩選", "自己設"): 
                            b = p.locator("main").get_by_role("button", name=re.compile(x))
                            if b.count() and b.first.is_visible(): b.first.click(); time.sleep(0.3)
                    o[r] = [x for x in p.locator("main input").evaluate_all("a => a.map(x => [x.getAttribute('aria-label') || x.placeholder, x.value])") if x[1]]
                return o
            e.do(f"{size} 輸入框裡的值", inputs, p)

            def capneg():
                e.go(p, "/holdings", 0.8); expand(p, "2330"); mode(p, "賣出"); typ(p, "賣了幾股", 1); btn(p, "收盤價", ".hl").click(); btn(p, "記下賣出", ".hl").click(); yes(p, "沒打錯"); time.sleep(1.2)
                a = p.locator(".ask").all_inner_texts(); p.get_by_role("button", name="算進去").click(); time.sleep(1.5)
                return {"問": a, "說": msg(p), "本金": e.api("GET", "/settings")["capital"], "row": p.locator(".trade").first.inner_text()}
            e.do(f"{size} 賠的賣出算進本金", capneg, p)


def pgflow(sizes, n):
    return R["g_mix"](f"newpg{n}", SITE, SITE, R["pg_site"], sizes)


def chunkdb(e):
    R["dbl"](e)


if __name__ == "__main__":
    print(json.dumps(R["setup"](), ensure_ascii=False), flush=True)
    print(sh(f"git -C {SITE} log --oneline -1"), flush=True)
    run_all([(R["g_pg"], "pg", NOW), (pgflow(["phone", "desktop"], 0), "newpg", NOW), (ledger, "ledger", NOW), (R["g_judge"], "judge", NOW), (pages, "pages", NOW),
             (R["g_stop"], "stop", NOW), (chunkdb, "dbl", NOW), (R["names"], "names", NOW)])
