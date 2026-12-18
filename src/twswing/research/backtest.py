"""回測：2015～2021 找參數，2022 到現在驗證。

參數（每種型態的參數）只看 2015～2021（樣本內）挑。樣本內再切成 2015～2018、2019～2021 兩半，
型態要整段和兩半都過關才算樣本內及格。
個股候選每天只看當天成交值前 250 名（跟網站一樣），不用「事後才知道曾進前 200 名」的名單。

每種型態的狀態（patterns[名稱].status）：
- live（實際下單）：樣本內及格，而且
  ・樣本外否決沒擋下：兩種樣本外算法（2022 起用新資金重跑；2015 一路跑、切 2022 以後）都要
    獲利因子 ≥ 1.1、年化 ≥ 0050 同期年化的一半
  ・成本壓力：個股滑價每邊 0.3% 時，樣本內獲利因子仍 ≥ 1.05
  ・這一輪沒有改過定義（CHANGED_THIS_ROUND）
- watch（觀察）：樣本內及格但上面有一項沒過；這一輪改過定義的型態一律觀察
- out（不用）：樣本內不及格
樣本外只能把型態刪掉，不能拿來加回或調參數。config 的 kept 只放 live；沒有 live 時個股那份放現金。
ETF 規則這一輪凍結：重跑時照樣報告 ETF 規則的搜尋結果，但沿用設定檔的規則（--search-etf 才會換）。
個股型態也凍結：設定檔已經有實際下單的型態時，重跑只報告（searched_status），實際下單的型態和參數沿用設定檔
（--reselect-patterns 才會換）。樣本外對小改動很敏感，換型態要靠上線後的模擬紀錄，不靠重跑回測。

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
from twswing.analysis.patterns import PATTERNS, PULLBACK_MAX_EXTENSION, UNIVERSE_DAYS, Features, PatternParams, grid
from twswing.analysis.regime import RegimeParams, combine_with_etf, compute_regime
from twswing.sim.engine import MAX_GAP_UP, Book, Costs, Engine, State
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

# 實際下單／觀察分流（事先寫死，不調）
OOS_MIN_PF = 1.1  # 樣本外獲利因子至少
OOS_MIN_BENCH_RATIO = 0.5  # 樣本外年化至少是 0050 同期年化的幾成
STRESS_SLIPPAGE = 0.003  # 成本壓力：個股滑價每邊 0.3%
STRESS_MIN_PF = 1.05  # 成本壓力下樣本內獲利因子至少
CHANGED_THIS_ROUND = {  # 這一輪改過定義的型態：樣本外已經看過，改完一律觀察
    "pullback": f"這一輪改了拉回的判斷（逐日看有沒有碰到當天均線、收盤離 20 日線最多 {PULLBACK_MAX_EXTENSION:.0%}），"
                "改過之後的樣本外已經不乾淨，先觀察",
}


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
    curve, trades = go(IS_START, None)
    out["out_of_sample_continuous"] = cut_stats(curve, trades, OOS_START, None)  # 2015 一路跑、切 2022 以後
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


def _pf(a: dict) -> float:
    """獲利因子；有交易但沒有虧損的當成無限大，沒有交易當成 0。"""
    pf = a.get("profit_factor")
    if pf is None:
        return float("inf") if (a.get("trades") or 0) > 0 else 0.0
    return float(pf)


def in_sample_reasons(result: dict, bench: dict | None = None) -> list[str]:
    """樣本內沒過的原因（中文一句一條）；空的就是及格。條件和 is_good 一樣。"""
    out = []
    labels = {"in_sample": "樣本內（2015～2021）", "first": "樣本內前半（2015～2018）", "second": "樣本內後半（2019～2021）"}
    parts = [("in_sample", result["in_sample"], (bench or {}).get("in_sample"), MIN_TRADES)]
    parts += [(k, h, (bench or {}).get("in_sample_halves", {}).get(k), 0)
              for k, h in (result.get("in_sample_halves") or {}).items()]
    for key, a, b, n in parts:
        name = labels.get(key, key)
        if a["cagr"] <= 0:
            out.append(f"{name}虧錢（年化 {a['cagr']:.1%}）")
        if (a.get("profit_factor") or 0) <= 1.05:
            out.append(f"{name}獲利因子 {a.get('profit_factor') or 0:.2f}，沒有高於 1.05")
        if (a.get("trades") or 0) < n:
            out.append(f"{name}只有 {a.get('trades') or 0} 筆交易，少於 {n} 筆")
        if b and a["cagr"] <= b["cagr"]:
            out.append(f"{name}年化 {a['cagr']:.1%}，沒贏 0050 一直抱的 {b['cagr']:.1%}")
    return out


def oos_reasons(name: str, a: dict | None, bench: dict | None) -> list[str]:
    """樣本外否決：獲利因子 ≥ 1.1 且年化 ≥ 0050 同期年化的一半。"""
    if not a:
        return [f"{name}沒有數字"]
    out = []
    if _pf(a) < OOS_MIN_PF:
        out.append(f"{name}獲利因子 {a.get('profit_factor') or 0:.2f}，低於 {OOS_MIN_PF}")
    if bench is not None and a["cagr"] < bench["cagr"] * OOS_MIN_BENCH_RATIO:
        out.append(f"{name}年化 {a['cagr']:.1%}，不到 0050 同期 {bench['cagr']:.1%} 的一半")
    return out


STATUS_NAMES = {"live": "實際下單", "watch": "觀察", "out": "不用"}


def pattern_status(key: str, best_row: dict, continuous_oos: dict | None, stress_is: dict | None,
                   bench: dict | None) -> tuple[str, list[str]]:
    """回傳 (live/watch/out, 原因)。只會因為樣本外或成本壓力把型態往下降，不會往上加。"""
    bench = bench or {}
    reasons = in_sample_reasons(best_row, bench)
    in_ok = not reasons
    veto = oos_reasons("樣本外（2022 起新資金重跑）", best_row.get("out_of_sample"), bench.get("out_of_sample"))
    veto += oos_reasons("樣本外（2015 一路跑、切 2022 以後）", continuous_oos, bench.get("out_of_sample_continuous"))
    if stress_is is None:
        veto.append("沒有成本壓力的數字")
    elif _pf(stress_is) < STRESS_MIN_PF:
        veto.append(f"滑價每邊 {STRESS_SLIPPAGE:.1%} 時樣本內獲利因子 {stress_is.get('profit_factor') or 0:.2f}，"
                    f"低於 {STRESS_MIN_PF}")
    if not in_ok:  # 樣本內就沒過：不用（改過定義也一樣）
        return "out", reasons
    if key in CHANGED_THIS_ROUND:
        return "watch", [CHANGED_THIS_ROUND[key], *veto]
    if veto:
        return "watch", veto
    return "live", ["樣本內、兩種樣本外和成本壓力都過關"]


def known_biases(etf_rule_trades: int | None = None) -> list[str]:
    """回測已知會偏樂觀的地方（網站一行列出）。"""
    n = len(ETF_GRID())
    etf = f"ETF 規則是從 {n} 條規則裡挑樣本內年化最高的"
    if etf_rule_trades is not None:
        etf += f"（樣本內只有 {etf_rule_trades} 筆交易）"
    return [
        "營收、法人、除權息的歷史資料只下載了 2015～2026 曾進成交值前 200 名的股票，後來掉出去或下市的資料比較少，"
        "個股回測偏樂觀（存活者偏差）",
        etf + "，樣本內數字偏樂觀；這一輪凍結不重挑",
        "樣本外（2022 以後）的數字已經看過、拿來刪型態，不再是乾淨的樣本外，看起來會比實際好",
        "沒有算零股、限價買不到、處置股和注意股",
        "個股只有 5 個格子，跳過或多買一筆就會換掉後面整串交易，樣本外對小改動很敏感（這一輪加了開盤跳空 4% 不買，"
        "月營收樣本外年化從 23% 變 8%、新高突破從 2% 變 20%）；個股部分的證據弱，先當模擬實驗看",
    ]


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


def stress_in_sample(ctx: Context, p: PatternParams) -> dict:
    """成本壓力：個股滑價每邊 STRESS_SLIPPAGE，其他成本照舊，樣本內重跑一次。"""
    strat = ctx.stock_strategy([p])
    eng = engine_for(ctx, strat, costs=dataclasses.replace(Costs(), slippage=STRESS_SLIPPAGE))
    curve, trades = eng.run(State(cash=INITIAL_CAPITAL), IS_START, IS_END)
    return summarize(curve, trades)


def run(panel: Panel, cfg: StrategyConfig, search: bool = True, log=print,
        search_etf_rule: bool = False, reselect_patterns: bool = False) -> tuple[StrategyConfig, dict]:
    """search_etf_rule=False（預設）：ETF 規則凍結，照樣報告搜尋結果，但沿用 cfg.etf_rule。"""
    t0 = time.monotonic()
    regime = compute_regime(panel, cfg.regime)
    has_stocks = len(panel.stocks()) > 0
    result: dict = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "data_through": str(panel.dates[-1]), "periods": {"in_sample": [IS_START, IS_END],
                                                                    "out_of_sample": [OOS_START, str(panel.dates[-1])]},
                    "has_stocks": has_stocks}

    if search:
        best, etf_rows = search_etf(panel, regime)
        current = cfg.etf_rule.to_dict()
        if search_etf_rule:
            cfg.etf_rule = best
        for r in etf_rows:
            r["current"] = r["rule"] == cfg.etf_rule.to_dict()
        result["etf_search"] = etf_rows
        result["etf_frozen"] = not search_etf_rule
        log(f"ETF：{cfg.etf_rule.describe()}（{'沿用設定檔' if not search_etf_rule else '樣本內最高'}；"
            f"樣本內最高是 {best.describe()}{'，同一條' if best.to_dict() == current else ''}）"
            f"（{time.monotonic() - t0:.0f} 秒）")

    ctx = Context(panel, cfg)
    single: dict[str, tuple] = {}  # 單一型態組合（2015 一路跑），算狀態時跑過的，組合那邊直接用
    if has_stocks and search:
        patterns_out = {}
        kept = []
        frozen_kept, frozen_params = list(cfg.kept), dict(cfg.patterns)
        bench = bench_0050(panel)
        result["bench_0050"] = bench
        for key in PATTERNS:
            best_p, rows = search_pattern(key, ctx)
            cfg.patterns[key] = best_p
            best_row = next(r for r in rows if r["params"] == best_p.to_dict())
            skipped: dict = {}
            curve, trades = run_portfolio(key, ctx, new_state(key, ctx), IS_START, None, stats=skipped)
            single[key] = (curve, trades, skipped)
            continuous = cut_stats(curve, trades, OOS_START, None)
            stress = stress_in_sample(ctx, best_p)
            status, reasons = pattern_status(key, best_row, continuous, stress, bench)
            if status == "live":
                kept.append(key)
            patterns_out[key] = {"name": PATTERNS[key][1], "best": best_row, "status": status,
                                 "status_reasons": reasons, "kept": status == "live",
                                 "in_sample_pass": is_good(best_row, bench), "kept_by": "in_sample+oos_veto+cost_stress",
                                 "out_of_sample_continuous": continuous,
                                 "cost_stress": {"slippage": STRESS_SLIPPAGE, "in_sample": stress},
                                 "oos_would_pass": oos_would_pass(best_row, bench), "grid": rows[:10]}
            log(f"{key}：IS {best_row['in_sample']['cagr']:.1%} OOS {best_row['out_of_sample']['cagr']:.1%}／"
                f"{continuous['cagr']:.1%} 滑價 {STRESS_SLIPPAGE:.1%} PF {stress.get('profit_factor')} → {status}"
                f"（{'；'.join(reasons)}）（{time.monotonic() - t0:.0f} 秒）")
        if reselect_patterns or not frozen_kept:
            cfg.kept = kept
        else:
            # 型態清單和參數凍結：照樣重跑、報告重跑後的判斷，但實際下單沿用設定檔（--reselect-patterns 才會換）
            cfg.patterns, cfg.kept = frozen_params, frozen_kept
            for key, po in patterns_out.items():
                po["searched_status"] = po["status"]
                if key in frozen_kept:
                    note = ["型態清單凍結：沿用設定檔的參數，繼續實際下單"]
                    if po["status"] != "live":
                        note.append(f"重跑後的判斷是「{STATUS_NAMES[po['status']]}」，只報告、不換")
                    po["status"], po["status_reasons"] = "live", note + po["status_reasons"]
                elif po["status"] == "live":
                    po["status"] = "watch"
                    po["status_reasons"] = ["重跑後過關，但型態清單凍結，這一輪不加進實際下單"] + po["status_reasons"]
                po["kept"] = key in frozen_kept
                if key in frozen_params and frozen_params[key].to_dict() != po["best"]["params"]:
                    po["frozen_params"] = frozen_params[key].to_dict()  # 實際下單用的（和重跑挑出來的不同）
        result["patterns_frozen"] = not reselect_patterns and bool(frozen_kept)
        result["patterns"] = patterns_out
        ctx = Context(panel, cfg)
    if has_stocks:
        etf_is = next((r["in_sample"].get("trades") for r in result.get("etf_search", []) if r.get("current")), None)
        result["known_biases"] = known_biases(etf_is)

    portfolios = []
    for d in portfolio_defs():
        if d.needs_stocks and not has_stocks:
            continue
        if d.id in single:
            curve, trades, skipped = single[d.id]
        else:
            states = new_state(d.id, ctx)
            skipped = {}
            curve, trades = run_portfolio(d.id, ctx, states, IS_START, None, stats=skipped)
        portfolios.append({"id": d.id, "name": d.name, "description": d.description,
                           **period_stats(curve, trades), "monthly": monthly(curve), "fills_skipped": skipped})
        log(f"組合 {d.name}：全期年化 {portfolios[-1]['all']['cagr']:.1%}")
    result["portfolios"] = portfolios
    if has_stocks:
        result["core_satellite_variants"] = core_satellite_variants(panel, cfg, ctx, log)
        result["stop_capped_variants"] = stop_capped_variants(panel, cfg, log)
    if has_stocks and cfg.kept:
        result["light_compare"] = light_compare(panel, cfg, ctx, log)
    result["selection"] = {
        "based_on": "in_sample",
        "in_sample": [IS_START, IS_END],
        "in_sample_halves": {k: list(v) for k, v in IS_HALVES.items()},
        "out_of_sample_used_for": "veto_only",
        "choices": {
            "etf_rule": "凍結：沿用設定檔（這一輪不重挑）" if not search_etf_rule else "樣本內年化最高",
            "pattern_params": f"樣本內年化最高（樣本內交易 ≥ {MIN_TRADES} 筆）",
            "pattern_in_sample": "樣本內與前後兩半都賺錢、獲利因子 > 1.05、贏 0050 一直抱",
            "pattern_kept": "實際下單（live）：樣本內及格，兩種樣本外都獲利因子 ≥ "
                            f"{OOS_MIN_PF}、年化 ≥ 0050 同期的 {OOS_MIN_BENCH_RATIO:.0%}，"
                            f"滑價每邊 {STRESS_SLIPPAGE:.1%} 時樣本內獲利因子 ≥ {STRESS_MIN_PF}，而且這一輪沒有改過定義",
            "pattern_watch": "觀察（watch）：樣本內及格但上面有一項沒過；這一輪改過定義的型態（"
                             + "、".join(PATTERNS[k][1] for k in CHANGED_THIS_ROUND) + "）一律觀察",
            "out_of_sample_used_for": "只能把型態刪掉（否決），不能加回或調參數",
            "light_compare_pick": "樣本內年化較高的一種",
            "fixed_by_hand": ["regime", "max_positions", "core_weight", "stocks_follow_light", "universe_top_n",
                              "stop_mode", "rebalance", "max_gap_up", "skip_if_stop_capped"],
            "max_gap_up": MAX_GAP_UP,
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


def stop_capped_variants(panel: Panel, cfg: StrategyConfig, log=print) -> list[dict]:
    """「型態算出的停損比上限還遠就不買」打開和關掉各跑一次：核心加衛星（只用 live 的型態）和營收型態。
    設定預設關；這裡只報告數字，給要不要打開當依據。"""
    out = []
    for on in (False, True):
        c = Context(panel, dataclasses.replace(cfg, skip_if_stop_capped=on))
        for pid in ("core_satellite", "revenue"):
            if pid not in cfg.patterns and pid != "core_satellite":
                continue
            skipped: dict = {}
            curve, trades = run_portfolio(pid, c, new_state(pid, c), IS_START, None, stats=skipped)
            row = {"id": pid, "name": next(d.name for d in portfolio_defs() if d.id == pid),
                   "skip_if_stop_capped": on, "same_as_portfolio": on == cfg.skip_if_stop_capped,
                   **period_stats(curve, trades), "fills_skipped": skipped}
            out.append(row)
            log(f"{row['name']}（停損太遠{'不買' if on else '照買'}）：樣本內 {row['in_sample']['cagr']:.1%} "
                f"樣本外 {row['out_of_sample']['cagr']:.1%} 最大跌幅 {row['all']['max_drawdown']:.0%}")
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
    ap.add_argument("--search-etf", action="store_true", help="重新挑 ETF 規則（預設凍結，沿用設定檔）")
    ap.add_argument("--reselect-patterns", action="store_true",
                    help="重新挑實際下單的型態和參數（預設凍結，沿用設定檔；設定檔沒有型態時照規則挑）")
    ap.add_argument("--out", default=str(RESULTS_PATH))
    ap.add_argument("--config", default=str(CONFIG_PATH))
    args = ap.parse_args(argv)

    t0 = time.monotonic()
    panel = load_market_only() if args.market_only or not args.db else load_sqlite(args.db)
    print(f"讀入 {len(panel.dates)} 天、{len(panel.stocks())} 檔個股（{time.monotonic() - t0:.0f} 秒）", flush=True)
    cfg = StrategyConfig.load(args.config)
    cfg, result = run(panel, cfg, search=not args.no_search, log=lambda m: print(m, flush=True),
                      search_etf_rule=args.search_etf, reselect_patterns=args.reselect_patterns)
    if not result["has_stocks"]:
        # 只有市場資料時，保留設定檔裡原本的個股參數與型態結果
        old = Path(args.out)
        if old.exists():
            prev = json.loads(old.read_text(encoding="utf-8"))
            if prev.get("has_stocks"):
                result["patterns"] = prev.get("patterns")
                for k in ("core_satellite_variants", "light_compare", "bench_0050", "known_biases",
                          "stop_capped_variants"):
                    if k in prev:
                        result[k] = prev[k]
                result["portfolios"] += [p for p in prev["portfolios"] if p["id"] not in {x["id"] for x in result["portfolios"]}]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cfg.save(args.config)
    print(f"寫入 {args.out} 與 {args.config}（共 {time.monotonic() - t0:.0f} 秒）")


if __name__ == "__main__":
    main()
