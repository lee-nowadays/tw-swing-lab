"""核心 ETF：一次買足 vs 分 4 週買，對每一個可能的開始日比較。

    PYTHONPATH=src python3 -m twswing.research.staging            # 寫到 results/staging.json

模擬的是「台股本金的七成」這一塊（核心 ETF），照網站今天頁的做法：
- 一次買足：開始那天開盤買足目標金額。
- 分 4 週：開始那天買目標的 1/4，之後每次距上一次買進滿 7 個日曆天、而且（照買進成本算）
  還差目標 5% 以上，就在那天開盤再買 min(還差多少, 目標的 1/4)。還沒買的錢放現金、0 利息。
- 兩種都照 config/strategy.json 的 ETF 規則換股：前一天收盤訊號改變，隔天開盤把手上的全部賣掉、
  用賣得的錢一次買回另一檔（網站換股不分批；換股那天算作一次買進，下一批要再等 7 天）。
- 對照組：一直拿 0050（不換股），一樣比一次買足 vs 分 4 週。

價格用還原價（含息），成本用 sim/engine.py 的 Costs：手續費 0.1425%×6 折（最低 20 元）、
ETF 證交稅 0.1%（賣出）、滑價 0.1%。開始日是每一個交易日（重疊的視窗，不是獨立樣本）。
淨值是持有部位照收盤價估值 + 現金（期末不扣假想的賣出成本，兩種做法一樣）。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.analysis.etf import EtfRule, target_assets
from twswing.analysis.panel import Panel, build_panel
from twswing.sim.engine import Costs

ROOT = Path(__file__).resolve().parents[3]
RESULTS_PATH = ROOT / "results" / "staging.json"
CONFIG_PATH = ROOT / "config" / "strategy.json"
MARKET_DIR = ROOT / "data" / "market"

TICKERS = ("0050", "00631L")
HORIZONS = {"1m": pd.DateOffset(months=1), "6m": pd.DateOffset(months=6),
            "1y": pd.DateOffset(years=1), "3y": pd.DateOffset(years=3)}
BATCHES = 4
GAP_DAYS = 7
DONE_TOL = 0.05  # 網站：還差不到目標 5% 就當作買足


# ---------- 資料 ----------

def load_panel() -> Panel:
    prices = pd.read_csv(MARKET_DIR / "prices.csv", dtype={"stock_id": str})
    actions = pd.read_csv(MARKET_DIR / "corporate_actions.csv", dtype={"stock_id": str})
    return build_panel(prices, actions)


def load_rule(path: Path = CONFIG_PATH) -> EtfRule:
    return EtfRule(**json.loads(path.read_text(encoding="utf-8"))["etf_rule"])


class Market:
    """numpy 版的開盤／收盤價，欄位順序 = TICKERS。"""

    def __init__(self, panel: Panel):
        self.dates = pd.to_datetime(pd.Index([str(d) for d in panel.dates]))
        self.day = self.dates.values.astype("datetime64[D]")
        self.open = panel.open.reindex(columns=list(TICKERS)).to_numpy(float)
        self.close = panel.close.reindex(columns=list(TICKERS)).ffill().to_numpy(float)
        self.n = len(self.dates)


# ---------- 單一開始日的模擬 ----------

def simulate(mk: Market, tgt: np.ndarray, start: int, stop: int, goal: float, staged: bool,
             costs: Costs = Costs()) -> np.ndarray:
    """從 start 開盤開始、到 stop（含）收盤為止，回傳每天收盤時這一塊的淨值（持股 + 現金）。

    tgt[i] = 第 i 天收盤後規則要拿的那一檔（欄位編號），第 d 天開盤照 tgt[d-1] 做。
    """
    cash, shares, held, cost = goal, 0, -1, 0.0
    slip = costs.slippage
    disc_rate = costs.commission_rate * costs.commission_discount
    last_buy = None  # np.datetime64
    snaps: list[tuple[int, float, int, int]] = []  # (day, cash, shares, held)

    def buy(d: int, col: int, amount: float) -> tuple[int, float]:
        px = mk.open[d, col] * (1 + slip)
        sh = int(amount / (px * (1 + disc_rate)))
        while sh > 0 and sh * px + costs.commission(sh * px) > amount + 1e-9:
            sh -= 1
        if sh <= 0:
            return 0, 0.0
        spent = sh * px + costs.commission(sh * px)
        return sh, spent

    def sell(d: int, col: int, sh: int) -> float:
        value = sh * mk.open[d, col] * (1 - slip)
        return value - costs.commission(value) - costs.tax(TICKERS[col], value)

    # 換股日：規則改變的隔天
    change = np.flatnonzero(tgt[1:] != tgt[:-1]) + 2  # tgt[d-1] != tgt[d-2]
    d = start
    while d <= stop:
        want = int(tgt[d - 1])
        if np.isnan(mk.open[d, want]) or (held >= 0 and np.isnan(mk.open[d, held])):
            d += 1  # 沒成交的日子，順延
            continue
        acted = False
        if shares > 0 and held != want:
            proceeds = sell(d, held, shares)
            shares, spent = buy(d, want, proceeds)
            cash += proceeds - spent
            held, cost, last_buy, acted = want, spent, mk.day[d], True
        gap = goal - cost
        due = last_buy is None or mk.day[d] >= last_buy + np.timedelta64(GAP_DAYS, "D")
        if gap >= goal * DONE_TOL and due:
            amount = min(gap, goal / BATCHES) if staged else gap
            amount = min(amount, cash)
            sh, spent = buy(d, want, amount)
            if sh > 0:
                if held != want:
                    held = want
                shares += sh
                cash -= spent
                cost += spent
                last_buy, acted = mk.day[d], True
        if acted or not snaps:
            snaps.append((d, cash, shares, held))
        # 下一個可能要動作的日子
        nxt = stop + 1
        k = np.searchsorted(change, d, side="right")
        if k < len(change):
            nxt = min(nxt, int(change[k]))
        if goal - cost >= goal * DONE_TOL:
            due_day = (last_buy + np.timedelta64(GAP_DAYS, "D")) if last_buy is not None else mk.day[d + 1 if d + 1 < mk.n else d]
            nxt = min(nxt, max(d + 1, int(np.searchsorted(mk.day, due_day))))
        d = nxt

    values = np.empty(stop - start + 1)
    bounds = [s[0] for s in snaps] + [stop + 1]
    values[: bounds[0] - start] = goal
    for (day, c, sh, h), end in zip(snaps, bounds[1:]):
        seg = slice(day - start, end - start)
        values[seg] = c + (sh * mk.close[day:end, h] if sh > 0 else 0.0)
    return values


def path_stats(values: np.ndarray, goal: float) -> tuple[float, float, float]:
    """(期末報酬, 期間最大跌幅（從高點）, 期間最低點相對本金)。"""
    v = np.concatenate([[goal], values])
    dd = (v / np.maximum.accumulate(v) - 1).min()
    return float(v[-1] / goal - 1), float(dd), float(v.min() / goal - 1)


# ---------- 對每個開始日跑 ----------

def horizon_ends(mk: Market, start: int) -> dict[str, int | None]:
    out = {}
    for key, off in HORIZONS.items():
        end_date = mk.dates[start] + off
        if end_date > mk.dates[-1]:
            out[key] = None
            continue
        out[key] = int(np.searchsorted(mk.dates, end_date, side="right")) - 1
    return out


def run_all(mk: Market, tgt: np.ndarray, first: int, goal: float, costs: Costs = Costs()) -> pd.DataFrame:
    rows = []
    for s in range(first, mk.n):
        ends = horizon_ends(mk, s)
        last = mk.n - 1 if ends["3y"] is None else ends["3y"]
        paths = {m: simulate(mk, tgt, s, last, goal, staged=(m == "staged"), costs=costs) for m in ("lump", "staged")}
        for key, e in list(ends.items()) + [("to_date", mk.n - 1 if ends["3y"] is None else None)]:
            if e is None:
                continue
            row = {"start": str(mk.dates[s].date()), "horizon": key, "end": str(mk.dates[e].date()),
                   "start_target": TICKERS[int(tgt[s - 1])]}
            for m, p in paths.items():
                r, dd, low = path_stats(p[: e - s + 1], goal)
                row.update({f"{m}_ret": r, f"{m}_mdd": dd, f"{m}_low": low})
            rows.append(row)
    return pd.DataFrame(rows)


# ---------- 摘要 ----------

def r4(x) -> float:
    return round(float(x), 4)


def summarize(df: pd.DataFrame) -> dict:
    out = {}
    for h in HORIZONS:
        g = df[df["horizon"] == h]
        if g.empty:
            continue
        diff = g["staged_ret"] - g["lump_ret"]
        worst_l = g.loc[g["lump_ret"].idxmin()]
        worst_s = g.loc[g["staged_ret"].idxmin()]
        out[h] = {
            "starts": int(len(g)),
            "first_start": g["start"].min(), "last_start": g["start"].max(),
            "staged_beats_lump": r4((diff > 0).mean()),
            "diff_mean": r4(diff.mean()), "diff_median": r4(diff.median()),
            "diff_p5": r4(diff.quantile(0.05)), "diff_p95": r4(diff.quantile(0.95)),
            "lump_ret_mean": r4(g["lump_ret"].mean()), "staged_ret_mean": r4(g["staged_ret"].mean()),
            "lump_ret_median": r4(g["lump_ret"].median()), "staged_ret_median": r4(g["staged_ret"].median()),
            "lump_worst": {"ret": r4(worst_l["lump_ret"]), "start": worst_l["start"], "staged_ret_same_start": r4(worst_l["staged_ret"])},
            "staged_worst": {"ret": r4(worst_s["staged_ret"]), "start": worst_s["start"]},
            "lump_mdd_mean": r4(g["lump_mdd"].mean()), "staged_mdd_mean": r4(g["staged_mdd"].mean()),
            "lump_mdd_worst": r4(g["lump_mdd"].min()), "staged_mdd_worst": r4(g["staged_mdd"].min()),
            "lump_low_worst": r4(g["lump_low"].min()), "staged_low_worst": r4(g["staged_low"].min()),
            "staged_smaller_mdd": r4((g["staged_mdd"] > g["lump_mdd"] + 1e-9).mean()),
            "mdd_reduction_mean": r4((g["staged_mdd"] - g["lump_mdd"]).mean()),
            # 一開始就遇到大跌的那 5% 開始日（一次買足的期間最低點最深）
            "worst5pct_starts": _tail(g),
        }
    return out


def _tail(g: pd.DataFrame) -> dict:
    cut = g["lump_low"].quantile(0.05)
    t = g[g["lump_low"] <= cut]
    return {"n": int(len(t)), "lump_ret_mean": r4(t["lump_ret"].mean()), "staged_ret_mean": r4(t["staged_ret"].mean()),
            "lump_low_mean": r4(t["lump_low"].mean()), "staged_low_mean": r4(t["staged_low"].mean()),
            "staged_beats_lump": r4((t["staged_ret"] > t["lump_ret"]).mean())}


def by_start_target(df: pd.DataFrame, horizon: str = "1y") -> dict:
    g = df[df["horizon"] == horizon]
    out = {}
    for t, x in g.groupby("start_target"):
        diff = x["staged_ret"] - x["lump_ret"]
        out[t] = {"starts": int(len(x)), "staged_beats_lump": r4((diff > 0).mean()), "diff_mean": r4(diff.mean()),
                  "lump_ret_mean": r4(x["lump_ret"].mean()), "staged_ret_mean": r4(x["staged_ret"].mean())}
    return out


def case(df: pd.DataFrame, start: str, horizons=("1m", "6m", "1y", "3y", "to_date")) -> dict:
    g = df[df["start"] >= start]
    if g.empty:
        return {}
    s = g["start"].min()
    out = {"start": s}
    for h in horizons:
        x = df[(df["start"] == s) & (df["horizon"] == h)]
        if x.empty:
            continue
        x = x.iloc[0]
        out[h] = {"end": x["end"], "lump_ret": r4(x["lump_ret"]), "staged_ret": r4(x["staged_ret"]),
                  "lump_low": r4(x["lump_low"]), "staged_low": r4(x["staged_low"]),
                  "lump_mdd": r4(x["lump_mdd"]), "staged_mdd": r4(x["staged_mdd"])}
    return out


NOTABLE = ["2018-01-23", "2018-09-27", "2020-01-14", "2021-12-28", "2022-01-05", "2024-07-11",
           "2025-03-03", "2026-09-01", "2026-09-15", "2026-10-01", "2026-10-13"]


def biggest(df: pd.DataFrame, horizon: str, col: str, n: int = 3, ascending: bool = True) -> list[dict]:
    g = df[df["horizon"] == horizon].copy()
    g["diff"] = g["staged_ret"] - g["lump_ret"]
    # 同一段行情只留一個開始日（相隔 30 天以上）
    g = g.sort_values(col, ascending=ascending)
    picked: list[pd.Series] = []
    for _, r in g.iterrows():
        if all(abs((pd.Timestamp(r["start"]) - pd.Timestamp(p["start"])).days) > 30 for p in picked):
            picked.append(r)
        if len(picked) >= n:
            break
    return [{"start": p["start"], "end": p["end"], "lump_ret": r4(p["lump_ret"]), "staged_ret": r4(p["staged_ret"]),
             "lump_low": r4(p["lump_low"]), "staged_low": r4(p["staged_low"])} for p in picked]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="核心 ETF 一次買足 vs 分 4 週買")
    ap.add_argument("--capital", type=float, default=1_000_000, help="台股本金；核心 ETF = 七成")
    ap.add_argument("--out", default=str(RESULTS_PATH))
    args = ap.parse_args(argv)

    panel = load_panel()
    mk = Market(panel)
    rule = load_rule()
    col = {t: i for i, t in enumerate(TICKERS)}
    goal = args.capital * 0.7
    rule_tgt = np.array([col[t] for t in target_assets(rule, panel.market)])
    hold_tgt = np.full(mk.n, col["0050"])
    # 從 200 日均線算得出來的那天開始（之前規則還沒有訊號）
    first = int(panel.market.rolling(rule.n, min_periods=rule.n).mean().notna().to_numpy().argmax()) + 1

    result = {
        "data_through": str(mk.dates[-1].date()),
        "rule": rule.describe(),
        "assumptions": {
            "capital_tw": args.capital, "core_goal": goal, "batches": BATCHES, "gap_days": GAP_DAYS,
            "cash_interest": 0.0, "execution": "前一天收盤的訊號，隔天開盤成交；換股一次換完、算作一次買進",
            "costs": "手續費 0.1425%×0.6（最低 20 元）、ETF 證交稅 0.1%（賣出）、滑價 0.1%",
            "starts": "每一個交易日（視窗重疊，3 年期大約只有 3～4 段獨立的行情）",
            "values": "持股照還原收盤價估值 + 現金；不扣期末賣出成本",
            "ret": "期末淨值 / 目標金額 - 1；diff = 分批 - 一次買足（百分點，正 = 分批比較好）",
            "mdd": "期間從高點算的最大跌幅（含還沒買的現金）；low = 期間最低點相對目標金額",
        },
    }
    for name, tgt in (("core_rule", rule_tgt), ("hold_0050", hold_tgt)):
        df = run_all(mk, tgt, first, goal)
        result[name] = {
            "summary": summarize(df),
            "by_start_target_1y": by_start_target(df) if name == "core_rule" else None,
            "cases": [case(df, d) for d in NOTABLE],
            "staging_helped_most_1y": biggest(df, "1y", "diff", ascending=False),
            "staging_hurt_most_1y": biggest(df, "1y", "diff", ascending=True),
        }
        s = result[name]["summary"]
        for h, x in s.items():
            print(f"{name} {h}: 分批贏 {x['staged_beats_lump']:.0%}，平均差 {x['diff_mean']:+.2%}，"
                  f"中位數差 {x['diff_median']:+.2%}；最大跌幅最糟 一次 {x['lump_mdd_worst']:.0%} / 分批 {x['staged_mdd_worst']:.0%}",
                  flush=True)
    # 小本金：最低手續費 20 元的影響（只看一年期平均）
    small = run_all(mk, rule_tgt, first, 100_000 * 0.7)
    sm = small[small["horizon"] == "1y"]
    result["small_capital_100k_core_rule_1y"] = {
        "lump_ret_mean": r4(sm["lump_ret"].mean()), "staged_ret_mean": r4(sm["staged_ret"].mean()),
        "staged_beats_lump": r4((sm["staged_ret"] > sm["lump_ret"]).mean())}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"寫入 {args.out}")


if __name__ == "__main__":
    main()
