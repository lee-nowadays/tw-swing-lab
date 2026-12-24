"""rtext：每頁的字（沒展開、全展開）、13px 以下字數、負號，還有 API 回應存下來自己重算。只寫 runner 的暫存 sqlite，虛構持股。"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib import Walk

DB = "/tmp/web.sqlite"
SITE = Path(__file__).resolve().parents[5] / "site"
w = Walk()
(w.out / "raw").mkdir(exist_ok=True)
(w.out / "text").mkdir(exist_ok=True)


def raw(name, x):
    (w.out / "raw" / f"{name}.json").write_text(json.dumps(x, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def py(code, t=400):
    r = subprocess.run([sys.executable, "-c", code], cwd=str(SITE), env={**os.environ, "DATABASE_URL": f"sqlite:///{DB}"}, capture_output=True, text=True, timeout=t)
    return {"out": r.stdout[-1500:], "err": r.stderr[-800:]}


SMALL = """() => {
  const out = {small: 0, smallNoTable: 0, all: 0, notes: []};
  const wk = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
  while (wk.nextNode()) { const n = wk.currentNode, e = n.parentElement, t = n.textContent.replace(/\\s+/g, '');
    if (!t || /^(SCRIPT|STYLE)$/.test(e.tagName)) continue;
    const r = document.createRange(); r.selectNodeContents(n); const b = r.getBoundingClientRect();
    if (!b.width || !b.height || (e.checkVisibility && !e.checkVisibility())) continue;
    const fs = parseFloat(getComputedStyle(e).fontSize); out.all += t.length;
    if (fs <= 13.01) { out.small += t.length; if (!e.closest('table, svg')) { out.smallNoTable += t.length; if (t.length >= 10) out.notes.push(fs + ' ' + t); } } }
  return out; }"""
NEG = r"""() => { const t = document.querySelector('main').innerText; return {ascii: [...new Set(t.match(/[^\n]{0,14}(?<![\w\d/])-\d[\d,.%]*/g) || [])].slice(0, 12), uni: [...new Set(t.match(/[^\n]{0,10}−(NT\$|US\$)?\d[\d,.%]*/g) || [])].slice(0, 6)}; }"""
OPEN = "() => document.querySelectorAll('main details').forEach(d => { d.open = true; })"
ROUTES = [("home", "/"), ("mk-us", "/?tab=us"), ("mk-br", "/?tab=br"), ("mk-sec", "/?tab=sec"), ("mk-fl", "/?tab=fl"), ("mk-mv", "/?tab=mv"), ("mk-rev", "/?tab=rev"), ("mk-ch", "/?tab=ch"), ("mk-about", "/?tab=about"),
          ("screen", "/screen"), ("screen-weak", "/screen?p=weak"), ("stock-none", "/stock"), ("stock-2330", "/stock/2330"), ("stock-0050", "/stock/0050"), ("stock-00631L", "/stock/00631L"), ("stock-QQQ", "/stock/QQQ"),
          ("today", "/today"), ("paper", "/paper"), ("holdings", "/holdings"), ("exposure", "/exposure"), ("details", "/details")]

w.rec("重算模擬帳戶前", r=py("from twswing.web import db;import pandas as pd;e=db.get_engine();print(db.read_df(e,db.select(db.portfolios.c.id,db.portfolios.c.name,db.portfolios.c.started_on,db.portfolios.c.updated_on)).to_string())"))

with w.page("desktop") as p:
    tabs = None
    for sid, n, c, d, stop in (("0050", 5000, 95.5, "2026-11-05", None), ("00631L", 7280, 19.14, "2026-08-12", 25.0), ("2330", 57, 2612.5, "2026-11-20", None), ("2317", 300, None, "2026-10-01", None), ("QQQ", 12, 594.21, "2026-09-02", None)):
        r = w.api(p, "POST", "/holdings", {"stock_id": sid, "shares": n, "cost": c, "bought_on": d, "stop": stop, "note": ""})
        w.rec("加", sid=sid, r=r)
    s = w.api(p, "GET", "/settings")
    w.api(p, "PUT", "/settings", {**{k: v for k, v in s.items() if k != "_stored"}, "capital": 1_000_000, "holdings_done": False})
    w.rec("重開模擬帳戶", r=w.api(p, "PUT", "/paper", {"capital": 1000000, "start_on": "2026-08-03"}))
    w.rec("補算", r=py("from twswing.web import daily, db\ne=db.get_engine()\nerr=[]\ndaily.compute_and_store(e,'2026-12-16',errors=err)\nprint(err)"))
    # 模擬帳戶名字在資料庫裡是舊的：網站要還是顯示新的
    py("from twswing.web import db\nfrom sqlalchemy import text\ne=db.get_engine()\nwith e.begin() as c:\n c.execute(text(\"update portfolios set name='ETF 新買點', description='舊說明 正二' where id='etf'\"))\n c.execute(text(\"update portfolios set name='舊正二滿倉' where id='old_d6'\"))")
    for k in ("today", "holdings", "trades", "paper", "portfolios", "portfolios/etf", "portfolios/old_d6", "portfolios/core_satellite", "portfolios/hold_0050", "us", "forward", "freshness", "settings", "dashboard", "screener",
              "stock/0050", "stock/2330", "stock/00631L", "chart/00631L", "chart/0050", "chart/2330", "etf-lookthrough", "watchlists"):
        raw(k.replace("/", "_"), w.api(p, "GET", "/" + k))

# 資料庫原始價格，自己重算用
raw("db", json.loads(py("""
import json
from twswing.web import db
from sqlalchemy import text
e=db.get_engine()
ids="('0050','00631L','2330','2317','TAIEX')"
import pandas as pd
px=pd.read_sql(text(f"select stock_id,date,close from prices where stock_id in {ids} and date>='2025-08-01'"),e)
ac=pd.read_sql(text(f"select * from corporate_actions where stock_id in {ids} and date>='2025-08-01'"),e)
open('/tmp/rt.json','w').write(json.dumps({'px':px.values.tolist(),'ac':ac.astype(str).to_dict('records')},ensure_ascii=False))
print('1')
""")["out"] and Path("/tmp/rt.json").read_text()))

table = {}
for size in ("phone", "desktop"):
    with w.page(size) as p:
        for name, path in ROUTES:
            def one():
                w.go(p, path, 0.9)
                a = p.evaluate(SMALL)
                t0 = w.text(p)
                w.shot(p, name)
                n0 = p.evaluate(NEG)
                p.evaluate(OPEN)
                for b in ("看更多數字和說明",):
                    if p.get_by_text(b, exact=True).count():
                        p.get_by_text(b, exact=True).first.click()
                if name == "today":
                    p.locator(".mrow").first.click()
                    p.get_by_role("button", name="10 萬", exact=True).click()
                if name == "details":
                    p.locator(".prow").first.click()
                    time.sleep(1.2)
                time.sleep(0.6)
                p.evaluate(OPEN)
                b = p.evaluate(SMALL)
                n1 = p.evaluate(NEG)
                (w.out / "text" / f"{size}-{name}.txt").write_text(f"【沒展開】\n{t0}\n\n【全展開】\n{w.text(p)}\n", encoding="utf-8")
                w.shot(p, name + "-open")
                table[f"{size} {name}"] = {"小字": a["small"], "小字不含表格": a["smallNoTable"], "全部": a["all"], "展開小字": b["small"], "展開全部": b["all"]}
                return {**table[f"{size} {name}"], "負號": n0, "展開負號": n1, "notes": a["notes"][:30]}
            w.attempt(p, f"{size} {name}", one)
        if size == "phone":
            def ledger():
                w.go(p, "/holdings")
                p.locator(".list .head1").first.click()
                time.sleep(0.6)
                w.shot(p, "ledger")
                (w.out / "text" / "phone-ledger.txt").write_text(w.text(p), encoding="utf-8")
                return p.evaluate(SMALL)["small"]
            w.attempt(p, "明細", ledger)
raw("table", table)
