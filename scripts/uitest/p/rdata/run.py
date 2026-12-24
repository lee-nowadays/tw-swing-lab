"""rdata：持倉資料安全。Postgres（runner 內建的，暫存）、真瀏覽器整輪、新舊版混搭、存到了沒的誤判、輸入、停損。只用虛構持股。"""
import json, os, re, subprocess, sys, threading, time, urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "edge"))
import kit  # noqa: E402
from kit import REPO, SITE, PORT, Env, Proxy, main_text, run_all  # noqa: E402

NOW = "2026-12-16 21:30:00"
OLD = Path("/tmp/oldsite")
PG = "postgresql://postgres:x@127.0.0.1:5432/"


def sh(cmd, **kw):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, **kw)
    return (r.stdout + r.stderr)[-900:].strip()


def setup():
    a = [sh("sudo systemctl start postgresql.service; sleep 2; sudo -u postgres psql -c \"ALTER USER postgres PASSWORD 'x'\"; sudo -u postgres psql -tc 'select version()'")]
    a.append(sh(f"git -C {REPO} worktree add -f --detach {OLD} 46b6c7f"))
    a.append(sh(f"cd {OLD}/frontend && (npm ci --silent || npm install --silent) && npx vite build --logLevel warn"))
    return a


def newdb(name):
    sh(f"sudo -u postgres createdb {name}")
    return PG + name


def tool(src, *a):
    r = subprocess.run([sys.executable, str(HERE / "tool.py"), *a], cwd=src, env={**os.environ, "PYTHONPATH": f"{src}/src"}, capture_output=True, text=True)
    return (r.stdout + r.stderr[-900:]).strip()


class Mix(Env):
    """自己指定前端、後端、資料庫"""
    def __init__(self, w, name, front, back, url, now=NOW):
        self.w, self.name, self.now = w, name, now
        port = next(PORT)
        env = {**os.environ, "TZ": "Asia/Taipei", "FAKETIME_DONT_FAKE_MONOTONIC": "1", "PYTHONPATH": f"{back}/src"}
        self.proc = subprocess.Popen(["faketime", "-f", f"@{now}", sys.executable, str(HERE / "srv.py"), f"{front}/frontend/dist", str(port), url],
                                     cwd=str(back), env=env, stdout=open(w.out / f"server-{name}.log", "w"), stderr=subprocess.STDOUT)
        self.direct = f"http://127.0.0.1:{port}"
        for _ in range(80):
            try:
                urllib.request.urlopen(self.direct + "/api/health", timeout=2); break
            except OSError:
                time.sleep(0.5)
        self.px = Proxy(self.direct)
        self.base = self.px.base


def f(p, label, scope):
    return p.locator(scope).get_by_label(label, exact=True).first


def typ(p, label, text, scope=".hl"):
    f(p, label, scope).click()
    p.keyboard.press("Control+a")
    p.keyboard.type(str(text), delay=12)


def btn(p, name, scope="main"):
    return p.locator(scope).get_by_role("button", name=name, exact=True).first


def holds(e, sid=None):
    return [(h["shares"], None if h["cost"] is None else round(h["cost"], 4), h.get("stop")) for h in e.api("GET", "/holdings") if sid in (None, h["stock_id"])]


def msg(p):
    return p.locator(".msg").first.inner_text() if p.locator(".msg").count() else ""


def small(p):
    return p.locator(".hl p.small, .hl p.error").all_inner_texts()


def expand(p, sid):
    b = p.locator(".head1", has_text=sid).first
    if b.get_attribute("aria-expanded") != "true":
        b.click()
    p.wait_for_selector(".hl")
    time.sleep(0.5)


def mode(p, name):
    p.locator(".hl .n-tabs-tab", has_text=name).first.click()
    time.sleep(0.2)


def yes(p, name=None):
    time.sleep(0.4)
    if p.locator(".n-dialog").count():
        t = p.locator(".n-dialog__content").inner_text()
        b = p.locator(".n-dialog").get_by_role("button")
        (b.filter(has_text=name) if name else b.last).first.click()
        time.sleep(0.4)
        return t


def picker(p, text, click=True):
    x = p.locator(".addcard .picker input")
    x.click(); x.fill(text); time.sleep(0.7)
    if click:
        p.locator(".n-base-select-option").first.click()
        time.sleep(0.3)


# ---------- 整輪 ----------
class Book:
    """自己另外算一份（不用網站的程式）：股數、總成本"""
    def __init__(self): self.n = self.tot = 0
    def buy(self, n, px): self.n += n; self.tot += n * px
    def sell(self, n): self.tot -= self.tot / self.n * n; self.n -= n
    def cost(self, c): self.tot = self.n * c
    def match(self, n, c): self.n, self.tot = n, n * c
    def free(self, n): self.n += n
    def row(self): return (self.n, round(self.tot / self.n, 4)) if self.n else None


def flow(e, size, undo_same=True):
    out = []
    bk = Book()
    sid = "2317"
    with e.page(size) as p:
        def check(step, want, stop=None):
            time.sleep(0.9)
            db = [r[:2] for r in holds(e, sid)]
            want = [want] if want else []
            good = len(db) == len(want) and all(a[0] == b[0] and abs(a[1] - b[1]) < 0.0011 for a, b in zip(db, want))
            row = p.locator(".head1", has_text=sid)
            scr = row.first.inner_text().replace("\n", " ") if row.count() else "（沒有這列）"
            on = not want or f"{want[0][0]:,}" in scr
            out.append([step, "對" if good else "不對！", "畫面對" if on else "畫面不對！", {"api": db, "應該": want, "畫面": scr if not on else "", "字": (msg(p), small(p))}])
        e.go(p, "/holdings")
        btn(p, "加入一檔").click() if btn(p, "加入一檔").count() else p.get_by_role("button", name="加入一檔").first.click()
        picker(p, sid)
        typ(p, "股數", 3000, ".addcard"); typ(p, "均價", "200", ".addcard"); typ(p, "買進日期", "20251201", ".addcard")
        btn(p, "加入", ".addcard").click(); bk.buy(3000, 200); check("加入 3000@200", bk.row())
        expand(p, sid); mode(p, "加買"); typ(p, "買了幾股", 1000); typ(p, "成交價", "210.5"); btn(p, "加買", ".hl").click()
        bk.buy(1000, 210.5); check("加買 1000@210.5", bk.row())
        mode(p, "賣出"); typ(p, "賣了幾股", 500); btn(p, "收盤價", ".hl").click(); btn(p, "記下賣出", ".hl").click(); yes(p, "沒打錯")
        bk.sell(500); check("賣 500", bk.row())
        mode(p, "改股數均價"); typ(p, "均價", "199.55"); btn(p, "存", ".hl").click(); bk.cost(199.55); check("只改均價 199.55", bk.row())
        typ(p, "股數", "3600"); typ(p, "均價", "198"); btn(p, "存", ".hl").click(); bk.match(3600, 198); check("對帳 3600@198", bk.row())
        mode(p, "其他"); typ(p, "配息金額", "1234"); btn(p, "加一筆", ".hl").click(); check("配息 1234", bk.row())
        for lab, kind, n in (("分割", "多出來的股數", 3600), ("配股", "配到幾股", 10)):
            p.locator(".hl .kindsel").click(); p.locator(".n-base-select-option", has_text=lab).first.click(); time.sleep(0.2)
            typ(p, kind, n); btn(p, "加一筆", ".hl").click(); bk.free(n); check(f"{lab} +{n}", bk.row())
        typ(p, "停損價（只提醒）", "300"); btn(p, "存停損價", ".hl").click(); check("停損 300", bk.row())
        out.append(["停損存了", holds(e, sid)[0][2] == 300])
        e.shot(p, "flow-mid", True)
        mode(p, "賣出"); typ(p, "賣了幾股", 1000); btn(p, "收盤價", ".hl").click(); btn(p, "記下賣出", ".hl").click(); yes(p, "沒打錯")
        c0 = bk.row()[1]; bk.sell(1000); check("再賣 1000", bk.row())
        p.get_by_role("button", name="刪掉這筆紀錄").first.click(); yes(p, "刪掉"); bk.buy(1000, c0); check("刪剛剛那筆賣出", bk.row())
        # 第一筆賣出（在對帳之前）：刪掉，股數以對帳為準
        p.get_by_role("button", name="刪掉這筆紀錄").last.click(); yes(p, "刪掉"); check("刪對帳之前那筆賣出（股數不變）", bk.row())
        mode(p, "賣出"); btn(p, "全部", ".hl").click(); btn(p, "收盤價", ".hl").click(); btn(p, "記下賣出", ".hl").click(); yes(p, "沒打錯")
        keep = bk.row(); check("賣光", None)
        p.get_by_role("button", name="刪掉這筆紀錄").first.click(); yes(p, "刪掉"); check("刪賣光那筆", keep)
        out.append(["放回後停損還在", holds(e, sid)[0][2]])
        expand(p, sid)
        out.append(["放回後明細幾筆", p.locator(".hl .erow").count()])
        e.shot(p, "flow-end", True)
        # 沒明細時賣、再加買、再刪
        h = e.api("POST", "/holdings", {"stock_id": "2412", "shares": 3000, "cost": 120, "bought_on": "2025-12-01"})["id"]
        e.go(p, "/holdings"); expand(p, "2412"); sid = "2412"
        bk.n = bk.tot = 0; bk.buy(3000, 120)
        mode(p, "賣出"); typ(p, "賣了幾股", 1000); btn(p, "收盤價", ".hl").click(); btn(p, "記下賣出", ".hl").click(); yes(p, "沒打錯"); bk.sell(1000); check("2412 賣 1000", bk.row())
        mode(p, "加買"); typ(p, "買了幾股", 100); typ(p, "成交價", "118"); btn(p, "加買", ".hl").click(); bk.buy(100, 118); check("2412 加買 100", bk.row())
        p.get_by_role("button", name="刪掉這筆紀錄").first.click(); yes(p, "刪掉"); bk.buy(1000, 120)
        check("2412 刪賣出", bk.row())
        for h in e.api("GET", "/holdings"): e.api("DELETE", f"/holdings/{h['id']}")
        for t in e.api("GET", "/trades"): e.api("DELETE", f"/trades/{t['id']}")
        for h in e.api("GET", "/holdings"): e.api("DELETE", f"/holdings/{h['id']}")
        pages = {}
        for r in ("/", "/today", "/exposure", "/stock/2317", "/paper", "/details", "/screen"):
            n = len(p.errs); e.go(p, r, 0.5)
            pages[r] = [len(main_text(p, 9999)), p.errs[n:][:3]]
        out.append(["其他頁", pages])
    return {"有不對": [x for x in out if "不對" in json.dumps(x, ensure_ascii=False)], "全部": out}


def g_mix(name, front, back, url_of, sizes):
    def go(e0):
        e0.stop()
        e = Mix(e0.w, name, front, back, url_of())
        try:
            for s in sizes:
                with_p = lambda s=s: flow(e, s)  # noqa: E731
                e.do(f"{s} 整輪", with_p)
            e.rec("後端錯誤", log=(e.w.out / f"server-{name}.log").read_text()[-1500:])
        finally:
            e.stop()
    return go


def pg_site():
    u = newdb("site_new"); print(tool(SITE, "copy", u, "-")); return u


def sq(name):
    def mk():
        sh(f"cp /tmp/web-seed.sqlite /tmp/{name}.sqlite"); return f"sqlite:////tmp/{name}.sqlite"
    return mk


# ---------- Postgres：舊資料、同一串操作、刪紀錄 ----------
def g_pg(e):
    J = lambda n: json.loads(Path(f"/tmp/{n}.json").read_text())  # noqa: E731

    def keep():
        u = newdb("keep")
        o = [tool(OLD, "seed", u, "/tmp/k-old.json"), tool(SITE, "read", u, "/tmp/k-new.json"), tool(OLD, "read", u, "/tmp/k-old2.json")]
        a, b, c = J("k-old"), J("k-new"), J("k-old2")
        return {"版本": o, "舊版存→新版讀（資料、欄位型別、API）一樣": a == b, "再用舊版讀也一樣": a == c, "型別": a["snapshot"]["schema"]["trades"][:4], "不同": [k for k in a["snapshot"] if a["snapshot"][k] != b["snapshot"][k]]}
    e.do("Postgres：已登記的資料", keep)

    def rep():
        o = [tool(OLD, "replay", newdb("r_old"), "/tmp/r-old.json"), tool(SITE, "replay", newdb("r_new"), "/tmp/r-new.json"), tool(SITE, "replay", "sqlite:////tmp/r3.sqlite", "/tmp/r-sq.json")]
        a, b, s = J("r-old"), J("r-new"), J("r-sq")
        return {"版本": o, "Postgres 新舊每一步一樣": a == b, "步數": len(a["steps"]), "Postgres 和 SQLite 每一步一樣": b["steps"] == s["steps"], "第一個不同": next(([x, y] for x, y in zip(b["steps"], s["steps"]) if x != y), None)}
    e.do("Postgres：同一串操作", rep)

    def cases():
        o = [tool(SITE, "cases", newdb("c_new"), "/tmp/c-new.json"), tool(OLD, "cases", newdb("c_old"), "/tmp/c-old.json"), tool(SITE, "cases", "sqlite:////tmp/c3.sqlite", "/tmp/c-sq.json")]
        n, old, s = J("c-new")["cases"], J("c-old")["cases"], J("c-sq")["cases"]
        for k in n:
            e.rec(f"情境 {k}", 新=n[k], 舊=old.get(k) if old.get(k) != n[k] else "同", sqlite=s.get(k) if s.get(k) != n[k] else "同")
        return o
    e.do("Postgres：刪賣出紀錄的各種情境", cases)


# ---------- 存到了沒 ----------
def g_judge(e):
    new = lambda **b: e.api("POST", "/holdings", {"cost": 36.5, "shares": 3000, "bought_on": "2025-12-01", **b})["id"]  # noqa: E731
    R = e.px.rules

    def clean():
        R[:] = []
        for _ in range(2):
            for h in e.api("GET", "/holdings"): e.api("DELETE", f"/holdings/{h['id']}")
            for t in e.api("GET", "/trades"): e.api("DELETE", f"/trades/{t['id']}")

    def sell(p, n, px):
        mode(p, "賣出"); typ(p, "賣了幾股", n); typ(p, "成交價", px); btn(p, "記下賣出", ".hl").click(); time.sleep(2.2)

    with e.page("phone") as p:
        def start(**b):
            clean(); i = new(stock_id="0056", **b); e.go(p, "/holdings"); expand(p, "0056"); return i

        def dateonly():
            i = start()
            typ(p, "買進日期", "20250601")
            R[:] = [dict(m="PUT", p=r"/match$", status=502, body=b"x", times=1)]
            btn(p, "存", ".hl").click(); time.sleep(2)
            r = {"畫面說": (msg(p), small(p)), "資料庫買進日": e.api("GET", "/holdings")[0]["bought_on"], "shot": e.shot(p, "dateonly")}
            return r
        e.do("只改買進日期、真的沒存到（502）", dateonly, p)

        def stale422():
            i = start(); e.api("POST", f"/holdings/{i}/sell", {"shares": 2500, "price": 35, "sold_on": "2026-12-15"})
            sell(p, 1000, "35.4")
            return {"後端說": [x for x in e.px.log if x["p"].endswith("/sell")][-1].get("real"), "畫面說": (msg(p), small(p)), "db": holds(e), "shot": e.shot(p, "stale422")}
        e.do("別台賣掉 2500，這台舊畫面賣 1000（後端說最多 500）", stale422, p)

        def gone404():
            i = start(); e.api("POST", f"/holdings/{i}/sell", {"shares": 3000, "price": 35, "sold_on": "2026-12-15"})
            sell(p, 1000, "35.4")
            return {"畫面說": (msg(p), small(p)), "db": holds(e)}
        e.do("別台已賣光，這台舊畫面賣 1000", gone404, p)

        def othersame():
            i = start(); e.api("POST", f"/holdings/{i}/sell", {"shares": 1000, "price": 35.4, "sold_on": "2026-12-16"})
            R[:] = [dict(m="POST", p=r"/sell$", status=502, body=b"x", times=1)]
            sell(p, 1000, "35.4")
            return {"畫面說": (msg(p), small(p)), "db": holds(e), "賣出紀錄": len(e.api("GET", "/trades"))}
        e.do("別台剛記過一模一樣的賣出，這台又送但沒存到", othersame, p)

        def twice():
            start(); sell(p, 1000, "35.4"); a = (msg(p), holds(e))
            R[:] = [dict(m="POST", p=r"/sell$", status=502, body=b"x", times=1)]
            sell(p, 1000, "35.4"); b = (msg(p), small(p), holds(e))
            R[:] = [dict(m="POST", p=r"/sell$", status=502, body=b"x", times=1, after=True)]
            sell(p, 1000, "35.4")
            return {"第一次": a, "第二次真的沒存到": b, "第三次存到但回 502": (msg(p), small(p), holds(e)), "紀錄": len(e.api("GET", "/trades"))}
        e.do("同一天同股數同價賣兩次", twice, p)

        def buytwice():
            start(); o = []
            for rule in (None, dict(status=502, body=b"x"), dict(status=502, body=b"x", after=True), dict(drop=True, after=True), dict(drop=True)):
                R[:] = [dict(m="POST", p=r"/entries$", times=1, **rule)] if rule else []
                mode(p, "加買"); typ(p, "買了幾股", 100); typ(p, "成交價", "35.1"); btn(p, "加買", ".hl").click(); time.sleep(2.2)
                o.append([str(rule), small(p), holds(e)])
            return o
        e.do("加買一樣的好幾筆，有的存到有的沒有", buytwice, p)

        def late():
            start(); 
            R[:] = [dict(m="POST", p=r"/sell$", status=502, body=b"x", times=1)]
            i = e.api("GET", "/holdings")[0]["id"]
            threading.Timer(0, lambda: None)
            mode(p, "賣出"); typ(p, "賣了幾股", 1000); typ(p, "成交價", "35.4"); btn(p, "記下賣出", ".hl").click()
            time.sleep(1.6); e.api("POST", f"/holdings/{i}/sell", {"shares": 1000, "price": 35.4, "sold_on": "2026-12-16"})  # 後端晚了 1 秒多才寫完
            time.sleep(1); a = (msg(p), small(p), holds(e))
            btn(p, "記下賣出", ".hl").click(); time.sleep(2)
            return {"先說": a, "照著再按一次": (msg(p), holds(e))}
        e.do("回 502 之後後端才寫完（晚 1 秒多）", late, p)

        def undo502():
            i = start(); sell(p, 1000, "35.4")
            R[:] = [dict(m="DELETE", p=r"/trades/", status=502, body=b"x", times=1, after=True)]
            p.get_by_role("button", name="刪掉這筆紀錄").first.click(); yes(p, "刪掉"); time.sleep(1.5)
            return {"畫面說": msg(p), "db": holds(e), "紀錄": len(e.api("GET", "/trades"))}
        e.do("刪賣出紀錄存到但回 502", undo502, p)

        def stalematch():
            i = start(); e.api("POST", f"/holdings/{i}/entries", {"kind": "buy", "date": "2026-12-16", "shares": 1000, "price": 35})
            typ(p, "均價", "36.1"); btn(p, "存", ".hl").click(); time.sleep(1.5)
            return {"別台加買後應該 4000，這台只改均價之後": holds(e), "畫面說": small(p)}
        e.do("別台加買過，這台舊畫面只改均價", stalematch, p)

        def samebuy():
            i = start(); R[:] = [dict(m="POST", p=r"/entries$", status=502, body=b"x", times=1, after=True)]
            p.get_by_role("button", name="加入一檔").first.click(); picker(p, "0056", False)
            typ(p, "股數", 100, ".addcard"); typ(p, "均價", 35, ".addcard"); p.locator(".addcard").get_by_role("button", name=re.compile("^加買")).click(); time.sleep(2.2)
            return {"畫面說": msg(p), "db": holds(e)}
        e.do("從加入表單加買，存到但回 502", samebuy, p)
        clean()


# ---------- 數字、代號 ----------
def g_input(e):
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def nums():
                e.go(p, "/holdings"); p.get_by_role("button", name="加入一檔").first.click(); picker(p, "2330")
                o = {}
                lab = lambda k: p.locator(".addcard .f").nth(k).locator("span").first.inner_text()  # noqa: E731
                for k, name, vals in ((0, "股數", ["12,340", "１２３", "5萬", "1.5", "-5", "0", "1e5", "007", "+5", "1 000", "10張"]), (1, "均價", ["36.5", "３６．５", "36.", ".5", "1,234.50", "-1", "3。5", "36,5", "NT$36.88 元", "36.5.5"])):
                    for v in vals:
                        typ(p, name, v, ".addcard"); o[f"{name} 打 {v}"] = [f(p, name, ".addcard").input_value(), lab(k)]
                        x = f(p, name, ".addcard"); x.click(); p.keyboard.press("Control+a")
                        p.evaluate("t => document.execCommand('insertText', false, t)", v + "\n"); o[f"{name} 貼 {v}"] = [x.input_value(), lab(k)]
                return o
            e.do(f"{size} 數字怎麼打", nums, p)

            def cursor():
                o = []
                x = f(p, "股數", ".addcard")
                typ(p, "股數", "12340", ".addcard")
                x.evaluate("e => e.setSelectionRange(2, 2)"); p.keyboard.type("9,8"); o.append(["12340 中間打 9,8 應 1298340", x.input_value(), x.evaluate("e => e.selectionStart")])
                p.keyboard.press("Backspace"); o.append(["退一格 應 129340", x.input_value(), x.evaluate("e => e.selectionStart")])
                x.evaluate("e => e.setSelectionRange(1, 1)"); p.keyboard.press("Delete"); o.append(["往後刪 應 19340", x.input_value()])
                p.keyboard.press("Control+a"); p.keyboard.press("Backspace"); o.append(["刪到空", x.input_value(), p.locator(".addcard .f").first.locator("span").first.inner_text()])
                btn(p, "加入", ".addcard").click(); time.sleep(0.4); o.append(["空的按加入", msg(p), len(holds(e))])
                x.click(); cdp = p.context.new_cdp_session(p)
                p.keyboard.type("15"); x.evaluate("e => e.setSelectionRange(1, 1)")
                for t in ("２", "２３"): cdp.send("Input.imeSetComposition", {"text": t, "selectionStart": len(t), "selectionEnd": len(t)})
                cdp.send("Input.insertText", {"text": "２３"}); time.sleep(0.2); o.append(["15 中間用輸入法插 ２３ 應 1235", x.input_value(), x.evaluate("e => e.selectionStart"), p.locator(".addcard > .hint").all_inner_texts()])
                btn(p, "取消", ".addcard").click()
                return o
            e.do(f"{size} 游標在中間", cursor, p)

    def allnames():
        import sqlite3
        c = sqlite3.connect(e.db)
        rows = c.execute("select stock_id, name from stocks").fetchall()
        bad, t0 = [], time.time()
        by = {}
        for s, n in rows: by.setdefault(n, []).append(s)
        for s, n in rows:
            if not n: bad.append([s, "沒名字"]); continue
            r = e.api("GET", "/stocks?q=" + urllib.request.quote(n.upper()))
            if not any(x["stock_id"] == s for x in r) and not any(x["name"] == n for x in r): bad.append([s, n, len(r)])
        odd = [r for r in rows if not re.fullmatch(r"\d{4,6}[A-Z]?", r[0])]
        us = c.execute("select stock_id from us_symbols where stock_id like '%-%' or stock_id like '%.%' or stock_id like 'BRK%'").fetchall()
        return {"檔數": len(rows), "打全名找不到自己": bad[:40], "幾檔": len(bad), "同名不同檔": {k: v for k, v in by.items() if len(v) > 1 and k}, "代號不合 codeLike 的": odd[:20], "美股有點或槓的": us[:10], "us 檔數": c.execute("select count(*) from us_symbols").fetchone(), "秒": round(time.time() - t0)}
    e.do("資料庫裡每一檔打全名找得到嗎", allnames)

    with e.page("phone") as p:
        def code(t):
            e.go(p, "/holdings"); p.get_by_role("button", name="加入一檔").first.click(); picker(p, t, False)
            typ(p, "股數", 10, ".addcard"); btn(p, "加入", ".addcard").click(); time.sleep(0.7)
            q = yes(p, "沒打錯"); time.sleep(0.8)
            r = {"問": q, "msg": msg(p), "db": [(h["stock_id"], h["market"]) for h in e.api("GET", "/holdings")]}
            for h in e.api("GET", "/holdings"): e.api("DELETE", f"/holdings/{h['id']}")
            if p.locator(".addcard").count(): btn(p, "取消", ".addcard").click()
            return r
        for t in ("BRK.B", "BRK-B", "brk b", "2881A", "00631L", "00632R", "00981A", "2887Z1", "00679B", "006208", "2330 台積電", "台積電 2330", "2330.TW", "0050"):
            e.do(f"代號「{t}」", lambda t=t: code(t), p)


# ---------- 停損 ----------
def g_stop(e):
    import sqlite3
    c = sqlite3.connect(e.db)
    div = c.execute("select stock_id, date, before_price, after_price from corporate_actions where kind='dividend' and date > '2026-05-01' and before_price > 0 and stock_id in ('2317','2330','2412','2454','2881','2882','1301','3008','2603','2891') order by stock_id").fetchall()
    close = {s: c.execute("select close from prices where stock_id=? and close is not null order by date desc limit 1", (s,)).fetchone()[0] for s, *_ in div}
    e.rec("除息", div=div, close=close)
    ids = {}
    for s, d, b, a in div:
        if s in ids: continue
        st = round(close[s] * (1 + (1 - a / b) / 2), 2)  # 比現價高一點點（不到除息的幅度）
        ids[s] = (e.api("POST", "/holdings", {"stock_id": s, "shares": 1000, "cost": round(close[s] * 0.8, 1), "bought_on": "2026-04-30"})["id"], st)
        if len(ids) >= 3: break
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def go():
                e.go(p, "/holdings"); o = {}
                for s, (i, st) in ids.items():
                    expand(p, s); mode(p, "其他"); typ(p, "停損價（只提醒）", st); b = btn(p, "存停損價", ".hl")
                    if b.is_enabled(): b.click(); time.sleep(1)
                    o[s] = {"今天才設": st, "收盤": close[s], "持倉列": p.locator(".head1", has_text=s).locator(".stop").all_inner_texts()}
                e.shot(p, "holdings", True)
                e.go(p, "/today"); p.locator("details.more > summary").click(); time.sleep(0.5)
                items = p.locator("details.more .item").all_inner_texts()
                for s in ids: o[s]["今天頁"] = [x.replace("\n", " / ") for x in items if x.startswith(s)]
                p.get_by_text("你登記的持股").first.scroll_into_view_if_needed(); e.shot(p, "today")
                return {"大標": p.locator("h1, .headline").all_inner_texts()[:3], **o}
            e.do(f"{size} 停損：持倉和今天頁說的一樣嗎", go, p)


# ---------- 第二輪：連按、同名、部署後的舊分頁、賣光再放回 ----------
def dbl(e):
    new = lambda **b: e.api("POST", "/holdings", {"cost": 200, "shares": 3000, "bought_on": "2025-12-01", **b})["id"]  # noqa: E731
    for size in ("phone", "desktop"):
        with e.page(size) as p:
            def clean():
                for _ in range(2):
                    for h in e.api("GET", "/holdings"): e.api("DELETE", f"/holdings/{h['id']}")
                    for t in e.api("GET", "/trades"): e.api("DELETE", f"/trades/{t['id']}")

            def sell2(px):
                clean(); new(stock_id="2317"); e.go(p, "/holdings"); expand(p, "2317")
                mode(p, "賣出"); typ(p, "賣了幾股", 1000); typ(p, "成交價", px); btn(p, "記下賣出", ".hl").dblclick(); time.sleep(0.6)
                n, k = p.locator(".n-dialog").count(), 0
                e.shot(p, f"dbl-{px}")
                while p.locator(".n-dialog").count() and k < 3:
                    p.locator(".n-dialog").last.get_by_role("button", name="沒打錯，記下來").click(); time.sleep(1.2); k += 1
                time.sleep(0.8)
                return {"跳出幾個確認": n, "db": holds(e), "賣出紀錄": len(e.api("GET", "/trades")), "字": (msg(p), small(p))}
            e.do(f"{size} 連點兩下「記下賣出」，價格差一成以上", lambda: sell2("100"), p)
            e.do(f"{size} 連點兩下「記下賣出」，正常價格", lambda: sell2("212"), p)

            def others():
                clean(); new(stock_id="2317"); e.go(p, "/holdings"); expand(p, "2317")
                mode(p, "加買"); typ(p, "買了幾股", 100); typ(p, "成交價", "212"); btn(p, "加買", ".hl").dblclick(); time.sleep(1.5); a = holds(e)
                mode(p, "其他"); typ(p, "配息金額", "50"); btn(p, "加一筆", ".hl").dblclick(); time.sleep(1.5)
                i = e.api("GET", "/holdings")[0]["id"]
                return {"加買後": a, "明細": [x["kind"] for x in e.api("GET", f"/holdings/{i}/entries")["entries"]]}
            e.do(f"{size} 連點兩下加買、配息", others, p)

            def lose():
                clean(); i = new(stock_id="2317"); e.api("POST", f"/holdings/{i}/entries", {"kind": "buy", "date": "2026-12-10", "shares": 100, "price": 210})
                e.api("POST", f"/holdings/{i}/entries", {"kind": "cash_dividend", "date": "2026-12-11", "amount": 5000})
                a = [x["kind"] for x in e.api("GET", f"/holdings/{i}/entries")["entries"]]
                e.go(p, "/holdings"); expand(p, "2317"); mode(p, "賣出"); btn(p, "全部", ".hl").click(); btn(p, "收盤價", ".hl").click(); btn(p, "記下賣出", ".hl").click(); time.sleep(1.5)
                p.get_by_role("button", name="刪掉這筆紀錄").first.click(); q = yes(p, "刪掉"); time.sleep(1.2)
                h = e.api("GET", "/holdings")[0]
                r = {"原本明細": a, "問": q, "字": msg(p), "放回後": (h["shares"], h["cost"]), "放回後明細": [x["kind"] for x in e.api("GET", f"/holdings/{h['id']}/entries")["entries"]]}
                clean(); return r
            e.do(f"{size} 賣光再刪紀錄，明細還在嗎", lose, p)

            def chunk():
                e.go(p, "/holdings")
                e.px.rules[:] = [dict(p=r"/assets/ExposureView", status=200, ctype="text/html", body=b"<!doctype html><html></html>")]
                p.get_by_role("link", name="部位分析").click(); time.sleep(2)
                r = {"網址": p.evaluate("location.pathname"), "畫面": main_text(p, 80), "錯誤": p.errs[-2:]}
                e.px.rules[:] = []; return r
            e.do(f"{size} 部署後舊分頁點沒開過的頁（檔案已換掉）", chunk, p)


def names(e):
    with e.page("phone") as p:
        def one(t):
            e.go(p, "/holdings"); p.get_by_role("button", name="加入一檔").first.click(); picker(p, t, False)
            lst = p.locator(".n-base-select-option").all_inner_texts()
            typ(p, "股數", 10, ".addcard"); btn(p, "加入", ".addcard").click(); time.sleep(0.7); q = yes(p, "沒打錯"); time.sleep(0.8)
            r = {"清單": [x.replace("\n", " ") for x in lst], "問": q, "msg": msg(p), "列": p.locator(".head1").all_inner_texts()}
            e.shot(p, f"name-{t}")
            for h in e.api("GET", "/holdings"): e.api("DELETE", f"/holdings/{h['id']}")
            if p.locator(".addcard").count(): btn(p, "取消", ".addcard").click()
            return r
        for t in ("神達", "致伸", "研揚", "永信", "瑞昱", "強茂", "統一", "中信"):
            e.do(f"打「{t}」不點清單", lambda t=t: one(t), p)


def olddbl(e0):
    e0.stop(); e = Mix(e0.w, "olddbl", OLD, OLD, sq("m9")())
    try: dbl(e)
    finally: e.stop()


print(json.dumps(setup(), ensure_ascii=False)[:1500], flush=True)
run_all([(dbl, "dbl", NOW), (olddbl, "olddbl0", None), (names, "names", NOW)])
