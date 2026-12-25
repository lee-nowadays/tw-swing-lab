"""美股季營收、每股盈餘：每天接在 us_market 後面跑一次，存成一包（kv us_fin）。

    python -m twswing.web.us_fin

和價格分開：這裡失敗，市場頁、選股表、持倉都不受影響。沒抓到的那幾檔留著上次的，畫面寫得出是哪一季。
"""

from __future__ import annotations

import logging
import sys
import time
from datetime import datetime, timezone

from twswing.data import us_fin
from twswing.data import us_universe as uni

MIN_COVER = 0.8  # 這次抓到的不到八成就算失敗（執行紀錄變紅）；抓到的照存


def run(engine=None, fetch=us_fin.fetch_yahoo, pause=time.sleep) -> int:
    from twswing.web import db
    from twswing.web.us_market import own_tickers

    engine = engine or db.get_engine()
    db.init_db(engine)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # 失敗時會把代號印到公開的執行紀錄
    universe = db.get_kv(engine, "us_universe", None) or uni.read_csv()
    listed = [*dict.fromkeys([*(x["id"] for x in universe), *uni.ADRS])]
    own = [t for t in own_tickers(engine) if t not in listed and t not in uni.ETFS]
    ids = [*listed, *own]
    t0 = time.monotonic()
    raw = us_fin.fetch_all(ids, {x["id"] for x in universe if x["sp"]}, fetch, pause)
    today = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new = {t: {**s, "at": today} for t, r in raw.items() if (s := us_fin.summarize(r))}
    before = (db.get_kv(engine, "us_fin", None) or {}).get("by") or {}
    # Yahoo 有時候會少給最近一季：比存著的還舊就留著存的
    new = {t: s for t, s in new.items() if t not in before or s["q"][-1]["end"] >= before[t]["q"][-1]["end"]}
    by = {t: s for t, s in {**before, **new}.items() if t in ids}
    db.set_kv(engine, "us_fin", {"at": today, "by": by})
    seen = sum(t in raw for t in listed)
    print(f"美股季報：{len(listed)} 家抓到 {seen} 家，花了 {time.monotonic() - t0:.0f} 秒；"
          f"{sum(by[t]['yoy'] is not None for t in listed if t in by)} 家有營收年增")
    return 0 if seen >= MIN_COVER * len(listed) else 1


def main() -> int:
    from twswing.web.us_daily import print_error
    try:
        return run()
    except Exception as exc:  # noqa: BLE001
        print_error(exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
