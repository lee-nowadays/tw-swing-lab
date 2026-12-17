"""網站後端（FastAPI，放 Render）。只讀每天算好的結果，另外讓你維護自己的持倉。

    uvicorn twswing.web.api:app --reload

環境變數：
- DATABASE_URL：Neon 的連線字串
- API_KEY：前端（Cloudflare Pages）轉送請求時帶的密碼；沒設就不檢查（只在自己電腦測試時，Render 上沒設會全部擋掉）
"""

from __future__ import annotations

import hmac
import os
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from twswing.analysis.panel import build_panel
from twswing.analysis.regime import LIGHT_TEXT
from twswing.web import db

app = FastAPI(title="tw-swing-lab", docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(","),
                   allow_methods=["*"], allow_headers=["*"])

_engine = None


def engine():
    global _engine
    if _engine is None:
        _engine = db.get_engine()
        db.init_db(_engine)
    return _engine


def check_key(x_api_key: str | None = Header(default=None)):
    expected = os.environ.get("API_KEY")
    if not expected and os.environ.get("RENDER"):
        # 在 Render 上一定要有 API_KEY，忘了設就整個擋掉，不讓外人直接讀
        raise HTTPException(503, "伺服器還沒設定 API_KEY")
    if expected and not (x_api_key and hmac.compare_digest(x_api_key, expected)):
        raise HTTPException(401, "需要 API key")


def records(df: pd.DataFrame) -> list[dict]:
    return df.astype(object).where(df.notna(), None).to_dict("records")


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------- 今天 ----------

@app.get("/api/today", dependencies=[Depends(check_key)])
def today():
    e = engine()
    md = db.read_df(e, select(db.market_daily).order_by(db.market_daily.c.date.desc()).limit(1))
    if md.empty:
        return {"ready": False, "message": "還沒有資料：每天收盤後的更新還沒跑過"}
    m = records(md)[0]
    day = m["date"]
    p = db.read_df(e, select(db.picks, db.stocks.c.name).select_from(
        db.picks.outerjoin(db.stocks, db.picks.c.stock_id == db.stocks.c.stock_id)
    ).where(db.picks.c.date == day).order_by(db.picks.c.rank))
    last_run = db.get_kv(e, "last_run", {})
    return {
        "ready": True,
        "date": day,
        "light": m["light"],
        "light_text": LIGHT_TEXT.get(m["light"], ""),
        "score": m["score"],
        "exposure": m["exposure"],
        "summary": (m["detail"] or {}).get("summary", ""),
        "detail": m["detail"],
        "picks": records(p) if m["light"] != "red" else [],
        "alerts": holding_alerts(e, m),
        "updated_at": last_run.get("at"),
        "stale": stale(day),
    }


def stale(day: str) -> bool:
    """資料超過 4 天沒更新（排程可能停了）。"""
    return (date.today() - date.fromisoformat(day)).days > 4


# ---------- 持倉 ----------

class HoldingIn(BaseModel):
    stock_id: str = Field(min_length=1, max_length=16)
    shares: int = Field(gt=0)
    cost: float | None = Field(default=None, ge=0)
    bought_on: str | None = None
    stop: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=500)


def recent_bars(e, stock_ids: list[str], days: int = 120) -> pd.DataFrame:
    if not stock_ids:
        return pd.DataFrame(), pd.DataFrame()
    since = (date.today() - timedelta(days=days * 2)).isoformat()
    ids = list(set(stock_ids) | {"TAIEX"})
    prices = db.read_df(e, select(db.prices).where(db.prices.c.stock_id.in_(ids)).where(db.prices.c.date >= since))
    actions = db.read_df(e, select(db.corporate_actions).where(db.corporate_actions.c.stock_id.in_(ids)))
    return prices, actions


def holding_alerts(e, market: dict | None = None) -> list[dict]:
    """只在該賣的時候提醒：跌破停損價、收盤跌破 20 日線、ETF 規則轉換。"""
    h = db.read_df(e, select(db.holdings))
    if h.empty:
        return []
    prices, actions = recent_bars(e, list(h["stock_id"]))
    if prices.empty or "TAIEX" not in set(prices["stock_id"]):
        return []
    panel = build_panel(prices, actions)
    detail = (market or {}).get("detail") or {}
    target = detail.get("etf_target")
    names = dict(db.read_df(e, select(db.stocks.c.stock_id, db.stocks.c.name)).values)
    alerts = []
    for r in h.itertuples(index=False):
        sid = r.stock_id
        if sid not in panel.close.columns:
            continue
        c = panel.close[sid].dropna()
        raw = panel.raw_close[sid].dropna()
        if c.empty:
            continue
        last, last_raw = float(c.iloc[-1]), float(raw.iloc[-1])
        name = names.get(sid, "")
        msgs = []
        if sid in ("00631L", "0050"):
            if target and sid != target and sid == "00631L":
                msgs.append(f"ETF 新買點轉弱：00631L 換成{' 0050' if target == '0050' else '現金'}")
        else:
            if r.stop is not None and not pd.isna(r.stop) and last_raw <= r.stop:
                msgs.append(f"收盤 {last_raw:g} 跌破你設的停損價 {r.stop:g}")
            ma20 = c.rolling(20).mean().iloc[-1]
            if not pd.isna(ma20) and last < ma20:
                msgs.append(f"收盤跌破 20 日線（{ma20 * last_raw / last:,.2f}）")
        if msgs:
            pnl = None if r.cost is None or pd.isna(r.cost) or not r.cost else last_raw / r.cost - 1
            alerts.append({"holding_id": int(r.id), "stock_id": sid, "name": name, "action": "賣出",
                           "messages": msgs, "close": last_raw, "pnl": pnl})
    return alerts


@app.get("/api/holdings", dependencies=[Depends(check_key)])
def list_holdings():
    e = engine()
    h = db.read_df(e, select(db.holdings, db.stocks.c.name).select_from(
        db.holdings.outerjoin(db.stocks, db.holdings.c.stock_id == db.stocks.c.stock_id)).order_by(db.holdings.c.id))
    if h.empty:
        return []
    last = db.read_df(e, select(db.prices.c.stock_id, db.prices.c.close, db.prices.c.date).where(
        db.prices.c.stock_id.in_(list(h["stock_id"]))).order_by(db.prices.c.date))
    last = last.groupby("stock_id").last()
    out = records(h.drop(columns=["created_at"], errors="ignore"))
    for row in out:
        if row["stock_id"] in last.index:
            row["close"] = float(last.loc[row["stock_id"], "close"])
            row["close_date"] = last.loc[row["stock_id"], "date"]
    return out


@app.post("/api/holdings", dependencies=[Depends(check_key)])
def add_holding(body: HoldingIn):
    e = engine()
    with e.begin() as conn:
        res = conn.execute(db.holdings.insert().values(**body.model_dump(), created_at=datetime.now(timezone.utc)))
    return {"id": res.inserted_primary_key[0]}


@app.put("/api/holdings/{hid}", dependencies=[Depends(check_key)])
def edit_holding(hid: int, body: HoldingIn):
    with engine().begin() as conn:
        n = conn.execute(update(db.holdings).where(db.holdings.c.id == hid).values(**body.model_dump())).rowcount
    if not n:
        raise HTTPException(404, "找不到這筆持倉")
    return {"ok": True}


@app.delete("/api/holdings/{hid}", dependencies=[Depends(check_key)])
def delete_holding(hid: int):
    with engine().begin() as conn:
        conn.execute(delete(db.holdings).where(db.holdings.c.id == hid))
    return {"ok": True}


@app.get("/api/stocks", dependencies=[Depends(check_key)])
def search_stocks(q: str = ""):
    s = db.stocks
    stmt = select(s.c.stock_id, s.c.name)
    if q:
        stmt = stmt.where(s.c.stock_id.startswith(q) | s.c.name.contains(q))
    return records(db.read_df(engine(), stmt.order_by(s.c.stock_id).limit(20)))


# ---------- 細節 ----------

@app.get("/api/portfolios", dependencies=[Depends(check_key)])
def list_portfolios():
    e = engine()
    rows = records(db.read_df(e, select(db.portfolios.c.id, db.portfolios.c.name, db.portfolios.c.description,
                                        db.portfolios.c.started_on, db.portfolios.c.updated_on)))
    eq = db.read_df(e, select(db.portfolio_equity).order_by(db.portfolio_equity.c.date))
    bt = db.get_kv(e, "backtest", {}) or {}
    bt_by_id = {p["id"]: p for p in bt.get("portfolios", [])}
    for r in rows:
        s = eq[eq["portfolio_id"] == r["id"]]
        r["equity"] = float(s["equity"].iloc[-1]) if not s.empty else None
        r["live_return"] = float(s["equity"].iloc[-1] / 500_000 - 1) if not s.empty else None
        b = bt_by_id.get(r["id"], {})
        r["backtest"] = {k: b.get(k) for k in ("in_sample", "out_of_sample", "all")}
    order = {p["id"]: i for i, p in enumerate(bt.get("portfolios", []))}
    known = {r["id"] for r in rows}
    # 還沒開始的組合（例如資料庫只有市場資料時）也列出回測結果
    for p in bt.get("portfolios", []):
        if p["id"] not in known:
            rows.append({"id": p["id"], "name": p["name"], "description": p["description"], "equity": None,
                         "live_return": None, "backtest": {k: p.get(k) for k in ("in_sample", "out_of_sample", "all")}})
    rows.sort(key=lambda r: order.get(r["id"], 99))
    return {"portfolios": rows, "backtest_meta": {k: bt.get(k) for k in ("generated_at", "data_through", "periods",
                                                                         "has_stocks", "light_share")},
            "patterns": {k: {"name": v["name"], "kept": v["kept"], "best": v["best"]}
                         for k, v in (bt.get("patterns") or {}).items()},
            "etf_rule": (bt.get("config") or {}).get("etf_rule")}


@app.get("/api/portfolios/{pid}", dependencies=[Depends(check_key)])
def portfolio_detail(pid: str):
    e = engine()
    eq = db.read_df(e, select(db.portfolio_equity.c.date, db.portfolio_equity.c.equity)
                    .where(db.portfolio_equity.c.portfolio_id == pid).order_by(db.portfolio_equity.c.date))
    tr = db.read_df(e, select(db.portfolio_trades).where(db.portfolio_trades.c.portfolio_id == pid)
                    .order_by(db.portfolio_trades.c.id.desc()).limit(50))
    row = db.read_df(e, select(db.portfolios).where(db.portfolios.c.id == pid))
    state = records(row)[0]["state"] if not row.empty else None
    positions = []
    for s in (state or {}).get("sleeves", []):
        positions += list(s.get("positions", {}).values())
    bt = db.get_kv(e, "backtest", {}) or {}
    b = next((p for p in bt.get("portfolios", []) if p["id"] == pid), {})
    return {"equity": records(eq), "trades": records(tr), "positions": positions,
            "backtest_monthly": b.get("monthly", [])}


@app.get("/api/chart/{sid}", dependencies=[Depends(check_key)])
def chart(sid: str, days: int = 250):
    e = engine()
    since = (date.today() - timedelta(days=int(days * 1.5))).isoformat()
    p = db.read_df(e, select(db.prices).where(db.prices.c.stock_id == sid).where(db.prices.c.date >= since)
                   .order_by(db.prices.c.date))
    if p.empty:
        raise HTTPException(404, "找不到這檔股票的資料")
    picks = db.read_df(e, select(db.picks.c.date, db.picks.c.reason, db.picks.c.stop).where(db.picks.c.stock_id == sid))
    c = p["close"]
    p["ma20"] = c.rolling(20).mean()
    p["ma60"] = c.rolling(60).mean()
    name = db.read_df(e, select(db.stocks.c.name).where(db.stocks.c.stock_id == sid))
    return {"stock_id": sid, "name": name["name"].iloc[0] if not name.empty else "",
            "bars": records(p.drop(columns=["stock_id"])), "signals": records(picks)}


@app.get("/api/market", dependencies=[Depends(check_key)])
def market_history(days: int = 250):
    e = engine()
    md = db.read_df(e, select(db.market_daily.c.date, db.market_daily.c.light, db.market_daily.c.score,
                              db.market_daily.c.exposure).order_by(db.market_daily.c.date.desc()).limit(days))
    return records(md.iloc[::-1])
