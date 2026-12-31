"""用講的查數字：給 Claude 連接器的精簡版，全部只能看（使用者 12/26 挑的第一組）。

不另外算：數字都是網站那幾頁原本就有的，這裡只挑幾個、換成看得懂的名字。整頁的資料太長（一檔就有 250 天的圖），對話裡用不到。
哪條連線看得到哪一種，由連接器決定（mcp/src/look.js）：賣出紀錄要開放「持倉」，淨資產要開放「現金和信貸」。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import Field

from twswing.web import db, money, voice

router = APIRouter(prefix="/api/look")
DAY = Annotated[str, Field(pattern=r"^(\d{4}-\d{2}-\d{2})?$")]
RETURNS = {"r1": "1天", "r5": "5天", "r20": "20天", "r60": "60天", "r120": "120天"}
AWAY = {"h52": "離一年高點", "d20": "離20日線", "d50": "離50日線", "d200": "離200日線"}
MONTHS = (("7天前", 7), ("30天前", 30), ("90天前", 90), ("一年前", 365))


def pick(row: dict | None, names: dict) -> dict:
    return {n: row[k] for k, n in names.items() if (row or {}).get(k) is not None}


@router.get("/stock")
def stock(q: Annotated[str, Field(min_length=1, max_length=40)]):
    """一檔的近況：收盤、漲跌、離均線多遠、法人、月營收或本益比。名字、口語的叫法都可以（和用講的記帳同一套認法）。"""
    api = voice.site()
    with api.engine().connect() as conn:
        sid, said = voice.find_stock(conn, q, voice.held(conn, lock=False))
    us = db.is_us(sid)
    d = api.us_stock_page(sid) if us else api.stock_page(sid)
    m = d.get("metrics")
    if not us and d.get("screener_date") != d["date"]:  # 漲跌那張表還是別天的，不拿來配這天的收盤
        m = None
    bars = [b for b in d["bars"] if b.get("raw") is not None]
    out = {"stock": f"{sid} {d['name']}".strip(), "currency": "美元" if us else "台幣", "date": d["date"], "close": bars[-1]["raw"] if bars else None,
           "change_pct": pick(m, RETURNS), "distance_pct": pick(m, AWAY), "closes": {b["d"]: b["raw"] for b in bars[-10:]}}
    if said:
        out["heard"] = said
    if m is None:
        out["missing"] = "漲跌和均線這天還沒算好，只有收盤價"
    if us:
        worth, soon = d.get("pe") or {}, d.get("soon") or {}
        if worth.get("pe"):
            out["pe_4q"] = worth["pe"]
        if soon.get("next"):
            out["next_earnings"] = {"day": soon["next"]["day"], "estimated": soon["next"]["est"]}
        return out
    flows = [x for x in d.get("flows") or [] if x.get("f") is not None][-5:]
    if flows:
        out["近5天買超（億元）"] = {"外資": round(sum(x["f"] for x in flows), 2), "投信": round(sum(x["t"] or 0 for x in flows), 2)}
    if rev := (d.get("revenue") or [None])[-1]:
        out["revenue"] = {"month": rev["ym"], "yoy_pct": rev["yoy"], "mom_pct": rev["mom"]}
    if d.get("attention"):
        out["attention"] = d["attention"]
    return out


@router.get("/us")
def us_market():
    """美股大盤：指數、幾成股票在均線上、類股、漲跌最多的、QQQ 200 日線規則的狀態。"""
    api = voice.site()
    d = api.us_dashboard()
    b = d.get("breadth") or {}
    last = lambda k: (b.get(k) or [None])[-1]  # noqa: E731
    sectors = sorted(({"name": s["ind"], "etf": s["etf"], "1天": s["r1"][0], "20天": s["r20"][0]} for s in d.get("sectors") or []),
                     key=lambda s: -(s["1天"] if s["1天"] is not None else -99))
    move = lambda k: [{"stock": f"{x['id']} {x['name']}".strip(), "pct": x["ret"]} for x in ((d.get("movers") or {}).get(k) or [])[:5]]  # noqa: E731
    rule = (api.us_details(1) or {}).get("rule")
    return {"date": d["date"], "stale": (d.get("fresh") or {}).get("stale"),
            "indexes": [{"name": x["name"], "close": x["close"], **{n: x.get(k) for k, n in (("ret1", "1天"), ("ret5", "5天"), ("ret20", "20天"), ("from_high", "離一年高點"))}}
                        for x in (d.get("indexes") or {}).values()],
            "sp500": {"站上50日線的比例": last("above50"), "站上200日線的比例": last("above200"), "上漲家數": last("adv"), "下跌家數": last("dec"),
                      "創一年新高": last("new_high"), "創一年新低": last("new_low")},
            "sectors": sectors, "up": move("up"), "down": move("down"), "qqq_rule": rule}


DID = {"bought": "買", "none": "不買", "not_filled": "選了但鎖漲停，沒買到", "held": "前一檔還沒賣掉，不買", "missed": "漏記", "today": "今天收盤買，晚上記帳"}


def overnight_look(e, days: int = 5) -> list[dict]:
    """隔日沖三版（假錢，docs/overnight.md）：成績和最近幾天各選了什麼、為什麼。只讀，叫的是網站那一頁同一支 view()。
    新聞標題是別人寫的字，不放；理由是 AI 自己寫的。"""
    from twswing.web import overnight, overnight_ai
    pct = lambda x: None if x is None else round(x * 100, 2)  # noqa: E731
    out = []
    for tr, view in ((overnight.MAIN, overnight.view), (overnight.VOTE, lambda e: overnight.view(e, overnight.VOTE)), (overnight_ai.AI, overnight_ai.view)):
        v, saved = view(e), overnight.rows_of(e, "main", tr)
        m, guess = v["main"], dict(zip(saved["date"], saved["pred"]))
        rows = []
        for r in v["rows"][:days]:
            ai = r.get("ai")
            x = {"date": r["date"], "did": DID.get(r["status"], r["status"]), "stock": f"{r['stock_id']} {r.get('name') or ''}".strip() if r["stock_id"] else None,
                 "why": (ai or {}).get("why") or r["reason"]}
            if guess.get(r["date"]) is not None and tr is not overnight_ai.AI:
                x["why"] = f"模型猜它隔天開盤漲最多，約 {pct(guess[r['date']])}%"
            if ai:
                x |= {"votes": f"問 {ai['asks']} 次，{ai['votes']} 次一樣" if ai["votes"] else f"問 {ai['asks']} 次，每次都不一樣", "worry": ai["against"], "saved_at": ai["saved_at"]}
            if r["buy"] is not None and r["status"] == "bought":
                x |= {"buy": r["buy"], "sold_on": r["sell_date"], "sell": r["sell"], "net_pct": pct(r["net"])}
            if r.get("flag"):
                x["warning"] = r["flag"]
            rows.append({k: y for k, y in x.items() if y is not None})
        out.append({"name": v["name"], "state": v["state_text"], "since": v["start_on"], "date": v["data_date"], "return_pct": pct(m["return"]), "same_time_0050_pct": pct(v["hold0050"]["return"]),
                    "win_rate_pct": pct(m["win_rate"]), "sold": m["closed"], "worst_drop_pct": pct(m["max_drawdown"]),
                    "days": {DID[k]: int(n) for k, n in saved["status"].value_counts().items() if k in DID}, "recent": rows})
    return out


@router.get("/paper")
def paper():
    """模擬帳戶（假錢）：台股每個配法、隔日沖三版、美股每種大盤比例和照 QQQ 規則，各賺賠多少。"""
    api = voice.site()
    d = api.read_paper()
    main = d["config"]["main"]
    held = lambda p: {"stock": f"{p['stock_id']} {p.get('name') or ''}".strip(), "shares": p["shares"], "pnl_pct": None if p.get("pnl_pct") is None else round(p["pnl_pct"] * 100, 1)}  # noqa: E731
    pct = lambda x: None if x is None else round(x * 100, 2)  # noqa: E731
    out = {"note": "這是模擬的假錢，不是你的持倉",
           "tw": {"date": d["data_date"], "accounts": [{"name": a["name"], "shown_first": a["id"] == main, "since": a["started_on"], "capital": a["capital"],
                                                        "now": None if a["equity"] is None else round(a["equity"]), "return_pct": pct(a["return"])} for a in d["accounts"]],
                  "holding": [held(p) for p in (d["detail"].get(main) or {}).get("positions") or []]}}
    if d["config"].get("restart_pending"):
        out["tw"]["pending"] = "剛改過設定，等下一次每日更新才會重新開始算"
    try:
        out["overnight"] = overnight_look(api.engine())
    except Exception as err:  # noqa: BLE001 這塊壞了，其他帳戶照常
        out["overnight"] = {"missing": f"隔日沖讀不到（{type(err).__name__}）"}
    try:
        u = api.us_paper_read()
    except HTTPException as err:
        return {**out, "us": {"missing": err.detail}}
    mix = lambda w: {**w, "現金": 100 - sum(w.values())} if w and sum(w.values()) < 100 else w  # noqa: E731
    row = lambda a: {"name": a["name"], "weights_pct": mix(a["weights"]), "since": a["started_on"], "capital": a["capital"], "now": round(a["equity"]), "return_pct": pct(a["return"]),  # noqa: E731
                     "vs_spy_points": pct(a["vs"]), "worst_drop_pct": pct(a["mdd"]), "holding": {p["sid"]: p["shares"] for p in a["positions"]}}
    return {**out, "us": {"date": u["data_date"], "stale": u["stale"], "currency": "美元", "accounts": [row(a) for a in u["accounts"] if a.get("equity") is not None]}}


@router.get("/sold")
def sold(since: DAY = "", until: DAY = "", q: Annotated[str, Field(max_length=40)] = ""):
    """已經賣掉的賺賠。沒說期間就是今年。台股、美股分開加，不換算。"""
    api = voice.site()
    since, until = since or f"{voice.today()[:4]}-01-01", until or voice.today()
    if since > until:
        raise HTTPException(422, "開始的日期比結束的還晚")
    sid = None
    if q.strip():
        with api.engine().connect() as conn:
            sid, _ = voice.find_stock(conn, q, voice.held(conn, lock=False))
    every = [t for t in api.list_trades() if sid in (None, t["stock_id"])]
    rows = sorted((t for t in every if t["sold_on"] and since <= str(t["sold_on"])[:10] <= until), key=lambda t: (str(t["sold_on"]), t["id"]), reverse=True)
    out = {"since": since, "until": until, "count": len(rows), "note": "賺賠已扣估計的手續費和稅，不含配息，也不含還沒賣的"}
    for k, name in (("tw", "台股（台幣）"), ("us", "美股（美元）")):
        got = [t for t in rows if t["market"] == k]
        if got:
            known = [t["pnl"] for t in got if t["pnl"] is not None]
            out[name] = {"pnl": round(sum(known), 2), "win": sum(x > 0 for x in known), "lose": sum(x < 0 for x in known), "unknown": len(got) - len(known)}
    out["recent"] = [{"stock": f"{t['stock_id']} {t.get('name') or ''}".strip(), "sold_on": str(t["sold_on"])[:10], "shares": t["shares"], "price": t["price"],
                      "pnl": None if t["pnl"] is None else round(t["pnl"], 2)} for t in rows[:10]]
    if undated := sum(not t["sold_on"] for t in every):
        out["undated"] = f"另外有 {undated} 筆沒有賣出日期，沒有算進來"
    return out


@router.get("/worth")
def worth():
    """淨資產的變化：資產頁那張圖記下來的總數（打開網站那天才有一筆），台幣。"""
    e = voice.site().engine()
    days = [{"day": d["day"], "net": d["tw"] + d["us"] + d["cash"] - d["debt"], "台股": d["tw"], "美股": d["us"], "現金": d["cash"], "信貸": d["debt"]} for d in money.log(e)]
    ask = money.unsettled(e)
    note = {"note": "只有打開網站的那天才會記一筆，台幣。存進、領出的錢也會讓它變多變少，不等於投資賺賠"}
    if ask:
        note["unsettled"] = f"{'、'.join(ask['stocks'])} 的買賣，現金還沒說改好了，這幾天沒有記，最新的數字可能不準"
    if not days:
        return {**note, "missing": "還沒有紀錄。資產頁的現金和信貸都填了，打開網站才會開始記"}
    now, out = days[-1], {}
    for name, n in MONTHS:
        want = (date.fromisoformat(now["day"]) - timedelta(days=n)).isoformat()
        was = next((d for d in reversed(days) if d["day"] <= want), None)
        if was:
            out[name] = {"day": was["day"], "net": was["net"], "change": now["net"] - was["net"]}
    first = days[0]
    if first is not now:
        out["從開始記"] = {"day": first["day"], "net": first["net"], "change": now["net"] - first["net"]}
    return {**note, "latest": now, "changes": out, "days": {d["day"]: d["net"] for d in days[-30:]}}
