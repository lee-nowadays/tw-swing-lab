"""執行回測並輸出 HTML 報告。

    python -m twswing.backtest.run                       # 樣本內（2015–2021），含參數敏感度
    python -m twswing.backtest.run --out-of-sample --confirm-frozen   # 樣本外驗收，只在參數凍結後跑一次
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import date

from twswing.backtest.engine import run_backtest
from twswing.backtest.metrics import benchmark_equity, check_criteria, summarize
from twswing.backtest.panel import load_panel
from twswing.backtest.report import build_payload, write_report
from twswing.config import Config
from twswing.data.store import Store
from twswing.strategies import STRATEGIES

SENSITIVITY_STOPS = (0.05, 0.06, 0.07, 0.08, 0.10)
SENSITIVITY_HOLDS = (5, 7, 10, 12, 15)


def with_risk(cfg: Config, stop: float, hold: int) -> Config:
    return replace(cfg, risk=replace(cfg.risk, stop_loss_pct=stop, max_holding_days=hold))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="執行回測並輸出 HTML 報告")
    parser.add_argument("--db", default="data/twswing.sqlite")
    parser.add_argument("--out-of-sample", action="store_true", help="樣本外驗收（2022 至今）")
    parser.add_argument("--confirm-frozen", action="store_true", help="確認參數已凍結，才允許跑樣本外")
    parser.add_argument("--strategies", default="A,B,C")
    parser.add_argument("--output")
    args = parser.parse_args(argv)

    cfg = Config()
    bt = cfg.backtest
    if args.out_of_sample:
        if not args.confirm_frozen:
            sys.exit("樣本外只能在參數凍結後跑一次。確認後加上 --confirm-frozen。")
        label, start, end = "樣本外", bt.out_of_sample_start, date.today().isoformat()
    else:
        label, start, end = "樣本內", bt.in_sample_start, bt.in_sample_end

    store = Store(args.db)
    print(f"載入資料 {bt.in_sample_start} – {end} …", flush=True)
    panel = load_panel(store, bt.in_sample_start, end, cfg.universe.top_n_by_turnover, cfg.universe.always_include)
    end = panel.dates[panel.dates <= end][-1]
    start = panel.dates[panel.dates >= start][0]
    # 指標暖身：加權指數滿 60 日、且已有標的池之後才開始模擬，策略與 0050 從同一天起算
    ready = (panel.index_close.notna().cumsum() >= cfg.risk.market_ma_days) & panel.in_universe.any(axis=1)
    warmup_done = panel.dates[ready.to_numpy()][0]
    if warmup_done > start:
        print(f"指標暖身至 {warmup_done}，模擬從這天開始", flush=True)
        start = warmup_done

    # 策略 B 需要投信資料：檢查標的池內有多少股票日有資料
    in_window = panel.in_universe.loc[start:end]
    has_trust = panel.trust_net.reindex_like(panel.close).loc[start:end].notna() & in_window
    coverage = has_trust.to_numpy().sum() / max(1, in_window.to_numpy().sum())
    if coverage < 0.9:
        print(f"警告：標的池只有 {coverage:.0%} 的股票日有投信資料，策略 B 的結果會偏少", flush=True)

    b_eq = benchmark_equity(panel.benchmark_close, panel.dates[(panel.dates >= start) & (panel.dates <= end)],
                            cfg.account.initial_capital)
    b_m = summarize(b_eq)

    results, sensitivity = {}, {"stops": SENSITIVITY_STOPS, "holds": SENSITIVITY_HOLDS, "cells": {},
                                "benchmark": b_m["return_over_drawdown"],
                                "current": {"stop": cfg.risk.stop_loss_pct, "hold": cfg.risk.max_holding_days}}
    for key in args.strategies.split(","):
        name, fn = STRATEGIES[key]
        signals = fn(panel)
        res = run_backtest(panel, signals, cfg, start, end, key)
        m = summarize(res.equity, res.trades)
        results[key] = (name, res, m, check_criteria(m, b_m))
        print(f"{key} {name}：年化 {m['cagr']:.1%}、最大回撤 {m['max_drawdown']:.1%}、"
              f"報酬÷回撤 {m['return_over_drawdown']:.2f}、{m['trades']} 筆", flush=True)
        if not args.out_of_sample:
            sensitivity["cells"][key] = [
                [summarize(run_backtest(panel, signals, with_risk(cfg, s, h), start, end, key).equity)["return_over_drawdown"]
                 for h in SENSITIVITY_HOLDS]
                for s in SENSITIVITY_STOPS
            ]
    print(f"0050 買進持有：年化 {b_m['cagr']:.1%}、最大回撤 {b_m['max_drawdown']:.1%}、"
          f"報酬÷回撤 {b_m['return_over_drawdown']:.2f}", flush=True)

    c = cfg.cost
    params = {
        "初始資金": f"{cfg.account.initial_capital:,.0f}",
        "最大持股": f"{cfg.account.max_positions} 檔",
        "單筆風險": f"{cfg.account.risk_per_trade:.0%}",
        "停損": f"-{cfg.risk.stop_loss_pct:.0%}",
        "持有上限": f"{cfg.risk.max_holding_days} 天",
        "大盤濾網": f"加權指數 {cfg.risk.market_ma_days} 日均線",
        "標的池": f"成交值前 {cfg.universe.top_n_by_turnover} 名",
        "成本": f"手續費 {c.commission_rate:.4%} × {c.commission_discount * 10:g} 折、證交稅 {c.sell_tax_rate:.1%}、滑價 {c.slippage:.1%}",
    }
    payload = build_payload(
        title="台股波段策略回測報告",
        period={"label": label, "start": start, "end": end},
        params=params,
        results=results,
        benchmark=(b_eq, b_m),
        sensitivity=None if args.out_of_sample else sensitivity,
    )
    out = args.output or f"reports/backtest-{'out-of-sample' if args.out_of_sample else 'in-sample'}-{date.today()}.html"
    print(f"報告：{write_report(out, payload)}")


if __name__ == "__main__":
    main()
