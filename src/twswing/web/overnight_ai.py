"""隔日沖 AI 版（docs/overnight-ai.md）：中午請 AI 從 10 檔裡挑一檔或不買，13:25 以前存好；晚上照收盤價記帳、結算。假錢、不下單。

    python -m twswing.web.overnight_ai        # 中午那次（overnight-ai.yml）：決定、存起來
    python -m twswing.web.overnight           # 晚上那次會順便把 AI 版的帳記好（run）

- 中午的決定只新增、不更新；過了 13:25 就不存，那天是漏記，不事後補。
- repo 是公開的：執行紀錄只印狀態和檢查碼，不印代號、價格、新聞和 AI 寫的理由。
- 還沒設定 AI 帳號（CLAUDE_CODE_OAUTH_TOKEN 或 ANTHROPIC_API_KEY）時什麼都不做，也不算開始。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import traceback
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import numpy as np
import pandas as pd
from sqlalchemy import select

from twswing.overnight import ai, book, features, vote
from twswing.overnight.lock import allowed, current as current_lock
from twswing.overnight.model import Model
from twswing.overnight.rules import MAX_ASK, MIN_USABLE, us_session_before
from twswing.web import db
from twswing.web import overnight as ov
from twswing.web.trading_calendar import TAIPEI, next_tw_day, prev_tw_day, saved_holidays, tw_open

AI = ov.Track(db.overnight_ai_days, "overnight_ai", path=ai.REGISTRATION_PATH)
KV_COMPARE, KV_MIDDAY = "overnight_ai_compare", "overnight_ai_midday"  # 後面那個：中午沒存成的原因
OPEN, CLOSE = (12, 30), (13, 25)  # 中午那次只在這段時間做事
KEYS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
YAHOO, CNA = "https://tw.stock.yahoo.com/rss", "https://feeds.feedburner.com/rsscna/finance"
LINK_HOSTS = {"tw.stock.yahoo.com", "tw.news.yahoo.com", "www.cna.com.tw", "feeds.feedburner.com"}
SHA_FIELDS = ("date", "status", "stock_id", "price", "why", "detail", "recorded_at")


# ---------- 外面的資料 ----------

def parse_rss(text: str, who: str, source: str) -> list[ai.News]:
    """RSS → 標題、時間、連結。沒寫時間的不要（不知道是不是決定以前發的）。"""
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("RSS 格式不對")
    out = []
    for it in ET.fromstring(text).iter("item"):
        try:
            t = parsedate_to_datetime(it.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        if t.tzinfo is None:
            continue
        link = (it.findtext("link") or "").strip()
        u = urlparse(link)
        out.append(ai.News(who, t.astimezone(TAIPEI).strftime("%Y-%m-%dT%H:%M"), ai.safe(it.findtext("title") or ""), source,
                           link if u.scheme == "https" and u.hostname in LINK_HOSTS else None))
    return out


class Sources(ov.Sources):
    def index(self, day: str) -> dict | None:
        """加權指數今天到現在。"""
        import yfinance as yf
        try:
            with ov.quiet():
                q = yf.download(["^TWII"], interval="60m", period="5d", progress=False, auto_adjust=False, actions=False, group_by="ticker")
            d = q["^TWII"].dropna(subset=["Open", "Close"])
        except Exception:  # noqa: BLE001
            return None
        ix = d.index.tz_convert("Asia/Taipei")
        d = d[(ix.strftime("%Y-%m-%d") == day) & (ix.hour * 100 + ix.minute < features.CUTOFF)]
        return None if d.empty else {"open": float(d["Open"].iloc[0]), "high": float(d["High"].max()), "low": float(d["Low"].min()), "close": float(d["Close"].iloc[-1])}

    def _feed(self, who, source, url, **params):
        for _ in range(2):
            try:
                r = self.http.session.get(url, params=params, headers={"User-Agent": "Mozilla/5.0 (compatible; tw-swing-lab)"}, timeout=15)
                if r.status_code == 200:
                    r.encoding = "utf-8"
                    return parse_rss(r.text, who, source)
            except Exception:  # noqa: BLE001
                pass
        return None

    def news(self, ids: dict[str, str]) -> tuple[list[ai.News], int, int]:
        """ids：A～J → 代號。回傳（全部標題、幾個來源沒抓到、總共幾個）。"""
        jobs = [(a, "Yahoo 股市", YAHOO, {"s": s}) for a, s in ids.items()] + [("大盤", "Yahoo 股市", YAHOO, {"category": "tw-market"}), ("大盤", "中央社", CNA, {})]
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda j: self._feed(j[0], j[1], j[2], **j[3]), jobs))
        return [x for g in got if g for x in g], sum(g is None for g in got), len(jobs)

    def ask(self, packet: str, reg: dict) -> dict:
        return ask(packet, reg)


# ---------- 問 AI ----------

def ask(packet: str, reg: dict) -> dict:
    """問一次。關掉所有工具、不讀任何設定、在空的資料夾裡跑，環境變數只給 AI 帳號：就算新聞標題叫它做事，它也只能回一份固定格式的答案。
    回傳 {"answer": 合格的回答或 None, "error", "usd"}。"""
    a = reg["ai"]
    with tempfile.TemporaryDirectory() as home:
        env = {"PATH": os.environ.get("PATH", ""), "HOME": home, "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
        key = next((k for k in KEYS if os.environ.get(k)), None)
        if key:
            env[key] = os.environ[key]
        cmd = [os.environ.get("CLAUDE_BIN", "claude"), "-p", "--model", a["model"], "--effort", a["effort"], "--tools", "", "--strict-mcp-config",
               "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence", "--max-budget-usd", str(a["max_usd_per_ask"]),
               "--system-prompt", ai.PROMPT_PATH.read_text(encoding="utf-8"), "--output-format", "json", "--json-schema", json.dumps(ai.SCHEMA)]
        try:
            r = subprocess.run(cmd, input=packet, capture_output=True, text=True, timeout=a["timeout_seconds"], cwd=home, env=env)
            out = json.loads(r.stdout)
        except subprocess.TimeoutExpired:
            return {"answer": None, "error": "太久沒回", "usd": None}
        except (OSError, ValueError):
            return {"answer": None, "error": "叫不動", "usd": None}
    if not isinstance(out, dict):
        return {"answer": None, "error": "格式不對", "usd": None}
    used = set(out.get("modelUsage") or {})
    usd = out.get("total_cost_usd")
    if out.get("is_error"):
        return {"answer": None, "error": "AI 那邊出錯", "usd": usd}
    if a["model"] not in used:  # 被換成別的型號就不算
        return {"answer": None, "error": "型號不對", "usd": usd}
    got = ai.valid(out.get("structured_output"))
    return {"answer": got, "error": None if got else "格式不對", "usd": usd}


# ---------- 中午：決定 ----------

def picks(engine) -> pd.DataFrame:
    df = db.read_df(engine, select(db.overnight_ai_picks).order_by(db.overnight_ai_picks.c.date))
    if len(df):
        df["detail"] = [json.loads(x) if isinstance(x, str) else x for x in df["detail"]]
    return df.astype(object).where(df.notna(), None)


def record_of(r: dict) -> dict:
    return {k: r.get(k) for k in SHA_FIELDS}


def broken_chain(df: pd.DataFrame) -> int:
    """中午的決定有幾筆和當初存的不一樣。"""
    prev, bad = None, 0
    for r in df.to_dict("records"):
        bad += r["prev_sha"] != prev or r["sha"] != ai.chain(prev, record_of(r))
        prev = r["sha"]
    return bad


def build(engine, src, reg: dict, day: str, holidays: set[str], now: datetime) -> tuple[dict | None, str]:
    """盤面＋新聞 → 題目。資料不夠回傳（None, 原因）。"""
    prev, nxt = prev_tw_day(day, holidays), next_tw_day(day, holidays)
    from twswing.web.daily import get_incomplete, last_market_day
    if last_market_day(engine) != prev or prev in get_incomplete(engine):
        return None, "前一天的台股資料還沒收齊"
    data = ov.read_market(engine, prev)
    session = us_session_before(day)
    us = src.us((date.fromisoformat(day) - timedelta(days=30)).isoformat(), session)
    if not ov.us_ready(us, session):
        return None, "美股資料還沒到"
    st = data["stocks"]
    market = dict(zip(st["stock_id"], st["market"]))
    index = src.index(day)
    if index is None:
        return None, "大盤沒抓到"
    first, more = features.pool_ids(prev, data["prices"])
    bars = src.bars(first + more, market)
    today = ai.today_rows(day, data["prices"], bars, index) if not bars.empty else pd.DataFrame(columns=["stock_id"])
    got = set(today["stock_id"])
    if len(got & set(first)) < MIN_USABLE * len(first):
        return None, "盤中資料沒抓到"
    prices = pd.concat([data["prices"][today.columns], today], ignore_index=True)
    F = features.compute(day, nxt, prices, data["actions"], data["inst"], st, us)
    lists, asked = src.ex_lists(), 0
    ex = {s for d, s in set().union(*[x for x in lists.values() if x]) if d in (day, nxt)}  # 今天除權息的，漲跌會算錯，也不挑
    live, voted = Model.load(), vote.load()
    while True:
        rows = ai.candidates(F, live, voted, ex, reg["rule"]["candidates"])
        unknown = [s for s in (str(F.stock_id[k]) for k in rows) if lists.get(market.get(s)) is None and s not in ex]
        if not unknown or asked >= MAX_ASK:
            break
        hit = {s for s in unknown if any(src.ask_ex(s, d) for d in (day, nxt))}  # 預告表抓不到才一檔一檔問，問不到的照留
        asked += len(unknown)
        if not hit:
            break
        ex |= hit
    if not rows:
        return None, "候選不到 10 檔"
    rows = ai.order(day, rows)
    ids = {a: str(F.stock_id[k]) for a, k in zip(ai.LETTERS, rows)}
    raw, failed, feeds = src.news(ids)
    if failed == feeds:
        return None, "新聞都沒抓到"
    clock = now.astimezone(TAIPEI)
    news = ai.pick_news(raw, f"{prev}T13:20", clock.strftime("%Y-%m-%dT%H:%M"))
    at = (clock - timedelta(minutes=20)).strftime("%H:%M")
    text = ai.packet(day, nxt, F, rows, prices, data["actions"], st, news, at)
    names = st.drop_duplicates("stock_id").set_index("stock_id")["name"]
    return {"text": text, "ids": ids, "names": {a: str(names[s]) for a, s in ids.items()}, "price": {a: float(F.close_px[k]) for a, k in zip(ai.LETTERS, rows)},
            "news": news, "failed": failed, "at": at}, "好了"


def noon(engine=None, src=None, now=None) -> int:
    """中午那次。now：給測試用的時鐘。"""
    clock = now or (lambda: datetime.now(timezone.utc))
    if src is None and not any(os.environ.get(k) for k in KEYS):
        print("還沒設定 AI 帳號：不做事")
        return 0
    engine = engine or db.get_engine()
    db.init_db(engine)
    reg = ov.registration(AI)
    rule_sha, amendments = current_lock(*ai.LOCK)
    holidays = saved_holidays(db.get_kv(engine, "tw_holidays", {}))
    t = clock().astimezone(TAIPEI)
    day, hm = t.date().isoformat(), (t.hour, t.minute)
    if not tw_open(t.date(), holidays) or not OPEN <= hm < CLOSE:
        print("現在不是決定的時間（交易日 12:30～13:25）：不做事")
        return 0
    saved = ov.set_once(engine, AI.kv, {"start": day, "set_at": clock().isoformat(timespec="seconds"), "rules": [{"sha": rule_sha, "since": day}]})
    if saved["rules"][-1]["sha"] != rule_sha:
        if not allowed(saved["rules"][-1]["sha"], rule_sha, amendments):
            print("規則和上次執行的不一樣，又沒有寫下原因：不記")
            return 1
        saved["rules"].append({"sha": rule_sha, "since": day})
        db.set_kv(engine, AI.kv, saved)
    old = picks(engine)
    if day in set(old["date"]) or (db.get_kv(engine, AI.verdict) or {}).get("state") == "stopped":
        print(f"{day} 已經有了，或已經停止")
        return 0

    def give_up(why):
        db.set_kv(engine, KV_MIDDAY, {"date": day, "reason": why})
        print(f"{day} 先不記：{why}")
        return 0
    q, why = build(engine, src or Sources(), reg, day, holidays, t)
    if q is None:
        return give_up(why)
    n = reg["ai"]["asks"]
    with ThreadPoolExecutor(n) as pool:
        got = list(pool.map(lambda _: (src or Sources()).ask(q["text"], reg), range(n)))
    d = ai.decide([g["answer"] for g in got], reg["ai"]["need"])
    print(f"問了 {n} 次，{sum(g['answer'] is not None for g in got)} 次有合格的回答" + "".join(f"；{g['error']}" for g in got if g["error"])
          + f"；估計 {sum(g['usd'] or 0 for g in got):.3f} 美元")
    if d["status"] == "missed":
        return give_up(d["why"])
    a = d["from"] or {}
    cite = [i for i in a.get("news", []) if 1 <= i <= len(q["news"])]
    row = {"date": day, "status": d["status"], "stock_id": q["ids"].get(d["pick"]), "price": q["price"].get(d["pick"]), "why": d["why"],
           "detail": {"at": q["at"], "cands": q["ids"], "votes": d["votes"], "answers": [g["answer"] for g in got],
                      "top3": [{**x, "stock_id": q["ids"][x["c"]], "name": q["names"][x["c"]]} for x in a.get("top3", [])], "against": a.get("against"),
                      "news": [{"title": q["news"][i - 1].title, "source": q["news"][i - 1].source, "at": q["news"][i - 1].at, "url": q["news"][i - 1].url} for i in cite],
                      "news_seen": len(q["news"]), "news_failed": q["failed"], "model": reg["ai"]["model"], "packet_sha": ai.chain(None, {"packet": q["text"]}),
                      "rule_sha": rule_sha, "code_sha": ov.code_sha()}}
    stamp = clock().astimezone(timezone.utc).replace(microsecond=0)
    if stamp.astimezone(TAIPEI).strftime("%Y-%m-%d %H:%M") >= f"{day} {CLOSE[0]}:{CLOSE[1]}":
        return give_up("過了 13:25 才算好")
    row["recorded_at"] = stamp.isoformat()
    row = json.loads(json.dumps(row, ensure_ascii=False))  # 和資料庫讀出來的同一個樣子，檢查碼才對得上
    row["prev_sha"] = old["sha"].iloc[-1] if len(old) else None
    row["sha"] = ai.chain(row["prev_sha"], record_of(row))
    T = db.overnight_ai_picks
    with engine.begin() as conn:
        new = conn.execute(db._insert(engine, T).values(row).on_conflict_do_nothing(index_elements=["date"]).returning(T.c.date)).first()
    print(f"{day} {'存好' if new else '已經有了'} {stamp.astimezone(TAIPEI):%H:%M:%S}" + (f" sha256 {row['sha']}" if new else ""))
    return 0


# ---------- 晚上：記帳 ----------

def entry(p: dict | None, day: str, data: dict, held: bool, reason: str | None) -> dict:
    """中午的決定 → 那天的一列帳。買的是當天收盤價；收盤鎖漲停當作買不到。"""
    r = {"variant": "main", "date": day}
    if p is None:
        return {**r, "status": "missed", "reason": reason or "中午沒有跑完"}
    if p["status"] == "none":
        return {**r, "status": "none", "reason": p["why"]}
    if held:
        return {**r, "status": "held", "reason": "前一檔還沒賣掉"}
    r.update(stock_id=p["stock_id"], price_1324=p["price"], reason=p["why"])
    d, ca = (data[k][data[k]["stock_id"] == p["stock_id"]] for k in ("prices", "actions"))
    d = d[(d["open"] > 0) & (d["close"] > 0) & (d["date"] <= day)].sort_values("date")
    if d.empty or str(d["date"].iloc[-1])[:10] != day:
        return {**r, "status": "not_filled"}
    ca = ca[(ca["before_price"] > 0) & (ca["after_price"] > 0) & (ca["date"] <= day)].sort_values("date", kind="stable")
    with np.errstate(all="ignore"):
        f = features.base(d.assign(date=pd.to_datetime(d["date"])), ca.assign(date=pd.to_datetime(ca["date"])))
    if f["C"][-1] >= f["LU"][-1] - features.EPS:
        return {**r, "status": "not_filled"}
    return {**r, "status": "bought", "buy": float(f["C"][-1])}


def run(engine=None, src=None, now=None) -> int:
    """晚上：照中午存好的決定記帳、結算。決定早就定了，晚幾天跑結果也一樣。"""
    from twswing.web.daily import get_incomplete, last_market_day
    from twswing.overnight.rules import still_held
    clock = now or (lambda: datetime.now(timezone.utc))
    engine = engine or db.get_engine()
    db.init_db(engine)
    start = (db.get_kv(engine, AI.kv) or {}).get("start")
    if not start:
        return 0  # 還沒開始：不出聲
    print("—— AI 版")
    reg = ov.registration(AI)
    rule_sha, _ = current_lock(*ai.LOCK)
    holidays = saved_holidays(db.get_kv(engine, "tw_holidays", {}))
    last, pending = last_market_day(engine), get_incomplete(engine)
    if last is None or last < start:
        print(f"{start} 開始，還沒有那天的資料")
        return 0
    df = ov.rows_of(engine, tr=AI)
    had, kept = len(df), db.get_kv(engine, AI.count) or 0
    P = picks(engine)
    of = {r["date"]: r for r in P.to_dict("records")}
    days = [d for d in ov.trading_days(engine, start, last)]
    cut = min([d for d in pending if d >= start], default="9999")  # 有一天還沒收齊，就先記到它前一天
    if (db.get_kv(engine, "last_run", {}) or {}).get("date") != last:
        cut = min(cut, last)
    todo, have = [d for d in days if d < cut], set(df["date"])
    if any(d not in have for d in todo) or ((df["status"] == "bought") & df["sell_date"].isna()).any():
        data = ov.read_market(engine, last)
        noon_ = db.get_kv(engine, KV_MIDDAY) or {}
        for d in todo:
            _, unclear = ov.settle(engine, reg, data, d, clock(), AI)
            v = ov.verdict(engine, reg, start, d, AI)
            if d in have or (v["state"] == "stopped" and d >= v.get("on", d)):
                continue
            if unclear:
                print(f"{d} 先不記：{ov.LATE}")
                break
            row = entry(of.get(d), d, data, still_held(ov.rows_of(engine, tr=AI), "main", d), noon_.get("reason") if noon_.get("date") == d else None)
            if ov.save_rows(engine, ov.stamp([row], clock(), rule_sha), AI):
                print(f"{d} 記下：{row['status']} sha256 {row['sha']}")
    v = ov.verdict(engine, reg, start, todo[-1], AI) if todo else {"state": "running"}
    for d in days[-5:]:
        try:
            ov.flag(engine, d, next_tw_day(d, holidays), AI)
        except Exception as err:  # noqa: BLE001
            print(f"{d} 注意股、處置股沒標：{type(err).__name__}")
    compare(engine, reg, last)
    df = ov.rows_of(engine, tr=AI)
    broken = sum(ov.row_sha(x) != x["sha"] or ov.settle_sha(x) != x["settle_sha"] for x in df.to_dict("records")) + max(kept - had, 0) + broken_chain(P)
    if broken:
        print(f"有 {broken} 筆和當初存的不一樣，或不見了")
    db.set_kv(engine, AI.count, max(kept, len(df)))
    print(f"狀態 {v['state']}；{len(df)} 天，" + "、".join(f"{k} {n}" for k, n in df["status"].value_counts().items()) + f"；賣完 {len(ov.closed(df))} 筆")
    return 1 if broken else 0


# ---------- 三版一起比 ----------

def pairs(engine, start: str, other: ov.Track) -> pd.DataFrame:
    a, b = (ov.rows_of(engine, "main", t) for t in (AI, other))
    return vote.paired(a[a["date"] >= start], b[b["date"] >= start]).rename(columns={"vote": "ai", "vote_id": "ai_id"})


def compare(engine, reg: dict, today: str) -> dict:
    """AI 版和上線版比，標準和投票版的一樣；有結論就存下來。"""
    if old := db.get_kv(engine, KV_COMPARE):
        return old
    start = (db.get_kv(engine, AI.kv) or {}).get("start")
    if not start:
        return {"state": "running"}
    left = pd.concat([ov.rows_of(engine, "main", t) for t in (AI, ov.MAIN)])
    waiting = ((left["status"] == "bought") & left["sell_date"].isna() & (left["date"] >= start) & (left["date"] < today)).any()
    v = vote.compare(reg["compare"], start, today, pairs(engine, start, ov.MAIN).rename(columns={"ai": "vote"}), bool(waiting))
    v = {**v, "state": "ai" if v["state"] == "vote" else v["state"]}
    return v if v["state"] == "running" else ov.set_once(engine, KV_COMPARE, {**v, "on": today})


def three(engine, reg: dict, start: str | None, dates: list[str]) -> dict | None:
    """給網站看：三版都有記到、都賣完的同樣幾天，各多少。"""
    if not start:
        return None
    p = pairs(engine, start, ov.MAIN).merge(pairs(engine, start, ov.VOTE).rename(columns={"main": "vote", "main_id": "vote_id"})[["date", "vote", "vote_id"]], on="date")
    if p.empty:
        return None
    end = db.get_kv(engine, KV_COMPARE) or {}
    judge_on = book.add_months(start, reg["compare"]["months"])
    if end.get("state") is None and dates and dates[-1] >= judge_on:
        judge_on = book.add_months(start, reg["compare"]["max_months"])
    side = lambda c: {"avg_day": float(p[c].mean()), "return": ov._total(p[c]), "max_drawdown": book.drawdown(p[c])}  # noqa: E731

    def line(tr):
        m = ov.closed(ov.rows_of(engine, tr=tr))
        m = m[m["date"] >= start]
        c = pd.Series(np.cumprod(1 + m["net"].to_numpy(float)) - 1, index=m["sell_date"].tolist())
        c = c[~c.index.duplicated(keep="last")].reindex(dates).ffill().fillna(0.0)
        return [{"date": d, "ret": round(float(v), 6)} for d, v in c.items()]
    both = p[p["ai_id"].notna() & p["main_id"].notna()]
    return {"state": end.get("state", "running"), "days": len(p), "both": len(both), "same": int((both["ai_id"] == both["main_id"]).sum()), "judge_on": judge_on,
            "ai": side("ai"), "vote": side("vote"), "main": side("main"), "main_curve": line(ov.MAIN), "vote_curve": line(ov.VOTE)}


def view(engine) -> dict:
    o = ov.view(engine, AI)
    P = {r["date"]: r for r in picks(engine).to_dict("records")}
    keep = lambda p: {"why": p["why"], "at": p["detail"]["at"], "saved_at": datetime.fromisoformat(p["recorded_at"]).astimezone(TAIPEI).strftime("%H:%M"),  # noqa: E731
                      "votes": sum(v == p_pick(p) for v in p["detail"]["votes"]), "asks": len(p["detail"]["votes"]), "against": p["detail"]["against"],
                      "top3": [{k: x[k] for k in ("stock_id", "name", "est", "good", "bad")} for x in p["detail"]["top3"]], "news": p["detail"]["news"]}
    for r in o["rows"]:
        r["ai"] = keep(P[r["date"]]) if r["date"] in P else None
    done = {r["date"] for r in o["rows"]}
    if P and (d := max(P)) not in done:  # 今天中午決定好了，晚上才記帳
        p = P[d]
        s = db.read_df(engine, select(db.stocks.c.name).where(db.stocks.c.stock_id == (p["stock_id"] or "")))
        o["rows"].insert(0, {"date": d, "status": "today" if p["status"] == "pick" else "none", "stock_id": p["stock_id"], "name": s["name"].iloc[0] if len(s) else None,
                             "price_1324": p["price"], "buy": None, "sell_date": None, "sell": None, "net": None, "flag": None, "reason": p["why"], "sell_at": None, "ai": keep(p)})
        o["state"], o["state_text"] = ("running", ov.STATE_TEXT["running"]) if o["state"] == "waiting" else (o["state"], o["state_text"])
    o["compare"] = [x for x in o["compare"] if x["id"] in ("slip2", "full_fee")]
    o["three"] = three(engine, ov.registration(AI), o["start_on"], [x["date"] for x in o["main"]["curve"]])
    return o


def p_pick(p: dict) -> str:
    """最後的決定是哪個代號（不買是 none）。"""
    return next((a for a, s in p["detail"]["cands"].items() if s == p["stock_id"]), "none")


def main() -> int:
    try:
        return noon()
    except Exception as exc:  # noqa: BLE001 訊息裡可能有代號或整份題目，只印在哪裡、哪一種
        print("".join(traceback.format_tb(exc.__traceback__)), end="", file=sys.stderr)
        print(type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
