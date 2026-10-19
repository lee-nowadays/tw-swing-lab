"""執行回測並輸出 HTML 報告。

    python -m twswing.backtest.run                         # 個股策略 A、B、C（樣本內），含參數敏感度
    python -m twswing.backtest.run --strategies D1,D2      # 正二 ETF 策略
    python -m twswing.backtest.run --strategies E          # 0050 長期投入（E1、E2、E3）
    python -m twswing.backtest.run --strategies D4,D5      # D3 加上美股規則（自動加入 D3 對照，只限樣本內）
    python -m twswing.backtest.run --out-of-sample --confirm-frozen   # 樣本外驗收，只在參數凍結後跑一次

一份報告最多放 3 個策略；不同類別的策略請分開執行。
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from functools import partial
from datetime import date

from twswing.backtest.engine import run_backtest
from twswing.backtest.etf import AccumulationRules, LeveragedRules, load_bars, run_accumulation, run_leveraged
from twswing.backtest.metrics import benchmark_equity, check_criteria, summarize
from twswing.backtest.panel import load_panel
from twswing.backtest.report import build_payload, write_report
from twswing.backtest.momentum import breakout_targets, industry_targets, market_risk_off, momentum_targets
from twswing.backtest.rebalance import run_rebalance
from twswing.backtest.revenue import revenue_targets
from twswing.config import Config
from twswing.data.store import Store
from twswing.data.us import US_SYMBOLS, load_us_close, overnight_return
from twswing.strategies import STRATEGIES, breakout_ma_exit, trust_until_selling

STOCK_STOPS = (0.05, 0.06, 0.07, 0.08, 0.10)
STOCK_HOLDS = (5, 7, 10, 12, 15)
# 沒有時間停損的改版，第二個軸改測策略自己的出場參數：(欄名, 數值, 標籤格式, 產生訊號, 目前值)
VARIANT_AXES = {
    "A2": ("出場均線", (10, 20, 30), "{} 日", lambda v: partial(breakout_ma_exit, exit_ma=v), 20),
    "B2": ("連續賣超", (1, 2, 3), "{} 天", lambda v: partial(trust_until_selling, sell_days=v), 2),
}

LEVERAGED = {
    "D1": ("正二趨勢", LeveragedRules(mode="trend")),
    "D2": ("正二拉回分批", LeveragedRules(mode="pullback", tranches=3, add_step=0.10)),
    # 樣本內 30–55 日均線表現穩定，取中間的 40 日（2026-10-17 凍結）
    "D3": ("正二趨勢加碼", LeveragedRules(mode="trend_pullback", tranches=3, ma_days=40)),
    # 候選：D3 加上美股規則（2026-10-17 登記，樣本外已用掉，只在樣本內評估）
    "D4": ("美股大跌暫停買進", LeveragedRules(mode="trend_pullback", tranches=3, ma_days=40, us_block=0.03)),
    "D5": ("美股大跌先賣出", LeveragedRules(mode="trend_pullback", tranches=3, ma_days=40, us_exit=0.04)),
    # 候選：提高投入比例，目標是報酬高於 0050（2026-10-17 登記）
    "D6": ("一次買滿", LeveragedRules(mode="trend", ma_days=40)),
    "D7": ("兩份起跳", LeveragedRules(mode="trend_pullback", tranches=3, initial_tranches=2, ma_days=40)),
    # 候選：D6 的出場改善，減少盤整時反覆被洗（2026-10-17 登記）
    "D8": ("緩衝帶出場", LeveragedRules(mode="trend", ma_days=40, exit_buffer=0.02)),
    "D9": ("連續確認出場", LeveragedRules(mode="trend", ma_days=40, exit_confirm=3)),
    # 觀察：D6 的訊號改成月線在季線之上（2026-10-19 加入前瞻模擬；回測結果已先看過，見 SPEC）
    "D10": ("月線×季線交叉", LeveragedRules(mode="trend", ma_days=60, fast_ma=20)),
}
LEVERAGED_MIN_TRADES = {"D1": 20, "D2": 100, "D3": 20, "D4": 20, "D5": 20, "D6": 20, "D7": 20, "D8": 20, "D9": 20, "D10": 20}
# D8、D9 的敏感度：(規則欄位, 數值, 標籤)；門檻是和 D6 比（SPEC「題目 3」）
EXIT_AXES = {"D8": ("exit_buffer", (0.01, 0.02, 0.03), "緩衝 {:.0%}"), "D9": ("exit_confirm", (2, 3, 5), "連續 {} 天")}
# 0050 搭配 D6／D3：(名稱, 搭配的策略)；敏感度為 0050 的比例（SPEC「題目 1」）
COMBOS = {"P1": ("0050＋D6", "D6"), "P2": ("0050＋D3", "D3")}
COMBO_WEIGHTS = (0.3, 0.5, 0.7)
COMBO_WEIGHT = 0.5
# 每月換股的選股組合：(名稱, 列軸, 欄軸, 主設定)；敏感度與門檻見 SPEC「題目 2」「題目 4」
TOPS = ("持股", (5, 10, 20), "{} 檔")
LOOKBACKS = ("回看", (20, 60, 120), "{} 日")
PORTFOLIOS = {
    "R1": ("月營收成長", TOPS, ("營收期間", (1, 3, 6), "{} 個月"), (10, 3)),
    "M1": ("強勢股動能", TOPS, LOOKBACKS, (10, 60)),
    "M2": ("強勢股動能＋大盤濾網", TOPS, LOOKBACKS, (10, 60)),
    "M3": ("剛起漲強勢股", TOPS, ("漲幅上限", (0.3, 0.5, 0.8), "{:.0%}"), (10, 0.5)),
    "S1": ("產業輪動", ("產業數", (1, 2, 3), "{} 個"), LOOKBACKS, (2, 60)),
}
INDUSTRY_SIZES = {1: 10, 2: 5, 3: 3}  # S1：產業數 → 每個產業買幾檔
PORTFOLIO_MIN_BETTER = 8
PORTFOLIO_MIN_TRADES = 100
# D6、D7 的敏感度：均線天數；門檻看年化報酬是否高於 0050（SPEC「提高報酬的候選」）
RETURN_AXES = {"D6": (20, 40, 60, 120, 200), "D7": (30, 40, 55)}
RETURN_MIN_BETTER_SHARE = 0.8
US_SIGNAL = "^SOX"
US_INDICATORS = ("^SOX", "TSM")
# 美股規則的敏感度：(規則欄位, 門檻)
US_AXES = {"D4": ("us_block", (0.02, 0.03, 0.04)), "D5": ("us_exit", (0.03, 0.04, 0.05))}
# 進入前瞻模擬的條件（SPEC「美股訊號候選策略」）
US_MIN_BETTER_CELLS = 5
US_MIN_EVENTS = 10
LEVERAGED_STOPS = (0.20, 0.25, 0.30, 0.40, None)
D1_MAS = (40, 60, 80)
D2_STEPS = (0.05, 0.10, 0.15)

ACCUMULATION = {
    "E1": ("0050 一次投入", AccumulationRules(mode="lump")),
    "E2": ("0050 定期定額", AccumulationRules(mode="dca")),
    "E3": ("0050 逢跌加碼", AccumulationRules(mode="dip")),
    # 前瞻模擬只觀察 3 個月時用的版本（2026-10-17 新增，只在樣本內評估）
    "E2-3": ("0050 定期定額 3 期", AccumulationRules(mode="dca", installments=3)),
}
ACCUMULATION_GROUP = ["E1", "E2", "E3"]  # --strategies E
IN_SAMPLE_ONLY = {"D4", "D5", "D6", "D7", "D8", "D9", "D10", "P1", "P2", "R1", "M1", "M2", "M3", "S1", "E2-3"}    # 樣本外已用掉之後才新增的版本，樣本外結果只當參考


def with_risk(cfg: Config, stop: float, hold: int) -> Config:
    return replace(cfg, risk=replace(cfg.risk, stop_loss_pct=stop, max_holding_days=hold))


def etf_config(cfg: Config) -> Config:
    return replace(cfg, cost=replace(cfg.cost, sell_tax_rate=0.001))


def stop_label(stop: float | None) -> str:
    return "不停損" if stop is None else f"-{stop:.0%}"


def ratio(equity) -> float:
    return summarize(equity)["return_over_drawdown"]


def describe(key: str, name: str, m: dict) -> None:
    trades = f"、{m['trades']} 筆" if "trades" in m else ""
    print(f"{key} {name}：年化 {m['cagr']:.1%}、最大回撤 {m['max_drawdown']:.1%}、"
          f"報酬÷回撤 {m['return_over_drawdown']:.2f}{trades}", flush=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="執行回測並輸出 HTML 報告")
    parser.add_argument("--db", default="data/twswing.sqlite")
    parser.add_argument("--out-of-sample", action="store_true", help="樣本外驗收（2022 至今）")
    parser.add_argument("--confirm-frozen", action="store_true", help="確認參數已凍結，才允許跑樣本外")
    parser.add_argument("--strategies", default="A,B,C", help="A,B,C／D1,D2／E")
    parser.add_argument("--output")
    args = parser.parse_args(argv)

    keys = []
    for k in args.strategies.split(","):
        keys += ACCUMULATION_GROUP if k == "E" else [k]
    us_keys = [k for k in keys if k in US_AXES]
    if us_keys and "D3" not in keys:
        keys.insert(0, "D3")  # D4、D5 的比較對象是 D3
    exit_keys = [k for k in keys if k in EXIT_AXES]
    if exit_keys and "D6" not in keys:
        keys.insert(0, "D6")  # D8、D9 的比較對象是 D6
    unknown = [k for k in keys if k not in STRATEGIES and k not in LEVERAGED and k not in ACCUMULATION
               and k not in COMBOS and k not in PORTFOLIOS]
    if unknown:
        sys.exit(f"不認得的策略：{unknown}")

    cfg = Config()
    bt = cfg.backtest
    if args.out_of_sample and IN_SAMPLE_ONLY & set(keys):
        print(f"注意：{'、'.join(sorted(IN_SAMPLE_ONLY & set(keys)))} 是樣本外用過之後才新增的版本，"
              "2022 年以後的結果只能當參考，不是獨立驗證；要採用仍須經過前瞻模擬。", flush=True)
    if args.out_of_sample:
        if not args.confirm_frozen:
            sys.exit("樣本外只能在參數凍結後跑一次。確認後加上 --confirm-frozen。")
        label, start, end = "樣本外", bt.out_of_sample_start, date.today().isoformat()
    else:
        label, start, end = "樣本內", bt.in_sample_start, bt.in_sample_end

    store = Store(args.db)
    print(f"載入資料 {bt.in_sample_start} – {end} …", flush=True)
    index = load_bars(store, "TAIEX", bt.in_sample_start, end)
    dates = index.close.index
    end = dates[dates <= end][-1]
    start = dates[dates >= start][0]
    # 指標暖身：加權指數滿 60 日後才開始模擬，所有策略與基準從同一天起算
    warmup_done = dates[(index.close.notna().cumsum() >= cfg.risk.market_ma_days).to_numpy()][0]
    if warmup_done > start:
        print(f"指標暖身至 {warmup_done}，模擬從這天開始", flush=True)
        start = warmup_done
    window = dates[(dates >= start) & (dates <= end)]

    bench_ids = ["0050"] + (["00631L"] if any(k in LEVERAGED or k in PORTFOLIOS for k in keys) else [])
    benchmarks = []
    for sid in bench_ids:
        eq = benchmark_equity(load_bars(store, sid, bt.in_sample_start, end).close, window, cfg.account.initial_capital)
        m = summarize(eq)
        benchmarks.append((sid, f"{sid} 買進持有", eq, m))
        describe(sid, "買進持有", m)
    bench_metrics = {sid: m for sid, _, _, m in benchmarks}

    results, grids = {}, {}
    stock_keys = [k for k in keys if k in STRATEGIES]
    if stock_keys:
        panel = load_panel(store, bt.in_sample_start, end, cfg.universe.top_n_by_turnover, cfg.universe.always_include)
        in_window = panel.in_universe.loc[start:end]
        has_trust = panel.trust_net.reindex_like(panel.close).loc[start:end].notna() & in_window
        coverage = has_trust.to_numpy().sum() / max(1, in_window.to_numpy().sum())
        if "B" in stock_keys and coverage < 0.9:
            print(f"警告：標的池只有 {coverage:.0%} 的股票日有投信資料，策略 B 的結果會偏少", flush=True)
        for key in stock_keys:
            name, fn = STRATEGIES[key]
            signals = fn(panel)
            res = run_backtest(panel, signals, cfg, start, end, key)
            m = summarize(res.equity, res.trades)
            results[key] = (name, res, m, check_criteria(m, bench_metrics))
            describe(key, name, m)
            if not args.out_of_sample and key in VARIANT_AXES:
                col_title, values, fmt, make, current = VARIANT_AXES[key]
                variant_signals = {v: make(v)(panel) for v in values}
                grids[key] = {
                    "row_title": "停損", "col_title": col_title,
                    "rows": [stop_label(s) for s in STOCK_STOPS], "cols": [fmt.format(v) for v in values],
                    "cells": [[ratio(run_backtest(panel, variant_signals[v], with_risk(cfg, s, cfg.risk.max_holding_days),
                                                  start, end, key).equity) for v in values] for s in STOCK_STOPS],
                    "current": [STOCK_STOPS.index(cfg.risk.stop_loss_pct), values.index(current)],
                }
            elif not args.out_of_sample:
                grids[key] = {
                    "row_title": "停損", "col_title": "持有",
                    "rows": [stop_label(s) for s in STOCK_STOPS], "cols": [f"{h} 天" for h in STOCK_HOLDS],
                    "cells": [[ratio(run_backtest(panel, signals, with_risk(cfg, s, h), start, end, key).equity)
                               for h in STOCK_HOLDS] for s in STOCK_STOPS],
                    "current": [STOCK_STOPS.index(cfg.risk.stop_loss_pct), STOCK_HOLDS.index(cfg.risk.max_holding_days)],
                }

    port_keys = [k for k in keys if k in PORTFOLIOS]
    if port_keys:
        panel = load_panel(store, bt.in_sample_start, end, cfg.universe.top_n_by_turnover, cfg.universe.always_include)
        revenue = store.read("SELECT stock_id, date, revenue FROM month_revenue WHERE date <= ?", (end,))
        industries = dict(store.read("SELECT stock_id, industry FROM stocks WHERE industry IS NOT NULL").values)
        risk_off = market_risk_off(panel, cfg.risk.market_ma_days)
        if "R1" in port_keys:
            pool = panel.in_universe.loc[start:end]
            covered = pool.loc[:, pool.columns.isin(set(revenue["stock_id"]))].to_numpy().sum() / max(1, pool.to_numpy().sum())
            if covered < 0.9:
                print(f"警告：標的池只有 {covered:.0%} 的股票日有月營收資料，先執行 python -m twswing.data.download", flush=True)

        def run_portfolio(key: str, a: int, b: int):
            """a、b 是敏感度的兩個軸（見 PORTFOLIOS）。"""
            if key == "R1":
                targets, size, off = revenue_targets(panel, revenue, a, b, start, end), a, None
            elif key == "M3":
                targets, size, off = breakout_targets(panel, a, b, 60, start, end), a, None
            elif key == "S1":
                per = INDUSTRY_SIZES[a]
                targets, size, off = industry_targets(panel, industries, a, per, b, start, end), a * per, None
            else:
                targets, size, off = momentum_targets(panel, a, b, start, end), a, (risk_off if key == "M2" else None)
            return run_rebalance(panel, targets, size, cfg, start, end, key, risk_off=off)

        bench50, lev = bench_metrics["0050"], bench_metrics["00631L"]
        for key in port_keys:
            name, (row_title, rows, row_fmt), (col_title, cols, col_fmt), (a0, b0) = PORTFOLIOS[key]
            res = run_portfolio(key, a0, b0)
            m = summarize(res.equity, res.trades)
            results[key] = (name, res, m, None)
            describe(key, name, m)
            cells = {(a, b): summarize(run_portfolio(key, a, b).equity) for a in rows for b in cols}
            better = sum(c["cagr"] > bench50["cagr"] for c in cells.values())
            ok = (m["cagr"] > bench50["cagr"] and better >= PORTFOLIO_MIN_BETTER
                  and m["max_drawdown"] > lev["max_drawdown"] and m["trades"] >= PORTFOLIO_MIN_TRADES)
            for a in rows:
                row = "、".join(f"{col_fmt.format(b)} {cells[a, b]['cagr']:.1%}／{cells[a, b]['max_drawdown']:.1%}" for b in cols)
                print(f"  {row_title} {row_fmt.format(a)}（年化／回撤）：{row}", flush=True)
            print(f"{key} 進入前瞻模擬的條件{'（參考）' if args.out_of_sample else ''}：年化 {m['cagr']:.1%}（0050 {bench50['cagr']:.1%}）、"
                  f"{better}/{len(cells)} 格高於 0050（需 ≥ {PORTFOLIO_MIN_BETTER}）、最大回撤 {m['max_drawdown']:.1%}"
                  f"（00631L {lev['max_drawdown']:.1%}）、{m['trades']} 筆 → {'通過' if ok else '未通過'}", flush=True)

    ecfg = etf_config(cfg)
    lev_keys = [k for k in keys if k in LEVERAGED]
    combo_keys = [k for k in keys if k in COMBOS]
    if lev_keys or combo_keys:
        etf = load_bars(store, "00631L", bt.in_sample_start, end)
        overnight = {sid: overnight_return(load_us_close(store, sid), etf.close.index)
                     for sid in (US_INDICATORS if us_keys else ())}
        for key in lev_keys:
            name, rules = LEVERAGED[key]
            res = run_leveraged(etf, index.close, rules, ecfg, start, end, strategy=key,
                                us_overnight=overnight.get(US_SIGNAL) if key in US_AXES else None)
            m = summarize(res.equity, res.trades)
            # 用兩倍槓桿，承受的回撤不應超過單純抱 0050
            max_dd = abs(bench_metrics["0050"]["max_drawdown"])
            results[key] = (name, res, m, check_criteria(m, bench_metrics, LEVERAGED_MIN_TRADES[key], max_dd))
            describe(key, name, m)
            if key in RETURN_AXES:
                cagrs = [summarize(run_leveraged(etf, index.close, replace(rules, ma_days=v), ecfg, start, end).equity)["cagr"]
                         for v in RETURN_AXES[key]]
                bench50, lev = bench_metrics["0050"], bench_metrics["00631L"]
                better = sum(c > bench50["cagr"] for c in cagrs)
                ok = (m["cagr"] > bench50["cagr"] and better >= RETURN_MIN_BETTER_SHARE * len(cagrs)
                      and m["max_drawdown"] > lev["max_drawdown"] and m["trades"] >= LEVERAGED_MIN_TRADES[key])
                grid = "、".join(f"{v} 日 {c:.1%}" for v, c in zip(RETURN_AXES[key], cagrs))
                print(f"  均線敏感度（年化）：{grid}", flush=True)
                print(f"{key} 進入前瞻模擬的條件{'（參考）' if args.out_of_sample else ''}：年化 {m['cagr']:.1%}（0050 {bench50['cagr']:.1%}）、"
                      f"{better}/{len(cagrs)} 格高於 0050、最大回撤 {m['max_drawdown']:.1%}（00631L {lev['max_drawdown']:.1%}）、"
                      f"{m['trades']} 筆 → {'通過' if ok else '未通過'}", flush=True)
            elif not args.out_of_sample and key in US_AXES:
                field, values = US_AXES[key]
                grids[key] = {
                    "row_title": "指標", "col_title": "門檻",
                    "rows": [US_SYMBOLS[s] for s in US_INDICATORS], "cols": [f"-{v:.0%}" for v in values],
                    "cells": [[ratio(run_leveraged(etf, index.close, replace(rules, **{field: v}), ecfg, start, end,
                                                   us_overnight=overnight[s]).equity) for v in values]
                              for s in US_INDICATORS],
                    "current": [US_INDICATORS.index(US_SIGNAL), values.index(getattr(rules, field))],
                }
            elif not args.out_of_sample:
                if rules.mode in ("trend", "trend_pullback"):
                    col_title, cols, field, current_col = "均線", D1_MAS, "ma_days", rules.ma_days
                    col_labels = [f"{v} 日" for v in cols]
                else:
                    col_title, cols, field, current_col = "加碼間距", D2_STEPS, "add_step", rules.add_step
                    col_labels = [f"{v:.0%}" for v in cols]
                grids[key] = {
                    "row_title": "停損", "col_title": col_title,
                    "rows": [stop_label(s) for s in LEVERAGED_STOPS], "cols": col_labels,
                    "cells": [[ratio(run_leveraged(etf, index.close, replace(rules, stop_loss=s, **{field: v}),
                                                   ecfg, start, end).equity) for v in cols] for s in LEVERAGED_STOPS],
                    "current": [LEVERAGED_STOPS.index(rules.stop_loss), cols.index(current_col)],
                }

    for key in exit_keys:
        field, values, label = EXIT_AXES[key]
        base = results["D6"][2]
        cells = [summarize(run_leveraged(etf, index.close, replace(LEVERAGED[key][1], **{field: v}), ecfg, start, end).equity)
                 for v in values]
        better = [c["cagr"] >= base["cagr"] and c["return_over_drawdown"] > base["return_over_drawdown"] for c in cells]
        m = results[key][2]
        ok = all(better) and m["trades"] >= LEVERAGED_MIN_TRADES[key]
        grid = "、".join(f"{label.format(v)} {c['cagr']:.1%}／{c['max_drawdown']:.1%}／{c['return_over_drawdown']:.2f}"
                         for v, c in zip(values, cells))
        print(f"  敏感度（年化／回撤／比值）：{grid}", flush=True)
        print(f"{key} 進入前瞻模擬的條件{'（參考）' if args.out_of_sample else ''}：年化 {m['cagr']:.1%}（D6 {base['cagr']:.1%}）、"
              f"比值 {m['return_over_drawdown']:.2f}（D6 {base['return_over_drawdown']:.2f}）、"
              f"{sum(better)}/{len(values)} 格同時贏 D6、{m['trades']} 筆 → {'通過' if ok else '未通過'}", flush=True)

    for key in combo_keys:
        name, sleeve = COMBOS[key]
        bench50 = bench_metrics["0050"]

        def combo(weight: float):
            sub = replace(ecfg, account=replace(ecfg.account, initial_capital=cfg.account.initial_capital * (1 - weight)))
            res = run_leveraged(etf, index.close, LEVERAGED[sleeve][1], sub, start, end, strategy=key)
            stock = benchmark_equity(load_bars(store, "0050", bt.in_sample_start, end).close, res.equity.index,
                                     cfg.account.initial_capital * weight)
            res.equity = (res.equity + stock).rename(key)
            return res

        res = combo(COMBO_WEIGHT)
        m = summarize(res.equity, res.trades)
        results[key] = (name, res, m, None)
        describe(key, name, m)
        cells = [summarize(combo(w).equity) for w in COMBO_WEIGHTS]
        passed = [c["cagr"] > bench50["cagr"] and c["max_drawdown"] >= bench50["max_drawdown"] for c in cells]
        grid = "、".join(f"0050 {w:.0%}：{c['cagr']:.1%}／{c['max_drawdown']:.1%}" for w, c in zip(COMBO_WEIGHTS, cells))
        print(f"  敏感度（年化／回撤）：{grid}", flush=True)
        print(f"{key} 進入前瞻模擬的條件{'（參考）' if args.out_of_sample else ''}：0050 為 {bench50['cagr']:.1%}／"
              f"{bench50['max_drawdown']:.1%}，{sum(passed)}/{len(passed)} 個比例報酬較高且回撤不更深 → "
              f"{'通過' if all(passed) else '未通過'}", flush=True)

    if us_keys:
        d3 = results["D3"][2]["return_over_drawdown"]
        for key in us_keys:
            main_ratio = results[key][2]["return_over_drawdown"]
            cells = [c for row in grids[key]["cells"] for c in row]
            better = sum(c > d3 for c in cells)
            events = results[key][1].events["us"]
            ok = main_ratio > d3 and better >= US_MIN_BETTER_CELLS and events >= US_MIN_EVENTS
            print(f"{key} 進入前瞻模擬的條件：報酬÷回撤 {main_ratio:.2f}（D3 {d3:.2f}）、"
                  f"敏感度 {better}/{len(cells)} 格優於 D3（需 ≥ {US_MIN_BETTER_CELLS}）、"
                  f"美股規則改變結果 {events} 次（需 ≥ {US_MIN_EVENTS}）→ {'通過' if ok else '未通過'}", flush=True)

    acc_keys = [k for k in keys if k in ACCUMULATION]
    if acc_keys:
        etf = load_bars(store, "0050", bt.in_sample_start, end)
        for key in acc_keys:
            name, rules = ACCUMULATION[key]
            res = run_accumulation(etf, rules, ecfg, start, end, strategy=key)
            m = summarize(res.equity)
            results[key] = (name, res, m, None)
            describe(key, name, m)

    c = cfg.cost
    params = {"初始資金": f"每個策略 {cfg.account.initial_capital:,.0f}"}
    if stock_keys:
        params |= {
            "個股": f"最多 {cfg.account.max_positions} 檔、單筆風險 {cfg.account.risk_per_trade:.0%}、"
                    f"停損 -{cfg.risk.stop_loss_pct:.0%}、持有上限 {cfg.risk.max_holding_days} 天、成交值前 {cfg.universe.top_n_by_turnover} 名",
            "大盤濾網": f"加權指數 {cfg.risk.market_ma_days} 日均線",
        }
    if lev_keys:
        params["正二"] = "停損為平均成本 -30%；D2 分 3 份、再跌 10% 加碼；D3 站上 40 日均線持有 1 份、新一次超賣加碼至 3 份"
        if us_keys:
            params["美股規則"] = "隔夜費半漲跌：D4 跌 3% 以上當天暫停買進、D5 持有中跌 4% 以上當天開盤賣出"
    if acc_keys:
        params["0050 投入"] = "E2、E3 分 24 期（E2-3 分 3 期）；E3 跌 10% 動用一半加碼基金、跌 20% 全部動用"
    params["成本"] = (f"手續費 {c.commission_rate:.4%} × {c.commission_discount * 10:g} 折、"
                      f"證交稅 個股 {c.sell_tax_rate:.1%}／ETF 0.1%、滑價 {c.slippage:.1%}")

    best = max(bench_metrics.items(), key=lambda kv: kv[1]["return_over_drawdown"])
    if us_keys:
        best = ("D3", results["D3"][2])  # 美股規則要和沒有美股規則的 D3 比
    payload = build_payload(
        title="台股波段策略回測報告",
        period={"label": label, "start": start, "end": end},
        params=params,
        results=results,
        benchmarks=benchmarks,
        sensitivity=None if args.out_of_sample or not grids else {
            "benchmark": best[1]["return_over_drawdown"], "benchmark_label": f" {best[0]} ", "grids": grids,
        },
    )
    suffix = "out-of-sample" if args.out_of_sample else "in-sample"
    out = args.output or f"reports/backtest-{suffix}-{'-'.join(keys)}-{date.today()}.html"
    print(f"報告：{write_report(out, payload)}")


if __name__ == "__main__":
    main()
