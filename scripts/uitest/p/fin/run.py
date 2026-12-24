"""fixa：持倉和輸入修好了沒，照找到問題時的步驟重做一次。只用虛構持股。"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "edge"))
from kit import REPO, main_text, run_all  # noqa: E402

NOW = "2026-12-16 21:30:00"
SHORT = (390, 480)


def add_open(p):
    p.get_by_role("button", name="加入一檔").first.click()
    p.wait_for_selector(".addcard")


def f(p, label, scope="main"):
    return p.locator(scope).get_by_label(label, exact=True).first


def typ(p, label, text, scope="main"):
    x = f(p, label, scope)
    x.click()
    p.keyboard.press("Control+a")
    p.keyboard.type(text, delay=15)


def picker(p, text):
    x = p.locator(".addcard .picker input")
    x.click()
    x.fill(text)
    time.sleep(0.6)


def holds(e):
    return [(h["stock_id"], h["shares"], h["cost"], h.get("stop")) for h in e.api("GET", "/holdings")]


def msg(p):
    return p.locator(".msg").first.inner_text() if p.locator(".msg").count() else ""


def seen(p, sel):
    """真的看得到嗎：在畫面裡，而且那個點上面沒有被別的東西（底部導覽列）蓋住"""
    return p.evaluate("""(s) => { const e = document.querySelector(s); if (!e) return 'none'; const r = e.getBoundingClientRect();
      const x = r.left + Math.min(20, r.width / 2), y = r.top + r.height / 2; const t = document.elementFromPoint(x, y);
      return { text: e.innerText, top: Math.round(r.top), bottom: Math.round(r.bottom), vh: innerHeight, visible: !!t && (e.contains(t) || t.contains(e)) && y < innerHeight && y > 0 }; }""", sel)


def expand(p, sid):
    b = p.locator(".head1", has_text=sid).first
    if b.get_attribute("aria-expanded") != "true":
        b.click()
    p.wait_for_selector(".hl")
    time.sleep(0.5)


def mode(p, name):
    p.locator(".hl .n-tabs-tab", has_text=name).first.click()
    time.sleep(0.2)


def btn(p, name, scope="main"):
    return p.locator(scope).get_by_role("button", name=name, exact=True).first


def new(e, **b):
    return e.api("POST", "/holdings", {"cost": 36.5, "shares": 3000, "bought_on": "2025-12-01", **b})["id"]


# ---------- 1. 數字怎麼打都認得 ----------
def g_input(e):
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            e.go(p, "/holdings")
            for how, shares, cost in (("打字", "1,500", "1,050"), ("貼上", "１７，２８０ 股", "NT$36.88")):
                def go():
                    add_open(p)
                    picker(p, "0056")
                    p.locator(".n-base-select-option").first.click()
                    if how == "打字":
                        typ(p, "股數", shares, ".addcard")
                        typ(p, "均價", cost, ".addcard")
                    else:
                        f(p, "股數", ".addcard").fill(shares)
                        f(p, "均價", ".addcard").fill(cost)
                    s = e.shot(p, f"add-{'type' if how == '打字' else 'paste'}")
                    vals = [f(p, x, ".addcard").input_value() for x in ("股數", "均價")]
                    p.keyboard.press("Enter")
                    p.wait_for_selector(".addcard", state="detached")
                    r = holds(e)
                    for h in e.api("GET", "/holdings"):
                        e.api("DELETE", f"/holdings/{h['id']}")
                    e.go(p, "/holdings")
                    return {"vals": vals, "db": r, "shot": s}
                e.do(f"{size} 加入一檔 {how} {shares}／{cost}", go, p)

            def ime():
                add_open(p)
                f(p, "股數", ".addcard").click()
                cdp = p.context.new_cdp_session(p)
                mid = []
                for t in ("１", "１２", "１２０"):
                    cdp.send("Input.imeSetComposition", {"text": t, "selectionStart": len(t), "selectionEnd": len(t)})
                    mid.append(f(p, "股數", ".addcard").input_value())
                cdp.send("Input.insertText", {"text": "１２０"})
                time.sleep(0.2)
                r = {"選字中": mid, "選完": f(p, "股數", ".addcard").input_value(), "小計": p.locator(".addcard > .hint").all_inner_texts()}
                btn(p, "取消", ".addcard").click()
                return r
            e.do(f"{size} 中文輸入法打全形數字", ime, p)

            def bad():
                add_open(p)
                picker(p, "0056")
                p.locator(".n-base-select-option").first.click()
                out = {}
                for t in ("-5", "0", "1.5", "5張", "abc"):
                    typ(p, "股數", t, ".addcard")
                    btn(p, "加入", ".addcard").click()
                    time.sleep(0.2)
                    out[t] = [p.locator(".addcard .f").first.locator("span").first.inner_text(), msg(p)]
                s = e.shot(p, "bad-number")
                typ(p, "股數", "100", ".addcard")
                typ(p, "均價", "3萬", ".addcard")
                btn(p, "加入", ".addcard").click()
                time.sleep(0.2)
                out["均價 3萬"] = msg(p)
                btn(p, "取消", ".addcard").click()
                return {"out": out, "db": holds(e), "shot": s}
            e.do(f"{size} 怪數字：說清楚、不存", bad, p)

            def empty():
                add_open(p)
                btn(p, "加入", ".addcard").click()
                time.sleep(0.3)
                r = {"msg": msg(p), "原生提示欄位": p.locator(".addcard input[required]").count(), "shot": e.shot(p, "empty")}
                btn(p, "取消", ".addcard").click()
                return r
            e.do(f"{size} 空白送出", empty, p)

    hid = new(e, stock_id="2330", shares=50, cost=900)
    with e.page("desktop") as p:
        def match():
            e.go(p, "/holdings")
            expand(p, "2330")
            typ(p, "均價", "1,050", ".hl")
            p.keyboard.press("Enter")
            time.sleep(0.8)
            a = holds(e), p.locator(".hl p.small").first.inner_text()
            typ(p, "股數", "17,280", ".hl")
            p.keyboard.press("Enter")
            time.sleep(0.8)
            mode(p, "賣出")
            typ(p, "賣了幾股", "20,000", ".hl")
            over = p.locator(".hl .f").first.locator("span").first.inner_text()
            typ(p, "賣了幾股", "1,000", ".hl")
            typ(p, "成交價", "2,000", ".hl")
            e.shot(p, "sell")
            btn(p, "記下賣出", ".hl").click()
            time.sleep(1)
            return {"改均價": a, "超過": over, "賣完": holds(e), "msg": msg(p)}
        e.do("明細：改均價 1,050、股數 17,280、賣 1,000", match, p)
    e.api("DELETE", f"/holdings/{hid}")


# ---------- 2. 打名稱、錯的代號 ----------
def g_name(e):
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            e.go(p, "/holdings")

            def one(t, dialog=None):
                if not p.locator(".addcard").count():
                    add_open(p)
                picker(p, t)
                typ(p, "股數", "100", ".addcard")
                typ(p, "均價", "36.5", ".addcard")
                btn(p, "加入", ".addcard").click()
                time.sleep(0.9)
                r = {}
                if p.locator(".n-dialog").count():
                    r["問"] = p.locator(".n-dialog__content").inner_text()
                    r["dlg"] = e.shot(p, f"ask-{t}")
                    p.locator(".n-dialog").get_by_role("button", name=dialog or "回去改").click()
                    time.sleep(0.9)
                r |= {"msg": msg(p), "db": holds(e), "表單還在": p.locator(".addcard").count(), "選擇": p.locator(".addcard .strong").all_inner_texts()}
                r["shot"] = e.shot(p, f"name-{t}")
                return r
            for t, d in (("元大高股息", None), ("0O56", None), ("９９９９", "回去改"), ("00999a", "沒打錯，加入"), ("nvda", "沒打錯，加入"), ("00631l", None), ("２３３０", None), ("中信", "回去改")):
                e.do(f"{size} 打「{t}」不點清單", lambda t=t, d=d: one(t, d), p)

            def again():
                add_open(p)
                picker(p, "元大高股息")
                typ(p, "股數", "100", ".addcard")
                btn(p, "加入", ".addcard").click()
                time.sleep(0.9)
                r = {"選擇": p.locator(".addcard .strong").all_inner_texts(), "db": len(holds(e)), "shot": e.shot(p, "same")}
                btn(p, "取消", ".addcard").click()
                return r
            e.do(f"{size} 再打一次名稱（已登記的那檔）", again, p)
            e.do(f"{size} 總計", lambda: {"text": main_text(p, 600), "shot": e.shot(p, "name-list", True)}, p)
            for h in e.api("GET", "/holdings"):
                e.api("DELETE", f"/holdings/{h['id']}")


# ---------- 3. 存了但回應丟掉、舊分頁 ----------
def g_lost(e):
    with e.page("phone") as p:
        def add_lost():
            e.go(p, "/holdings")
            e.px.rules[:] = [dict(m="POST", p=r"/api/holdings$", status=502, body=b"bad", after=True, times=1)]
            add_open(p)
            picker(p, "鴻海")
            typ(p, "股數", "500", ".addcard")
            btn(p, "加入", ".addcard").click()
            time.sleep(2.2)
            return {"msg": msg(p), "表單還在": p.locator(".addcard").count(), "db": holds(e), "shot": e.shot(p, "add")}
        e.do("加入：存好了但回 502", add_lost, p)

        def add_real():
            e.px.rules[:] = [dict(m="POST", p=r"/api/holdings$", status=502, body=b"bad", times=1)]
            add_open(p)
            picker(p, "2412")
            typ(p, "股數", "5", ".addcard")
            btn(p, "加入", ".addcard").click()
            time.sleep(2.2)
            a = msg(p), holds(e)
            btn(p, "加入", ".addcard").click()
            time.sleep(1.2)
            return {"第一次": a, "再按": [msg(p), holds(e)]}
        e.do("加入：真的沒存到，再按一次", add_real, p)

        def two():
            e.px.rules[:] = []
            e.go(p, "/holdings")
            add_open(p)
            picker(p, "0056")
            typ(p, "股數", "1000", ".addcard")
            new(e, stock_id="0056", shares=1000)
            btn(p, "加入", ".addcard").click()
            time.sleep(1.2)
            r = {"選擇": p.locator(".addcard .strong").all_inner_texts(), "db": holds(e), "shot": e.shot(p, "two-tabs")}
            btn(p, "取消", ".addcard").click()
            return r
        e.do("別的分頁剛登記過同一檔", two, p)

        def buy_lost():
            e.go(p, "/holdings")
            e.px.rules[:] = [dict(m="POST", p=r"/entries$", drop=True, after=True, times=1)]
            expand(p, "0056")
            mode(p, "加買")
            typ(p, "買了幾股", "100", ".hl")
            typ(p, "成交價", "36", ".hl")
            btn(p, "加買", ".hl").click()
            time.sleep(2.2)
            return {"hl": p.locator(".hl p.small").all_inner_texts(), "db": holds(e), "shot": e.shot(p, "buy")}
        e.do("加買：存好了但斷線", buy_lost, p)

        def sell_lie():
            e.px.rules[:] = []
            e.go(p, "/holdings")
            expand(p, "0056")
            mode(p, "賣出")
            typ(p, "賣了幾股", "300", ".hl")
            typ(p, "成交價", "35.4", ".hl")
            e.px.rules[:] = [dict(m="GET", p=r"/entries", status=502, body=b"bad")]
            btn(p, "記下賣出", ".hl").click()
            time.sleep(1.8)
            r = {"msg": msg(p), "hl": p.locator(".hl .error").all_inner_texts(), "db": holds(e), "shot": e.shot(p, "sell-lie", True)}
            e.px.rules[:] = []
            btn(p, "再試一次", ".hl").click()
            time.sleep(0.8)
            r["再試之後"] = p.locator(".hl .erow").count()
            return r
        e.do("賣出記好了、明細讀不到", sell_lie, p)

        def sell_lost():
            e.px.rules[:] = [dict(m="POST", p=r"/sell$", status=502, body=b"bad", after=True, times=1)]
            typ(p, "賣了幾股", "200", ".hl")
            typ(p, "成交價", "35.4", ".hl")
            btn(p, "記下賣出", ".hl").click()
            time.sleep(2.5)
            return {"msg": msg(p), "hl": p.locator(".hl .error").all_inner_texts(), "db": holds(e), "trades": len(e.api("GET", "/trades"))}
        e.do("賣出：存好了但回 502", sell_lost, p)

        def all_down():
            e.px.rules[:] = [dict(p=r"/api/", drop=True)]
            typ(p, "賣了幾股", "10", ".hl")
            typ(p, "成交價", "35.4", ".hl")
            btn(p, "記下賣出", ".hl").click()
            time.sleep(2.5)
            r = {"hl": p.locator(".hl .error").all_inner_texts(), "shot": e.shot(p, "down")}
            e.px.rules[:] = []
            return r
        e.do("整個斷線", all_down, p)

    hid = new(e, stock_id="0050", shares=3000, cost=60)
    with e.page("phone") as p:
        def stop():
            e.go(p, "/holdings")
            expand(p, "0050")
            e.api("PUT", f"/holdings/{hid}/match", {"shares": 5000, "cost": 65})
            mode(p, "其他")
            typ(p, "停損價（只提醒）", "50", ".hl")
            btn(p, "存停損價", ".hl").click()
            time.sleep(1.2)
            return {"db": [h for h in holds(e) if h[0] == "0050"], "列": p.locator(".head1", has_text="0050").first.inner_text().replace("\n", " ")}
        e.do("舊畫面只存停損價", stop, p)


# ---------- 4. 停損提醒、訊息看得到、刪賣出紀錄 ----------
def g_ledger(e):
    ids = {}
    ids["0050"] = new(e, stock_id="0050", shares=3000, cost=60, stop=9000)
    ids["0056"] = new(e, stock_id="0056", shares=3000, cost=36.5, stop=30)
    ids["2317"] = new(e, stock_id="2317", shares=1000, cost=None, stop=9999)
    ids["2330"] = new(e, stock_id="2330", shares=57, cost=1434.2)
    new(e, stock_id="QQQ", shares=10, cost=400)
    e.do("今天頁 API", lambda: {"rules": [[r["stock_id"], r["lines"]] for r in e.api("GET", "/today")["holding_rules"]], "detail 有 light_text": "light_text" in e.api("GET", "/today")["detail"], "外層": e.api("GET", "/today")["light_text"]})
    for size in ("phone", SHORT, "desktop"):
        with e.page(size) as p:
            def top():
                e.go(p, "/holdings")
                return {"stops": p.locator(".stop").all_inner_texts(), "色": p.locator(".stop").first.evaluate("x => getComputedStyle(x).color"), "總計": p.locator(".total").inner_text().replace("\n", " "),
                        "tip": p.locator(".tip").first.inner_text(), "shot": e.shot(p, "list", True), "outside": p.evaluate("document.documentElement.scrollWidth > innerWidth")}
            e.do(f"{size} 清單", top, p)

            def div():
                expand(p, "0050")
                p.locator(".head1").first.evaluate("x => x.scrollIntoView({block:'start'})")
                mode(p, "其他")
                typ(p, "配息金額", "3,210", ".hl")
                p.locator(".hl .go button").first.scroll_into_view_if_needed()
                btn(p, "加一筆", ".hl").click()
                time.sleep(1)
                a = {"配息訊息": seen(p, ".hl .go p"), "shot": e.shot(p, "div")}
                typ(p, "停損價（只提醒）", "9100" if size == "phone" else "9200" if size == SHORT else "9300", ".hl")
                btn(p, "存停損價", ".hl").click()
                time.sleep(1.2)
                a["停損訊息"] = seen(p, ".hl .line .go p")
                a["shot2"] = e.shot(p, "stop")
                a["合計"] = p.locator(".hl .meta").inner_text()
                a["shot3"] = e.shot(p, "ledger", True)
                return a
            e.do(f"{size} 配息、停損的訊息看得到嗎", div, p)

            def link():
                p.locator(".hl .goto").click()
                time.sleep(1)
                u = p.evaluate("location.pathname")
                p.go_back()
                time.sleep(1)
                p.get_by_text("載入中").wait_for(state="detached")
                expand(p, "QQQ")
                return {"到": u, "回來展開的": p.locator(".item.open strong").first.inner_text(), "美股有連結": p.locator(".hl .goto").count()}
            e.do(f"{size} 持倉到個股頁", link, p)

    e.api("PUT", "/settings", {"capital": 500000, "fee_discount": 0.6, "holdings_done": True})
    with e.page("phone") as p:
        def undo():
            e.go(p, "/holdings")
            expand(p, "0056")
            mode(p, "賣出")
            typ(p, "賣了幾股", "1000", ".hl")
            typ(p, "成交價", "35.4", ".hl")
            dlg = None
            btn(p, "記下賣出", ".hl").click()
            time.sleep(0.6)
            if p.locator(".n-dialog").count():
                dlg = p.locator(".n-dialog__content").inner_text()
                p.locator(".n-dialog").get_by_role("button", name="沒打錯，記下來").click()
            time.sleep(1.2)
            a = {"dlg": dlg, "賣出訊息": seen(p, ".msg"), "shot": e.shot(p, "sold")}
            mode(p, "加買")
            typ(p, "買了幾股", "100", ".hl")
            typ(p, "成交價", "35", ".hl")
            btn(p, "加買", ".hl").click()
            time.sleep(1.2)
            a["加買後"] = {"上面": msg(p), "下面": p.locator(".hl p.small").all_inner_texts()}
            p.locator(".hl .eb").last.click()
            typ(p, "成交價", "abc", ".hl .erow.editing")
            p.locator(".hl .erow.editing").get_by_role("button", name="存", exact=True).click()
            time.sleep(0.3)
            a["改明細打錯"] = p.locator(".hl .erow.editing p").all_inner_texts()
            a["shot3"] = e.shot(p, "edit-bad")
            p.locator(".hl .erow.editing").get_by_role("button", name="取消").click()
            p.get_by_role("button", name="刪掉這筆紀錄").first.click()
            time.sleep(0.4)
            p.locator(".n-dialog").get_by_role("button", name="刪掉").click()
            time.sleep(1.2)
            a |= {"刪後": seen(p, ".msg"), "db": [h for h in holds(e) if h[0] == "0056"], "明細跟著變": p.locator(".hl .erow .n").all_inner_texts(), "shot2": e.shot(p, "undone", True)}
            return a
        e.do("賣出 → 加買 → 刪賣出紀錄", undo, p)

        def last():
            e.go(p, "/holdings")
            expand(p, "2330")
            mode(p, "賣出")
            btn(p, "全部", ".hl").click()
            btn(p, "收盤價", ".hl").click()
            btn(p, "記下賣出", ".hl").click()
            time.sleep(1.2)
            return {"msg": seen(p, ".msg"), "捲到": p.evaluate("scrollY"), "shot": e.shot(p, "sold-last")}
        e.do("展開下面那檔全部賣掉，訊息看得到嗎", last, p)


# ---------- 5. 第一下就要存到；草稿 ----------
def g_first(e):
    for size in ("phone", SHORT, "desktop"):
        with e.page(size) as p:
            def tap(name):
                """照人的手：先看按鈕在哪，按下去、停一下、放開；放開時按鈕跑掉就按不到"""
                e.go(p, "/holdings")
                add_open(p)
                picker(p, "00878")
                p.locator(".n-base-select-option").first.click()
                time.sleep(0.3)
                typ(p, "股數", "100", ".addcard")
                b = btn(p, name, ".addcard")
                b.scroll_into_view_if_needed()
                p.evaluate("(s) => { const b = [...document.querySelectorAll('.addcard button')].find(x => x.innerText.trim() === s); window.scrollBy(0, Math.max(0, b.getBoundingClientRect().bottom - innerHeight + 90)); }", name)
                time.sleep(0.2)
                r = b.bounding_box()
                p.mouse.move(r["x"] + r["width"] / 2, r["y"] + 6)
                p.mouse.down()
                time.sleep(0.12)
                y2 = b.bounding_box()["y"] if b.count() else None
                p.mouse.up()
                time.sleep(1.2)
                out = {"按鈕移動": None if y2 is None else round(y2 - r["y"]), "db": holds(e), "msg": msg(p)}
                for h in e.api("GET", "/holdings"):
                    e.api("DELETE", f"/holdings/{h['id']}")
                if p.locator(".addcard").count():
                    btn(p, "取消", ".addcard").click()
                return out
            for n in ("加入", "存好再登一檔"):
                e.do(f"{size} 填完股數直接按「{n}」", lambda n=n: tap(n), p)

            def same():
                new(e, stock_id="00878", shares=100, cost=20)
                e.go(p, "/holdings")
                add_open(p)
                picker(p, "00878")
                p.locator(".n-base-select-option").first.click()
                typ(p, "股數", "300", ".addcard")
                b = p.locator(".addcard").get_by_role("button", name=re.compile("^改成"))
                b.scroll_into_view_if_needed()
                p.evaluate("window.scrollBy(0, 120)")
                time.sleep(0.2)
                r = b.bounding_box()
                p.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
                p.mouse.down()
                time.sleep(0.12)
                p.mouse.up()
                time.sleep(1.2)
                r = {"db": holds(e), "msg": msg(p)}
                for h in e.api("GET", "/holdings"):
                    e.api("DELETE", f"/holdings/{h['id']}")
                return r
            e.do(f"{size} 已登記的，直接按「改成」", same, p)

    a, b = new(e, stock_id="0050", shares=1000, cost=60), new(e, stock_id="0056")
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def draft():
                e.go(p, "/holdings")
                add_open(p)
                picker(p, "00919")
                typ(p, "股數", "2,000", ".addcard")
                p.get_by_role("link", name="部位分析").click()
                time.sleep(0.8)
                p.locator(".metabs a, main a, nav a").filter(has_text="持倉").first.click()
                time.sleep(0.8)
                r = {"加入表單": p.locator(".addcard").count() and [p.locator(".addcard .picker input").input_value(), f(p, "股數", ".addcard").input_value()], "shot": e.shot(p, "draft")}
                p.go_back()
                time.sleep(0.5)
                p.go_forward()
                time.sleep(0.8)
                r["上一頁再回來"] = p.locator(".addcard").count() and f(p, "股數", ".addcard").input_value()
                btn(p, "取消", ".addcard").click()
                add_open(p)
                r["取消後重開"] = f(p, "股數", ".addcard").input_value()
                btn(p, "取消", ".addcard").click()
                expand(p, "0050")
                mode(p, "加買")
                typ(p, "買了幾股", "777", ".hl")
                p.locator(".head1", has_text="0056").click()
                time.sleep(0.5)
                r["0056 是"] = p.locator(".hl input").first.get_attribute("aria-label")
                p.locator(".head1", has_text="0050").click()
                time.sleep(0.6)
                r["0050 回來"] = [p.locator(".hl input").first.get_attribute("aria-label"), p.locator(".hl input").first.input_value()]
                typ(p, "成交價", "61", ".hl")
                btn(p, "加買", ".hl").click()
                time.sleep(1)
                p.locator(".head1", has_text="0050").click()
                p.locator(".head1", has_text="0050").click()
                time.sleep(0.6)
                r["存好後重開"] = [p.locator(".hl input").first.get_attribute("aria-label"), p.locator(".hl input").first.input_value()]
                return r
            e.do(f"{size} 填一半離開再回來", draft, p)


# ---------- 6. 慢、讀不到 ----------
def g_slow(e):
    new(e, stock_id="0050", shares=1000, cost=60)
    hid = new(e, stock_id="0056")
    e.api("POST", f"/holdings/{hid}/sell", {"shares": 100, "price": 35.4, "sold_on": "2026-12-15"})
    with e.page("phone") as p:
        def slow():
            e.px.rules[:] = [dict(p=r"/api/trades", delay=6)]
            e.go(p, "/holdings", idle=False, wait=1.5)
            r = {"1.5 秒": p.locator(".head1").count(), "有賣出紀錄": p.locator(".trade").count(), "shot": e.shot(p, "trades")}
            time.sleep(6.5)
            r["8 秒有賣出紀錄"] = p.locator(".trade").count()
            return r
        e.do("賣出紀錄很慢", slow, p)

        def cached():
            e.px.rules[:] = [dict(p=r"/api/", delay=9)]
            e.go(p, "/holdings", idle=False, wait=4)
            r = {"4 秒": p.locator(".head1").count(), "text": main_text(p), "shot": e.shot(p, "cached")}
            add_open(p)
            typ(p, "股數", "2000", ".addcard")
            typ(p, "均價", "20", ".addcard")
            p.locator(".addcard .cal").click()
            time.sleep(0.3)
            r["shot2"] = e.shot(p, "cached-form")
            e.px.rules[:] = []
            p.locator(".waking").wait_for(state="detached", timeout=30000)
            time.sleep(1.5)
            r["醒來後表單"] = p.locator(".addcard").count() and [f(p, x, ".addcard").input_value() for x in ("股數", "均價")]
            r["那一行"] = p.locator(".waking").all_inner_texts()
            r["shot3"] = e.shot(p, "cached-after")
            btn(p, "取消", ".addcard").click()
            return r
        e.do("後端剛醒：先顯示上次的數字", cached, p)
    with e.page("phone") as p:
        def fail():
            e.px.rules[:] = [dict(p=r"/api/holdings", status=502, body=b"x")]
            e.go(p, "/holdings")
            r = {"text": main_text(p), "shot": e.shot(p, "fail")}
            e.px.rules[:] = [dict(p=r"/api/trades", status=502, body=b"x")]
            btn(p, "再試一次").click()
            time.sleep(1)
            r["再試"] = p.locator(".head1").count()
            r["賣出紀錄"] = p.locator(".tip.error").all_inner_texts()
            r["shot2"] = e.shot(p, "trades-fail", True)
            e.px.rules[:] = [dict(p=r"/entries", status=502, body=b"x")]
            btn(p, "再試一次").click()
            time.sleep(0.8)
            r["賣出紀錄回來"] = p.locator(".trade").count()
            expand(p, "0050")
            time.sleep(5)
            r["明細"] = p.locator(".hl .error").all_inner_texts()
            r["還在轉"] = p.get_by_text("伺服器剛睡醒").count() + p.get_by_text("載入中").count()
            r["shot3"] = e.shot(p, "entries-fail")
            e.px.rules[:] = []
            btn(p, "再試一次", ".hl").click()
            time.sleep(0.8)
            r["明細好了"] = [p.locator(".hl .error").count(), btn(p, "存", ".hl").is_enabled()]
            return r
        e.do("讀不到、再試一次", fail, p)


# ---------- 7. 全部缺價 ----------
def g_noprice(e):
    e.api("POST", "/holdings", {"stock_id": "00999A", "shares": 1000, "cost": 10})
    e.api("POST", "/holdings", {"stock_id": "006208", "shares": 100, "cost": 100})
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            e.do(f"{size} 全部缺價", lambda: (e.go(p, "/holdings"), {"text": main_text(p, 500), "shot": e.shot(p, "list", True)})[1], p)


# ---------- 8. 已登記的資料改版前後讀到的完全一樣 ----------
def g_preserve(e):
    old = "/tmp/oldsite"
    subprocess.run(["git", "-C", str(REPO), "worktree", "add", "-f", "--detach", old, "46b6c7f"], check=True, capture_output=True)
    new_ = str(REPO.parent / "site")
    tool = str(REPO / "scripts/uitest/holdings_preserve.py")

    def run(src, *a):
        r = subprocess.run([sys.executable, tool, *a], cwd=src, env={**os.environ, "PYTHONPATH": src + "/src"}, capture_output=True, text=True)
        return (r.stdout + r.stderr[-600:]).strip()

    def go():
        out = [run(old, "seed", "/tmp/pv.sqlite", "/tmp/pv-old.json"), run(new_, "read", "/tmp/pv.sqlite", "/tmp/pv-new.json"),
               run(old, "replay", "/tmp/r1.sqlite", "/tmp/r-old.json"), run(new_, "replay", "/tmp/r2.sqlite", "/tmp/r-new.json")]
        J = lambda n: json.loads(Path(f"/tmp/{n}.json").read_text())  # noqa: E731
        a, b, c, d = J("pv-old"), J("pv-new"), J("r-old"), J("r-new")
        for s in d["steps"]:
            isinstance(s[4], dict) and s[4].pop("restored", None)  # 新加的欄位
        return {"版本": out, "同一個資料庫，舊版存、新版讀：一樣": a == b, "持股": len(a["snapshot"]["holdings"]), "明細": sum(len(x["entries"]) for x in a["snapshot"]["entries"].values()),
                "同一串操作兩版各做一次，每一步都一樣": c == d, "步數": len(c["steps"])}
    e.do("舊版存、新版讀", go)


run_all([(g_input, "input", NOW), (g_name, "name", NOW), (g_lost, "lost", NOW), (g_ledger, "ledger", NOW), (g_first, "first", NOW),
         (g_slow, "slow", NOW), (g_noprice, "noprice", NOW), (g_preserve, "preserve", None)])
