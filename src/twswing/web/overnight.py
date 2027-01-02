"""隔日沖紙上記錄：每天晚上（台股、美股資料都到了以後）挑一檔記下來，隔天結算。假錢、不下單。

    python -m twswing.web.overnight

規則寫死在 docs/overnight.md 和 config/overnight_registration.json，模型在 config/overnight_model.npz。
計算在 twswing.overnight（純函式），這裡只管：讀資料庫、抓 Yahoo 分 K 和除權息預告、存進 overnight_days、給網站看。

- 挑選存了就不改（只新增、不更新）；賣出那幾欄只從空的填一次。重複跑、同時跑兩個都一樣。
- 下一個交易日 09:00 還沒存進去的那天記「漏記」，不事後補。
- repo 是公開的：執行紀錄只印狀態、筆數和那筆內容的檢查碼，不印代號和價格。
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import logging
import os
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import select, update

from twswing.overnight import book, features, vote
from twswing.overnight.lock import allowed, current as current_lock
from twswing.overnight.model import MODEL_PATH, REGISTRATION_PATH, Model
from twswing.overnight.rules import (
    MAX_SAME, MIN_USABLE, VARIANTS, deadline, first_day, make_rows, still_held, us_session_before,
)
from twswing.web import attention, db
from twswing.web.trading_calendar import (
    TAIPEI, next_tw_day, prev_tw_day, saved_holidays, to_iso,
)

KV = "overnight"
KEEP_DAYS = 760  # 和資料庫留的一樣長
PICKED = ("variant", "date", "status", "stock_id", "pred", "price_1324", "buy", "n_over", "reason", "model_sha",
          "code_sha", "recorded_at")  # 檢查碼包含的欄位
EX_TWSE = "https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL"
EX_TPEX = "https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost"
LATE = "前一檔賣掉了沒還不知道"


@dataclass(frozen=True)
class Track:
    """一個版本自己的一套：表、kv、登記、模型、規則鎖。兩版的程式完全共用，紀錄互不相干。"""
    table: object
    kv: str
    is_vote: bool = False
    path: Path | None = None  # 登記檔；AI 版（overnight_ai.py）才給

    @property
    def verdict(self):
        return self.kv + "_verdict"

    @property
    def wait(self):
        return self.kv + "_wait"

    @property
    def count(self):
        return self.kv + "_count"


MAIN = Track(db.overnight_days, KV)
VOTE = Track(db.overnight_vote_days, "overnight_vote", is_vote=True)  # 投票版（docs/overnight-vote.md）
KV_VERDICT, KV_WAIT, KV_COMPARE = MAIN.verdict, MAIN.wait, "overnight_vote_compare"


def registration(tr: Track = MAIN) -> dict:
    return json.loads((tr.path or (vote.REGISTRATION_PATH if tr.is_vote else REGISTRATION_PATH)).read_text(encoding="utf-8"))


# ---------- 外面的資料 ----------

@contextlib.contextmanager
def quiet():
    """yfinance 失敗時會把代號印出來；紀錄是公開的，整段不印。"""
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        yield


def parse_ex(payload, day_key: str, id_key: str) -> set[tuple[str, str]] | None:
    """除權息預告表 → {(日期, 代號)}。空的或格式不對當成沒查到（None）。"""
    if not isinstance(payload, list) or not payload:
        return None
    out = {(to_iso(r.get(day_key, "")), str(r.get(id_key, "")).strip()) for r in payload if isinstance(r, dict)}
    out = {(d, s) for d, s in out if d and s}
    return out or None


class Sources:
    """真的去抓的那一份；測試換成假的。"""

    def __init__(self):
        from twswing.web.sources import Http
        self.http = Http(pause=1.0)

    def bars(self, ids: list[str], market: dict[str, str]) -> pd.DataFrame:
        """Yahoo 60 分 K，最近 3 個月。沒抓到的少幾檔沒關係，夠不夠由外面看比例。"""
        import yfinance as yf
        sfx = {s: (".TWO", ".TW") if market.get(s) == "tpex" else (".TW", ".TWO") for s in ids}
        got: dict[str, pd.DataFrame] = {}
        for batch, alt in ((100, 0), (50, 0), (20, 1), (10, 0)):  # 第三輪試另一個字尾（換過市場的）
            miss = [s for s in ids if s not in got]
            for i in range(0, len(miss), batch):
                m = {s + sfx[s][alt]: s for s in miss[i:i + batch]}
                try:
                    with quiet():
                        q = yf.download(list(m), interval="60m", period="3mo", progress=False, auto_adjust=False,
                                        actions=False, group_by="ticker", threads=8)
                except Exception:  # noqa: BLE001
                    continue
                for t, s in m.items():
                    if isinstance(q.columns, pd.MultiIndex) and t in q.columns.get_level_values(0):
                        d = q[t].dropna(subset=["Open", "Close"])
                        if len(d):
                            got[s] = d
            if len(got) == len(ids):
                break
            time.sleep(3)
        rows = []
        for s, d in got.items():
            ix = d.index.tz_convert("Asia/Taipei")
            rows.append(pd.DataFrame({
                "sid": int(s), "ymd": (ix.year * 10000 + ix.month * 100 + ix.day).to_numpy(),
                "hm": (ix.hour * 100 + ix.minute).to_numpy(),
                **{k[0].lower(): d[k].to_numpy(float) for k in ("Open", "High", "Low", "Close", "Volume")}}))
        return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()

    def us(self, start: str, session: str) -> pd.DataFrame:
        """五檔美股指標的還原收盤。Yahoo 沒有 session 那天就改問 FinMind。"""
        from twswing.web.us_daily import fetch_finmind, fetch_yfinance
        best = pd.DataFrame()
        for fn in (fetch_yfinance, fetch_finmind):
            try:
                with quiet():
                    df = fn(list(features.US), start)
            except Exception:  # noqa: BLE001
                continue
            if us_ready(df, session):
                return df
            best = df if best.empty else best
        return best

    def ex_lists(self) -> dict[str, set | None]:
        """上市、上櫃的除權息預告；抓不到的是 None。"""
        out = {}
        for m, url, a, b in (("twse", EX_TWSE, "Date", "Code"),
                             ("tpex", EX_TPEX, "ExRrightsExDividendDate", "SecuritiesCompanyCode")):
            try:
                out[m] = parse_ex(self.http.json(url), a, b)
            except Exception:  # noqa: BLE001
                out[m] = None
        return out

    def ask_ex(self, sid: str, day: str) -> bool | None:
        """預告表抓不到時問 FinMind：sid 在 day 是不是除權息。問不到回 None。"""
        from twswing.data.finmind import FinMindClient
        try:
            client = FinMindClient(os.environ.get("FINMIND_TOKEN"), backoff_402=(10, 30), log=lambda text: None)
            df = client.fetch("TaiwanStockDividend", data_id=sid,
                              start_date=(date.fromisoformat(day) - timedelta(days=500)).isoformat())
        except Exception:  # noqa: BLE001
            return None
        cols = [c for c in df.columns if c.endswith("ExDividendTradingDate")]
        if df.empty:
            return False  # 這檔近一年多沒有配息
        return bool((df[cols] == day).any().any()) if cols else None


class Shared:
    """同一次執行裡兩版用同一份抓回來的資料：比較才公平，也不多抓一次。"""

    def __init__(self, src):
        self.src, self.http, self.kept = src, src.http, {}

    def _once(self, name, *args):
        key = (name, json.dumps(args, sort_keys=True))
        if key not in self.kept:
            self.kept[key] = getattr(self.src, name)(*args)
        return self.kept[key]

    def bars(self, ids, market):
        return self._once("bars", ids, market)

    def us(self, start, session):
        return self._once("us", start, session)

    def ex_lists(self):
        return self._once("ex_lists")

    def ask_ex(self, sid, day):
        return self._once("ask_ex", sid, day)


def us_ready(df: pd.DataFrame, session: str) -> bool:
    return not df.empty and set(features.US) <= set(df.loc[df["date"] == session, "stock_id"])


# ---------- 讀資料庫 ----------

def read_market(engine, day: str) -> dict[str, pd.DataFrame]:
    """day 以前（含）的日 K、法人、公司行動、股票清單。有設 MIRROR_DB 就用每日更新留的本機那份，只從正式資料庫補最近幾天。"""
    since = (date.fromisoformat(day) - timedelta(days=KEEP_DAYS)).isoformat()
    if path := os.environ.get("MIRROR_DB"):
        mirror = db.get_engine(f"sqlite:///{path}")
        db.sync_mirror(engine, mirror, since, (date.fromisoformat(day) - timedelta(days=10)).isoformat())
        engine = mirror
    q = lambda t: db.read_df(engine, select(t).where(t.c.date >= since).where(t.c.date <= day))  # noqa: E731
    return {"prices": q(db.prices), "actions": q(db.corporate_actions), "inst": q(db.institutional),
            "stocks": db.read_df(engine, select(db.stocks))}


def rows_of(engine, variant: str | None = None, tr: Track = MAIN) -> pd.DataFrame:
    T = tr.table
    q = select(T).order_by(T.c.date)
    df = db.read_df(engine, q.where(T.c.variant == variant) if variant else q)
    return df.astype(object).where(df.notna(), None)


def trading_days(engine, start: str, end: str) -> list[str]:
    p = db.prices
    df = db.read_df(engine, select(p.c.date).where(p.c.stock_id == "TAIEX", p.c.date >= start, p.c.date <= end))
    return sorted(df["date"])


# ---------- 存 ----------

def code_sha() -> str:
    if v := os.environ.get("GITHUB_SHA"):
        return v
    h = hashlib.sha256()
    for f in [*sorted(Path(features.__file__).parent.glob("*.py")), Path(__file__)]:
        h.update(f.read_bytes())
    return h.hexdigest()


def row_sha(r: dict) -> str:
    """挑選那幾欄的檢查碼。從資料庫讀出來再算一次要一樣（時間一律換成 UTC、到秒）。"""
    def plain(x):
        if not isinstance(x, datetime):
            return x
        x = x if x.tzinfo else x.replace(tzinfo=timezone.utc)  # SQLite 不存時區
        return x.astimezone(timezone.utc).isoformat(timespec="seconds")
    v = {k: plain(r.get(k)) for k in PICKED}
    v["n_over"] = None if v["n_over"] is None else int(v["n_over"])  # 有空格的整數欄，讀出來會變小數
    return hashlib.sha256(json.dumps(v, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


SOLD = ("sell_date", "sell", "sell_at", "gross", "net", "net_slip2", "net_full_fee")


def settle_sha(r: dict) -> str | None:
    """賣出那幾欄的檢查碼，接著挑選的檢查碼算；還沒賣是 None。"""
    if r.get("sell_date") is None:
        return None
    v = [r.get("sha"), *(r[k] if k in ("sell_date", "sell_at") or r.get(k) is None else float(r[k]) for k in SOLD)]
    return hashlib.sha256(json.dumps(v, ensure_ascii=False).encode()).hexdigest()


def save_rows(engine, rows: list[dict], tr: Track = MAIN) -> bool:
    """一天的三列一起新增；已經有的不動。回傳這次有沒有存進去。"""
    T = tr.table
    cols = [c.name for c in T.columns]
    with engine.begin() as conn:
        for r in rows:  # 順序固定、第一列是 main：同時跑時後到的在這裡就停，整組都不會寫
            stmt = db._insert(engine, T).values({c: r.get(c) for c in cols})
            stmt = stmt.on_conflict_do_nothing(index_elements=["variant", "date"]).returning(T.c.variant)
            if conn.execute(stmt).first() is None:
                return False
    return True


def set_once(engine, key: str, value) -> dict:
    """kv 裡沒有才寫，回傳最後在裡面的那一份。"""
    stmt = db._insert(engine, db.kv).values(key=key, value=value, updated_at=datetime.now(timezone.utc))
    with engine.begin() as conn:
        conn.execute(stmt.on_conflict_do_nothing(index_elements=["key"]))
    return db.get_kv(engine, key)


def settle(engine, reg: dict, data: dict, upto: str, now: datetime, tr: Track = MAIN) -> tuple[int, set[str]]:
    """還沒賣掉的，資料到 upto 為止賣得掉就填賣出那幾欄（只填空的）。
    回傳（結算幾筆、哪幾種做法看不出賣掉了沒：漲跌大得不合理，可能漏了分割、減資）。"""
    T = tr.table
    df = rows_of(engine, tr=tr)
    n, unclear = 0, set()
    for r in df[(df["status"] == "bought") & df["sell_date"].isna() & (df["date"] < upto)].to_dict("records"):
        px, ca = (data[k][(data[k]["stock_id"] == r["stock_id"]) & (data[k]["date"] <= upto)] for k in ("prices", "actions"))
        after = [d for d in trading_days(engine, r["date"], upto) if d > r["date"]]
        end = after[:book.MAX_WAIT][-1] if after else upto  # 晚跑也只看到第 10 個交易日，結果才不會跟著跑的時間變
        s = (book.sell(px[px["date"] <= end], ca[ca["date"] <= end], r["date"], r["buy"])
             or book.forced(px, ca, r["date"], r["buy"], after))
        if s is None:
            if book.broken(px, ca, r["date"]):
                unclear.add(r["variant"])
            continue
        c = reg["costs"]
        x = {"sell_date": s.date, "sell": s.price, "sell_at": s.at, "gross": s.gross, "net": book.net(s.gross, c["main"]),
             "net_slip2": book.net(s.gross, c["slip2"]), "net_full_fee": book.net(s.gross, c["full_fee"])}
        mark = settle_sha({**r, **x})
        with engine.begin() as conn:
            k = conn.execute(update(T).where(T.c.variant == r["variant"], T.c.date == r["date"], T.c.sell_date.is_(None)).values(
                **x, settle_sha=mark, settled_at=now)).rowcount
        n += k
        if k:
            print(f"  {r['date']} {r['variant']}：賣掉 sha256 {mark}")
    return n, unclear


def stamp(rows: list[dict], now: datetime, model_sha: str) -> list[dict]:
    now = now.astimezone(timezone.utc).replace(microsecond=0)
    for r in rows:
        r.update(model_sha=model_sha, code_sha=code_sha(), recorded_at=now)
        r["sha"] = row_sha(r)
    return rows


# ---------- 注意股、處置股名單 ----------

def save_attention(engine, http, day: str, next_day: str, now: datetime) -> str:
    """把 day 的四份名單留一份。晚上 9 點以後抓到的才是最後版本，之前的之後會補成最後版本；最後版本不再改。"""
    A = db.attention_days
    have = db.read_df(engine, select(A.c.list, A.c.final).where(A.c.date == day))
    done = set(have.loc[have["final"].astype(bool), "list"])
    if done >= set(attention.LISTS):
        return "收齊"
    cut = datetime.fromisoformat(day).replace(tzinfo=TAIPEI) + timedelta(hours=attention.FINAL_HOUR)
    saved = attention.load(engine)
    got = {}
    if saved.get("date") == day:
        final = attention.final_lists(saved)
        got = {n: (saved["lists"].get(n, {}), datetime.fromisoformat(at), n in final) for n, at in saved["got"].items()}
    if any(n not in done and not (n in got and got[n][2]) for n in attention.LISTS) and (now >= cut or not got):
        lists, _ = attention.fetch(http, day, next_day)
        got.update({n: (v, now, now >= cut) for n, v in lists.items() if not (n in got and got[n][2])})
    db.upsert(engine, A, [
        {"date": day, "list": n, "got_at": at, "final": fin,
         "items": {s: {"until": x.get("until"), "text": x.get("text")} for s, x in v.items() if len(s) == 4 and s.isdigit()}}
        for n, (v, at, fin) in got.items() if n not in done])
    flag(engine, day, next_day)
    fin = done | {n for n, x in got.items() if x[2]}
    return "收齊" if fin >= set(attention.LISTS) else f"{len(fin)}/{len(attention.LISTS)}"


def flag(engine, day: str, next_day: str, tr: Track = MAIN) -> None:
    """在 day 挑的那幾列標注意股、處置股（只是標記，不影響挑選，也不在檢查碼裡）。"""
    A, T = db.attention_days, tr.table
    marks: dict[str, str] = {}
    df = db.read_df(engine, select(A.c.list, A.c["items"]).where(A.c.date == day))
    for n, items in sorted(zip(df["list"], df["items"]), key=lambda x: attention.LISTS[x[0]][2] == "disposal"):
        for s, x in (json.loads(items) if isinstance(items, str) else items or {}).items():
            if attention.LISTS[n][2] == "notice":
                marks[s] = "注意股"
            elif not x.get("until") or x["until"] >= next_day:
                marks[s] = "處置股"  # 兩種都有時寫處置股
    with engine.begin() as conn:
        for v, s in conn.execute(select(T.c.variant, T.c.stock_id).where(T.c.date == day, T.c.stock_id.is_not(None))).all():
            conn.execute(update(T).where(T.c.variant == v, T.c.date == day).values(flag=marks.get(s)))


# ---------- 過關、停止 ----------

def closed(df: pd.DataFrame, variant: str = "main") -> pd.DataFrame:
    return df[(df["variant"] == variant) & (df["status"] == "bought") & df["sell_date"].notna()]


def verdict(engine, reg: dict, start: str, today: str, tr: Track = MAIN) -> dict:
    """照登記的標準看一次；有結論就存下來，之後不再變。"""
    old = db.get_kv(engine, tr.verdict)
    if old:
        return old
    df = rows_of(engine, tr=tr)
    c, m = closed(df), df[df["variant"] == "main"]
    v = book.judge(reg["judge"], start, today, c["net"].astype(float), c["net_slip2"].astype(float), len(m),
                   int((m["status"] == "missed").sum()))
    waiting = m[(m["status"] == "bought") & m["sell_date"].isna() & (m["date"] < today)]
    if v["state"] == "running" or (v["state"] != "stopped" and len(waiting)):  # 前面買的都賣完才定案
        return {"state": "running", "why": v["why"]}
    return set_once(engine, tr.verdict, {**v, "on": today})


# ---------- 投票版和上線版比 ----------

def pairs(engine, start: str) -> pd.DataFrame:
    """投票版開始以後，兩版都有記到、而且都賣完的交易日，一天一列。"""
    a, b = (rows_of(engine, "main", t) for t in (VOTE, MAIN))
    return vote.paired(a[a["date"] >= start], b[b["date"] >= start])


def compare(engine, reg: dict, today: str) -> dict:
    """照登記的標準比一次；有結論就存下來，之後不再變。"""
    if old := db.get_kv(engine, KV_COMPARE):
        return old
    start = (db.get_kv(engine, VOTE.kv) or {}).get("start")
    if not start:
        return {"state": "running"}
    left = pd.concat([rows_of(engine, "main", t) for t in (VOTE, MAIN)])
    waiting = ((left["status"] == "bought") & left["sell_date"].isna() & (left["date"] >= start) & (left["date"] < today)).any()
    v = vote.compare(reg["compare"], start, today, pairs(engine, start), bool(waiting))
    return v if v["state"] == "running" else set_once(engine, KV_COMPARE, {**v, "on": today})


def versus(engine, reg: dict, start: str | None, dates: list[str]) -> dict | None:
    """給網站看：同一段日子、同樣的交易日，兩版各多少。"""
    if not start:
        return None
    p = pairs(engine, start)
    if p.empty:
        return None
    end = db.get_kv(engine, KV_COMPARE) or {}
    side = lambda c: {"avg_day": float(p[c].mean()), "return": _total(p[c]), "max_drawdown": book.drawdown(p[c])}  # noqa: E731
    m = closed(rows_of(engine))
    m = m[m["date"] >= start]  # 線和投票版自己那條同一種畫法：從投票版開始那天起的每一筆；表格才只算同樣的日子
    cum = pd.Series(np.cumprod(1 + m["net"].to_numpy(float)) - 1, index=m["sell_date"].tolist())
    cum = cum[~cum.index.duplicated(keep="last")].reindex(dates).ffill().fillna(0.0)
    judge_on = book.add_months(start, reg["compare"]["months"])
    if end.get("state") is None and dates and dates[-1] >= judge_on:  # 天數不夠或還有沒賣掉的，延到最後期限
        judge_on = book.add_months(start, reg["compare"]["max_months"])
    both = p[p["vote_id"].notna() & p["main_id"].notna()]
    return {"state": end.get("state", "running"), "days": len(p), "both": len(both), "same": int((both["vote_id"] == both["main_id"]).sum()),
            "judge_on": judge_on, "vote": side("vote"), "main": side("main"),
            "main_curve": [{"date": d, "ret": round(float(v), 6)} for d, v in cum.items()]}


# ---------- 主流程 ----------

def pick(engine, reg: dict, model, src, data: dict, day: str, next_day: str, unknown: set[str] = frozenset(),
         tr: Track = MAIN) -> tuple[list[dict] | None, str]:
    """算 day 這天的三列；資料還不夠回傳（None, 原因）。unknown：前一檔賣掉了沒還不知道的對照做法，那列記漏記。"""
    held = {v: still_held(rows_of(engine, tr=tr), v, day) for v in VARIANTS}
    session = us_session_before(day)
    us = src.us((date.fromisoformat(day) - timedelta(days=30)).isoformat(), session)
    if not us_ready(us, session):
        return None, "美股資料還沒到"
    st = data["stocks"]
    market = dict(zip(st["stock_id"], st["market"]))
    first, more = features.pool_ids(day, data["prices"])
    bars = src.bars(first + more, market)
    if bars.empty:
        return None, "盤中資料沒抓到"
    F = features.compute(day, next_day, data["prices"], data["actions"], data["inst"], st, us, bars[bars["ymd"] <= int(day.replace("-", ""))])
    if F.usable < MIN_USABLE:
        return None, f"盤中資料只有 {F.usable:.0%}"
    if F.same_as_close > MAX_SAME:
        return None, "盤中資料混到收盤價"
    rows = make_rows(day, next_day, F, model, reg, market, src.ex_lists(), lambda s: src.ask_ex(s, next_day), held)
    rows = [{"variant": r["variant"], "date": day, "status": "missed", "reason": LATE} if r["variant"] in unknown else r for r in rows]
    return rows, f"盤中資料 {F.usable:.0%}"


def run(engine=None, src=None, now=None, model_path=MODEL_PATH, reg: dict | None = None, tr: Track = MAIN) -> int:
    """now：給測試用的時鐘（呼叫一次回一個時間）。tr：哪一版。"""
    from twswing.web.daily import get_incomplete, last_market_day
    clock = now or (lambda: datetime.now(timezone.utc))
    engine = engine or db.get_engine()
    db.init_db(engine)
    reg = reg or registration(tr)
    model = vote.load(sha=reg["model_sha256"]) if tr.is_vote else Model.load(model_path, reg["model_sha256"])
    rule_sha, amendments = current_lock(*vote.LOCK) if tr.is_vote else current_lock()
    holidays = saved_holidays(db.get_kv(engine, "tw_holidays", {}))
    book_ = set_once(engine, tr.kv, {"start": first_day(clock(), holidays), "set_at": clock().isoformat(timespec="seconds"),
                                  "rules": [{"sha": rule_sha, "since": clock().isoformat(timespec="seconds")}]})
    start = book_["start"]
    if book_["rules"][-1]["sha"] != rule_sha:
        if not allowed(book_["rules"][-1]["sha"], rule_sha, amendments):
            print("規則和上次執行的不一樣，又沒有寫下原因：不記")
            return 1
        book_["rules"].append({"sha": rule_sha, "since": clock().isoformat(timespec="seconds")})
        db.set_kv(engine, tr.kv, book_)
    last = last_market_day(engine)
    if last is None or last < start:
        print(f"{start} 開始，還沒有那天的資料")
        return 0
    pending = get_incomplete(engine)
    df = rows_of(engine, tr=tr)
    had, kept = len(df), db.get_kv(engine, tr.count) or 0  # 上次有幾列：只會變多
    have = set(df.loc[df["variant"] == "main", "date"])
    days = trading_days(engine, start, last)
    opened = df[(df["status"] == "bought") & df["sell_date"].isna()]["date"]
    stop = db.get_kv(engine, tr.verdict) or {}
    active = lambda d: stop.get("state") != "stopped" or d < stop["on"]  # noqa: E731
    ready = ((db.get_kv(engine, "last_run", {}) or {}).get("date") == last and last not in pending
             and prev_tw_day(last, holidays) not in pending)
    todo = last not in have and active(last)
    src = src or Sources()
    data, late, unknown = None, "台股資料還沒收齊", set()
    if any(d < last for d in opened) or (todo and ready):
        data = read_market(engine, last)
    # 1. 結算：中間有還沒收齊的日子就只算到它前一天
    if data is not None and len(opened):
        bad = [d for d in pending if d > min(opened)]
        upto = last_market_day(engine, before=min(bad)) if bad else last
        n, unclear = settle(engine, reg, data, upto, clock(), tr)
        print(f"結算 {n} 筆")
        left = rows_of(engine, tr=tr)
        left = left[(left["status"] == "bought") & left["sell_date"].isna()]["date"]
        unknown |= unclear
        if any(p > d for p in pending for d in left):  # 不知道前一檔賣掉了沒，就不能說今天能不能買
            unknown |= set(VARIANTS)
        if "main" in unknown:
            ready, late = False, LATE
    # 2. 過了期限還沒記的：漏記
    wait = db.get_kv(engine, tr.wait) or {}
    for d in days:
        if d not in have and active(d) and clock() >= deadline(d, holidays):
            why = wait.get("reason") if wait.get("date") == d else None
            rows = [{"variant": v, "date": d, "status": "missed", "reason": why or "沒有在期限前跑完"} for v in VARIANTS]
            save_rows(engine, stamp(rows, clock(), model.sha), tr)
            have.add(d)
            print(f"{d} 漏記")
    # 3. 過關、停止
    v = verdict(engine, reg, start, last, tr)
    # 4. 今天的
    if last not in have and v["state"] != "stopped":
        rows, why = pick(engine, reg, model, src, data, last, next_tw_day(last, holidays), unknown, tr) if ready and data is not None \
            else (None, late)
        if rows is None or clock() >= deadline(last, holidays):
            db.set_kv(engine, tr.wait, {"date": last, "reason": why})
            print(f"{last} 先不記：{why}")
        else:
            new = save_rows(engine, stamp(rows, clock(), model.sha), tr)
            print(f"{last} {'記下' if new else '已經有了'}（{why}）")
            for r in rows if new else []:
                print(f"  {r['variant']}：{r['status']} sha256 {r['sha']}")
    # 5. 注意股、處置股名單（只標記，壞了不影響上面）
    for d in days[-5:]:
        try:
            if tr.is_vote:  # 名單上線版已經存了，這裡只標
                flag(engine, d, next_tw_day(d, holidays), tr)
                continue
            print(f"{d} 注意股、處置股名單 {save_attention(engine, src.http, d, next_tw_day(d, holidays), clock())}")
        except Exception as err:  # noqa: BLE001
            print(f"{d} 注意股、處置股名單沒存：{type(err).__name__}")
    if tr.is_vote:
        compare(engine, reg, last)
    df = rows_of(engine, tr=tr)
    m = df[df["variant"] == "main"]
    broken = sum(row_sha(x) != x["sha"] or settle_sha(x) != x["settle_sha"] for x in df.to_dict("records")) + max(kept - had, 0)
    if broken:
        print(f"有 {broken} 列和當初存的不一樣，或不見了")
    db.set_kv(engine, tr.count, max(kept, len(df)))
    print(f"狀態 {v['state']}；main {len(m)} 天，" + "、".join(f"{k} {n}" for k, n in m["status"].value_counts().items())
          + f"；賣完 {len(closed(df))} 筆")
    return 1 if broken else 0


def main() -> int:
    """先記上線版，再記投票版，最後把 AI 版中午的決定記成帳；哪一版出錯都不影響其他版。"""
    src, bad = Shared(Sources()), 0
    for tr in (MAIN, VOTE):
        try:
            if tr.is_vote:
                print("—— 投票版")
            bad |= run(src=src, tr=tr)
        except Exception as exc:  # noqa: BLE001 訊息裡可能有代號或整列內容，只印在哪裡、哪一種
            print("".join(traceback.format_tb(exc.__traceback__)), end="", file=sys.stderr)
            print(type(exc).__name__, file=sys.stderr)
            bad = 1
    try:
        from twswing.web import overnight_ai  # 放在這裡才 import：AI 版壞了，上面兩版照常
        bad |= overnight_ai.run(src=src)
    except Exception as exc:  # noqa: BLE001
        print("".join(traceback.format_tb(exc.__traceback__)), end="", file=sys.stderr)
        print(type(exc).__name__, file=sys.stderr)
        bad = 1
    return bad


# ---------- 給網站看 ----------

STATE_TEXT = {"waiting": "尚未開始", "running": "進行中", "passed": "通過", "failed": "未通過", "stopped": "已停止",
              "unclear": "交易筆數不足，無法判定"}
WHY_TEXT = {"avg": "平均報酬率沒有大於 0", "t": "報酬率可能只是運氣", "slip2": "買賣滑價各多 0.1% 就虧損", "missed": "缺少的天數太多",
            "drawdown": "最大跌幅超過 45%"}
MAX_ROWS = 120


def _mean(x):
    return float(np.mean(x)) if len(x) else None


def _total(x):
    return float(np.prod(1 + np.asarray(x, float)) - 1) if len(x) else None


def hold_0050(engine, start: str) -> pd.Series:
    """0050 從開始日收盤抱著、含息還原：日期 → 累積報酬。"""
    p, a = db.prices, db.corporate_actions
    d = db.read_df(engine, select(p).where(p.c.stock_id == "0050", p.c.date >= start, p.c.close > 0).order_by(p.c.date))
    if d.empty:
        return pd.Series(dtype=float)
    ca = db.read_df(engine, select(a).where(a.c.stock_id == "0050", a.c.date > start, a.c.before_price > 0, a.c.after_price > 0)
                    .order_by(a.c.date))
    f = features.base(d.assign(date=pd.to_datetime(d["date"]), open=d["open"].fillna(d["close"])),
                      ca.assign(date=pd.to_datetime(ca["date"])))
    c = f["C"] * f["F"]
    return pd.Series(c / c[0] - 1, index=d["date"].tolist())


def view(engine, tr: Track = MAIN) -> dict:
    reg = registration(tr)
    start = (db.get_kv(engine, tr.kv) or {}).get("start")
    df = rows_of(engine, tr=tr)
    m, done = df[df["variant"] == "main"], closed(df)
    x = done["net"].astype(float).to_numpy()
    win = x > 0
    hold = hold_0050(engine, start) if start else pd.Series(dtype=float)
    dates = list(hold.index) or sorted({start, *done["sell_date"]} - {None})
    cum = pd.Series(np.cumprod(1 + x) - 1, index=done["sell_date"].tolist()) if len(x) else pd.Series(dtype=float)
    cum = cum[~cum.index.duplicated(keep="last")].reindex(dates).ffill().fillna(0.0) if len(dates) else cum
    end = db.get_kv(engine, tr.verdict) or {}
    state = end.get("state") or ("running" if len(m) else "waiting")
    why = "、".join(WHY_TEXT[k] for k in (end.get("why") or "").split(",") if k in WHY_TEXT and state in ("failed", "stopped"))
    text = STATE_TEXT[state] + (f"：{why}" if why else "")
    if state == "waiting" and start:
        text = f"{int(start[5:7])}/{int(start[8:10])} 開始"
    data_date = max([*m["date"], *done["sell_date"]], default=None)
    judge_on = None
    if start:
        judge_on = book.add_months(start, reg["judge"]["months"])
        if state == "running" and data_date and data_date >= judge_on:  # 筆數不夠，延到最後期限
            judge_on = book.add_months(start, reg["judge"]["max_months"])
    count = m["status"].value_counts().to_dict()
    comp = lambda i, name, v: {"id": i, "name": name, "avg_net": _mean(v), "return": _total(v)}  # noqa: E731
    of = lambda v, c="net": closed(df, v)[c].astype(float).to_numpy()  # noqa: E731
    newest = m.sort_values("date", ascending=False).head(MAX_ROWS)
    ids = {s for s in newest["stock_id"] if s}
    names = {}
    if ids:
        s = db.read_df(engine, select(db.stocks.c.stock_id, db.stocks.c.name).where(db.stocks.c.stock_id.in_(sorted(ids))))
        names = dict(zip(s["stock_id"], s["name"]))
    keep = ("date", "status", "stock_id", "price_1324", "buy", "sell_date", "sell", "net", "flag", "reason", "sell_at")
    curve = lambda s: [{"date": d, "ret": round(float(v), 6)} for d, v in s.items()]  # noqa: E731
    return {
        "state": state, "state_text": text, "start_on": start, "judge_on": judge_on, "data_date": data_date,
        "name": reg["name"],
        "main": {
            "days": len(m), "bought": count.get("bought", 0), "closed": len(x), "wins": int(win.sum()),
            "win_rate": float(win.mean()) if len(x) else None, "avg_win": _mean(x[win]), "avg_loss": _mean(x[~win]),
            "avg_net": _mean(x), "return": _total(x), "max_drawdown": book.drawdown(x) if len(x) else None,
            "missed": count.get("missed", 0), "not_filled": count.get("not_filled", 0), "held": count.get("held", 0),
            "curve": curve(cum)},
        "hold0050": {"return": float(hold.iloc[-1]) if len(hold) else None, "curve": curve(hold)},
        "compare": [comp("slip2", "每邊多差 0.1%", of("main", "net_slip2")), comp("full_fee", "手續費不打折", of("main", "net_full_fee")),
                    comp("at1324", "買 13:24 的價", of("at1324")), comp("close_info", "用收盤價挑（實際做不到）", of("close_info"))],
        "rows": [{**{k: r[k] for k in keep}, "name": names.get(r["stock_id"])} for r in newest.to_dict("records")],
        **({"versus": versus(engine, reg, start, dates)} if tr.is_vote else {}),
    }


if __name__ == "__main__":
    sys.exit(main())
