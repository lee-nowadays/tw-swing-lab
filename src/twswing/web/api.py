"""網站後端（FastAPI，放 Render）。只讀每天算好的結果，另外讓你維護自己的持倉。

    uvicorn twswing.web.api:app --reload

環境變數：
- DATABASE_URL：Neon 的連線字串
- API_KEY：前端（Cloudflare Pages）轉送請求時帶的密碼；沒設就不檢查（只在自己電腦測試時，Render 上沒設會全部擋掉）
"""

from __future__ import annotations

import hmac
import json
import math
import os
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, delete, func, select, update

from twswing.analysis.etf import rule_id
from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import PATTERNS
from twswing.sim.portfolios import portfolio_defs, with_drawdown
from twswing import forwardsite, siteinfo
from twswing.sitenames import chart_signals, display_name, label
from twswing.status import PLAN_EXPERIMENT
from twswing.status import (
    EXPERIMENTS, REMOVED_PATTERN_PARAMS, REMOVED_PATTERNS, REMOVED_REFERENCE,
    is_removed_pattern, normalize_pattern_status, portfolio_status,
)
from twswing.sim.engine import Costs
from twswing.web import db
from twswing.web import paper as paper_account
from twswing.web import attention
from twswing.web import daygain
from twswing.web import ledger
from twswing.web import money
from twswing.web import overnight, overnight_ai
from twswing.web import push
from twswing.web import us_pages, us_paper
from twswing.web import split_order, splits
from twswing.web import look, voice
from twswing.web.trading_calendar import (
    TAIPEI, expected_tw_day, expected_us_day, next_tw_day, saved_holidays, tw_days_between, upcoming,
    us_holidays_around,
)
from twswing.web.us_daily import QQQ_FAMILY

CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "strategy.json"

US_BACKTEST_PATH = Path(__file__).resolve().parents[3] / "results" / "us_backtest.json"

app = FastAPI(title="tw-swing-lab", docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(","),
                   allow_methods=["*"], allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=2000)  # 選股表一包幾百 KB，壓縮後小很多

_engine = None
_engine_lock = threading.Lock()


def engine():
    global _engine
    if (tx := voice.IN_TX.get()) is not None:  # 用講的記一筆：試算和寫入都在它自己的交易裡叫下面的函式（voice.py）
        return tx
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                # 建表、補欄位成功了才留下來用；第一次連不上的話，下一個請求會再試
                e = db.get_engine()
                db.init_db(e)
                _engine = e
    return _engine


def check_key(x_api_key: str | None = Header(default=None)):
    expected = os.environ.get("API_KEY")
    if not expected and os.environ.get("RENDER"):
        # 在 Render 上一定要有 API_KEY，忘了設就整個擋掉，不讓外人直接讀
        raise HTTPException(503, "伺服器還沒設定 API_KEY")
    if expected and not (x_api_key and hmac.compare_digest(x_api_key, expected)):
        raise HTTPException(401, "需要 API key")


app.include_router(voice.router, dependencies=[Depends(check_key)])
app.include_router(look.router, dependencies=[Depends(check_key)])


def records(df: pd.DataFrame) -> list[dict]:
    return df.astype(object).where(df.notna(), None).to_dict("records")


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------- 今天 ----------

def site_state(data_date: str | None, expected: str | None) -> tuple[dict | None, dict]:
    """資料暫停公告和第 1 題的狀態：這裡只讀設定檔，怎麼組在 siteinfo.site_state（有測試）。"""
    return siteinfo.site_state(siteinfo.load_json(siteinfo.NOTICE_PATH), siteinfo.load_json(siteinfo.ANSWERS_PATH),
                               data_date, expected)


def site_texts() -> dict | None:
    """代定事項的網站文字（config/site_notice.json 的 decisions）。"""
    return siteinfo.site_texts(siteinfo.load_json(siteinfo.NOTICE_PATH))


def experiment(key: str) -> dict | None:
    """模擬實驗的登記日和到期日：照 config/forward_windows.json（B1：新高突破、核心加衛星 12 個月），
    不用 status.experiment（status.py 是登記過的檔，還寫 6 個月）。"""
    return forwardsite.experiment(key, forwardsite.load())


# 「我的錢」台股配法的顯示名稱（現況 half；其他是已拿掉、之前選了的人才看得到）
PLAN_NAMES = {k: display_name(k) for k in ("half", "seventy", "all", "stocks")}

# 個股不看燈號時，燈號只管 ETF
# 0050／00631L 不寫「可以買」（協調者裁定：網站不對真錢做買賣建議），只寫大盤強弱
ETF_LIGHT_TEXT = {"green": "大盤偏強", "yellow": "大盤普通", "red": "大盤轉弱"}


@app.get("/api/today", dependencies=[Depends(check_key)])
def today():
    e = engine()
    md = db.read_df(e, select(db.market_daily).order_by(db.market_daily.c.date.desc()).limit(1))
    holidays = tw_holidays(e)
    bt = db.get_kv(e, "backtest", {}) or {}
    if md.empty:
        notice, q1 = site_state(None, expected_tw_day(holidays))
        return {"ready": False, "message": "還沒有資料：每天收盤後的更新還沒跑過", "us": us_today(e),
                "alerts": holding_alerts(e, None, q1["mode"]), "holding_rules": holding_rules(e, None),
                "calendar": calendar_info(holidays),
                "notice": notice, "q1": q1, "q1_mode": q1["mode"], "sources": siteinfo.number_sources(bt),
                "plan_names": PLAN_NAMES, "decisions": site_texts(), "etf_rule": siteinfo.etf_rule_state(None, None)}
    m = records(md)[0]
    day = m["date"]
    notice, q1 = site_state(day, expected_tw_day(holidays))
    p = db.read_df(e, select(db.picks, db.stocks.c.name).select_from(
        db.picks.outerjoin(db.stocks, db.picks.c.stock_id == db.stocks.c.stock_id)
    ).where(db.picks.c.date == day).order_by(db.picks.c.rank))
    last_run = db.get_kv(e, "last_run", {})
    return {
        "ready": True,
        "date": day,
        "light": m["light"],
        # 不用 regime.LIGHT_TEXT（「可以買」「今天不要買」）：網站不對真錢做買賣建議，只寫大盤強弱
        "light_text": ETF_LIGHT_TEXT.get(m["light"], ""),
        "score": m["score"],
        "exposure": m["exposure"],
        "summary": (m["detail"] or {}).get("summary", ""),
        # detail 裡每晚存的 light_text 還是「今天不要買」那組字，沒有人用，不送出去
        "detail": {k: v for k, v in (m["detail"] or {}).items() if k != "light_text"},
        "picks": with_attention(e, records(p if m["light"] != "red" else p[p["kind"] == "stock"]), day),
        "alerts": holding_alerts(e, m, q1["mode"]),
        # 第七輪第二批：你登記的持股（個股、美股、QQQ／QLD／TQQQ）只顯示規則現在的狀態，不出買賣提醒
        "holding_rules": holding_rules(e, m),
        "updated_at": last_run.get("at"),
        "expected": expected_tw_day(holidays),
        "stale": day < expected_tw_day(holidays),
        "health": run_health(last_run, db.get_kv(e, "last_error", None)),
        "core": core_info(e, day, (m["detail"] or {}).get("etf_target")),
        "calendar": calendar_info(holidays),
        "us": us_today(e),
        "patterns": pattern_list(bt),
        # 第七輪：資料暫停公告、第 1 題、三套數字的來源、代定事項的文字、ETF 換檔規則的狀態（只是資訊）
        "notice": notice,
        "q1": q1,
        "q1_mode": q1["mode"],
        "sources": siteinfo.number_sources(bt),
        "plan_names": PLAN_NAMES,
        "decisions": site_texts(),
        "etf_rule": siteinfo.etf_rule_state((m["detail"] or {}).get("etf_target"), day),
    }


def pattern_list(bt: dict) -> list[dict]:
    """回測裡每個還在算的個股型態的狀態：live＝實際下單、paper＝模擬實驗（附登記日、到期日）。
    第三輪移除的型態不列；舊的回測結果（live／watch／out，或沒有 status 就照 kept）換成現在的四種，
    換完是 removed 的也不列。"""
    out = []
    for k, v in (bt.get("patterns") or {}).items():
        status = normalize_pattern_status(k, v.get("status"), v.get("kept", False))
        if status == "removed":
            continue
        out.append({"key": k, **label(k, v.get("name")), "status": status,
                    "status_reasons": v.get("status_reasons") or [], "experiment": experiment(k)})
    return out


# ---------- 資料新鮮度 ----------

DATASETS = ("prices", "institutional", "revenue", "credit", "chips", "dashboard", "us")


@app.get("/api/freshness", dependencies=[Depends(check_key)])
def freshness():
    """每日更新最後算好的各資料集最新日期（kv "freshness"）；「應該要有哪天」照現在時間重算。"""
    e = engine()
    out = db.get_kv(e, "freshness", None) or {"complete": None, "incomplete_days": [], "last_run": None, "notes": [],
                                              "datasets": {}}
    out["datasets"] = {k: (out.get("datasets") or {}).get(k) for k in DATASETS}
    out["expected"] = expected_tw_day(tw_holidays(e))
    prices = out["datasets"]["prices"]
    out["stale"] = prices is None or prices["date"] < out["expected"]
    # complete 是上次更新時算的：之後整天沒跑，它還會是 True（12/24：缺一天卻顯示完整）。這裡照現在時間重看。
    # missing_days＝整天都沒進來的交易日；incomplete_days＝有進來但沒收齊的，意思不同，分開放。
    out["missing_days"] = tw_days_between(prices["date"], out["expected"], tw_holidays(e)) if prices else []
    if out["stale"]:
        out["complete"] = False
        if out["missing_days"]:
            out["notes"] = [f"{'、'.join(out['missing_days'])} 的資料還沒進來", *(out.get("notes") or [])]
    out["notice"], _ = site_state(prices["date"] if prices else None, out["expected"])
    return out


def tw_holidays(e) -> set[str]:
    return saved_holidays(db.get_kv(e, "tw_holidays", {}))


def calendar_info(holidays: set[str]) -> dict:
    """前端算「下一個能下單的日子」用：過去兩個月到未來幾個月的台股、美股休市日。台股抓不到時 tw_known 是 False。
    要帶過去的：前端從資料那天往後數，剛過的休市日不在表上就會被當成下一個交易日（12/26 會寫成 12/25 開盤）。"""
    today_ = datetime.now(TAIPEI).date()
    start = today_ - timedelta(days=60)
    # 證交所通常 12 月才公布明年的休市日；只有今年的資料算不完整
    known = any(d.startswith(str(today_.year)) for d in holidays)
    return {"tw_holidays": upcoming(holidays, start, 180), "tw_known": known,
            "us_holidays": upcoming(us_holidays_around(start), start, 180)}


def run_health(last_run: dict, last_error: dict | None) -> dict:
    """上次更新之後有沒有失敗過，和這次更新裡沒抓到的部分（月營收、法人、除權息等）。"""
    last_run = last_run or {}
    failed = bool(last_error and last_error.get("at") and last_error["at"] > (last_run.get("at") or ""))
    return {"failed_at": last_error["at"] if failed else None, "notes": last_run.get("notes") or []}


def peak_0050(e, day: str) -> dict | None:
    """0050 收盤最高的那天（資料庫裡有的日子；分割還原，除息不還原）。資產頁的風險線從這裡往下算。"""
    from twswing.data.adjust import adjust_prices
    p = db.read_df(e, select(db.prices).where(db.prices.c.stock_id == "0050").where(db.prices.c.date <= day).order_by(db.prices.c.date))
    if p.empty:
        return None
    ca = db.corporate_actions.c
    p = adjust_prices(p, db.read_df(e, select(db.corporate_actions).where(ca.stock_id == "0050").where(ca.kind != "dividend")
                                    .where(ca.date <= day)))  # 還沒到的分割不能先算
    p = p[p["adj_close"].between(0, 1e6, inclusive="neither")]  # 缺收盤、事件價錯成 0 的不算，不讓整個今天頁讀不到
    if p.empty:
        return None
    top = p.loc[p["adj_close"].idxmax()]
    return {"price": round(float(top["adj_close"]), 2), "date": top["date"]}


def core_info(e, day: str, target: str | None) -> dict:
    """核心 ETF：現在應該拿哪一檔、兩檔當天的實際收盤價（算股數用，分割後也對），
    最近 30 個交易日換了幾次（來回換就是在界線附近打轉），和規則的指紋。"""
    px = db.read_df(e, select(db.prices.c.stock_id, db.prices.c.close).where(db.prices.c.date == day)
                    .where(db.prices.c.stock_id.in_(["0050", "00631L"])))
    hist = db.read_df(e, select(db.market_daily.c.date, db.market_daily.c.detail)
                      .order_by(db.market_daily.c.date.desc()).limit(31)).iloc[::-1]
    switches, prev = [], None
    for r in hist.itertuples(index=False):
        d = json.loads(r.detail) if isinstance(r.detail, str) else (r.detail or {})
        t = d.get("etf_target")
        if prev is not None and t and t != prev:
            switches.append({"date": r.date, "to": t})
        prev = t or prev
    try:
        rule = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["etf_rule"]
    except (OSError, KeyError, ValueError):
        rule = None
    return {"target": target or None, "prices": {r.stock_id: float(r.close) for r in px.itertuples(index=False)},
            "peak": peak_0050(e, day), "switches_30d": switches, "rule": rule, "rule_id": rule_id(rule) if rule else None}


def us_latest(e) -> dict | None:
    md = db.read_df(e, select(db.us_daily).order_by(db.us_daily.c.date.desc()).limit(1))
    if md.empty:
        return None
    m = records(md)[0]
    if isinstance(m["detail"], str):
        m["detail"] = json.loads(m["detail"])
    return m


def us_today(e) -> dict | None:
    """美股燈號（QQQ 對 200 日線）。美股的表還沒建或出錯時回 None，不影響台股。"""
    try:
        m = us_latest(e)
    except Exception:  # noqa: BLE001
        return None
    if m is None:
        return None
    d = m["detail"] or {}
    last_run = db.get_kv(e, "us_last_run", {}) or {}
    # 摘要不用資料庫存的舊句子（「下一個美股交易日買進 QQQ」），改成規則的狀態（siteinfo.us_rule_state）
    rule = siteinfo.us_rule_state(bool(m["on"]), d.get("dist"), d.get("band") or 0.01, bool(d.get("changed")))
    return {"date": m["date"], "on": bool(m["on"]), "exposure": m["exposure"], "summary": rule["line"], "rule": rule,
            "detail": d, "expected": expected_us_day(), "stale": m["date"] < expected_us_day(),
            "health": run_health(last_run, db.get_kv(e, "us_last_error", None)), "updated_at": last_run.get("at")}


# ---------- 持倉 ----------

class HoldingIn(BaseModel):
    stock_id: str = Field(min_length=1, max_length=16)
    shares: int = Field(gt=0)
    cost: float | None = Field(default=None, ge=0)
    bought_on: str | None = None
    stop: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=500)

    def normalized(self) -> dict:
        d = self.model_dump()
        d["stock_id"] = d["stock_id"].strip().upper()  # 台股也要：00631l 會變成另一檔、沒有價格
        return d


class NewHoldingIn(HoldingIn):
    bought: bool = False  # 剛買的（「買了」），不是把券商原本就有的登記進來

    def normalized(self) -> dict:
        d = super().normalized()
        del d["bought"]
        return d


def recent_bars(e, stock_ids: list[str], days: int = 120) -> pd.DataFrame:
    if not stock_ids:
        return pd.DataFrame(), pd.DataFrame()
    since = (date.today() - timedelta(days=days * 2)).isoformat()
    ids = list(set(stock_ids) | {"TAIEX"})
    prices = db.read_df(e, select(db.prices).where(db.prices.c.stock_id.in_(ids)).where(db.prices.c.date >= since))
    actions = db.read_df(e, select(db.corporate_actions).where(db.corporate_actions.c.stock_id.in_(ids)))
    return prices, actions


def holding_alerts(e, market: dict | None = None, q1: str = "wait") -> list[dict]:
    """以前的「該賣」提醒。協調者裁定（12/21，第二批擴大）：網站不對你的真錢做任何買賣建議，
    0050／00631L、QQQ／QLD／TQQQ、台股和美股個股都不出賣出提醒，一律回空清單（欄位留著，舊前端不會壞）。
    規則現在的狀態改由 holding_rules 帶。"""
    return []


def holding_rules(e, market: dict | None = None) -> list[dict]:
    """你登記的每一檔持股，規則現在的狀態（只是資訊）：個股看停損價和出場均線、QQQ／QLD／TQQQ 看 QQQ 200 日線。
    0050／00631L 不在這裡（看 etf_rule）。讀不到資料的那一邊就略過，不影響其他。"""
    h = read_holdings(e)
    if h.empty:
        return []
    us = h["stock_id"].map(db.is_us)
    try:
        us_rows = us_holding_rules(e, h[us])
    except Exception:  # noqa: BLE001
        us_rows = []
    try:
        tw_rows = tw_holding_rules(e, h[~us])
    except Exception:  # noqa: BLE001
        tw_rows = []
    return tw_rows + us_rows


def tw_holding_rules(e, h: pd.DataFrame) -> list[dict]:
    if h.empty:
        return []
    h = h[~h["stock_id"].astype(str).str.upper().isin(siteinfo.REAL_MONEY_ETFS)]  # 0050／00631L 看 etf_rule
    if h.empty:
        return []
    prices, actions = recent_bars(e, list(h["stock_id"]))
    if prices.empty or "TAIEX" not in set(prices["stock_id"]):
        return []
    panel = build_panel(prices, actions)
    names = dict(db.read_df(e, select(db.stocks.c.stock_id, db.stocks.c.name)).values)
    trails = trail_days(e, h)
    due = split_due(e)
    newest = str(prices.loc[prices["stock_id"] == "TAIEX", "date"].max())[:10]
    out = []
    for r in h.itertuples(index=False):
        sid = r.stock_id
        if sid not in panel.close.columns:
            continue
        c = panel.close[sid].dropna()
        raw = panel.raw_close[sid].dropna()
        if c.empty:
            continue
        last, last_raw = float(c.iloc[-1]), float(raw.iloc[-1])
        # 停損價照使用者填的數字比收盤，和持倉頁同一個算法。以前從買進日起扣除息，但停損價多半是買進之後才設的，
        # 設定之前的除息也被扣掉，兩頁一個說到了、一個說沒到（12/25 審查）
        # 分割還沒登記：停損價還是分割前的，不能拿來比
        stop = None if r.stop is None or pd.isna(r.stop) or r.id in due else float(r.stop)
        n = trails.get(int(r.id), 20)
        ma = c.rolling(n).mean().iloc[-1]
        day = str(raw.index[-1])[:10]
        lines = siteinfo.stock_rule_lines(last_raw, stop, n, None if pd.isna(ma) else ma * last_raw / last,
                                          as_of=day if day < newest else None)
        pnl = None if r.cost is None or pd.isna(r.cost) or not r.cost else last_raw / r.cost - 1
        item = siteinfo.holding_rule_item(r.id, sid, names.get(sid, ""), "tw", lines, last_raw, pnl)
        if item:
            out.append(item)
    return out


def trail_days(e, h: pd.DataFrame) -> dict[int, int]:
    """每檔用幾日線出場：看買進前最近一次被選上是哪個型態，用那個型態的設定（回測也是這樣）；找不到就 20 日。"""
    try:
        from twswing.sim.portfolios import StrategyConfig
        cfg = StrategyConfig.load()
        ids = list(h["stock_id"])
        p = db.read_df(e, select(db.picks.c.date, db.picks.c.stock_id, db.picks.c.pattern)
                       .where(db.picks.c.stock_id.in_(ids)).order_by(db.picks.c.date))
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for r in h.itertuples(index=False):
        rows = p[p["stock_id"] == r.stock_id]
        if isinstance(r.bought_on, str) and r.bought_on:
            rows = rows[rows["date"] <= r.bought_on] if (rows["date"] <= r.bought_on).any() else rows
        if rows.empty:
            continue
        name = str(rows["pattern"].iloc[-1])
        pat = cfg.patterns.get(name)
        if pat is not None:
            out[int(r.id)] = int(pat.trail_ma)
        elif name in REMOVED_PATTERN_PARAMS:  # 第三輪移除的型態：手上的持股照買進時的出場均線，不改
            out[int(r.id)] = int(REMOVED_PATTERN_PARAMS[name]["trail_ma"])
    return out


def us_names(e) -> dict[str, str]:
    df = db.read_df(e, select(db.us_symbols.c.stock_id, db.us_symbols.c.name))
    return {k: v for k, v in zip(df["stock_id"], df["name"]) if isinstance(v, str)}


def saved_bars(e, sid: str) -> pd.DataFrame:
    d = us_pages.series(e, [sid]).get(sid)
    df = pd.DataFrame({"date": d["d"], "close": d["c"]} if d else {"date": [], "close": []})
    return df.assign(adj_close=df["close"])


def us_holding_rules(e, h: pd.DataFrame) -> list[dict]:
    """美股持股的規則狀態：QQQ／QLD／TQQQ 看 QQQ 對 200 日線；其他美股看停損價和 20 日線。只是資訊，不寫賣出。"""
    if h.empty:
        return []
    ids = list({s.upper() for s in h["stock_id"]})
    since = (date.today() - timedelta(days=120)).isoformat()
    p = db.read_df(e, select(db.us_prices.c.stock_id, db.us_prices.c.date, db.us_prices.c.close,
                             db.us_prices.c.adj_close).where(db.us_prices.c.stock_id.in_(ids))
                   .where(db.us_prices.c.date >= since).order_by(db.us_prices.c.date))
    m = us_latest(e)
    on = bool(m["on"]) if m else None
    dist = (m["detail"] or {}).get("dist") if m else None
    names = us_names(e)
    out = []
    for r in h.itertuples(index=False):
        sid = r.stock_id.upper()
        bars = p[p["stock_id"] == sid]
        if bars.empty:  # 剛登記、規則那張表還沒抓到：先用市場頁存的
            bars = saved_bars(e, sid)
        if bars.empty:
            continue
        last_raw = float(bars["close"].iloc[-1])
        if sid in QQQ_FAMILY:
            lines = [siteinfo.qqq_family_rule_line(sid, on, dist)]
        else:
            adj = bars["adj_close"].astype(float)
            ma20 = adj.rolling(20).mean().iloc[-1]
            stop = None if r.stop is None or pd.isna(r.stop) else float(r.stop)
            lines = siteinfo.stock_rule_lines(last_raw, stop, 20,
                                              None if pd.isna(ma20) else ma20 * last_raw / adj.iloc[-1])
        pnl = None if r.cost is None or pd.isna(r.cost) or not r.cost else last_raw / r.cost - 1
        item = siteinfo.holding_rule_item(r.id, sid, names.get(sid, ""), "us", lines, last_raw, pnl)
        if item:
            out.append(item)
    return out


BLANKABLE = ("open", "buy", "transfer_in")  # 這幾種沒填價錢，均價就算不出來


def known_cost(rows: list[dict], cost: float | None) -> float | None:
    """登記的均價（cost）現在還算不算數。有轉入沒填均價、之後也沒改過均價的就是不知道，回 None：
    12/25 以前存的那幾檔，資料庫裡還留著轉入之前的舊均價，拿它算全部的股數，賺賠會是假的。"""
    try:
        known = not rows or ledger.derive(rows)["cost_known"]
    except ValueError:  # 明細的股數對不起來：有沒填均價的就當作不知道
        known = not any(x["price"] is None and x["kind"] in BLANKABLE for x in rows)
    return cost if known else None


def read_holdings(e, query=None) -> pd.DataFrame:
    """登記的持倉。以前留著的舊均價（known_cost）在這裡就拿掉，每一頁才會一樣；資料庫裡的不動，等使用者改那一檔時才重算。"""
    h = db.read_df(e, select(db.holdings) if query is None else query)
    en = db.holding_entries
    blank = select(en.c.holding_id).where(en.c.price.is_(None)).where(en.c.kind.in_(BLANKABLE)).distinct()
    with e.connect() as conn:
        old = [hid for hid in conn.execute(blank).scalars().all() if known_cost(entry_rows(conn, hid), 0.0) is None]
    if old:
        h.loc[h["id"].isin(old), "cost"] = None
    return h


def split_due(e) -> dict[int, dict]:
    """哪幾列有分割、減資還沒登記（splits.py）。只是提醒，算不出來就當沒有，不能讓持倉打不開。"""
    try:
        with e.connect() as conn:
            return splits.due(conn)
    except Exception:  # noqa: BLE001
        return {}


def day_gains(e, h: pd.DataFrame, out: list[dict], bars: pd.DataFrame) -> dict[int, tuple[str, float, float]]:
    """{持倉 id: (哪一天, 賺賠, 分母)}（daygain.py）。哪一天是那個市場最新的交易日，沒成交的那檔收盤會比它舊。要的資料一次一張表讀完。算不出來就當沒有，不能讓持倉打不開。"""
    try:
        ids = {r["stock_id"] for r in out}
        us = [s for s in ids if db.is_us(s)]
        get = lambda conn, q: [dict(r) for r in conn.execute(q).mappings()]  # noqa: E731
        a, en, t, p, u, kv = db.corporate_actions, db.holding_entries, db.trades, db.prices, db.us_prices, db.kv
        closes = {r["stock_id"]: (str(r["close_date"])[:10], r["close"]) for r in out if r.get("close") is not None}
        last_us = max((d for s, (d, _) in closes.items() if s in us), default=None)
        two = bars[(bars["volume"] > 0) & (bars["close"] > 0)].groupby("stock_id").tail(2)
        since = min([*two["date"], *(d for d, _ in closes.values())], default="")
        with e.connect() as conn:
            tw_day = conn.execute(select(func.max(p.c.date)).where(p.c.stock_id == "TAIEX")).scalar()
            acts = get(conn, select(a).where(a.c.stock_id.in_(ids)).where(a.c.date > since))
            entries = get(conn, select(en).where(en.c.holding_id.in_([r["id"] for r in out])))
            sold = get(conn, select(t.c.id, t.c.stock_id, t.c.bought_on, t.c.sold_on, t.c.shares, t.c.price, t.c.snapshot.is_not(None).label("whole"))
                       .where(t.c.stock_id.in_(ids)).where(t.c.sold_on >= since))
            saved = {k: json.loads(v) if isinstance(v, str) else v
                     for k, v in conn.execute(select(kv.c.key, kv.c.value).where(kv.c.key.in_([money.BUY_KEY, "incomplete_days", *(["us_splits"] if us else [])])))}
            us_bars = get(conn, select(u.c.stock_id, u.c.date, u.c.close, u.c.adj_close).where(u.c.stock_id.in_([*us, "SPY"])).where(
                u.c.date >= (date.fromisoformat(last_us) - timedelta(days=14)).isoformat()).order_by(u.c.date)) if last_us else []
        by: dict[str, list[dict]] = {}
        for r in [*two.to_dict("records"), *us_bars]:
            by.setdefault(r["stock_id"], []).append(r)
        cut = {s: [d for d, k in (saved.get("us_splits") or {}).get(s, []) if k != 1] for s in us}
        cut |= {s: [x["date"] for x in splits.events([x for x in acts if x["stock_id"] == s], {})] for s in ids if s not in us}
        newest = {"tw": tw_day, "us": max([last_us, *(r["date"] for r in us_bars)]) if last_us else None}
        held = [{**r, "created_at": at} for r, at in zip(out, h["created_at"])]
        # 只少法人的不影響收盤和除權息
        unsure = any("法人" not in x for x in ((saved.get("incomplete_days") or {}).get("days") or {}).get(tw_day) or [])
        got = daygain.day_gains(held, closes, by, pd.DataFrame(acts, columns=[c.name for c in a.c]), cut, entries, sold,
                                (saved.get(money.BUY_KEY) or {}).get("buys") or [], newest, unsure)
        return {r["id"]: (newest[r["market"]], *got[r["id"]]) for r in held if r["id"] in got}
    except Exception:  # noqa: BLE001
        return {}


@app.get("/api/holdings", dependencies=[Depends(check_key)])
def list_holdings():
    e = engine()
    h = read_holdings(e, select(db.holdings, db.stocks.c.name).select_from(
        db.holdings.outerjoin(db.stocks, db.holdings.c.stock_id == db.stocks.c.stock_id)).order_by(db.holdings.c.id))
    if h.empty:
        return []
    ids = list(h["stock_id"])
    bars = db.read_df(e, select(db.prices.c.stock_id, db.prices.c.close, db.prices.c.date, db.prices.c.volume).where(
        db.prices.c.stock_id.in_(ids)).order_by(db.prices.c.date))
    last = bars.groupby("stock_id").last()
    us_ids = [s for s in ids if db.is_us(s)]
    names_us = {}
    if us_ids:
        ul = us_pages.last_closes(e, us_ids)
        last = pd.concat([last, pd.DataFrame([{"stock_id": k, "close": v["close"], "date": v["close_date"]} for k, v in ul.items()],
                                             columns=["stock_id", "close", "date"]).set_index("stock_id")])
        names_us = us_names(e)
    out = records(h.drop(columns=["created_at"], errors="ignore"))
    due = split_due(e)
    for row in out:
        if row["id"] in due:
            row["split"] = due[row["id"]]
        row["market"] = "us" if db.is_us(row["stock_id"]) else "tw"
        if row["market"] == "us":
            row["name"] = names_us.get(row["stock_id"], "")
        if row["stock_id"] in last.index:
            row["close"] = float(last.loc[row["stock_id"], "close"])
            row["close_date"] = last.loc[row["stock_id"], "date"]
    gains = day_gains(e, h, out, bars)
    for row in out:  # 有分割還沒登記的：股數是舊的，不給
        none = (row.get("close_date"), None, None)
        row["day"], row["day_pnl"], row["day_base"] = none if row["id"] in due else gains.get(row["id"], none)
    return out


@app.post("/api/holdings", dependencies=[Depends(check_key)])
def add_holding(body: NewHoldingIn):
    e = engine()
    values = body.normalized()
    if body.bought:
        values["cost"] = bought_cost(values["stock_id"], body.shares, body.cost, get_settings(e)["fee_discount"])
    with e.begin() as conn:
        res = conn.execute(db.holdings.insert().values(**values, created_at=datetime.now(timezone.utc)))
    if body.bought:
        money.note_buy(e, body.bought_on or datetime.now(TAIPEI).date().isoformat(), body.normalized()["stock_id"], res.inserted_primary_key[0])
    return {"id": res.inserted_primary_key[0]}


@app.put("/api/holdings/{hid}", dependencies=[Depends(check_key)])
def edit_holding(hid: int, body: HoldingIn):
    with engine().begin() as conn:
        values = body.normalized()
        if has_entries(conn, hid):  # 有明細的：股數和成本從明細算，這裡不改
            values.pop("shares", None)
            values.pop("cost", None)
        n = conn.execute(update(db.holdings).where(db.holdings.c.id == hid).values(**values)).rowcount
    if not n:
        raise HTTPException(404, "找不到這筆持股")
    return {"ok": True}


# ---------- 手續費、證交稅（估算，和回測用同一套） ----------

# 費率只寫在 sim/engine.py 的 Costs 一處（12/23 審查：抄在好幾個地方，已經開始不一致）
FEE_RATE = Costs.commission_rate  # 券商手續費上限，實際看折扣


def tw_fee(shares: int, price: float, discount: float) -> int:
    """一筆台股手續費，券商無條件捨去到元。整股最低 20 元；零股多數券商最低 1 元。和前端 fees.js 同一個算法。"""
    return max(20 if shares >= 1000 else 1, math.floor(shares * price * FEE_RATE * discount))


def sell_fees(stock_id: str, shares: int, price: float, discount: float) -> int:
    """賣出那邊的手續費和證交稅。買進的手續費已經在均價裡（券商的均價、「買了」記的時候加進去的），這裡不再扣一次。"""
    tax = Costs.etf_tax if stock_id.startswith("00") else Costs.stock_tax
    return tw_fee(shares, price, discount) + math.floor(shares * price * tax)


def with_buy_fee(entry: dict, stock_id: str, discount: float) -> dict:
    """「買了」填的是成交價：補上估的買進手續費，明細算出來的均價才和券商 App 的同一種（已含手續費）。
    美股、沒填價的、已經有手續費的不動。"""
    if entry.get("kind") != "buy" or entry.get("fee") is not None or db.is_us(stock_id) or not entry.get("shares") or not entry.get("price"):
        return entry
    return {**entry, "fee": tw_fee(entry["shares"], entry["price"], discount)}


def edited(row, values: dict, stock_id: str, discount: float) -> dict:
    """改一筆買進：股數或價錢變了，手續費才重估；只改日期、備註的，手續費照原本存的（以前沒記的也不補）。"""
    if values.get("fee") is None and (values["shares"], values["price"]) == (row["shares"], row["price"]):
        return {**values, "fee": row["fee"]}
    return {k: v for k, v in with_buy_fee({"kind": row["kind"], **values}, stock_id, discount).items() if k != "kind"}


def bought_cost(stock_id: str, shares: int, price: float | None, discount: float) -> float | None:
    """新買的一檔沒有明細，手續費直接算進均價。"""
    fee = with_buy_fee({"kind": "buy", "shares": shares, "price": price}, stock_id, discount).get("fee")
    return price if fee is None else round(price + fee / shares, 4)


class SellIn(BaseModel):
    shares: int = Field(gt=0)
    price: float = Field(gt=0)
    sold_on: str | None = None
    note: str | None = Field(default=None, max_length=500)


def snapshot(conn, h) -> dict:
    """全部賣掉之前先把備註和明細存在賣出紀錄上，刪掉那筆紀錄時才放得回來。"""
    en = db.holding_entries
    rows = conn.execute(select(en).where(en.c.holding_id == h["id"]).order_by(en.c.id)).mappings().all()
    iso = lambda v: v.isoformat() if isinstance(v, datetime) else v  # noqa: E731
    return {"note": h["note"], "created_at": iso(h["created_at"]),
            "entries": [{k: iso(v) for k, v in r.items() if k not in ("id", "holding_id")} for r in rows]}


def saved_entries(conn, t) -> list[dict]:
    """全部賣掉時存下的明細。裡面更早的部分賣出，紀錄已經先刪掉的，
    那些股數另外放回過了，這份明細就對不起來：不用它，照沒有明細的放回一列。"""
    entries = (t["snapshot"] or {}).get("entries") or []
    sold = {x["trade_id"] for x in entries if x["trade_id"] is not None}
    have = set(conn.execute(select(db.trades.c.id).where(db.trades.c.id.in_(sold))
                            .where(db.trades.c.stock_id == t["stock_id"])).scalars()) if sold else set()
    return entries if sold == have else []


def matched_after(rows: list[dict], day: str, shares: int) -> bool:
    """賣的股數剛好等於現在登記的，但日期在對帳之前：對帳的數字已經是賣完剩下的，不是全部賣掉，持倉要留著。"""
    try:
        now = ledger.derive(rows)["shares"]
        after = ledger.derive([*rows, {"kind": "sell", "date": day, "shares": shares, "id": float("inf")}])["shares"]
    except ValueError:
        return False
    return now == shares and after > 0


def cost_on(rows: list[dict], day: str, shares: int, fallback: float | None) -> float | None:
    """賣的那天的均價（之後才加買、調整的不算）；那天股數不夠賣就擋下來。那天的均價算不出來才用現在登記的（也不知道就是 None）。"""
    try:
        r = ledger.derive([x for x in rows if x["kind"] == "open" or str(x["date"] or "") <= day])
    except ValueError as err:
        raise HTTPException(422, f"{UNEVEN}（{err}）") from err
    if shares > r["shares"]:
        raise HTTPException(422, f"{day} 那天只有 {r['shares']} 股，日期或股數再看一下")
    return round(r["cost"], 4) if r["cost_known"] and r["shares"] else fallback


@app.post("/api/holdings/{hid}/sell", dependencies=[Depends(check_key)])
def sell_holding(hid: int, body: SellIn):
    """賣掉一部分或全部：持倉扣掉股數（賣完就移出），另外記一筆賣出紀錄和扣掉費用後的賺賠。"""
    e = engine()
    settings = get_settings(e)
    with e.begin() as conn:
        # 鎖住這筆，兩台裝置同時按「我賣了」也不會扣兩次
        h = conn.execute(select(db.holdings).where(db.holdings.c.id == hid).with_for_update()).mappings().first()
        if h is None:
            raise HTTPException(404, "找不到這筆持股")
        if body.shares > h["shares"]:
            raise HTTPException(422, f"最多只有 {h['shares']} 股")
        us = db.is_us(h["stock_id"])
        day = body.sold_on or datetime.now(TAIPEI).date().isoformat()
        left = h["shares"] - body.shares
        rows = old = entry_rows(conn, hid)
        if ev := splits.waiting(conn, h, rows, day):
            raise HTTPException(422, splits.first(ev))
        cost = known_cost(rows, h["cost"])
        early = any(x["kind"] == "split" and str(x["date"])[:10] > day for x in rows)  # 日期在分割之前，股數卻剛好是分割後的：不是全部賣掉
        if not left and not early and not matched_after(rows, day, body.shares):
            rows = []  # 真的全部賣掉
        if rows:
            cost = cost_on(rows, day, body.shares, cost)
        fees = 0 if us else sell_fees(h["stock_id"], body.shares, body.price, settings["fee_discount"])
        pnl = None if not cost else (body.price - cost) * body.shares - fees
        res = conn.execute(db.trades.insert().values(
            stock_id=h["stock_id"], shares=body.shares, cost=cost, price=body.price, bought_on=h["bought_on"],
            sold_on=day, fees=round(fees, 2),
            pnl=None if pnl is None else round(pnl, 2), note=body.note, stop=h["stop"],
            snapshot=None if left or rows else snapshot(conn, h), created_at=datetime.now(timezone.utc)))
        tid = res.inserted_primary_key[0]
        if rows:
            # 有明細的持倉：賣出也記一筆，剩幾股、均價照明細重算。日期填在對帳之前的，對帳的數字已經是賣完的，不再扣一次
            conn.execute(db.holding_entries.insert().values(
                holding_id=hid, kind="sell", date=day, shares=body.shares, price=body.price, trade_id=tid,
                created_at=datetime.now(timezone.utc)))
            try:
                left = save_entries(conn, hid, old)["shares"]
            except split_order.SplitOrder as err:
                raise HTTPException(422, str(err)) from err
            except ValueError as err:
                raise HTTPException(422, f"{day} 賣 {body.shares} 股，和之後的明細對不起來，日期或股數再看一下") from err
        elif left:
            conn.execute(update(db.holdings).where(db.holdings.c.id == hid).values(shares=left))
        else:
            conn.execute(delete(db.holdings).where(db.holdings.c.id == hid))
            conn.execute(delete(db.holding_entries).where(db.holding_entries.c.holding_id == hid))
    return {"ok": True, "left": left, "fees": round(fees, 2), "pnl": None if pnl is None else round(pnl, 2),
            "market": "us" if us else "tw"}


@app.get("/api/trades", dependencies=[Depends(check_key)])
def list_trades():
    e = engine()
    t = db.read_df(e, select(db.trades, db.stocks.c.name).select_from(
        db.trades.outerjoin(db.stocks, db.trades.c.stock_id == db.stocks.c.stock_id)).order_by(db.trades.c.id.desc()))
    out = records(t.drop(columns=["created_at", "snapshot"], errors="ignore"))
    names_us = us_names(e) if any(db.is_us(r["stock_id"]) for r in out) else {}
    for r in out:
        r["market"] = "us" if db.is_us(r["stock_id"]) else "tw"
        if r["market"] == "us":
            r["name"] = names_us.get(r["stock_id"], "")
    return out


def sold_from(conn, t) -> dict | None:
    """這筆賣出原本是從哪一列持倉賣的；認不出來回 None（刪紀錄時就另外放一列，不亂併）。
    有明細的看賣出那筆的 trade_id。沒有明細的：代號、買進日、均價都一樣；均價之後改過的，
    要賣出之前就在、而且只有一列符合才算（同一天之後另外登記的不算）。
    全部賣掉的（有 snapshot）原本那列已經移出：只併回一模一樣（停損、備註也一樣）、沒有明細的，不猜別列。"""
    e = conn.execute(select(db.holding_entries.c.holding_id).where(db.holding_entries.c.trade_id == t["id"])).first()
    if e is not None:
        return conn.execute(select(db.holdings).where(db.holdings.c.id == e.holding_id).with_for_update()).mappings().first()
    rows = conn.execute(select(db.holdings).where(db.holdings.c.stock_id == t["stock_id"])
                        .where(db.holdings.c.bought_on == t["bought_on"])
                        .order_by(db.holdings.c.id).with_for_update()).mappings().all()
    exact = [h for h in rows if h["cost"] == t["cost"]]
    if t["snapshot"] is not None:
        return next((h for h in exact if h["stop"] == t["stop"] and (h["note"] or "") == (t["snapshot"].get("note") or "")
                     and not has_entries(conn, h["id"])), None)
    if exact:
        return exact[0]
    older = [h for h in rows if h["created_at"] and t["created_at"] and h["created_at"] <= t["created_at"]]
    return older[0] if len(older) == 1 else None


@app.delete("/api/trades/{tid}", dependencies=[Depends(check_key)])
def delete_trade(tid: int):
    """記錯了要刪：賣掉的股數放回原本那一列，回傳當時的賺賠，讓前端問要不要把本金改回來。
    restored：實際放回幾股（賣出之後又對過帳的，股數以對帳為準，會是 0）。"""
    try:
        with engine().begin() as conn:
            t = conn.execute(select(db.trades).where(db.trades.c.id == tid).with_for_update()).mappings().first()
            if t is None:
                raise HTTPException(404, "找不到這筆賣出紀錄")
            entries = saved_entries(conn, t)
            h = None if entries else sold_from(conn, t)
            restored = t["shares"]
            if h is None:
                # 全部賣掉的：備註、登記時間、明細照賣掉之前的放回來。股數和均價就是當時那一列的，不用重算
                snap = t["snapshot"] or {"note": t["note"], "created_at": None}
                when = lambda v: datetime.fromisoformat(v) if v else datetime.now(timezone.utc)  # noqa: E731
                res = conn.execute(db.holdings.insert().values(
                    stock_id=t["stock_id"], shares=t["shares"], cost=t["cost"], bought_on=t["bought_on"],
                    stop=t["stop"], note=snap["note"], created_at=when(snap["created_at"])))
                if entries:
                    conn.execute(db.holding_entries.insert(), [
                        {**x, "holding_id": res.inserted_primary_key[0], "created_at": when(x["created_at"])} for x in entries])
            elif has_entries(conn, h["id"]):
                old = entry_rows(conn, h["id"])
                broken = uneven(old)
                gone = conn.execute(delete(db.holding_entries).where(db.holding_entries.c.trade_id == tid)).rowcount
                if not gone:
                    # 賣的時候還沒有明細，之後才加：開帳記的是賣完剩下的股數，把賣掉的加回開帳
                    en = db.holding_entries
                    conn.execute(update(en).where(en.c.holding_id == h["id"]).where(en.c.kind == "open")
                                 .values(shares=en.c.shares + t["shares"]))
                try:
                    restored = save_entries(conn, h["id"], old)["shares"] - h["shares"]
                except ValueError:
                    if not broken:
                        raise
                    # 刪之前就對不起來，還有別筆也記錯：先放回股數，讓人一筆一筆刪，刪到對得起來再照明細重算
                    conn.execute(update(db.holdings).where(db.holdings.c.id == h["id"]).values(shares=h["shares"] + t["shares"]))
            else:
                conn.execute(update(db.holdings).where(db.holdings.c.id == h["id"]).values(shares=h["shares"] + t["shares"]))
            conn.execute(delete(db.trades).where(db.trades.c.id == tid))
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    return {"ok": True, "pnl": t["pnl"], "market": "us" if db.is_us(t["stock_id"]) else "tw", "restored": restored}


# ---------- 持倉明細（ledger.py）：買進、轉入、調整成本、配股、分割、配息 ----------

class EntryIn(BaseModel):
    kind: str
    date: str = Field(min_length=10, max_length=10)
    shares: int | None = Field(default=None, ge=0)
    price: float | None = Field(default=None, ge=0)
    fee: float | None = Field(default=None, ge=0)
    amount: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=200)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in ledger.KINDS or v in ("open", "sell", "match"):
            raise ValueError("種類只能是買進、轉入、調整成本、配股、分割、配息（賣出請用「記下賣出」）")
        return v


UNEVEN = "明細的股數對不起來，到賣出紀錄把日期或股數記錯的那筆刪掉就會好"


def has_entries(conn, hid: int) -> bool:
    return conn.execute(select(db.holding_entries.c.id).where(db.holding_entries.c.holding_id == hid).limit(1)).first() is not None


def entry_rows(conn, hid: int) -> list[dict]:
    rows = conn.execute(select(db.holding_entries).where(db.holding_entries.c.holding_id == hid)
                        .order_by(db.holding_entries.c.date, db.holding_entries.c.id)).mappings().all()
    return [{k: v for k, v in dict(r).items() if k != "created_at"} for r in rows]


def uneven(rows: list[dict]) -> bool:
    try:
        ledger.derive(rows)
    except ValueError:
        return True
    return False


def apply_entries(conn, hid: int) -> dict:
    """照明細重算，寫回 holdings 的股數和平均成本；算不出來（例如賣超過）丟 ValueError，整筆不存。"""
    r = ledger.derive(entry_rows(conn, hid))
    if r["shares"] <= 0:
        raise ValueError("明細算出來沒有股數了；全部賣掉請用「記下賣出」")
    # 有轉入沒填均價：均價就是不知道，不能留著舊的（賺賠會拿舊均價算在新的股數上）
    values = {"shares": r["shares"], "cost": round(r["cost"], 4) if r["cost_known"] else None}
    conn.execute(update(db.holdings).where(db.holdings.c.id == hid).values(**values))
    return r


def save_entries(conn, hid: int, old: list[dict]) -> dict:
    """明細改好之後：先看和分割的先後順序（split_order.py），再重算寫回。old＝改之前的明細。"""
    for eid, n in split_order.check(old, entry_rows(conn, hid)).items():
        conn.execute(update(db.holding_entries).where(db.holding_entries.c.id == eid).values(shares=n))
    return apply_entries(conn, hid)


@app.get("/api/holdings/{hid}/entries", dependencies=[Depends(check_key)])
def list_entries(hid: int):
    with engine().begin() as conn:
        h = conn.execute(select(db.holdings).where(db.holdings.c.id == hid)).mappings().first()
        if h is None:
            raise HTTPException(404, "找不到這筆持股")
        rows = entry_rows(conn, hid)
    try:
        r = ledger.derive(rows) if rows else None
    except ValueError as err:
        raise HTTPException(422, f"{UNEVEN}（{err}）") from err
    return {"entries": r["rows"] if r else [], "kinds": ledger.KINDS,
            "summary": None if r is None else {k: r[k] for k in ("shares", "cost", "cost_known", "dividends")}}


def open_book(conn, h, day: str, now: datetime) -> None:
    """第一次加明細：先把原本登記的股數和成本記成「開帳」，原本的數字不會不見"""
    conn.execute(db.holding_entries.insert().values(
        holding_id=h["id"], kind="open", date=min(str(h["bought_on"] or day)[:10], day), shares=h["shares"], price=h["cost"],
        note="加明細之前登記的股數和成本", created_at=now))


@app.post("/api/holdings/{hid}/entries", dependencies=[Depends(check_key)])
def add_entry(hid: int, body: EntryIn):
    now = datetime.now(timezone.utc)
    discount = get_settings(engine())["fee_discount"]
    try:
        with engine().begin() as conn:
            h = conn.execute(select(db.holdings).where(db.holdings.c.id == hid).with_for_update()).mappings().first()
            if h is None:
                raise HTTPException(404, "找不到這筆持股")
            old = entry_rows(conn, hid)
            if body.kind == "split" and (sold := splits.sold_since(conn, h, old, body.date)):
                raise split_order.SplitOrder(split_order.sold_text(body.date, sold))
            if not old:
                open_book(conn, h, body.date, now)
            conn.execute(db.holding_entries.insert().values(
                holding_id=hid, **with_buy_fee(body.model_dump(), h["stock_id"], discount), created_at=now))
            save_entries(conn, hid, old)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    return list_entries(hid)


class MatchIn(BaseModel):
    shares: int = Field(gt=0)
    cost: float | None = Field(default=None, ge=0)
    bought_on: str | None = Field(default=None, max_length=10)  # 只有還沒有明細的那檔會用到


@app.put("/api/holdings/{hid}/match", dependencies=[Depends(check_key)])
def match_holding(hid: int, body: MatchIn):
    """改成和券商一樣：填股數和均價就好，不用選種類（使用者 12/24：調整成本卡手）。
    沒有明細：直接改登記的數字。有明細：前面的紀錄都不動，今天記一筆調整成本（股數也不同就記對帳）；
    今天已經改過一次就改那一筆，不會越積越多。"""
    now = datetime.now(timezone.utc)
    due = hid in split_due(engine())  # 有分割還沒登記時，照券商改要留下紀錄（數字一樣也是），才知道已經處理過、不再提醒
    try:
        with engine().begin() as conn:
            h = conn.execute(select(db.holdings).where(db.holdings.c.id == hid).with_for_update()).mappings().first()
            if h is None:
                raise HTTPException(404, "找不到這筆持股")
            rows = entry_rows(conn, hid)
            dated = "bought_on" in body.model_fields_set and (body.bought_on or None) != (h["bought_on"] or None)
            if not rows and due and body.cost is not None and not dated:
                open_book(conn, h, datetime.now(TAIPEI).date().isoformat(), now)
                rows = entry_rows(conn, hid)
            if not rows:
                values = {"shares": body.shares, "cost": body.cost}
                # 股數差很多：多半是分割當天、網站還沒有那天資料就先改了。也當成現在才登記的，晚上才不會又叫人記一次
                jump = max(body.shares, h["shares"]) >= 1.5 * min(body.shares, h["shares"])
                if due or (jump and not db.is_us(h["stock_id"])):  # 沒填均價、或順便改買進日期的，記不進明細：當成現在才登記的
                    values["created_at"] = now
                if "bought_on" in body.model_fields_set:
                    values["bought_on"] = body.bought_on
                conn.execute(update(db.holdings).where(db.holdings.c.id == hid).values(**values))
            else:
                if body.cost is None:
                    raise ValueError("這一檔有明細，均價要填")
                r = ledger.derive(rows)
                last = r["rows"][-1]
                # 記在最後面，才不會被之後的明細蓋過去
                day = max(datetime.now(TAIPEI).date().isoformat(), str(last["date"])[:10])
                again = last["kind"] in ("cost_adjust", "match") and str(last["date"])[:10] == day
                same_shares = body.shares == r["shares"]
                if due or not (same_shares and r["cost_known"] and round(r["cost"], 4) == round(body.cost, 4)):
                    if same_shares and not (again and last["kind"] == "match"):
                        values = {"kind": "cost_adjust", "shares": None, "price": body.cost}
                    else:
                        values = {"kind": "match", "shares": body.shares, "price": body.cost}
                    if again:
                        conn.execute(update(db.holding_entries).where(db.holding_entries.c.id == last["id"]).values(**values))
                    else:
                        conn.execute(db.holding_entries.insert().values(holding_id=hid, date=day, created_at=now, **values))
                apply_entries(conn, hid)  # 明細沒變也重算一次：列表和明細以前不一致的，存一次就會對
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    if body.shares != h["shares"] and not due:  # 股數變了多半是買賣過：問現金有沒有跟著改（分割、減資不用）
        money.note_trade(engine(), h["stock_id"], hid)
    return list_entries(hid)


class EntryEdit(BaseModel):
    date: str = Field(min_length=10, max_length=10)
    shares: int | None = Field(default=None, ge=0)
    price: float | None = Field(default=None, ge=0)
    fee: float | None = Field(default=None, ge=0)
    amount: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=200)


@app.put("/api/holdings/{hid}/entries/{eid}", dependencies=[Depends(check_key)])
def edit_entry(hid: int, eid: int, body: EntryEdit):
    """改一筆明細（種類不能改；賣出要從賣出紀錄改）。改完重算，算不通就整筆不存。"""
    discount = get_settings(engine())["fee_discount"]
    try:
        with engine().begin() as conn:
            # 先鎖住這檔再改明細，和其他寫入同一個順序，兩台裝置同時改才不會算到舊的
            sid = conn.execute(select(db.holdings.c.stock_id).where(db.holdings.c.id == hid).with_for_update()).scalar()
            row = conn.execute(select(db.holding_entries).where(db.holding_entries.c.id == eid)
                               .where(db.holding_entries.c.holding_id == hid)).mappings().first()
            if row is None:
                raise HTTPException(404, "找不到這筆明細")
            if row["kind"] == "sell":
                raise HTTPException(422, "賣出的明細要從「賣出紀錄」改")
            old = entry_rows(conn, hid)
            conn.execute(update(db.holding_entries).where(db.holding_entries.c.id == eid).values(
                **edited(row, body.model_dump(), sid, discount)))
            save_entries(conn, hid, old)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    return list_entries(hid)


@app.delete("/api/holdings/{hid}/entries/{eid}", dependencies=[Depends(check_key)])
def delete_entry(hid: int, eid: int):
    try:
        with engine().begin() as conn:
            # 先鎖住這檔再改明細，和其他寫入同一個順序，兩台裝置同時改才不會算到舊的
            conn.execute(select(db.holdings.c.id).where(db.holdings.c.id == hid).with_for_update())
            row = conn.execute(select(db.holding_entries).where(db.holding_entries.c.id == eid)
                               .where(db.holding_entries.c.holding_id == hid)).mappings().first()
            if row is None:
                raise HTTPException(404, "找不到這筆明細")
            if row["kind"] == "sell":
                raise HTTPException(422, "賣出的明細要從「賣出紀錄」刪")
            old = entry_rows(conn, hid)
            conn.execute(delete(db.holding_entries).where(db.holding_entries.c.id == eid))
            if has_entries(conn, hid):
                save_entries(conn, hid, old)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    return list_entries(hid)


# ---------- 設定：本金等，存在資料庫，換裝置也一樣 ----------

DEFAULT_SETTINGS = {"capital": None, "capital_us": None, "stage4": True, "fee_discount": 0.6, "core_swap": None,
                    "plan": "half", "rebalanced": None, "sleeve": None, "rebal": None, "plan_note": None,
                    "holdings_done": False, "qqq_follow": None}
PLANS = ("half", "seventy", "all", "stocks")


class SettingsIn(BaseModel):
    capital: float | None = Field(default=None, ge=0)
    capital_us: float | None = Field(default=None, ge=0)
    stage4: bool = True
    fee_discount: float = Field(default=0.6, gt=0, le=100)
    core_swap: dict | None = None
    plan: str = "half"
    rebalanced: str | None = Field(default=None, max_length=10)
    sleeve: str | None = Field(default=None, max_length=10)  # 跟規則的那份最後換完是哪一檔
    rebal: dict | None = None  # 今年 1 月算好的調回單
    plan_note: str | None = Field(default=None, max_length=20)
    holdings_done: bool = False  # 按過「台股都登記完了」（今天頁在那之前不算要買什麼）
    qqq_follow: bool | None = None  # 你說 QQQ 200 日線規則有沒有照做（None＝還沒說）

    @field_validator("fee_discount")
    @classmethod
    def _discount(cls, v: float) -> float:
        """6 折有人填 6、60 或 0.6，都當 0.6。"""
        if v > 10:
            v /= 100
        elif v > 1:
            v /= 10
        return min(1.0, max(0.1, round(v, 3)))

    @field_validator("plan")
    @classmethod
    def _plan(cls, v: str) -> str:
        if v not in PLANS:
            raise ValueError(f"配法只能是 {'、'.join(PLANS)}")
        return v


def get_settings(e) -> dict:
    saved = db.get_kv(e, "settings", {}) or {}
    saved = saved if isinstance(saved, dict) else {}
    # _stored：網站上真的存過哪些欄位，前端才知道哪些要從舊裝置搬上來
    return {**DEFAULT_SETTINGS, **saved, "_stored": sorted(saved)}


@app.get("/api/settings", dependencies=[Depends(check_key)])
def read_settings():
    return get_settings(engine())


@app.put("/api/settings", dependencies=[Depends(check_key)])
def write_settings(body: SettingsIn):
    e = engine()
    db.set_kv(e, "settings", body.model_dump())
    return get_settings(e)


# ---------- 資產頁：各家銀行的現金、信貸、風險線 ----------

@app.get("/api/money", dependencies=[Depends(check_key)])
def read_money():
    e = engine()
    held = db.read_df(e, select(db.holdings.c.stock_id))
    return money.read(e, sorted(set(held["stock_id"])))


@app.put("/api/money", dependencies=[Depends(check_key)])
def write_money(body: money.MoneyIn):
    try:
        return money.write(engine(), body)
    except money.Stale:
        raise HTTPException(409, "別台裝置剛改過這一頁，這次沒有存。最新的已經讀進來，看一下再按一次存") from None


@app.get("/api/money/log", dependencies=[Depends(check_key)])
def read_money_log():
    return {"days": money.log(engine())}


@app.put("/api/money/log", dependencies=[Depends(check_key)])
def write_money_log(body: money.DayIn):
    if money.unsettled(engine()):  # 記過買賣、現金還沒跟著改：總數是錯的，先不記
        return {"days": money.log(engine())}
    return {"days": money.note_day(engine(), datetime.now(TAIPEI).date().isoformat(), body)}


@app.delete("/api/money/log/{day}", dependencies=[Depends(check_key)])
def drop_money_log(day: str):
    return {"days": money.drop_day(engine(), day)}


class SettledIn(BaseModel):
    upto: datetime


@app.post("/api/money/settled", dependencies=[Depends(check_key)])
def settle_money(body: SettledIn):
    """按了「現金改好了」。金額不動，也不會跳一版。"""
    money.settle(engine(), body.upto)
    return read_money()


@app.delete("/api/holdings/{hid}", dependencies=[Depends(check_key)])
def delete_holding(hid: int):
    with engine().begin() as conn:
        conn.execute(delete(db.holdings).where(db.holdings.c.id == hid))
        conn.execute(delete(db.holding_entries).where(db.holding_entries.c.holding_id == hid))
    return {"ok": True}


@app.get("/api/stocks", dependencies=[Depends(check_key)])
def search_stocks(q: str = "", market: str = ""):
    """market：us 只找美股（中文名、英文名也找得到）、tw 只找台股；沒給就兩邊都找（記一筆用）。"""
    s = db.stocks
    q = q.strip().upper()  # 不分大小寫：00631l、元大s&p500
    if market == "us":
        return us_pages.search(engine(), q) if q else []
    stmt = select(s.c.stock_id, s.c.name)
    if q:
        stmt = stmt.where(s.c.stock_id.startswith(q) | func.upper(s.c.name).contains(q))
    # 名稱完全一樣的排最前面：打「統一」時 1216 不會被一堆 ETF 擠到 20 筆之外
    tw = with_close(engine(), records(db.read_df(engine(), stmt.order_by(case((func.upper(s.c.name) == q, 0), else_=1), s.c.stock_id).limit(20))), db.prices)
    if not q or market == "tw":
        return tw
    # 兩邊都找：完全一樣的 → 美股代號開頭的 → 台股 → 美股名字裡有的。GIS 是通用磨坊也是業成，兩個都要看得到
    us = us_pages.search(engine(), q)
    rank = lambda x: (0 if q in (x["stock_id"], (x["name"] or "").upper()) else 1 if db.is_us(x["stock_id"]) and x["stock_id"].startswith(q)  # noqa: E731
                      else 3 if db.is_us(x["stock_id"]) else 2)
    return sorted([*us, *tw], key=rank)[:20]


def with_close(e, found: list[dict], table) -> list[dict]:
    """搜尋結果加上最近收盤價和日期（輸入框選了代號就能帶出價格）。"""
    ids = [x["stock_id"] for x in found]
    if not ids:
        return found
    latest = (select(table.c.stock_id, func.max(table.c.date).label("d"))
              .where(table.c.stock_id.in_(ids)).group_by(table.c.stock_id).subquery())
    rows = db.read_df(e, select(table.c.stock_id, table.c.close, table.c.date).join(
        latest, (table.c.stock_id == latest.c.stock_id) & (table.c.date == latest.c.d)))
    px = {r["stock_id"]: r for r in records(rows)}
    for x in found:
        r = px.get(x["stock_id"])
        if r is not None and r.get("close") is not None:
            x["close"] = float(r["close"])
            x["close_date"] = r["date"]
    return found


# ---------- 細節 ----------

@app.get("/api/portfolios", dependencies=[Depends(check_key)])
def list_portfolios():
    e = engine()
    rows = records(db.read_df(e, select(db.portfolios.c.id, db.portfolios.c.name, db.portfolios.c.description,
                                        db.portfolios.c.started_on, db.portfolios.c.updated_on)))
    eq = db.read_df(e, select(db.portfolio_equity).order_by(db.portfolio_equity.c.date))
    bt = db.get_kv(e, "backtest", {}) or {}
    bt_by_id = {p["id"]: p for p in bt.get("portfolios", [])}
    # 模擬帳戶在「我的」另外顯示；第三輪移除的型態組合，資料庫裡的舊資料列留著但不再列出
    try:
        follow = bool(json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("stocks_follow_light", False))
    except (OSError, ValueError):
        follow = False
    defs = {d.id: d for d in portfolio_defs(follow)}
    current = set(defs)
    rows = [r for r in rows if not paper_account.is_paper(r["id"]) and r["id"] in current]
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
        if p["id"] not in known and p["id"] in current:
            rows.append({"id": p["id"], "name": p["name"], "description": p["description"], "equity": None,
                         "live_return": None, "backtest": {k: p.get(k) for k in ("in_sample", "out_of_sample", "all")}})
    rows.sort(key=lambda r: order.get(r["id"], 99))
    # 狀態：舊的回測結果（live／watch／out 或只有 kept）換成現在的四種；移除的型態不列，只在 removed_patterns 列名字
    pats = {k: {**label(k, v["name"]), "kept": v.get("kept", False), "best": v["best"],
                "status": normalize_pattern_status(k, v.get("status"), v.get("kept", False)),
                "status_reasons": v.get("status_reasons") or [], "experiment": experiment(k)}
            for k, v in (bt.get("patterns") or {}).items() if not is_removed_pattern(k)}
    pats = {k: v for k, v in pats.items() if v["status"] != "removed"}
    for r in rows:
        r["status"] = portfolio_status(r["id"], {k: v["status"] for k, v in pats.items()})
        r["experiment"] = experiment(r["id"])
        r.update(label(r["id"], r["name"]))  # 名字照 sitenames.DISPLAY_NAMES，加長期／量化
        r["description"] = defs[r["id"]].description  # 說明照程式現在的（舊回測結果裡的說明可能過時）
        if r["id"] in PATTERNS:  # 單一型態組合：說明加上單獨照做的最大跌幅（從回測結果讀）
            r["description"] = with_drawdown(r["description"], (r["backtest"] or {}).get("all"))
    return {"portfolios": rows, "backtest_meta": {k: bt.get(k) for k in ("generated_at", "data_through", "periods",
                                                                         "has_stocks", "light_share", "known_biases")},
            "patterns": pats,
            "removed_patterns": [{"key": k, "name": display_name(k, PATTERNS[k][1]), "reason": why}
                                 for k, why in REMOVED_PATTERNS.items()],
            "sources": siteinfo.number_sources(bt),
            "decisions": site_texts(),
            "experiments": {k: experiment(k) for k in EXPERIMENTS},
            "research": siteinfo.research_rows("tw"),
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


# ---------- 模擬帳戶 ----------

class PaperIn(BaseModel):
    main: str | None = Field(default=None, max_length=20)  # 網站先顯示哪個配法
    capital: float | None = Field(default=None, gt=0)  # 改本金＝重新開始一輪
    start_on: str | None = Field(default=None, max_length=10)  # 從哪天開始模擬（空白＝下次更新那天）


def core_weight() -> float:
    try:
        return float(json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("core_weight", 0.7))
    except (OSError, ValueError):
        return 0.7


@app.get("/api/paper", dependencies=[Depends(check_key)])
def read_paper():
    e = engine()
    out = paper_account.view(e, core_weight())
    out["error"] = db.get_kv(e, "paper_error")
    out["last_run"] = db.get_kv(e, "last_run")
    out["calendar"] = calendar_info(tw_holidays(e))
    out["sources"] = siteinfo.number_sources(db.get_kv(e, "backtest", {}) or {})
    out["decisions"] = site_texts()
    # 期限、帳本切換日、補算期間在這裡補上
    rnd = int(out["config"]["round"])
    ids = [paper_account.account_id(rnd, a["id"]) for a in out["accounts"]]
    states = {r["id"]: r for r in records(db.read_df(e, select(db.portfolios.c.id, db.portfolios.c.state)
                                                     .where(db.portfolios.c.id.in_(ids))))}
    for a in out["accounts"]:
        a["experiment"] = experiment(PLAN_EXPERIMENT.get(a["id"], ""))
        st = (states.get(paper_account.account_id(rnd, a["id"])) or {}).get("state") or {}
        if isinstance(st, str):
            st = json.loads(st)
        a["ledger"] = siteinfo.ledger_switch(st.get("config_history"), a.get("started_on"))
        a["backfill"] = st.get("backfill")
    return out


# ---------- 手機推播（12/23）：規則有變時通知 ----------

class PushSub(BaseModel):
    subscription: dict
    label: str = Field(default="", max_length=40)


class PushEndpoint(BaseModel):
    endpoint: str = Field(max_length=2000)


@app.get("/api/push", dependencies=[Depends(check_key)])
def push_info():
    e = engine()
    return {"public_key": push.vapid(e)["public"], "count": len(push.subs(e))}


@app.post("/api/push/subscribe", dependencies=[Depends(check_key)])
def push_subscribe(body: PushSub):
    try:
        n = push.subscribe(engine(), body.subscription, body.label)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return {"ok": True, "count": n}


@app.post("/api/push/unsubscribe", dependencies=[Depends(check_key)])
def push_unsubscribe(body: PushEndpoint):
    return {"ok": True, "count": push.unsubscribe(engine(), body.endpoint)}


@app.post("/api/push/test", dependencies=[Depends(check_key)])
def push_test(body: PushEndpoint):
    r = push.send(engine(), "台股每日買點", "通知開好了：台股大盤強弱、ETF 切換規則或 QQQ 規則有變的那天，會傳一則到這裡。",
                  only=body.endpoint, retries=0)  # 人在畫面前等，沒送到就直接說
    if not r["sent"]:
        raise HTTPException(502, "這台裝置沒收到，請關掉通知再重開一次")
    return r


@app.get("/api/forward", dependencies=[Depends(check_key)])
def forward():
    """前瞻檢查（第七輪第 10 項）：有檢查結果（forward_io 每天寫的 kv，或 results/forward_status.json）就照它，
    還沒有就用登記日和交易日曆算佔位。怎麼組在 forwardsite.forward_view（有測試）；這裡只讀，不算。"""
    status = None
    try:
        status = db.get_kv(engine(), "forward_status")
    except Exception:  # noqa: BLE001  資料庫讀不到：退回檔案或佔位
        pass
    if status is None:
        try:  # 檔案可能是清單（每策略一筆），所以不用 load_json（它只收物件）
            status = json.loads(forwardsite.STATUS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    try:
        holidays = tw_holidays(engine())
    except Exception:  # noqa: BLE001  資料庫讀不到：休市日當成不知道，期限照平日算（頁面會寫「先照平日算」）
        holidays = set()
    today_ = datetime.now(TAIPEI).date().isoformat()
    notice = siteinfo.notice_state(siteinfo.load_json(siteinfo.NOTICE_PATH), None, None)
    return forwardsite.forward_view(status, forwardsite.load(), today_, holidays, paused=notice is not None)


@app.get("/api/overnight", dependencies=[Depends(check_key)])
def read_overnight():
    """隔日沖紙上記錄（docs/overnight.md）。還沒開始也回得出來。"""
    return overnight.view(engine())


@app.get("/api/overnight-vote", dependencies=[Depends(check_key)])
def read_overnight_vote():
    """隔日沖投票版（docs/overnight-vote.md）：同樣的欄位，多一塊和上線版同一段日子的比較。"""
    return overnight.view(engine(), overnight.VOTE)


@app.get("/api/overnight-ai", dependencies=[Depends(check_key)])
def read_overnight_ai():
    """隔日沖 AI 版（docs/overnight-ai.md）：同樣的欄位，多了每天的理由、看了哪些新聞，和三版同一段日子的比較。"""
    return overnight_ai.view(engine())


@app.put("/api/paper", dependencies=[Depends(check_key)])
def write_paper(body: PaperIn):
    try:
        cfg = paper_account.set_config(engine(), main=body.main, capital=body.capital, start_on=body.start_on or None,
                                       today=datetime.now(TAIPEI).date().isoformat())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"capital": cfg["capital"], "main": cfg["main"], "round": cfg["round"]}


@app.get("/api/chart/{sid}", dependencies=[Depends(check_key)])
def chart(sid: str, days: int = 250):
    """個股圖：開高低收和均線把分割、減資還原（和個股頁同一支 adjust_prices，不然 00631L 看起來從 500 跌到 22）。
    除息不還原，K 線才是當天看得到的價格，沒分割的股票數字和原本一樣。箭頭只標日期、不帶價格，不受影響。"""
    from twswing.data.adjust import PRICE_COLS, adjust_prices
    sid = sid.upper()
    e = engine()
    since = (date.today() - timedelta(days=int(days * 1.5))).isoformat()
    if db.is_us(sid):
        return us_chart(e, sid, since)
    p = db.read_df(e, select(db.prices).where(db.prices.c.stock_id == sid).where(db.prices.c.date >= since)
                   .order_by(db.prices.c.date))
    if p.empty:
        raise HTTPException(404, "找不到這檔股票的資料")
    ca = db.corporate_actions.c
    p = adjust_prices(p, db.read_df(e, select(db.corporate_actions).where(ca.stock_id == sid).where(ca.kind != "dividend")))
    p[PRICE_COLS] = p[[f"adj_{k}" for k in PRICE_COLS]].to_numpy()
    p = p.drop(columns=[f"adj_{k}" for k in PRICE_COLS])
    picks = db.read_df(e, select(db.picks.c.date, db.picks.c.reason, db.picks.c.stop, db.picks.c.pattern,
                                 db.picks.c.kind).where(db.picks.c.stock_id == sid))
    # 只畫還在算的型態：規則（live）、模擬實驗（模擬）、ETF 那列標規則；移除的和讀不到狀態的不畫（sitenames.chart_signals）
    statuses = {p["key"]: p["status"] for p in pattern_list(db.get_kv(e, "backtest", {}) or {})}
    c = p["close"]
    p["ma20"] = c.rolling(20).mean()
    p["ma60"] = c.rolling(60).mean()
    name = db.read_df(e, select(db.stocks.c.name).where(db.stocks.c.stock_id == sid))
    return {"stock_id": sid, "name": name["name"].iloc[0] if not name.empty else "",
            "bars": records(p.drop(columns=["stock_id"])), "signals": chart_signals(records(picks), statuses)}


@app.get("/api/market", dependencies=[Depends(check_key)])
def market_history(days: int = 250):
    e = engine()
    md = db.read_df(e, select(db.market_daily.c.date, db.market_daily.c.light, db.market_daily.c.score,
                              db.market_daily.c.exposure).order_by(db.market_daily.c.date.desc()).limit(days))
    return records(md.iloc[::-1])


@app.get("/api/dashboard", dependencies=[Depends(check_key)])
def dashboard():
    """首頁的市場監控儀表板：每天收盤後 daily 算好整包存著，這裡直接給。"""
    data = db.get_kv(engine(), "dashboard", None)
    if not data:
        raise HTTPException(404, "市場儀表板還沒算出來，等今天收盤後的每日更新")
    return data


@app.get("/api/screener", dependencies=[Depends(check_key)])
def screener():
    """選股表：每天收盤後和儀表板一起算好，每檔一列。"""
    data = db.get_kv(engine(), "screener", None)
    if not data:
        raise HTTPException(404, "選股表還沒算出來，等今天收盤後的每日更新")
    return data


@app.get("/api/etf-lookthrough", dependencies=[Depends(check_key)])
def etf_lookthrough():
    """ETF 成分透視（估算）：0050 用上市市值前 50 大，00631L 是兩倍的 0050。"""
    from twswing.web import etfthrough
    e = engine()
    saved = db.get_kv(e, etfthrough.KV, None)
    shares = (saved or {}).get("shares") or {}
    ids = [s for s in shares if etfthrough.is_common(s)]
    day = db.read_df(e, select(func.max(db.prices.c.date))).iloc[0, 0]
    if not ids or day is None:
        return {"at": None, "etfs": {}}
    px = db.read_df(e, select(db.prices.c.stock_id, db.prices.c.close).where(db.prices.c.date == day))
    closes = {r.stock_id: float(r.close) for r in px.itertuples(index=False) if r.close}
    top = [x["id"] for x in etfthrough.estimate_0050(closes, shares)]
    nm = db.read_df(e, select(db.stocks.c.stock_id, db.stocks.c.name).where(db.stocks.c.stock_id.in_(top))) if top else None
    names = dict(zip(nm["stock_id"], nm["name"])) if nm is not None and len(nm) else {}
    return {**etfthrough.view(closes, saved, names), "date": str(day)}


@app.get("/api/stock/{sid}", dependencies=[Depends(check_key)])
def stock_page(sid: str):
    """個股頁：近一年日K（還原）、均線、相對大盤、法人、月營收、同業。"""
    from twswing.web.stockpage import stock_detail
    if db.is_us(sid):
        raise HTTPException(404, "美股的個股資料在 /api/us/stock")
    e = engine()
    out = stock_detail(e, sid, db.get_kv(e, "screener", None))
    if out is None:
        raise HTTPException(404, "找不到這檔股票的資料")
    with_attention(e, [out], out.get("date"), sid=sid)
    return out


def with_attention(e, rows: list[dict], day: str | None, sid: str | None = None) -> list[dict]:
    """加上注意股、處置股：attention（一句話）和 attention_status（listed＝有列入、clear＝查過沒有、unknown＝沒查到名單）。

    「沒有」和「不知道」分開（12/24：名單沒抓到時看起來像沒有警示）。讀不到就是 unknown。ETF 那列不標。"""
    try:
        saved = attention.load(e)
        nxt = next_tw_day(day, tw_holidays(e)) if day else None
        ids = [sid] if sid else [p["stock_id"] for p in rows]
        st = db.read_df(e, select(db.stocks.c.stock_id, db.stocks.c.market).where(db.stocks.c.stock_id.in_(ids)))
        markets = dict(zip(st["stock_id"], st["market"]))
    except Exception:  # noqa: BLE001
        saved, nxt, markets = {}, None, {}
    for p in rows:
        if p.get("kind") == "etf":
            continue
        s = sid or p["stock_id"]
        p["attention_status"], p["attention"] = attention.check(saved, s, markets.get(s), day, nxt)
    return rows


class WatchlistIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=200)


def clean_ids(ids: list[str]) -> list[str]:
    return list(dict.fromkeys(x.strip().upper() for x in ids if x and x.strip()))


# 自選股可以分好幾組（使用者 12/22）。新的存在 kv "watchlists"；舊的 kv "watchlist" 留著不刪，
# 第一次讀的時候搬成第一組「我的自選」。舊的 /api/watchlist 讀寫第一組，舊版網頁還能用。
def read_lists(e) -> list[dict]:
    saved = db.get_kv(e, "watchlists", None)
    if isinstance(saved, dict) and isinstance(saved.get("lists"), list) and saved["lists"]:
        return [{"name": str(x.get("name") or "自選"), "ids": clean_ids(x.get("ids") or [])} for x in saved["lists"]]
    return [{"name": "我的自選", "ids": clean_ids(db.get_kv(e, "watchlist", []) or [])}]


class WatchGroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=20)
    ids: list[str] = Field(default_factory=list, max_length=200)


class WatchlistsIn(BaseModel):
    lists: list[WatchGroupIn] = Field(min_length=1, max_length=20)

    @field_validator("lists")
    @classmethod
    def _unique(cls, v: list[WatchGroupIn]) -> list[WatchGroupIn]:
        names = [x.name.strip() for x in v]
        if any(not n for n in names):
            raise ValueError("組名不能空白")
        if len(set(names)) != len(names):
            raise ValueError("組名不能重複")
        return v


@app.get("/api/watchlists", dependencies=[Depends(check_key)])
def read_watchlists():
    return {"lists": read_lists(engine())}


@app.put("/api/watchlists", dependencies=[Depends(check_key)])
def write_watchlists(body: WatchlistsIn):
    e = engine()
    lists = [{"name": x.name.strip(), "ids": clean_ids(x.ids)} for x in body.lists]
    db.set_kv(e, "watchlists", {"lists": lists})
    return {"lists": lists}


@app.get("/api/watchlist", dependencies=[Depends(check_key)])
def read_watchlist():
    return {"ids": read_lists(engine())[0]["ids"]}


@app.put("/api/watchlist", dependencies=[Depends(check_key)])
def write_watchlist(body: WatchlistIn):
    e = engine()
    ids = clean_ids(body.ids)
    lists = read_lists(e)
    lists[0]["ids"] = ids
    db.set_kv(e, "watchlists", {"lists": lists})
    return {"ids": ids}


def us_chart(e, sid: str, since: str):
    u = db.us_prices
    p = db.read_df(e, select(u.c.date, u.c.open, u.c.high, u.c.low, u.c.close, u.c.volume)
                   .where(u.c.stock_id == sid).where(u.c.date >= since).order_by(u.c.date))
    if p.empty:  # QQQ 規則那張表只有幾檔；其他的用市場頁存的收盤（沒有開高低，四個價都畫收盤）
        d = us_pages.series(e, [sid]).get(sid)
        if d:
            p = pd.DataFrame({"date": d["d"], "open": d["c"], "high": d["c"], "low": d["c"], "close": d["c"], "volume": d["v"]})
            p = p[p["date"] >= since].reset_index(drop=True)
    if p.empty:
        raise HTTPException(404, "找不到這檔美股的資料（新加的持股要等下一次美股更新才有）")
    p["ma20"] = p["close"].rolling(20).mean()
    p["ma60"] = p["close"].rolling(60).mean()
    name = db.read_df(e, select(db.us_symbols.c.name).where(db.us_symbols.c.stock_id == sid))
    return {"stock_id": sid, "name": (name["name"].iloc[0] or "") if not name.empty else "",
            "bars": records(p), "signals": []}


# ---------- 美股 ----------

def ready(data: dict | None, what: str) -> dict:
    if not data:
        raise HTTPException(404, f"{what}還沒算出來，等下一次美股收盤後的更新（台灣時間早上）")
    return data


@app.get("/api/us/dashboard", dependencies=[Depends(check_key)])
def us_dashboard():
    """美股市場頁：指數、寬度、類股、排行、利率匯率、台灣公司的 ADR（us_market 每天算好）。"""
    return ready(us_pages.dashboard(engine()), "美股市場頁")


@app.get("/api/us/screener", dependencies=[Depends(check_key)])
def us_screener():
    """美股選股表：標普 500、那斯達克 100、常用 ETF，每檔一列。只是整理數字，不是買賣訊號。"""
    return ready(us_pages.screener(engine()), "美股選股表")


@app.get("/api/us/stock/{sid}", dependencies=[Depends(check_key)])
def us_stock_page(sid: str):
    out = us_pages.stock(engine(), sid.strip().upper().replace(".", "-"))
    if out is None:
        raise HTTPException(404, "沒有這檔美股的資料。網站追蹤標普 500、那斯達克 100、常用 ETF，和你登記或加自選的；剛加的要等下一次更新")
    return out


@app.get("/api/us/fx", dependencies=[Depends(check_key)])
def us_fx():
    """最近一天的美元兌台幣，持倉頁把美股換成台幣用。"""
    return ready(us_pages.fx(engine()), "美元匯率")


class UsPaperIn(BaseModel):
    capital: float = Field(gt=0)
    start_on: str | None = Field(default=None, max_length=10)  # 空白＝下一個美股交易日；same＝只改本金


@app.get("/api/us/paper", dependencies=[Depends(check_key)])
def us_paper_read(span: str | None = None):
    """美股模擬帳戶：幾種買大盤的比例、照 QQQ 200 日線規則，並排比。假錢，和台股的模擬帳戶分開。
    span＝看哪一段（all／five／year），只是看，不改存著的開始日。"""
    return ready(us_paper.view(engine(), span), "美股模擬帳戶")


@app.put("/api/us/paper", dependencies=[Depends(check_key)])
def us_paper_write(body: UsPaperIn):
    try:
        return us_paper.set_config(engine(), body.capital, body.start_on or None)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/us", dependencies=[Depends(check_key)])
def us_details(days: int = 260):
    """美股細節：策略的回測對照、今天各自的建議部位、QQQ 與 200 日線走勢。
    TQQQ 波動度版第三輪移除：每天不算，回測只留一行數字標「已移除，只留對照」（status＝removed）。"""
    e = engine()
    bt = json.loads(US_BACKTEST_PATH.read_text(encoding="utf-8")) if US_BACKTEST_PATH.exists() else {}
    for s in bt.get("strategies") or []:
        sid = s.get("id", "")
        s.update(label(sid, s.get("name")))  # 名字照 sitenames.DISPLAY_NAMES（拿掉「使用中」這類舊字），加長期／量化
        # 狀態對應在 siteinfo.us_strategy_status（有測試）：QQQ 標「待你確認有沒有照做」、QLD 寫清楚沒有模擬帳戶
        s.update(siteinfo.us_strategy_status(sid, bool(s.get("main")), REMOVED_REFERENCE.get(sid),
                                             experiment(sid) if sid in EXPERIMENTS else None))
    md = db.read_df(e, select(db.us_daily).order_by(db.us_daily.c.date.desc()).limit(days))
    history = []
    for r in records(md.iloc[::-1]):
        d = json.loads(r["detail"]) if isinstance(r["detail"], str) else (r["detail"] or {})
        history.append({"date": r["date"], "on": bool(r["on"]), "qqq": d.get("qqq"), "ma200": d.get("ma200")})
    latest = us_latest(e)
    today_w = {}
    if latest:
        alt = latest["detail"].get("alternatives") or {}
        today_w = {"qqq_200ma": latest["exposure"], "qld_vol": alt.get("QLD")}  # TQQQ 版已移除，不算今天的部位
    return {"backtest": bt, "today": today_w, "date": latest["date"] if latest else None, "history": history,
            "research": siteinfo.research_rows("us"),
            "rule": siteinfo.us_rule_state(bool(latest["on"]), (latest["detail"] or {}).get("dist")) if latest else None}
