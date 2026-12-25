"""美股頁面的 API 讀什麼：全部是 us_market 每天算好存著的，這裡只組起來，另外加上「現在應該要有哪一天」。"""

from __future__ import annotations

from datetime import date

from sqlalchemy import or_, func, select

from twswing.analysis import us_board
from twswing.data import us_universe as uni
from twswing.web import db
from twswing.web.stockpage import screener_rows
from twswing.web.trading_calendar import expected_us_day


def fresh(e, day: str | None) -> dict:
    """資料到哪天、應該到哪天、上次更新之後有沒有失敗過。"""
    run, err = db.get_kv(e, "us_market_run", {}) or {}, db.get_kv(e, "us_market_error", {}) or {}
    want = expected_us_day()
    return {"expected": want, "stale": bool(day) and day < want, "updated_at": run.get("at"), "notes": run.get("notes") or [],
            "failed_at": err.get("at") if (err.get("at") or "") > (run.get("at") or "") else None}


def dashboard(e) -> dict | None:
    d = db.get_kv(e, "us_dashboard", None)
    return {**d, "fresh": fresh(e, d["date"])} if d else None


def fins(e) -> dict[str, dict]:
    return (db.get_kv(e, "us_fin", None) or {}).get("by") or {}


def old_quarter(fin: dict, day: str) -> bool:
    """季底離現在超過 140 天：下一季多半公布了，Yahoo 還沒補上（有時晚好幾週），或是半年才報一次。"""
    return (date.fromisoformat(day) - date.fromisoformat(fin["q"][-1]["end"])).days > 140


def recent(fin: dict | None, day: str) -> dict:
    """選股表、同類股用的最近一季。太舊的不拿來比。"""
    if not fin or old_quarter(fin, day):
        return {"ry": None, "eps": None, "qe": None}
    return {"ry": fin["yoy"], "eps": fin["q"][-1]["eps"], "qe": fin["q"][-1]["end"]}


def screener(e) -> dict | None:
    s = db.get_kv(e, "us_screener", None)
    if not s:
        return None
    by, i = fins(e), s["cols"].index("id")
    data = [[*r, *recent(by.get(r[i]), s["date"]).values()] for r in s["data"]]
    return {**s, "cols": [*s["cols"], "ry", "eps", "qe"], "data": data, "fresh": fresh(e, s["date"])}


def series(e, ids: list[str]) -> dict[str, dict]:
    t = db.us_series
    df = db.read_df(e, select(t.c.stock_id, t.c.data).where(t.c.stock_id.in_(ids)))
    return dict(zip(df["stock_id"], df["data"]))


def stock(e, sid: str) -> dict | None:
    """個股頁。metrics 只有和圖同一天時才給：這檔今天沒抓到，就不拿別天的報酬配上去。"""
    got = series(e, [sid, "SPY"])
    if sid not in got:
        return None
    bars = us_board.detail_bars(got[sid], got.get("SPY"))
    scr = db.get_kv(e, "us_screener", None) or {}
    rows = screener_rows(scr) if scr else []
    day, by = bars[-1]["d"], fins(e)
    me = next((x for x in rows if x["id"] == sid), None) if scr.get("date") == day else None
    ind = me["ind"] if me else ""
    peers = sorted((x for x in rows if x["ind"] == ind), key=lambda x: -(x.get("to") or 0))[:30] if me else []
    if me and me not in peers:
        peers.append(me)
    peers = [{**x, **recent(by.get(x["id"]), day)} for x in peers]
    sym = db.read_df(e, select(db.us_symbols.c.name, db.us_symbols.c.en).where(db.us_symbols.c.stock_id == sid))
    name, en = (sym["name"].iloc[0] or "", sym["en"].iloc[0] or "") if not sym.empty else ("", "")
    dash = db.get_kv(e, "us_dashboard", None) or {}
    adr = next((a for a in dash.get("adr") or [] if a["id"] == sid), None) if dash.get("date") == day else None
    return {"id": sid, "name": name, "en": "" if en == name else en, "ind": ind, "date": day, "bars": bars, "metrics": me, "peers": peers,
            "etf": sid in uni.ETFS, "lev": uni.ETFS[sid][2] if sid in uni.ETFS else None, "adr": adr, "adr_like": sid in uni.ADRS, "held_back": sid in (dash.get("suspect") or []),
            "fin": {**by[sid], "old": old_quarter(by[sid], day)} if sid in by else None, "fresh": fresh(e, day)}


def last_closes(e, ids: list[str]) -> dict[str, dict]:
    """每檔最近的收盤：QQQ 規則那張表和市場頁那張表都有的，用日期新的那個。"""
    if not ids:
        return {}
    p, t = db.us_prices.c, db.us_series.c
    new = (select(p.stock_id, func.max(p.date).label("date")).where(p.stock_id.in_(ids)).group_by(p.stock_id).subquery())
    a = db.read_df(e, select(p.stock_id, p.date, p.close).join(new, (p.stock_id == new.c.stock_id) & (p.date == new.c.date)))
    b = db.read_df(e, select(t.stock_id, t.date, t.close).where(t.stock_id.in_(ids)))
    out: dict[str, dict] = {}
    for r in [*a.itertuples(index=False), *b.itertuples(index=False)]:
        if r.close is not None and (r.stock_id not in out or r.date > out[r.stock_id]["close_date"]):
            out[r.stock_id] = {"close": float(r.close), "close_date": r.date}
    return out


def search(e, q: str, limit: int = 20) -> list[dict]:
    """代號開頭、中文名或英文名裡有就算；代號完全一樣的排最前面。"""
    u = db.us_symbols.c
    df = db.read_df(e, select(u.stock_id, u.name, u.en).where(or_(
        u.stock_id.startswith(q, autoescape=True), func.upper(u.name).contains(q, autoescape=True),
        func.upper(u.en).contains(q, autoescape=True))).order_by(u.stock_id))
    rows = [{"stock_id": r.stock_id, "name": r.name or r.en or ""} for r in df.itertuples(index=False)]
    rows.sort(key=lambda x: (x["stock_id"] != q, not x["stock_id"].startswith(q)))
    rows = rows[:limit]
    px = last_closes(e, [x["stock_id"] for x in rows])
    return [{**x, **px.get(x["stock_id"], {})} for x in rows]
