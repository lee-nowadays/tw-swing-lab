"""回測：2015～2021 找參數，2022 到現在驗證。

參數（每種型態的參數）只看 2015～2021（樣本內）挑。樣本內再切成 2015～2018、2019～2021 兩半，
型態要整段和兩半都過關才算樣本內及格。
個股候選每天只看當天成交值前 250 名（跟網站一樣），不用「事後才知道曾進前 200 名」的名單。

狀態只有四種（twswing.status）：實際下單／模擬實驗／基準／移除，沒有「觀察」。
回測只決定個股型態能不能進模擬實驗（patterns[名稱].status）：
- paper（模擬實驗）：樣本內及格，而且
  ・樣本外否決沒擋下：兩種樣本外算法（2022 起用新資金重跑；2015 一路跑、切 2022 以後）都要
    獲利因子 ≥ 1.1、年化 ≥ 0050 同期年化的一半
  ・成本壓力：個股滑價每邊 0.3% 時，樣本內獲利因子仍 ≥ 1.05
- removed（移除）：上面任何一項沒過
實際下單要等模擬實驗期滿（登記日起 6 個月）過 E9 才談，不由回測決定。
樣本外只能把型態刪掉，不能拿來加回或調參數。config 的 kept 放模擬實驗中的型態（模擬帳戶「七成跟規則＋個股」
和今天頁的個股候選用它）；沒有時個股那份放現金。
第三輪移除的五種型態（twswing.status.REMOVED_PATTERNS）不再選、不再報告；程式留著，
法人連續買超可以用 --recheck institutional 以移除時的同一組參數單獨重驗（RECHECK_PARAMS，不重挑、不調）。
重驗的判準照第三輪共識（recheck_judgement，比上面一般回測的分流嚴）：手續費不打折、零股（股數 ÷ 1000 的餘數）每邊另加 0.2%；樣本內 E3a 事件型、
兩種樣本外 E6、E4 成本壓力都過才回 paper（可以登記進模擬實驗），沒過就 removed。
ETF 規則這一輪凍結：重跑時照樣報告 ETF 規則的搜尋結果，但沿用設定檔的規則（--search-etf 才會換）。
個股型態也凍結：設定檔已經有實際下單的型態時，重跑只報告（searched_status），實際下單的型態和參數沿用設定檔
（--reselect-patterns 才會換）。樣本外對小改動很敏感，換型態要靠上線後的模擬紀錄，不靠重跑回測。

    python -m twswing.research.backtest --db data/twswing.sqlite      # 完整：ETF + 還在算的個股型態 + 模擬組合
    python -m twswing.research.backtest --db data/twswing.sqlite --corrected   # 用修正後的算法（1 月重新驗證）
    python -m twswing.research.backtest --market-only                  # 只用 data/market/*.csv（ETF 與基準）
    python -m twswing.research.backtest --db data/twswing.sqlite --recheck institutional
                                                                       # 只重驗移除的型態（同一組參數），寫進 rechecks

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

import numpy as np
import pandas as pd

from twswing.analysis.etf import ETF_GRID, EtfRule, EtfStrategy, target_assets
from twswing.analysis.panel import ETF_IDS, MARKET_ID, Panel, build_panel
from twswing.analysis.patterns import PATTERNS, UNIVERSE_DAYS, Features, PatternParams, active_patterns, grid
from twswing.analysis.regime import RegimeParams, combine_with_etf, compute_regime
from twswing.sim.engine import LEGACY_FIXES, MAX_GAP_UP, R5_FIXES, Book, Costs, Engine, Fixes, State, default_fixes
from twswing.sim.metrics import summarize
from twswing.sim.portfolios import (
    CONFIG_PATH, INITIAL_CAPITAL, Context, StrategyConfig, engine_for, new_state, portfolio_defs, run_portfolio,
    with_drawdown,
)
from twswing.sim.stock_strategy import StockStrategy
from twswing.status import (
    EXPERIMENTS, REMOVED_PATTERN_PARAMS, REMOVED_PATTERNS, STATUS_NAMES, experiment, is_removed_pattern, normalize_pattern_status,
    portfolio_status,
)
from twswing.universe import is_common_stock

IS_START, IS_END, OOS_START = "2015-01-01", "2021-12-31", "2022-01-01"
IS_HALVES = {"first": (IS_START, "2018-12-31"), "second": ("2019-01-01", IS_END)}  # 樣本內再切兩半
RESULTS_PATH = Path(__file__).resolve().parents[3] / "results" / "backtest.json"
MARKET_DIR = Path(__file__).resolve().parents[3] / "data" / "market"
ETF_MAX_LAG = 3  # 0050、00631L 最多可以比加權指數少幾個交易日
MIN_TRADES = 30  # 2015～2021 少於這麼多筆交易的參數不採用（樣本太少）

# 模擬實驗／移除分流（事先寫死，不調）
OOS_MIN_PF = 1.1  # 樣本外獲利因子至少
OOS_MIN_BENCH_RATIO = 0.5  # 樣本外年化至少是 0050 同期年化的幾成
STRESS_SLIPPAGE = 0.003  # 成本壓力：個股滑價每邊 0.3%
STRESS_MIN_PF = 1.05  # 成本壓力下樣本內獲利因子至少

# 移除的型態重驗用的參數：第三輪移除時設定檔裡的那一組，重驗只能用它（不重挑、不調，算進試驗次數）
RECHECK_PARAMS = {k: PatternParams.from_dict(REMOVED_PATTERN_PARAMS[k]) for k in ("institutional",)}

# 重驗判準（第三輪共識，analyst-discuss 第 4 節 E3a／E4／E6，重驗前寫死，不調）
# E4 基本成本：手續費 0.1425% 不打折（engine 預設打 6 折，重驗不用）；零股（股數 ÷ 1000 的餘數）那部分每邊另加 0.2%。
# 壓力測試（滑價 0.3%）和只報告的 0.5% 都是 dataclasses.replace 這組成本改滑價，所以零股加收也疊在上面。
RECHECK_ODD_LOT_EXTRA = 0.002
RECHECK_COSTS = Costs(commission_discount=1.0, odd_lot_extra=RECHECK_ODD_LOT_EXTRA)
RECHECK_IS_MIN_PF = 1.2  # E3a：樣本內獲利因子至少
RECHECK_MIN_TRADES = 100  # E3a 事件型：樣本內至少幾筆
RECHECK_MIN_TRADES_HALF = 25  # E3a 事件型：樣本內每一半至少幾筆
OOS_KILL_PF = 1.0  # E6：任一種樣本外算法獲利因子低於這個就淘汰
RECHECK_EXTRA_SLIPPAGE = 0.005  # 每邊 0.5%：只報告（E4：持有 ≤ 10 天的另外報），不參與判定
# 法人重驗的引擎（r5 登記 out_of_scope 補句，分析師第二次程式審查必改）：判定明確用 R5_FIXES，不走 DEFAULT_FIXES
# （DEFAULT_FIXES 在 r5 判定前後會換，同一個登記檢查不該跟執行日期有關）；另跑 LEGACY_FIXES 只報告、不參與判定。
RECHECK_FIXES = R5_FIXES
RECHECK_LEGACY_REPORT_FIXES = LEGACY_FIXES
# 移除時（第三輪）的數字：git 71f37e7 的 results/backtest.json patterns.institutional（資料到 2026-12-17；
# 那時法人資料只有曾進前 200 名的股票、修正前的引擎、引擎預設成本（手續費 6 折、零股不加收））。只拿來對照，不參與判定。
RECHECK_REMOVAL_SNAPSHOT = {
    "institutional": {
        "source": "git 71f37e7:results/backtest.json patterns.institutional（第三輪移除時）",
        "data_through": "2026-12-17", "engine": "修正前（LEGACY_FIXES）", "costs": "引擎預設：手續費 6 折、零股不加收",
        "in_sample": {"cagr": 0.252, "profit_factor": 1.4, "sharpe": 0.82, "trades": 261},
        "in_sample_halves": {"first": {"cagr": 0.1557, "profit_factor": 1.32, "trades": 145},
                             "second": {"cagr": 0.3985, "profit_factor": 1.45, "trades": 116}},
        "out_of_sample": {"cagr": 0.1044, "profit_factor": 1.22, "trades": 225},
        "out_of_sample_continuous": {"cagr": 0.068, "profit_factor": 1.23, "trades": 235},
        "cost_stress_in_sample": {"slippage": 0.003, "cagr": 0.2345, "profit_factor": 1.41, "trades": 257},
    },
}


# ---------- 修正後的算法（--corrected，1 月重新驗證用，見 docs/revalidate-2027-01.md） ----------

class CorrectedContext(Context):
    """第五輪修正全開（R5_FIXES），再加上換檔那天舊的停牌賣不掉就先不買新的（_WaitForSale）。兩樣模擬帳戶早就在用。"""

    def __init__(self, panel: Panel, cfg: StrategyConfig):
        super().__init__(panel, cfg, R5_FIXES)


class _WaitForSale(list):
    """交給 run_portfolio 的 engines_out：它跑之前會把用到的 Engine 加進來，這時打開 hold_buy_when_sell_blocked。
    sim/portfolios.py 在前瞻檢查登記的程式清單上，不為了回測去動它；一般路徑也換過去時改成 engine_for 直接傳，
    這兩個類別就能拿掉。"""

    def __iadd__(self, engines):
        for eng in engines:
            eng.hold_buy_when_sell_blocked = True
        return super().__iadd__(engines)


def _play(pid: str, ctx: Context, stats: dict | None = None, **kw):
    """一個組合從 2015 跑到最後一天。ctx 是 CorrectedContext 才開停牌那一項，其他和直接呼叫 run_portfolio 一樣。"""
    if isinstance(ctx, CorrectedContext):
        kw["engines_out"] = _WaitForSale()
    return run_portfolio(pid, ctx, new_state(pid, ctx), IS_START, None, stats=stats, **kw)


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
    # 舊的完整資料庫沒有 00631L：用 data/market 的小份資料補上（停在 2026-12-16，太舊時 check_etf_days 會擋）
    mp, ma = load_market_csv()
    have = set(prices["stock_id"].unique())
    prices = pd.concat([prices, mp[~mp["stock_id"].isin(have)]], ignore_index=True)
    actions = pd.concat([actions, ma[~ma["stock_id"].isin(set(actions["stock_id"]))]], ignore_index=True)
    return build_panel(prices, actions, inst, revenue, stocks)


def load_market_only() -> Panel:
    prices, actions = load_market_csv()
    return build_panel(prices, actions)


def check_etf_days(panel: Panel) -> None:
    """0050、00631L 要跟加權一樣新：停在舊日期的那檔，之後的淨值會變成一條水平線，比較就不準。差 3 個交易日以內照跑。"""
    for sid in ETF_IDS:
        last = panel.raw_close[sid].last_valid_index() if sid in panel.raw_close else None
        if (panel.dates > (last or "")).sum() > ETF_MAX_LAG:
            print(f"### {sid} 只到 {last or '（沒有資料）'}，加權指數到 {panel.dates[-1]}，不回測：先跑「下載資料」並勾「補抓新資料」")
            raise SystemExit(1)


# ---------- 回測 ----------

def both_periods(fn) -> dict:
    return {"in_sample": fn(IS_START, IS_END), "out_of_sample": fn(OOS_START, None)}


def search_etf(panel: Panel, regime: pd.DataFrame, fixes: Fixes | None = None) -> tuple[EtfRule, list[dict]]:
    book = Book(panel)

    def run(rule):
        def go(start, end):
            # 換檔那天舊的停牌就等它賣掉再換，不然賣掉的錢會一直擺在現金（見 Engine）
            eng = Engine(book, EtfStrategy(target_assets(rule, panel.market, regime["score"])),
                         fixes=fixes, hold_buy_when_sell_blocked=True)
            curve, trades = eng.run(State(cash=INITIAL_CAPITAL), start, end)
            return summarize(curve, trades)
        return both_periods(go)

    rows = [{"rule": r.to_dict(), "label": r.describe(), **run(r)} for r in ETF_GRID()]
    rows.sort(key=lambda x: -x["in_sample"]["cagr"])
    best = EtfRule(**rows[0]["rule"])
    reference = [{"rule": r.to_dict(), "label": r.describe(), **run(r)}
                 for r in (EtfRule("hold"), EtfRule("hold", on="0050"))]
    return best, rows[:15] + reference


def raw_metrics(curve, trades=None) -> dict:
    """跟 summarize 同樣算法、但不四捨五入的年化、Sharpe、獲利因子（重驗判準用，免得 1.046 印成 1.05 就算過）。
    獲利因子：有交易但沒有虧損是 None（判準當成無限大），沒有交易也是 None（判準當成 0）。"""
    s = curve if isinstance(curve, pd.Series) else pd.Series(dict(curve), dtype=float)
    s = s.dropna()
    out: dict = {"cagr": 0.0, "sharpe": 0.0}
    if len(s) >= 2 and s.iloc[0] > 0:
        years = (pd.Timestamp(s.index[-1]) - pd.Timestamp(s.index[0])).days / 365.25
        out["cagr"] = float((s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1) if years > 0 and s.iloc[-1] > 0 else -1.0
        daily = s.pct_change().dropna()
        out["sharpe"] = float(daily.mean() / daily.std() * np.sqrt(250)) if daily.std() > 0 else 0.0
    if trades is not None:
        sells = [t for t in trades if t.side == "sell" and t.pnl is not None]
        win = sum(t.pnl for t in sells if t.pnl > 0)
        loss = -sum(t.pnl for t in sells if t.pnl <= 0)
        out["profit_factor"] = float(win / loss) if loss > 0 else None
    return out


def stats_of(curve, trades=None, raw: bool = False) -> dict:
    """summarize；raw=True 時另外放不四捨五入的數字在 "raw"。"""
    out = summarize(curve, trades)
    if raw:
        out["raw"] = raw_metrics(curve, trades)
    return out


def cut_stats(curve, trades, start: str, end: str | None, raw: bool = False) -> dict:
    """把一段淨值曲線切出 [start, end] 算成績（交易只算這段裡賣出的）。"""
    c = curve if isinstance(curve, pd.Series) else pd.Series(dict(curve), dtype=float)
    c = c.loc[start:end] if end else c.loc[start:]
    t = [x for x in trades if x.date >= start and (end is None or x.date <= end)]
    return stats_of(c, t, raw)


def halves(curve, trades, raw: bool = False) -> dict:
    return {k: cut_stats(curve, trades, a, b, raw) for k, (a, b) in IS_HALVES.items()}


def search_pattern(pattern: str, ctx: Context) -> tuple[PatternParams, list[dict]]:
    """每組參數只跑樣本內（2015～2021）；挑樣本內年化最高、交易筆數夠的。
    樣本外只對挑出來的那組跑一次，報告用。"""
    rows = []
    for p in grid(pattern):
        strat = ctx.stock_strategy([p])  # 跟 run_portfolio 一樣帶 skip_if_stop_capped（第五輪 F8）
        curve, trades = engine_for(ctx, strat).run(State(cash=INITIAL_CAPITAL), IS_START, IS_END)
        rows.append({"params": p.to_dict(), "in_sample": stats_of(curve, trades, raw=True),
                     "in_sample_halves": halves(curve, trades, raw=True)})
    ok = [r for r in rows if (r["in_sample"].get("trades") or 0) >= MIN_TRADES] or rows
    ok.sort(key=lambda r: -r["in_sample"]["cagr"])
    best = PatternParams.from_dict(ok[0]["params"])
    strat = ctx.stock_strategy([best])
    curve, trades = engine_for(ctx, strat).run(State(cash=INITIAL_CAPITAL), OOS_START, None)
    ok[0]["out_of_sample"] = stats_of(curve, trades, raw=True)  # 不參與挑選，只拿來否決
    return best, sorted(rows, key=lambda r: -r["in_sample"]["cagr"])


def bench_0050(panel: Panel, costs: Costs | None = None, raw: bool = False, odd_fill: str = "open",
               fixes: Fixes | None = None) -> dict:
    """0050 一直抱的成績，個股型態要贏它才留下。costs 沒給用 engine 預設；raw=True 另外放不四捨五入的數字。
    odd_fill：成交選項（第五輪重驗的 (B) 基準用同一個選項）。fixes：引擎修正開關（重驗明確傳 R5_FIXES）。"""
    book = Book(panel)

    def go(start, end):
        eng = Engine(book, EtfStrategy(target_assets(EtfRule("hold", on="0050"), panel.market, None)), costs or Costs(),
                     odd_fill=odd_fill, fixes=fixes)
        return eng.run(State(cash=INITIAL_CAPITAL), start, end)
    out = {}
    for key, (a, b) in (("in_sample", (IS_START, IS_END)), ("out_of_sample", (OOS_START, None))):
        curve, trades = go(a, b)
        out[key] = stats_of(curve, trades, raw)
        if key == "in_sample":
            out["in_sample_halves"] = halves(curve, trades, raw)
    curve, trades = go(IS_START, None)
    out["out_of_sample_continuous"] = cut_stats(curve, trades, OOS_START, None, raw)  # 2015 一路跑、切 2022 以後
    return out


def _val(a: dict, key: str):
    """判準用的數字：有 raw（不四捨五入）就用 raw，沒有才用印出來的數字（第五輪 F7：一般分流也一樣）。"""
    raw = a.get("raw") or {}
    return raw[key] if key in raw else a.get(key)


def _passes(a: dict, bench: dict | None, min_trades: int = 0) -> bool:
    ok = _val(a, "cagr") > 0 and (_val(a, "profit_factor") or 0) > 1.05 and (a.get("trades") or 0) >= min_trades
    if ok and bench:
        ok = _val(a, "cagr") > _val(bench, "cagr")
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


def in_sample_reasons(result: dict, bench: dict | None = None) -> list[str]:
    """樣本內沒過的原因（中文一句一條）；空的就是及格。條件和 is_good 一樣。"""
    out = []
    labels = {"in_sample": "樣本內（2015～2021）", "first": "樣本內前半（2015～2018）", "second": "樣本內後半（2019～2021）"}
    parts = [("in_sample", result["in_sample"], (bench or {}).get("in_sample"), MIN_TRADES)]
    parts += [(k, h, (bench or {}).get("in_sample_halves", {}).get(k), 0)
              for k, h in (result.get("in_sample_halves") or {}).items()]
    for key, a, b, n in parts:
        name = labels.get(key, key)
        cagr, pf = _val(a, "cagr"), _val(a, "profit_factor") or 0
        if cagr <= 0:
            out.append(f"{name}虧錢（年化 {cagr:.1%}）")
        if pf <= 1.05:
            out.append(f"{name}獲利因子 {pf:.3f}，沒有高於 1.05")
        if (a.get("trades") or 0) < n:
            out.append(f"{name}只有 {a.get('trades') or 0} 筆交易，少於 {n} 筆")
        if b and cagr <= _val(b, "cagr"):
            out.append(f"{name}年化 {cagr:.2%}，沒贏 0050 一直抱的 {_val(b, 'cagr'):.2%}")
    return out


def oos_reasons(name: str, a: dict | None, bench: dict | None) -> list[str]:
    """樣本外否決：獲利因子 ≥ 1.1 且年化 ≥ 0050 同期年化的一半。"""
    if not a:
        return [f"{name}沒有數字"]
    out = []
    pf = _pf_exact(a)
    if pf < OOS_MIN_PF:
        out.append(f"{name}獲利因子 {_fmt_pf(pf)}，低於 {OOS_MIN_PF}")
    if bench is not None and _val(a, "cagr") < _val(bench, "cagr") * OOS_MIN_BENCH_RATIO:
        out.append(f"{name}年化 {_val(a, 'cagr'):.2%}，不到 0050 同期 {_val(bench, 'cagr'):.2%} 的一半")
    return out


def pattern_status(key: str, best_row: dict, continuous_oos: dict | None, stress_is: dict | None,
                   bench: dict | None) -> tuple[str, list[str]]:
    """回傳 (paper/removed, 原因)。樣本內、兩種樣本外和成本壓力都過才進模擬實驗，有一項沒過就移除（沒有「觀察」）。
    樣本外和成本壓力只能把型態刪掉，不能往上加；實際下單不由回測決定。"""
    bench = bench or {}
    reasons = in_sample_reasons(best_row, bench)
    in_ok = not reasons
    veto = oos_reasons("樣本外（2022 起新資金重跑）", best_row.get("out_of_sample"), bench.get("out_of_sample"))
    veto += oos_reasons("樣本外（2015 一路跑、切 2022 以後）", continuous_oos, bench.get("out_of_sample_continuous"))
    if stress_is is None:
        veto.append("沒有成本壓力的數字")
    elif _pf_exact(stress_is) < STRESS_MIN_PF:
        veto.append(f"滑價每邊 {STRESS_SLIPPAGE:.1%} 時樣本內獲利因子 {_fmt_pf(_pf_exact(stress_is))}，"
                    f"低於 {STRESS_MIN_PF}")
    if not in_ok:  # 樣本內就沒過：移除
        return "removed", reasons
    if veto:
        return "removed", veto
    return "paper", ["樣本內、兩種樣本外和成本壓力都過關：進模擬實驗，期滿過前瞻檢驗才談真錢"]


def _pf_exact(a: dict) -> float:
    """獲利因子（不四捨五入）；有交易但沒有虧損當成無限大，沒有交易當成 0。"""
    pf = _val(a, "profit_factor")
    if pf is None:
        return float("inf") if (a.get("trades") or 0) > 0 else 0.0
    return float(pf)


def _fmt_pf(x: float) -> str:
    return "無限大" if x == float("inf") else f"{x:.3f}"


def recheck_judgement(row: dict, continuous_oos: dict | None, stress_is: dict | None,
                      bench: dict | None) -> tuple[str, list[str], dict]:
    """移除型態重驗的判準（第三輪共識，事件型）。回傳 (paper/removed, 原因, 逐條檢查)。

    row：{"in_sample", "in_sample_halves": {"first", "second"}, "out_of_sample"}（2022 起新資金重跑）；
    continuous_oos：2015 一路跑、切 2022 以後；stress_is：E4 成本壓力（個股滑價每邊 0.3%）下的樣本內；
    bench：bench_0050 的格式（同樣成本）。數字有 "raw" 就用不四捨五入的。全部用手續費不打折、
    零股部分（股數 ÷ 1000 的餘數）每邊另加 0.2% 的成本跑（RECHECK_COSTS）。

    - E3a 樣本內（事件型）：全期和兩半（2015–18、2019–21）的年化都贏 0050 同期；全期獲利因子 ≥ 1.2；
      全期 Sharpe ≥ 0050 同期；≥ 100 筆，而且每一半 ≥ 25 筆。
    - E6 兩種樣本外各自：獲利因子 ≥ 1.1、年化 ≥ 0050 同期年化的一半、Sharpe ≥ 0050 同期 Sharpe 的一半；
      任一種獲利因子 < 1.0 直接淘汰。
    - E4 成本壓力：個股滑價每邊 0.3%（零股加收照疊）時樣本內獲利因子 ≥ 1.05。
    全部都過才 paper（可以登記進模擬實驗，還要另外登記、照 6 個月期限跑），有一條沒過就 removed。
    """
    bench = bench or {}
    checks: dict = {}
    reasons: list[str] = []

    def check(key: str, ok: bool, text: str) -> None:
        checks[key] = {"pass": bool(ok), "text": text}
        if not ok:
            reasons.append(text)

    # ---- E3a 樣本內 ----
    a = row.get("in_sample") or {}
    hs = row.get("in_sample_halves") or {}
    bh = bench.get("in_sample_halves") or {}
    labels = {"in_sample": "樣本內（2015～2021）", "first": "樣本內前半（2015～2018）", "second": "樣本內後半（2019～2021）"}
    for key, x, b in (("in_sample", a, bench.get("in_sample")), ("first", hs.get("first"), bh.get("first")),
                      ("second", hs.get("second"), bh.get("second"))):
        name = labels[key]
        if not x or not b:
            check(f"e3a_cagr_{key}", False, f"E3a：{name}沒有數字（本身或 0050）")
            continue
        c, bc = _val(x, "cagr"), _val(b, "cagr")
        check(f"e3a_cagr_{key}", c > bc, f"E3a：{name}年化 {c:.2%}，要贏 0050 同期的 {bc:.2%}")
    pf = _pf_exact(a)
    check("e3a_pf", pf >= RECHECK_IS_MIN_PF, f"E3a：樣本內獲利因子 {_fmt_pf(pf)}，要 ≥ {RECHECK_IS_MIN_PF}")
    b_is = bench.get("in_sample")
    if a and b_is:
        sh, bsh = _val(a, "sharpe"), _val(b_is, "sharpe")
        check("e3a_sharpe", sh >= bsh, f"E3a：樣本內 Sharpe {sh:.3f}，要 ≥ 0050 同期的 {bsh:.3f}")
    else:
        check("e3a_sharpe", False, "E3a：樣本內 Sharpe 沒有數字（本身或 0050）")
    n = a.get("trades") or 0
    check("e3a_trades", n >= RECHECK_MIN_TRADES, f"E3a：樣本內 {n} 筆，要 ≥ {RECHECK_MIN_TRADES} 筆")
    for key in ("first", "second"):
        nh = (hs.get(key) or {}).get("trades") or 0
        check(f"e3a_trades_{key}", nh >= RECHECK_MIN_TRADES_HALF,
              f"E3a：{labels[key]} {nh} 筆，要 ≥ {RECHECK_MIN_TRADES_HALF} 筆")

    # ---- E6 兩種樣本外 ----
    for key, name, x, b in (
        ("oos_fresh", "樣本外（2022 起新資金重跑）", row.get("out_of_sample"), bench.get("out_of_sample")),
        ("oos_continuous", "樣本外（2015 一路跑、切 2022 以後）", continuous_oos, bench.get("out_of_sample_continuous")),
    ):
        if not x or not b:
            check(f"e6_{key}", False, f"E6：{name}沒有數字（本身或 0050）")
            continue
        opf = _pf_exact(x)
        if opf < OOS_KILL_PF:
            check(f"e6_{key}_pf", False, f"E6：{name}獲利因子 {_fmt_pf(opf)} < {OOS_KILL_PF}，直接淘汰")
        else:
            check(f"e6_{key}_pf", opf >= OOS_MIN_PF, f"E6：{name}獲利因子 {_fmt_pf(opf)}，要 ≥ {OOS_MIN_PF}")
        c, bc = _val(x, "cagr"), _val(b, "cagr")
        check(f"e6_{key}_cagr", c >= bc * OOS_MIN_BENCH_RATIO,
              f"E6：{name}年化 {c:.2%}，要 ≥ 0050 同期 {bc:.2%} 的一半（{bc * OOS_MIN_BENCH_RATIO:.2%}）")
        sh, bsh = _val(x, "sharpe"), _val(b, "sharpe")
        check(f"e6_{key}_sharpe", sh >= bsh * OOS_MIN_BENCH_RATIO,
              f"E6：{name} Sharpe {sh:.3f}，要 ≥ 0050 同期 {bsh:.3f} 的一半（{bsh * OOS_MIN_BENCH_RATIO:.3f}）")

    # ---- E4 成本壓力 ----
    if not stress_is:
        check("e4_stress_pf", False, "E4：沒有成本壓力的數字")
    else:
        spf = _pf_exact(stress_is)
        check("e4_stress_pf", spf >= STRESS_MIN_PF,
              f"E4：個股滑價每邊 {STRESS_SLIPPAGE:.1%}（零股部分另加每邊 {RECHECK_ODD_LOT_EXTRA:.1%}）時"
              f"樣本內獲利因子 {_fmt_pf(spf)}，要 ≥ {STRESS_MIN_PF}")

    if reasons:
        return "removed", reasons, checks
    return "paper", ["樣本內 E3a、兩種樣本外 E6、E4 成本壓力都過關（手續費不打折、零股部分每邊加 0.2%）：可以登記進模擬實驗，"
                     "期滿過 E9 才談真錢"], checks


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
        "一般回測沒有算零股的額外成本（法人重驗有算：零股部分每邊另加 0.2%）；也沒有算限價買不到、處置股和注意股",
        "個股只有 5 個格子，跳過或多買一筆就會換掉後面整串交易，樣本外對小改動很敏感（這一輪加了開盤跳空 4% 不買，"
        "月營收樣本外年化從 23% 變 8%、新高突破從 2% 變 20%）；個股部分的證據弱，先當模擬實驗看",
        "第三輪移除了 " + "、".join(PATTERNS[k][1] for k in REMOVED_PATTERNS) + "；留下的新高突破是在 6 種型態裡"
        "挑剩的，數字偏樂觀。法人連續買超等全市場法人資料補完後，用同一組參數重驗一次，算進試驗次數（判準照第三輪共識：樣本內 E3a、"
        "兩種樣本外 E6、E4 成本壓力，手續費不打折，零股部分每邊另加 0.2%）",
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


def stress_in_sample(ctx: Context, p: PatternParams, base: Costs | None = None, slippage: float = STRESS_SLIPPAGE,
                     raw: bool = False) -> dict:
    """成本壓力：個股滑價每邊 slippage（預設 STRESS_SLIPPAGE），其他成本照 base（沒給用 engine 預設），樣本內重跑一次。"""
    strat = ctx.stock_strategy([p])
    eng = engine_for(ctx, strat, costs=dataclasses.replace(base or Costs(), slippage=slippage))
    curve, trades = eng.run(State(cash=INITIAL_CAPITAL), IS_START, IS_END)
    return stats_of(curve, trades, raw)


def run(panel: Panel, cfg: StrategyConfig, search: bool = True, log=print,
        search_etf_rule: bool = False, reselect_patterns: bool = False,
        corrected: bool = False) -> tuple[StrategyConfig, dict]:
    """search_etf_rule=False（預設）：ETF 規則凍結，照樣報告搜尋結果，但沿用 cfg.etf_rule。
    corrected=True：整套（含搜尋、基準、對照表）用修正後的算法 CorrectedContext，結果檔會記下來；預設和以前一字不差。"""
    make = CorrectedContext if corrected else Context
    fx = {"fixes": R5_FIXES} if corrected else {}
    t0 = time.monotonic()
    regime = compute_regime(panel, cfg.regime)
    has_stocks = len(panel.stocks()) > 0
    result: dict = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "data_through": str(panel.dates[-1]), "periods": {"in_sample": [IS_START, IS_END],
                                                                    "out_of_sample": [OOS_START, str(panel.dates[-1])]},
                    "has_stocks": has_stocks,
                    # 哪一版算法算的（網站照這個標「修正前／修正後」）：沒給 corrected 用 sim/engine.py 的 DEFAULT_FIXES
                    "engine_fixes": (R5_FIXES if corrected else default_fixes()).to_dict()}
    if corrected:
        result["hold_buy_when_sell_blocked"] = True

    if search:
        best, etf_rows = search_etf(panel, regime, **fx)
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

    ctx = make(panel, cfg)
    single: dict[str, tuple] = {}  # 單一型態組合（2015 一路跑），算狀態時跑過的，組合那邊直接用
    if has_stocks and search:
        patterns_out = {}
        kept = []
        # 第三輪移除的型態：設定檔裡就算還有也丟掉（程式留著，--recheck 用同參數重驗）
        frozen_kept = [k for k in cfg.kept if not is_removed_pattern(k)]
        frozen_params = {k: v for k, v in cfg.patterns.items() if not is_removed_pattern(k)}
        cfg.patterns = dict(frozen_params)
        bench = bench_0050(panel, raw=True, **fx)  # 判定用不四捨五入的數字（F7）
        result["bench_0050"] = bench
        for key in active_patterns():
            best_p, rows = search_pattern(key, ctx)
            cfg.patterns[key] = best_p
            best_row = next(r for r in rows if r["params"] == best_p.to_dict())
            skipped: dict = {}
            curve, trades = _play(key, ctx, skipped)
            single[key] = (curve, trades, skipped)
            continuous = cut_stats(curve, trades, OOS_START, None, raw=True)
            stress = stress_in_sample(ctx, best_p, raw=True)
            status, reasons = pattern_status(key, best_row, continuous, stress, bench)
            if status == "paper":
                kept.append(key)
            patterns_out[key] = {"name": PATTERNS[key][1], "best": best_row, "status": status,
                                 "status_reasons": reasons, "kept": status == "paper", "experiment": experiment(key),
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
            # 型態清單和參數凍結：照樣重跑、報告重跑後的判斷，但個股那份用的型態沿用設定檔（--reselect-patterns 才會換）
            cfg.patterns, cfg.kept = frozen_params, frozen_kept
            for key, po in patterns_out.items():
                po["searched_status"] = po["status"]
                if key in frozen_kept:
                    keep_as = normalize_pattern_status(key, "live")  # 登記成模擬實驗的是 paper
                    note = [f"型態清單凍結：沿用設定檔的參數，繼續{STATUS_NAMES[keep_as]}"]
                    if po["status"] != keep_as:
                        note.append(f"重跑後的判斷是「{STATUS_NAMES[po['status']]}」，只報告、不換")
                    po["status"], po["status_reasons"] = keep_as, note + po["status_reasons"]
                elif po["status"] == "paper":
                    po["status"] = "removed"
                    po["status_reasons"] = ["重跑後過關，但型態清單凍結，這一輪不加進模擬實驗"] + po["status_reasons"]
                po["kept"] = key in frozen_kept
                if key in frozen_params and frozen_params[key].to_dict() != po["best"]["params"]:
                    po["frozen_params"] = frozen_params[key].to_dict()  # 實際下單用的（和重跑挑出來的不同）
        # 第五輪 N1：引擎修正後重驗（research/r5_recheck.py）判定移除的，不管凍結或 --reselect-patterns 都不能再選回來
        for key, why in (cfg.removed_by_recheck or {}).items():
            cfg.kept = [k for k in cfg.kept if k != key]
            cfg.patterns.pop(key, None)
            if key in patterns_out:
                po = patterns_out[key]
                po["searched_status"] = po.get("searched_status", po["status"])
                po["status"], po["kept"] = "removed", False
                po["status_reasons"] = [f"引擎修正後重驗移除（{why.get('reason', '') if isinstance(why, dict) else why}），"
                                        "不延期、不再選回來"] + po["status_reasons"]
        # 沿用的參數跟這次搜尋挑到的不同時，single 裡是挑到的那組：丟掉，組合那邊用沿用的參數重跑
        for key, p in cfg.patterns.items():
            if key in patterns_out and p.to_dict() != patterns_out[key]["best"]["params"]:
                single.pop(key, None)
        result["patterns_frozen"] = not reselect_patterns and bool(frozen_kept)
        result["patterns"] = patterns_out
        ctx = make(panel, cfg)
    if has_stocks:
        etf_is = next((r["in_sample"].get("trades") for r in result.get("etf_search", []) if r.get("current")), None)
        result["known_biases"] = known_biases(etf_is)

    portfolios = []
    pattern_st = {k: p["status"] for k, p in (result.get("patterns") or {}).items()}
    for d in portfolio_defs(cfg.stocks_follow_light):
        if d.needs_stocks and not has_stocks:
            continue
        if d.id in single:
            curve, trades, skipped = single[d.id]
        else:
            skipped = {}
            curve, trades = _play(d.id, ctx, skipped)
        stats = period_stats(curve, trades)
        # 單一型態組合的說明加上「單獨照做最大跌幅約 −xx%」，數字就是這次回測的全期最大跌幅
        desc = with_drawdown(d.description, stats["all"]) if d.id in PATTERNS else d.description
        portfolios.append({"id": d.id, "name": d.name, "description": desc,
                           "status": portfolio_status(d.id, pattern_st), "experiment": experiment(d.id),
                           **stats, "monthly": monthly(curve), "fills_skipped": skipped})
        log(f"組合 {d.name}：全期年化 {portfolios[-1]['all']['cagr']:.1%}")
    result["portfolios"] = portfolios
    result["experiments"] = {k: experiment(k) for k in EXPERIMENTS}
    result["removed_patterns"] = {k: {"name": PATTERNS[k][1], "reason": why} for k, why in REMOVED_PATTERNS.items()}
    if has_stocks:
        result["core_satellite_variants"] = core_satellite_variants(panel, cfg, ctx, log)
        result["stop_capped_variants"] = stop_capped_variants(panel, cfg, log, make)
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
            "pattern_kept": "模擬實驗（paper）：樣本內及格，兩種樣本外都獲利因子 ≥ "
                            f"{OOS_MIN_PF}、年化 ≥ 0050 同期的 {OOS_MIN_BENCH_RATIO:.0%}，"
                            f"滑價每邊 {STRESS_SLIPPAGE:.1%} 時樣本內獲利因子 ≥ {STRESS_MIN_PF}；"
                            "期限 6 個月，期滿過前瞻檢驗才談真錢",
            "pattern_removed": "移除（removed）：上面任何一項沒過；沒有「觀察」",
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
            c = type(ctx)(panel, dataclasses.replace(cfg, universe_top_n=top_n))
        sm, rb = stop_mode or cfg.stop_mode, rebalance or cfg.rebalance
        skipped: dict = {}
        curve, trades = _play("core_satellite", c, skipped, stop_mode=sm, rebalance=rb)
        row = {"id": vid, "name": name, "stop_mode": sm, "rebalance": rb, "universe_top_n": c.cfg.universe_top_n,
               "same_as_portfolio": (sm, rb, c.cfg.universe_top_n) == (cfg.stop_mode, cfg.rebalance, cfg.universe_top_n),
               **period_stats(curve, trades), "monthly": monthly(curve), "fills_skipped": skipped}
        out.append(row)
        log(f"核心加衛星（{name}）：樣本內 {row['in_sample']['cagr']:.1%} 樣本外 {row['out_of_sample']['cagr']:.1%} "
            f"最大跌幅 {row['all']['max_drawdown']:.0%}")
    return out


def stop_capped_variants(panel: Panel, cfg: StrategyConfig, log=print, make=Context) -> list[dict]:
    """「型態算出的停損比上限還遠就不買」打開和關掉各跑一次：核心加衛星（只用 kept 的型態）和 kept 的單一型態
    （月營收新高第三輪移除了，不再跑）。設定預設關；這裡只報告數字，給要不要打開當依據。"""
    out = []
    singles = [k for k in cfg.kept if k in cfg.patterns and not is_removed_pattern(k)]
    for on in (False, True):
        c = make(panel, dataclasses.replace(cfg, skip_if_stop_capped=on))
        for pid in ("core_satellite", *singles):
            skipped: dict = {}
            curve, trades = _play(pid, c, skipped)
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
    other = type(ctx)(panel, dataclasses.replace(cfg, stocks_follow_light=not cfg.stocks_follow_light))
    out = {}
    for pid in ["core_satellite", *cfg.kept]:
        row = {}
        for c in (ctx, other):
            curve, trades = _play(pid, c)
            key = "follow_light" if c.cfg.stocks_follow_light else "ignore_light"
            row[key] = period_stats(curve, trades)
        row["in_sample_pick"] = max(("follow_light", "ignore_light"), key=lambda k: row[k]["in_sample"]["cagr"])
        out[pid] = row
        f, g = row["follow_light"]["all"], row["ignore_light"]["all"]
        log(f"{pid}：看燈號 年化 {f['cagr']:.1%} 最大跌幅 {f['max_drawdown']:.0%}；"
            f"不看燈號 年化 {g['cagr']:.1%} 最大跌幅 {g['max_drawdown']:.0%}")
    return out


def _recheck_runs(ctx: Context, key: str, p: PatternParams, costs: Costs) -> tuple[dict, dict]:
    """重驗的一組回測：樣本內（和兩半）、2022 起新資金、2015 一路跑切 2022 以後。引擎開關跟著 ctx.fixes。"""

    def go(start, end):
        strat = ctx.stock_strategy([p])  # 帶 skip_if_stop_capped（第五輪 F8）
        return engine_for(ctx, strat, costs=costs).run(State(cash=INITIAL_CAPITAL), start, end)
    curve, trades = go(IS_START, IS_END)  # 跟 search_pattern 同樣的跑法（成本不打折）
    row = {"params": p.to_dict(), "in_sample": stats_of(curve, trades, raw=True),
           "in_sample_halves": halves(curve, trades, raw=True)}
    row["out_of_sample"] = stats_of(*go(OOS_START, None), raw=True)
    curve, trades = run_portfolio(key, ctx, new_state(key, ctx), IS_START, None, costs=costs)
    return row, cut_stats(curve, trades, OOS_START, None, raw=True)


def recheck(panel: Panel, cfg: StrategyConfig, keys: list[str], log=print, legacy_report: bool = True) -> dict:
    """移除的型態用 RECHECK_PARAMS 的同一組參數重驗（不搜尋、不調參數），判準是 recheck_judgement
    （第三輪共識：樣本內 E3a 事件型、兩種樣本外 E6、E4 成本壓力），所有回測（含 0050 基準、壓力測試、只報告的
    0.5%）都用手續費不打折、零股部分每邊另加 0.2% 的 RECHECK_COSTS。全部過才回 paper（可以登記進模擬實驗），沒過就 removed。不改設定檔、不改 kept。

    引擎明確用 RECHECK_FIXES（= R5_FIXES，r5 登記 out_of_scope），不走 DEFAULT_FIXES。legacy_report=True 時另用
    LEGACY_FIXES 跑同一組（同成本）只報告，跟移除時的數字（RECHECK_REMOVAL_SNAPSHOT）放在一起，看得出差異來自
    補完的法人資料還是引擎修正；不參與判定。"""
    unknown = [k for k in keys if k not in RECHECK_PARAMS]
    if unknown:
        raise ValueError(f"沒有重驗參數：{'、'.join(unknown)}（只有 {'、'.join(RECHECK_PARAMS)}）")
    cfg = dataclasses.replace(cfg, patterns={**cfg.patterns, **{k: RECHECK_PARAMS[k] for k in keys}})
    ctx = Context(panel, cfg, RECHECK_FIXES)
    costs = RECHECK_COSTS
    bench = bench_0050(panel, costs=costs, raw=True, fixes=RECHECK_FIXES)
    lctx = Context(panel, cfg, RECHECK_LEGACY_REPORT_FIXES) if legacy_report else None
    out = {}
    for key in keys:
        p = RECHECK_PARAMS[key]
        row, continuous = _recheck_runs(ctx, key, p, costs)
        stress = stress_in_sample(ctx, p, base=costs, raw=True)
        extra = stress_in_sample(ctx, p, base=costs, slippage=RECHECK_EXTRA_SLIPPAGE, raw=True)  # 只報告
        status, reasons, checks = recheck_judgement(row, continuous, stress, bench)
        out[key] = {"name": PATTERNS[key][1], "best": row, "status": status, "status_reasons": reasons,
                    "checks": checks, "criteria": "第三輪共識：E3a 事件型＋兩種樣本外 E6＋E4 成本壓力；手續費不打折，"
                                                     "零股部分（股數 ÷ 1000 的餘數）每邊另加 0.2%（含壓力測試和只報告的 0.5%）",
                    "costs": dataclasses.asdict(costs), "bench_0050": bench, "engine_fixes": ctx.fixes.to_dict(),
                    "out_of_sample_continuous": continuous,
                    "cost_stress": {"slippage": STRESS_SLIPPAGE, "odd_lot_extra": costs.odd_lot_extra,
                                    "in_sample": stress},
                    "cost_extra_report_only": {"slippage": RECHECK_EXTRA_SLIPPAGE, "odd_lot_extra": costs.odd_lot_extra,
                                               "in_sample": extra},
                    "note": "第三輪移除後用同一組參數重驗（資料品質檢查，不是改版；算進試驗次數）；"
                            "引擎明確用 R5_FIXES（r5 登記 out_of_scope）",
                    "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "data_through": str(panel.dates[-1])}
        if lctx is not None:
            lrow, lcont = _recheck_runs(lctx, key, p, costs)
            out[key]["legacy_engine_report_only"] = {
                "engine_fixes": lctx.fixes.to_dict(), "costs": dataclasses.asdict(costs),
                "note": "只報告、不參與判定：同一份資料、同一套成本（RECHECK_COSTS），只換成修正前的引擎開關"
                        "（F3a 跟著成本，兩邊都有）。跟上面比＝引擎修正的差；跟 removal_snapshot 比＝補完的法人資料"
                        "（和成本）的差",
                "in_sample": lrow["in_sample"], "in_sample_halves": lrow["in_sample_halves"],
                "out_of_sample": lrow["out_of_sample"], "out_of_sample_continuous": lcont}
        if key in RECHECK_REMOVAL_SNAPSHOT:
            out[key]["removal_snapshot"] = RECHECK_REMOVAL_SNAPSHOT[key]
        log(f"重驗 {key}：IS {row['in_sample']['cagr']:.1%} OOS {row['out_of_sample']['cagr']:.1%}／"
            f"{continuous['cagr']:.1%} → {STATUS_NAMES[status]}（{'；'.join(reasons)}）")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="回測並選出參數")
    ap.add_argument("--db", help="完整資料庫 data/twswing.sqlite")
    ap.add_argument("--market-only", action="store_true", help="只用 data/market 的 CSV（ETF 與基準）")
    ap.add_argument("--no-search", action="store_true", help="不找參數，用 config/strategy.json 現有的")
    ap.add_argument("--search-etf", action="store_true", help="重新挑 ETF 規則（預設凍結，沿用設定檔）")
    ap.add_argument("--reselect-patterns", action="store_true",
                    help="重新挑實際下單的型態和參數（預設凍結，沿用設定檔；設定檔沒有型態時照規則挑）")
    ap.add_argument("--corrected", action="store_true",
                    help="用修正後的算法（1 月重新驗證，見 docs/revalidate-2027-01.md；預設照舊）；要 --db")
    ap.add_argument("--recheck", nargs="+", choices=sorted(RECHECK_PARAMS), metavar="型態",
                    help=f"只用同一組參數重驗移除的型態（{'、'.join(RECHECK_PARAMS)}），結果寫進 rechecks，"
                         "不跑其他回測、不改設定檔；要 --db")
    ap.add_argument("--out", default=str(RESULTS_PATH))
    ap.add_argument("--config", default=str(CONFIG_PATH))
    args = ap.parse_args(argv)
    if args.corrected and (args.market_only or not args.db):
        ap.error("--corrected 要用完整資料庫（--db）：只有大盤資料時個股沿用舊結果，會標錯是哪一版算法")

    if args.recheck:
        if not args.db:
            ap.error("--recheck 要用完整資料庫（--db）")
        panel = load_sqlite(args.db)
        check_etf_days(panel)
        out = recheck(panel, StrategyConfig.load(args.config), args.recheck, log=lambda m: print(m, flush=True))
        path = Path(args.out)
        result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        result.setdefault("rechecks", {}).update(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"重驗結果寫進 {path} 的 rechecks（設定檔沒動）")
        return

    t0 = time.monotonic()
    panel = load_market_only() if args.market_only or not args.db else load_sqlite(args.db)
    if args.db and not args.market_only:
        check_etf_days(panel)
    print(f"讀入 {len(panel.dates)} 天、{len(panel.stocks())} 檔個股（{time.monotonic() - t0:.0f} 秒）", flush=True)
    cfg = StrategyConfig.load(args.config)
    cfg, result = run(panel, cfg, search=not args.no_search, log=lambda m: print(m, flush=True),
                      search_etf_rule=args.search_etf, reselect_patterns=args.reselect_patterns,
                      corrected=args.corrected)
    old = Path(args.out)
    prev = json.loads(old.read_text(encoding="utf-8")) if old.exists() else {}
    if not result["has_stocks"] and prev.get("has_stocks"):
        # 只有市場資料時，保留設定檔裡原本的個股參數與型態結果；第三輪移除的型態和它們的組合不帶過來
        result["patterns"] = {k: v for k, v in (prev.get("patterns") or {}).items() if not is_removed_pattern(k)}
        for k in ("core_satellite_variants", "light_compare", "bench_0050", "known_biases", "stop_capped_variants"):
            if k in prev:
                result[k] = prev[k]
        keep = {d.id for d in portfolio_defs()} - {x["id"] for x in result["portfolios"]}
        result["portfolios"] += [p for p in prev["portfolios"] if p["id"] in keep]
    if "rechecks" in prev:  # 重驗結果（--recheck）另外跑，一般回測不蓋掉
        result["rechecks"] = prev["rechecks"]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cfg.save(args.config)
    print(f"寫入 {args.out} 與 {args.config}（共 {time.monotonic() - t0:.0f} 秒）")


if __name__ == "__main__":
    main()
