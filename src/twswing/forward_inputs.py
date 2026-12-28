"""前瞻檢查：把 R 帳本（forward_replay.Ledger）整理成判定程式（forward.py）要的輸入。純函式，不讀檔、不連網。

這個檔案不在任何鎖裡：只做整理，不做判定，也不改帳本。回測分布（forward_dist）和每天的檢查（web/forward_io）用同一份，
兩邊的「一筆交易」才會是同一種算法。

- 分割、減資：帳本裡是一筆 side＝split（股數變了、沒有買賣），forward.round_trips 只看買賣，股數會對不起來。
  這裡把分割以前的那筆買進換成分割後的股數（金額不變），分割以前的收盤也換成同一個基準。
- 未平倉估值要扣的賣出成本照登記的成本；零股加收拿不到股數，一律當成全部都是零股（多扣，較嚴）。
"""

from __future__ import annotations

from typing import Callable, Mapping, Sequence

import pandas as pd

from twswing.sim.engine import Costs


class InputError(ValueError):
    """帳本整理不成判定要的格式：停下來，不猜。"""


def adjust_splits(fills: Sequence[Mapping], actions: Sequence[Mapping]) -> tuple[list[dict], dict[str, list[tuple[str, float]]]]:
    """回傳 (分割後基準的成交, {股票: [(分割日, 分割後股數 ÷ 分割前股數)]})。

    分割只動當時還沒賣完的那一筆。那一筆有好幾次買進、換算後不是整數股 → InputError（現在的策略一筆只買一次）。"""
    order = {"split": 0, "sell": 1, "buy": 2}
    items = [("split", dict(a)) for a in actions if a.get("side") == "split"]
    items += [(str(f["side"]), dict(f)) for f in fills]
    items.sort(key=lambda x: (str(x[1]["date"]), order[x[0]]))
    out: list[dict] = []
    open_: dict[tuple, list[dict]] = {}
    pos: dict[tuple, int] = {}
    ratios: dict[str, list[tuple[str, float]]] = {}
    for side, x in items:
        k = (str(x["sid"]), x.get("sleeve"))
        if side == "split":
            old = pos.get(k, 0)
            new = old + int(x["shares"])
            if old <= 0 or new <= 0:
                raise InputError(f"{x['date']} {k[0]} 有分割，但帳本那時沒有持股")
            r = new / old
            for f in open_[k]:
                sh = f["shares"] * r
                if abs(sh - round(sh)) > 1e-6:
                    raise InputError(f"{k[0]} 分割前有好幾次買賣，換算不成整數股")
                f["price"] = f["price"] * f["shares"] / round(sh)
                f["shares"] = int(round(sh))
            pos[k] = new
            ratios.setdefault(k[0], []).append((str(x["date"]), r))
            continue
        out.append(x)
        open_.setdefault(k, []).append(x)
        pos[k] = pos.get(k, 0) + (int(x["shares"]) if side == "buy" else -int(x["shares"]))
        if pos[k] == 0:
            open_[k] = []
        elif pos[k] < 0:
            raise InputError(f"{x['date']} {k[0]} 賣超過持有")
    return out, ratios


def marks_for(closes: Mapping[str, pd.Series], sids: Sequence[str], days: Sequence[str],
              ratios: Mapping[str, Sequence[tuple[str, float]]] | None = None) -> dict[str, dict[str, float]]:
    """{股票: {日期: 收盤}}。停牌沿用前一個收盤（和引擎估值一樣）；分割以前的收盤除以後來的比例。"""
    out = {}
    for sid in sorted(set(sids)):
        s = closes.get(sid)
        if s is None or not len(s):
            continue
        s = s.dropna()
        s = s[s > 0].sort_index()
        full = s.reindex(sorted(set(s.index) | set(days))).ffill()
        for d, r in (ratios or {}).get(sid, ()):
            full = full.where(full.index >= d, full / r)
        out[sid] = {d: float(v) for d, v in full.reindex(list(days)).items() if pd.notna(v)}
    return out


def tw_exit_cost(costs: Mapping) -> Callable[[str, float], float]:
    c = Costs(**costs)

    def cost(sid: str, value: float) -> float:
        v = value * (1 - c.slippage)
        return value - v + c.commission(v) + c.tax(sid, v) + v * c.odd_lot_extra
    return cost


def us_exit_cost(costs: Mapping) -> Callable[[str, float], float]:
    rate, low, slip = (float(costs[k]) for k in ("commission_rate", "min_commission_usd", "slippage"))

    def cost(_sid: str, value: float) -> float:
        v = value * (1 - slip)
        return value - v + max(low, v * rate)
    return cost


def exit_cost_for(exp: Mapping) -> Callable[[str, float], float]:
    return us_exit_cost(exp["costs"]) if exp["market"] == "us" else tw_exit_cost(exp["costs"])


def dividends(actions: Sequence[Mapping]) -> list[dict]:
    return [{"date": str(a["date"]), "sid": str(a["sid"]), "amount": float(a["amount"])}
            for a in actions if a.get("side") == "dividend"]


def only_sleeve(rows: Sequence[Mapping], sleeve: str | None) -> list[dict]:
    return [dict(x) for x in rows if sleeve is None or x.get("sleeve", sleeve) == sleeve]
