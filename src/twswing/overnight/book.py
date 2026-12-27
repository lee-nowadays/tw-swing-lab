"""隔日沖紙上記錄的算帳：選哪一檔、什麼時候賣掉、扣成本、過不過關。都是純函式。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from twswing.overnight.features import EPS, base

MAX_WAIT = 10  # 跌停賣不掉最多等幾天，第 10 天照收盤算（研究的 lib._one）
FORCED = 0.9  # 一直賣不掉的，照最後收盤再打 9 折
JUMP = 0.105  # 一天最多漲跌 10%；超過就是漏了減資、分割，先不結算


def rank(pred: np.ndarray, can: np.ndarray, min_pred: float) -> np.ndarray:
    """超過門檻的列，預測高的在前（一樣高的照代號）。輸入照代號排好。"""
    k = np.where(can & np.isfinite(pred) & (pred > min_pred))[0]
    return k[np.lexsort((k, -pred[k]))]


def net(gross: float, cost) -> float:
    b, s = cost
    return (1 + gross) * (1 - s) / (1 + b) - 1


@dataclass
class Sale:
    date: str
    price: float  # 實際賣價
    at: str  # open／close／forced
    gross: float  # 已還原除權息


def sell(prices: pd.DataFrame, actions: pd.DataFrame, bought_on: str, buy: float) -> Sale | None:
    """一檔股票（prices、actions 只有它的列）bought_on 收盤買、下一個有成交的日子開盤賣。
    開盤 ≤ 跌停就收盤賣，還是跌停就下一天再試。資料還沒到就回 None；漲跌大得不合理也回 None（等公司行動補上）。"""
    d = prices[(prices["open"] > 0) & (prices["close"] > 0)].sort_values("date").reset_index(drop=True)
    days = d["date"].astype(str).str[:10].tolist()
    if bought_on not in days:
        return None
    i = days.index(bought_on)
    ca = actions[(actions["before_price"] > 0) & (actions["after_price"] > 0)].sort_values("date", kind="stable")
    with np.errstate(all="ignore"):
        f = base(d.assign(date=pd.to_datetime(d["date"])), ca.assign(date=pd.to_datetime(ca["date"])))
    O, C, LD, F = f["O"], f["C"], f["LD"], f["F"]
    lim, A = -np.log(1 - JUMP), C * F
    for j in range(i + 1, min(i + 1 + MAX_WAIT, len(days))):
        last = j == i + MAX_WAIT
        if O[j] > LD[j] + EPS:
            px, at = O[j], "open"
        elif C[j] > LD[j] + EPS or last:
            px, at = C[j], "close"
        else:
            continue
        g = px * F[j] / (buy * F[i]) - 1
        if max(np.abs(np.diff(np.log(A[i:j]))).max(initial=0), abs(np.log(px * F[j] / A[j - 1]))) > lim:
            return None
        return Sale(days[j], float(px), at, float(g))
    return None


def broken(prices: pd.DataFrame, actions: pd.DataFrame, bought_on: str) -> bool:
    """買進之後有沒有哪一天漲跌超過一天的限度（漏了分割、減資）：這時不知道到底賣不賣得掉。"""
    d = prices[(prices["open"] > 0) & (prices["close"] > 0) & (prices["date"] >= bought_on)].sort_values("date").reset_index(drop=True)
    if len(d) < 2:
        return False
    ca = actions[(actions["before_price"] > 0) & (actions["after_price"] > 0) & (actions["date"] > bought_on)].sort_values("date", kind="stable")
    with np.errstate(all="ignore"):
        f = base(d.assign(date=pd.to_datetime(d["date"])), ca.assign(date=pd.to_datetime(ca["date"])))
    A = f["C"] * f["F"]
    return bool((np.abs(np.diff(np.log(A))) > -np.log(1 - JUMP)).any())


def forced(prices: pd.DataFrame, actions: pd.DataFrame, bought_on: str, buy: float, days: list[str]) -> Sale | None:
    """一直賣不掉（停牌、下市、價格對不起來）：買進後第 MAX_WAIT 個交易日，照最後一個正常的收盤再打 9 折結算。
    days＝買進之後到現在的每個交易日。還沒到就回 None。"""
    if len(days) < MAX_WAIT:
        return None
    end = days[MAX_WAIT - 1]
    d = prices[(prices["open"] > 0) & (prices["close"] > 0) & (prices["date"] <= end)].sort_values("date").reset_index(drop=True)
    dates = d["date"].astype(str).str[:10].tolist()
    if bought_on not in dates:
        return Sale(end, buy * FORCED, "forced", FORCED - 1)
    i = k = dates.index(bought_on)
    ca = actions[(actions["before_price"] > 0) & (actions["after_price"] > 0)].sort_values("date", kind="stable")
    with np.errstate(all="ignore"):
        f = base(d.assign(date=pd.to_datetime(d["date"])), ca.assign(date=pd.to_datetime(ca["date"])))
    A = f["C"] * f["F"]
    while k + 1 < len(A) and abs(np.log(A[k + 1] / A[k])) <= -np.log(1 - JUMP):
        k += 1
    return Sale(end, float(f["C"][k] * FORCED), "forced", float(A[k] * FORCED / (buy * f["F"][i]) - 1))


def nw_t(x, L: int = 5) -> float | None:
    """平均 ÷ 標準誤（Newey-West）。少於 20 筆不算。"""
    x = np.asarray(x, float)
    n = len(x)
    if n < 20:
        return None
    e = x - x.mean()
    v = e @ e / n
    for k in range(1, min(L, n - 1) + 1):
        v += 2 * (1 - k / (L + 1)) * (e[k:] @ e[:-k]) / n
    return float(x.mean() / np.sqrt(v / n)) if v > 0 else None


def drawdown(nets) -> float:
    """每次全部資金買一檔，從最高點最多跌多少（負數）。"""
    c = np.cumprod(1 + np.asarray(nets, float))
    return float((c / np.maximum(np.maximum.accumulate(c), 1) - 1).min()) if len(c) else 0.0


def add_months(day: str, n: int) -> str:
    return (pd.Timestamp(day) + pd.DateOffset(months=n)).date().isoformat()


def judge(rule: dict, start: str, today: str, nets, nets_slip2, days: int, missed: int) -> dict:
    """照登記的標準看現在的狀態。nets＝main 每筆淨報酬（照日期），days＝記了幾個交易日，missed＝漏記幾天。

    回傳 {"state", "why"}：running 還在記、stopped 提早停止、passed 過關、failed 沒過、unclear 筆數不夠。"""
    x, y = np.asarray(nets, float), np.asarray(nets_slip2, float)
    n, t = len(x), nw_t(x)
    if n and drawdown(x) <= rule["stop_drawdown"]:
        return {"state": "stopped", "why": "drawdown"}
    if n >= rule["stop_t_min_trades"] and t is not None and t <= rule["stop_t"]:
        return {"state": "stopped", "why": "t"}
    if today < add_months(start, rule["months"]):
        return {"state": "running", "why": None}
    if n < rule["min_trades"]:
        late = today >= add_months(start, rule["max_months"])
        return {"state": "unclear" if late else "running", "why": "trades"}
    bad = [k for k, ok in (("avg", x.mean() > rule["min_avg_main"]), ("t", t is not None and t >= rule["min_t"]),
                           ("slip2", y.mean() > rule["min_avg_slip2"]),
                           ("missed", missed <= rule["max_missed_share"] * days)) if not ok]
    return {"state": "failed" if bad else "passed", "why": ",".join(bad) or None}
