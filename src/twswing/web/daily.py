"""每天收盤後跑一次（GitHub Actions）：抓當天資料 → 寫進資料庫 → 算燈號、今天可以買的名單 → 更新 10 組模擬組合。

    python -m twswing.web.daily                      # 今天（台北時間）
    python -m twswing.web.daily --date 2026-12-16     # 指定日期（補跑）
    python -m twswing.web.daily --bootstrap data/twswing.sqlite   # 第一次：從完整資料庫搬近兩年的資料進去

需要環境變數 DATABASE_URL；FINMIND_TOKEN 只有交易所資料抓不到時才用。
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import func, select

from twswing.analysis.panel import ETF_IDS, MARKET_ID, build_panel
from twswing.analysis.patterns import PATTERNS
from twswing.analysis.regime import LIGHT_TEXT
from twswing.data.finmind import FinMindClient
from twswing.sim.engine import State, Trade
from twswing.sim.portfolios import CONFIG_PATH, Context, StrategyConfig, new_state, portfolio_defs, run_portfolio
from twswing.universe import is_common_stock
from twswing.sim.paper import actions_by_date, rule_reason
from twswing.web import db
from twswing.web import paper as paper_account
from twswing.web.sources import DayData, Http, fetch_exchange, fetch_finmind
from twswing.web.trading_calendar import fetch_tw_holidays

TZ = ZoneInfo("Asia/Taipei")
KEEP_DAYS = 760  # 資料庫留多少天（日曆天）的日K：200 日均線 + 52 週高點都夠用
WINDOW_DAYS = 600  # 算訊號讀入多少天
MAX_STOCK_PICKS = 5
RESULTS_PATH = Path(__file__).resolve().parents[3] / "results" / "backtest.json"
MARKET_DIR = Path(__file__).resolve().parents[3] / "data" / "market"


def today_taipei() -> str:
    return datetime.now(TZ).date().isoformat()


# ---------- 寫入當天資料 ----------

def latest_closes(engine, before: str) -> dict[str, float]:
    p = db.prices
    sub = select(p.c.stock_id, func.max(p.c.date).label("d")).where(p.c.date < before).group_by(p.c.stock_id).subquery()
    stmt = select(p.c.stock_id, p.c.close).join(sub, (p.c.stock_id == sub.c.stock_id) & (p.c.date == sub.c.d))
    df = db.read_df(engine, stmt)
    return dict(zip(df["stock_id"], df["close"]))


def liquid_ids(engine, day: str, n: int = 250) -> list[str]:
    since = (date.fromisoformat(day) - timedelta(days=40)).isoformat()
    p = db.prices
    stmt = (select(p.c.stock_id, func.avg(p.c.turnover).label("t")).where(p.c.date >= since)
            .group_by(p.c.stock_id).order_by(func.avg(p.c.turnover).desc()).limit(n))
    df = db.read_df(engine, stmt)
    return [s for s in df["stock_id"] if s not in (MARKET_ID, *ETF_IDS)]


def store_day(engine, data: DayData) -> None:
    db.upsert(engine, db.prices, data.prices)
    if not data.institutional.empty:
        db.upsert(engine, db.institutional, data.institutional)
    if not data.actions.empty:
        db.upsert(engine, db.corporate_actions, data.actions)
    if not data.revenue.empty:
        db.upsert(engine, db.month_revenue, data.revenue)
    if not data.indices.empty:
        db.upsert(engine, db.index_daily, data.indices)
    if not data.stocks.empty:
        info = data.stocks.copy()
        info["is_common"] = [is_common_stock(s, None, n) for s, n in zip(info["stock_id"], info["name"])]
        info["industry"] = None
        existing = set(db.read_df(engine, select(db.stocks.c.stock_id))["stock_id"])
        # 已有的股票保留原本的產業別等資訊，只補新股票
        db.upsert(engine, db.stocks, info[~info["stock_id"].isin(existing)])


def fetch_day(engine, day: str, source: str = "auto") -> DayData:
    prev = latest_closes(engine, day)
    if source in ("auto", "exchange"):
        try:
            data = fetch_exchange(day, prev)
            if not data.empty or source == "exchange":
                return data
        except Exception as exc:  # noqa: BLE001
            if source == "exchange":
                raise
            print(f"交易所資料失敗，改用 FinMind：{exc}", flush=True)
    client = FinMindClient(os.environ.get("FINMIND_TOKEN"))
    ids = liquid_ids(engine, day)
    return fetch_finmind(day, ids, client, inst_ids=ids[:150])


# ---------- 讀出計算用的資料 ----------

def panel_engine(engine, day: str):
    """有設 MIRROR_DB（本機 SQLite 路徑）就先同步鏡像、從鏡像讀，省 Neon 的傳輸量。"""
    path = os.environ.get("MIRROR_DB")
    if not path:
        return engine
    mirror = db.get_engine(f"sqlite:///{path}")
    since = (date.fromisoformat(day) - timedelta(days=KEEP_DAYS)).isoformat()
    db.sync_mirror(engine, mirror, since)
    return mirror


def load_panel(engine, day: str):
    engine = panel_engine(engine, day)
    since = (date.fromisoformat(day) - timedelta(days=WINDOW_DAYS)).isoformat()
    q = lambda t: db.read_df(engine, select(t).where(t.c.date >= since).where(t.c.date <= day))  # noqa: E731
    prices = q(db.prices)
    actions = db.read_df(engine, select(db.corporate_actions).where(db.corporate_actions.c.date <= day))
    inst = q(db.institutional)
    rev_since = (date.fromisoformat(day) - timedelta(days=800)).isoformat()
    revenue = db.read_df(engine, select(db.month_revenue).where(db.month_revenue.c.date >= rev_since))
    stocks = db.read_df(engine, select(db.stocks))
    return build_panel(prices, actions, inst if not inst.empty else None, revenue if not revenue.empty else None, stocks)


# ---------- 今天的結論 ----------

def etf_reason(ctx: Context, i: int) -> str:
    return rule_reason(ctx, i)


def build_today(ctx: Context) -> tuple[dict, list[dict]]:
    i = len(ctx.panel.dates) - 1
    day = str(ctx.panel.dates[i])
    row = ctx.regime.iloc[i]
    rule = ctx.cfg.etf_rule
    target = ctx.etf_targets.iloc[i]
    light = row["light"]
    picks: list[dict] = []

    if light != "red" and target:
        close = float(ctx.panel.raw_close[target].iloc[i]) if target in ctx.panel.raw_close else None
        picks.append({"stock_id": target, "kind": "etf", "pattern": "etf", "rank": 0, "close": close, "stop": None,
                      "reason": f"ETF 新買點：{etf_reason(ctx, i)}。跌破就換{'0050' if rule.off == '0050' else '現金'}"})
    follow = ctx.cfg.stocks_follow_light
    if (light != "red" or not follow) and ctx.has_stocks and ctx.cfg.kept and row["stock_exposure"] > 0:
        strat = ctx.stock_strategy(ctx.satellite_params())
        n = max(1, int(MAX_STOCK_PICKS * row["stock_exposure"])) if (light == "yellow" and follow) else MAX_STOCK_PICKS
        for k, (sid, stop, reason) in enumerate(strat.candidates(i)[:n], start=1):
            picks.append({"stock_id": sid, "kind": "stock", "pattern": reason, "rank": k,
                          "close": float(ctx.panel.raw_close[sid].iloc[i]), "stop": round(stop, 2), "reason": reason})

    detail = {k: (None if pd.isna(row.get(k)) else round(float(row[k]), 2))
              for k in ("taiex", "ma_long", "ma_mid", "trend", "breadth", "uptrend", "breadth_momentum")
              if k in row.index}
    detail.update({
        "etf_target": target or None,
        "etf_rule": rule.describe(),
        "light_text": LIGHT_TEXT[light],
        "summary": summary_text(light, row, target, picks, ctx.cfg.stocks_follow_light),
        "stocks_follow_light": ctx.cfg.stocks_follow_light,
        "patterns_kept": ctx.cfg.kept,
        "patterns_kept_names": [PATTERNS[k][1] for k in ctx.cfg.kept if k in PATTERNS],
    })
    market = {"date": day, "light": light, "score": round(float(row["score"]), 1),
              "exposure": round(float(row["exposure"]), 2), "stock_exposure": float(row["stock_exposure"]),
              "etf_on": bool(row["etf_on"]), "detail": detail}
    for p in picks:
        p["date"] = day
    return market, picks


def summary_text(light: str, row, target: str, picks: list[dict], stocks_follow_light: bool = True) -> str:
    stocks = [p for p in picks if p["kind"] == "stock"]
    if not stocks_follow_light:
        # 燈號只管 ETF，個股另外看自己的條件
        if target == "0050":
            return "加權指數在 200 日線下，核心 ETF 拿 0050；手上的 00631L 照規則換成 0050。"
        if target == "00631L":
            return "加權指數在 200 日線上，核心 ETF 拿 00631L；手上的 0050 照規則換成 00631L。"
        return "加權指數在 200 日線附近，核心 ETF 照舊。"
    if light == "red":
        return "加權指數轉弱，今天不要新買。手上的 00631L 照規則換成 0050。"
    if light == "yellow":
        if stocks:
            return f"大盤普通，ETF 可以買，個股最多 {len(stocks)} 檔、每檔小量。"
        return "大盤普通，ETF 可以買，個股今天先不要。"
    return f"大盤偏強，ETF 和個股都可以買。" if stocks else "大盤偏強，ETF 可以買；今天沒有符合條件的個股。"


# ---------- 模擬組合 ----------

def step_portfolios(engine, ctx: Context, day: str) -> None:
    existing = {r["id"]: r for r in db.read_df(engine, select(db.portfolios)).to_dict("records")}
    last = [r["updated_on"] for r in existing.values() if r["updated_on"] and not paper_account.is_paper(r["id"])]
    acts = db.read_df(engine, select(db.corporate_actions).where(db.corporate_actions.c.date > min(last or [day]))
                      .where(db.corporate_actions.c.date <= day))
    actions = actions_by_date(acts)
    for d in portfolio_defs():
        if d.needs_stocks and not ctx.has_stocks:
            continue
        row = existing.get(d.id)
        if row is None:
            states = new_state(d.id, ctx)
            started = day
        else:
            raw = row["state"] if isinstance(row["state"], dict) else json.loads(row["state"])
            states = [State.from_dict(s) for s in raw["sleeves"]]
            started = row["started_on"]
            if row["updated_on"] and row["updated_on"] >= day:
                continue
        curve, trades = run_portfolio(d.id, ctx, states, start=started, actions=actions)
        db.upsert(engine, db.portfolios, [{
            "id": d.id, "name": d.name, "description": d.description, "started_on": started,
            "state": {"sleeves": [s.to_dict() for s in states]}, "updated_on": day,
        }])
        db.upsert(engine, db.portfolio_equity,
                  [{"portfolio_id": d.id, "date": k, "equity": round(float(v), 2)} for k, v in curve.items()])
        if trades:
            with engine.begin() as conn:
                conn.execute(db.portfolio_trades.insert(), [
                    {"portfolio_id": d.id, "date": t.date, "stock_id": t.sid, "side": t.side, "shares": t.shares,
                     "price": round(t.price, 4), "reason": t.reason, "pnl": None if t.pnl is None else round(t.pnl),
                     "fee": round(t.fee)}
                    for t in trades])


# ---------- 主流程 ----------

def compute_and_store(engine, day: str) -> dict:
    panel = load_panel(engine, day)
    if len(panel.dates) == 0 or str(panel.dates[-1]) != day:
        raise RuntimeError(f"資料庫沒有 {day} 的加權指數")
    ctx = Context(panel, StrategyConfig.load(CONFIG_PATH))
    market, picks = build_today(ctx)
    db.upsert(engine, db.market_daily, [market])
    with engine.begin() as conn:
        conn.execute(db.picks.delete().where(db.picks.c.date == day))
    db.upsert(engine, db.picks, picks)
    stocks = [p["stock_id"] for p in picks if p["kind"] == "stock"]
    rev_last = None if panel.revenue_high is None else str(panel.revenue_high.dropna(how="all").index.max())
    print(f"個股候選 {len(stocks)} 檔 {' '.join(stocks)}（月營收資料到 {rev_last}）", flush=True)
    step_portfolios(engine, ctx, day)
    try:  # 模擬帳戶出錯不影響燈號、買點和 10 組模擬組合；錯誤記下來，網站會顯示
        paper_account.step(engine, ctx, day)
        db.set_kv(engine, "paper_error", None)
    except Exception:  # noqa: BLE001
        print(f"模擬帳戶沒更新：{traceback.format_exc()}", flush=True)
        db.set_kv(engine, "paper_error", {"date": day, "error": traceback.format_exc(limit=1).strip().splitlines()[-1][:300]})
    return market


def publish_backtest(engine) -> None:
    if RESULTS_PATH.exists():
        db.set_kv(engine, "backtest", json.loads(RESULTS_PATH.read_text(encoding="utf-8")))


def update_holidays(engine, today: date, http=None) -> None:
    """台股休市日存進資料庫，網站用來判斷資料有沒有過期、下一個交易日是哪天。抓不到就沿用舊的。"""
    saved = db.get_kv(engine, "tw_holidays", {}) or {}
    fetched = saved.get("fetched")
    if fetched and (today - date.fromisoformat(fetched)).days < 7:
        return  # 一週抓一次就夠
    days, notes = fetch_tw_holidays(http or Http(pause=1.0), today)
    for n in notes:
        print(n, flush=True)
    if not days:
        return
    keep = (today - timedelta(days=60)).isoformat()
    old = {d for d in saved.get("days", []) if d >= keep}
    db.set_kv(engine, "tw_holidays", {"days": sorted(old | days), "fetched": today.isoformat()})


def record_error(key: str) -> None:
    """更新失敗時記下來，網站才會顯示「上次更新失敗」。資料庫本身連不上就只能靠 GitHub 的失敗通知。"""
    try:
        engine = db.get_engine()
        db.init_db(engine)
        db.set_kv(engine, key, {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "error": traceback.format_exc(limit=1).strip().splitlines()[-1][:300]})
    except Exception:  # noqa: BLE001
        pass


def run(day: str | None = None, source: str = "auto", engine=None) -> int:
    engine = engine or db.get_engine()
    db.init_db(engine)
    day = day or today_taipei()
    update_holidays(engine, date.fromisoformat(day))
    data = fetch_day(engine, day, source)
    if data.empty:
        print(f"{day} 沒有交易資料（休市或還沒公布）：{'；'.join(data.notes)}")
        db.set_kv(engine, "last_check", {"date": day, "status": "no_data", "notes": data.notes})
        return 0
    store_day(engine, data)
    market = compute_and_store(engine, day)
    try:  # 融資融券、借券晚上才公布，這裡先補前幾天的；當天的由 22:40 那次補上
        from twswing.web import chips
        for n in chips.update(engine, chips.trading_days(engine, 5, day), Http(pause=2.0), verbose=False):
            print(f"籌碼：{n}", flush=True)
        chips.prune(engine, (date.fromisoformat(day) - timedelta(days=chips.KEEP_DAYS)).isoformat())
    except Exception:  # noqa: BLE001 籌碼只給人看，壞了不影響燈號和買點
        print(f"籌碼沒抓到：{traceback.format_exc()}", flush=True)
    try:  # 市場儀表板只是給人看的，算失敗不影響燈號和買點
        from twswing.web import dashboard
        dashboard.build_and_store(engine, day)
    except Exception as exc:  # noqa: BLE001
        data.notes.append(f"市場儀表板沒算出來：{exc}")
        print(f"市場儀表板沒算出來：{traceback.format_exc()}", flush=True)
    db.prune(engine, (date.fromisoformat(day) - timedelta(days=KEEP_DAYS)).isoformat())
    publish_backtest(engine)
    db.set_kv(engine, "last_run", {"date": day, "source": data.source, "notes": data.notes,
                                   "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                   "rows": len(data.prices)})
    print(f"{day}：{market['light']} 分數 {market['score']}，資料來源 {data.source}，{len(data.prices)} 檔")
    return 0


def bootstrap(sqlite_path: str | None, engine=None, until: str | None = None) -> None:
    """第一次建資料庫：從完整資料庫（或只用 data/market 的 CSV）搬近兩年的資料，再補算最近一天。"""
    engine = engine or db.get_engine()
    db.init_db(engine)
    until = until or today_taipei()
    since = (date.fromisoformat(until) - timedelta(days=KEEP_DAYS)).isoformat()
    if sqlite_path:
        conn = sqlite3.connect(sqlite_path)
        q = lambda sql, *a: pd.read_sql_query(sql, conn, params=a)  # noqa: E731
        stocks = q("SELECT stock_id, name, market, industry FROM stocks")
        stocks["is_common"] = [is_common_stock(r.stock_id, r.industry, r.name) and r.market != "emerging"
                               for r in stocks.itertuples(index=False)]
        db.upsert(engine, db.stocks, stocks)
        for table, sql in (
            ("prices", "SELECT stock_id, date, open, high, low, close, volume, turnover FROM prices WHERE date >= ?"),
            ("institutional", "SELECT stock_id, date, foreign_net, trust_net, dealer_net FROM institutional WHERE date >= ?"),
            ("corporate_actions", "SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions WHERE date >= ?"),
        ):
            df = q(sql, since)
            print(f"{table}：{len(df)} 筆", flush=True)
            db.upsert(engine, db.DATA_TABLES[table], df)
        rev = q("SELECT stock_id, date, revenue_year, revenue_month, revenue FROM month_revenue WHERE date >= ?",
                (date.fromisoformat(since) - timedelta(days=400)).isoformat())
        db.upsert(engine, db.month_revenue, rev)
        conn.close()
    # 00631L（完整資料庫沒有）與加權、0050 用 data/market 的 CSV 補上
    mp = pd.read_csv(MARKET_DIR / "prices.csv", dtype={"stock_id": str})
    have = set(db.read_df(engine, select(db.prices.c.stock_id).distinct())["stock_id"])
    db.upsert(engine, db.prices, mp[(mp["date"] >= since) & ~mp["stock_id"].isin(have)])
    ma = pd.read_csv(MARKET_DIR / "corporate_actions.csv", dtype={"stock_id": str})
    db.upsert(engine, db.corporate_actions, ma[ma["date"] >= since])
    db.upsert(engine, db.stocks, [{"stock_id": "0050", "name": "元大台灣50", "market": "twse", "industry": "ETF",
                                   "is_common": False},
                                  {"stock_id": "00631L", "name": "元大台灣50正2", "market": "twse", "industry": "ETF",
                                   "is_common": False}])
    last = db.read_df(engine, select(func.max(db.prices.c.date).label("d")).where(db.prices.c.stock_id == MARKET_ID))
    publish_backtest(engine)
    print(f"搬好了，資料到 {last['d'].iloc[0]}", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="每天收盤後更新網站資料")
    ap.add_argument("--date")
    ap.add_argument("--source", default="auto", choices=["auto", "exchange", "finmind"])
    ap.add_argument("--bootstrap", nargs="?", const="", help="第一次建資料庫；後面接完整資料庫路徑（可省略）")
    ap.add_argument("--recompute", action="store_true", help="不抓資料，只用資料庫裡的資料重算最後一天")
    args = ap.parse_args(argv)
    try:
        if args.bootstrap is not None:
            bootstrap(args.bootstrap or None)
            engine = db.get_engine()
            last = db.read_df(engine, select(func.max(db.prices.c.date).label("d"))
                              .where(db.prices.c.stock_id == MARKET_ID))["d"].iloc[0]
            compute_and_store(engine, last)
            return 0
        if args.recompute:
            engine = db.get_engine()
            db.init_db(engine)
            day = args.date or db.read_df(engine, select(func.max(db.prices.c.date).label("d"))
                                          .where(db.prices.c.stock_id == MARKET_ID))["d"].iloc[0]
            if not day:
                print("資料庫還是空的：先跑一次「每日更新」並勾「第一次建資料庫」")
                return 0
            print(compute_and_store(engine, day))
            return 0
        return run(args.date, args.source)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        record_error("last_error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
