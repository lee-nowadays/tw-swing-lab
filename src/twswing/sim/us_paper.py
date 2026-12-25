"""美股模擬帳戶怎麼算（純計算，不連資料庫）：照 QQQ 200 日線規則，和一直抱 QQQ 比。

台股那份引擎的手續費、證交稅、零股、漲跌停、除權息都是台股的，不能拿來用，所以另外寫。
規則本身不在這裡：每天要不要拿 QQQ 直接讀 us_daily 存的燈號。成本照研究登記的美股基本組（手續費 0.25%、最低 15 美元、滑價
0.05%、股息先扣 30% 稅）。整個帳戶用美元算，換匯和空手時現金的利息都沒算。

每次都從開始那天重算到最新：改本金、改開始日馬上看得到結果，股票分割、晚到的股息也不會算錯。
"""

from __future__ import annotations

FEE_RATE, FEE_MIN, SLIPPAGE, DIVIDEND_TAX = 0.0025, 15.0, 0.0005, 0.30
RESCALED = 0.01


def fee(value: float) -> float:
    return max(FEE_MIN, value * FEE_RATE)


def merge(old: dict | None, rows: list[dict], divs: dict[str, float]) -> dict:
    """old、回傳：{ rows: [{ d, o, c, on, x }], divs: { 除息日: 每股 } }。資料庫只留兩年多，更早的靠這裡留著。
    分割後資料庫整段換成新比例：舊的那段照同一天的收盤換算，不會一半新一半舊。"""
    old = old or {"rows": [], "divs": {}}
    if not rows:
        return {"rows": old["rows"], "divs": {**old["divs"], **divs}}
    first, new = rows[0]["d"], {r["d"]: r for r in rows}
    same = next((r for r in old["rows"] if r["d"] in new and r["c"]), None)
    k = new[same["d"]]["c"] / same["c"] if same else 1.0
    if abs(k - 1) <= RESCALED:
        k = 1.0
    kept = [{**r, "o": r["o"] and r["o"] * k, "c": r["c"] * k} for r in old["rows"] if r["d"] < first]
    return {"rows": kept + rows, "divs": {**{d: v * k for d, v in old["divs"].items()}, **divs}}


def replay(rows: list[dict], divs: dict[str, float], start: str, capital: float, follow: bool) -> dict | None:
    """從 start（或之後第一個交易日）的收盤開始，隔天開盤成交。follow＝照規則；False＝第一天就買、一直抱。"""
    rows = [r for r in rows if r["d"] >= start]
    if not rows:
        return None
    cash, shares, cost, paid = float(capital), 0, 0.0, 0.0
    trades, fees, div_total, skipped = [], 0.0, 0.0, []
    curve = [{"date": rows[0]["d"], "equity": cash}]
    entry = None
    want = bool(rows[0]["on"]) if follow else True
    for prev, r in zip(rows, rows[1:]):
        for d in sorted(x for x in divs if prev["d"] < x <= r["d"]):
            if shares:
                net = shares * divs[d] * (1 - DIVIDEND_TAX)
                cash += net
                div_total += net
                trades.append({"date": d, "side": "dividend", "shares": shares, "price": divs[d], "fee": 0.0, "pnl": net,
                               "reason": f"每股配息 {divs[d]:.4g} 美元，先扣 30% 稅"})
        if want != (shares > 0) and r["o"]:
            why = reason(prev, follow)
            if want:
                px = r["o"] * (1 + SLIPPAGE)
                n = max(0, int(min(cash / (px * (1 + FEE_RATE)), (cash - FEE_MIN) / px)))
                if n:
                    f = fee(n * px)
                    cash -= n * px + f
                    shares, cost, paid, entry = n, px, n * px + f, r["d"]
                    fees += f
                    trades.append({"date": r["d"], "side": "buy", "shares": n, "price": px, "fee": f, "pnl": None, "reason": why})
                elif not skipped:
                    skipped.append({"date": r["d"], "reason": "本金不夠買一股"})
            else:
                px = r["o"] * (1 - SLIPPAGE)
                f = fee(shares * px)
                cash += shares * px - f
                fees += f
                trades.append({"date": r["d"], "side": "sell", "shares": shares, "price": px, "fee": f,
                               "pnl": shares * px - f - paid, "reason": why})
                shares, cost, paid, entry = 0, 0.0, 0.0, None
        curve.append({"date": r["d"], "equity": cash + shares * r["c"]})
        if follow and r["on"] is not None:
            want = bool(r["on"])
    last, equity = rows[-1], curve[-1]["equity"]
    top = low = 0.0
    for x in curve:
        top = max(top, x["equity"])
        low = min(low, x["equity"] / top - 1)
    position = {"shares": shares, "cost": cost, "close": last["c"], "value": shares * last["c"], "entry_date": entry,
                "pnl": shares * last["c"] - paid, "pnl_pct": shares * last["c"] / paid - 1} if shares else None
    order = {"side": "buy" if want else "sell", "shares": shares or None, "reason": reason(last, follow)} if want != (shares > 0) else None
    return {"started_on": rows[0]["d"], "date": last["d"], "capital": float(capital), "equity": equity, "return": equity / capital - 1,
            "mdd": low, "cash": cash, "position": position, "order": order, "curve": curve, "trades": trades[::-1],
            "fees_total": fees, "dividends_total": div_total, "skipped": skipped}


def reason(r: dict, follow: bool) -> str:
    if not follow:
        return "開始那天就買，一直抱著"
    at = "" if r.get("x") is None else f"（離 200 日線 {r['x'] * 100:+.1f}%）".replace("-", "−")
    return f"{int(r['d'][5:7])}/{int(r['d'][8:10])} 收盤規則是{'持有 QQQ' if r['on'] else '放現金'}{at}"
