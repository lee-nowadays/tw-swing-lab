"""美股模擬帳戶的「買大盤」：幾檔 ETF 照固定比例買了放著（純計算，不連資料庫）。

算法寫死，每種比例都一樣，成本和照 QQQ 規則那個帳戶（us_paper）同一套：
- 開始那天收盤決定，下一個交易日開盤買。只買整股，買不完的留現金，現金不算利息。
- 比例加起來不到 1 的，少的那一塊就是一直留著的現金。
- 每年第一個交易日的開盤看一次：前一天收盤時，有任何一檔（或現金）和原本的比例差 2 個百分點以上，就全部調回；不到就不動。
- 配息先扣 30% 稅，留成現金，等到那一天一起買回去。
"""

from __future__ import annotations

from datetime import date

from twswing.sim.us_paper import DIVIDEND_TAX, FEE_MIN, FEE_RATE, SLIPPAGE, fee

DRIFT = 0.02


def off(shares: dict[str, int], px: dict[str, float], cash: float, weights: dict[str, float]) -> bool:
    """有任何一檔、或現金，和原本的比例差 DRIFT 以上。"""
    total = cash + sum(n * px[s] for s, n in shares.items())
    return abs(cash / total - (1 - sum(weights.values()))) >= DRIFT or any(abs(shares[s] * px[s] / total - w) >= DRIFT for s, w in weights.items())


def deal(shares: dict[str, int], px: dict[str, float], cash: float, weights: dict[str, float]) -> tuple[list[tuple[str, str, int, float, float]], float]:
    """調回比例要做的買賣 [(買賣, 代號, 股數, 成交價, 手續費)]，和做完剩的現金。先賣再買，差最多的先買；現金不會變成負的。"""
    total = cash + sum(n * px[s] for s, n in shares.items())
    want = {s: int(w * total / px[s] + 1e-9) for s, w in weights.items()}
    out = []
    for s in weights:
        n = shares[s] - want[s]
        if n > 0:
            p = px[s] * (1 - SLIPPAGE)
            f = fee(n * p)
            cash += n * p - f
            out.append(("sell", s, n, p, f))
    for s in sorted(weights, key=lambda s: (shares[s] - want[s]) * px[s]):
        p = px[s] * (1 + SLIPPAGE)
        n = min(want[s] - shares[s], int(min(cash / (p * (1 + FEE_RATE)), (cash - FEE_MIN) / p)))
        if n > 0:
            f = fee(n * p)
            cash -= n * p + f
            out.append(("buy", s, n, p, f))
    return out, cash


def replay(book: dict, weights: dict[str, float], start: str, capital: float, following: str | None = None) -> dict | None:
    """book＝{ days: [日期], px: { 代號: { o: [開盤], c: [收盤] } }, divs: { 代號: { 除息日: 每股 } } }，weights＝{ 代號: 0～1，加起來最多 1，少的是現金 }。
    following＝最後一天的下一個交易日，用來看那天開盤有沒有要做的。"""
    days, px = book["days"], {s: book["px"][s] for s in weights}
    first = next((i for i, d in enumerate(days) if d >= start), None)
    if first is None:
        return None
    cash, shares, paid = float(capital), dict.fromkeys(weights, 0), dict.fromkeys(weights, 0.0)
    since: dict[str, str] = {}
    curve, trades, fees, div_total, bought = [cash], [], 0.0, 0.0, False

    def due(i: int, nxt: str) -> bool:
        """第 i 天收盤後，nxt 那天開盤要不要買賣。"""
        return not bought or (nxt[:4] != days[i][:4] and off(shares, {s: px[s]["c"][i] for s in weights}, cash, weights))

    pending = False
    for i in range(first + 1, len(days)):
        d = days[i]
        for s in weights:
            for x in sorted(k for k in between(book["divs"].get(s) or {}, days[i - 1], d)):
                if shares[s]:
                    net = shares[s] * book["divs"][s][x] * (1 - DIVIDEND_TAX)
                    cash += net
                    div_total += net
                    trades.append({"date": x, "side": "dividend", "sid": s, "shares": shares[s], "price": book["divs"][s][x], "fee": 0.0, "pnl": net})
        pending = pending or due(i - 1, d)
        opens = {s: px[s]["o"][i] for s in weights}
        if pending and all(opens.values()):  # 缺開盤價就等下一天
            done, cash = deal(shares, opens, cash, weights)
            for side, s, n, p, f in done:
                gain = None
                if side == "buy":
                    paid[s] += n * p + f
                    since.setdefault(s, d)
                else:
                    part = paid[s] * n / shares[s]
                    paid[s] -= part
                    gain = n * p - f - part
                shares[s] += n if side == "buy" else -n
                fees += f
                trades.append({"date": d, "side": side, "sid": s, "shares": n, "price": p, "fee": f, "pnl": gain})
            pending, bought = False, True
        curve.append(cash + sum(shares[s] * px[s]["c"][i] for s in weights))
    last, equity = len(days) - 1, curve[-1]
    close = {s: px[s]["c"][last] for s in weights}
    todo = []
    if following and (pending or due(last, following)):
        todo = [{"side": side, "sid": s, "shares": n} for side, s, n, _, _ in deal(shares, close, cash, weights)[0]]
    return {"started_on": days[first], "date": days[-1], "capital": float(capital), "equity": equity, "return": equity / capital - 1, "mdd": worst(curve),
            "cash": cash, "curve": curve, "trades": trades[::-1], "orders": todo, "fees_total": fees, "dividends_total": div_total,
            "positions": [{"sid": s, "shares": n, "cost": paid[s] / n, "close": close[s], "value": n * close[s], "entry_date": since[s],
                           "pnl": n * close[s] - paid[s], "pnl_pct": n * close[s] / paid[s] - 1} for s, n in shares.items() if n],
            "short": [s for s in weights if bought and not shares[s]]}  # 本金太少，一股都買不到


def between(divs: dict[str, float], after: str, upto: str) -> list[str]:
    """after 之後、到 upto 為止的除息日。除息日通常就是交易日，先直接查；中間隔了假日才整個找。"""
    if (date.fromisoformat(upto) - date.fromisoformat(after)).days == 1:
        return [upto] if upto in divs else []
    return [x for x in divs if after < x <= upto]


def worst(curve: list[float]) -> float:
    top = low = 0.0
    for v in curve:
        top = max(top, v)
        low = min(low, v / top - 1)
    return low
