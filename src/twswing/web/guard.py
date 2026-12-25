"""每日更新保險（daily-guard workflow 叫的）：看資料庫裡今天（台北）有沒有完整更新過。

    python -m twswing.web.guard            # 晚上檢查：還沒好就在 GITHUB_OUTPUT 寫 need=true（workflow 會補跑每日更新）
    python -m twswing.web.guard --final    # 23:40 最後一次：還沒好就推一則手機通知

12/23：以前保險流程看的是「每日更新有沒有成功執行」，但沒抓到資料的那次也算成功，所以會以為今天好了。
現在直接看資料庫的 last_run（每日更新跑完整才寫）。休市日（週末、休市表）不算。
颱風假這種臨時休市，當天和「還沒公布」分不出來：照樣補跑，最後那次的通知會說可能是休市。
12/24：GitHub 常常過了午夜才跑到，這時要看的是前一天；以前會去看還沒開盤的今天，誤報「還沒更新」。
"""

from __future__ import annotations

import argparse
import os
from datetime import date

from twswing.web import db, push
from twswing.web.daily import already_done, last_market_day, tw_holidays, update_attention
from twswing.web.trading_calendar import session_day, tw_open


def check(engine, today: str, final: bool = False, sender=None) -> dict:
    holidays = tw_holidays(engine)
    if not tw_open(date.fromisoformat(today), holidays):
        return {"need": False, "why": "休市"}
    if already_done(engine, today):
        return {"need": False, "why": "已完整更新"}
    out = {"need": True, "why": "今天還沒有完整的資料"}
    if final:
        md = f"{int(today[5:7])}/{int(today[8:10])}"
        if (last_market_day(engine) or "") >= today:  # 行情有進來，只是有一部分沒跑完：不要說成沒進來
            out["why"] = "行情有了，還有一部分沒跑完"
            text, title = f"{md} 的台股行情已經進來，但有一部分沒跑完，可能有些數字還是前一天的。", "今天的更新沒有全部跑完"
        elif (last := db.get_kv(engine, "last_check") or {}).get("date") == today and last.get("status") == "no_data":
            text = (f"交易所沒有 {md} 的資料：可能是臨時休市，也可能還沒公布。"
                    "網站上顯示的是上一個交易日的數字，下一個交易日會再補抓。")
            title = "交易所今天沒有資料"
        else:
            text = f"{md} 的台股資料到現在還沒進來，網站上顯示的是上一個交易日的數字。明天會再補抓。"
            title = "今天的資料還沒更新"
        out["push"] = push.notify(engine, f"missing:{today}", [text], title, sender=sender)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="每日更新保險")
    ap.add_argument("--final", action="store_true", help="最後一次檢查：還沒好就推播")
    args = ap.parse_args(argv)
    today = session_day()
    engine = db.get_engine()
    r = check(engine, today, final=args.final)
    print(f"{today}：{r['why']}" + (f"（推播 {r['push']}）" if r.get("push") else ""))
    if not r["need"]:  # 行情好了：順便看注意股、處置股名單收齊沒（收齊了就不抓；要補跑的話每日更新會抓）
        update_attention(engine, tw_holidays(engine))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"need={'true' if r['need'] else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
