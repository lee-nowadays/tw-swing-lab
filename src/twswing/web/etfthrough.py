"""ETF 成分透視（使用者 12/23：持有 0050、00631L，想知道實際押了多少台積電）。

沒有免費、官方、每天更新的 ETF 持股資料（發行商各自公布，付費 API 才有整理好的），所以用估算：
- 0050：追蹤臺灣 50 指數＝上市市值最大的 50 檔。這裡用「收盤價 × 已發行股數」挑前 50 檔、照市值分權重。
  指數實際用流通市值，權重會差一點（台積電通常略低），頁面上寫明是估算。
- 00631L：用期貨做出 0050 的兩倍，所以每 1 元等於 2 元的 0050 成分。
- 其他 ETF（例如主動式 00981A）：網站讀不到成分，照原樣列出「讀不到成分」。

已發行股數來自證交所公開資料「上市公司基本資料」（openapi t187ap03_L），每天更新時順便存一份在 kv "shares_issued"。
"""

from __future__ import annotations

from datetime import datetime, timezone

SHARES_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
KV = "shares_issued"
TOP_N = 50
LEVERAGE = {"0050": 1.0, "00631L": 2.0}  # 這兩檔的成分都用 0050 的估算


def _num(x) -> float | None:
    try:
        v = float(str(x).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def parse_shares(rows: list[dict]) -> dict[str, float]:
    """t187ap03_L 每一列 → {代號: 已發行普通股數}；沒有股數欄就用實收資本額 ÷ 面額 10 元。"""
    out = {}
    for r in rows or []:
        sid = str(r.get("公司代號") or "").strip()
        if not sid:
            continue
        n = _num(r.get("已發行普通股數或TDR原股發行股數"))
        if n is None:
            cap = _num(r.get("實收資本額"))
            par = _num("".join(ch for ch in str(r.get("普通股每股面額") or "") if ch.isdigit() or ch == ".")) or 10.0
            n = cap / par if cap else None
        if n:
            out[sid] = n
    return out


def update(engine, http) -> str:
    from twswing.web import db
    shares = parse_shares(http.json(SHARES_URL))
    if len(shares) < 500:  # 上市公司約 1,000 家；太少就當沒抓到，不蓋掉舊的
        raise RuntimeError(f"上市公司已發行股數只抓到 {len(shares)} 家")
    db.set_kv(engine, KV, {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "shares": shares})
    return f"已發行股數 {len(shares)} 家"


def is_common(sid: str) -> bool:
    """普通股：四位數字、不是 0 開頭（ETF）、不是 91xx（存託憑證）。"""
    return len(sid) == 4 and sid.isdigit() and not sid.startswith("0") and not sid.startswith("91")


def estimate_0050(closes: dict[str, float], shares: dict[str, float], n: int = TOP_N) -> list[dict]:
    caps = sorted(((sid, closes[sid] * shares[sid]) for sid in shares
                   if is_common(sid) and closes.get(sid)), key=lambda x: -x[1])[:n]
    total = sum(c for _, c in caps)
    return [{"id": sid, "w": round(c / total, 5)} for sid, c in caps] if total else []


def view(closes: dict[str, float], saved: dict | None, names: dict[str, str]) -> dict:
    shares = (saved or {}).get("shares") or {}
    base = estimate_0050(closes, shares)
    for x in base:
        x["name"] = names.get(x["id"], "")
    return {"at": (saved or {}).get("at"), "method": "estimate_market_cap", "top_n": TOP_N,
            "etfs": {etf: {"leverage": lev, "holdings": base} for etf, lev in LEVERAGE.items()} if base else {}}
