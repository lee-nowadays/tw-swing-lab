"""第五輪 1 月要先跑的診斷（第 3 步）：只看「卡住了什麼、缺了什麼、零股佔多少」，**不算任何績效**。

    python -m twswing.research.r5_diagnostics --db data/twswing.sqlite     # 寫到 results/r5_diagnostics.json

跑在 r5_recheck（重驗）之前。輸出裡沒有年化、Sharpe、獲利因子、損益、淨值（測試會檢查），免得診斷變成偷看結果。
- F1：修正前的引擎（LEGACY_FIXES）跑新高突破和核心加衛星，列出持有中停牌或下市還佔格子的部位（天數、有沒有 delisted_on）；
  修正後的引擎有幾筆下市出場、幾筆下市日當天還有開盤價而沒強制出場；有 delisted_on 但當天或之後還有價格的股票清單（資料品質）
- F2：持有中舊均線是 NaN、新均線（只算有成交的日子）有值的天數；新舊算法進場訊號差幾格
- F5：成交過、但完全沒有除權息資料的股票，持有期間「開盤 ÷ 前收」超出漲跌幅或停牌 3 天以上的逐筆列出
- 零股：每筆買進的實際零股比例（實際股數 ÷ 1000 的餘數 ÷ 實際股數），2020-10-26 前後分開
- 處置股、注意股：資料庫有相關的表就列出名字（統計要等確定欄位再寫），沒有就照舊列為已知偏差
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.analysis.panel import Panel
from twswing.analysis.patterns import Features
from twswing.research import backtest as bt
from twswing.sim.diagnostics import halted_holdings, stuck_positions
from twswing.sim.engine import INTRADAY_ODD_LOT_FROM, LEGACY_FIXES, LIMIT_MARGIN, R5_FIXES, limit_pct
from twswing.sim.portfolios import Context, StrategyConfig, new_state, run_portfolio

ROOT = Path(__file__).resolve().parents[3]
OUT_PATH = ROOT / "results" / "r5_diagnostics.json"
PORTFOLIOS = ("breakout", "core_satellite")
# F5 只看股利和減資：分割、面額變更是全市場抓的，有分割紀錄、沒有股利資料的股票不能被漏掉（分析師程式審查建議 5）
ACTION_KINDS_FOR_F5 = ("dividend", "capital_reduction")
HALT_DAYS = 3  # 跟 download.py 的 HALT_DAYS_FOR_CAPITAL_REDUCTION 一樣
FORBIDDEN = {"cagr", "sharpe", "profit_factor", "pnl", "equity", "final", "total_return", "win_rate", "max_drawdown"}


def _run(ctx: Context, pid: str):
    engines: list = []
    states = new_state(pid, ctx)
    _, trades = run_portfolio(pid, ctx, states, bt.IS_START, None, engines_out=engines)
    return engines, states, trades


def holdings(trades) -> list[dict]:
    """把成交配成持有期間：(股票, 買進日, 賣出日 or None)。"""
    open_: dict[str, list[str]] = {}
    out = []
    for t in trades:
        if t.side == "buy":
            open_.setdefault(t.sid, []).append(t.date)
        elif t.side == "sell" and open_.get(t.sid):
            out.append({"stock_id": t.sid, "entry": open_[t.sid].pop(0), "exit": t.date})
    out += [{"stock_id": s, "entry": d, "exit": None} for s, ds in open_.items() for d in ds]
    return out


def f1_report(panel: Panel, cfg: StrategyConfig) -> dict:
    out = {}
    legacy, fixed = Context(panel, cfg, LEGACY_FIXES), Context(panel, cfg, R5_FIXES)
    for pid in PORTFOLIOS:
        engines, states, _ = _run(legacy, pid)
        stuck = [r for eng, st in zip(engines, states) for r in stuck_positions(eng.book, st)]
        fixed_engines, _, trades = _run(fixed, pid)
        out[pid] = {"halted_holdings": halted_holdings(engines, min_days=HALT_DAYS),
                    "stuck_at_end": stuck,
                    "delist_exits_after_fix": [{"stock_id": t.sid, "date": t.date, "reason": t.reason}
                                               for t in trades if t.side == "sell" and "下市" in t.reason],
                    # 下市日當天還有開盤價：不算正式下市、沒有強制出場的持股
                    "delist_not_forced_still_trading": [r for e in fixed_engines for r in e.delist_still_trading]}
    out["delisted_in_panel"] = len(panel.delisted)
    out["delisted_but_priced"] = delisted_but_priced(panel)
    return out


def delisted_but_priced(panel: Panel) -> list[dict]:
    """資料品質（不是績效）：有 delisted_on、但 delisted_on 當天或之後 panel 還有價格的股票
    （上櫃轉上市、代號重用、重新上市等）。F1 對這些不強制出場。"""
    rows = []
    for sid, d in sorted(panel.delisted.items()):
        if sid not in panel.close.columns:
            continue
        after = panel.close[sid].loc[panel.close.index.astype(str) >= d].dropna()
        if len(after):
            rows.append({"stock_id": sid, "delisted_on": d, "priced_days_on_or_after": int(len(after)),
                         "first_priced_on_or_after": str(after.index[0]), "last_priced": str(after.index[-1])})
    return rows


def f2_report(panel: Panel, cfg: StrategyConfig) -> dict:
    new = Features(panel, universe_top_n=cfg.universe_top_n, ma_traded_days=R5_FIXES.ma_traded_days)
    old = Features(panel, universe_top_n=cfg.universe_top_n, ma_traded_days=LEGACY_FIXES.ma_traded_days)
    legacy = Context(panel, cfg, LEGACY_FIXES)
    out: dict = {"zero_volume_stock_days": int((panel.volume[panel.stocks()] == 0).sum().sum())}
    for pid in PORTFOLIOS:
        _, _, trades = _run(legacy, pid)
        rows = []
        for h in holdings(trades):
            sid = h["stock_id"]
            if sid not in new.c.columns:
                continue
            seg = slice(h["entry"], h["exit"])
            for n in sorted({p.trail_ma for p in cfg.patterns.values()} | {200}):
                gap = int((old.ma(n)[sid].loc[seg].isna() & new.ma(n)[sid].loc[seg].notna()).sum())
                if gap:
                    rows.append({**h, "ma": n, "days_old_ma_missing": gap})
        out[pid] = sorted(rows, key=lambda r: -r["days_old_ma_missing"])
    for name, p in cfg.patterns.items():
        from twswing.analysis.patterns import signals  # noqa: PLC0415
        a, b = signals(new, p).entry, signals(old, p).entry
        out[f"entry_cells_{name}"] = {"new": int(a.sum().sum()), "old": int(b.sum().sum()),
                                      "only_new": int((a & ~b).sum().sum()), "only_old": int((b & ~a).sum().sum())}
    return out


def f5_report(panel: Panel, cfg: StrategyConfig, with_actions: set[str]) -> dict:
    """with_actions：資料庫裡有除權息或減資資料的股票（分割、面額變更是全市場抓的，不算；見 ACTION_KINDS_FOR_F5）。"""
    legacy = Context(panel, cfg, LEGACY_FIXES)
    out = {}
    for pid in PORTFOLIOS:
        _, _, trades = _run(legacy, pid)
        rows = []
        for h in holdings(trades):
            sid = h["stock_id"]
            if sid in with_actions or sid not in panel.close.columns:
                continue
            seg = panel.close[sid].loc[h["entry"]:h["exit"]]
            op = panel.open[sid].loc[h["entry"]:h["exit"]]
            prev = panel.close[sid].ffill().shift(1).loc[h["entry"]:h["exit"]]
            lim = pd.Series([limit_pct(str(d)) + LIMIT_MARGIN for d in op.index], index=op.index)
            jump = op.index[((op / prev - 1).abs() > lim).fillna(False).to_numpy()]
            runs, longest = 0, 0
            for v in seg.isna().to_numpy():
                runs = runs + 1 if v else 0
                longest = max(longest, runs)
            if len(jump) or longest >= HALT_DAYS:
                rows.append({**h, "jumps_beyond_limit": [str(d) for d in jump], "longest_halt_days": longest})
        out[pid] = rows
    return out


def odd_lot_report(panel: Panel, cfg: StrategyConfig) -> dict:
    """每筆買進的實際零股比例分布（修正後的引擎、引擎預設成本）。"""
    ctx = Context(panel, cfg, R5_FIXES)
    out = {}
    for pid in PORTFOLIOS:
        engines, _, trades = _run(ctx, pid)
        book = engines[0].book
        rows = {"before": [], "after": []}
        for t in trades:
            if t.side != "buy" or t.sid.startswith("00"):
                continue
            i = book.index[t.date]
            f = book.real_factor(i, t.sid)
            real = int(round(t.shares / f)) if f != 1.0 else t.shares
            if real <= 0:
                continue
            rows["before" if t.date < INTRADAY_ODD_LOT_FROM else "after"].append((real % 1000) / real)
        out[pid] = {}
        for k, v in rows.items():
            a = np.array(v)
            out[pid][k] = {"buys": len(a)} if not len(a) else {
                "buys": len(a), "all_odd": round(float((a >= 1 - 1e-12).mean()), 3),
                "median": round(float(np.median(a)), 3), "p25": round(float(np.percentile(a, 25)), 3),
                "p75": round(float(np.percentile(a, 75)), 3), "mean": round(float(a.mean()), 3)}
    return out


def actions_stocks(conn) -> set[str]:
    """有股利或減資資料的股票（F5 用）。"""
    marks = ",".join("?" * len(ACTION_KINDS_FOR_F5))
    sql = f"SELECT DISTINCT stock_id FROM corporate_actions WHERE kind IN ({marks})"
    return {str(r[0]) for r in conn.execute(sql, ACTION_KINDS_FOR_F5)}


def disposition_tables(db_path: str | None) -> dict:
    if not db_path:
        return {"tables": [], "note": "沒有資料庫"}
    conn = sqlite3.connect(db_path)
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    conn.close()
    hit = [n for n in names if any(k in n.lower() for k in ("dispos", "attention", "punish", "warning", "notice"))]
    return {"tables": hit, "note": "有表就要人看欄位再寫統計；沒有就照舊列為已知偏差（known_biases）" if hit else
            "資料庫沒有處置股、注意股的表：照舊列為已知偏差"}


def check_no_performance(obj, path: str = "") -> None:
    """輸出不能有績效欄位（診斷不看績效）。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k) in FORBIDDEN:
                raise ValueError(f"診斷輸出不能有績效欄位：{path}/{k}")
            check_no_performance(v, f"{path}/{k}")
    elif isinstance(obj, list):
        for x in obj:
            check_no_performance(x, path)


def diagnostics(panel: Panel, cfg: StrategyConfig, with_actions: set[str], db_path: str | None = None) -> dict:
    out = {"data_through": str(panel.dates[-1]), "f1": f1_report(panel, cfg), "f2": f2_report(panel, cfg),
           "f5": f5_report(panel, cfg, with_actions), "odd_lot": odd_lot_report(panel, cfg),
           "disposition": disposition_tables(db_path),
           "engine_fixes": {"legacy": LEGACY_FIXES.to_dict(), "fixed": R5_FIXES.to_dict()},
           "note": "只看卡住、缺資料、零股比例，不算績效；跑完再照登記跑 r5_recheck"}
    check_no_performance(out)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="第五輪：1 月重跑前的診斷（不算績效）")
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=str(OUT_PATH))
    ap.add_argument("--config", default=str(bt.CONFIG_PATH))
    args = ap.parse_args(argv)
    panel = bt.load_sqlite(args.db)
    conn = sqlite3.connect(args.db)
    with_actions = actions_stocks(conn)
    conn.close()
    out = diagnostics(panel, StrategyConfig.load(args.config), with_actions, args.db)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    print(f"診斷寫到 {args.out}（不含績效）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
