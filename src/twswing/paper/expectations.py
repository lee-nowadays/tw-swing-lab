"""D3 前瞻模擬的「正常範圍」：從任何一天開始跑 D3，經過 n 個交易日後的報酬與最大回撤分布。

前瞻模擬在 2026-10-16 從空手開始，當天加權指數在 40 日均線之上（隔天就買進第 1 份）。回測也以每一個
同樣狀態的交易日為起點、從空手開始各跑一次，每個起點最多跑 HORIZON 個交易日。
D3 規則已經凍結，這份表只用來描述「正常的波動有多大」，不用來調整參數，因此使用 2015 年以來的全部資料。
起點互相重疊，樣本並不獨立，分位數只能當作大略的參考。

    python -m twswing.paper.expectations                 # 需要本機資料庫，結果寫到 paper/d3_expectations.csv
    python -m twswing.paper.expectations --strategy D6   # 候選 D6，寫到 paper/d6_expectations.csv
    python -m twswing.paper.expectations --strategy D10 --db data/market.sqlite   # D10 的起點是月線在季線之上的日子
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.backtest.etf import Bars, LeveragedRules, load_bars, run_leveraged, trend_line
from twswing.config import Config
from twswing.indicators import sma

HORIZON = 250  # 約一年
QUANTILES = (5, 10, 25, 50, 75, 90, 95)
EXPECTATIONS_PATH = Path("paper/d3_expectations.csv")


def window_paths(
    etf: Bars, index_close: pd.Series, rules: LeveragedRules, cfg: Config, starts: list[str], horizon: int
) -> tuple[np.ndarray, np.ndarray]:
    """每個起點跑 horizon 個交易日，回傳（累積報酬、至今最大回撤）兩個「起點 × 天數」矩陣。第 0 天為起點，資料不足的部分為 NaN。"""
    dates = etf.close.index
    rets = np.full((len(starts), horizon + 1), np.nan)
    mdds = np.full_like(rets, np.nan)
    for k, start in enumerate(starts):
        i = dates.get_loc(start)
        end = dates[min(i + horizon, len(dates) - 1)]
        eq = run_leveraged(etf, index_close, rules, cfg, start, end).equity.to_numpy()
        eq = eq / eq[0]
        rets[k, : len(eq)] = eq - 1
        mdds[k, : len(eq)] = np.minimum.accumulate(eq / np.maximum.accumulate(eq) - 1)
    return rets, mdds


def build_table(rets: np.ndarray, mdds: np.ndarray) -> pd.DataFrame:
    rows = []
    for n in range(1, rets.shape[1]):
        ok = ~np.isnan(rets[:, n])
        row = {"days": n, "samples": int(ok.sum())}
        for q in QUANTILES:
            row[f"ret_p{q}"] = float(np.quantile(rets[ok, n], q / 100))
        for q in QUANTILES:
            row[f"mdd_p{q}"] = float(np.quantile(mdds[ok, n], q / 100))
        rows.append(row)
    return pd.DataFrame(rows).round(4)


def load_expectations(path: Path = EXPECTATIONS_PATH) -> pd.DataFrame | None:
    return pd.read_csv(path) if path.exists() else None


def judge(table: pd.DataFrame, days: int, ret: float, mdd: float) -> dict:
    """和回測中同樣天數的結果比較。八成的情況落在 p10～p90 之間，超出就標示出來。"""
    row = table[table["days"] == max(1, min(days, int(table["days"].max())))].iloc[0]
    return {
        "days": days,
        "ret_low": float(row["ret_p10"]), "ret_mid": float(row["ret_p50"]), "ret_high": float(row["ret_p90"]),
        "mdd_low": float(row["mdd_p10"]), "mdd_mid": float(row["mdd_p50"]),
        "ret_status": "low" if ret < row["ret_p10"] else "high" if ret > row["ret_p90"] else "normal",
        "mdd_status": "low" if mdd < row["mdd_p10"] else "normal",
    }


def main(argv: list[str] | None = None) -> None:
    from twswing.backtest.run import LEVERAGED, etf_config
    from twswing.data.store import Store

    parser = argparse.ArgumentParser(description="計算 D3 前瞻模擬的正常範圍")
    parser.add_argument("--db", default="data/twswing.sqlite")
    parser.add_argument("--strategy", default="D3")
    parser.add_argument("--output", help="預設為 paper/<策略>_expectations.csv")
    args = parser.parse_args(argv)

    cfg = Config()
    store = Store(args.db)
    end = store.trading_days(cfg.backtest.in_sample_start, "9999-12-31").iloc[-1]
    index = load_bars(store, "TAIEX", cfg.backtest.in_sample_start, end)
    etf = load_bars(store, "00631L", cfg.backtest.in_sample_start, end)
    dates = index.close.index
    # 與回測相同：加權指數累積滿 60 日後才開始
    first = dates[(index.close.notna().cumsum() >= cfg.risk.market_ma_days).to_numpy()][0]
    _, rules = LEVERAGED[args.strategy]
    output = args.output or f"paper/{args.strategy.lower()}_expectations.csv"
    above = trend_line(index.close, rules) > sma(index.close.to_frame(), rules.ma_days).iloc[:, 0]
    starts = [d for d in dates if first <= d < end and above[d]]
    line = f"{rules.fast_ma} 日均線" if rules.fast_ma else "加權指數"
    print(f"從 {len(starts)} 個起點（{line}在 {rules.ma_days} 日均線之上）各跑 {HORIZON} 個交易日（{first}～{end}）…", flush=True)
    table = build_table(*window_paths(etf, index.close, rules, etf_config(cfg), starts, HORIZON))
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(output, index=False)
    for n in (5, 20, 60, 120, 250):
        r = table[table["days"] == n].iloc[0]
        print(f"{n:>3} 天：報酬 p10 {r['ret_p10']:+.1%}／中位數 {r['ret_p50']:+.1%}／p90 {r['ret_p90']:+.1%}，"
              f"最大回撤 p10 {r['mdd_p10']:.1%}／中位數 {r['mdd_p50']:.1%}（{int(r['samples'])} 個起點）")
    print(f"寫入 {output}")


if __name__ == "__main__":
    main()
