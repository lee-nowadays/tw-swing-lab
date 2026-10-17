"""策略 D3 前瞻模擬：每個交易日收盤後，從起始日重新跑一次模擬，產生明日動作並推送到 Discord。

每天都用和回測同一套 run_leveraged，前瞻模擬與回測的邏輯不會分家。

    python -m twswing.paper.d3              # 印出今天的訊息
    python -m twswing.paper.d3 --notify     # 同時推送到 Discord（需要 DISCORD_WEBHOOK_URL）
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from dotenv import find_dotenv, load_dotenv

from twswing.backtest.engine import BacktestResult
from twswing.backtest.etf import Bars, bars_from_frames, run_leveraged
from twswing.backtest.metrics import benchmark_equity
from twswing.backtest.run import LEVERAGED, etf_config
from twswing.config import Config
from twswing.data.download import to_actions, to_prices
from twswing.data.finmind import FinMindClient
from twswing.indicators import rsi, sma

TAIPEI = ZoneInfo("Asia/Taipei")
STATE_PATH = Path("paper/d3_state.json")
HISTORY_PATH = Path("paper/d3_history.csv")
WARMUP_DAYS = 200  # 日曆天，足夠 40 日均線與 RSI 暖身
ETF, BENCHMARK, INDEX = "00631L", "0050", "TAIEX"


@dataclass
class MarketData:
    index: Bars
    etf: Bars
    benchmark: Bars
    trading_calendar: list[str]  # FinMind 交易日曆，含未來日期


ACTION_COLUMNS = ["stock_id", "date", "kind", "before_price", "after_price"]


def combine_actions(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """合併公司事件；查無資料的空表沒有欄位，要先濾掉。"""
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame(columns=ACTION_COLUMNS)
    return pd.concat(frames).drop_duplicates(["stock_id", "date", "kind"])


def fetch_market_data(client: FinMindClient, start: str, end: str) -> MarketData:
    raw = {sid: to_prices(client.fetch("TaiwanStockPrice", data_id=sid, start_date=start, end_date=end))
           for sid in (INDEX, ETF, BENCHMARK)}
    days = raw[INDEX]["date"]
    splits = combine_actions([
        to_actions(client.fetch("TaiwanStockSplitPrice", start_date=start), "split", "before_price", "after_price"),
        to_actions(client.fetch("TaiwanStockParValueChange", start_date=start), "split", "before_close", "after_ref_close"),
    ])

    def actions(sid: str) -> pd.DataFrame:
        dividends = to_actions(client.fetch("TaiwanStockDividendResult", data_id=sid, start_date=start),
                               "dividend", "before_price", "after_price")
        own = combine_actions([dividends, splits[splits["stock_id"] == sid]])
        return own[own["date"] <= end]

    calendar = client.fetch("TaiwanStockTradingDate", start_date=start)["date"].tolist()
    return MarketData(
        index=bars_from_frames(raw[INDEX], pd.DataFrame(), days),
        etf=bars_from_frames(raw[ETF], actions(ETF), days),
        benchmark=bars_from_frames(raw[BENCHMARK], actions(BENCHMARK), days),
        trading_calendar=calendar,
    )


def simulate(data: MarketData, start: str, cfg: Config) -> tuple[BacktestResult, pd.Series]:
    """從 start 跑到最新一天，回傳 D3 結果與同期 0050 買進持有的資產。"""
    _, rules = LEVERAGED["D3"]
    dates = data.index.close.dropna().index
    end = dates[-1]
    result = run_leveraged(data.etf, data.index.close, rules, etf_config(cfg), start, end, strategy="D3")
    bench = benchmark_equity(data.benchmark.close, result.equity.index, cfg.account.initial_capital)
    return result, bench


def build_report(data: MarketData, start: str, cfg: Config) -> dict:
    _, rules = LEVERAGED["D3"]
    result, bench = simulate(data, start, cfg)
    today = result.equity.index[-1]
    idx = data.index.close.dropna()
    ma = sma(idx.to_frame(), rules.ma_days).iloc[:, 0]
    later = [d for d in data.trading_calendar if d > today]
    next_day = later[0] if later else None
    pos = result.open_positions.iloc[0].to_dict() if len(result.open_positions) else None
    etf_close = float(data.etf.close.dropna().iloc[-1])
    return {
        "date": today,
        "next_trading_day": next_day,
        "first_trading_day_of_month": bool(next_day and next_day[:7] != today[:7]),
        "index_close": float(idx.iloc[-1]),
        "index_ma": float(ma.iloc[-1]),
        "ma_days": rules.ma_days,
        "rsi2": float(rsi(idx.to_frame(), 2).iloc[-1, 0]),
        "etf_close": etf_close,
        "pending": result.pending,
        "position": pos,
        "equity": float(result.equity.iloc[-1]),
        "benchmark_equity": float(bench.iloc[-1]),
        "initial_capital": cfg.account.initial_capital,
        "start_date": start,
        "trades": result.trades.to_dict("records"),
        "history": pd.DataFrame({"equity": result.equity, "benchmark_0050": bench,
                                 "holding": result.positions}).round(2),
    }


def action_line(report: dict) -> str:
    p = report["pending"]
    if p.get("exit"):
        return f"🔴 明天開盤**全部賣出** 00631L（{p['exit']}）"
    if p.get("buy_amount", 0) > 0:
        amount = p["buy_amount"]
        shares = math.floor(amount / report["etf_close"])
        n = p["tranches_held"] + 1
        verb = "買進第 1 份" if p["tranches_held"] == 0 else f"加碼第 {n} 份"
        return (f"🟢 明天開盤**{verb}** 00631L：約 {amount:,.0f} 元"
                f"（以今日收盤 {report['etf_close']:.2f} 估算約 {shares:,} 股）")
    return "⚪ 明天不動作"


def format_message(report: dict) -> str:
    above = report["index_close"] > report["index_ma"]
    gap = report["index_close"] / report["index_ma"] - 1
    lines = [
        f"**D3 正二趨勢加碼｜{report['date']} 收盤**",
        f"🌡️ 加權指數 {report['index_close']:,.0f}，{'站上' if above else '跌破'} {report['ma_days']} 日均線 "
        f"{report['index_ma']:,.0f}（{gap:+.1%}），RSI(2) {report['rsi2']:.0f}",
        action_line(report),
    ]
    pos = report["position"]
    if pos:
        lines.append(f"📋 持有 {pos['name'].split('（')[-1].rstrip('）')}，平均成本 {pos['entry_price']:.2f}，"
                     f"現價 {pos['last_close']:.2f}，未實現 {pos['unrealized_return']:+.1%}，已持有 {pos['holding_days']} 天")
    else:
        lines.append("📋 目前空手")
    cap = report["initial_capital"]
    lines.append(f"💰 模擬帳戶 {report['equity']:,.0f}（{report['equity'] / cap - 1:+.1%}）｜"
                 f"同期 0050 {report['benchmark_equity']:,.0f}（{report['benchmark_equity'] / cap - 1:+.1%}）｜"
                 f"自 {report['start_date']} 起")
    if report["first_trading_day_of_month"]:
        lines.append(f"📅 明天（{report['next_trading_day']}）是本月第一個交易日：**0050 定期定額日**")
    return "\n".join(lines)


# Discord 卡片左側色條。顏色只是輔助，動作一定同時寫在標題的圖示與文字裡
COLOR_BUY = 0x0CA30C
COLOR_SELL = 0xD03B3B
COLOR_IDLE = 0x898781
COLOR_REMINDER = 0x2A78D6
COLOR_WARNING = 0xFAB219


def action_card(report: dict, when: str = "明天") -> tuple[str, str, int]:
    """回傳（標題、說明、顏色）。盤前卡片用 when="今天"。"""
    p, pos = report["pending"], report["position"]
    order_hint = "盤前 08:30–09:00 掛市價單"
    if p.get("exit"):
        return f"🔴 {when}賣出全部 00631L", f"原因：{p['exit']}\n{order_hint}", COLOR_SELL
    if p.get("buy_amount", 0) > 0:
        amount = p["buy_amount"]
        shares = math.floor(amount / report["etf_close"])
        verb = "買進第 1 份" if p["tranches_held"] == 0 else f"加碼第 {p['tranches_held'] + 1} 份"
        return (f"🟢 {when}{verb} 00631L",
                f"約 **{amount:,.0f}** 元｜約 **{shares:,}** 股\n"
                f"以 {report['date']} 收盤 {report['etf_close']:.2f} 估算・{order_hint}", COLOR_BUY)
    if pos:
        return f"⚪ {when}不動作", "持有中，續抱", COLOR_IDLE
    return f"⚪ {when}不動作", f"空手，等加權指數站上 {report['ma_days']} 日均線", COLOR_IDLE


def build_embeds(report: dict) -> list[dict]:
    title, description, color = action_card(report)
    gap = report["index_close"] / report["index_ma"] - 1
    above = "站上" if report["index_close"] > report["index_ma"] else "跌破"
    pos = report["position"]
    if pos:
        held = pos["name"].split("（")[-1].rstrip("）")
        position = (f"**{held}** / {report['pending']['tranches_max']} 份\n"
                    f"成本 {pos['entry_price']:.2f}・現價 {pos['last_close']:.2f}\n"
                    f"未實現 **{pos['unrealized_return']:+.1%}**・{pos['holding_days']} 天")
    else:
        position = "空手"
    cap = report["initial_capital"]
    cards = [{
        "title": title,
        "description": description,
        "color": color,
        "fields": [
            {"name": "🌡️ 大盤", "inline": True,
             "value": f"加權 **{report['index_close']:,.0f}**\n{report['ma_days']} 日均線 {report['index_ma']:,.0f}\n"
                      f"{above} {gap:+.1%}｜RSI(2) {report['rsi2']:.0f}"},
            {"name": "📋 持倉", "inline": True, "value": position},
            {"name": "💰 模擬帳戶", "inline": True,
             "value": f"**{report['equity']:,.0f}**\n{report['equity'] / cap - 1:+.1%}"},
            {"name": "📊 同期 0050", "inline": True,
             "value": f"**{report['benchmark_equity']:,.0f}**\n{report['benchmark_equity'] / cap - 1:+.1%}"},
        ],
        "footer": {"text": f"D3 正二趨勢加碼・{report['date']} 收盤・自 {report['start_date']} 起模擬"},
    }]
    if report["first_trading_day_of_month"]:
        cards.append({
            "title": "📅 明天是本月第一個交易日",
            "description": f"**0050 定期定額日**（{report['next_trading_day']}）",
            "color": COLOR_REMINDER,
        })
    return cards


def notification_text(report: dict) -> str:
    """手機推播只會顯示這一行，所以寫上日期與明日動作。"""
    title, _, _ = action_card(report)
    return f"D3｜{report['date']} 收盤：{title}"


def post_discord(webhook_url: str, text: str, embeds: list[dict] | None = None) -> None:
    payload = {"content": text[:1990]}
    if embeds:
        payload["embeds"] = embeds
    resp = requests.post(webhook_url, json=payload, timeout=30)
    resp.raise_for_status()


def load_state(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_outputs(report: dict, state_path: Path, history_path: Path) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = {k: v for k, v in report.items() if k != "history"}
    to_plain = lambda o: o.item() if hasattr(o, "item") else str(o)  # numpy 純量轉成一般數字
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2, default=to_plain) + "\n", encoding="utf-8")
    report["history"].to_csv(history_path, index_label="date")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="策略 D3 每日前瞻模擬")
    parser.add_argument("--notify", action="store_true", help="推送到 Discord")
    parser.add_argument("--force", action="store_true", help="非交易日也產生最近一個交易日的訊息（手動測試用）")
    parser.add_argument("--start", help="模擬起始日（預設沿用狀態檔；第一次執行時為最新交易日）")
    parser.add_argument("--state", default=str(STATE_PATH))
    parser.add_argument("--history", default=str(HISTORY_PATH))
    args = parser.parse_args(argv)

    load_dotenv(find_dotenv(usecwd=True))
    cfg = Config()
    state_path, history_path = Path(args.state), Path(args.history)
    today = datetime.now(TAIPEI).date().isoformat()
    start = args.start or load_state(state_path).get("start_date")
    fetch_from = (date.fromisoformat(start or today) - timedelta(days=WARMUP_DAYS)).isoformat()

    data = fetch_market_data(FinMindClient(os.environ.get("FINMIND_TOKEN")), fetch_from, today)
    latest = data.index.close.dropna().index[-1]
    if latest != today:
        if today in data.trading_calendar:
            message = f"⚠️ {today} 是交易日，但加權指數收盤資料還沒公布，D3 今天的訊號沒有產生。"
            print(message)
            if args.notify:
                warning = {"title": "⚠️ 今天的訊號沒有產生", "color": COLOR_WARNING,
                           "description": f"{today} 是交易日，但加權指數收盤資料還沒公布。可以稍後到 GitHub Actions 手動重新執行。"}
                post_discord(os.environ["DISCORD_WEBHOOK_URL"], message, [warning])
            sys.exit(1)
        if not args.start and start and not args.force:
            print(f"{today} 不是交易日，略過。")
            return
    start = start or latest

    report = build_report(data, start, cfg)
    message = format_message(report)
    print(message)
    save_outputs(report, state_path, history_path)
    if args.notify:
        post_discord(os.environ["DISCORD_WEBHOOK_URL"], notification_text(report), build_embeds(report))


if __name__ == "__main__":
    main()
