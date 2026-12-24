"""持倉明細（使用者 12/22）：一檔持倉底下記一筆一筆的買進、轉入、調整成本、配股、分割、配息、賣出，
持股數和平均成本從明細算出來，寫回 holdings 那一列（其他頁面照舊讀 holdings）。

使用者的情況：股票從 A 券商轉到 B 券商，B 沒有當時的買進金額，只能自己「調整成本」。所以：
- 轉入（transfer_in）可以不填價格；
- 調整成本（cost_adjust）＝從這天起平均成本改成你填的每股成本（股數不變）。

- 對帳（match，12/24）＝從這天起股數和平均成本都改成券商 App 上的數字；只有均價不同時仍記成 cost_adjust。

第一次替一檔加明細時，先記一筆「開帳」＝當時登記的股數和成本，原本的數字不會不見（也是備份）。
"""
from __future__ import annotations

KINDS = {
    "open": "開帳（原本登記的）",
    "buy": "買進",
    "transfer_in": "轉入（從別家券商轉來）",
    "cost_adjust": "調整成本",
    "match": "對帳（股數和均價改成和券商一樣）",
    "stock_dividend": "配股",
    "split": "分割（多出來的股數）",
    "cash_dividend": "配息（只記錄，不改成本）",
    "sell": "賣出",
}
ADDS = {"open", "buy", "transfer_in", "stock_dividend", "split"}


def derive(entries: list[dict]) -> dict:
    """照日期（同一天照輸入順序）算出現在的股數、總成本、平均成本。

    回傳 {"shares", "total_cost", "cost", "cost_known", "dividends", "rows"}；rows 每筆加上算完當下的 shares、cost。
    cost_known＝False：有轉入沒填價格、之後也沒調整成本，平均成本算不出來（cost 回 None）。
    """
    shares, total, known, divs = 0, 0.0, True, 0.0
    rows = []
    # 開帳＝加明細之前就有的股數和成本，一律算在最前面（之後補登更早日期的調整成本，也是調整開帳之後的成本）
    for e in sorted(entries, key=lambda x: (x.get("kind") != "open", str(x.get("date") or ""), x.get("id") or 0)):
        kind = e["kind"]
        n = int(e.get("shares") or 0)
        price = e.get("price")
        fee = float(e.get("fee") or 0)
        if kind in ADDS:
            if n <= 0:
                raise ValueError(f"{KINDS[kind]}的股數要大於 0")
            if kind in ("open", "buy", "transfer_in"):
                if price is None:
                    known = False
                else:
                    total += n * float(price) + (fee if kind == "buy" else 0)
            shares += n
        elif kind == "sell":
            if n <= 0 or n > shares:
                raise ValueError(f"賣出的股數要在 1 到 {shares} 之間")
            avg = total / shares if shares else 0
            total -= avg * n
            shares -= n
        elif kind == "cost_adjust":
            if price is None or float(price) < 0:
                raise ValueError("調整成本要填每股成本")
            if shares <= 0:
                raise ValueError("還沒有股數，不能調整成本")
            total, known = shares * float(price), True
        elif kind == "match":
            if n <= 0 or price is None or float(price) < 0:
                raise ValueError("對帳要填股數和均價")
            shares, total, known = n, n * float(price), True
        elif kind == "cash_dividend":
            divs += float(e.get("amount") or 0)
        else:
            raise ValueError(f"不認得的明細種類：{kind}")
        rows.append({**e, "after_shares": shares, "after_cost": (total / shares if shares and known else None)})
    cost = total / shares if shares and known else None
    return {"shares": shares, "total_cost": total if known else None, "cost": cost, "cost_known": known,
            "dividends": divs, "rows": rows}
