"""模擬帳戶的資料庫存取：每天更新時往前跑一天（daily.py 呼叫 step），網站讀出來（api.py 呼叫 view）。

帳戶存在原本模擬組合的三張表（portfolios、portfolio_equity、portfolio_trades），id 是「paper{第幾輪}_{配法}」，
「策略回測」頁的 10 組模擬組合不會列出它們。設定（本金、網站先顯示哪個配法、第幾輪）存在 kv 的 paper_config。
改本金就是重新開始一輪：舊的紀錄留著，新一輪在下次每天更新時從那天收盤開始。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import func, select

from twswing.sim import paper as sim
from twswing.sim.engine import State
from twswing.sim.portfolios import Context
from twswing.web import db

CONFIG_KEY = "paper_config"
PREFIX = "paper"
MIN_CAPITAL, MAX_CAPITAL = 100_000, 100_000_000


def default_config() -> dict:
    return {"capital": sim.DEFAULT_CAPITAL, "main": sim.DEFAULT_MAIN, "round": 1}


def get_config(engine) -> dict:
    cfg = default_config()
    cfg.update(db.get_kv(engine, CONFIG_KEY, {}) or {})
    return cfg


def account_id(rnd: int, plan_id: str) -> str:
    return f"{PREFIX}{rnd}_{plan_id}"


def is_paper(pid: str) -> bool:
    return pid.startswith(PREFIX)


def _state(row: dict) -> dict:
    s = row["state"]
    return s if isinstance(s, dict) else json.loads(s)


# ---------- 每天更新 ----------

def step(engine, ctx: Context, day: str) -> list[str]:
    """每個配法往前跑到 day（還沒開始的就從 day 收盤開始）。回傳一行行摘要給 log 看。"""
    cfg = get_config(engine)
    rnd, capital = int(cfg["round"]), float(cfg["capital"])
    ids = {account_id(rnd, k): p for k, p in sim.plans(ctx.cfg.core_weight).items()}
    rows = {r["id"]: r for r in db.read_df(engine, select(db.portfolios).where(db.portfolios.c.id.in_(list(ids))))
            .to_dict("records")}
    last_dates = [_state(r).get("last_date") for r in rows.values()]
    since = min([d for d in last_dates if d] or [day])
    acts = db.read_df(engine, select(db.corporate_actions).where(db.corporate_actions.c.date > since)
                      .where(db.corporate_actions.c.date <= day))
    actions = sim.actions_by_date(acts)
    notes = []
    for pid, plan in ids.items():
        row = rows.get(pid)
        if row is None:
            states, started = sim.new_states(plan, capital), day
        else:
            if row["updated_on"] and row["updated_on"] >= day:
                continue
            states = [State.from_dict(s) for s in _state(row)["sleeves"]]
            started = row["started_on"]
        curve, trades = sim.run_account(plan, ctx, states, start=started, end=day, actions=actions)
        save_account(engine, pid, plan, states, started, day, curve, trades, capital, rnd)
        eq = float(curve.iloc[-1]) if len(curve) else capital
        notes.append(f"模擬帳戶 {plan.name}：{eq:,.0f}（{len(trades)} 筆成交，明天開盤 {sum(len(s.pending) for s in states)} 張單）")
    for n in notes:
        print(n, flush=True)
    return notes


def save_account(engine, pid: str, plan, states: list[State], started: str, day: str, curve, trades,
                 capital: float, rnd: int) -> None:
    db.upsert(engine, db.portfolios, [{
        "id": pid, "name": plan.name, "description": plan.description, "started_on": started,
        "state": {"sleeves": [s.to_dict() for s in states], "plan": plan.id, "capital": capital, "round": rnd},
        "updated_on": day,
    }])
    db.upsert(engine, db.portfolio_equity,
              [{"portfolio_id": pid, "date": k, "equity": round(float(v), 2)} for k, v in curve.items()])
    if trades:
        with engine.begin() as conn:
            conn.execute(db.portfolio_trades.insert(), [
                {"portfolio_id": pid, "date": t.date, "stock_id": t.sid, "side": t.side, "shares": t.shares,
                 "price": round(t.price, 4), "reason": t.reason, "pnl": None if t.pnl is None else round(t.pnl),
                 "fee": round(t.fee), "sleeve": t.sleeve}
                for t in trades])


# ---------- 網站讀取 ----------

def _names(engine, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    df = db.read_df(engine, select(db.stocks.c.stock_id, db.stocks.c.name).where(db.stocks.c.stock_id.in_(ids)))
    return dict(zip(df["stock_id"], df["name"]))


def _closes(engine, ids: list[str], day: str) -> dict[str, tuple[str, float]]:
    """每檔在 day（含）以前最近一天的收盤（實際價格）。"""
    if not ids:
        return {}
    p = db.prices
    sub = (select(p.c.stock_id, func.max(p.c.date).label("d")).where(p.c.stock_id.in_(ids)).where(p.c.date <= day)
           .group_by(p.c.stock_id).subquery())
    df = db.read_df(engine, select(p.c.stock_id, p.c.date, p.c.close)
                    .join(sub, (p.c.stock_id == sub.c.stock_id) & (p.c.date == sub.c.d)))
    return {r.stock_id: (r.date, float(r.close)) for r in df.itertuples(index=False)}


def _records(df: pd.DataFrame) -> list[dict]:
    return df.astype(object).where(df.notna(), None).to_dict("records")


def view(engine, core_weight: float = 0.7, trade_limit: int = 200) -> dict:
    cfg = get_config(engine)
    rnd = int(cfg["round"])
    plans = sim.plans(core_weight)
    ids = {account_id(rnd, k): k for k in plans}
    rows = {r["id"]: r for r in db.read_df(engine, select(db.portfolios).where(db.portfolios.c.id.in_(list(ids))))
            .to_dict("records")}
    eq = db.read_df(engine, select(db.portfolio_equity).where(db.portfolio_equity.c.portfolio_id.in_(list(ids)))
                    .order_by(db.portfolio_equity.c.date))
    accounts = []
    for pid, key in ids.items():
        plan, row = plans[key], rows.get(pid)
        s = eq[eq["portfolio_id"] == pid]
        st = _state(row) if row else {}
        capital = float(st.get("capital", cfg["capital"]))
        accounts.append({
            "id": key, "name": plan.name, "description": plan.description, "benchmark": key == sim.BENCHMARK,
            "started_on": row["started_on"] if row else None, "updated_on": row["updated_on"] if row else None,
            "capital": capital, "equity": float(s["equity"].iloc[-1]) if len(s) else None,
            "return": float(s["equity"].iloc[-1] / capital - 1) if len(s) else None,
            "curve": [{"date": d, "equity": round(float(v))} for d, v in zip(s["date"], s["equity"])],
        })
    out = {"config": {"capital": cfg["capital"], "main": cfg["main"], "round": rnd,
                      "restart_pending": bool(cfg.get("requested_at")) and not rows},
           "accounts": accounts, "detail": {}}
    for pid, key in ids.items():
        row = rows.get(pid)
        if row is None:
            continue
        out["detail"][key] = detail(engine, pid, plans[key], row, trade_limit)
    return out


def detail(engine, pid: str, plan, row: dict, trade_limit: int) -> dict:
    st = _state(row)
    states = [State.from_dict(s) for s in st["sleeves"]]
    day = row["updated_on"]
    positions = sim.merged_positions(states, plan)
    orders = sim.pending_orders(states, plan)
    tr = db.read_df(engine, select(db.portfolio_trades).where(db.portfolio_trades.c.portfolio_id == pid)
                    .order_by(db.portfolio_trades.c.date.desc(), db.portfolio_trades.c.id.desc()).limit(trade_limit))
    totals = db.read_df(engine, select(func.coalesce(func.sum(db.portfolio_trades.c.fee), 0).label("fees"),
                                       func.count().label("n"))
                        .where(db.portfolio_trades.c.portfolio_id == pid)
                        .where(db.portfolio_trades.c.side.in_(["buy", "sell"])))
    divs = db.read_df(engine, select(func.coalesce(func.sum(db.portfolio_trades.c.pnl), 0).label("d"))
                      .where(db.portfolio_trades.c.portfolio_id == pid).where(db.portfolio_trades.c.side == "dividend"))
    ids = sorted({p["stock_id"] for p in positions} | {o["stock_id"] for o in orders} | set(tr["stock_id"]))
    names = _names(engine, ids)
    closes = _closes(engine, [p["stock_id"] for p in positions], day)
    equity = sum(s.equity for s in states)
    cash = sum(s.cash for s in states)
    for p in positions:
        p["name"] = names.get(p["stock_id"], "")
        d, c = closes.get(p["stock_id"], (None, None))
        p["close"], p["close_date"] = c, d
        p["value"] = None if c is None else p["shares"] * c
        p["weight"] = None if p["value"] is None or not equity else p["value"] / equity
        p["pnl"] = None if c is None or p["cost"] is None else (c - p["cost"]) * p["shares"]
        p["pnl_pct"] = None if c is None or not p["cost"] else c / p["cost"] - 1
    positions.sort(key=lambda p: -(p["value"] or 0))
    for o in orders:
        o["name"] = names.get(o["stock_id"], "")
    trades = _records(tr.drop(columns=["portfolio_id"]))
    for t in trades:
        t["name"] = names.get(t["stock_id"], "")
    return {"date": day, "equity": equity, "cash": cash, "positions": positions, "orders": orders, "trades": trades,
            "fees_total": float(totals["fees"].iloc[0] or 0), "trade_count": int(totals["n"].iloc[0] or 0),
            "dividends_total": float(divs["d"].iloc[0] or 0)}


def set_config(engine, main: str | None = None, capital: float | None = None) -> dict:
    """main：網站先顯示哪個配法。capital：改本金＝重新開始一輪（下次每天更新從那天收盤開始）。"""
    cfg = get_config(engine)
    if main is not None:
        if main not in sim.plans():
            raise ValueError("沒有這個配法")
        cfg["main"] = main
    if capital is not None:
        capital = round(float(capital))
        if not MIN_CAPITAL <= capital <= MAX_CAPITAL:
            raise ValueError(f"本金要在 {MIN_CAPITAL:,} 到 {MAX_CAPITAL:,} 元之間")
        cfg["capital"] = capital
        cfg["round"] = int(cfg["round"]) + 1
        cfg["requested_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.set_kv(engine, CONFIG_KEY, cfg)
    return cfg
