"""每月回測更新：每月第一個交易日，用 data/market/ 的最新資料重跑現在策略的回測，推到 Discord 研究頻道。

    python -m twswing.paper.monthly                    # 不是月初就略過；是月初就印出卡片
    python -m twswing.paper.monthly --notify           # 同時推送（需要 DISCORD_RESEARCH_WEBHOOK_URL）
    python -m twswing.paper.monthly --force            # 不管是不是月初，都用最新資料產生（手動測試用）
"""

from __future__ import annotations

import argparse
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from dotenv import find_dotenv, load_dotenv

from twswing.backtest.etf import load_bars, run_leveraged
from twswing.backtest.metrics import benchmark_equity, summarize
from twswing.backtest.run import LEVERAGED, etf_config
from twswing.config import Config
from twswing.data.market import MARKET_DIR, build_db
from twswing.discord import COLOR_REMINDER, RESEARCH_WEBHOOK, code_table, embed_text, post_discord, webhook_url
from twswing.paper.d3 import DISPLAY_NAMES

START = "2015-04-09"  # 與回測相同：加權指數累積滿 60 日之後


def report_cutoff(dates: pd.Index, force: bool) -> str | None:
    """資料最新的一天若是當月第一個交易日，就結算到上個月最後一個交易日；否則不產生（force 時結算到最新一天）。"""
    latest = dates[-1]
    if force:
        return latest
    before = dates[dates < latest]
    if len(before) and before[-1][:7] != latest[:7]:
        return before[-1]
    return None


def strategy_curves(store, cutoff: str, cfg: Config) -> dict[str, pd.Series]:
    ecfg = etf_config(cfg)
    index = load_bars(store, "TAIEX", "2015-01-01", cutoff)
    etf = load_bars(store, "00631L", "2015-01-01", cutoff)
    b50 = load_bars(store, "0050", "2015-01-01", cutoff)
    capital = cfg.account.initial_capital
    d6 = run_leveraged(etf, index.close, LEVERAGED["D6"][1], ecfg, START, cutoff).equity
    half = replace(ecfg, account=replace(ecfg.account, initial_capital=capital / 2))
    d6_half = run_leveraged(etf, index.close, LEVERAGED["D6"][1], half, START, cutoff).equity
    d3 = run_leveraged(etf, index.close, LEVERAGED["D3"][1], ecfg, START, cutoff).equity
    d10 = run_leveraged(etf, index.close, LEVERAGED["D10"][1], ecfg, START, cutoff).equity
    return {
        DISPLAY_NAMES["D6"]: d6,
        DISPLAY_NAMES["P1"]: d6_half + benchmark_equity(b50.close, d6_half.index, capital / 2),
        DISPLAY_NAMES["D10"]: d10,
        DISPLAY_NAMES["D3"]: d3,
        "0050 一直抱": benchmark_equity(b50.close, d6.index, capital),
    }


def period_return(eq: pd.Series, since_before: str) -> float:
    """相對 since_before 之前最後一天收盤的報酬。"""
    base = eq[eq.index < since_before]
    return float(eq.iloc[-1] / base.iloc[-1] - 1) if len(base) else float("nan")


def build_card(curves: dict[str, pd.Series], cutoff: str) -> dict:
    month_start, year_start = cutoff[:7] + "-01", cutoff[:4] + "-01-01"
    recent = [[f"{period_return(eq, month_start):+.1%}", f"{period_return(eq, year_start):+.1%}", name]
              for name, eq in curves.items()]
    long_run = []
    for name, eq in curves.items():
        m = summarize(eq)
        long_run.append([f"{m['cagr']:+.0%}", f"{m['max_drawdown']:.0%}", name])
    month = int(cutoff[5:7])
    return {
        "title": f"📈 每月回測更新｜到 {cutoff.replace('-', '/')}",
        "description": "用最新資料，把現在的策略從 2015 年 4 月重跑一次。",
        "color": COLOR_REMINDER,
        "fields": [
            {"name": f"📅 {month} 月｜今年以來", "value": code_table(recent, "rrl")},
            {"name": "📈 2015 年起：每年平均｜最慘時跌", "value": code_table(long_run, "rrl")},
        ],
        "footer": {"text": "已扣手續費（6 折）、證交稅與滑價"},
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="每月回測更新卡片")
    parser.add_argument("--notify", action="store_true", help="推送到 Discord 研究頻道")
    parser.add_argument("--force", action="store_true", help="不是月初也產生（手動測試用）")
    parser.add_argument("--market-dir", default=str(MARKET_DIR))
    args = parser.parse_args(argv)

    load_dotenv(find_dotenv(usecwd=True))
    with tempfile.TemporaryDirectory() as tmp:
        store = build_db(Path(tmp) / "market.sqlite", Path(args.market_dir))
        dates = pd.Index(store.trading_days("2015-01-01", "9999-12-31"))
        today = datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat()
        # 連假時資料不會更新：只在今天有新資料時才判斷，避免同一個月初重複發送
        cutoff = report_cutoff(dates, args.force) if args.force or dates[-1] == today else None
        if cutoff is None:
            print(f"資料最新到 {dates[-1]}，不是今天的月初，略過。")
            store.close()
            return
        card = build_card(strategy_curves(store, cutoff, Config()), cutoff)
        store.close()
    print(embed_text(card))
    if args.notify:
        post_discord(webhook_url(RESEARCH_WEBHOOK), f"每月回測更新｜到 {cutoff}", [card])


if __name__ == "__main__":
    main()
