"""第五輪引擎稽核的診斷函式（只看「卡住了什麼」，不算績效）。1 月用資料庫跑：scripts/r5_diagnostics.py。"""

from __future__ import annotations

import math

from twswing.sim.engine import Book, Engine, State


def stuck_positions(book: Book, state: State, i: int | None = None) -> list[dict]:
    """第 i 天（預設最後一天）還持有、但最後一個有收盤價的日子早於第 i 天的部位（停牌中或下市了還留著）。

    回傳每檔：股票、進場日、最後有價格的日子、到第 i 天卡了幾個交易日、stocks.delisted_on（有的話）。"""
    i = len(book.dates) - 1 if i is None else i
    delisted = getattr(book.panel, "delisted", {}) or {}
    out = []
    for pos in state.positions.values():
        j = book.col.get(pos.sid)
        last = None
        if j is not None:
            for k in range(i, -1, -1):
                if not math.isnan(book.close[k, j]):
                    last = k
                    break
        if last is not None and last == i:
            continue
        out.append({"stock_id": pos.sid, "entry_date": pos.entry_date,
                    "last_price_date": None if last is None else book.dates[last],
                    "stuck_days": i - (last if last is not None else book.index.get(pos.entry_date, i)),
                    "delisted_on": delisted.get(pos.sid)})
    return sorted(out, key=lambda r: -r["stuck_days"])


def halted_holdings(engines: list[Engine], min_days: int = 1) -> list[dict]:
    """持有中沒有收盤價（停牌或下市）的天數，每個部位（股票、進場日）一列，天數多的在前。"""
    rows: dict[tuple[str, str], int] = {}
    for eng in engines:
        for key, n in eng.halted_days.items():
            rows[key] = rows.get(key, 0) + n
    delisted = {}
    for eng in engines:
        delisted.update(getattr(eng.book.panel, "delisted", {}) or {})
    out = [{"stock_id": sid, "entry_date": d, "halted_days": n, "delisted_on": delisted.get(sid)}
           for (sid, d), n in rows.items() if n >= min_days]
    return sorted(out, key=lambda r: (-r["halted_days"], r["stock_id"]))
