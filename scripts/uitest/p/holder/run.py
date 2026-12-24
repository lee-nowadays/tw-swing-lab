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



hl = None
with w.page("phone") as p:
    hl = p.locator(".hl")

    def stops():
        reset(p, [("0056", 3000, 36.5, "2025-12-16"), ("2317", 1000, 200, "2026-06-01"), ("0050", 1000, 100, "2025-12-16")])
        for h in w.api(p, "GET", "/holdings"):
            w.api(p, "PUT", f"/holdings/{h['id']}", {**{k: h[k] for k in ("stock_id", "shares", "cost", "bought_on")}, "stop": round(h["close"] * 1.05, 2), "note": ""})
        out = {"rules": w.api(p, "GET", "/today").get("holding_rules"), "hold": [(h["stock_id"], h["close"], h["stop"]) for h in w.api(p, "GET", "/holdings")]}
        code = ("import traceback\nfrom twswing.web import db,api\nfrom sqlalchemy import select\ne=db.get_engine()\nh=db.read_df(e,select(db.holdings))\n"
                "try:\n  print(api.tw_holding_rules(e,h))\nexcept Exception:\n  traceback.print_exc()\nh['stop']=None\n"
                "for s in list(h.stock_id):\n  try: print(s, api.tw_holding_rules(e,h[h.stock_id==s]))\n  except Exception as x: print(s,'ERR',repr(x))")
        r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "DATABASE_URL": f"sqlite:///{DBF}"}, cwd=str(Path.cwd().parent / "site"), capture_output=True, text=True)
        out["direct"] = (r.stdout + r.stderr)[-3000:]
        w.go(p, "/today")
        out["上半部"] = p.locator(".verdict").inner_text()
        tap(p, p.locator("details.more > summary")); time.sleep(.4)
        w.shot(p, "J1-stops-more", False)
        out["更多"] = w.text(p, "details.more")[:900]
        w.go(p, "/holdings"); w.shot(p, "J2-stops-holdings", False)
        return out
    w.attempt(p, "停損都碰到（ETF、個股、0050）", stops)

    def names():
        out = {}
        reset(p, [])
        for t, n in (("元大高股息", "1000"), ("0056", "1000"), ("0O56", "1000"), ("00878", "1,000"), ("00878", "17,280")):
            w.go(p, "/holdings")
            tap(p, p.get_by_role("button", name="加入一檔"))
            c = p.locator(".addcard")
            typ(p, c.locator(".picker input"), t)
            time.sleep(0.8)
            tap(p, c.get_by_label("股數")); time.sleep(0.3)
            p.keyboard.type(n); time.sleep(0.2)
            typ(p, c.get_by_label("均價"), "36.5")
            v = c.get_by_label("股數").input_value()
            hint = c.locator(".hint").all_inner_texts()
            tap(p, c.get_by_role("button", name="加入", exact=True))
            time.sleep(1)
            w.shot(p, f"K-{t}-{n}", False)
            out[t + " " + n] = {"股數欄": v, "hint": hint, "msg": p.locator(".msg").all_inner_texts(), "form": c.count(), "rows": [(r["stock_id"], r["name"], r["shares"]) for r in w.api(p, "GET", "/holdings")]}
            reset(p, [])
        return out
    w.attempt(p, "不選清單直接打", names)

    def div():
        reset(p, A)
        openrow(p, 0)
        tap(p, hl.get_by_text("其他", exact=True))
        for k in range(2):
            typ(p, hl.get_by_label("配息金額"), 3210)
            tap(p, hl.get_by_role("button", name="加一筆", exact=True)); time.sleep(1)
        w.shot(p, "L1-div-twice")
        tap(p, hl.get_by_text("改股數均價", exact=True))
        e = w.api(p, "GET", f"/holdings/{w.api(p, 'GET', '/holdings')[0]['id']}/entries")
        r = {"summary": e["summary"], "n": len(e["entries"]), "head": head(p, 0)}
        w.go(p, "/holdings"); r["頁面有沒有配息"] = "配息" in w.text(p, "main")
        w.go(p, "/today"); r["今天有沒有配息"] = "配息" in w.text(p, "main")
        w.go(p, "/exposure"); r["部位有沒有配息"] = "配息" in w.text(p, "main")
        return r
    w.attempt(p, "配息按兩次", div)

    def badge():
        reset(p, A, done=False)
        w.go(p, "/today")
        out = [p.locator(".badge").all_inner_texts()]
        tap(p, p.get_by_role("button", name="台股都登記完了"))
        tap(p, p.locator(".n-dialog").get_by_role("button", name="都登記完了")); time.sleep(2)
        for t in ("模擬帳戶", "持倉", "今天要做的事"):
            tap(p, p.locator(".metabs a", has_text=t)); time.sleep(1.2)
            out.append(p.locator(".badge").all_inner_texts())
        w.shot(p, "M-badge", False)
        return out
    w.attempt(p, "紅點", badge)

    def reg():
        reset(p, A, done=False)
        w.go(p, "/today")
        tap(p, p.get_by_role("button", name="照券商庫存登記")); time.sleep(1.5)
        return {"form": p.locator(".addcard").count()}
    w.attempt(p, "按照券商庫存登記", reg)

    def drop():
        reset(p, A)
        w.go(p, "/holdings")
        tap(p, p.get_by_role("button", name="加入一檔"))
        pick(p, "00919")
        c = p.locator(".addcard")
        typ(p, c.get_by_label("股數"), 2000)
        typ(p, c.get_by_label("均價"), 22)
        tap(p, p.locator(".metabs a", has_text="部位分析")); time.sleep(1)
        tap(p, p.locator(".metabs a", has_text="持倉")); time.sleep(1)
        w.shot(p, "N-form-lost", False)
        return {"切頁回來表單": c.count()}
    w.attempt(p, "切分頁回來", drop)

    def sample():
        # 名字對得上、但清單第一個不是我要的：打 0056 會不會列很多
        reset(p, A)
        w.go(p, "/stock/0056")
        out = {"mine href": p.locator("a.mine").get_attribute("href")}
        tap(p, p.locator("a.mine")); time.sleep(1.5)
        out["h1"] = p.locator("main h1").all_inner_texts()
        w.go(p, "/paper"); w.shot(p, "P-paper")
        return out
    w.attempt(p, "個股頁到持倉", sample)
