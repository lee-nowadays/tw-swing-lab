"""前瞻模擬：每個交易日收盤後，從起始日重新跑一次 D3、D6、D10 與 E2，產生明日動作並推送到 Discord。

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
from datetime import time as clock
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
    COLOR_BUY, COLOR_IDLE, COLOR_REMINDER, COLOR_SELL, COLOR_WARNING, INVESTOR_WEBHOOK, code_table, embed_text,
    post_discord, webhook_url,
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
D10_HISTORY_PATH = Path("paper/d10_history.csv")
D10_EXPECTATIONS_PATH = Path("paper/d10_expectations.csv")
D10_START = "2026-10-16"  # 2026-10-19 收盤後加入，與其他帳戶同一天起算（10/19 開盤的買進與 D6 相同，是補算的）
SIDE_KEYS = ("d6", "d10")  # D3 報告裡另外帶著的模擬帳戶
WARMUP_DAYS = 200  # 日曆天，足夠 40 日均線與 RSI 暖身
ETF, BENCHMARK, INDEX = "00631L", "0050", "TAIEX"
# Discord 上一律用中文名稱、不用代號（2026-10-18 使用者要求）
DISPLAY_NAMES = {"D3": "正二分批", "D6": "正二滿倉", "D10": "正二交叉", "P1": "0050＋正二各半", "E2": "0050 定期定額"}
# E2 前瞻模擬只觀察 3 個月，50 萬分 3 期（2026-10-17 使用者決定；回測的 E2 仍是 24 期）
E2_PAPER_INSTALLMENTS = 3
# GitHub 的排程常延遲或漏掉，所以晚上排好幾次、隔天早上再補：14:00 以前執行時，要處理的是前一個交易日的收盤
CLOSE_READY = clock(14, 0)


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


def missed_weekly_day(days: pd.Index, start: str, today: str, weekly_through: str | None) -> tuple[str | None, str | None]:
    """上週的週報漏掉時，回傳（要補送的上週最後一個交易日, 週報已送到哪一天）。

    週報在「下一個交易日是下週」的那天送出；週五臨時休市（颱風假）時，週四收盤還以為週五要開盤，週報就漏掉了。
    weekly_through 是狀態檔記錄的最後一次週報日期；沒有記錄時（舊的狀態檔）不補送。
    """
    week = date.fromisoformat(today).isocalendar()[:2]
    earlier = [d for d in days if start <= d < today and date.fromisoformat(d).isocalendar()[:2] != week]
    if weekly_through and earlier and earlier[-1] > weekly_through:
        return earlier[-1], earlier[-1]
    return None, weekly_through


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


def weekly_summary(result: BacktestResult, bench: pd.Series, cfg: Config, expectations: pd.DataFrame | None,
                   day: str) -> dict:
    """day（該週最後一個交易日）那週的週報：和回測中「同樣經過幾個交易日」的結果比較。

    day 通常是今天；週末前的交易日臨時休市（颱風假）時，是下週補送的上週最後一個交易日。
    """
    eq, bench = result.equity[result.equity.index <= day], bench[bench.index <= day]
    capital = cfg.account.initial_capital
    week = date.fromisoformat(day).isocalendar()[:2]
    this_week = [d for d in eq.index if date.fromisoformat(d).isocalendar()[:2] == week]
    before = eq[eq.index < this_week[0]]
    days = len(eq) - 1
    ret = float(eq.iloc[-1] / capital - 1)
    mdd = float((eq / eq.cummax() - 1).min())
    trades = result.trades
    if len(trades):
        trades = trades[trades["exit_date"] <= day]
    return {
        "week_start": this_week[0], "week_end": day, "days": days, "return": ret,
        "week_return": float(eq.iloc[-1] / (before.iloc[-1] if len(before) else capital) - 1),
        "drawdown": float(eq.iloc[-1] / eq.max() - 1), "max_drawdown": mdd,
        "benchmark_return": float(bench.iloc[-1] / capital - 1),
        "benchmark_week_return": float(bench.iloc[-1] / (bench[bench.index < this_week[0]].iloc[-1]
                                                         if len(before) else capital) - 1),
        "benchmark_max_drawdown": float((bench / bench.cummax() - 1).min()),
        "trades_total": len(trades),
        "trades_week": trades[trades["exit_date"] >= this_week[0]].to_dict("records"),
        "judgment": judge(expectations, days, ret, mdd) if expectations is not None else None,
    }


def strategy_report(data: MarketData, start: str, cfg: Config, key: str, expectations: pd.DataFrame | None,
                    next_day: str | None, weekly_day: str | None) -> dict:
    """單一策略的模擬帳戶：動作卡片、盤前卡片與週報都只需要這些欄位。"""
    name, rules = LEVERAGED[key]
    result, bench = simulate(data, start, cfg, key)
    eq = result.equity
    ret, mdd = float(eq.iloc[-1] / cfg.account.initial_capital - 1), float((eq / eq.cummax() - 1).min())
    return {
        "key": key,
        "name": name,
        "date": result.equity.index[-1],
        "next_trading_day": next_day,
        "ma_days": rules.ma_days,
        "fast_ma": rules.fast_ma,
        "etf_close": float(data.etf.close.dropna().iloc[-1]),
        "etf_open": float(data.etf.open.dropna().iloc[-1]),
        "pending": result.pending,
        "position": result.open_positions.iloc[0].to_dict() if len(result.open_positions) else None,
        "equity": float(result.equity.iloc[-1]),
        "benchmark_equity": float(bench.iloc[-1]),
        "initial_capital": cfg.account.initial_capital,
        "start_date": start,
        "trades": result.trades.to_dict("records"),
        "weekly": weekly_summary(result, bench, cfg, expectations, weekly_day) if weekly_day and weekly_day >= start else None,
        "judgment": judge(expectations, len(eq) - 1, ret, mdd) if expectations is not None else None,
        "history": pd.DataFrame({"equity": result.equity, "benchmark_0050": bench, "holding": result.positions}),
    }


def build_report(data: MarketData, start: str, cfg: Config, expectations: pd.DataFrame | None = None,
                 e2_start: str | None = None, d6_start: str | None = None,
                 d6_expectations: pd.DataFrame | None = None, prev_state: dict | None = None,
                 d10_start: str | None = None, d10_expectations: pd.DataFrame | None = None) -> dict:
    """D3 的報告，另外帶著 E2、D6、D10（有給起始日時）的模擬帳戶。"""
    idx = data.index.close.dropna()
    today = idx.index[-1]
    later = [d for d in data.trading_calendar if d > today]
    next_day = later[0] if later else None
    week_end = bool(next_day) and (date.fromisoformat(next_day).isocalendar()[:2]
                                   != date.fromisoformat(today).isocalendar()[:2])
    weekly_day, weekly_through = missed_weekly_day(idx.index, start, today, (prev_state or {}).get("weekly_through"))
    if week_end:
        weekly_day = weekly_through = today
    report = strategy_report(data, start, cfg, "D3", expectations, next_day, weekly_day)
    ma = sma(idx.to_frame(), report["ma_days"]).iloc[:, 0]
    etf_closes = data.etf.close.dropna()
    e2, e2_equity = simulate_e2(data, e2_start or first_day_of_next_month(data.trading_calendar, start), today, cfg)
    history = report["history"]
    if e2_equity is not None:
        history["e2_equity"] = e2_equity
    report |= {
        "first_trading_day_of_month": bool(next_day and next_day[:7] != today[:7]),
        "index_close": float(idx.iloc[-1]),
        "index_ma": float(ma.iloc[-1]),
        "rsi2": float(rsi(idx.to_frame(), 2).iloc[-1, 0]),
        "index_change": float(idx.iloc[-1] / idx.iloc[-2] - 1) if len(idx) > 1 else 0.0,
        "etf_change": float(etf_closes.iloc[-1] / etf_closes.iloc[-2] - 1) if len(etf_closes) > 1 else 0.0,
        "e2": e2,
        "d6": strategy_report(data, d6_start, cfg, "D6", d6_expectations, next_day, weekly_day) if d6_start else None,
        "d10": strategy_report(data, d10_start, cfg, "D10", d10_expectations, next_day, weekly_day) if d10_start else None,
        "weekly_through": weekly_through,
        "history": history.round(2),
    }
    if report["d10"]:
        rules = LEVERAGED["D10"][1]
        fast, slow = (float(sma(idx.to_frame(), n).iloc[-1, 0]) for n in (rules.fast_ma, rules.ma_days))
        report["cross_gap"] = fast / slow - 1
    report["p1_weekly"] = p1_summary(report["d6"]) if weekly_day and report["d6"] else None
    report["executions"] = execution_lines(report, prev_state or {}, cfg)
    return report


def execution_lines(report: dict, prev_state: dict, cfg: Config) -> list[str]:
    """核對昨天說今天開盤要做的事，今天有沒有照做（行為與回測一致）。"""
    lines = []
    pairs = [(report, prev_state)] + [(report.get(k), prev_state.get(k) or {}) for k in SIDE_KEYS]
    for now, prev in pairs:
        if not now or prev.get("next_trading_day") != now["date"]:
            continue  # 昨天的狀態不是前一個交易日（第一天、手動測試）就不核對
        name, plan = DISPLAY_NAMES[now["key"]], prev["pending"]
        before = (prev.get("position") or {}).get("shares", 0)
        after = (now.get("position") or {}).get("shares", 0)
        if plan.get("exit"):
            sold = [t for t in now["trades"] if t["exit_date"] == now["date"]]
            if sold:
                lines.append(f"✅ {name}：已全部賣出，這筆 {sold[-1]['return']:+.1%}（{plan['exit']}）")
            else:
                lines.append(f"⚠️ {name}：計畫賣出但沒有成交（可能跌停鎖死），下個交易日再賣")
        elif plan.get("buy_amount", 0) > 0:
            if after > before:
                price = now["etf_open"] * (1 + cfg.cost.slippage)
                lines.append(f"✅ {name}：買進 {after - before:,} 股，成交 {price:.2f}（開盤 {now['etf_open']:.2f}）")
            else:
                lines.append(f"⚠️ {name}：計畫買進但沒有成交（可能漲停鎖死）")
    e2_prev, e2_now = prev_state.get("e2") or {}, report["e2"]
    if prev_state.get("next_trading_day") == report["date"] and prev_state.get("first_trading_day_of_month") and e2_prev:
        n = e2_prev.get("installments_done", 0) + 1
        if n <= e2_now["installments"]:
            ok = e2_now["installments_done"] >= n
            lines.append(f"✅ 0050 定期定額：已買第 {n} 期" if ok else f"⚠️ 0050 定期定額：第 {n} 期沒有買到")
    return lines


def p1_summary(d6: dict) -> dict:
    """P1：一半資金 0050 買進持有、一半跑 D6。兩者不再平衡，等於 D6 與同期 0050 各佔一半。"""
    h = d6["history"]
    eq = (h["equity"] + h["benchmark_0050"]) / 2
    if d6.get("weekly"):
        eq = eq[eq.index <= d6["weekly"]["week_end"]]
    before = eq[eq.index < d6["weekly"]["week_start"]] if d6.get("weekly") else eq.iloc[:0]
    capital = d6["initial_capital"]
    return {"return": float(eq.iloc[-1] / capital - 1), "max_drawdown": float((eq / eq.cummax() - 1).min()),
            "week_return": float(eq.iloc[-1] / (before.iloc[-1] if len(before) else capital) - 1)}


# ---------- Discord 卡片（手機閱讀：一張卡講完明天要做的事，數字用等寬表格對齊） ----------

ORDER_HINT = "08:30–09:00 掛市價單"


def accounts(report: dict) -> list[dict]:
    """有開的模擬帳戶，依卡片上的順序：正二分批、正二滿倉、正二交叉。"""
    return [report] + [report[k] for k in SIDE_KEYS if report.get(k)]


def wait_text(report: dict) -> str:
    if report.get("fast_ma"):
        return "等月線站上季線"
    return f"等站上 {report['ma_days']} 日均線"


def man(amount: float) -> str:
    """166,667 → 16.7 萬。"""
    return f"{amount / 10_000:.1f}".rstrip("0").rstrip(".") + " 萬"


def action_line(report: dict) -> tuple[str, str, int]:
    """一個策略明天（或今天）要做的事：（卡片裡的一行、推播用的短句、顏色）。"""
    name = DISPLAY_NAMES[report.get("key", "D3")]
    p = report["pending"]
    if p.get("exit"):
        return f"🔴 **{name}**：全部賣出（{p['exit']}）", f"🔴 {name} 全部賣出", COLOR_SELL
    if p.get("buy_amount", 0) > 0:
        amount = p["buy_amount"]
        shares = math.floor(amount / report["etf_close"])
        if p["tranches_max"] == 1:
            what = "全部資金買進"
        elif p["tranches_held"] == 0:
            what = "買第 1 份"
        else:
            what = f"加碼第 {p['tranches_held'] + 1} 份"
        return f"🟢 **{name}**：{what}，約 {shares:,} 股（約 {man(amount)}元）", f"🟢 {name} {what}", COLOR_BUY
    if report["position"]:
        return f"⚪ **{name}**：不動作（續抱）", f"⚪ {name} 不動作", COLOR_IDLE
    return f"⚪ **{name}**：不動作（空手，{wait_text(report)}）", f"⚪ {name} 不動作", COLOR_IDLE


def e2_action_line(e2: dict) -> tuple[str, str, int] | None:
    n = e2["installments_done"] + 1
    if n > e2["installments"]:
        return None
    return (f"🟢 **0050 定期定額**：買第 {n} 期（共 {e2['installments']} 期），約 {man(e2['installment'])}元",
            f"🟢 0050 定期定額 第 {n} 期", COLOR_BUY)


def todo(report: dict, include_e2: bool) -> tuple[list[str], list[str], int]:
    """所有策略的動作：（卡片行、推播短句、整張卡的顏色）。"""
    items = [action_line(r) for r in accounts(report)]
    if include_e2 and (e2 := e2_action_line(report["e2"])):
        items.append(e2)
    lines, shorts, colors = (list(x) for x in zip(*items))
    color = COLOR_SELL if COLOR_SELL in colors else COLOR_BUY if COLOR_BUY in colors else COLOR_IDLE
    return lines, shorts, color


def order_hint(report: dict) -> str:
    return f"掛單：{ORDER_HINT}（股數以 {report['date'][5:].replace('-', '/')} 收盤 {report['etf_close']:.2f} 估算）"


def position_line(report: dict) -> str:
    name, pos = DISPLAY_NAMES[report.get("key", "D3")], report["position"]
    if not pos:
        return f"{name}：空手"
    held = pos["name"].split("（")[-1].rstrip("）")
    size = "全部資金" if report["pending"]["tranches_max"] == 1 else f"{held.replace(' 份', '')}/{report['pending']['tranches_max']} 份"
    return f"{name}：{size}｜成本 {pos['entry_price']:.2f}｜{pos['unrealized_return']:+.1%}"


def account_rows(report: dict) -> list[list[str]]:
    """模擬帳戶：金額、報酬、名稱（名稱放最後一欄）。"""
    cap = report["initial_capital"]
    rows = [(report["equity"], DISPLAY_NAMES["D3"])]
    if d6 := report.get("d6"):
        rows += [(d6["equity"], DISPLAY_NAMES["D6"]), ((d6["equity"] + d6["benchmark_equity"]) / 2, DISPLAY_NAMES["P1"])]
    if d10 := report.get("d10"):
        rows.append((d10["equity"], DISPLAY_NAMES["D10"]))
    rows.append((report["benchmark_equity"], "0050 一直抱"))
    return [[f"{eq:,.0f}", f"{eq / cap - 1:+.1%}", name] for eq, name in rows]


def build_embeds(report: dict) -> list[dict]:
    lines, _, color = todo(report, include_e2=report["first_trading_day_of_month"])
    any_order = color != COLOR_IDLE
    when = day_label(report)
    gap = report["index_close"] / report["index_ma"] - 1
    above = "站上" if report["index_close"] > report["index_ma"] else "跌破"
    late = [f"⏰ GitHub 排程延遲，{report['date'][5:].replace('-', '/')} 收盤的卡片現在才送出"] if sent_late(report) else []
    cards = [{
        "title": f"📮 {when}開盤要做的事" if any_order else f"⚪ {when}不用動作",
        "description": "\n".join(late + lines + ([order_hint(report)] if any_order else [])),
        "color": color,
        "fields": [
            {"name": "🔍 今日複盤", "value": daily_review(report, above, gap)},
            {"name": "📋 持倉", "value": "\n".join(position_line(r) for r in accounts(report))},
            {"name": f"💰 模擬帳戶（自 {report['start_date'][5:].replace('-', '/')} 起）",
             "value": code_table(account_rows(report), "rrl")},
        ],
        "footer": {"text": f"{report['date']} 收盤"},
    }]
    if report.get("weekly"):
        cards.append(weekly_card(report))
    return cards


def daily_pnl_rows(report: dict) -> list[list[str]]:
    """今天每個帳戶賺賠多少：漲跌、金額、名稱。"""
    h = report["history"]
    if len(h) < 2:
        return []
    curves = [(h["equity"], DISPLAY_NAMES["D3"])]
    if d6 := report.get("d6"):
        h6 = d6["history"]
        curves += [(h6["equity"], DISPLAY_NAMES["D6"]), ((h6["equity"] + h6["benchmark_0050"]) / 2, DISPLAY_NAMES["P1"])]
    if d10 := report.get("d10"):
        curves.append((d10["history"]["equity"], DISPLAY_NAMES["D10"]))
    curves.append((h["benchmark_0050"], "0050 一直抱"))
    return [[f"{eq.iloc[-1] / eq.iloc[-2] - 1:+.1%}", f"{eq.iloc[-1] - eq.iloc[-2]:+,.0f}", name]
            for eq, name in curves if len(eq) > 1]


def daily_review(report: dict, above: str, gap: float) -> str:
    lines = [f"加權 {report['index_close']:,.0f}（{report['index_change']:+.1%}）｜{above} {report['ma_days']} 日均線"
             f"（{gap:+.1%}）｜00631L {report['etf_change']:+.1%}"]
    if "cross_gap" in report:
        g = report["cross_gap"]
        lines.append(f"月線{'高於' if g > 0 else '低於'}季線 {g:+.1%}")
    lines += report.get("executions", [])
    if rows := daily_pnl_rows(report):
        lines.append(code_table(rows, "rrl"))
    lines += verdict_lines(report)
    return "\n".join(lines)


def verdict_lines(report: dict, weekly: bool = False) -> list[str]:
    """各帳戶是否在正常範圍內；weekly 時用週報那天的判斷（補送上週週報時和今天不同）。"""
    normal, lines = [], []
    for r in accounts(report):
        j = (r.get("weekly") or {}).get("judgment") if weekly else r.get("judgment")
        if not j:
            continue
        name = DISPLAY_NAMES[r["key"]]
        if j["ret_status"] == "low" or j["mdd_status"] == "low":
            lines.append(f"⚠️ {name}：比過去 8 成的情況差。短期還不能代表策略失效，照規則繼續觀察")
        elif j["ret_status"] == "high":
            lines.append(f"🎉 {name}：比過去 8 成的情況好。運氣成分大，不要因此加碼")
        else:
            normal.append(name)
    if normal:
        lines.insert(0, f"✅ {'、'.join(normal)}：在正常範圍內")
    return lines


def weekly_card(report: dict) -> dict:
    w, e2 = report["weekly"], report["e2"]
    p1 = report.get("p1_weekly")
    subs = [r for r in accounts(report) if r.get("weekly")]
    returns = [[f"{r['weekly']['return']:+.1%}", f"{r['weekly']['week_return']:+.1%}", DISPLAY_NAMES[r["key"]]] for r in subs]
    drawdowns = [[f"{r['weekly']['max_drawdown']:.1%}", DISPLAY_NAMES[r["key"]]] for r in subs]
    if p1:
        returns.append([f"{p1['return']:+.1%}", f"{p1['week_return']:+.1%}", DISPLAY_NAMES["P1"]])
        drawdowns.append([f"{p1['max_drawdown']:.1%}", DISPLAY_NAMES["P1"]])
    returns.append([f"{w['benchmark_return']:+.1%}", f"{w['benchmark_week_return']:+.1%}", "0050 一直抱"])
    drawdowns.append([f"{w['benchmark_max_drawdown']:.1%}", "0050 一直抱"])
    ranges = [[f"{r['weekly']['judgment']['ret_low']:+.0%} ~ {r['weekly']['judgment']['ret_high']:+.0%}", DISPLAY_NAMES[r["key"]]]
              for r in subs if r["weekly"]["judgment"]]
    if e2["installments_done"]:
        e2_text = (f"已買 {e2['installments_done']}/{e2['installments']} 期，投入 {man(e2['invested'])}元，"
                   f"持股 {e2['stock_value'] / e2['invested'] - 1:+.1%}")
    else:
        e2_text = f"第 1 期：{(e2['start'] or '尚未排定')[5:].replace('-', '/')}"
    trades = [f"{DISPLAY_NAMES[r['key']]}：{t['exit_date'][5:].replace('-', '/')} 賣出 {t['return']:+.1%}（{t['exit_reason']}）"
              for r in subs for t in r["weekly"]["trades_week"]]
    days = f"模擬第 {w['days']} 個交易日" if w["days"] else "模擬今天開始"
    late = ([f"⏰ {w['week_end'][5:].replace('-', '/')} 之後臨時休市，上週的週報現在補上"]
            if w["week_end"] != report["date"] else [])
    fields = [
        {"name": "💰 累計報酬｜本週", "value": code_table(returns, "rrl")},
        {"name": "📉 最慘時從高點跌多少", "value": code_table(drawdowns, "rl")},
    ]
    if ranges:
        fields.append({"name": "🧭 正常範圍（過去同樣天數，8 成落在）", "value": code_table(ranges, "rl")})
    fields += [
        {"name": "🪙 0050 定期定額", "value": e2_text},
        {"name": "🔁 本週賣出", "value": "\n".join(trades) or "沒有"},
    ]
    verdicts = verdict_lines(report, weekly=True)
    warn = any(line.startswith("⚠️") for line in verdicts)
    return {
        "title": f"📊 週報｜{w['week_start'][5:].replace('-', '/')}～{w['week_end'][5:].replace('-', '/')}",
        "description": "\n".join([*late, f"{days}（自 {report['start_date'][5:].replace('-', '/')} 起）", *verdicts]),
        "color": COLOR_WARNING if warn else COLOR_REMINDER,
        "fields": fields,
    }


def format_message(report: dict) -> str:
    return "\n\n".join(embed_text(e) for e in build_embeds(report))


def sent_late(report: dict) -> bool:
    """排程延遲到收盤隔天才送出（早上補送）。"""
    return report.get("sent_on", report["date"]) > report["date"]


def day_label(report: dict, short: bool = False) -> str:
    """「明天（10/20）」；隔天早上才補送時只寫日期，避免「明天」講錯。"""
    nxt = (report["next_trading_day"] or "")[5:].replace("-", "/")
    if sent_late(report):
        label = nxt or "下個交易日"
        return label if short else f"{label} "
    return "明天" if short or not nxt else f"明天（{nxt}）"


def notification_text(report: dict) -> str:
    """手機推播只會顯示這一行，所以寫上日期與明天每個策略的動作。"""
    _, shorts, color = todo(report, include_e2=report["first_trading_day_of_month"])
    date = report["date"][5:].replace("-", "/")
    when = day_label(report, short=True)
    if color == COLOR_IDLE:
        return f"{date} 收盤｜{when}不用動作"
    return f"{date} 收盤｜{when}：" + "｜".join(x for x in shorts if not x.startswith("⚪"))


def load_state(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_outputs(report: dict, state_path: Path, history_path: Path, d6_history_path: Path = D6_HISTORY_PATH,
                 d10_history_path: Path = D10_HISTORY_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = {k: v for k, v in report.items() if k != "history"}
    for key, path in (("d6", d6_history_path), ("d10", d10_history_path)):
        if report.get(key):
            state[key] = {k: v for k, v in report[key].items() if k != "history"}
            report[key]["history"].round(2).to_csv(path, index_label="date")
    to_plain = lambda o: o.item() if hasattr(o, "item") else str(o)  # numpy 純量轉成一般數字
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2, default=to_plain) + "\n", encoding="utf-8")
    report["history"].to_csv(history_path, index_label="date")


def target_day(calendar: list[str], now: datetime) -> str:
    """現在應該已經有收盤資料的最近一個交易日：交易日 14:00 以後是今天，否則是前一個交易日（早上補送昨晚的卡片）。"""
    today = now.date().isoformat()
    if today in calendar and now.time() >= CLOSE_READY:
        return today
    return max(d for d in calendar if d < today)


def already_done(state: dict, target: str) -> bool:
    """這個交易日的收盤卡片已經產生過（例如手動補送後，延遲的排程才啟動）。再跑一次會把今天的狀態當成昨天的計畫來核對。"""
    return state.get("date", "") >= target


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="每日前瞻模擬：D3、D6、D10、E2")
    parser.add_argument("--notify", action="store_true", help="推送到 Discord")
    parser.add_argument("--force", action="store_true", help="非交易日也產生最近一個交易日的訊息（手動測試用）")
    parser.add_argument("--start", help="模擬起始日（預設沿用狀態檔；第一次執行時為最新交易日）")
    parser.add_argument("--state", default=str(STATE_PATH))
    parser.add_argument("--history", default=str(HISTORY_PATH))
    parser.add_argument("--d6-history", default=str(D6_HISTORY_PATH))
    parser.add_argument("--d10-history", default=str(D10_HISTORY_PATH))
    args = parser.parse_args(argv)

    load_dotenv(find_dotenv(usecwd=True))
    cfg = Config()
    state_path, history_path = Path(args.state), Path(args.history)
    now = datetime.now(TAIPEI)
    today = now.date().isoformat()
    state = load_state(state_path)
    start = args.start or state.get("start_date")
    fetch_from = (date.fromisoformat(start or today) - timedelta(days=WARMUP_DAYS)).isoformat()

    e2_start = state.get("e2", {}).get("start")
    d6_start = (state.get("d6") or {}).get("start_date")
    d10_start = (state.get("d10") or {}).get("start_date")
    data = fetch_market_data(FinMindClient(os.environ.get("FINMIND_TOKEN")), fetch_from, today)
    latest = data.index.close.dropna().index[-1]
    if not args.force and not args.start:
        target = target_day(data.trading_calendar, now)
        if already_done(state, target):
            print(f"{target} 的收盤卡片已經產生過，略過。")
            return
        if latest < target:
            message = f"⚠️ {target} 的加權指數收盤資料還沒公布，訊號沒有產生。"
            print(message)
            if target == today:
                return  # 晚上：等下一個排程再試
            if state.get("missing_warned") == target:
                return  # 已經警告過這一天，之後的排程不再重複推送；資料公布後照常產生卡片
            if args.notify:  # 隔天早上補送時還是沒有資料，才通知
                warning = {"title": "⚠️ 昨天的訊號沒有產生", "color": COLOR_WARNING,
                           "description": f"{target} 的加權指數收盤資料到現在還沒公布。如果那天是颱風假或臨時休市，"
                                          "可以忽略（交易日曆過一兩天就會更新）；否則可以稍後到 GitHub Actions 手動重新執行。"}
                post_discord(webhook_url(INVESTOR_WEBHOOK), message, [warning])
                # 記在狀態檔（workflow 會 commit），同一天只警告一次；颱風假時 FinMind 的交易日曆可能好幾天才更新
                state["missing_warned"] = target
                state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                return
            sys.exit(1)
    start = start or latest
    d6_start = d6_start or max(start, D6_START)
    d10_start = d10_start or max(start, D10_START)

    report = build_report(data, start, cfg, load_expectations(EXPECTATIONS_PATH), e2_start,
                          d6_start, load_expectations(D6_EXPECTATIONS_PATH), prev_state=state,
                          d10_start=d10_start, d10_expectations=load_expectations(D10_EXPECTATIONS_PATH))
    report["sent_on"] = today
    print(format_message(report))
    save_outputs(report, state_path, history_path, Path(args.d6_history), Path(args.d10_history))
    if args.notify:
        post_discord(webhook_url(INVESTOR_WEBHOOK), notification_text(report), build_embeds(report))


if __name__ == "__main__":
    main()
