"""wt-r4us（commit b3af948）src/twswing/research/r4_u1.py 的 exposure_sim、_rf_before 逐字複製，只拿來在同一份合成資料上
和 forward_replay.exposure_replay 對照（A-review3 6.2 A）。不改 wt-r4us。
tests/test_forward_replay.py 另有一個測試用 AST 核對這裡和 wt-r4us 原檔一字不差（那邊不存在就略過）。

原檔 sha256：3d2ea0a6805a096ebc22ffc7046caf807f4b59acadb1c5d024cd6c3557a1c63a
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

SOURCE_COMMIT = "b3af948653dc83ac05689b26517b5e7d3b944a3b"
SOURCE_PATH = "/home/claude/wt-r4us/src/twswing/research/r4_u1.py"


class Market:
    """r4_u1.Market 的最小替身：exposure_sim 只用 cal、idx、o、c、div、last_on_or_before。"""

    def __init__(self, px: dict[str, pd.DataFrame], cal: list[str]):
        self.cal = list(cal)
        self.idx = {d: i for i, d in enumerate(self.cal)}
        self.o, self.c, self.div = {}, {}, {}
        for t, df in px.items():
            r = df.reindex(self.cal)
            self.o[t] = r["open"].to_numpy(float)
            self.c[t] = r["close"].to_numpy(float)
            self.div[t] = r["dividend"].fillna(0).to_numpy(float)

    def last_on_or_before(self, d: str) -> int:
        i = int(np.searchsorted(np.array(self.cal), d, side="right")) - 1
        if i < 0:
            raise ValueError(f"{d} 之前沒有交易日")
        return i


def exposure_sim(mkt: Market, asset: str, exposure: pd.Series, rf_y: pd.Series, start: str, end: str | None,
                 capital: float, cost: float, div_tax: float, cash_share: float, pf_end: str | None = None) -> dict:
    """t 收盤決定的部位比例，t+1 開盤調整（只在比例改變時）；空手現金以 rf×cash_share 計息；可分割單位、不套限價。
    交易＝部位從 0 變正到回 0；pnls 是 pf_end（含）以前賣完的筆加上 pf_end 收盤還沒賣的那筆照收盤估值。"""
    cal = mkt.cal
    i0 = mkt.idx[start]
    i_end = mkt.idx[end] if end else len(cal) - 1
    i_pf = mkt.last_on_or_before(pf_end) if pf_end else i_end
    ex = exposure.reindex(cal).fillna(0.0).to_numpy()
    u, cash, level = 0.0, capital, 0.0
    curve = {cal[i0]: capital}
    trades, cur, pf_open = [], None, None
    for i in range(i0 + 1, i_end + 1):
        o, c, dv = float(mkt.o[asset][i]), float(mkt.c[asset][i]), float(mkt.div[asset][i])
        y = _rf_before(rf_y, cal[i])
        days = (date.fromisoformat(cal[i]) - date.fromisoformat(cal[i - 1])).days
        if u > 0 and dv > 0:
            net = u * dv * (1 - div_tax)
            cash += net
            cur["flows"] += net
        want = float(ex[i - 1])
        val = u * o + cash
        if np.isfinite(o) and val > 0 and want != level:  # 只在部位比例改變時調整（不追漂移）
            level = want
            new_u = want * val / o
            dlt = new_u - u
            fee = abs(dlt) * o * cost
            cash -= dlt * o + fee
            if u == 0 and new_u > 0:
                cur = {"buy": cal[i], "flows": 0.0}
            cur["flows"] += -(dlt * o + fee)
            u = new_u
            if want == 0:
                u = 0.0
                cur["sell"] = cal[i]
                trades.append(cur)
                cur = None
        if np.isfinite(y):
            cash *= (1 + cash_share * y / 100) ** (days / 365)
        curve[cal[i]] = u * c + cash
        if i == i_pf and cur is not None:
            pf_open = cur["flows"] + u * c
    pnls = [t["flows"] for t in trades if t["sell"] <= cal[i_pf]] + ([pf_open] if pf_open is not None else [])
    return {"curve": pd.Series(curve, dtype=float), "trades": trades, "pnls": pnls}


# ================================================================ 指標

def _rf_before(rf_y: pd.Series, d: str) -> float:
    """日期 < d 的最新殖利率（%）。"""
    i = int(np.searchsorted(rf_y.index.to_numpy(), d, side="left")) - 1
    return float(rf_y.iloc[i]) if i >= 0 else float("nan")


