"""前瞻檢查的試跑：把起點搬到過去，期限也在 2026-12-18 以前，從頭到尾照每天的工作（web/forward_io）跑一遍。

    python scripts/r6_rehearse.py --db data/twswing.sqlite --freeze freeze --out rehearsal

- 只用 2026-12-18 以前的資料，不是前瞻結果；登記檔、正式的結果分支都不碰（規則一樣，只有起點和期限不同）。
- 每一站都只給那天以前的資料，前後兩站算出來的帳本要對得起來：月結檢查碼變了（data_revised）就是偷看到後面，直接失敗。
- 這裡印的只有「走到哪一步、狀態是什麼」，不印價格、報酬。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT / "src"), str(ROOT / "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

import pandas as pd  # noqa: E402
import r6_freeze as z  # noqa: E402

from twswing import forward as fw  # noqa: E402
from twswing import forward_check as fc  # noqa: E402
from twswing import forward_data as data_  # noqa: E402
from twswing import forward_dist as fd  # noqa: E402
from twswing import forward_replay as fr  # noqa: E402
from twswing.web import db as webdb  # noqa: E402
from twswing.web import forward_io as io_  # noqa: E402

LAST = "2026-12-18"
TW = {"t0": "2025-12-08", "t_end": "2026-12-08", "hist": "2025-04-01"}
US = {"t0": "2026-06-08", "t_end": "2026-12-08"}
# 每一站：台北時間。台股是週日早上（完整資料庫剛存好），美股是早上（紐約收盤後）
TW_STOPS = ("2025-12-21T11:00", "2026-01-11T11:00", "2026-04-12T11:00", "2026-12-13T11:00", "2026-12-18T20:00")
TW_NIGHT = ("2026-01-11T11:00", "2026-01-09", "2026-01-14T20:30")  # 第二站之後，插一個平日晚上（暫算）
US_STOPS = ("2026-06-10T08:00", "2026-07-02T08:00", "2026-10-01T08:00", "2026-12-09T08:00", "2026-12-18T08:00")


def frozen(reg: dict, dist: dict, oc: dict, market: str, t0: str, t_end: str, history: dict, closed: list[str]) -> tuple:
    """登記檔的副本：只改這個市場的起點、期限，再填三個檢查碼。規則、門檻一個字都不動。"""
    r = json.loads(json.dumps(reg))
    for e in r["experiments"].values():
        if e["market"] == market:
            e["t0"], e["t_end"] = t0, t_end
    d = json.loads(json.dumps(dist))
    d["history"], d["calendar"]["tw_closed_after_t0"] = history, closed
    db, ob = z.dump(d), z.dump(oc)
    r["distribution"]["dist_sha"], r["oc"]["oc_sha"] = fw._sha(db), fw._sha(ob)
    r["r_lock"]["ref_ledger_sha"] = "0" * 64
    return r, "試跑", d, db, oc


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=fc.TAIPEI)


def report(store: io_.Store, stop: str) -> None:
    st, ev = store.read("forward_status.json", {"rows": []}), store.events()
    kinds: dict[str, int] = {}
    for e in ev:
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    print(f"  {stop}：" + "；".join(f"{r['id']} {r['e9']['state']}/{r['e10']['state']}（到 {r['data_through']}）" for r in st["rows"])
          + f"；事件 {kinds}", flush=True)
    if kinds.get("data_revised"):
        raise SystemExit("已經結束的月份重算變了：前面偷看到後面的資料，或算法不穩")


def tail_history(ledgers: dict, pairs) -> dict:
    return {i: {k: z.tail(ledgers[k], "0000") for k in (i, b)} for i, b in pairs}


def copy_db(src, dst, since: str, through: str) -> None:
    """完整資料庫的一小段（只留 since～through 的日K、through 以前的除權息）：當成那天的完整資料庫。"""
    with sqlite3.connect(dst) as c:
        c.execute("ATTACH DATABASE ? AS f", (str(src),))
        c.execute("CREATE TABLE prices AS SELECT * FROM f.prices WHERE date >= ? AND date <= ?", (since, through))
        c.execute("CREATE TABLE corporate_actions AS SELECT * FROM f.corporate_actions WHERE date <= ?", (through,))
        c.execute("CREATE TABLE stocks AS SELECT * FROM f.stocks")


def make_mirror(full, path, since: str, through: str) -> None:
    """每日更新留的那份：用網站資料庫真的表（股票清單沒有下市日那一欄）。"""
    m = webdb.get_engine(f"sqlite:///{path}")
    webdb.init_db(m)
    with sqlite3.connect(full) as c:
        q = lambda sql, *a: pd.read_sql_query(sql, c, params=a)  # noqa: E731
        webdb.upsert(m, webdb.prices, q(f"SELECT {', '.join(data_.PRICE_COLS)} FROM prices WHERE date >= ? AND date <= ?", since, through))
        webdb.upsert(m, webdb.corporate_actions, q(f"SELECT {', '.join(data_.ACTION_COLS)} FROM corporate_actions WHERE date >= ? AND date <= ?", since, through))
        webdb.upsert(m, webdb.stocks, q("SELECT stock_id, name, market, industry FROM stocks"))
    m.dispose()


def weekday_night(fz, db: str, out: Path, store: io_.Store, cut: str, now: str, workers: int, get) -> None:
    """平日晚上：完整資料庫只到 cut，之後的用每日更新那份暫算。暫算不能多出事件、月結。"""
    small, mirror = out / "small.sqlite", out / "mirror.sqlite"
    copy_db(db, small, str(int(cut[:4]) - 3) + cut[4:], cut)
    make_mirror(db, mirror, str(int(cut[:4]) - 1) + cut[4:], now[:10])
    before = len(store.events()), store.read("forward_closings.json", {})
    io_.run_tw(fz, store, at(now), str(small), str(mirror), workers, get=get)
    m = store.read("forward_status.json", {})["markets"]["tw"]
    assert before == (len(store.events()), store.read("forward_closings.json", {})) and m["through"] > m["formal_through"] == cut
    report(store, now + "（暫算）")


def rehearse_tw(reg, dist, oc, db: str, out: Path, workers: int, plan=TW, stops=TW_STOPS, get=io_._get, night=TW_NIGHT) -> io_.Store:
    tw = data_.load_finmind(db, LAST)
    cal = fr.tw_calendar(tw.prices)
    t0, hs = plan["t0"], next(d for d in cal if d >= plan["hist"])
    upto = fr.TwData(tw.prices[tw.prices["date"] <= t0], tw.actions[tw.actions["date"] <= t0], t0, stocks=tw.stocks)
    h = fd.run_tw_windows(reg, upto, [(hs, t0)], workers=workers)[(hs, t0)]
    weekdays = fc.planned_days(t0, LAST, "tw", ())
    fz = frozen(reg, dist, oc, "tw", t0, plan["t_end"], tail_history(h, [("etf", "bench:0050")]), sorted(set(weekdays) - set(cal)))
    store = io_.Store(out / "tw")
    for s in stops:
        io_.run_tw(fz, store, at(s), db, None, workers, get=get)
        report(store, s)
        if night and night[0] == s:
            weekday_night(fz, db, out, store, *night[1:], workers, get)
    return store


def rehearse_us(reg, dist, oc, us, rf, fx, out: Path, plan=US, stops=US_STOPS, get=io_._get) -> io_.Store:
    us = us[us["date"] <= LAST]
    frames = fr.us_frames(us)
    cal = fd.us_calendar(frames)
    hs = next(d for d in cal if d >= f"{int(plan['t0'][:4]) - 1}-{plan['t0'][5:]}")
    h = fd.run_us_window(reg, {t: f[f.index <= plan["t0"]] for t, f in frames.items()}, cal, hs, plan["t0"], rf, fx, plan["t0"])
    fz = frozen(reg, dist, oc, "us", plan["t0"], plan["t_end"], tail_history(h, [("qqq_200ma", "bench:QQQ")]), [])
    store = io_.Store(out / "us")
    for s in stops:
        n = io_.last_us_session(at(s))
        io_.run_us(fz, store, at(s), fetch=lambda n=n: (us[us["date"] <= n], rf[rf.index <= n], fx[fx.index <= n]), get=get)
        report(store, s)
    return store


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="前瞻檢查試跑（過去的資料）")
    ap.add_argument("--market", choices=("tw", "us"), required=True)
    ap.add_argument("--db")
    ap.add_argument("--freeze", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args(argv)
    reg = z.load_reg()
    z.locked_code_ok(reg)
    dist, oc = (json.loads((Path(a.freeze) / p.name).read_text(encoding="utf-8")) for p in (z.DIST, z.OC))
    if a.market == "tw":
        rehearse_tw(reg, dist, oc, a.db, Path(a.out), a.workers)
    else:
        us = data_.us_through(data_.fetch_us(), LAST)
        rehearse_us(reg, dist, oc, us, data_.fetch_fred("DTB3"), data_.fetch_fred("DEXTAUS"), Path(a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
