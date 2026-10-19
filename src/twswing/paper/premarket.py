"""盤前卡片：每個台股交易日 07:45（備援 08:05），推送台指期夜盤、昨晚美股收盤與今天每個策略要做的事。

18:30 的 D3 訊號產生時美股還沒開盤，這張卡片補上昨晚的台指期夜盤（到 05:00）與美股。美股只當參考資訊，
不改變 D3 的動作：美股規則 D4（暫停買進）、D5（先賣出）在樣本內沒有通過，見 docs/SPEC.md。

    python -m twswing.paper.premarket              # 印出今天的卡片
    python -m twswing.paper.premarket --notify     # 同時推送到 Discord 投資頻道（需要 DISCORD_INVESTOR_WEBHOOK_URL）
    python -m twswing.paper.premarket --force      # 非交易日也產生，當成下一個交易日（手動測試用）
"""

from __future__ import annotations

import argparse
import os
import time
from datetime import date, datetime, timedelta
from datetime import time as clock
from pathlib import Path

import pandas as pd
from dotenv import find_dotenv, load_dotenv

from twswing.data.finmind import FinMindClient
from twswing.data.us import US_SYMBOLS, expected_sessions, nyse_open, to_us_prices
from twswing.discord import (
    COLOR_IDLE, COLOR_REMINDER, COLOR_WARNING, INVESTOR_WEBHOOK, embed_text, post_discord, webhook_url,
)
from twswing.paper.d3 import STATE_PATH, TAIPEI, action_line, e2_action_line, load_state, order_hint

WARN_SYMBOLS = {"^SOX": "費半", "TSM": "台積電 ADR"}
WARN_DROP = 0.03        # 費半或台積電 ADR 跌超過 3%，提醒開盤可能跳空
NIGHT_WARN_DROP = 0.02  # 台指期夜盤本身就是台股，門檻較低
VIX_LEVELS = ((30, "恐慌"), (20, "緊張"))
CLOSE_FORMAT = {"TSM": ".2f", "^VIX": ".1f"}
POLL_SECONDS = 300
MARKET_OPEN, MARKET_CLOSE = clock(9, 0), clock(13, 30)  # GitHub 排程延遲到開盤後：加註；收盤後：不送
WEEKDAYS = "一二三四五六日"


def fetch_us(client: FinMindClient, start: str, end: str) -> dict[str, pd.DataFrame]:
    """每檔美股的日K（index 為美股日期），只留紐約證交所有開盤的日子。"""
    out = {}
    for sid in US_SYMBOLS:
        df = to_us_prices(client.fetch("USStockPrice", data_id=sid, start_date=start, end_date=end))
        out[sid] = df[[nyse_open(d) for d in df["date"]]].set_index("date").sort_index()
    return out


def us_summary(frames: dict[str, pd.DataFrame], prev_day: str, today: str) -> dict:
    """台股 prev_day 收盤到 today 開盤之間的美股。

    status：ok（有新的收盤）、closed（照紐約證交所行事曆休市）、missing（照行事曆有交易，但資料還沒更新）。
    ok 時漲跌為這段期間的累計（平常是一個美股交易日，台股連假後會累計好幾天，與 D4、D5 的定義相同）；
    closed 時列出最近一個美股交易日當天的漲跌，那天已經反映在前一個台股交易日。
    """
    expected = expected_sessions(prev_day, today)
    rows, missing = [], []
    for sid, name in US_SYMBOLS.items():
        df = frames[sid]
        before = df[df.index < today]
        if expected and (before.empty or before.index[-1] < expected[-1]):
            missing.append(name)
            continue
        base = df[df.index < (prev_day if expected else before.index[-1])]
        if before.empty or base.empty:
            missing.append(name)
            continue
        rows.append({
            "sid": sid, "name": name, "date": before.index[-1], "close": float(before["close"].iloc[-1]),
            "change": float(before["adj_close"].iloc[-1] / base["adj_close"].iloc[-1] - 1),
        })
    status = "missing" if missing else ("ok" if expected else "closed")
    return {"status": status, "sessions": expected, "rows": rows, "missing": missing}


def short_date(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.month}/{d.day}（{WEEKDAYS[d.weekday()]}）"


def arrow(change: float) -> str:
    return f"▲ {change:.1%}" if change > 0 else f"▼ {-change:.1%}" if change < 0 else "－ 0.0%"


def vix_label(level: float) -> str:
    # 用顯示出來的數字判斷，避免畫面寫 20.0 卻標示「平靜」
    return next((label for threshold, label in VIX_LEVELS if round(level, 1) >= threshold), "平靜")


def fetch_night(client: FinMindClient, prev_day: str, today: str) -> pd.DataFrame:
    return client.fetch("TaiwanFuturesDaily", data_id="TX", start_date=prev_day, end_date=today)


def night_session(df: pd.DataFrame, prev_day: str, today: str) -> dict | None:
    """台指期近月夜盤，與前一個交易日日盤收盤相比；還沒有資料時回傳 None。

    夜盤從前一個交易日 15:00 交易到今天 05:00，FinMind 記在今天的日期（連假前最後一個夜盤記在連假後第一天）。
    近月取成交量最大的單月契約，結算日換月也不會選錯。
    """
    if df.empty:
        return None
    single = df[~df["contract_date"].str.contains("/") & (df["close"] > 0)]
    night = single[(single["date"] == today) & (single["trading_session"] == "after_market")]
    if night.empty:
        return None
    top = night.sort_values("volume").iloc[-1]
    day = single[(single["date"] == prev_day) & (single["trading_session"] == "position")
                 & (single["contract_date"] == top["contract_date"])]
    if day.empty:
        return None
    base = float(day["close"].iloc[0])
    return {"contract": top["contract_date"], "close": float(top["close"]), "base": base,
            "change": float(top["close"]) / base - 1}


def warnings(summary: dict, night: dict | None) -> list[str]:
    out = []
    if night and night["change"] <= -NIGHT_WARN_DROP:
        out.append(f"台指期夜盤跌 {-night['change']:.1%}")
    if summary["status"] != "closed":  # 休市時列出的是已經反映過的漲跌
        out += [f"{WARN_SYMBOLS[r['sid']]}跌 {-r['change']:.1%}" for r in summary["rows"]
                if r["sid"] in WARN_SYMBOLS and r["change"] <= -WARN_DROP]
    return out


def state_fresh(state: dict, today: str) -> bool:
    """前一個交易日 18:30 寫入的狀態是否更新到今天。"""
    return state.get("next_trading_day") == today


def todays_actions(state: dict, today: str) -> list[tuple[str, str, int]]:
    """每個策略今天開盤要做的事（狀態有更新到今天的才列出）；月初另外列出 0050 定期定額。"""
    items = [action_line(s) for s in (state, state.get("d6"), state.get("d10")) if s and state_fresh(s, today)]
    if state_fresh(state, today) and state.get("first_trading_day_of_month") and state.get("e2"):
        if e2 := e2_action_line(state["e2"]):
            items.append(e2)
    return items


def us_note(summary: dict) -> str:
    rows = summary["rows"]
    if summary["status"] == "closed":
        last = rows[0]["date"] if rows else ""
        return f"🇺🇸 **美股昨日休市**，以下為 {short_date(last)} 收盤（前一個台股交易日已反映）"
    if summary["status"] == "missing":
        return f"⚠️ **美股資料尚未更新**：{'、'.join(summary['missing'])}"
    if len(summary["sessions"]) > 1:
        return f"🇺🇸 台股休市期間，美股 {len(summary['sessions'])} 個交易日的累計漲跌"
    return ""


def late_note(now: datetime) -> str:
    """GitHub 的排程可能延遲一兩個小時，開盤後才送出時在卡片最上面說明。"""
    return f"⏰ GitHub 排程延遲，{now:%H:%M} 才送出，今天已經開盤，僅供參考" if now.time() >= MARKET_OPEN else ""


def build_premarket_embeds(today: str, summary: dict, night: dict | None, state: dict, late: str = "") -> list[dict]:
    lines = [late] if late else []
    fresh = state_fresh(state, today)
    if not fresh:
        lines.append(f"⚠️ 模擬帳戶狀態停在 {state.get('date', '（沒有狀態檔）')}，今天的動作請以 18:30 的訊息為準")
    items = todays_actions(state, today)
    if items:
        lines.append("**今天開盤要做的事**")
        lines += [line for line, _, _ in items]
        if any(color != COLOR_IDLE for _, _, color in items):
            lines.append(order_hint(state))
    warned = warnings(summary, night)
    if warned:
        lines += ["", f"⚠️ **{'、'.join(warned)}**：開盤可能跳空下跌，照策略執行即可"]
    notes = [n for n in (us_note(summary), "" if night else "⚠️ **台指期夜盤資料尚未更新**") if n]
    if notes:
        lines += ["", *notes]

    fields = []
    if night:
        fields.append({"name": "台指期夜盤", "inline": True,
                       "value": f"{night['close']:,.0f}\n**{arrow(night['change'])}**"})
    for r in summary["rows"]:
        close = f"{r['close']:{CLOSE_FORMAT.get(r['sid'], ',.0f')}}"
        extra = f"・{vix_label(r['close'])}" if r["sid"] == "^VIX" else ""
        fields.append({"name": r["name"], "inline": True, "value": f"{close}\n**{arrow(r['change'])}**{extra}"})
    footer = []
    if night:
        footer.append(f"夜盤比前一個交易日日盤收盤 {night['base']:,.0f}")
    if summary["rows"]:
        footer.append(f"美股 {short_date(summary['rows'][0]['date'])}收盤")
    return [{
        "title": f"🌅 盤前｜{short_date(today)}",
        "description": "\n".join(lines),
        "color": COLOR_WARNING if late or warned or summary["status"] == "missing" or not night or not fresh else COLOR_REMINDER,
        "fields": fields,
        "footer": {"text": "・".join(footer + ["FinMind"])},
    }]


def notification_text(today: str, summary: dict, night: dict | None, state: dict, late: str = "") -> str:
    """手機推播只會顯示這一行。"""
    acts = [short for _, short, color in todays_actions(state, today) if color != COLOR_IDLE]
    if not state_fresh(state, today):
        head = "⚠️ 模擬帳戶狀態未更新"
    else:
        head = "｜".join(acts) if acts else "今天不用動作"
    parts = [f"盤前｜{short_date(today)}：{head}"] + (["⏰ 排程延遲，已開盤"] if late else [])
    warned = warnings(summary, night)
    if warned:
        parts.append(f"⚠️ {'、'.join(warned)}")
    if summary["status"] == "closed":
        parts.append("美股昨日休市")
    elif summary["status"] == "missing":
        parts.append("美股資料尚未更新")
    if not night:
        parts.append("夜盤資料尚未更新")
    return "｜".join(parts)


def format_message(today: str, summary: dict, night: dict | None, state: dict, late: str = "") -> str:
    return embed_text(build_premarket_embeds(today, summary, night, state, late)[0])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="盤前卡片：台指期夜盤、昨晚美股與今天的 D3 動作")
    parser.add_argument("--notify", action="store_true", help="推送到 Discord")
    parser.add_argument("--force", action="store_true", help="非交易日也產生，當成下一個交易日（手動測試用）")
    parser.add_argument("--state", default=str(STATE_PATH))
    parser.add_argument("--deadline", default="08:20", help="資料還沒更新時，最晚等到台灣時間幾點")
    args = parser.parse_args(argv)

    load_dotenv(find_dotenv(usecwd=True))
    client = FinMindClient(os.environ.get("FINMIND_TOKEN"))
    now = datetime.now(TAIPEI)
    today = now.date().isoformat()
    calendar = client.fetch("TaiwanStockTradingDate", start_date=(now.date() - timedelta(days=30)).isoformat())
    calendar = sorted(calendar["date"])
    if today not in calendar:
        if not args.force:
            print(f"{today} 不是台股交易日，略過。")
            return
        today = next((d for d in calendar if d > today), today)
    elif not args.force and now.time() >= MARKET_CLOSE:
        print(f"{now:%H:%M} 已經收盤（排程延遲太久），盤前卡片不送了。")
        return
    prev_day = max(d for d in calendar if d < today)

    deadline = datetime.combine(now.date(), clock.fromisoformat(args.deadline), TAIPEI)
    since = (date.fromisoformat(prev_day) - timedelta(days=14)).isoformat()
    summary, night = None, None
    while True:
        if summary is None or summary["status"] == "missing":
            summary = us_summary(fetch_us(client, since, today), prev_day, today)
        if night is None:
            night = night_session(fetch_night(client, prev_day, today), prev_day, today)
        waiting = summary["missing"] + ([] if night else ["台指期夜盤"])
        if not waiting or args.force or datetime.now(TAIPEI) >= deadline:
            break
        print(f"資料還沒更新（{'、'.join(waiting)}），{POLL_SECONDS // 60} 分鐘後重查", flush=True)
        time.sleep(POLL_SECONDS)

    state = load_state(Path(args.state))
    now = datetime.now(TAIPEI)
    late = late_note(now) if today == now.date().isoformat() else ""
    print(format_message(today, summary, night, state, late))
    if args.notify:
        post_discord(webhook_url(INVESTOR_WEBHOOK), notification_text(today, summary, night, state, late),
                     build_premarket_embeds(today, summary, night, state, late))


if __name__ == "__main__":
    main()
