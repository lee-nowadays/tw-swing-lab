"""績效指標與 SPEC 的合格門檻檢核。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def years_between(index: pd.Index) -> float:
    return (pd.Timestamp(index[-1]) - pd.Timestamp(index[0])).days / 365.25


def max_drawdown(equity: pd.Series) -> float:
    return float((equity / equity.cummax() - 1).min())


def drawdown(equity: pd.Series) -> pd.Series:
    return equity / equity.cummax() - 1


def cagr(equity: pd.Series) -> float:
    years = years_between(equity.index)
    return float((equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1) if years > 0 else 0.0


def summarize(equity: pd.Series, trades: pd.DataFrame | None = None) -> dict:
    mdd = max_drawdown(equity)
    growth = cagr(equity)
    out = {
        "total_return": float(equity.iloc[-1] / equity.iloc[0] - 1),
        "cagr": growth,
        "max_drawdown": mdd,
        # 沒有任何回撤（例如零交易）時比值沒有意義，記為 NaN，門檻檢核一律不通過
        "return_over_drawdown": growth / abs(mdd) if mdd < 0 else np.nan,
    }
    if trades is not None:
        n = len(trades)
        wins = trades[trades["pnl"] > 0] if n else trades
        losses = trades[trades["pnl"] <= 0] if n else trades
        out.update(
            {
                "trades": n,
                "win_rate": len(wins) / n if n else np.nan,
                "avg_return": float(trades["return"].mean()) if n else np.nan,
                "avg_win": float(wins["return"].mean()) if len(wins) else np.nan,
                "avg_loss": float(losses["return"].mean()) if len(losses) else np.nan,
                "profit_factor": float(wins["pnl"].sum() / -losses["pnl"].sum()) if len(losses) and losses["pnl"].sum() < 0 else np.inf,
                "avg_holding_days": float(trades["holding_days"].mean()) if n else np.nan,
            }
        )
    return out


def benchmark_equity(close: pd.Series, index: pd.Index, initial: float) -> pd.Series:
    c = close.reindex(index).ffill().bfill()
    return c / c.iloc[0] * initial


@dataclass
class Criterion:
    name: str
    passed: bool
    detail: str


def check_criteria(
    strategy: dict, benchmarks: dict[str, dict], min_trades: int = 100, max_dd: float = 0.20
) -> list[Criterion]:
    """SPEC「合格門檻」：須全部通過。benchmarks 為 {名稱: 績效}，報酬回撤比須優於每一個。"""
    ratio = strategy["return_over_drawdown"]
    # 基準沒有回撤時比值為 NaN，視為無法超越
    bench = max(np.inf if np.isnan(m["return_over_drawdown"]) else m["return_over_drawdown"] for m in benchmarks.values())
    names = "、".join(benchmarks)
    versus = "、".join(f"{k} {m['return_over_drawdown']:.2f}" for k, m in benchmarks.items())
    return [
        Criterion(
            f"年化報酬為正，且年化報酬 ÷ 最大回撤 優於 {names}",
            # 年化報酬為負時，回撤越大比值反而越接近 0，不能直接比
            strategy["cagr"] > 0 and not np.isnan(ratio) and ratio > bench,
            f"{ratio:.2f} vs {versus}（年化 {strategy['cagr']:.1%}）",
        ),
        Criterion(
            f"最大回撤 < {max_dd:.0%}",
            abs(strategy["max_drawdown"]) < max_dd,
            f"{strategy['max_drawdown']:.1%}",
        ),
        Criterion(
            f"交易次數 ≥ {min_trades}",
            strategy.get("trades", 0) >= min_trades,
            f"{strategy.get('trades', 0)} 筆",
        ),
    ]
