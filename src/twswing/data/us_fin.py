"""美股各公司的季營收、每股盈餘：美國證管會（SEC）的公開資料，官方、免費。

用 frames 這個網址：一次給「某一個科目、某一季」全部公司的數字，五百多家只要一百多次請求。
麻煩在三件事，都在這裡處理，純計算、不連資料庫：
- 各公司的營收用不同的科目（REVENUE 照順序找；銀行用扣掉利息支出的淨營收）
- 會計年度最後一季沒有單獨的數字，要拿全年減前三季（q4=True，畫面上寫「推算」）
- 股票分割之後，以前每股盈餘有的改了、有的沒改（adjust_splits）
算不準的一律空著，不猜。
"""

from __future__ import annotations

import json
from datetime import date

BASE = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/{unit}/{period}.json"
TICKERS = "https://www.sec.gov/files/company_tickers.json"
# 總營收的科目，前面的優先。Revenues 通常是全部（含租金、利息），Contract 那兩個只算賣東西和服務的
REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
           "RegulatedAndUnregulatedOperatingRevenue", "SalesRevenueNet")
BANK = ("RevenuesNetOfInterestExpense",)
PAIR = ("InterestIncomeExpenseNet", "NoninterestIncome")  # 沒有合計那一列的銀行：淨利息收入＋其他收入
NI, EPS, SHARES = "NetIncomeLoss", "EarningsPerShareDiluted", "WeightedAverageNumberOfDilutedSharesOutstanding"
UNITS = {EPS: "USD-per-shares", SHARES: "shares"}
TAGS = (*REVENUE, *BANK, *PAIR, NI, EPS, SHARES)
QUARTERS = 9  # 最近八季再多一季，才比得到去年同季
YEARS = 4


def periods(today: str) -> tuple[list[str], list[str]]:
    """要抓哪幾季、哪幾年。從今天所在的那一季往回；年度多抓一年，推算第四季用。"""
    y, q = int(today[:4]), (int(today[5:7]) - 1) // 3 + 1
    qs = []
    while len(qs) < QUARTERS + 4:
        qs.append(f"CY{y}Q{q}")
        y, q = (y, q - 1) if q > 1 else (y - 1, 4)
    top = int(today[:4])
    return qs, [f"CY{top - i}" for i in range(YEARS)]


def ciks(text: str) -> dict[str, int]:
    """代號 → 公司編號。SEC 的寫法和 Yahoo 一樣（BRK-B）。"""
    return {str(x["ticker"]).upper().replace(".", "-"): int(x["cik_str"]) for x in json.loads(text).values()}


def rows(text: str) -> dict[int, dict]:
    """一份 frame → { 公司編號: { start, end, val } }"""
    return {int(x["cik"]): {"start": x.get("start"), "end": x["end"], "val": x["val"]} for x in json.loads(text)["data"]}


def days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def with_q4(quarters: list[dict], annual: list[dict], derive=lambda year, three: year - sum(three)) -> list[dict]:
    """補上年度最後一季：全年減前三季。前三季要剛好接起來、少一季就不算。"""
    out = {q["end"]: {**q, "q4": False} for q in quarters}
    for y in annual:
        if any(abs(days(e, y["end"])) <= 10 for e in out):
            continue
        three = sorted((q for q in quarters if days(y["start"], q["start"]) >= -7 and days(q["end"], y["end"]) >= 60), key=lambda q: q["end"])
        if len(three) != 3 or abs(days(y["start"], three[0]["start"])) > 7 or not all(
                -7 <= days(a["end"], b["start"]) <= 7 for a, b in zip(three, three[1:])):
            continue
        v = derive(y["val"], [q["val"] for q in three])
        if v is not None:
            out[y["end"]] = {"start": three[-1]["end"], "end": y["end"], "val": v, "q4": True}
    return [out[k] for k in sorted(out)]


def near(series: list[dict], end: str, slack: int = 20) -> dict | None:
    """同一季結束日差幾天以內的那一筆（52 週制的公司每年差幾天）。"""
    hit = min(series, key=lambda x: abs(days(x["end"], end)), default=None)
    return hit if hit and abs(days(hit["end"], end)) <= slack else None


def year_ago(end: str) -> str:
    y, md = int(end[:4]) - 1, end[5:]
    return f"{y}-{'02-28' if md == '02-29' else md}"


def pick_revenue(by_tag: dict[str, list[dict]], bank: bool) -> tuple[str, list[dict]]:
    """整段用同一個科目，去年和今年才能比：先看哪幾個科目有最新那一季，再挑比得到去年同季的、排前面的。"""
    order = (*BANK, "+", *REVENUE) if bank else (*REVENUE, *BANK)
    have = [(t, by_tag[t]) for t in order if by_tag.get(t)]
    if not have:
        return "", []
    newest = max(s[-1]["end"] for _, s in have)
    now = [(t, s) for t, s in have if days(s[-1]["end"], newest) <= 20]
    full = [(t, s) for t, s in now if near(s, year_ago(s[-1]["end"]))] or now
    if bank:
        return full[0]
    # 有的公司 Revenues 只填其中一塊：同一季裡數字最大的才是總營收，差不多的照順序
    top = max(s[-1]["val"] for _, s in full)
    return next((t, s) for t, s in full if s[-1]["val"] >= 0.98 * top)


def adjust_splits(eps: list[dict], shares: list[dict], splits: list[tuple[str, float]]) -> list[dict]:
    """splits：[(日期, 一股變幾股)]。分割前的那幾季，股數看起來還沒改的，每股盈餘除以倍數；股數已經是新的就不動。"""
    if not eps or not shares or not splits:
        return eps
    now, out = shares[-1], []
    for x in eps:
        s, k = near(shares, x["end"]), 1.0
        for day, n in splits:
            if day > x["end"]:
                k *= n
        if s and k != 1 and now["val"] and s["val"]:
            f = now["val"] / s["val"]
            if abs(f / k - 1) < abs(f - 1):
                x = {**x, "val": x["val"] / k}
        out.append(x)
    return out


def eps_q4(ni: list[dict], shares_year: list[dict], end: str, val: float) -> bool:
    """推算的第四季每股盈餘合不合理：和「第四季淨利 ÷ 股數」差太多（分割、特別股、庫藏股很多）就不給。"""
    n, s = near(ni, end), near(shares_year, end)
    if not n or not s or not s["val"]:
        return False
    other = n["val"] / s["val"]
    return abs(other - val) <= max(0.06, 0.08 * abs(other))


def company(data: dict[str, tuple[list[dict], list[dict]]], bank: bool = False, splits: list[tuple[str, float]] | None = None) -> dict | None:
    """data：{ 科目: (各季, 各年) }，都照日期排。回傳 { tag, q: [最舊…最新] }，每季 end, rev, ry, eps, eps_ly, q4, eq4。"""
    get = lambda t: data.get(t) or ([], [])  # noqa: E731
    by_tag = {t: with_q4(*get(t)) for t in (*REVENUE, *BANK)}
    a, b = (with_q4(*get(t)) for t in PAIR)
    by_tag["+"] = [{**x, "val": x["val"] + y["val"], "q4": x["q4"] or y["q4"]} for x in a if (y := near(b, x["end"], 3))]
    tag, rev = pick_revenue(by_tag, bank)
    ni = with_q4(*get(NI))
    qs, qy = get(SHARES)
    e_q, e_y = get(EPS)
    k = splits or []
    raw = with_q4(adjust_splits(e_q, qs, k), adjust_splits(e_y, [*qy, *qs[-1:]], k))
    eps = [x for x in raw if not x["q4"] or eps_q4(ni, adjust_shares(qy, qs, k), x["end"], x["val"])]
    ends = sorted({x["end"] for x in rev} | {x["end"] for x in eps if not near(rev, x["end"], 10)})
    out = []
    for end in ends:
        r, p, n = near(rev, end, 10), near(eps, end, 10), near(ni, end, 10)
        r0, p0 = near(rev, year_ago(end)), near(eps, year_ago(end))
        out.append({"end": end, "rev": r and r["val"], "ry": (r["val"] / r0["val"] - 1) * 100 if r and r0 and r0["val"] > 0 else None,
                    "eps": p and round(p["val"], 2), "eps_ly": p0 and round(p0["val"], 2), "ni": n and n["val"],
                    "q4": bool(r and r["q4"]), "eq4": bool(p and p["q4"])})
    out = [x for x in out if x["rev"] is not None or x["eps"] is not None][-(QUARTERS - 1):]
    return {"tag": tag, "q": out} if out else None


def adjust_shares(year: list[dict], quarters: list[dict], splits: list[tuple[str, float]]) -> list[dict]:
    """全年平均股數換成分割後的，和上面調過的每股盈餘對得起來。"""
    if not splits or not quarters:
        return year
    now, out = quarters[-1]["val"], []
    for x in year:
        k = 1.0
        for day, n in splits:
            if day > x["end"]:
                k *= n
        f = now / x["val"] if x["val"] else 1
        out.append({**x, "val": x["val"] * k} if k != 1 and abs(f / k - 1) < abs(f - 1) else x)
    return out
