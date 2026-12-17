from __future__ import annotations

import numpy as np
import pandas as pd

from twswing.sim.engine import Trade


def summarize(curve: list[tuple[str, float]] | pd.Series, trades: list[Trade] | None = None) -> dict:
    s = curve if isinstance(curve, pd.Series) else pd.Series(dict(curve), dtype=float)
    s = s.dropna()
    if len(s) < 2 or s.iloc[0] <= 0:
        return {"start": None, "end": None, "total_return": 0.0, "cagr": 0.0, "max_drawdown": 0.0}
    years = (pd.Timestamp(s.index[-1]) - pd.Timestamp(s.index[0])).days / 365.25
    total = s.iloc[-1] / s.iloc[0] - 1
    cagr = (s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1 if years > 0 and s.iloc[-1] > 0 else -1.0
    dd = (s / s.cummax() - 1).min()
    daily = s.pct_change().dropna()
    sharpe = float(daily.mean() / daily.std() * np.sqrt(250)) if daily.std() > 0 else 0.0
    out = {
        "start": str(s.index[0]),
        "end": str(s.index[-1]),
        "final": round(float(s.iloc[-1])),
        "total_return": round(float(total), 4),
        "cagr": round(float(cagr), 4),
        "max_drawdown": round(float(dd), 4),
        "sharpe": round(sharpe, 2),
    }
    if trades is not None:
        sells = [t for t in trades if t.side == "sell" and t.pnl is not None]
        wins = [t for t in sells if t.pnl > 0]
        gross_win = sum(t.pnl for t in wins)
        gross_loss = -sum(t.pnl for t in sells if t.pnl <= 0)
        out.update(
            trades=len(sells),
            win_rate=round(len(wins) / len(sells), 3) if sells else None,
            profit_factor=round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        )
    return out
