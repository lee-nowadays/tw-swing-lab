"""美股模擬帳戶的存取：每天把 QQQ 的開盤、收盤、燈號和股息留一份（kv us_paper_bars），網站打開時從開始日重算。

    python -m twswing.web.us_paper      # 接在 us_market 後面跑；失敗不影響規則、持倉和其他頁

設定（本金、開始日）在 kv us_paper，和台股模擬帳戶的 paper_config 分開，互不影響。
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from twswing.data.us import nyse_open
from twswing.sim import us_paper as sim
from twswing.web import db
from twswing.web.trading_calendar import expected_us_day

CONFIG, BARS, DIVIDENDS = "us_paper", "us_paper_bars", "us_dividends"
CAPITAL, MIN_CAPITAL, MAX_CAPITAL = 30_000, 5_000, 10_000_000


def next_session(day: str) -> str:
    d = date.fromisoformat(day) + timedelta(days=1)
    while not nyse_open(d.isoformat()):
        d += timedelta(days=1)
    return d.isoformat()


def bars(engine) -> list[dict]:
    p, s = db.us_prices.c, db.us_daily.c
    px = db.read_df(engine, select(p.date, p.open, p.close).where(p.stock_id == "QQQ").order_by(p.date))
    sig = {r.date: (bool(r.on), (json.loads(r.detail) if isinstance(r.detail, str) else r.detail or {}).get("dist"))
           for r in db.read_df(engine, select(s.date, s.on, s.detail)).itertuples(index=False)}
    # 只留有燈號的日子（資料庫最前面 200 天還算不出 200 日線）
    return [{"d": r.date, "o": round(float(r.open), 4) if r.open and r.open > 0 else None, "c": round(float(r.close), 4),
             "on": sig[r.date][0], "x": sig[r.date][1]} for r in px.itertuples(index=False) if r.date in sig and r.close]


def step(engine) -> dict:
    """留一份最新的資料；第一次跑時從最新那天開始。"""
    divs = (db.get_kv(engine, DIVIDENDS, None) or {}).get("QQQ") or {}
    book = sim.merge(db.get_kv(engine, BARS, None), bars(engine), divs)
    db.set_kv(engine, BARS, book)
    if book["rows"] and not db.get_kv(engine, CONFIG, None):
        db.set_kv(engine, CONFIG, {"capital": CAPITAL, "start_on": book["rows"][-1]["d"]})
    return book


def view(engine) -> dict | None:
    book = db.get_kv(engine, BARS, None)
    if not book or not book["rows"]:
        return None
    rows = book["rows"]
    last = rows[-1]["d"]
    cfg = {"capital": CAPITAL, "start_on": last, **(db.get_kv(engine, CONFIG, None) or {})}
    run = {k: sim.replay(rows, book["divs"], cfg["start_on"], cfg["capital"], k == "rule") for k in ("rule", "hold")}
    want = expected_us_day()
    return {"config": {**cfg, "earliest_start": rows[0]["d"]}, "data_date": last, "next_session": next_session(last),
            "stale": last < want, "expected": want, "rule": run["rule"], "hold": run["hold"],
            "costs": {"fee_rate": sim.FEE_RATE, "fee_min": sim.FEE_MIN, "slippage": sim.SLIPPAGE, "dividend_tax": sim.DIVIDEND_TAX}}


def set_config(engine, capital: float, start_on: str | None) -> dict:
    """start_on 空白＝下一個美股交易日收盤開始。"""
    rows = (db.get_kv(engine, BARS, None) or {}).get("rows") or []
    if not rows:
        raise ValueError("美股資料還沒準備好，等下一次更新")
    capital, following = round(float(capital)), next_session(rows[-1]["d"])
    if not MIN_CAPITAL <= capital <= MAX_CAPITAL:
        raise ValueError(f"本金要在 {MIN_CAPITAL:,} 到 {MAX_CAPITAL:,} 美元之間")
    if start_on:
        try:
            date.fromisoformat(start_on)
        except ValueError as err:
            raise ValueError("開始日期要像 2026-01-05 這樣寫") from err
        if not rows[0]["d"] <= start_on <= following:
            raise ValueError(f"開始日期要在 {rows[0]['d']} 到 {following} 之間")
    cfg = {"capital": capital, "start_on": start_on or following,
           "requested_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    db.set_kv(engine, CONFIG, cfg)
    return cfg


def main() -> int:
    from twswing.web.us_daily import print_error
    try:
        engine = db.get_engine()
        db.init_db(engine)
        book = step(engine)
        print(f"美股模擬帳戶：資料 {len(book['rows'])} 天，到 {book['rows'][-1]['d'] if book['rows'] else '（沒有）'}")
        return 0
    except Exception as exc:  # noqa: BLE001
        print_error(exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
