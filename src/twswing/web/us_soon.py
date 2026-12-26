"""美股下次財報日期、放空餘額：每天接在 us_market 後面跑，存成一包（kv us_soon）。

    python -m twswing.web.us_soon

失敗不影響其他頁。沒抓到的那幾檔留著上次的；財報日期過了就不顯示（us_pages 判斷）。
"""

from __future__ import annotations

import logging
import sys
import time
from datetime import datetime, timezone

from twswing.data import us_soon as data
from twswing.data import us_universe as uni

MIN_COVER = 0.8


def run(engine=None, fetch=data.fetch_info, get=data.get_file, pause=time.sleep, now: datetime | None = None) -> int:
    from twswing.web import db
    from twswing.web.us_market import own_tickers

    engine = engine or db.get_engine()
    db.init_db(engine)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # 失敗時會把代號印到公開的執行紀錄
    now = now or datetime.now(timezone.utc)
    universe = db.get_kv(engine, "us_universe", None) or uni.read_csv()
    listed = [*dict.fromkeys([*(x["id"] for x in universe), *uni.ADRS])]
    ids = [*listed, *(t for t in own_tickers(engine) if t not in listed and t not in uni.ETFS)]
    old = db.get_kv(engine, "us_soon", None) or {"info": {}, "short": None}
    got = data.fetch_all(ids, fetch)
    info = {t: x for t, x in {**old["info"], **got}.items() if t in ids}
    short, note = old["short"], "沿用"
    try:
        new = data.latest_short(now.date().isoformat(), short and short["date"], get, pause)
        if new:
            want = {data.key(t): t for t in ids}
            short, note = {"date": new["date"], "rows": {want[k]: r for k, r in new["rows"].items() if k in want}}, "新的"
    except Exception as exc:  # noqa: BLE001 留上次的，畫面上有結算日
        note = f"沒抓到（{type(exc).__name__}），沿用"
    db.set_kv(engine, "us_soon", {"at": now.isoformat(timespec="seconds"), "info": info, "short": short})
    seen = sum(t in got for t in listed)
    print(f"美股財報日期：{len(listed)} 家抓到 {seen} 家，{sum(not x['est'] for x in info.values())} 家已確認；"
          f"放空餘額{note} {short['date'] if short else '（沒有）'}，{len(short['rows']) if short else 0} 家")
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
