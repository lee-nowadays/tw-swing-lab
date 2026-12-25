"""台股的錢怎麼分：幾種配法的回測，加上「照網站教的掛單方式」會不會差很多。

    PYTHONPATH=src python3 -m twswing.research.allocations   # 寫 results/allocations.json 和 frontend/src/plans.json
    PYTHONPATH=src python3 -m twswing.research.allocations --db data/twswing.sqlite   # CSV 之後的日子從完整資料庫接上

只用大盤資料（data/market：加權指數、0050、00631L，還原價含息），成本和 sim/engine.py 一樣。
配法（網站「我的錢」可以選）：
- half：一半跟 ETF 規則（00631L／0050 互換），一半一直拿 0050，每年 1 月第一個交易日調回一半一半。
- seventy：七成跟規則、三成 0050，每年 1 月調回（第三輪拿掉了它的模擬帳戶；這裡的數字留成核心加衛星旁的對照線，「我的錢」的配法選項沒動）。
- all：全部跟規則。
- stocks：原本的做法，七成跟規則、最多 5 檔個股（這裡沒有個股資料，數字從 results/backtest.json 讀）。
- hold0050：一直拿 0050，當對照。

掛單方式（fill_rule_curve）：規則換檔的隔天，開盤把舊的賣掉；新的掛限價「訊號那天收盤價 ×(1+cap)」，
當天盤中最低價碰到就成交（開盤就比限價低，用開盤價成交）；當天沒成交，再隔一天開盤直接買。
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
from pathlib import Path

import pandas as pd

from twswing.analysis.etf import EtfRule, EtfStrategy, rule_id, target_assets
from twswing.analysis.panel import Panel, build_panel
from twswing.research.backtest import (
    IS_END, IS_START, OOS_START, check_etf_days, load_market_csv, load_market_only,
)
from twswing.sim.engine import R5_FIXES, Book, Costs, Engine, Fixes, State
from twswing.sim.portfolios import CONFIG_PATH, _run_rebalanced

ROOT = Path(__file__).resolve().parents[3]
RESULTS_PATH = ROOT / "results" / "allocations.json"
FRONT_PATH = ROOT / "frontend" / "src" / "plans.json"
BACKTEST_PATH = ROOT / "results" / "backtest.json"
CAP = 500_000
DROP_FROM = "2026-09-01"  # 今年秋天那一波大跌，單獨列出來

PLANS = {
    "half": {"name": "一半 0050、一半照規則", "parts": [(0.5, "rule"), (0.5, "0050")], "rebalance": True},
    "seventy": {"name": "七成照規則、三成 0050", "parts": [(0.7, "rule"), (0.3, "0050")], "rebalance": True},
    "all": {"name": "全部照規則", "parts": [(1.0, "rule")], "rebalance": False},
    "hold0050": {"name": "一直拿 0050", "parts": [(1.0, "0050")], "rebalance": False},
}


def load_market_with(db: str) -> Panel:
    """data/market 的 CSV，加上完整資料庫裡比 CSV 新的日子（CSV 停在 2026-12-16）。
    以前的日子一律用 CSV：它從 2014 年開始，2015 年初的 200 日線才算得出來，數字也才跟原本的接得上。"""
    prices, actions = load_market_csv()
    last = prices.groupby("stock_id")["date"].max()
    marks = ",".join("?" * len(last))
    conn = sqlite3.connect(db)
    try:
        for name, cols in (("prices", list(prices.columns)), ("corporate_actions", list(actions.columns))):
            new = pd.read_sql_query(f"SELECT {','.join(cols)} FROM {name} WHERE stock_id IN ({marks})", conn,
                                    params=tuple(last.index))
            new = new[new["date"] > new["stock_id"].map(last)]
            if name == "prices":
                prices = pd.concat([prices, new], ignore_index=True)
            else:
                actions = pd.concat([actions, new], ignore_index=True)
    finally:
        conn.close()
    panel = build_panel(prices, actions)
    check_etf_days(panel)
    return panel


def load_rule() -> EtfRule:
    return EtfRule(**json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["etf_rule"])


def plan_curve(panel: Panel, rule: EtfRule, parts, rebalance: bool, start: str = IS_START,
               fixes: Fixes | None = None) -> pd.Series:
    book = Book(panel)
    tg = target_assets(rule, panel.market)
    strats = {"rule": lambda: EtfStrategy(tg), "0050": lambda: EtfStrategy(pd.Series("0050", index=panel.dates))}
    engs = [Engine(book, strats[k](), fixes=fixes, hold_buy_when_sell_blocked=True)
            for _, k in parts]  # 跟模擬帳戶一樣，見 Engine
    ws = [w for w, _ in parts]
    states = [State(cash=CAP * w, equity=CAP * w) for w in ws]
    if rebalance and len(engs) > 1:
        curve, _ = _run_rebalanced(engs, ws, states, start, None)
    else:
        cs = [pd.Series(dict(e.run(s, start, None)[0]), dtype=float) for e, s in zip(engs, states)]
        curve = pd.concat(cs, axis=1).ffill().sum(axis=1)
    curve.index = pd.to_datetime(curve.index)
    return curve


def fill_rule_curve(panel: Panel, targets: pd.Series, cap: float = 0.02, costs: Costs | None = None,
                    capital: float = CAP) -> tuple[pd.Series, list[int]]:
    """全部跟規則，但照網站教的掛單方式成交。回傳淨值和每次換檔晚了幾天才買到（0 = 隔天就買到）。"""
    c = costs or Costs()
    dates = list(panel.dates)
    O, L, C = panel.open, panel.low, panel.close.ffill()
    cash, held, sh = float(capital), None, 0
    want, limit, since, tries = None, None, 0, 0
    curve, late = [], []

    fee = c.commission

    for i, d in enumerate(dates):
        if want is not None:
            if held is not None and held != want:
                op = O[held].iloc[i]
                if not math.isnan(op):
                    v = sh * op * (1 - c.slippage)
                    cash += v - fee(v) - c.tax(held, v)
                    held, sh = None, 0
            if held is None:
                op, lo = O[want].iloc[i], L[want].iloc[i]
                px = None
                if not math.isnan(op):
                    if tries >= 1:
                        px = op  # 掛了一天沒買到：再隔一天開盤直接買
                    elif op <= limit:
                        px = op
                    elif lo <= limit:
                        px = limit
                if px is not None:
                    price = px * (1 + c.slippage)
                    n = int((cash - c.min_commission) / (price * (1 + c.commission_rate * c.commission_discount)))
                    v = n * price
                    cash -= v + fee(v)
                    held, sh = want, n
                    late.append(i - since)
                    want = None
                else:
                    tries += 1
        curve.append(cash + (sh * C[held].iloc[i] if held else 0.0))
        t = targets.iloc[i]
        if t and held != t and want != t:
            want, limit, since, tries = t, C[t].iloc[i] * (1 + cap), i + 1, 0
    s = pd.Series(curve, index=pd.to_datetime(dates))
    return s.loc[IS_START:], late


def _cagr_dd(s: pd.Series) -> dict:
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    return {"cagr": round(float((s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1), 4),
            "max_drawdown": round(float((s / s.cummax() - 1).min()), 4)}


def _underwater(s: pd.Series) -> int:
    peak_day, longest = s.index[0], 0
    top = s.iloc[0]
    for d, v in s.items():
        if v >= top:
            top, peak_day = v, d
        else:
            longest = max(longest, (d - peak_day).days)
    return longest


def worst_windows(s: pd.Series, months=(3, 6, 12)) -> dict:
    """最慘的連續 N 個月（任何起點，不限日曆年）：{"3": {"return", "start", "end"}, ...}。
    12/23 審查：只看日曆年的「最慘一年」會漏掉跨年或年中的大跌（例如 2026 年 10～12 月）。"""
    import numpy as np  # noqa: PLC0415

    out = {}
    idx = s.index
    monthly = len(idx) > 2 and (idx[1:] - idx[:-1]).median().days > 20
    for n in months:
        starts = idx - pd.DateOffset(months=n)
        if monthly:  # 月底序列：往回 N 個月要對到那個月的月底，不然會多退一個月（審查 12/23）
            starts = starts + pd.offsets.MonthEnd(0)
        pos = np.searchsorted(idx.values, starts.values, side="right") - 1
        ok = pos >= 0
        if not ok.any():
            continue
        base = s.values[np.clip(pos, 0, None)]
        ret = np.where(ok, s.values / base - 1, np.inf)
        i = int(np.argmin(ret))
        out[str(n)] = {"return": round(float(ret[i]), 4), "start": str(idx[pos[i]].date()), "end": str(idx[i].date())}
    return out


def describe(s: pd.Series) -> dict:
    ye = s.groupby(s.index.year).last()
    prev = pd.concat([pd.Series([s.iloc[0]], index=[ye.index[0] - 1]), ye]).shift(1).iloc[1:]
    years = (ye / prev - 1).round(4)
    recent = s.loc[DROP_FROM:]
    out = {
        "in_sample": _cagr_dd(s.loc[IS_START:IS_END]),
        "out_of_sample": _cagr_dd(s.loc[OOS_START:]),
        "all": _cagr_dd(s),
        "worst_year": {"year": int(years.idxmin()), "return": float(years.min())},
        "worst_windows": worst_windows(s),
        "longest_underwater_days": _underwater(s),
        "recent_drop": None,
        "years": {str(k): float(v) for k, v in years.items()},
    }
    if len(recent):
        dd = recent / s.cummax().loc[DROP_FROM:] - 1
        low = dd.idxmin()
        peak = s.loc[:low].idxmax()
        out["recent_drop"] = round(float(dd.min()), 4)
        out["recent_drop_dates"] = [str(peak.date()), str(low.date())]
    out["data_through"] = str(s.index[-1].date())
    return out


def stocks_plan() -> dict | None:
    """原本的做法（七成跟規則＋個股）：沒有個股資料，從完整回測的結果讀（月資料，跌幅會略少算）。"""
    try:
        bt = json.loads(BACKTEST_PATH.read_text(encoding="utf-8"))
        p = next(x for x in bt["portfolios"] if x["id"] == "core_satellite")
    except (OSError, StopIteration, KeyError, ValueError):
        return None
    m = pd.Series({pd.Timestamp(k + "-01") + pd.offsets.MonthEnd(0): v for k, v in p["monthly"]}, dtype=float)
    d = describe(m)
    for k in ("in_sample", "out_of_sample", "all"):
        if p.get(k):
            d[k] = {"cagr": p[k]["cagr"], "max_drawdown": p[k]["max_drawdown"]}
    if d.get("recent_drop_dates"):
        d["recent_drop_dates"] = [x[:7] for x in d["recent_drop_dates"]]  # 月資料，只到月份
    for w in (d.get("worst_windows") or {}).values():
        w["start"], w["end"] = w["start"][:7], w["end"][:7]
    if bt.get("data_through"):
        d["data_through"] = bt["data_through"]
    d["note"] = "個股資料在完整回測裡，這裡讀它的結果；一年內最大跌幅和套牢時間用月資料算，會略少算。"
    return d


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="配法比較")
    ap.add_argument("--db", help="完整資料庫 data/twswing.sqlite：CSV 之後的日子從這裡接上（不給就只用 CSV）")
    ap.add_argument("--corrected", action="store_true", help="用修正後的算法，和 backtest --corrected 一起用（1 月重新驗證）")
    args = ap.parse_args(argv)
    fixes = R5_FIXES if args.corrected else None
    panel = load_market_with(args.db) if args.db else load_market_only()
    rule = load_rule()
    plans = {}
    for pid, p in PLANS.items():
        plans[pid] = {"name": p["name"], **describe(plan_curve(panel, rule, p["parts"], p["rebalance"], IS_START, fixes))}
    sp = stocks_plan()
    if sp:
        plans["stocks"] = {"name": "七成照規則＋個股（實驗）", **sp}
    targets = target_assets(rule, panel.market)
    fills = {}
    for cap in (0.0, 0.01, 0.02):
        s, late = fill_rule_curve(panel, targets, cap)
        fills[f"{cap:.2f}"] = {**_cagr_dd(s), "switches": len(late), "late_days_max": max(late or [0]),
                               "filled_next_day": sum(x == 0 for x in late)}
    out = {"rule": rule.to_dict(), "rule_id": rule_id(rule.to_dict()), "plans": plans, "fill_rule": fills,
           "fill_note": "隔天開盤賣舊的；新的掛限價＝訊號收盤價×(1+cap)，當天沒買到就再隔一天開盤直接買。"}
    RESULTS_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    keep = ("name", "all", "out_of_sample", "worst_year", "worst_windows", "longest_underwater_days", "recent_drop",
            "recent_drop_dates", "data_through")
    front = {"rule_id": out["rule_id"], "plans": {k: {f: v.get(f) for f in keep} for k, v in plans.items()},
             "fill_rule": fills.get("0.02")}
    FRONT_PATH.write_text(json.dumps(front, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for k, v in plans.items():
        print(k, v["all"], v["worst_year"], v["longest_underwater_days"], v["recent_drop"])
    print(json.dumps(fills, indent=1))


if __name__ == "__main__":
    main()
