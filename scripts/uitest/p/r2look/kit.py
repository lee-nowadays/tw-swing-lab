"""ruser 共用（抄自 edge）：每一組情境自己開一個後端（自己的資料庫、可以設假時間），前面放一個會搗亂的代理。只用虛構持股。"""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from lib import SIZES, Walk  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

REPO = HERE.parents[3]
SITE = REPO.parent / "site"
PORT = iter(range(int(os.environ.get("RC_PORT", 8100)), 8999))
LOGIN = b"<!doctype html><html><head><meta charset=utf-8></head><body><form>FAKE-LOGIN</form></body></html>"


class Proxy:
    """rules：dict(m=方法, p=路徑正規式, delay, status, body, ctype, drop, after=True 先真的送到後端再搗亂, times, fn=改回應)"""

    def __init__(self, upstream):
        self.up, self.rules, self.log, self.lock = upstream, [], [], threading.Lock()
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def handle_any(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0)) or None
                rule = None
                with me.lock:
                    for r in me.rules:
                        if r.get("times", 1) != 0 and re.search(r["p"], self.path) and r.get("m", self.command) == self.command:
                            rule = r
                            if "times" in r:
                                r["times"] -= 1
                            break
                rec = {"t": round(time.time(), 2), "m": self.command, "p": self.path, "body": (body or b"").decode("utf-8", "replace")[:300]}
                me.log.append(rec)
                if rule and rule.get("delay") and not rule.get("after"):
                    time.sleep(rule["delay"])
                bad = rule and ("status" in rule or rule.get("drop"))
                st = ct = data = None
                if not bad or rule.get("after"):
                    req = urllib.request.Request(me.up + self.path, data=body, method=self.command)
                    if self.headers.get("content-type"):
                        req.add_header("content-type", self.headers["content-type"])
                    try:
                        with urllib.request.urlopen(req, timeout=90) as x:
                            st, ct, data = x.status, x.headers.get("content-type"), x.read()
                    except urllib.error.HTTPError as x:
                        st, ct, data = x.code, x.headers.get("content-type"), x.read()
                    rec["real"] = st
                if rule and rule.get("after") and rule.get("delay"):
                    time.sleep(rule["delay"])
                if rule and rule.get("drop"):
                    rec["st"] = "drop"
                    self.close_connection = True
                    self.connection.close()
                    return
                if bad:
                    st, ct, data = rule["status"], rule.get("ctype", "application/json"), rule.get("body", b'{"detail":"x"}')
                if rule and rule.get("fn"):
                    data = json.dumps(rule["fn"](json.loads(data))).encode()
                rec["st"] = st
                with contextlib.suppress(OSError):
                    self.send_response(st)
                    self.send_header("content-type", ct or "application/json")
                    self.send_header("content-length", str(len(data)))
                    if self.path.startswith("/api") or bad:
                        self.send_header("cache-control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = handle_any

        self.port = next(PORT)
        self.srv = ThreadingHTTPServer(("127.0.0.1", self.port), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.port}"

    def writes(self):
        return [{k: x.get(k) for k in ("m", "p", "body", "real", "st")} for x in self.log if x["m"] != "GET"]


_lock = threading.Lock()
_rich = []


def rich(w):
    """正式站會有、測試庫沒有的：幾檔 ETF 最近 6 天的價格、已發行股數（ETF 成分透視）。全部虛構，只算一次。"""
    with _lock:
        if _rich:
            return _rich[0]
        import sqlite3
        f = "/tmp/ruser-rich.sqlite"
        shutil.copy("/tmp/web-seed.sqlite", f)
        c = sqlite3.connect(f)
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
        code = ("import json,sys\nfrom twswing.web import db,dashboard\ne=db.get_engine()\n"
                "db.set_kv(e,'shares_issued',{'at':'2026-12-16T12:00:00+00:00','shares':json.loads(sys.argv[1])})\ndashboard.build_and_store(e)")
        r = subprocess.run([sys.executable, "-c", code, json.dumps({s: big.get(s, 3e8) for s in ids})], env={**os.environ, "DATABASE_URL": f"sqlite:///{f}"}, cwd=str(SITE), capture_output=True, text=True)
        w.rec("虛構價格", rc=r.returncode, out=(r.stdout + r.stderr)[-300:], ver=subprocess.run(["git", "-C", str(SITE), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip())
        _rich.append(f)
        return f


class Env:
    """一組情境：後端＋代理"""

    def __init__(self, w, name, now=None):
        self.w, self.name, self.now = w, name, now
        port = next(PORT)
        self.db = f"/tmp/{os.environ.get("RC_PORT", "x")}-{name}.sqlite"
        shutil.copy(rich(w), self.db)
        cmd = [sys.executable, str(REPO / "scripts/uitest/server.py"), "-", str(SITE / "frontend/dist"), str(port), self.db]
        env = {**os.environ, "TZ": "Asia/Taipei", "FAKETIME_DONT_FAKE_MONOTONIC": "1"}
        if now:
            cmd = ["faketime", "-f", f"@{now}", *cmd]
        self.proc = subprocess.Popen(cmd, cwd=str(SITE), env=env, stdout=subprocess.DEVNULL, stderr=open(w.out / f"server-{name}.log", "w"))
        self.direct = f"http://127.0.0.1:{port}"
        for _ in range(80):
            with contextlib.suppress(OSError):
                urllib.request.urlopen(self.direct + "/api/health", timeout=2)
                break
            time.sleep(0.5)
        self.px = Proxy(self.direct)
        self.base = self.px.base

    def stop(self):
        self.proc.terminate()

    def api(self, m, path, body=None):
        req = urllib.request.Request(self.direct + "/api" + path, method=m, data=None if body is None else json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as x:
                return json.loads(x.read())
        except urllib.error.HTTPError as x:
            return {"status": x.code, "body": x.read().decode()[:300]}

    @contextlib.contextmanager
    def ctx(self, size="phone", sw="block", clock=True, **kw):
        wd, h = SIZES[size] if isinstance(size, str) else size
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            touch = wd < 900
            c = b.new_context(viewport={"width": wd, "height": h}, locale="zh-TW", timezone_id="Asia/Taipei", color_scheme="dark",
                              is_mobile=touch, has_touch=touch, device_scale_factor=2 if touch else 1, service_workers=sw, **kw)
            if self.now and clock:
                c.clock.install(time=self.now.replace(" ", "T") + "+08:00")
            c.size = size if isinstance(size, str) else "x".join(map(str, size))
            try:
                yield c
            finally:
                b.close()

    def tab(self, c):
        p = c.new_page()
        p.set_default_timeout(6000)
        p.size, p.errs = c.size, []
        p.on("console", lambda m: m.type == "error" and p.errs.append(m.text[:260]))
        p.on("pageerror", lambda x: p.errs.append("PAGEERROR " + str(x)[:300]))
        return p

    @contextlib.contextmanager
    def page(self, size="phone", **kw):
        with self.ctx(size, **kw) as c:
            yield self.tab(c)

    def go(self, p, path, wait=0.7, idle=True):
        p.goto(self.base + path, wait_until="domcontentloaded")
        if idle:
            with contextlib.suppress(Exception):
                p.wait_for_load_state("networkidle", timeout=12000)
        time.sleep(wait)

    def rec(self, what, **kw):
        self.w.rec(f"{self.name}｜{what}", **kw)

    def shot(self, p, name, full=False):
        f = f"{self.name}-{name}-{p.size}.png"
        with contextlib.suppress(Exception):
            p.screenshot(path=str(self.w.out / f), full_page=full)
        return f

    def do(self, what, fn, p=None):
        n = len(p.errs) if p else 0
        try:
            r = fn()
            self.rec(what, ok=True, result=r, errs=p.errs[n:][:6] if p else None)
        except Exception as e:  # noqa: BLE001
            s = self.shot(p, f"FAIL{len(self.w.log)}") if p else None
            self.rec(what, ok=False, error=str(e)[:500], shot=s, errs=p.errs[n:][:6] if p else None)


def main_text(p, n=260):
    return " / ".join(p.locator("main").first.inner_text().split("\n"))[:n]


def run_all(groups, only=None):
    w = Walk()
    lock_write = threading.Lock()
    raw = w.rec

    def rec(what, **kw):
        with lock_write:
            raw(what, **kw)
    w.rec = rec
    ts = []

    def go(fn, name, now):
        t0 = time.time()
        try:
            e = Env(w, name, now)
            try:
                fn(e)
            finally:
                e.stop()
        except Exception as x:  # noqa: BLE001
            w.rec(f"{name}｜整組壞掉", error=repr(x)[:600])
        w.rec(f"{name}｜花了", sec=round(time.time() - t0))
    for fn, name, now in groups:
        t = threading.Thread(target=go, args=(fn, name, now))
        t.start()
        ts.append(t)
        time.sleep(0.3)
        while sum(x.is_alive() for x in ts) >= 5:
            time.sleep(0.3)
    for t in ts:
        t.join()
    os._exit(0)
