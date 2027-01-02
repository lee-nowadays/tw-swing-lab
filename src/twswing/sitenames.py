"""網站上的顯示名稱、長期／量化標籤、個股圖箭頭（第七輪審查 M4、S7）。

從 status.py 搬出來：status.py 是 r5 歷史演練登記過的檔（blob 要和登記一致，test_r5_walk 會核對），
網站顯示用的東西放這裡，不動 status.py。
"""

from __future__ import annotations

from twswing.status import BUCKET, BUCKET_NAMES, is_removed_pattern


# 顯示名稱（第七輪審查 M4）：同一個東西網站上只用一個名字，API 一律照這張表帶 name。
# key 是策略、模擬組合、模擬帳戶配法、型態的 id；沒列的照原本的名字（fallback）。
DISPLAY_NAMES = {
    # 台股 ETF：ETF 新買點＝全部跟規則＝ETF 換檔規則，統一叫「ETF 換檔規則」
    "etf": "ETF 轉換策略",
    "core_satellite": "核心衛星（ETF 70%＋個股 30%）",
    "breakout": "突破新高",
    "hold_0050": "長期持有 0050",
    "old_d6": "舊策略（站上 40 日線持有 00631L，跌破持有現金）",
    # 模擬帳戶的配法（sim/paper.py 的 plans）
    "half": "ETF 轉換策略 50%＋0050 50%",
    "all": "ETF 轉換策略 100%",
    "early": "ETF 轉換策略（跌深提早買正2）",
    "stocks": "核心衛星（ETF 70%＋個股 30%）",
    "hold0050": "長期持有 0050",
    "seventy": "ETF 轉換策略 70%＋0050 30%",
    # 美股
    "qqq_200ma": "QQQ 200 日線策略",
    "qld_vol": "QLD 波動度版",
    "tqqq_vol": "TQQQ 波動度版",
    "spy_bh": "長期持有 SPY",
    "qqq_bh": "長期持有 QQQ",
    # 研究過、移除（結果封存在 archive）
    "s4": "台股營收加速",
    "u1": "美股多資產輪動",
    # 第三輪移除的型態（名字和 analysis/patterns.py 一樣）
    "vcp": "VCP 波動收縮突破",
    "pullback": "上升趨勢拉回",
    "momentum": "相對強勢動能",
    "revenue": "月營收新高",
    "institutional": "法人連續買超",
}

# 模擬帳戶配法 → 它的長期／量化（核心加衛星、全部照規則＝量化；一直拿 0050＝長期；一半一半兩邊都有）
PLAN_BUCKET = {"stocks": "quant", "all": "quant", "early": "quant", "hold0050": "long", "seventy": "quant"}


def display_name(key: str, fallback: str | None = None) -> str:
    """網站上這個 id 的名字；表上沒有就用 fallback（再沒有就用 id）。"""
    return DISPLAY_NAMES.get(key) or fallback or key


def label(key: str, fallback: str | None = None) -> dict:
    """API 每一列都帶的名字和長期／量化（bucket 沒登記的是 None，前端就不畫標籤）。"""
    b = BUCKET.get(key) or PLAN_BUCKET.get(key)
    return {"name": display_name(key, fallback), "bucket": b, "bucket_name": BUCKET_NAMES.get(b) if b else None}


def chart_signals(rows, pattern_status: dict[str, str]) -> list[dict]:
    """個股圖上的箭頭：只畫還在算的（規則 live、模擬實驗 paper），移除的和讀不到狀態的不畫。

    rows：picks 的列（date、pattern、kind…）；ETF 那一列（kind etf）是 ETF 換檔規則的狀態，標 rule
    （前端畫成灰色「規則」，不畫「買點」：協調者裁定網站不對真錢的 0050／00631L 做買賣建議）。
    pattern_status：型態 → 現在的狀態（API 用回測結果換好的 pattern_list）。移除清單裡的一律不畫，
    就算 pattern_status 寫錯也一樣。回傳的每一列多一個 status。"""
    out = []
    for r in rows:
        r = dict(r)
        pat = r.get("pattern")
        if r.get("kind") == "etf":
            st = "rule"
        elif not pat or is_removed_pattern(pat):
            st = None
        else:
            st = pattern_status.get(pat)
        if st in ("live", "paper", "rule"):
            r["status"] = st
            out.append(r)
    return out
