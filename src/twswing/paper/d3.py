"""前瞻模擬：每個交易日收盤後，從起始日重新跑一次 D3（主要觀察）、D6（候選）與 E2，產生明日動作並推送到 Discord。

每天都用和回測同一套 run_leveraged，前瞻模擬與回測的邏輯不會分家。

    python -m twswing.paper.d3              # 印出今天的訊息
    python -m twswing.paper.d3 --notify     # 同時推送到 Discord 投資頻道（需要 DISCORD_INVESTOR_WEBHOOK_URL）
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from dotenv import find_dotenv, load_dotenv

from twswing.backtest.engine import BacktestResult
from twswing.backtest.etf import Bars, bars_from_frames, run_accumulation, run_leveraged
from twswing.backtest.metrics import benchmark_equity
from twswing.backtest.run import ACCUMULATION, LEVERAGED, etf_config
from twswing.config import Config
from twswing.data.download import to_actions, to_prices
from twswing.discord import (  # noqa: F401（盤前卡片與測試從這裡匯入顏色）
    COLOR_BUY, COLOR_IDLE, COLOR_REMINDER, COLOR_SELL, COLOR_WARNING, INVESTOR_WEBHOOK, post_discord, webhook_url,
)
from twswing.data.finmind import FinMindClient
from twswing.indicators import rsi, sma
from twswing.paper.expectations import EXPECTATIONS_PATH, judge, load_expectations

TAIPEI = ZoneInfo("Asia/Taipei")
STATE_PATH = Path("paper/d3_state.json")
HISTORY_PATH = Path("paper/d3_history.csv")
D6_HISTORY_PATH = Path("paper/d6_history.csv")
D6_EXPECTATIONS_PATH = Path("paper/d6_expectations.csv")
D6_START = "2026-10-16"  # 2026-10-17 加入，與 D3 同一天起算
WARMUP_DAYS = 200  # 日曆天，足夠 40 日均線與 RSI 暖身
ETF, BENCHMARK, INDEX = "00631L", "0050", "TAIEX"
# Discord 上一律用中文名稱、不用代號（2026-10-18 使用者要求）
DISPLAY_NAMES = {"D3": "正二分批", "D6": "正二滿倉", "P1": "0050＋正二各半", "E2": "0050 定期定額"}
# E2 前瞻模擬只觀察 3 個月，50 萬分 3 期（2026-10-17 使用者決定；回測的 E2 仍是 24 期）
E2_PAPER_INSTALLMENTS = 3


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


def simulate(data: MarketData, start: str, cfg: Config, key: str = "D3") -> tuple[BacktestResult, pd.Series]:
    """從 start 跑到最新一天，回傳策略結果與同期 0050 買進持有的資產。"""
    _, rules = LEVERAGED[key]
    dates = data.index.close.dropna().index
    end = dates[-1]
    result = run_leveraged(data.etf, data.index.close, rules, etf_config(cfg), start, end, strategy=key)
    bench = benchmark_equity(data.benchmark.close, result.equity.index, cfg.account.initial_capital)
    return result, bench


def first_day_of_next_month(calendar: list[str], day: str) -> str | None:
    return next((d for d in sorted(calendar) if d[:7] > day[:7]), None)


def simulate_e2(data: MarketData, e2_start: str | None, today: str, cfg: Config) -> tuple[dict, pd.Series | None]:
    """E2 0050 定期定額的模擬帳戶：從 D3 起始日的下個月開始，每月第一個交易日開盤買一期。"""
    rules = replace(ACCUMULATION["E2"][1], installments=E2_PAPER_INSTALLMENTS)
    capital = cfg.account.initial_capital
    installment = capital / rules.installments
    summary = {"start": e2_start, "installments": rules.installments, "installment": installment,
               "installments_done": 0, "invested": 0.0, "stock_value": 0.0, "equity": capital}
    if not e2_start or today < e2_start:
        return summary, None
    res = run_accumulation(data.benchmark, rules, etf_config(cfg), e2_start, today, strategy="E2")
    if len(res.open_positions):
        pos = res.open_positions.iloc[0]
        invested, stock = float(pos["entry_price"] * pos["shares"]), float(pos["shares"] * pos["last_close"])
        # 每期的零頭與手續費不到一期的 1%，四捨五入就是已買的期數
        summary |= {"installments_done": round(invested / installment), "invested": invested, "stock_value": stock}
    summary["equity"] = float(res.equity.iloc[-1])
    return summary, res.equity


def weekly_summary(result: BacktestResult, bench: pd.Series, cfg: Config, expectations: pd.DataFrame | None) -> dict:
    """本週最後一個交易日的週報：和回測中「同樣經過幾個交易日」的結果比較。"""
    eq = result.equity
    capital = cfg.account.initial_capital
    today = eq.index[-1]
    week = date.fromisoformat(today).isocalendar()[:2]
    this_week = [d for d in eq.index if date.fromisoformat(d).isocalendar()[:2] == week]
    before = eq[eq.index < this_week[0]]
    days = len(eq) - 1
    ret = float(eq.iloc[-1] / capital - 1)
    mdd = float((eq / eq.cummax() - 1).min())
    trades = result.trades
    return {
        "week_start": this_week[0], "days": days, "return": ret,
        "week_return": float(eq.iloc[-1] / (before.iloc[-1] if len(before) else capital) - 1),
        "drawdown": float(eq.iloc[-1] / eq.max() - 1), "max_drawdown": mdd,
        "benchmark_return": float(bench.iloc[-1] / capital - 1),
        "trades_total": len(trades),
        "trades_week": trades[trades["exit_date"] >= this_week[0]].to_dict("records"),
        "judgment": judge(expectations, days, ret, mdd) if expectations is not None else None,
    }


def strategy_report(data: MarketData, start: str, cfg: Config, key: str, expectations: pd.DataFrame | None,
                    next_day: str | None, week_end: bool) -> dict:
    """單一策略的模擬帳戶：動作卡片、盤前卡片與週報都只需要這些欄位。"""
    name, rules = LEVERAGED[key]
    result, bench = simulate(data, start, cfg, key)
    return {
        "key": key,
        "name": name,
        "date": result.equity.index[-1],
        "next_trading_day": next_day,
        "ma_days": rules.ma_days,
        "etf_close": float(data.etf.close.dropna().iloc[-1]),
        "pending": result.pending,
        "position": result.open_positions.iloc[0].to_dict() if len(result.open_positions) else None,
        "equity": float(result.equity.iloc[-1]),
        "benchmark_equity": float(bench.iloc[-1]),
        "initial_capital": cfg.account.initial_capital,
        "start_date": start,
        "trades": result.trades.to_dict("records"),
        "weekly": weekly_summary(result, bench, cfg, expectations) if week_end else None,
        "history": pd.DataFrame({"equity": result.equity, "benchmark_0050": bench, "holding": result.positions}),
    }


def build_report(data: MarketData, start: str, cfg: Config, expectations: pd.DataFrame | None = None,
                 e2_start: str | None = None, d6_start: str | None = None,
                 d6_expectations: pd.DataFrame | None = None) -> dict:
    """D3 的報告，另外帶著 E2 與 D6（有給 d6_start 時）的模擬帳戶。"""
    idx = data.index.close.dropna()
    today = idx.index[-1]
    later = [d for d in data.trading_calendar if d > today]
    next_day = later[0] if later else None
    week_end = bool(next_day) and (date.fromisoformat(next_day).isocalendar()[:2]
                                   != date.fromisoformat(today).isocalendar()[:2])
    report = strategy_report(data, start, cfg, "D3", expectations, next_day, week_end)
    ma = sma(idx.to_frame(), report["ma_days"]).iloc[:, 0]
    e2, e2_equity = simulate_e2(data, e2_start or first_day_of_next_month(data.trading_calendar, start), today, cfg)
    history = report["history"]
    if e2_equity is not None:
        history["e2_equity"] = e2_equity
    report |= {
        "first_trading_day_of_month": bool(next_day and next_day[:7] != today[:7]),
        "index_close": float(idx.iloc[-1]),
        "index_ma": float(ma.iloc[-1]),
        "rsi2": float(rsi(idx.to_frame(), 2).iloc[-1, 0]),
        "e2": e2,
        "d6": strategy_report(data, d6_start, cfg, "D6", d6_expectations, next_day, week_end) if d6_start else None,
        "history": history.round(2),
    }
    report["p1_weekly"] = p1_summary(report["d6"]) if week_end and report["d6"] else None
    return report


def p1_summary(d6: dict) -> dict:
    """P1：一半資金 0050 買進持有、一半跑 D6。兩者不再平衡，等於 D6 與同期 0050 各佔一半。"""
    h = d6["history"]
    eq = (h["equity"] + h["benchmark_0050"]) / 2
    return {"return": float(eq.iloc[-1] / d6["initial_capital"] - 1), "max_drawdown": float((eq / eq.cummax() - 1).min())}


def action_card(report: dict, when: str = "明天") -> tuple[str, str, int]:
    """回傳（標題、說明、顏色），標題開頭是策略代號。盤前卡片用 when="今天"。"""
    p, pos = report["pending"], report["position"]
    name = DISPLAY_NAMES[report.get("key", "D3")]
    order_hint = "盤前 08:30–09:00 掛市價單"
    if p.get("exit"):
        return f"🔴 {name}：{when}賣出全部 00631L", f"原因：{p['exit']}\n{order_hint}", COLOR_SELL
    if p.get("buy_amount", 0) > 0:
        amount = p["buy_amount"]
        shares = math.floor(amount / report["etf_close"])
        if p["tranches_max"] == 1:
            verb = "買進全部資金"
        elif p["tranches_held"] == 0:
            verb = "買進第 1 份"
        else:
            verb = f"加碼第 {p['tranches_held'] + 1} 份"
        return (f"🟢 {name}：{when}{verb} 00631L",
                f"約 **{amount:,.0f}** 元｜約 **{shares:,}** 股\n"
                f"以 {report['date']} 收盤 {report['etf_close']:.2f} 估算・{order_hint}", COLOR_BUY)
    if pos:
        return f"⚪ {name}：{when}不動作", "持有中，續抱", COLOR_IDLE
    return f"⚪ {name}：{when}不動作", f"空手，等加權指數站上 {report['ma_days']} 日均線", COLOR_IDLE


def position_text(report: dict) -> str:
    pos = report["position"]
    if not pos:
        return "空手"
    held = pos["name"].split("（")[-1].rstrip("）")
    size = "全部資金" if report["pending"]["tranches_max"] == 1 else f"**{held}** / {report['pending']['tranches_max']} 份"
    return (f"{size}\n成本 {pos['entry_price']:.2f}・現價 {pos['last_close']:.2f}\n"
            f"未實現 **{pos['unrealized_return']:+.1%}**・{pos['holding_days']} 天")


def account_text(report: dict) -> str:
    return f"**{report['equity']:,.0f}**\n{report['equity'] / report['initial_capital'] - 1:+.1%}"


def format_message(report: dict) -> str:
    above = report["index_close"] > report["index_ma"]
    gap = report["index_close"] / report["index_ma"] - 1
    cap = report["initial_capital"]
    lines = [
        f"**{report['date']} 收盤**",
        f"🌡️ 加權指數 {report['index_close']:,.0f}，{'站上' if above else '跌破'} {report['ma_days']} 日均線 "
        f"{report['index_ma']:,.0f}（{gap:+.1%}），RSI(2) {report['rsi2']:.0f}",
    ]
    for r in filter(None, (report, report.get("d6"))):
        title, description, _ = action_card(r)
        lines.append(f"{title}｜{description.splitlines()[0]}" if r["pending"].get("buy_amount") or r["pending"].get("exit")
                     else title)
        lines.append(f"   📋 {position_text(r).replace(chr(10), '，').replace('**', '')}｜"
                     f"💰 {r['equity']:,.0f}（{r['equity'] / cap - 1:+.1%}）｜自 {r['start_date']} 起")
    lines.append(f"📊 同期 0050 {report['benchmark_equity']:,.0f}（{report['benchmark_equity'] / cap - 1:+.1%}）")
    if report["first_trading_day_of_month"]:
        lines.append(f"📅 明天（{report['next_trading_day']}）是本月第一個交易日：0050 定期定額日｜"
                     f"{e2_next_line(report['e2'])}")
    if report.get("weekly"):
        card = weekly_card(report)
        lines.append(f"{card['title']}：{card['description'].splitlines()[-1]}")
    return "\n".join(lines).replace("**", "")


def build_embeds(report: dict) -> list[dict]:
    title, description, color = action_card(report)
    gap = report["index_close"] / report["index_ma"] - 1
    above = "站上" if report["index_close"] > report["index_ma"] else "跌破"
    cards = [{
        "title": title,
        "description": description,
        "color": color,
        "fields": [
            {"name": "🌡️ 大盤", "inline": True,
             "value": f"加權 **{report['index_close']:,.0f}**\n{report['ma_days']} 日均線 {report['index_ma']:,.0f}\n"
                      f"{above} {gap:+.1%}｜RSI(2) {report['rsi2']:.0f}"},
            {"name": "📋 持倉", "inline": True, "value": position_text(report)},
            {"name": "💰 模擬帳戶", "inline": True, "value": account_text(report)},
            {"name": "📊 同期 0050", "inline": True,
             "value": f"**{report['benchmark_equity']:,.0f}**\n{report['benchmark_equity'] / report['initial_capital'] - 1:+.1%}"},
        ],
        "footer": {"text": f"正二分批・{report['date']} 收盤・自 {report['start_date']} 起模擬"},
    }]
    if report.get("d6"):
        cards.append(candidate_card(report["d6"]))
    if report["first_trading_day_of_month"]:
        cards.append({
            "title": "📅 明天是本月第一個交易日",
            "description": f"**0050 定期定額日**（{report['next_trading_day']}）\n{e2_next_line(report['e2'])}",
            "color": COLOR_REMINDER,
        })
    if report.get("weekly"):
        cards.append(weekly_card(report))
    return cards


def candidate_card(sub: dict) -> dict:
    """候選策略的精簡卡片：大盤和 0050 已經在 D3 的卡片裡。"""
    title, description, color = action_card(sub)
    return {
        "title": title,
        "description": description,
        "color": color,
        "fields": [
            {"name": "📋 持倉", "inline": True, "value": position_text(sub)},
            {"name": "💰 模擬帳戶", "inline": True, "value": account_text(sub)},
        ],
        "footer": {"text": f"{DISPLAY_NAMES[sub['key']]}・自 {sub['start_date']} 起模擬"},
    }


def e2_next_line(e2: dict) -> str:
    n = e2["installments_done"] + 1
    if n > e2["installments"]:
        return f"0050 定期定額（模擬）：{e2['installments']} 期已全部買完"
    return f"0050 定期定額（模擬）：開盤買第 {n} 期（共 {e2['installments']} 期），約 {e2['installment']:,.0f} 元"


def verdict(j: dict | None) -> tuple[str, int]:
    if j is None:
        return "（沒有回測範圍資料）", COLOR_REMINDER
    if j["ret_status"] == "low" or j["mdd_status"] == "low":
        return "⚠️ 比回測中八成的情況差。短期還不能代表策略失效，照規則繼續觀察", COLOR_WARNING
    if j["ret_status"] == "high":
        return "🎉 比回測中八成的情況好。運氣成分大，不要因此加碼", COLOR_REMINDER
    return "✅ 在回測的正常範圍內", COLOR_REMINDER


def weekly_card(report: dict) -> dict:
    w, e2 = report["weekly"], report["e2"]
    j = w["judgment"]
    text, color = verdict(j)
    days = f"前瞻模擬第 {w['days']} 個交易日" if w["days"] else "前瞻模擬今天開始"
    ret_range = f"\n回測同天數 {j['ret_low']:+.1%} ～ {j['ret_high']:+.1%}（八成）" if j else ""
    mdd_range = f"\n回測同天數九成不超過 {j['mdd_low']:.1%}" if j else ""
    if e2["installments_done"]:
        stock_ret = e2["stock_value"] / e2["invested"] - 1
        e2_text = (f"已買 **{e2['installments_done']}**/{e2['installments']} 期\n"
                   f"投入 {e2['invested']:,.0f}・持股 **{stock_ret:+.1%}**")
    else:
        e2_text = f"第 1 期：{e2['start'] or '尚未排定'}"
    subs = [r for r in (report, report.get("d6")) if r and r.get("weekly")]
    trade_lines = [f"{DISPLAY_NAMES[r['key']]} 累計完成 {r['weekly']['trades_total']} 筆" for r in subs]
    trade_lines += [f"{DISPLAY_NAMES[r['key']]} {t['exit_date'][5:].replace('-', '/')} 賣出 {t['name'].split('（')[-1].rstrip('）')} "
                    f"{t['return']:+.1%}（{t['exit_reason']}）" for r in subs for t in r["weekly"]["trades_week"]]
    fields = [
        {"name": "📈 正二分批 報酬", "inline": True,
         "value": f"**{w['return']:+.1%}**・本週 {w['week_return']:+.1%}{ret_range}"},
        {"name": "📉 正二分批 回撤", "inline": True,
         "value": f"目前 {w['drawdown']:.1%}・最深 **{w['max_drawdown']:.1%}**{mdd_range}"},
    ]
    d6 = report.get("d6")
    if d6 and d6.get("weekly"):
        w6 = d6["weekly"]
        j6 = w6["judgment"]
        mark = verdict(j6)[0].split(" ")[0] if j6 else ""
        range6 = f"\n回測同天數 {j6['ret_low']:+.1%} ～ {j6['ret_high']:+.1%}" if j6 else ""
        fields.append({"name": "🚀 正二滿倉", "inline": True,
                       "value": f"{mark} **{w6['return']:+.1%}**・回撤 {w6['max_drawdown']:.1%}{range6}"})
    if report.get("p1_weekly"):
        p1 = report["p1_weekly"]
        fields.append({"name": "🧩 0050＋正二各半", "inline": True,
                       "value": f"**{p1['return']:+.1%}**・回撤 {p1['max_drawdown']:.1%}"})
    fields += [
        {"name": "🪙 0050 定期定額", "inline": True, "value": e2_text},
        {"name": "📊 同期 0050", "inline": True, "value": f"**{w['benchmark_return']:+.1%}**"},
        {"name": "🔁 交易", "inline": False, "value": "\n".join(trade_lines)},
    ]
    return {
        "title": f"📊 週報｜{w['week_start'][5:].replace('-', '/')}～{report['date'][5:].replace('-', '/')}",
        "description": f"{days}（自 {report['start_date']} 起）\n正二分批：{text}",
        "color": color,
        "fields": fields,
        "footer": {"text": "範圍：2015 年起每個站上 40 日均線的交易日空手開始跑同一個策略，同樣天數後的結果"},
    }


def notification_text(report: dict) -> str:
    """手機推播只會顯示這一行，所以寫上日期與每個策略的明日動作。"""
    titles = [action_card(r)[0] for r in (report, report.get("d6")) if r]
    return f"{report['date']} 收盤｜" + "｜".join(titles)


def load_state(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_outputs(report: dict, state_path: Path, history_path: Path, d6_history_path: Path = D6_HISTORY_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = {k: v for k, v in report.items() if k != "history"}
    if report.get("d6"):
        state["d6"] = {k: v for k, v in report["d6"].items() if k != "history"}
        report["d6"]["history"].round(2).to_csv(d6_history_path, index_label="date")
    to_plain = lambda o: o.item() if hasattr(o, "item") else str(o)  # numpy 純量轉成一般數字
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2, default=to_plain) + "\n", encoding="utf-8")
    report["history"].to_csv(history_path, index_label="date")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="每日前瞻模擬：D3、D6、E2")
    parser.add_argument("--notify", action="store_true", help="推送到 Discord")
    parser.add_argument("--force", action="store_true", help="非交易日也產生最近一個交易日的訊息（手動測試用）")
    parser.add_argument("--start", help="模擬起始日（預設沿用狀態檔；第一次執行時為最新交易日）")
    parser.add_argument("--state", default=str(STATE_PATH))
    parser.add_argument("--history", default=str(HISTORY_PATH))
    parser.add_argument("--d6-history", default=str(D6_HISTORY_PATH))
    args = parser.parse_args(argv)

    load_dotenv(find_dotenv(usecwd=True))
    cfg = Config()
    state_path, history_path = Path(args.state), Path(args.history)
    today = datetime.now(TAIPEI).date().isoformat()
    state = load_state(state_path)
    start = args.start or state.get("start_date")
    fetch_from = (date.fromisoformat(start or today) - timedelta(days=WARMUP_DAYS)).isoformat()

    e2_start = state.get("e2", {}).get("start")
    d6_start = (state.get("d6") or {}).get("start_date")
    data = fetch_market_data(FinMindClient(os.environ.get("FINMIND_TOKEN")), fetch_from, today)
    latest = data.index.close.dropna().index[-1]
    if latest != today:
        if today in data.trading_calendar:
            message = f"⚠️ {today} 是交易日，但加權指數收盤資料還沒公布，今天的訊號沒有產生。"
            print(message)
            if args.notify:
                warning = {"title": "⚠️ 今天的訊號沒有產生", "color": COLOR_WARNING,
                           "description": f"{today} 是交易日，但加權指數收盤資料還沒公布。可以稍後到 GitHub Actions 手動重新執行。"}
                post_discord(webhook_url(INVESTOR_WEBHOOK), message, [warning])
            sys.exit(1)
        if not args.start and start and not args.force:
            print(f"{today} 不是交易日，略過。")
            return
    start = start or latest
    d6_start = d6_start or max(start, D6_START)

    report = build_report(data, start, cfg, load_expectations(EXPECTATIONS_PATH), e2_start,
                          d6_start, load_expectations(D6_EXPECTATIONS_PATH))
    print(format_message(report))
    save_outputs(report, state_path, history_path, Path(args.d6_history))
    if args.notify:
        post_discord(webhook_url(INVESTOR_WEBHOOK), notification_text(report), build_embeds(report))


if __name__ == "__main__":
    main()
