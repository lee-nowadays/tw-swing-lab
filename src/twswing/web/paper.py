"""模擬帳戶的資料庫存取：每天更新時往前跑一天（daily.py 呼叫 step），網站讀出來（api.py 呼叫 view）。

帳戶存在原本模擬組合的三張表（portfolios、portfolio_equity、portfolio_trades），id 是「paper{第幾輪}_{配法}」，
「策略回測」頁的模擬組合不會列出它們。拿掉的配法（例如 seventy）舊帳戶留在資料庫，step 和 view 只看現在的配法，所以略過。設定（本金、網站先顯示哪個配法、第幾輪）存在 kv 的 paper_config。
改本金就是重新開始一輪：舊的紀錄留著，新一輪在下次每天更新時從那天收盤開始。

帳戶狀態（portfolios.state）除了各份資金的持股，還存：
- skipped：最近 30 筆沒成交的單（日期、股票、原因），網站 detail.skipped 顯示
- config_hash：跑這一天用的帳本指紋（策略設定指紋＋模擬帳戶成本 PAPER_COSTS＋引擎修正開關的短 hash，sim.ledger_fingerprint），
  config_history 記每次換指紋的日期和組成（換策略設定、換成本（N2）、換引擎（F1／F2／F6）都會多一筆）
帳戶狀態、淨值、成交在同一個 transaction 寫入；同一天重跑不會重複寫成交。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy import delete, func, select

from twswing.analysis.panel import MARKET_ID
from twswing.sim import paper as sim
from twswing.sim.engine import State
from twswing.sim.portfolios import Context
from twswing.sitenames import display_name, label
from twswing.status import PLAN_EXPERIMENT, REMOVED_PLANS, experiment
from twswing.web import db

CONFIG_KEY = "paper_config"
PREFIX = "paper"
MIN_CAPITAL, MAX_CAPITAL = 100_000, 100_000_000
# 自己選開始日期（使用者 12/22）：最早只能到資料庫有足夠歷史的那天（200 日線要先有 200 個交易日）
EARLIEST_START = "2025-10-01"
MA_DAYS = 200
SKIPPED_KEEP = sim.SKIPPED_KEEP  # 帳戶狀態裡留最近幾筆沒成交的單
ledger_state = sim.ledger_state  # 帳本欄位（計算在 sim/paper.py，本機沒有 sqlalchemy 也測得到）


def default_config() -> dict:
    return {"capital": sim.DEFAULT_CAPITAL, "main": sim.DEFAULT_MAIN, "round": 1}


def get_config(engine) -> dict:
    cfg = default_config()
    cfg.update(db.get_kv(engine, CONFIG_KEY, {}) or {})
    if cfg.get("main") not in sim.plans():  # 先顯示的配法已經拿掉了（例如七成跟規則、三成 0050）：改回預設
        cfg["main"] = sim.DEFAULT_MAIN
    return cfg


def earliest_start(engine) -> str:
    """開始日期最早能選哪天。資料庫只留 760 天，最舊的日子每天往前移：第 200 個交易日比 EARLIEST_START 晚就用它。"""
    p = db.prices.c
    df = db.read_df(engine, select(p.date).where(p.stock_id == MARKET_ID).order_by(p.date).offset(MA_DAYS - 1).limit(1))
    return max(EARLIEST_START, str(df["date"].iloc[0])) if len(df) else EARLIEST_START


def account_id(rnd: int, plan_id: str) -> str:
    return f"{PREFIX}{rnd}_{plan_id}"


def is_paper(pid: str) -> bool:
    return pid.startswith(PREFIX)


def _state(row: dict) -> dict:
    s = row["state"]
    return s if isinstance(s, dict) else json.loads(s)


# ---------- 每天更新 ----------

def step(engine, ctx: Context, day: str, ctx_for=None, ctx_long=None) -> list[str]:
    """每個配法往前跑到 day（還沒開始的就從 day 收盤開始）。回傳一行行摘要給 log 看。

    ctx_for(d)：回傳「資料到 d 為止」的 Context。一次要補好幾天時（例如前面有資料不完整的日子被擋住），
    一天一天用那天的 Context 往前跑（第五輪 F4b）；沒給又要補好幾天、期間有除權息就報錯，不會默默算錯。
    ctx_long()：回傳歷史長一點、資料也到 day 的 Context，只給「選了過去的開始日」一次補算用（要補算才會呼叫）。
    ctx 只有最近 600 天，前 200 個交易日沒有 200 日線，規則會一律當成跌破。"""
    cfg = get_config(engine)
    rnd, capital = int(cfg["round"]), float(cfg["capital"])
    ids = {account_id(rnd, k): p for k, p in sim.plans(ctx.cfg.core_weight).items()}
    rows = {r["id"]: r for r in db.read_df(engine, select(db.portfolios).where(db.portfolios.c.id.in_(list(ids))))
            .to_dict("records")}
    # 上次更新到哪天看 updated_on（跟 daily.step_portfolios 一樣）。帳戶狀態最上層沒有 last_date（last_date 在每個 sleeve
    # 裡），57f7308 以前讀 _state(r).get("last_date") 永遠是 None：since 變成 day，除權息查詢是 date > day 且 ≤ day，
    # **每天**都查不到（不只補跑）：帳戶持股遇到除權息日一律沒處理（股利沒入帳、分割減資沒調股數、停損沒還原）；
    # 補跑好幾天時也不會逐日重建（F4b 失效）。改了以後每個除權息日都會處理（tests/test_paper_web 的除息測試）
    last_dates = [r["updated_on"] for r in rows.values()]
    since = min([d for d in last_dates if d] or [day])
    acts = db.read_df(engine, select(db.corporate_actions).where(db.corporate_actions.c.date > since)
                      .where(db.corporate_actions.c.date <= day))
    # 新的一輪有選開始日期（使用者 12/22）：新帳戶從那天（或之後第一個交易日）開始重算到 day，
    # 那段期間的除權息也要一起讀（上面那段只讀到 since 之後）
    want = cfg.get("start_on")
    if want and day < want and not rows:  # 網站落後、正在補前面的日子：還沒到選的那天，先不開帳戶
        print(f"模擬帳戶：{day} 還沒到選的開始日 {want}，先不開", flush=True)
        return []
    first_day, long = day, ctx
    if want and want < day and len(rows) < len(ids):
        long = ctx_long() if ctx_long is not None else ctx
        dates = [str(d) for d in long.book.dates]
        # 選好以後資料庫最舊的日子可能又往前移了：從算得出 200 日線的第一天開始
        first = max(want, dates[MA_DAYS - 1]) if len(dates) >= MA_DAYS else want
        first_day = next((d for d in dates if d >= first), day)
        if first_day < since:
            more = db.read_df(engine, select(db.corporate_actions).where(db.corporate_actions.c.date > first_day)
                              .where(db.corporate_actions.c.date <= since))
            acts = pd.concat([more, acts], ignore_index=True)
    actions = sim.actions_by_date(acts)
    days = sim.catch_up_days(ctx, since if any(last_dates) else None, day)
    daily = None
    if ctx_for is not None and len(days) > 1:
        daily = sim.daily_contexts(lambda d: ctx if d == day else ctx_for(d))
    notes = []
    # 帳本指紋＝策略設定＋PAPER_COSTS＋ctx.fixes（必改 2）：換成本或引擎那天，config_history 自動多一筆
    fp, parts = sim.ledger_fingerprint(ctx), sim.ledger_parts(ctx)
    for pid, plan in ids.items():
        row = rows.get(pid)
        prev: dict = {}
        if row is None:
            states, started = sim.new_states(plan, capital), first_day
        else:
            if row["updated_on"] and row["updated_on"] >= day:
                continue
            prev = _state(row)
            states = [State.from_dict(s) for s in prev["sleeves"]]
            started = row["started_on"]
        skipped: list[dict] = []
        backfill = None
        if row is None and first_day < day:
            # 開新一輪選了過去的開始日（12/23 修）：開始日～今天一次補算。一天一天重建資料要讀幾百次完整資料庫，
            # 所以這段照回測的做法用今天的還原價（股利算在股價裡）、不另外處理除權息；今天以後每天照實際價格往前跑。
            curve, trades = sim.run_account(plan, long, states, start=first_day, end=day, actions=None, skipped=skipped)
            backfill = {"from": first_day, "to": day}
        elif daily is not None:
            curve, trades = sim.run_account_daily(plan, daily, states, days, start=started, actions=actions,
                                                  skipped=skipped)
        else:
            curve, trades = sim.run_account(plan, ctx, states, start=started, end=day, actions=actions, skipped=skipped)
        # 指紋換了時 from 記這次補跑的第一天（不是最後一天）：新成本和新引擎從那天就用了（第二次審查建議 1）
        switch = sim.ledger_switch_day(row["updated_on"] if row is not None else None, days, day)
        extra = ledger_state(prev, skipped, fp, switch, parts)
        if backfill:
            extra["backfill"] = backfill
        elif prev.get("backfill"):
            extra["backfill"] = prev["backfill"]
        save_account(engine, pid, plan, states, started, day, curve, trades, capital, rnd, extra=extra,
                     since=row["updated_on"] if row is not None else None)
        eq = float(curve.iloc[-1]) if len(curve) else capital
        notes.append(f"模擬帳戶 {plan.name}：{eq:,.0f}（{len(trades)} 筆成交，明天開盤 {sum(len(s.pending) for s in states)} 張單）")
    for n in notes:
        print(n, flush=True)
    return notes


def _upsert(conn, engine, table, rows: list[dict]) -> None:
    """和 db.upsert 一樣，但用呼叫端的連線（才能和其他寫入放在同一個 transaction）。"""
    if not rows:
        return
    pk = [c.name for c in table.primary_key.columns]
    for i in range(0, len(rows), 2000):
        part = rows[i:i + 2000]
        stmt = db._insert(engine, table).values(part)
        update = {c: stmt.excluded[c] for c in part[0] if c not in pk}
        conn.execute(stmt.on_conflict_do_update(index_elements=pk, set_=update) if update
                     else stmt.on_conflict_do_nothing(index_elements=pk))


def save_account(engine, pid: str, plan, states: list[State], started: str, day: str, curve, trades,
                 capital: float, rnd: int, extra: dict | None = None, since: str | None = None) -> None:
    """帳戶狀態、淨值、成交一起寫（同一個 transaction，中途失敗就全部不寫，updated_on 不會往前）。

    since：上次更新到哪天。這次的成交都在 since 之後，先刪掉這個帳戶 since 之後的成交再寫，
    所以同一段重跑不會重複。"""
    state = {"sleeves": [s.to_dict() for s in states], "plan": plan.id, "capital": capital, "round": rnd,
             **(extra or {})}
    with engine.begin() as conn:
        _upsert(conn, engine, db.portfolios, [{
            "id": pid, "name": plan.name, "description": plan.description, "started_on": started,
            "state": state, "updated_on": day,
        }])
        _upsert(conn, engine, db.portfolio_equity,
                [{"portfolio_id": pid, "date": k, "equity": round(float(v), 2)} for k, v in curve.items()])
        old = delete(db.portfolio_trades).where(db.portfolio_trades.c.portfolio_id == pid)
        if since:
            old = old.where(db.portfolio_trades.c.date > since)
        conn.execute(old)
        if trades:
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
            "id": key, **label(key, plan.name), "description": plan.description, "benchmark": key == sim.BENCHMARK,
            # 模擬實驗的登記日和到期日（七成跟規則＋個股＝核心加衛星）；拿掉的配法留成它旁邊的對照線
            "experiment": experiment(PLAN_EXPERIMENT.get(key, "")),
            "reference_plans": [k for k, v in REMOVED_PLANS.items() if v == PLAN_EXPERIMENT.get(key)],
            "reference_names": {k: display_name(k) for k, v in REMOVED_PLANS.items() if v == PLAN_EXPERIMENT.get(key)},
            "started_on": row["started_on"] if row else None, "updated_on": row["updated_on"] if row else None,
            "capital": capital, "equity": float(s["equity"].iloc[-1]) if len(s) else None,
            "return": float(s["equity"].iloc[-1] / capital - 1) if len(s) else None,
            "curve": [{"date": d, "equity": round(float(v))} for d, v in zip(s["date"], s["equity"])],
        })
    updated = [r["updated_on"] for r in rows.values() if r.get("updated_on")]
    out = {"config": {"capital": cfg["capital"], "main": cfg["main"], "round": rnd,
                      "restart_pending": bool(cfg.get("requested_at")) and not rows, "start_on": cfg.get("start_on"),
                      "earliest_start": earliest_start(engine)},
           "data_date": max(updated) if updated else None,  # 帳戶最新用到的收盤日
           "accounts": accounts, "detail": {}}
    for pid, key in ids.items():
        row = rows.get(pid)
        if row is None:
            continue
        out["detail"][key] = detail(engine, pid, plans[key], row, trade_limit)
    # 持股和現金比例一樣的帳戶（例如規則拿 0050 時，一半一半和一直拿 0050 一樣），網站可以合併顯示
    by = {k: None for k in ids.values()}
    for k, d in out["detail"].items():
        by[k] = sim.weights(d["positions"], d["cash"], d.get("orders"))
    same = sim.same_as(by)
    for a in accounts:
        a["same_as"] = same.get(a["id"])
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
    skipped = list(reversed(st.get("skipped", [])))  # 新的在前
    ids = sorted({p["stock_id"] for p in positions} | {o["stock_id"] for o in orders} | set(tr["stock_id"])
                 | {x["stock_id"] for x in skipped})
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
    for x in skipped:
        x["name"] = names.get(x["stock_id"], "")
    return {"date": day, "equity": equity, "cash": cash, "positions": positions, "orders": orders, "trades": trades,
            "fees_total": float(totals["fees"].iloc[0] or 0), "trade_count": int(totals["n"].iloc[0] or 0),
            "dividends_total": float(divs["d"].iloc[0] or 0), "skipped": skipped,
            "config_hash": st.get("config_hash")}


def set_config(engine, main: str | None = None, capital: float | None = None, start_on: str | None = None,
               today: str | None = None) -> dict:
    """main：網站先顯示哪個配法。capital／start_on：重新開始一輪。

    start_on 空白＝下次每天更新從那天收盤開始；填過去的日子＝下次每天更新從那天開始照規則重算到最新。"""
    cfg = get_config(engine)
    if start_on is not None or capital is not None:
        cfg.pop("start_on", None)
    if start_on:
        try:
            date.fromisoformat(start_on)
        except ValueError as err:
            raise ValueError("開始日期要像 2026-01-05 這樣寫") from err
        today = today or datetime.now(timezone.utc).date().isoformat()
        earliest = earliest_start(engine)
        if not earliest <= start_on <= today:
            raise ValueError(f"開始日期要在 {earliest} 到今天之間（再早的資料不夠算 200 日線）")
        cfg["start_on"] = start_on
        if capital is None:
            capital = cfg["capital"]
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
