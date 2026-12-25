"""每天收盤後跑一次（GitHub Actions）：抓當天資料 → 寫進資料庫 → 算燈號、今天可以買的名單 → 更新模擬組合。

資料庫最後一天之後如果有漏掉的交易日（排程沒跑、當天失敗），會先照順序一天一天補抓補算。
某天資料不完整（上櫃行情或法人沒抓到、家數太少、用了 FinMind 備援）時，燈號照算，
但模擬帳戶和模擬組合先不往前跑（單留著），之後重抓補齊了再跑。

    python -m twswing.web.daily                      # 今天（台北時間）；今天已經完整跑過就直接結束
    python -m twswing.web.daily --force              # 今天，已經跑過也再跑一次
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
from twswing.sim.engine import FORWARD_FIXES, State, Trade, default_fixes
from twswing.sim.portfolios import CONFIG_PATH, Context, StrategyConfig, new_state, portfolio_defs, run_portfolio
from twswing.universe import is_common_stock
from twswing.sim.paper import actions_by_date, catch_up_days, daily_contexts, rule_reason
from twswing.web import db
from twswing.web import paper as paper_account
from twswing.web import push
from twswing.web.sources import (
    DayData, Http, fetch_exchange, fetch_finmind, incomplete_reasons, revenue_coverage, traded_elsewhere,
)
from twswing.web.trading_calendar import (
    expected_tw_day, fetch_tw_holidays, next_tw_day, plan_days, prev_tw_day, saved_holidays, session_day,
    tw_open,
)

TZ = ZoneInfo("Asia/Taipei")
KEEP_DAYS = 760  # 資料庫留多少天（日曆天）的日K：200 日均線 + 52 週高點都夠用
WINDOW_DAYS = 600  # 算訊號讀入多少天
MAX_STOCK_PICKS = 5
UNSURE = "交易所沒有這天的行情，還不確定是不是休市"  # 不完整的原因：之後幾天每次都再問，問清楚才算
RESULTS_PATH = Path(__file__).resolve().parents[3] / "results" / "backtest.json"
MARKET_DIR = Path(__file__).resolve().parents[3] / "data" / "market"


def today_taipei() -> str:
    return datetime.now(TZ).date().isoformat()


# ---------- 寫入當天資料 ----------

def latest_closes(engine, before: str) -> dict[str, tuple[str, float]]:
    """每檔在 before 之前最近一筆收盤：{代號: (日期, 收盤)}。"""
    p = db.prices
    sub = select(p.c.stock_id, func.max(p.c.date).label("d")).where(p.c.date < before).group_by(p.c.stock_id).subquery()
    stmt = select(p.c.stock_id, p.c.date, p.c.close).join(sub, (p.c.stock_id == sub.c.stock_id) & (p.c.date == sub.c.d))
    df = db.read_df(engine, stmt)
    return {sid: (str(d), float(c)) for sid, d, c in zip(df["stock_id"], df["date"], df["close"]) if pd.notna(c)}


def last_market_day(engine, before: str | None = None) -> str | None:
    """資料庫裡加權指數最後一天（給 before 就找那天之前的）。"""
    p = db.prices
    stmt = select(func.max(p.c.date).label("d")).where(p.c.stock_id == MARKET_ID)
    if before:
        stmt = stmt.where(p.c.date < before)
    d = db.read_df(engine, stmt)["d"].iloc[0]
    return None if d is None or pd.isna(d) else str(d)


def rows_on(engine, day: str | None) -> int | None:
    if not day:
        return None
    p = db.prices
    return int(db.read_df(engine, select(func.count().label("n")).select_from(p).where(p.c.date == day))["n"].iloc[0])


def liquid_ids(engine, day: str, n: int = 250) -> list[str]:
    since = (date.fromisoformat(day) - timedelta(days=40)).isoformat()
    p = db.prices
    stmt = (select(p.c.stock_id, func.avg(p.c.turnover).label("t")).where(p.c.date >= since)
            .group_by(p.c.stock_id).order_by(func.avg(p.c.turnover).desc()).limit(n))
    df = db.read_df(engine, stmt)
    return [s for s in df["stock_id"] if s not in (MARKET_ID, *ETF_IDS)]


def store_actions(engine, data: DayData) -> None:
    """除權息、減資、分割：同一檔同一天只留一筆。kind 是主鍵的一部分，只用 upsert 的話，第一次沒抓到除權息表記成
    reference、補抓後又記 dividend，兩筆都會留著，還原和模擬帳戶就算兩次。

    - 交易所或 FinMind 明列的（dividend、split…）取代那檔那天原本的
    - reference 是用參考價推的，那天已經有明列的就不存
    - 那天的資料都抓齊了，這次沒再推出來的 reference 拿掉（只限這次有行情的股票）"""
    ca = db.corporate_actions
    new = data.actions if data.actions.empty else data.actions.drop_duplicates(["stock_id", "date", "kind"], keep="last")
    rows = [] if new.empty else [{k: (None if pd.isna(v) else v) for k, v in r.items()}
                                 for r in new[[c.name for c in ca.columns]].to_dict("records")]
    key = lambda r: (r["stock_id"], r["date"])  # noqa: E731
    quoted = set(data.prices["stock_id"]) if data.source == "exchange" and not data.missing else set()
    with engine.begin() as conn:
        old = [dict(r) for r in conn.execute(
            select(ca).where(ca.c.date.in_({data.day, *(r["date"] for r in rows)}))).mappings()]
        listed_new = {key(r) for r in rows if r["kind"] != "reference"}
        listed = listed_new | {key(r) for r in old if r["kind"] != "reference"}
        inferred = {key(r) for r in rows if r["kind"] == "reference"}
        for r in old:
            if key(r) in listed_new or (r["kind"] == "reference" and (
                    key(r) in inferred or (r["date"] == data.day and r["stock_id"] in quoted))):
                conn.execute(ca.delete().where(ca.c.stock_id == r["stock_id"], ca.c.date == r["date"],
                                               ca.c.kind == r["kind"]))
        rows = [r for r in rows if r["kind"] != "reference" or key(r) not in listed]
        if rows:
            conn.execute(ca.insert(), rows)


def store_day(engine, data: DayData) -> None:
    db.upsert(engine, db.prices, data.prices)
    if not data.institutional.empty:
        db.upsert(engine, db.institutional, data.institutional)
    store_actions(engine, data)
    if not data.revenue.empty:
        db.upsert(engine, db.month_revenue, data.revenue)
    if not data.indices.empty:
        db.upsert(engine, db.index_daily, data.indices)
    if not data.stocks.empty:
        # 照交易所的更新名稱和市場（興櫃轉上市、上櫃轉上市、改名），普通股重新判斷；產業別留資料庫原本的。
        # 重跑舊日子只補沒有的股票，不能把後來的市場、名稱改回去
        newest = last_market_day(engine) == data.day
        have = db.read_df(engine, select(db.stocks)).set_index("stock_id").to_dict("index")
        rows = []
        for sid, name, market in data.stocks[["stock_id", "name", "market"]].itertuples(index=False):
            old = have.get(sid, {})
            if old and not newest:
                continue
            row = {"name": name or old.get("name"), "market": market}
            row["is_common"] = is_common_stock(sid, old.get("industry"), row["name"])
            if any(old.get(k) != v for k, v in row.items()):
                rows.append({"stock_id": sid, **row})
        db.upsert(engine, db.stocks, rows)


def fetch_day(engine, day: str, source: str = "auto", prev_day: str | None = None) -> DayData:
    """prev_day：上一個交易日。只有那天的收盤才拿來和參考價比（判斷除權息、減資）。"""
    prev = latest_closes(engine, day)
    if source in ("auto", "exchange"):
        try:
            data = fetch_exchange(day, prev, prev_day=prev_day)
            # 交易所正常回應但沒有行情（休市、颱風假、還沒公布）：照樣回空的，不改用 FinMind 逐檔抓
            # （以前會改抓 FinMind、把每小時額度用光，而且 source 不是 exchange，颱風假判斷永遠不會成立；12/23）
            return data
        except Exception as exc:  # noqa: BLE001
            if source == "exchange":
                raise
            print(f"交易所資料失敗，改用 FinMind：{exc}", flush=True)
    from twswing.data.finmind import BACKOFF_402_DAILY
    client = FinMindClient(os.environ.get("FINMIND_TOKEN"), backoff_402=BACKOFF_402_DAILY)
    ids = liquid_ids(engine, day)
    return fetch_finmind(day, ids, client, inst_ids=ids[:150])


# ---------- 漏跑保護：要跑哪幾天、哪天不完整 ----------

def get_incomplete(engine) -> dict[str, list[str]]:
    saved = db.get_kv(engine, "incomplete_days", {}) or {}
    return dict(saved.get("days") or {}) if isinstance(saved, dict) else {}


def tw_holidays(engine) -> set[str]:
    return saved_holidays(db.get_kv(engine, "tw_holidays", {}))


def mark_closed(engine, day: str) -> None:
    """過去的平日交易所說沒有行情（颱風假等休市日表上沒有的）：記成休市，算「上一個交易日」和過期提醒才對。"""
    saved = db.get_kv(engine, "tw_holidays", {}) or {}
    saved = saved if isinstance(saved, dict) else {}
    db.set_kv(engine, "tw_holidays", {**saved, "days": sorted(set(saved.get("days", [])) | {day})})


def unmark_closed(engine, day: str) -> None:
    """這天抓到行情了：之前記成休市是錯的，拿掉。"""
    saved = db.get_kv(engine, "tw_holidays", {}) or {}
    if isinstance(saved, dict) and day in saved.get("days", []):
        db.set_kv(engine, "tw_holidays", {**saved, "days": [d for d in saved["days"] if d != day]})


def other_source_open(day: str) -> bool | None:
    """證交所以外的來源說 day 有沒有開市（None＝問不到）。只問一次，問不到不空等。"""
    client = FinMindClient(os.environ.get("FINMIND_TOKEN"), backoff_402=(), sleep=lambda s: None)
    return traded_elsewhere(day, client)


def seen_empty_before(engine, day: str, today: str) -> bool:
    """這個平日在「今天以前」的某一次執行也抓到沒行情，才當休市。

    只抓到一次空的（交易所維護、暫時異常）不記：記錯成休市，下一天的「上一個交易日」就會算錯，
    參考價比對會把幾乎每檔都記成除權息。第一次只記下日期（當天晚上抓到空的就記），隔天再抓還是空的才算。"""
    seen = db.get_kv(engine, "empty_days", {}) or {}
    seen = seen if isinstance(seen, dict) else {}
    first = seen.get(day)
    if first is not None and first < today:
        return True
    if first is None:
        keep = {k: v for k, v in seen.items() if k >= (date.fromisoformat(today) - timedelta(days=30)).isoformat()}
        db.set_kv(engine, "empty_days", {**keep, day: today})
    return False


def already_done(engine, target: str) -> bool:
    """target 這天已經完整跑過（資料完整、後段都沒出錯、沒有等著補的日子）。"""
    last_run = db.get_kv(engine, "last_run", {}) or {}
    return last_run.get("date") == target and last_run.get("complete") is True and not get_incomplete(engine)


# ---------- 讀出計算用的資料 ----------

def panel_engine(engine, day: str, refetch_since: str | None = None):
    """有設 MIRROR_DB（本機 SQLite 路徑）就先同步鏡像、從鏡像讀，省 Neon 的傳輸量。"""
    path = os.environ.get("MIRROR_DB")
    if not path:
        return engine
    mirror = db.get_engine(f"sqlite:///{path}")
    since = (date.fromisoformat(day) - timedelta(days=KEEP_DAYS)).isoformat()
    db.sync_mirror(engine, mirror, since, refetch_since)
    return mirror


def load_panel(engine, day: str, refetch_since: str | None = None, window: int = WINDOW_DAYS):
    engine = panel_engine(engine, day, refetch_since)
    since = (date.fromisoformat(day) - timedelta(days=window)).isoformat()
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
        # pattern 存型態名稱（例如 pullback），首頁持股的出場提醒用它查那個型態的出場均線
        for k, c in enumerate(strat.candidate_details(i)[:n], start=1):
            sid = c["stock_id"]
            picks.append({"stock_id": sid, "kind": "stock", "pattern": c["pattern"], "rank": k,
                          "close": float(ctx.panel.raw_close[sid].iloc[i]), "stop": round(c["stop"], 2),
                          "reason": c["reason"]})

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


def all_candidates(ctx: Context, listed: set[str]) -> list[dict]:
    """這天照規則算出的全部個股候選（不管燈號、不截前幾檔）；listed＝網站上列出的那幾檔。"""
    if not (ctx.has_stocks and ctx.cfg.kept):
        return []
    i = len(ctx.panel.dates) - 1
    day = str(ctx.panel.dates[i])
    strat = ctx.stock_strategy(ctx.satellite_params())
    return [{"date": day, "stock_id": c["stock_id"], "rank": k, "pattern": c["pattern"],
             "close": float(ctx.panel.raw_close[c["stock_id"]].iloc[i]), "stop": round(float(c["stop"]), 2),
             "listed": c["stock_id"] in listed, "reason": c["reason"]}
            for k, c in enumerate(strat.candidate_details(i), start=1)]


def summary_text(light: str, row, target: str, picks: list[dict], stocks_follow_light: bool = True) -> str:
    stocks = [p for p in picks if p["kind"] == "stock"]
    if not stocks_follow_light:
        # 燈號只管 ETF，個股另外看自己的條件
        # 只寫規則的狀態，不寫 0050／00631L 要怎麼動（協調者裁定：不對真錢做買賣建議）
        px, ma = (row.get("taiex"), row.get("ma_long")) if row is not None else (None, None)
        dist = px / ma - 1 if px and ma else None
        # 規則要超過 200 日線上下 2% 才換，在中間時指數可能已經在線的另一邊：照實寫在哪一邊
        if dist is not None and ((target == "0050" and dist >= 0) or (target == "00631L" and dist < 0)):
            side, state = ("上", "保守") if dist >= 0 else ("下", "積極")
            return (f"加權指數在 200 日線{side} {abs(dist):.1%}，還沒超過 2%，"
                    f"ETF 換檔規則先維持{state}狀態（規則的做法是拿 {target}）。")
        if target == "0050":
            return "加權指數在 200 日線下，ETF 換檔規則是保守狀態（規則的做法是拿 0050）。"
        if target == "00631L":
            return "加權指數在 200 日線上，ETF 換檔規則是積極狀態（規則的做法是拿 00631L）。"
        return "加權指數在 200 日線附近，ETF 換檔規則維持原本的狀態。"
    if light == "red":
        return "加權指數轉弱（大盤紅燈），個股今天不列候選。"
    if light == "yellow":
        if stocks:
            return f"大盤普通，個股候選最多 {len(stocks)} 檔、每檔小量。"
        return "大盤普通，個股今天沒有候選。"
    return "大盤偏強，今天有個股候選。" if stocks else "大盤偏強，今天沒有符合條件的個股。"


# ---------- 模擬組合 ----------

def step_portfolios(engine, ctx: Context, day: str, ctx_for=None) -> None:
    """ctx_for(d)：「資料到 d 為止」的 Context；一次補好幾天時一天一天用那天的 Context 跑（第五輪 F4b，同 paper.step）。"""
    defs = portfolio_defs(ctx.cfg.stocks_follow_light)  # 第三輪移除的型態不在裡面：舊資料列留著，不再往前跑
    ids = {d.id for d in defs}
    existing = {r["id"]: r for r in db.read_df(engine, select(db.portfolios)).to_dict("records")}
    last = [r["updated_on"] for r in existing.values() if r["updated_on"] and r["id"] in ids]
    acts = db.read_df(engine, select(db.corporate_actions).where(db.corporate_actions.c.date > min(last or [day]))
                      .where(db.corporate_actions.c.date <= day))
    actions = actions_by_date(acts)
    days = catch_up_days(ctx, min(last) if last else None, day)
    daily = daily_contexts(lambda x: ctx if x == day else ctx_for(x)) if ctx_for is not None and len(days) > 1 else None
    for d in defs:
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
        if daily is not None:
            parts, trades = [], []
            for x in days:
                c, t = run_portfolio(d.id, daily(x), states, start=started, end=x, actions=actions)
                parts.append(c)
                trades += t
            curve = pd.concat([c for c in parts if len(c)]) if any(len(c) for c in parts) else pd.Series(dtype=float)
        else:
            curve, trades = run_portfolio(d.id, ctx, states, start=started, actions=actions)
        # 狀態、淨值、成交一起寫（同 paper.save_account）：分開寫的話，狀態存好、成交沒存就斷線，那天的成交會永遠少掉。
        # 上次更新之後的成交先刪再寫，同一段重跑不會重複
        since = row["updated_on"] if row is not None else None
        old = db.portfolio_trades.delete().where(db.portfolio_trades.c.portfolio_id == d.id)
        with engine.begin() as conn:
            paper_account._upsert(conn, engine, db.portfolios, [{
                "id": d.id, "name": d.name, "description": d.description, "started_on": started,
                "state": {"sleeves": [s.to_dict() for s in states]}, "updated_on": day,
            }])
            paper_account._upsert(conn, engine, db.portfolio_equity,
                                  [{"portfolio_id": d.id, "date": k, "equity": round(float(v), 2)}
                                   for k, v in curve.items()])
            conn.execute(old.where(db.portfolio_trades.c.date > since) if since else old)
            if trades:
                conn.execute(db.portfolio_trades.insert(), [
                    {"portfolio_id": d.id, "date": t.date, "stock_id": t.sid, "side": t.side, "shares": t.shares,
                     "price": round(t.price, 4), "reason": t.reason, "pnl": None if t.pnl is None else round(t.pnl),
                     "fee": round(t.fee)}
                    for t in trades])


# ---------- 手機推播（12/23） ----------

def _market_on(engine, day: str | None) -> dict | None:
    df = db.read_df(engine, select(db.market_daily).where(db.market_daily.c.date == day))
    if df.empty:
        return None
    row = df.iloc[0].to_dict()
    if isinstance(row.get("detail"), str):
        row["detail"] = json.loads(row["detail"])
    return row


def _adopt_told(engine) -> None:
    """還沒有「上次說過的」（剛上這個做法）：抓新資料之前，從資料庫存著的最後一天接起來，今天有變才說得出來。
    最後那天自己就有變、又還沒推過（那天沒收齊、沒送到），從它的前一天接。更早的變動不補。"""
    try:
        if db.get_kv(engine, push.TOLD_TW):
            return
        md = db.market_daily
        days = db.read_df(engine, select(md.c.date).order_by(md.c.date.desc()).limit(2))["date"]
        rows = [_market_on(engine, d) for d in days]
        if not rows:
            return
        base, old = rows[0], rows[-1]
        if (push.tw_changes(old, base) and push.subs(engine)
                and f"tw:{base['date']}" not in (db.get_kv(engine, push.SENT_KEY) or [])):
            base = old
        target = (base["detail"] or {}).get("etf_target") or (old["detail"] or {}).get("etf_target")
        db.set_kv(engine, push.TOLD_TW, {"date": base["date"], "light": base["light"], "etf_target": target})
    except Exception as err:  # noqa: BLE001
        print(f"推播的狀態沒接上：{err}", flush=True)


def _push(engine, pending: dict) -> None:
    """最新那天的燈號、ETF 規則和上次說過的不一樣就推播（資料沒收齊先不說）；推播失敗只印出來，不讓每日更新變紅。

    最新那天沒收齊：看最近一天「它和之前都處理完」的。平常那天早就說過了；某份資料一直抓不到、每天都不齊的時候，
    晚幾天也還說得到。資料庫裡一天都沒有的話（全新的網站）只記下現在的狀態，不推。"""
    try:
        newest = last_market_day(engine)
        day = newest if newest not in pending else last_market_day(engine, before=min(pending))
        market = _market_on(engine, day)
        told = db.get_kv(engine, push.TOLD_TW) or {}
        if market is None or (day != newest and told.get("date", "") >= day):
            return
        # 那天算不出 ETF 規則就留著上次的，之後才比得出有沒有變
        target = (market["detail"] or {}).get("etf_target") or told.get("etf_target")
        lines = push.tw_changes({"light": told["light"], "detail": {"etf_target": told.get("etf_target")}},
                                market) if told else []
        if lines:
            md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
            late = told["date"] < (last_market_day(engine, before=day) or "")  # 中間有幾天沒說到：寫清楚和哪天比
            lines = [f"{md(day)} 收盤（和 {md(told['date'])} 比）：" if late else f"{md(day)} 收盤：", *lines]
        r = push.tell(engine, push.TOLD_TW, {"date": day, "light": market["light"], "etf_target": target}, lines,
                      f"tw:{day}", "台股規則有變動")
        if r:
            print(f"推播：成功 {r['sent']}、失敗 {r['failed']}、移除 {r['removed']}", flush=True)
    except Exception as err:  # noqa: BLE001
        print(f"推播沒送出：{err}", flush=True)


# ---------- 主流程 ----------

def compute_and_store(engine, day: str, step_accounts: bool = True, errors: list[str] | None = None,
                      refetch_since: str | None = None) -> dict:
    """算燈號和買點；step_accounts=False（資料不完整）時模擬帳戶和模擬組合不往前跑。
    後段（組合、模擬帳戶）出錯只記下來（errors），不影響燈號和買點。"""
    errors = errors if errors is not None else []
    panel = load_panel(engine, day, refetch_since)
    if len(panel.dates) == 0 or str(panel.dates[-1]) != day:
        raise RuntimeError(f"資料庫沒有 {day} 的加權指數")
    cfg = StrategyConfig.load(CONFIG_PATH)
    # 第五輪（分析師程式審查第 3 點）：每天的個股候選和模擬帳戶（往前跑、E9 前瞻紀錄）用修正後的引擎 FORWARD_FIXES，
    # 網站「模擬組合」要跟 results/backtest.json 對得起來，用一般路徑的預設（現在是 LEGACY_FIXES；
    # 1 月換上新的回測結果時一起換，步驟見 docs/revalidate-2027-01.md）
    ctx = Context(panel, cfg, FORWARD_FIXES)
    pctx = ctx if default_fixes() == FORWARD_FIXES else Context(panel, cfg)
    # 模擬帳戶、模擬組合一次補好幾天時，每天用「資料到那天為止」重建的 Context（第五輪 F4b）；同一天的資料只讀一次
    panels = {day: panel}

    def panel_for(d: str):
        if d not in panels:
            panels[d] = load_panel(engine, d)
        return panels[d]
    ctx_for = daily_contexts(lambda d: ctx if d == day else Context(panel_for(d), cfg, FORWARD_FIXES))
    pctx_for = daily_contexts(lambda d: pctx if d == day else Context(panel_for(d), cfg, pctx.fixes))
    market, picks = build_today(ctx)
    db.upsert(engine, db.market_daily, [market])
    with engine.begin() as conn:
        conn.execute(db.picks.delete().where(db.picks.c.date == day))
    db.upsert(engine, db.picks, picks)
    try:  # 全部候選另外存（檢討訊號用），失敗不影響燈號和買點
        cands = all_candidates(ctx, {p["stock_id"] for p in picks if p["kind"] == "stock"})
        with engine.begin() as conn:
            conn.execute(db.candidates.delete().where(db.candidates.c.date == day))
        db.upsert(engine, db.candidates, cands)
    except Exception as err:  # noqa: BLE001
        print(f"全部候選沒存：{err}", flush=True)
    stocks = [p["stock_id"] for p in picks if p["kind"] == "stock"]
    rev_last = None if panel.revenue_high is None else str(panel.revenue_high.dropna(how="all").index.max())
    print(f"個股候選 {len(stocks)} 檔 {' '.join(stocks)}（月營收資料到 {rev_last}）", flush=True)
    if not step_accounts:
        print(f"{day} 資料不完整：模擬帳戶和模擬組合先不往前跑，單留著，補齊後再跑", flush=True)
        return market
    try:  # 模擬組合出錯不影響燈號、買點和模擬帳戶
        step_portfolios(engine, pctx, day, pctx_for)
        db.set_kv(engine, "portfolios_error", None)
    except Exception:  # noqa: BLE001
        print(f"模擬組合沒更新：{traceback.format_exc()}", flush=True)
        db.set_kv(engine, "portfolios_error", {"date": day, "error": _last_line()})
        errors.append(f"{day} 模擬組合沒更新：{_last_line()}")
    try:  # 模擬帳戶出錯不影響燈號、買點和模擬組合；錯誤記下來，網站會顯示
        # 選了過去的開始日要補算時，讀資料庫留著的全部日子：訊號用的 600 天，前 200 個交易日算不出 200 日線
        ctx_long = lambda: Context(load_panel(engine, day, window=KEEP_DAYS), cfg, FORWARD_FIXES)  # noqa: E731
        paper_account.step(engine, ctx, day, ctx_long=ctx_long, ctx_for=ctx_for)
        db.set_kv(engine, "paper_error", None)
    except Exception:  # noqa: BLE001
        print(f"模擬帳戶沒更新：{traceback.format_exc()}", flush=True)
        db.set_kv(engine, "paper_error", {"date": day, "error": _last_line()})
        errors.append(f"{day} 模擬帳戶沒更新：{_last_line()}")
    return market


def _last_line() -> str:
    """目前處理中的例外，最後一行（給網站顯示）。"""
    return traceback.format_exc(limit=1).strip().splitlines()[-1][:300]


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
    # 留一年多：前瞻檢查要從登記日起數交易日；明年的表出來後，今年的休市日證交所就查不到了
    keep = (today - timedelta(days=400)).isoformat()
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


def clear_error(engine) -> None:
    """這次好好跑完了（休市日、已經更新過也算）：之前那次失敗不用再提醒。"""
    if db.get_kv(engine, "last_error"):
        db.set_kv(engine, "last_error", None)


def update_attention(engine, holidays: set[str], http=None) -> None:
    """注意股、處置股名單（12/23）：抓資料庫最新那個交易日的。已經收齊就不重抓；抓不到不影響燈號和買點。

    每次執行都會看（包括今天已經更新過、或這次沒有新資料的時候），名單晚公布或第一次沒抓到才補得到。"""
    from twswing.web import attention
    day = last_market_day(engine)
    if not day:
        return
    try:
        print(attention.refresh(engine, http or Http(pause=1.0), day, next_tw_day(day, holidays)), flush=True)
    except Exception as err:  # noqa: BLE001
        print(f"注意股、處置股沒更新：{err}", flush=True)


def run(day: str | None = None, source: str = "auto", engine=None, force: bool = False, fetch=None,
        side_jobs: bool = True, now: datetime | None = None, elsewhere=None) -> int:
    """day 沒給＝今天（排程；過了午夜才跑到的還是算前一天，見 session_day）：已經完整跑過就直接結束。
    回傳 exit code：後段步驟有錯是 1（燈號等已存好）。

    fetch、side_jobs、now、elsewhere 給測試用：fetch 取代抓資料，side_jobs=False 不抓籌碼、不算儀表板，
    elsewhere 取代「再問別的來源那天有沒有開市」（給了 fetch、沒給 elsewhere 就當作別的來源也說沒有）。"""
    engine = engine or db.get_engine()
    db.init_db(engine)
    elsewhere = elsewhere or (other_source_open if fetch is None else lambda d: False)
    fetch = fetch or fetch_day
    manual = day is not None
    today = (now.astimezone(TZ).date().isoformat() if now else today_taipei())
    target = day or session_day(now)
    _adopt_told(engine)
    if not manual and not force and already_done(engine, target):
        print(f"{target} 已經完整更新過，這次不用再跑")
        clear_error(engine)
        if target == today:  # 剛才那次沒送到的，這次再送
            _push(engine, pending={})
        if side_jobs:
            update_attention(engine, tw_holidays(engine))
        return 0
    update_holidays(engine, date.fromisoformat(target))
    holidays = tw_holidays(engine)
    pending = get_incomplete(engine)
    days, dropped, notes = plan_days(last_market_day(engine), target, holidays, sorted(pending), manual or force)
    for d in dropped:
        pending.pop(d, None)
    for n in notes:
        print(n, flush=True)

    errors: list[str] = []
    done: list[tuple[str, DayData, dict]] = []
    if dropped:
        # 放棄重抓的那幾天先補算。同一份資料每天都少的話，後面永遠還有沒收齊的日子，只等「全部收齊」帳戶會一直停著
        upto = last_market_day(engine, before=min([*pending, *days], default=None))
        try:
            if upto:
                compute_and_store(engine, upto, errors=errors)
        except Exception:  # noqa: BLE001
            print(f"{upto} 補算失敗：{traceback.format_exc()}", flush=True)
            errors.append(f"{upto} 補算失敗：{_last_line()}")
    closed: list[str] = []  # 看起來是臨時休市，等後面的日子有行情（交易所是正常的）才記

    def confirm_closed() -> None:
        for c in closed:
            mark_closed(engine, c)
            holidays.add(c)
            pending.pop(c, None)
        closed.clear()
    no_market = False  # 交易所正常回應，但 target 這天沒有行情
    answered = True  # 交易所每次都有正常回應（沒有改用備援還抓到空的）
    for d in days:
        try:
            prev = prev_tw_day(d, holidays | set(closed))
            data = fetch(engine, d, source, prev)
        except Exception:  # noqa: BLE001 抓不到這天：前面已經算好的天數照存，新鮮度也照寫（12/22 卡住一小時被取消、什麼都沒存）
            print(f"{d} 抓資料失敗：{traceback.format_exc()}", flush=True)
            errors.append(f"{d} 抓資料失敗：{_last_line()}")
            break
        if data.empty:
            print(f"{d} 沒有交易資料（休市或還沒公布）：{'；'.join(data.notes)}", flush=True)
            no_market = data.source == "exchange" and d == target
            answered = answered and data.source == "exchange"
            # 當天晚上也要看（先記下日期）：隔天的行情存好以後就不會再回頭抓這天，等過去了才看就永遠記不到。
            # 用 session_day：過了午夜才跑到的還算同一個晚上，同一晚抓到兩次空的不算「隔天再抓」。
            # 資料庫已經有這天的行情（當天晚一點就抓到了）就不是休市
            night = session_day(now)
            if (data.source == "exchange" and d <= night and not rows_on(engine, d)
                    and (pending.get(d) == [UNSURE] or (d not in pending and seen_empty_before(engine, d, night)))):
                traded = elsewhere(d)
                if traded is False:  # 過去的平日、隔天再抓還是沒行情，別的來源也沒有：颱風假等臨時休市
                    closed.append(d)
                    if (last_market_day(engine) or "") > d:
                        confirm_closed()
                    continue
                pending[d] = [UNSURE]
                if traded and source == "auto":  # 有開市，只是證交所給空的：先用 FinMind 的，之後幾天再重抓
                    try:
                        data = fetch(engine, d, "finmind", prev)
                    except Exception:  # noqa: BLE001
                        print(f"{d} 改用 FinMind 也失敗：{traceback.format_exc()}", flush=True)
            elif d < target and d not in pending and not rows_on(engine, d):
                pending[d] = [UNSURE]  # 過去的平日第一次看到是空的：後面的行情一存就不會再回頭抓，先留著下次再問
            if data.empty:
                continue
        confirm_closed()
        if d in holidays:
            unmark_closed(engine, d)
            holidays.discard(d)
        reasons = incomplete_reasons(data, rows_on(engine, last_market_day(engine, before=d)))
        if prev in pending and (rows_on(engine, prev) or 0) < 0.9 * len(data.prices):
            # 減資、分割是和上一個交易日的收盤比出來的：上一天還沒補齊就比不出來，等它補好這天也要再抓一次
            reasons.append("上一個交易日的行情還沒補齊，減資、分割還沒比對")
        # 先標成沒收齊再寫：寫到一半斷掉的話，加權指數已經有這天，下次不會當成漏跑，要靠這個標記重抓
        pending[d] = ["寫到一半"]
        db.set_kv(engine, "incomplete_days", {"days": pending})
        try:
            store_day(engine, data)
        except Exception:  # noqa: BLE001 補舊的那天存不進去：留著下次再試，不擋今天的
            if d == target:
                raise
            print(f"{d} 沒存成功：{traceback.format_exc()}", flush=True)
            errors.append(f"{d} 沒存成功：{_last_line()}")
            continue
        if reasons:
            pending[d] = reasons
            notes.append(f"{d} 資料不完整：{'、'.join(reasons)}")
        else:
            pending.pop(d, None)
        hold = sorted(x for x in pending if x <= d)
        market = compute_and_store(engine, d, step_accounts=not hold, errors=errors, refetch_since=days[0])
        # 算完（本機那份也同步了）才寫收齊：中途斷掉的話下次再抓一次，不然本機會一直留著重抓以前的數字
        db.set_kv(engine, "incomplete_days", {"days": pending})
        if hold and not reasons:
            notes.append(f"{d}：{'、'.join(hold)} 資料還沒補齊，模擬帳戶和模擬組合先不往前跑")
        done.append((d, data, market))
        print(f"{d}：{market['light']} 分數 {market['score']}，資料來源 {data.source}，{len(data.prices)} 檔", flush=True)
    db.set_kv(engine, "incomplete_days", {"days": pending})

    if days and not (done and done[-1][0] == target):  # 保險流程看這個：no_data＝交易所有回應、沒有行情，和抓失敗分開
        db.set_kv(engine, "last_check", {"date": target, "status": "no_data" if no_market else "failed", "notes": notes})
    if not done:
        if not days:
            print(f"{target} 不是交易日，資料到 {last_market_day(engine)}", flush=True)
        save_freshness(engine, holidays, pending, notes, errors, now)
        if answered and not errors:
            clear_error(engine)
        if target == today:  # 前一晚過了午夜才算好的，今天沒有新資料也要說
            _push(engine, pending)
        if side_jobs:
            update_attention(engine, holidays)
        return 1 if errors else 0

    day, data, market = done[-1]
    newest = last_market_day(engine)  # 補跑舊日子時比 day 新：首頁、儀表板和 last_run 留在最新那天，不退回去
    # 只推最新、資料完整的那天（補跑舊日子、重算不推；過了午夜才跑到的也不推，免得半夜響，下次白天再說）
    if day == newest and (manual or target == today):
        _push(engine, pending)
    dashboard_date = None
    if side_jobs:
        update_attention(engine, holidays)
        try:  # ETF 成分透視用的已發行股數（證交所公開資料）；抓不到就用上次的，不影響燈號和買點
            from twswing.web import etfthrough
            print(etfthrough.update(engine, Http(pause=1.0)), flush=True)
        except Exception:  # noqa: BLE001
            print(f"已發行股數沒抓到：{traceback.format_exc()}", flush=True)
        try:  # 融資融券、借券晚上才公布，這裡先補前幾天的；當天的由 22:40 那次補上
            from twswing.web import chips
            for n in chips.update(engine, chips.trading_days(engine, max(5, len(done) + 1), day), Http(pause=2.0),
                                  verbose=False):
                print(f"籌碼：{n}", flush=True)
            chips.prune(engine, (date.fromisoformat(day) - timedelta(days=chips.KEEP_DAYS)).isoformat())
        except Exception:  # noqa: BLE001 籌碼只給人看，壞了不影響燈號和買點
            print(f"籌碼沒抓到：{traceback.format_exc()}", flush=True)
            errors.append(f"籌碼沒抓到：{_last_line()}")
        try:  # 市場儀表板只是給人看的，算失敗不影響燈號和買點
            from twswing.web import dashboard
            dash = dashboard.build_and_store(engine, newest) or {}
            dashboard_date = dash.get("date")
            errors += dashboard.part_errors(dash)
        except Exception:  # noqa: BLE001
            print(f"市場儀表板沒算出來：{traceback.format_exc()}", flush=True)
            errors.append(f"市場儀表板沒算出來：{_last_line()}")
    try:
        db.prune(engine, (date.fromisoformat(day) - timedelta(days=KEEP_DAYS)).isoformat())
        publish_backtest(engine)
    except Exception:  # noqa: BLE001
        print(f"清舊資料或回測結果沒更新：{traceback.format_exc()}", flush=True)
        errors.append(f"清舊資料或回測結果沒更新：{_last_line()}")
    # 休市日那次把最新那個交易日補好，也算全部跑完
    reached = day == target or (day == newest and not tw_open(date.fromisoformat(target), holidays))
    all_notes = [*notes, *data.notes, *errors]
    last_run = {"date": day, "source": data.source, "notes": all_notes,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rows": len(data.prices),
                "days": [d for d, _, _ in done], "errors": errors, "incomplete_days": sorted(pending),
                "complete": reached and not pending and not errors}
    save_freshness(engine, holidays, pending, all_notes, errors, now, last_run if day == newest else None,
                   dashboard_date)
    last_run["complete"] = reached and not pending and not errors
    if day == newest:
        db.set_kv(engine, "last_run", last_run)
    elif not errors:
        clear_error(engine)
    if errors:
        print("後段步驟有錯（燈號和買點已更新）：\n" + "\n".join(errors), flush=True)
        return 1
    return 0


# ---------- 資料新鮮度 ----------

def _scalar(engine, stmt):
    v = db.read_df(engine, stmt).iloc[0, 0]
    return None if v is None or pd.isna(v) else v


def _latest_rows(engine, table) -> dict | None:
    """表裡最新一天和那天的筆數。"""
    d = _scalar(engine, select(func.max(table.c.date)))
    if d is None:
        return None
    return {"date": str(d), "rows": int(_scalar(engine, select(func.count()).select_from(table)
                                                  .where(table.c.date == d)) or 0)}


def _latest_days(engine, table) -> dict | None:
    """表裡最新一天和累積了幾天。"""
    d = _scalar(engine, select(func.max(table.c.date)))
    if d is None:
        return None
    return {"date": str(d), "days": int(_scalar(engine, select(func.count(func.distinct(table.c.date)))) or 0)}


def common_listed(engine, day: str | None) -> int | None:
    """那天有成交的上市櫃普通股家數：月營收「應該要有幾家公布」的分母。"""
    if not day:
        return None
    try:
        ids = set(db.read_df(engine, select(db.prices.c.stock_id).where(db.prices.c.date == day))["stock_id"].astype(str))
        st = db.read_df(engine, select(db.stocks.c.stock_id, db.stocks.c.name, db.stocks.c.market, db.stocks.c.industry))
    except Exception:  # noqa: BLE001
        return None
    n = sum(1 for r in st.itertuples(index=False) if str(r.stock_id) in ids and r.market in ("twse", "tpex")
            and is_common_stock(str(r.stock_id), r.industry, r.name))
    return n or None


def _taipei_date(now: datetime | None) -> str:
    return (now.astimezone(TZ) if now else datetime.now(TZ)).date().isoformat()


def build_freshness(engine, holidays: set[str], pending: dict, notes: list[str], last_run: dict | None = None,
                    dashboard_date: str | None = None, now: datetime | None = None) -> dict:
    """每個資料集的最新日期和覆蓋，存在 kv "freshness"，網站用來顯示「資料停在哪天」。"""
    mr = db.month_revenue
    rev = db.read_df(engine, select(mr.c.revenue_year, mr.c.revenue_month, func.count().label("n"))
                     .group_by(mr.c.revenue_year, mr.c.revenue_month))
    counts = {(int(r.revenue_year), int(r.revenue_month)): int(r.n) for r in rev.itertuples(index=False)
              if pd.notna(r.revenue_year) and pd.notna(r.revenue_month)}
    prices = None
    day = last_market_day(engine)
    if day:
        prices = {"date": day, "rows": rows_on(engine, day)}
    if dashboard_date is None:
        old = db.get_kv(engine, "freshness", {}) or {}
        dashboard_date = ((old.get("datasets") or {}).get("dashboard") or {}).get("date")
    us = _scalar(engine, select(func.max(db.us_daily.c.date)))
    lr = last_run or db.get_kv(engine, "last_run", {}) or {}
    expected = expected_tw_day(holidays, now)
    return {
        "expected": expected,
        "complete": prices is not None and prices["date"] not in pending and prices["date"] >= expected,
        "incomplete_days": sorted(pending),
        "last_run": {k: lr.get(k) for k in ("date", "at", "source", "rows", "complete")} if lr else None,
        "notes": list(notes),
        "datasets": {
            "prices": prices,
            "institutional": _latest_rows(engine, db.institutional),
            "revenue": revenue_coverage(counts, common_listed(engine, day), _taipei_date(now)),
            "credit": _latest_days(engine, db.credit),
            "chips": _latest_days(engine, db.market_chips),
            "dashboard": {"date": dashboard_date} if dashboard_date else None,
            "us": {"date": str(us)} if us else None,
        },
    }


def save_freshness(engine, holidays, pending, notes, errors, now=None, last_run=None, dashboard_date=None) -> None:
    try:
        db.set_kv(engine, "freshness", build_freshness(engine, holidays, pending, notes, last_run, dashboard_date, now))
    except Exception:  # noqa: BLE001 新鮮度只給人看，算失敗不影響其他
        print(f"資料新鮮度沒算出來：{traceback.format_exc()}", flush=True)
        errors.append(f"資料新鮮度沒算出來：{_last_line()}")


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
    ap.add_argument("--force", action="store_true", help="今天已經完整跑過也再跑一次")
    args = ap.parse_args(argv)
    errors: list[str] = []
    try:
        if args.bootstrap is not None:
            bootstrap(args.bootstrap or None)
            engine = db.get_engine()
            last = db.read_df(engine, select(func.max(db.prices.c.date).label("d"))
                              .where(db.prices.c.stock_id == MARKET_ID))["d"].iloc[0]
            compute_and_store(engine, last, errors=errors)
            return 1 if errors else 0
        if args.recompute:
            engine = db.get_engine()
            db.init_db(engine)
            day = args.date or db.read_df(engine, select(func.max(db.prices.c.date).label("d"))
                                          .where(db.prices.c.stock_id == MARKET_ID))["d"].iloc[0]
            if not day:
                print("資料庫還是空的：先跑一次「每日更新」並勾「第一次建資料庫」")
                return 0
            hold = [d for d in get_incomplete(engine) if d <= day]  # 還沒收齊：和每天更新一樣，帳戶先不往前跑
            print(compute_and_store(engine, day, step_accounts=not hold, errors=errors))
            return 1 if errors else 0
        return run(args.date, args.source, force=args.force)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        record_error("last_error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
