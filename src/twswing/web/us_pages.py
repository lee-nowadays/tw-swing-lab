"""美股頁面的 API 讀什麼：全部是 us_market 每天算好存著的，這裡只組起來，另外加上「現在應該要有哪一天」。"""

from __future__ import annotations

from datetime import date
from statistics import median

from sqlalchemy import or_, func, select

from twswing.analysis import us_board
from twswing.data import us_universe as uni
from twswing.data.us_soon import short_view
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


def pe(fin: dict | None, close: float | None, day: str, splits: list | None = None) -> dict:
    """近四季本益比：收盤 ÷ 最近四季每股盈餘合計。算不準的不給數字，why 寫為什麼。

    - 四季要齊、要連著（中間漏的季 us_fin 已經補成空的一列），最近一季不能太舊
    - 季底之後做過分割：不知道 Yahoo 的每股盈餘改了沒，不算。四季中間的小比例分割（1.5 倍以內）us_fin 看不出來，也不算"""
    # why 是「*」：有數字，但有一季特別高或特別低
    none = lambda why, eps4=None: {"pe": None, "why": why, "eps4": eps4}  # noqa: E731
    if not fin:
        return none("沒財報")
    if fin["ccy"] != "USD":
        return none("外幣")
    if old_quarter(fin, day):
        return none("太舊")
    q = fin["q"][-4:]
    if len(q) < 4 or any(x["eps"] is None for x in q):
        return none("缺季")
    for d, k in splits or []:
        if q[-1]["end"] < d <= day or (q[0]["end"] < d <= q[-1]["end"] and 1 / 1.5 < k < 1.5):
            return none("剛分割")
    eps4 = round(sum(x["eps"] for x in q), 2)
    if eps4 <= 0:
        return none("虧損", eps4)
    if not close:
        return none("沒收盤", eps4)
    return {"pe": round(close / eps4, 1), "why": "*" if lopsided([x["eps"] for x in q]) else "", "eps4": eps4}


def lopsided(q: list[float]) -> bool:
    """四季裡有一季和其他三季的中間值差太多（超過四季合計的四成）：多半是一次性的賺賠，本益比會失真。"""
    s = sorted(q)
    return max(s[3] - s[1], s[2] - s[0]) > 0.4 * sum(q)


def recent(fin: dict | None, day: str, close: float | None = None, splits: list | None = None) -> dict:
    """選股表、同類股用的最近一季和本益比。太舊的不拿來比。"""
    p = pe(fin, close, day, splits)
    out = {"pe": p["pe"], "pw": p["why"]}
    if not fin or old_quarter(fin, day):
        return {"ry": None, "eps": None, "qe": None, **out}
    return {"ry": fin["yoy"], "eps": fin["q"][-1]["eps"], "qe": fin["q"][-1]["end"], **out}


def soon(e, day: str) -> dict[str, dict]:
    """下次財報日（過了的不給）、最近一次的放空餘額。"""
    d = db.get_kv(e, "us_soon", None) or {}
    info, short = d.get("info") or {}, d.get("short") or {"date": None, "rows": {}}
    out = {}
    for t in {*info, *short["rows"]}:
        i = info.get(t) or {}
        s = short_view(short["rows"].get(t), None if t in uni.ADRS else i.get("float"))  # ADR：放空算的是 ADR，流通股數是原股，不能相除
        out[t] = {"next": {"day": i["day"], "est": i["est"]} if (i.get("day") or "") >= day else None,
                  "short": {**s, "date": short["date"]} if s else None}
    return out


def fx(e) -> dict | None:
    """美元兌台幣：市場頁那份，美股持倉換成台幣用。"""
    x = ((db.get_kv(e, "us_dashboard", None) or {}).get("indexes") or {}).get("TWD=X")
    return {"rate": x["close"], "date": x["date"]} if x and x.get("close") else None


def sector_pe(rows: list[dict], ind: str) -> dict:
    """同類股本益比的中位數：只算有數字的個股（虧損、資料不全的不算）。"""
    v = sorted(x["pe"] for x in rows if x["ind"] == ind and not x.get("etf") and x["pe"] is not None)
    return {"n": len(v), "median": round(median(v), 1) if len(v) >= 5 else None}


def screener(e) -> dict | None:
    s = db.get_kv(e, "us_screener", None)
    if not s:
        return None
    by, cut, i, c = fins(e), db.get_kv(e, "us_splits", None) or {}, s["cols"].index("id"), s["cols"].index("c")
    near = soon(e, s["date"])

    def ahead(t):
        x = near.get(t) or {"next": None, "short": None}
        return [*((x["next"]["day"], x["next"]["est"]) if x["next"] else (None, None)), x["short"]["pct"] if x["short"] else None]
    data = [[*r, *("" if r[i] in uni.ETFS and k == "pw" else v for k, v in recent(by.get(r[i]), s["date"], r[c], cut.get(r[i])).items()), *ahead(r[i])]
            for r in s["data"]]
    return {**s, "cols": [*s["cols"], "ry", "eps", "qe", "pe", "pw", "nd_day", "nd_est", "sp"], "data": data, "fresh": fresh(e, s["date"])}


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
    day, by, cut = bars[-1]["d"], fins(e), db.get_kv(e, "us_splits", None) or {}
    me = next((x for x in rows if x["id"] == sid), None) if scr.get("date") == day else None
    ind = me["ind"] if me else ""
    peers = sorted((x for x in rows if x["ind"] == ind), key=lambda x: -(x.get("to") or 0))[:30] if me else []
    if me and me not in peers:
        peers.append(me)
    rows = [{**x, **recent(by.get(x["id"]), day, x["c"], cut.get(x["id"]))} for x in rows] if me else []
    full = {x["id"]: x for x in rows}
    peers = [full[x["id"]] for x in peers]
    worth = None
    if sid in by and sid not in uni.ETFS:
        fin = by[sid]
        worth = {**pe(fin, bars[-1]["c"], day, cut.get(sid)), "end": fin["q"][-1]["end"],
                 "days": (date.fromisoformat(day) - date.fromisoformat(fin["q"][-1]["end"])).days, "sector": sector_pe(rows, ind) if me else None}
    sym = db.read_df(e, select(db.us_symbols.c.name, db.us_symbols.c.en).where(db.us_symbols.c.stock_id == sid))
    name, en = (sym["name"].iloc[0] or "", sym["en"].iloc[0] or "") if not sym.empty else ("", "")
    dash = db.get_kv(e, "us_dashboard", None) or {}
    adr = next((a for a in dash.get("adr") or [] if a["id"] == sid), None) if dash.get("date") == day else None
    return {"id": sid, "name": name, "en": "" if en == name else en, "ind": ind, "date": day, "bars": bars, "metrics": me, "peers": peers,
            "etf": sid in uni.ETFS, "lev": uni.ETFS[sid][2] if sid in uni.ETFS else None, "adr": adr, "adr_like": sid in uni.ADRS, "held_back": sid in (dash.get("suspect") or []),
            "pe": worth, "soon": soon(e, day).get(sid), "fin": {**by[sid], "old": old_quarter(by[sid], day)} if sid in by else None, "fresh": fresh(e, day)}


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
