"""回測：2015～2021 找參數，2022 到現在驗證。

所有選擇（ETF 規則、每種型態的參數、型態留不留）只看 2015～2021（樣本內），
2022 以後（樣本外）只拿來報告，不參與挑選。樣本內再切成 2015～2018、2019～2021 兩半，
型態要兩半都過關才留下（原本是要樣本內、樣本外都過關，等於偷看了樣本外）。
個股候選每天只看當天成交值前 250 名（跟網站一樣），不用「事後才知道曾進前 200 名」的名單。

    python -m twswing.research.backtest --db data/twswing.sqlite      # 完整：ETF + 6 種個股型態 + 10 組組合
    python -m twswing.research.backtest --market-only                  # 只用 data/market/*.csv（ETF 與基準）

結果寫到 results/backtest.json（網頁「細節」頁用），選出來的參數寫到 config/strategy.json（每天的訊號用）。
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from twswing.analysis.etf import ETF_GRID, EtfRule, EtfStrategy, target_assets
from twswing.analysis.panel import MARKET_ID, Panel, build_panel
from twswing.analysis.patterns import PATTERNS, UNIVERSE_DAYS, Features, PatternParams, grid
from twswing.analysis.regime import RegimeParams, combine_with_etf, compute_regime
from twswing.sim.engine import Book, Engine, State
from twswing.sim.metrics import summarize
from twswing.sim.portfolios import (
    CONFIG_PATH, INITIAL_CAPITAL, Context, StrategyConfig, engine_for, new_state, portfolio_defs, run_portfolio,
)
from twswing.sim.stock_strategy import StockStrategy
from twswing.universe import is_common_stock

IS_START, IS_END, OOS_START = "2015-01-01", "2021-12-31", "2022-01-01"
IS_HALVES = {"first": (IS_START, "2018-12-31"), "second": ("2019-01-01", IS_END)}  # 樣本內再切兩半
RESULTS_PATH = Path(__file__).resolve().parents[3] / "results" / "backtest.json"
MARKET_DIR = Path(__file__).resolve().parents[3] / "data" / "market"
MIN_TRADES = 30  # 2015～2021 少於這麼多筆交易的參數不採用（樣本太少）


# ---------- 讀資料 ----------

def load_market_csv() -> tuple[pd.DataFrame, pd.DataFrame]:
    prices = pd.read_csv(MARKET_DIR / "prices.csv", dtype={"stock_id": str})
    actions = pd.read_csv(MARKET_DIR / "corporate_actions.csv", dtype={"stock_id": str})
    return prices, actions


def load_sqlite(path: str) -> Panel:
    conn = sqlite3.connect(path)
    q = lambda sql: pd.read_sql_query(sql, conn)  # noqa: E731
    stocks = q("SELECT stock_id, name, market, industry, delisted_on FROM stocks")
    stocks["is_common"] = [
        is_common_stock(r.stock_id, r.industry, r.name) and r.market != "emerging"
        for r in stocks.itertuples(index=False)
    ]
    prices = q("SELECT stock_id, date, open, high, low, close, volume, turnover FROM prices")
    actions = q("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions")
    inst = q("SELECT stock_id, date, foreign_net, trust_net FROM institutional")
    revenue = q("SELECT stock_id, date, revenue_year, revenue_month, revenue FROM month_revenue")
    conn.close()
    # 完整資料庫沒有 00631L：用 data/market 的小份資料補上
    mp, ma = load_market_csv()
    have = set(prices["stock_id"].unique())
    prices = pd.concat([prices, mp[~mp["stock_id"].isin(have)]], ignore_index=True)
    actions = pd.concat([actions, ma[~ma["stock_id"].isin(set(actions["stock_id"]))]], ignore_index=True)
    return build_panel(prices, actions, inst, revenue, stocks)


def load_market_only() -> Panel:
    prices, actions = load_market_csv()
    return build_panel(prices, actions)


# ---------- 回測 ----------

def both_periods(fn) -> dict:
    return {"in_sample": fn(IS_START, IS_END), "out_of_sample": fn(OOS_START, None)}


def search_etf(panel: Panel, regime: pd.DataFrame) -> tuple[EtfRule, list[dict]]:
    book = Book(panel)

    def run(rule):
        def go(start, end):
            eng = Engine(book, EtfStrategy(target_assets(rule, panel.market, regime["score"])))
            curve, trades = eng.run(State(cash=INITIAL_CAPITAL), start, end)
            return summarize(curve, trades)
        return both_periods(go)

    rows = [{"rule": r.to_dict(), "label": r.describe(), **run(r)} for r in ETF_GRID()]
    rows.sort(key=lambda x: -x["in_sample"]["cagr"])
    best = EtfRule(**rows[0]["rule"])
    reference = [{"rule": r.to_dict(), "label": r.describe(), **run(r)}
                 for r in (EtfRule("hold"), EtfRule("hold", on="0050"))]
    return best, rows[:15] + reference


def cut_stats(curve, trades, start: str, end: str | None) -> dict:
    """把一段淨值曲線切出 [start, end] 算成績（交易只算這段裡賣出的）。"""
    c = curve if isinstance(curve, pd.Series) else pd.Series(dict(curve), dtype=float)
    c = c.loc[start:end] if end else c.loc[start:]
    t = [x for x in trades if x.date >= start and (end is None or x.date <= end)]
    return summarize(c, t)


def halves(curve, trades) -> dict:
    return {k: cut_stats(curve, trades, a, b) for k, (a, b) in IS_HALVES.items()}


def search_pattern(pattern: str, ctx: Context) -> tuple[PatternParams, list[dict]]:
    """每組參數只跑樣本內（2015～2021）；挑樣本內年化最高、交易筆數夠的。
    樣本外只對挑出來的那組跑一次，報告用。"""
    rows = []
    for p in grid(pattern):
        strat = StockStrategy(ctx.book, ctx.features, [p], ctx.regime["stock_exposure"], ctx.cfg.max_positions)
        curve, trades = engine_for(ctx, strat).run(State(cash=INITIAL_CAPITAL), IS_START, IS_END)
        rows.append({"params": p.to_dict(), "in_sample": summarize(curve, trades),
                     "in_sample_halves": halves(curve, trades)})
    ok = [r for r in rows if (r["in_sample"].get("trades") or 0) >= MIN_TRADES] or rows
    ok.sort(key=lambda r: -r["in_sample"]["cagr"])
    best = PatternParams.from_dict(ok[0]["params"])
    strat = StockStrategy(ctx.book, ctx.features, [best], ctx.regime["stock_exposure"], ctx.cfg.max_positions)
    curve, trades = engine_for(ctx, strat).run(State(cash=INITIAL_CAPITAL), OOS_START, None)
    ok[0]["out_of_sample"] = summarize(curve, trades)  # 只報告，不參與挑選
    return best, sorted(rows, key=lambda r: -r["in_sample"]["cagr"])


def bench_0050(panel: Panel) -> dict:
    """0050 一直抱的成績，個股型態要贏它才留下。"""
    book = Book(panel)

    def go(start, end):
        eng = Engine(book, EtfStrategy(target_assets(EtfRule("hold", on="0050"), panel.market, None)))
        return eng.run(State(cash=INITIAL_CAPITAL), start, end)
    out = {}
    for key, (a, b) in (("in_sample", (IS_START, IS_END)), ("out_of_sample", (OOS_START, None))):
        curve, trades = go(a, b)
        out[key] = summarize(curve, trades)
        if key == "in_sample":
            out["in_sample_halves"] = halves(curve, trades)
    return out


def _passes(a: dict, bench: dict | None, min_trades: int = 0) -> bool:
    ok = a["cagr"] > 0 and (a.get("profit_factor") or 0) > 1.05 and (a.get("trades") or 0) >= min_trades
    if ok and bench:
        ok = a["cagr"] > bench["cagr"]
    return ok


def is_good(result: dict, bench: dict | None = None) -> bool:
    """留下來的條件（只看樣本內 2015～2021）：樣本內賺錢、獲利因子 > 1.05、交易筆數夠、年化贏 0050 一直抱；
    樣本內前後兩半（2015～2018、2019～2021）也各自賺錢、獲利因子 > 1.05、贏 0050。
    樣本外（2022～）完全不看。"""
    a = result["in_sample"]
    if not _passes(a, bench and bench["in_sample"], MIN_TRADES):
        return False
    for k, h in (result.get("in_sample_halves") or {}).items():
        bh = (bench or {}).get("in_sample_halves", {}).get(k)
        if not _passes(h, bh):
            return False
    return True


def oos_would_pass(result: dict, bench: dict | None = None) -> bool | None:
    """參考用：挑出來的參數在樣本外是否也過關（不影響留不留）。"""
    b = result.get("out_of_sample")
    if not b:
        return None
    return _passes(b, bench and bench.get("out_of_sample"))


def monthly(curve: pd.Series) -> list[list]:
    if curve.empty:
        return []
    s = curve.copy()
    s.index = pd.to_datetime(s.index)
    m = s.groupby(s.index.to_period("M")).last()
    return [[str(k), round(float(v))] for k, v in m.items()]


def period_stats(curve: pd.Series, trades) -> dict:
    return {"in_sample": cut_stats(curve, trades, IS_START, IS_END),
            "out_of_sample": cut_stats(curve, trades, OOS_START, None), "all": summarize(curve, trades)}


def run(panel: Panel, cfg: StrategyConfig, search: bool = True, log=print) -> tuple[StrategyConfig, dict]:
    t0 = time.monotonic()
    regime = compute_regime(panel, cfg.regime)
    has_stocks = len(panel.stocks()) > 0
    result: dict = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "data_through": str(panel.dates[-1]), "periods": {"in_sample": [IS_START, IS_END],
                                                                    "out_of_sample": [OOS_START, str(panel.dates[-1])]},
                    "has_stocks": has_stocks}

    if search:
        best, etf_rows = search_etf(panel, regime)
        cfg.etf_rule = best
        result["etf_search"] = etf_rows
        log(f"ETF：{best.describe()}（{time.monotonic() - t0:.0f} 秒）")

    ctx = Context(panel, cfg)
    if has_stocks and search:
        patterns_out = {}
        kept = []
        bench = bench_0050(panel)
        result["bench_0050"] = bench
        for key in PATTERNS:
            best_p, rows = search_pattern(key, ctx)
            cfg.patterns[key] = best_p
            best_row = next(r for r in rows if r["params"] == best_p.to_dict())
            good = is_good(best_row, bench)
            if good:
                kept.append(key)
            patterns_out[key] = {"name": PATTERNS[key][1], "best": best_row, "kept": good, "kept_by": "in_sample",
                                 "oos_would_pass": oos_would_pass(best_row, bench), "grid": rows[:10]}
            log(f"{key}：IS {best_row['in_sample']['cagr']:.1%} OOS {best_row['out_of_sample']['cagr']:.1%} "
                f"{'留下' if good else '不用'}（{time.monotonic() - t0:.0f} 秒）")
        cfg.kept = kept
        result["patterns"] = patterns_out
        ctx = Context(panel, cfg)

    portfolios = []
    for d in portfolio_defs():
        if d.needs_stocks and not has_stocks:
            continue
        states = new_state(d.id, ctx)
        skipped: dict = {}
        curve, trades = run_portfolio(d.id, ctx, states, IS_START, None, stats=skipped)
        portfolios.append({"id": d.id, "name": d.name, "description": d.description,
                           **period_stats(curve, trades), "monthly": monthly(curve), "fills_skipped": skipped})
        log(f"組合 {d.name}：全期年化 {portfolios[-1]['all']['cagr']:.1%}")
    result["portfolios"] = portfolios
    if has_stocks:
        result["core_satellite_variants"] = core_satellite_variants(panel, cfg, ctx, log)
    if has_stocks and cfg.kept:
        result["light_compare"] = light_compare(panel, cfg, ctx, log)
    result["selection"] = {
        "based_on": "in_sample",
        "in_sample": [IS_START, IS_END],
        "in_sample_halves": {k: list(v) for k, v in IS_HALVES.items()},
        "out_of_sample_used_for": "reporting_only",
        "choices": {
            "etf_rule": "樣本內年化最高",
            "pattern_params": f"樣本內年化最高（樣本內交易 ≥ {MIN_TRADES} 筆）",
            "pattern_kept": "樣本內與前後兩半都賺錢、獲利因子 > 1.05、贏 0050 一直抱",
            "light_compare_pick": "樣本內年化較高的一種",
            "fixed_by_hand": ["regime", "max_positions", "core_weight", "stocks_follow_light", "universe_top_n",
                              "stop_mode", "rebalance"],
        },
    }
    result["universe"] = {"top_n": cfg.universe_top_n, "days": UNIVERSE_DAYS, "point_in_time": bool(cfg.universe_top_n),
                          "note": "每天收盤用近 40 個日曆天平均成交值排名，只買前 N 名（同網站 liquid_ids）。"
                                  "完整資料庫的營收、法人、除權息只下載了「2015～2026 曾進前 200 名」的股票，"
                                  "排名 201～250 而從沒進過前 200 名的股票沒有這些資料。"}
    lights = ctx.regime["light"].loc[IS_START:]
    result["light_share"] = {k: round(float(v), 3) for k, v in lights.value_counts(normalize=True).items()}
    result["config"] = cfg.to_dict()
    cfg.meta = {"backtest_at": result["generated_at"], "data_through": result["data_through"],
                "stocks_tested": has_stocks}
    return cfg, result


VARIANTS = [
    # (id, 名稱, stop_mode, rebalance, 個股候選限成交值前 N 名)
    ("intraday_stop", "盤中觸價停損、不再平衡", "intraday", "none", None),
    ("close_stop", "收盤跌破停損、隔天開盤賣、不再平衡", "close", "none", None),
    ("intraday_stop_annual", "盤中觸價停損、每年 1 月調回七三", "intraday", "annual", None),
    ("close_stop_annual", "收盤跌破停損、每年 1 月調回七三", "close", "annual", None),
    ("hindsight_universe", "對照：不限當天成交值前 N 名（舊做法，有後見之明）", None, None, 0),
]


def core_satellite_variants(panel: Panel, cfg: StrategyConfig, ctx: Context, log=print) -> list[dict]:
    """核心加衛星換停損做法、要不要每年再平衡各跑一次（同一組參數、同一組留下的型態）。

    跟 portfolios 裡的 core_satellite 設定一樣的那一種會標 same_as_portfolio（重跑一次，結果相同）。
    最後一種對照組不限當天成交值前 N 名，看候選股名單的後見之明影響多大。"""
    out = []
    for vid, name, stop_mode, rebalance, top_n in VARIANTS:
        c = ctx
        if top_n is not None:
            if top_n == cfg.universe_top_n:
                continue
            c = Context(panel, dataclasses.replace(cfg, universe_top_n=top_n))
        sm, rb = stop_mode or cfg.stop_mode, rebalance or cfg.rebalance
        skipped: dict = {}
        curve, trades = run_portfolio("core_satellite", c, new_state("core_satellite", c), IS_START, None,
                                      stop_mode=sm, rebalance=rb, stats=skipped)
        row = {"id": vid, "name": name, "stop_mode": sm, "rebalance": rb, "universe_top_n": c.cfg.universe_top_n,
               "same_as_portfolio": (sm, rb, c.cfg.universe_top_n) == (cfg.stop_mode, cfg.rebalance, cfg.universe_top_n),
               **period_stats(curve, trades), "monthly": monthly(curve), "fills_skipped": skipped}
        out.append(row)
        log(f"核心加衛星（{name}）：樣本內 {row['in_sample']['cagr']:.1%} 樣本外 {row['out_of_sample']['cagr']:.1%} "
            f"最大跌幅 {row['all']['max_drawdown']:.0%}")
    return out


def light_compare(panel: Panel, cfg: StrategyConfig, ctx: Context, log=print) -> dict:
    """同一組參數，個股看燈號和不看燈號各跑一次，給「今天」頁要不要看燈號當依據。
    in_sample_pick 只看樣本內（2015～2021）年化；樣本外只報告。"""
    other = Context(panel, dataclasses.replace(cfg, stocks_follow_light=not cfg.stocks_follow_light))
    out = {}
    for pid in ["core_satellite", *cfg.kept]:
        row = {}
        for c in (ctx, other):
            curve, trades = run_portfolio(pid, c, new_state(pid, c), IS_START, None)
            key = "follow_light" if c.cfg.stocks_follow_light else "ignore_light"
            row[key] = period_stats(curve, trades)
        row["in_sample_pick"] = max(("follow_light", "ignore_light"), key=lambda k: row[k]["in_sample"]["cagr"])
        out[pid] = row
        f, g = row["follow_light"]["all"], row["ignore_light"]["all"]
        log(f"{pid}：看燈號 年化 {f['cagr']:.1%} 最大跌幅 {f['max_drawdown']:.0%}；"
            f"不看燈號 年化 {g['cagr']:.1%} 最大跌幅 {g['max_drawdown']:.0%}")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="回測並選出參數")
    ap.add_argument("--db", help="完整資料庫 data/twswing.sqlite")
    ap.add_argument("--market-only", action="store_true", help="只用 data/market 的 CSV（ETF 與基準）")
    ap.add_argument("--no-search", action="store_true", help="不找參數，用 config/strategy.json 現有的")
    ap.add_argument("--out", default=str(RESULTS_PATH))
    ap.add_argument("--config", default=str(CONFIG_PATH))
    args = ap.parse_args(argv)

    t0 = time.monotonic()
    panel = load_market_only() if args.market_only or not args.db else load_sqlite(args.db)
    print(f"讀入 {len(panel.dates)} 天、{len(panel.stocks())} 檔個股（{time.monotonic() - t0:.0f} 秒）", flush=True)
    cfg = StrategyConfig.load(args.config)
    cfg, result = run(panel, cfg, search=not args.no_search, log=lambda m: print(m, flush=True))
    if not result["has_stocks"]:
        # 只有市場資料時，保留設定檔裡原本的個股參數與型態結果
        old = Path(args.out)
        if old.exists():
            prev = json.loads(old.read_text(encoding="utf-8"))
            if prev.get("has_stocks"):
                result["patterns"] = prev.get("patterns")
                for k in ("core_satellite_variants", "light_compare", "bench_0050"):
                    if k in prev:
                        result[k] = prev[k]
                result["portfolios"] += [p for p in prev["portfolios"] if p["id"] not in {x["id"] for x in result["portfolios"]}]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cfg.save(args.config)
    print(f"寫入 {args.out} 與 {args.config}（共 {time.monotonic() - t0:.0f} 秒）")


if __name__ == "__main__":
    main()
