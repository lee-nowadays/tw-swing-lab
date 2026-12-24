import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk

w = Walk()


def tap(p, loc):
    loc.scroll_into_view_if_needed()
    (loc.tap if (p.viewport_size["width"] < 900) else loc.click)()
    time.sleep(0.25)


def typ(p, loc, s):
    tap(p, loc)
    p.keyboard.type(str(s))
    time.sleep(0.1)


def seen(p, loc):
    """這個元素現在在畫面上看得到嗎（扣掉上面分頁列、下面導覽列）"""
    if not loc.count():
        return "沒有這個元素"
    return loc.first.evaluate("e => { const r = e.getBoundingClientRect(); return { top: Math.round(r.top), bottom: Math.round(r.bottom), vh: innerHeight, scroll: Math.round(scrollY), seen: r.top >= 40 && r.bottom <= innerHeight - 60, text: e.innerText.slice(0,120) } }")


def pick(p, sid):
    c = p.locator(".addcard")
    typ(p, c.locator(".picker input"), sid)
    time.sleep(0.9)
    o = p.locator(".n-base-select-option", has_text=sid)
    if o.count():
        tap(p, o.first)
        return True
    return False


def add(p, sid, n, c, d=None, btn="加入", shot=None):
    card = p.locator(".addcard")
    hit = pick(p, sid)
    foc = p.evaluate("document.activeElement?.getAttribute('aria-label')")
    typ(p, card.get_by_label("股數"), n)
    typ(p, card.get_by_label("均價"), c)
    if d:
        typ(p, card.get_by_label("買進日期", exact=True), d)
    if shot:
        w.shot(p, shot, False)
    tap(p, card.get_by_role("button", name=btn, exact=True))
    time.sleep(1)
    return {"hit": hit, "focus": foc, "msg": seen(p, p.locator(".msg"))}



ACT = "document.activeElement ? document.activeElement.tagName + ' ' + (document.activeElement.getAttribute('aria-label') || '') : ''"
import json, os, sqlite3, subprocess
DBF = "/tmp/web.sqlite"


def seed():
    """暫存資料庫塞虛構的 ETF 收盤價：只有最近 6 個交易日（正式站的 ETF 價格也是從每日更新上線後才開始存）"""
    c = sqlite3.connect(DBF, timeout=30)
    days = [r[0] for r in c.execute("SELECT date FROM prices WHERE stock_id='TAIEX' ORDER BY date DESC LIMIT 6")][::-1]
    fake = {"0056": [35.9, 36.1, 35.7, 35.2, 35.0, 35.4], "00878": [22.4, 22.5, 22.3, 22.1, 22.0, 22.35], "00981A": [14.1, 14.2, 14.0, 13.7, 13.6, 13.9]}
    for s, xs in fake.items():
        for d, x in zip(days, xs):
            c.execute("INSERT OR REPLACE INTO prices(stock_id,date,open,high,low,close,volume,turnover) VALUES(?,?,?,?,?,?,?,?)", (s, d, x, x + .2, x - .2, x, 30000000, int(x * 3e7)))
    ids = [r[0] for r in c.execute("SELECT stock_id FROM prices WHERE date=? AND length(stock_id)=4 AND stock_id NOT LIKE '0%'", (days[-1],))]
    big = {"2330": 25.93e9, "2317": 13.9e9, "2454": 1.6e9, "2308": 2.6e9, "2382": 3.9e9, "2881": 13.9e9, "2882": 14.7e9, "2891": 19.6e9}
    c.execute("DELETE FROM kv WHERE key='shares_issued'")
    c.commit()
    c.close()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{DBF}"}
    code = ("import json,sys\nfrom twswing.web import db,dashboard\ne=db.get_engine()\n"
            "db.set_kv(e,'shares_issued',{'at':'2026-12-16T12:00:00+00:00','shares':json.loads(sys.argv[1])})\ndashboard.build_and_store(e)")
    r = subprocess.run([sys.executable, "-c", code, json.dumps({s: big.get(s, 3e8) for s in ids})], env=env, cwd=str(Path.cwd().parent / "site"), capture_output=True, text=True)
    return {"days": days, "n": len(ids), "rc": r.returncode, "out": (r.stdout + r.stderr)[-600:]}


try:
    w.rec("塞價格", r=seed())
except Exception as e:  # noqa: BLE001
    w.rec("塞價格失敗", e=str(e))


def reset(p, items, done=True):
    for h in w.api(p, "GET", "/holdings"):
        w.api(p, "DELETE", f"/holdings/{h['id']}")
    for t in w.api(p, "GET", "/trades"):
        c = sqlite3.connect(DBF, timeout=30); c.execute("DELETE FROM trades"); c.commit(); c.close()
        break
    for sid, n, cost, d in items:
        w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": cost, "bought_on": d, "stop": None, "note": ""})
    s = w.api(p, "GET", "/settings"); s.pop("_stored", None)
    w.api(p, "PUT", "/settings", {**s, "holdings_done": done})


A = [("0056", 3000, 36.5, "2025-12-16"), ("00878", 5000, 21.8, "2025-12-20"), ("006208", 200, 150, "2026-01-05")]
B = [("0050", 1000, 70, "2025-12-16"), ("00631L", 2000, 30, "2025-12-20"), ("00981A", 5000, 12, "2026-03-05")]


def head(p, i=0):
    return " ".join(p.locator(".list .head1").nth(i).inner_text().split())


def openrow(p, i=0):
    w.go(p, "/holdings")
    tap(p, p.locator(".list .head1").nth(i))
    time.sleep(0.9)


with w.page("phone") as p:
    for tag, items, sids in (("A", A, ("0056", "006208")), ("B", B, ("0050", "00981A"))):
        w.attempt(p, f"{tag} 重設", lambda: reset(p, items))
        for r in ("/holdings", "/today", "/exposure", *[f"/stock/{s}" for s in sids]):
            w.attempt(p, f"{tag} {r}", lambda r=r: (w.go(p, r, 1.5), w.shot(p, f"{tag}1" + r.replace("/", "-")), w.text(p, "main")[:2600])[-1])
        w.attempt(p, f"{tag} 更多", lambda: (w.go(p, "/today"), tap(p, p.locator("details.more > summary")), w.shot(p, f"{tag}2-more"), w.text(p, "details.more")[:2200])[-1])

    # 停損碰到
    def stophit():
        reset(p, A)
        h = w.api(p, "GET", "/holdings")[0]
        openrow(p, 0)
        hl = p.locator(".hl")
        tap(p, hl.get_by_text("其他", exact=True))
        typ(p, hl.get_by_label("停損價（只提醒）"), 36)
        tap(p, hl.get_by_role("button", name="存停損價", exact=True))
        time.sleep(1)
        w.shot(p, "C1-stop-saved", False)
        out = {"ok": seen(p, hl.locator("[role=status]")), "close": h["close"], "stop": w.api(p, "GET", "/holdings")[0]["stop"]}
        w.go(p, "/today"); w.shot(p, "C2-today-stop-hit")
        out["today 上半部"] = p.locator(".verdict").inner_text()
        tap(p, p.locator("details.more > summary")); time.sleep(0.4)
        w.shot(p, "C3-more-stop-hit", False)
        out["更多"] = w.text(p, "details.more")[:700]
        w.go(p, "/holdings"); out["持倉"] = head(p, 0)
        w.go(p, "/stock/0056"); out["個股頁有沒有停損"] = "停損" in w.text(p, "main")
        w.go(p, "/exposure"); out["部位分析有沒有停損"] = "停損" in w.text(p, "main")
        return out
    w.attempt(p, "停損碰到", stophit)

    hl = p.locator(".hl")

    def sell():
        openrow(p, 0)
        tap(p, hl.get_by_text("賣出", exact=True).first)
        typ(p, hl.get_by_label("賣了幾股"), 1000)
        tap(p, hl.get_by_role("button", name="收盤價"))
        w.shot(p, "D1-sell-filled", False)
        tap(p, hl.get_by_role("button", name="記下賣出"))
        time.sleep(1.2)
        w.shot(p, "D2-sold", False)
        return {"msg": seen(p, p.locator(".msg")), "head": head(p)}
    w.attempt(p, "第一檔賣 1000", sell)

    def sell2():
        openrow(p, 1)
        tap(p, hl.get_by_text("賣出", exact=True).first)
        typ(p, hl.get_by_label("賣了幾股"), 500)
        tap(p, hl.get_by_role("button", name="收盤價"))
        tap(p, hl.get_by_role("button", name="記下賣出"))
        time.sleep(1.2)
        w.shot(p, "D3-sold-second", False)
        return {"msg": seen(p, p.locator(".msg")), "head": head(p, 1)}
    w.attempt(p, "第二檔賣 500", sell2)

    def undo():
        w.go(p, "/holdings")
        b = p.get_by_role("button", name="刪掉這筆紀錄").first
        tap(p, b)
        w.shot(p, "D4-undo-ask", False)
        tap(p, p.locator(".n-dialog").get_by_role("button", name="刪掉"))
        time.sleep(1.2)
        w.shot(p, "D5-undone", False)
        return {"msg": seen(p, p.locator(".msg")), "heads": p.locator(".list .head1").all_inner_texts()}
    w.attempt(p, "刪第二檔賣出", undo)

    def undo2():
        openrow(p, 0)
        typ(p, hl.get_by_label("均價"), 36.2)
        tap(p, hl.get_by_role("button", name="存", exact=True))
        time.sleep(1)
        w.go(p, "/holdings")
        tap(p, p.get_by_role("button", name="刪掉這筆紀錄").first)
        tap(p, p.locator(".n-dialog").get_by_role("button", name="刪掉"))
        time.sleep(1.2)
        w.shot(p, "D6-undone-after-cost", False)
        return {"msg": seen(p, p.locator(".msg")), "rows": [(r["stock_id"], r["shares"], r["cost"], r["bought_on"]) for r in w.api(p, "GET", "/holdings")]}
    w.attempt(p, "賣了、調過均價、再刪賣出", undo2)

    def undo3():
        reset(p, A)
        openrow(p, 0)
        tap(p, hl.get_by_text("賣出", exact=True).first)
        typ(p, hl.get_by_label("賣了幾股"), 1000); typ(p, hl.get_by_label("成交價"), 35.4)
        tap(p, hl.get_by_role("button", name="記下賣出")); time.sleep(1)
        tap(p, hl.get_by_text("加買", exact=True).first)
        typ(p, hl.get_by_label("買了幾股"), 100); typ(p, hl.get_by_label("成交價"), 35)
        tap(p, hl.get_by_role("button", name="加買", exact=True)); time.sleep(1)
        top = {"msg還留著": seen(p, p.locator(".msg")), "ok": seen(p, hl.locator("[role=status]"))}
        w.shot(p, "D7-buy-after-sell", False)
        w.go(p, "/holdings")
        tap(p, p.get_by_role("button", name="刪掉這筆紀錄").first)
        tap(p, p.locator(".n-dialog").get_by_role("button", name="刪掉")); time.sleep(1.2)
        w.shot(p, "D8-undone-after-buy", False)
        return {**top, "rows": [(r["stock_id"], r["shares"], r["cost"], r["bought_on"]) for r in w.api(p, "GET", "/holdings")]}
    w.attempt(p, "賣了、又加買、再刪賣出", undo3)

    def names():
        out = {}
        reset(p, [])
        for t in ("元大高股息", "0056", "0O56"):
            w.go(p, "/holdings")
            tap(p, p.get_by_role("button", name="加入一檔"))
            c = p.locator(".addcard")
            typ(p, c.locator(".picker input"), t)
            time.sleep(0.8)
            tap(p, c.get_by_label("股數"))
            time.sleep(0.3)
            p.keyboard.type("1,000")
            time.sleep(0.2)
            v = c.get_by_label("股數").input_value()
            typ(p, c.get_by_label("均價"), "36.5")
            tap(p, c.get_by_role("button", name="加入", exact=True))
            time.sleep(1)
            w.shot(p, f"E-{t}", False)
            out[t] = {"股數欄": v, "msg": p.locator(".msg").all_inner_texts(), "form": c.count()}
        out["rows"] = [(r["stock_id"], r["name"], r["shares"]) for r in w.api(p, "GET", "/holdings")]
        return out
    w.attempt(p, "不選清單直接打名稱／代號", names)

    def wake():
        reset(p, A)
        w.go(p, "/holdings")
        t0 = time.time()

        def slow(route):
            if time.time() - t1[0] < 9:
                time.sleep(max(0, 9 - (time.time() - t1[0])))
            route.continue_()
        t1 = [time.time()]
        # 用瀏覽器裡的 fetch 延遲，不擋住這支程式
        p.add_init_script("if (sessionStorage.slow) { const f = window.fetch, t = performance.now(); window.fetch = async (...a) => { const left = 9000 - (performance.now() - t); if (left > 0) await new Promise((r) => setTimeout(r, left)); return f(...a); }; }")
        p.evaluate("sessionStorage.slow = '1'")
        p.reload(wait_until="domcontentloaded")
        time.sleep(3.5)
        w.shot(p, "F1-waking", False)
        a = p.locator(".waking").all_inner_texts()
        tap(p, p.get_by_role("button", name="加入一檔"))
        c = p.locator(".addcard")
        typ(p, c.get_by_label("股數"), 2000)
        typ(p, c.get_by_label("均價"), 22)
        tap(p, c.locator(".cal").first)
        w.shot(p, "F2-filled", False)
        b = c.count()
        time.sleep(7)
        w.shot(p, "F3-after-wake", False)
        n = c.count()
        p.evaluate("delete sessionStorage.slow")
        return {"waking": a, "醒來前表單": b, "醒來後表單": n, "active": p.evaluate(ACT)}
    w.attempt(p, "後端睡醒時填到一半", wake)

    def nav():
        reset(p, A)
        w.go(p, "/exposure")
        l = p.locator("main a[href='/stock/0056']").last
        tap(p, l); time.sleep(1.2)
        u = p.url
        m = p.locator(".mine").all_inner_texts()
        w.shot(p, "G1-stock", False)
        tap(p, p.locator(".mine").first); time.sleep(1)
        u2 = p.url
        w.shot(p, "G2-holdings", False)
        p.go_back(); time.sleep(1)
        return [u, m, u2, p.url]
    w.attempt(p, "個股頁來回", nav)

    def half():
        openrow(p, 0)
        tap(p, hl.get_by_text("加買", exact=True).first)
        typ(p, hl.get_by_label("買了幾股"), 777)
        tap(p, p.locator(".list .head1").nth(1)); time.sleep(0.6)
        tap(p, p.locator(".list .head1").nth(0)); time.sleep(0.6)
        return {"mode": hl.locator(".n-tabs-tab--active").all_inner_texts(), "inputs": hl.locator("input").evaluate_all("es => es.map(e => e.value)")}
    w.attempt(p, "填到一半點別檔再回來", half)

with w.page((390, 480)) as p:
    hl = p.locator(".hl")

    def s():
        out = {}
        openrow(p, 0)
        for t, lab, b in (("加買", "買了幾股", "加買"), ("賣出", "賣了幾股", "記下賣出"), ("其他", "配息金額", "加一筆"), ("其他", "停損價（只提醒）", "存停損價")):
            tap(p, hl.get_by_text(t, exact=True).first)
            tap(p, hl.get_by_label(lab))
            w.shot(p, f"H-{b}", False)
            out[b] = seen(p, hl.get_by_role("button", name=b, exact=True))
        typ(p, hl.get_by_label("配息金額"), 100)
        p.keyboard.press("Enter"); time.sleep(1)
        out["配息後 ok"] = seen(p, hl.locator("[role=status]"))
        w.shot(p, "H-配息後", False)
        return out
    w.attempt(p, "矮視窗各表單", s)

with w.page("desktop") as p:
    w.attempt(p, "重設", lambda: reset(p, A))
    for r in ("/today", "/holdings", "/exposure", "/stock/0056"):
        w.attempt(p, f"電腦A {r}", lambda r=r: (w.go(p, r, 1.5), w.shot(p, "A" + r.replace("/", "-")), {"outside": w.outside(p)})[-1])
    w.attempt(p, "重設B", lambda: reset(p, B))
    for r in ("/today", "/holdings", "/exposure"):
        w.attempt(p, f"電腦B {r}", lambda r=r: (w.go(p, r, 1.5), w.shot(p, "B" + r.replace("/", "-")), {"outside": w.outside(p)})[-1])
