"""前瞻檢查每天的工作（.github/workflows/forward.yml）：讀登記檔、備資料、跑 R、判定、存結果、放到網站。

    python -m twswing.web.forward_io run --market us --store store
    python -m twswing.web.forward_io run --market tw --db data/twswing.sqlite --mirror data/mirror.sqlite --store store
    python -m twswing.web.forward_io publish --store store        # 只有這一步碰資料庫：寫 kv「forward_status」一筆

- store 是 forward-results 分支（只放結果，不會讓網站重新部署）：status、events（只加）、closings、opens、runs、evidence（加密）。
- 台股正式結果只用每週「下載資料」存的 FinMind 完整資料庫；它之後的幾天用每日更新留的價格「暫算」，不寫事件、不月結。
- 每次正式結果都用兩版程式跑：鎖定版（從 r_lock.commit 取出來）和現行版，不一樣就兩版都判、取較嚴。
- 偵測日一律是執行當天，不收外部參數（M-p）。執行紀錄是公開的：不印價格、成交、報酬。
- 不讀使用者的持股、帳務；模擬帳戶對帳和即時運行天數（只影響談真錢之前的條件）這裡還沒做。
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import pickle
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping

import pandas as pd

from twswing import forward as fw
from twswing import forward_check as fc
from twswing import forward_data as data_
from twswing import forward_dist as fd
from twswing import forward_replay as fr
from twswing.data.us import nyse_open
from twswing.siteinfo import ROOT

REG = ROOT / "config" / "r6_forward_registration.json"
REG_SHA = ROOT / "config" / "r6_reg.sha256"
DIST, OC = ROOT / "results" / "r6_forward_dist.json", ROOT / "results" / "r6_forward_oc.json"
KV_KEY = "forward_status"
SA_URL = "https://stockanalysis.com/etf/{sid}/history/"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; tw-swing-lab daily)"}


class NotReady(RuntimeError):
    """資料還沒出來：這次不算，下一次再試。"""


# ---------------------------------------------------------------- 存檔（forward-results 分支）

class Store:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _p(self, name: str) -> Path:
        return self.root / "results" / name

    def read(self, name: str, default):
        p = self._p(name)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

    def write_all(self, files: Mapping[str, object], events: list[dict]) -> None:
        """先全部轉成文字，都沒問題才一起寫：不會寫到一半壞掉。獲利因子沒有賠錢的交易時是無限大，JSON 沒有這個數，寫成 null。"""
        text = {n: json.dumps(plain(o), ensure_ascii=False, indent=1, allow_nan=False) + "\n" for n, o in files.items()}
        lines = "".join(json.dumps(e, ensure_ascii=False, allow_nan=False) + "\n" for e in events)
        self._p("x").parent.mkdir(parents=True, exist_ok=True)
        for n, s in text.items():
            self._p(n).write_text(s, encoding="utf-8")
        with self._p("forward_events.jsonl").open("a", encoding="utf-8") as f:
            f.write(lines)

    def events(self) -> list[dict]:
        p = self._p("forward_events.jsonl")
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []

    def evidence(self, name: str, raw: bytes) -> None:
        """行情不能公開散布：回應檔、帳本壓縮加密後才存（金鑰同 scripts/market_data.sh）。"""
        if not os.environ.get("MARKET_KEY"):
            raise RuntimeError("沒有 MARKET_KEY，不能存查詢回應檔")
        p = self.root / "evidence" / f"{name}.gz.enc"
        p.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt", "-out", str(p),
                        "-pass", "env:MARKET_KEY"], input=gzip.compress(raw), check=True)

    def opens(self, market: str) -> dict:
        """查過的第二家開盤價（行情，不公開：和回應檔一樣加密存）。"""
        p = self.root / "evidence" / f"opens-{market}.gz.enc"
        if not p.exists():
            return {}
        raw = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-in", str(p),
                              "-pass", "env:MARKET_KEY"], capture_output=True, check=True).stdout
        return json.loads(gzip.decompress(raw))


def plain(x):
    if isinstance(x, Mapping):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    if hasattr(x, "item"):  # numpy 的數字
        x = x.item()
    return None if isinstance(x, float) and not math.isfinite(x) else x


# ---------------------------------------------------------------- 登記檔

def load_frozen() -> tuple[dict, str, dict, bytes, dict]:
    """(登記檔, 它的 sha, 分布, 分布原始 bytes, 作業特性)。沒凍結、sha 對不上、判定程式改過 → 停。"""
    raw = REG.read_bytes()
    reg = fw.load_registration(raw, REG_SHA.read_text(encoding="utf-8"))
    fw.require_frozen(reg)
    dist, oc = DIST.read_bytes(), OC.read_bytes()
    if fw._sha(dist) != reg["distribution"]["dist_sha"] or fw._sha(oc) != reg["oc"]["oc_sha"]:
        raise SystemExit("過去最差那條線的檔案和登記的檢查碼不一樣，不能判")
    for f, want in reg["judge_lock"]["files"].items():
        if fw._sha((ROOT / f).read_bytes()) != want:
            raise SystemExit(f"判定程式 {f} 和登記時不一樣：要先接上兩版都判、取較嚴（spec-v3 2.3），不能直接用新的判")
    return reg, fw._sha(raw), json.loads(dist), dist, json.loads(oc)


def locked_ledgers(reg: Mapping, payload: Mapping) -> dict[str, fr.Ledger]:
    """把 r_lock.commit 那版程式取出來，核對每個檔的 sha，另開一個行程跑。"""
    lock = reg["r_lock"]
    with tempfile.TemporaryDirectory() as tmp:
        root = (Path(tmp) / "locked").resolve()
        root.mkdir()
        tar = Path(tmp) / "src.tar"
        with tar.open("wb") as f:
            subprocess.run(["git", "archive", lock["commit"], "src"], cwd=ROOT, stdout=f, check=True)
        with tarfile.open(tar) as t:
            t.extractall(root, filter="data")
        for f, want in lock["files"].items():
            if fw._sha((root / f).read_bytes()) != want:
                raise SystemExit(f"取出來的鎖定版 {f} 和登記的檢查碼不一樣")
        src, dst = Path(tmp) / "in.pkl", Path(tmp) / "out.pkl"
        src.write_bytes(pickle.dumps({**payload, "reg": dict(reg), "root": str(root)}))
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LD_LIBRARY_PATH")}
        subprocess.run([sys.executable, str(ROOT / "src" / "twswing" / "forward_run.py"), str(src), str(dst)], check=True,
                       cwd=root, env={**env, "PYTHONPATH": str(root / "src")})
        return {k: fr.Ledger(**v) for k, v in pickle.loads(dst.read_bytes()).items()}


# ---------------------------------------------------------------- 第二來源的開盤價

def parse_stockanalysis(html: str) -> dict[str, float]:
    """歷史股價頁的表：{日期: 開盤}。欄位順序照表頭找，找不到就報錯（換版面了）。"""
    m = re.search(r"<table.*?</table>", html, re.S)
    text = lambda s: re.sub(r"<[^>]+>|<!--.*?-->", "", s, flags=re.S).strip()  # noqa: E731
    head = [text(x) for x in re.findall(r"<th[^>]*>(.*?)</th>", m.group(0), re.S)] if m else []
    if "Date" not in head or "Open" not in head:
        raise data_.DataProblem("StockAnalysis 的歷史股價表讀不出來")
    di, oi, out = head.index("Date"), head.index("Open"), {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(0), re.S):
        td = [text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(td) != len(head):
            continue
        try:
            d, v = datetime.strptime(td[di], "%b %d, %Y").date().isoformat(), float(td[oi].replace(",", ""))
        except ValueError:
            continue
        if v > 0:
            out[d] = v
    if not out:
        raise data_.DataProblem("StockAnalysis 的歷史股價表是空的")
    return out


def _get(url: str) -> bytes:
    import requests
    for k in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=40)
            if r.status_code == 200:
                return r.content
            why = f"HTTP {r.status_code}"
        except requests.RequestException as exc:
            why = type(exc).__name__
        time.sleep(3 * (k + 1))
    raise RuntimeError(f"抓不到（{why}）")


def second_opens(market: str, need: set[tuple[str, str]], saved: dict, store: Store, now: datetime, get=_get) -> tuple[dict, list[str]]:
    """還沒有的 (成交日, 股票) 去登記的第二家查開盤價。查不到就先空著（那筆算未驗），下次再查；不換別家。"""
    out, notes = dict(saved), []
    todo = sorted(k for k in need if f"{k[0]}|{k[1]}" not in out)
    stamp = now.astimezone(fc.TAIPEI).isoformat(timespec="seconds")

    def keep(d: str, sid: str, v: float, source: str, raw: bytes, name: str) -> None:
        out[f"{d}|{sid}"] = {"open": v, "source": source, "queried_at": stamp, "response_file": name, "response_sha256": fw._sha(raw)}
    if market == "us":
        for sid in sorted({s for _, s in todo}):
            try:
                raw = get(SA_URL.format(sid=sid.lower()))
                table = parse_stockanalysis(raw.decode("utf-8", "replace"))
            except (RuntimeError, data_.DataProblem) as exc:
                notes.append(f"{sid} 第二家開盤價：{exc}")
                continue
            hit = [d for d, s in todo if s == sid and d in table]
            name = f"stockanalysis-{sid}-{stamp[:10]}"
            if hit:
                store.evidence(name, raw)
            for d in hit:
                keep(d, sid, table[d], "stockanalysis", raw, name)
            lack = sum(1 for d, s in todo if s == sid and d not in table)
            if lack:
                notes.append(f"{sid} 有 {lack} 筆成交日不在第二家的頁面上")
        return out, notes
    from twswing.web.sources import parse_tpex_quotes, parse_twse_quotes, same_day
    for d in sorted({x for x, _ in todo}):
        left = {s for x, s in todo if x == d}
        for source, url, parse in (
                ("twse", f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&date={d.replace('-', '')}&type=ALLBUT0999",
                 parse_twse_quotes),
                ("tpex", f"https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?date={d.replace('-', '/')}&type=EW&id=&response=json",
                 parse_tpex_quotes)):
            if not left:
                break
            try:
                raw = get(url)
                df = parse(same_day(json.loads(raw), d.replace("-", "")), d)
            except (RuntimeError, ValueError) as exc:
                notes.append(f"{d} {source} 開盤價：{exc}")
                continue
            time.sleep(3)
            got = {str(r.stock_id): float(r.open) for r in df.itertuples() if str(r.stock_id) in left and pd.notna(r.open) and r.open > 0} \
                if not df.empty else {}
            if got:
                name = f"{source}-{d}"
                store.evidence(name, raw)
                for s, v in got.items():
                    keep(d, s, v, source, raw, name)
                left -= set(got)
        if left:
            notes.append(f"{d} 有 {len(left)} 筆還查不到第二家的開盤價")
    return out, notes


def split_basis(opens: Mapping[str, Mapping], splits: Mapping[str, list[tuple[str, float]]]) -> dict[str, dict]:
    """美股兩家都把分割以前的價格往回換：查完之後才發生的分割，存著的開盤價也要換成同一個基準。"""
    out = {}
    for k, v in opens.items():
        r, asked = 1.0, datetime.fromisoformat(v["queried_at"]).astimezone(fc.NEW_YORK).date().isoformat()
        for d, x in splits.get(k.split("|")[1], ()):
            if d > asked:
                r *= x
        out[k] = {**v, "open": v["open"] / r}
    return out


# ---------------------------------------------------------------- 跑一個市場

def last_us_session(now: datetime) -> str:
    """紐約已經收盤（多等半小時）的最後一個交易日。"""
    ny = now.astimezone(fc.NEW_YORK)
    d = ny.date() if (ny.hour, ny.minute) >= (16, 30) else ny.date() - timedelta(days=1)
    while not nyse_open(d.isoformat()):
        d -= timedelta(days=1)
    return d.isoformat()


def commit(store: Store, market: str, reg_sha: str, r: dict, now: datetime, formal: bool, notes: list[str]) -> None:
    st = store.read("forward_status.json", {"rows": []})
    rows = {**{x["id"]: x for x in st["rows"]}, **r["rows"]}
    old = (st.get("markets") or {}).get(market, {})
    st["rows"] = [rows[i] for ids in fc.MARKET_IDS.values() for i in ids if i in rows]
    st["registration_sha"] = reg_sha
    st.setdefault("markets", {})[market] = {
        "through": r["through"], "formal_through": r["through"] if formal else old.get("formal_through"),
        "checked_at": now.astimezone(fc.TAIPEI).isoformat(timespec="seconds"), "notes": notes}
    files = {"forward_status.json": st, "forward_runs.json": {**store.read("forward_runs.json", {}), market: r["runs"]}}
    if formal:
        files["forward_closings.json"] = r["closings"]
    store.write_all(files, r["events"])


def judge(market: str, frozen, versions: dict, store: Store, now: datetime, formal: bool, closes, data_opens, splits=None,
          get=_get, close_through: str | None = None) -> None:
    reg, reg_sha, dist, dist_bytes, oc = frozen
    from twswing.status import EXPERIMENTS
    saved = store.opens(market)
    opens, notes = saved, []
    ids = fc.MARKET_IDS[market]
    if formal:
        need = {(str(f["date"]), str(f["sid"])) for v in versions.values() for i in ids for f in v[i].fills
                if f["side"] in ("buy", "sell")}
        opens, notes = second_opens(market, need, saved, store, now, get)
    use = split_basis(opens, splits or {})
    st = store.read("forward_status.json", {"rows": []})
    r = fc.run_market(market, reg=reg, reg_sha=reg_sha, dist=dist, dist_bytes=dist_bytes, oc=oc, versions=versions, closes=closes,
                      data_opens=data_opens, second_opens={i: use for i in ids}, prev={x["id"]: x for x in st["rows"]},
                      events=store.events(), closings=store.read("forward_closings.json", {}),
                      runs=store.read("forward_runs.json", {}).get(market, {}), now=now, formal=formal, close_through=close_through,
                      statuses={i: "paper" if i in EXPERIMENTS else "live" for i in ids})
    if formal and os.environ.get("MARKET_KEY"):
        body = {v: {k: vars(x) for k, x in lg.items()} for v, lg in versions.items()}
        store.evidence(f"ledgers-{market}-{r['through']}", json.dumps(body, ensure_ascii=False, default=str).encode("utf-8"))
        if opens != saved:
            store.evidence(f"opens-{market}", json.dumps(opens, ensure_ascii=False).encode("utf-8"))
    commit(store, market, reg_sha, r, now, formal, notes)
    for n in notes:
        print(f"- {n}")
    print(f"{'正式' if formal else '暫算'}：{market} 算到 {r['through']}，新事件 {len(r['events'])} 筆", flush=True)


def run_us(frozen, store: Store, now: datetime, fetch=None, get=_get) -> None:
    reg = frozen[0]
    want = last_us_session(now)
    done = (store.read("forward_status.json", {}).get("markets") or {}).get("us", {}).get("formal_through")
    if done and done >= want:
        print(f"美股已經算到 {done}")
        return
    px, rf, fx = (fetch or (lambda: (data_.fetch_us(), data_.fetch_fred("DTB3"), data_.fetch_fred("DEXTAUS"))))()
    if px["date"].max() < want:
        if not overdue(frozen, store, "us", now):
            raise NotReady(f"Yahoo 還沒有 {want} 的收盤")
        want = px["date"].max()  # 期滿後等太久了：照規則用現有的資料定案成無法判定
    try:
        px = data_.us_through(px, want)
    except data_.DataProblem:
        if not overdue(frozen, store, "us", now):
            raise
        want = data_.us_complete_until(px[px["date"] <= want])
        px = data_.us_through(px, want)
    rf, fx = rf[rf.index <= want], fx[fx.index <= want]
    frames = fr.us_frames(px)
    t0 = reg["experiments"]["qld_vol"]["t0"]
    days = [d for d in fd.us_calendar(frames) if t0 <= d <= want]
    cur = fr.run_us_replay(reg, fr.us_data_for(frames, want), days, rf, fx, exp_ids=fc.MARKET_IDS["us"])
    locked = locked_ledgers(reg, {"market": "us", "frames": frames, "cutoff": want, "days": days, "rf": rf, "fx": fx,
                                  "exp_ids": fc.MARKET_IDS["us"]})
    known = rf.dropna().index.max()  # 利率晚幾天才公布，之前先沿用前一筆：月底那天的利率出來了才結那個月，免得下次重算就變
    splits = {t: [(r.date, float(r.split)) for r in g.itertuples() if r.split > 0 and r.date > t0] for t, g in px.groupby("stock_id")}
    judge("us", frozen, {"locked": locked, "current": cur}, store, now, True, {t: f["close"].astype(float) for t, f in frames.items()},
          {t: f["open"].astype(float) for t, f in frames.items()}, splits, get, close_through=min(want, known))


def overdue(frozen, store: Store, market: str, now: datetime) -> bool:
    """有模擬實驗期滿了、過了上限（第 20 個交易日）還沒定案：資料再缺也要用手上有的算一次，照規則定案。"""
    reg, dist = frozen[0], frozen[2]
    today, done = now.astimezone(fc.TAIPEI).date().isoformat(), {e["strategy"] for e in store.events() if e["kind"] == "e9_verdict"}
    for i in fc.MARKET_IDS[market]:
        e = reg["experiments"][i]
        if e["kind"] == "paper" and i not in done and e["t_end"] < today:
            left = [d for d in fc.planned_days(e["t_end"], today, market, dist["calendar"]["tw_closed_after_t0"]) if d < today]
            if len(left) >= reg["thresholds"]["undetermined_grace_days"]:
                return True
    return False


def tw_expected(now: datetime, t0: str, closed) -> tuple[str, bool]:
    """(這時候該算到哪一天, 要不要是正式的)。平日晚上＝當天（暫算就好）；週末＝這週最後一個交易日，要完整資料庫。"""
    day = (now.astimezone(fc.TAIPEI) - timedelta(hours=12)).date()  # GitHub 晚開始、過了午夜還是算前一天的
    days = fc.planned_days(t0, day.isoformat(), "tw", closed)
    return (days[-1] if days else t0), day.weekday() >= 5


def opens_of(prices: pd.DataFrame, sids=("0050", "00631L")) -> dict[str, pd.Series]:
    return {s: prices[prices["stock_id"] == s].set_index("date")["open"].astype(float) for s in sids}


def splice(base: fr.TwData, mirror: str | Path, raw_stocks: pd.DataFrame) -> fr.TwData | None:
    """完整資料庫最後一天之後的日子，接上每日更新留的價格（只用來暫算）。沒有更新的日子 → None。"""
    import sqlite3
    last = base.cutoff
    # 網站資料庫的股票清單沒有下市日：這幾天才下市的當作還不知道，週日完整資料庫會補上
    conn = sqlite3.connect(f"{Path(mirror).resolve().as_uri()}?mode=ro", uri=True)
    try:
        px = pd.read_sql_query(f"SELECT {', '.join(data_.PRICE_COLS)} FROM prices WHERE date > ?", conn, params=(last,))
        ac = pd.read_sql_query(f"SELECT {', '.join(data_.ACTION_COLS)} FROM corporate_actions WHERE date > ?", conn, params=(last,))
        st = pd.read_sql_query("SELECT stock_id, name, market, industry FROM stocks", conn).assign(delisted_on=None)
    finally:
        conn.close()
    new = sorted(px.loc[px["stock_id"] == "TAIEX", "date"].unique())
    if not new:
        return None
    px, ac = px[px["date"].isin(new)], ac[ac["date"] <= new[-1]]
    st = pd.concat([raw_stocks, st[~st["stock_id"].astype(str).isin(set(raw_stocks["stock_id"].astype(str)))]], ignore_index=True)
    return data_.tw_data(pd.concat([base.prices, px], ignore_index=True), pd.concat([base.actions, ac], ignore_index=True), st, new[-1])


def run_tw(frozen, store: Store, now: datetime, db: str, mirror: str | None, workers: int, get=_get) -> None:
    import sqlite3
    reg = frozen[0]
    t0 = reg["experiments"]["breakout"]["t0"]
    since = (date.fromisoformat(t0) - timedelta(days=fr.tw_window_days(reg) + 30)).isoformat()
    today = now.astimezone(fc.TAIPEI).date().isoformat()
    try:
        base = data_.load_finmind(db, today, since)
    except data_.DataProblem:
        if not overdue(frozen, store, "tw", now):
            raise
        base = data_.load_finmind(db, data_.tw_complete_until(db, today), since)
    cal = fr.tw_calendar(base.prices)
    base = fr.TwData(base.prices, base.actions, cal[-1], stocks=base.stocks)
    conn = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)
    try:
        raw_stocks = pd.read_sql_query("SELECT stock_id, name, market, industry, delisted_on FROM stocks", conn)
    finally:
        conn.close()
    mk = (store.read("forward_status.json", {}).get("markets") or {}).get("tw", {})
    if cal[-1] <= t0:
        print(f"完整資料庫只到 {cal[-1]}，還沒有前瞻的日子")
    elif (mk.get("formal_through") or "") < cal[-1] or overdue(frozen, store, "tw", now):
        days = fr.tw_replay_days(base, t0, cal[-1])
        cur = fd.run_tw_windows(reg, base, [(t0, cal[-1])], workers=workers)[(t0, cal[-1])]
        locked = locked_ledgers(reg, {"market": "tw", "prices": base.prices, "actions": base.actions, "stocks": base.stocks,
                                      "cutoff": cal[-1], "days": days})
        judge("tw", frozen, {"locked": locked, "current": cur}, store, now, True, fd.closes_of(base.prices), opens_of(base.prices), get=get)
        mk = store.read("forward_status.json", {})["markets"]["tw"]
    if not mirror or not Path(mirror).exists():
        print("沒有每日更新留的價格，這次不暫算")
        return
    more = splice(base, mirror, raw_stocks)
    if more is None or more.cutoff <= max(mk.get("through") or "", t0):
        print(f"台股已經算到 {mk.get('through') or t0}")
        return
    cur = fd.run_tw_windows(reg, more, [(t0, more.cutoff)], workers=workers)[(t0, more.cutoff)]
    judge("tw", frozen, {"current": cur}, store, now, False, fd.closes_of(more.prices), opens_of(more.prices))


def publish(store: Store) -> None:
    from twswing.web import db
    engine = db.get_engine(os.environ["DATABASE_URL"])
    st = store.read("forward_status.json", None)
    if st is None:
        print("還沒有任何結果")
        return
    db.set_kv(engine, KV_KEY, st)
    print("網站的前瞻檢查更新了")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="前瞻檢查")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--market", choices=("tw", "us"), required=True)
    r.add_argument("--store", required=True)
    r.add_argument("--db")
    r.add_argument("--mirror")
    r.add_argument("--last", action="store_true", help="今天最後一次機會：資料還沒出來就算失敗")
    r.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    p = sub.add_parser("publish")
    p.add_argument("--store", required=True)
    a = ap.parse_args(argv)
    store = Store(a.store)
    if a.cmd == "publish":
        publish(store)
        return 0
    frozen, now = load_frozen(), datetime.now(timezone.utc)
    try:
        if a.market == "us":
            run_us(frozen, store, now)
        else:
            run_tw(frozen, store, now, a.db, a.mirror, a.workers)
            want, formal = tw_expected(now, frozen[0]["experiments"]["breakout"]["t0"], frozen[2]["calendar"]["tw_closed_after_t0"])
            got = (store.read("forward_status.json", {}).get("markets") or {}).get("tw", {}).get("formal_through" if formal else "through")
            if (got or "") < want:
                raise NotReady(f"台股{'正式' if formal else ''}只算到 {got or '還沒開始'}，該到 {want}（遇到颱風假不用管）")
    except NotReady as exc:
        print(f"{exc}，{'今天沒算到' if a.last else '晚一點再試'}")
        return int(a.last)
    return 0


if __name__ == "__main__":
    sys.exit(main())
