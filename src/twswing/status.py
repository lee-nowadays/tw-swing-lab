"""策略狀態（第三輪共識）：實際下單／模擬實驗／基準／移除，沒有「觀察」。

- live（實際下單）：網站叫你用真錢照做的（ETF 新買點、美股 QQQ 200 日線）。
- paper（模擬實驗）：一定在模擬帳戶裡每天跑，從登記日起算 6 個月。期滿過 E9 才提出來談真錢；
  沒過、或期中觸發 E10 就移除，不延期。實際下單的觸發 E10 會退回模擬實驗，重新計 6 個月。
- benchmark（基準）：只拿來比的（0050 一直抱、舊正二滿倉、美股買進持有）。
- removed（移除）：每天不算、網站拿掉；程式留著，有的只留一行歷史數字當對照。

這個模組只放登記資料和小工具，不讀資料庫、不 import 重的東西，後端各處和測試都可以用。
"""

from __future__ import annotations

import calendar
from datetime import date

STATUS_NAMES = {"live": "實際下單", "paper": "模擬實驗", "benchmark": "基準", "removed": "移除"}
EXPERIMENT_MONTHS = 6

# 模擬實驗登記：id → 登記日（期限從這天起算 EXPERIMENT_MONTHS 個月）
EXPERIMENTS = {
    "breakout": "2026-12-18",  # 新高突破（個股型態，核心加衛星的個股那三成也用它）
    "core_satellite": "2026-12-18",  # 核心加衛星（模擬帳戶「七成跟規則＋個股」）
    "qld_vol": "2026-12-18",  # 美股 QLD 波動度版
}

# 第三輪移除的個股型態：每天不算、不列候選、網站和 config 拿掉。程式（analysis/patterns.py）留著，
# 法人連續買超等全市場法人資料補完後，用 RECHECK_PARAMS 的同一組參數重驗一次（backtest --recheck）。
REMOVED_PATTERNS = {
    "vcp": "樣本內不及格",
    "pullback": "樣本內不及格",
    "momentum": "樣本內不及格",
    "revenue": "兩種樣本外的年化都約 8%，不到 0050 同期的一半",
    "institutional": "樣本內的法人資料只有曾進前 200 名的股票；全市場法人補完後用同一組參數重驗一次，"
                     "樣本內和兩種樣本外都過才進模擬實驗，沒過直接移除",
}

# 移除時設定檔裡各型態的參數（PatternParams.to_dict 的格式）。用途：
# 1. 法人連續買超重驗只能用這一組（research/backtest.py 的 RECHECK_PARAMS）
# 2. 手上已經有的持股（照當時的型態買的）出場提醒照舊用當時的出場均線，不因為移除就改掉
REMOVED_PATTERN_PARAMS = {
    "vcp": {"pattern": "vcp", "trail_ma": 50, "max_stop": 0.1, "opts": {"tight": 0.12, "window": 8}},
    "pullback": {"pattern": "pullback", "trail_ma": 50, "max_stop": 0.1, "opts": {"ma": 20, "tol": 0.03}},
    "momentum": {"pattern": "momentum", "trail_ma": 50, "max_stop": 0.1, "opts": {"top": 0.95}},
    "revenue": {"pattern": "revenue", "trail_ma": 20, "max_stop": 0.1, "opts": {"yoy": 0.2}},
    "institutional": {"pattern": "institutional", "trail_ma": 50, "max_stop": 0.1, "opts": {"days": 3, "who": "trust"}},
}

# 已移除、但研究頁留一行歷史數字當對照的（美股回測 results/us_backtest.json 的 id）
REMOVED_REFERENCE = {
    "tqqq_vol": "已移除，只留對照（跟 QLD 版同一個訊號只差槓桿，三倍的合成資料誤差更大、換手更多）",
}

# 10 組模擬組合（現在剩下的）各自的狀態；個股單一型態的組合照型態的狀態
PORTFOLIO_STATUS = {
    "etf": "live",
    "core_satellite": "paper",
    "hold_0050": "benchmark",
    "old_d6": "benchmark",
}

# 模擬帳戶配法 → 對應的模擬實驗
PLAN_EXPERIMENT = {"stocks": "core_satellite"}

# 已拿掉的模擬帳戶配法：資料庫裡的舊帳戶不刪，網站略過；回測數字留成對照線（frontend/src/plans.json）
REMOVED_PLANS = {"seventy": "core_satellite"}  # 配法 → 它是誰旁邊的對照線


# 帳戶架構（review r4 adv3 規格 v4 第 3 節）：每個有狀態的 id 歸長期或量化。
# 分類寫死：看規則本身、不看績效。依價格／指標／排名改變曝險或標的＝量化；固定比例、固定日期＝長期。
# 之後不准因表現換邊（警戒或熔斷中也不准改分類）。
BUCKET_NAMES = {"long": "長期", "quant": "量化"}
BUCKET = {
    # 實際下單
    "etf": "quant",  # ETF 換檔規則：0050＋擇時加一倍槓桿（00631L）
    "qqq_200ma": "quant",  # 美股 QQQ 200 日線（擇時；狀態待美股問卷第 1 題）
    # 模擬實驗
    "breakout": "quant",
    "core_satellite": "quant",  # 整份算量化；七成和 ETF 規則同一訊號，配錢時合併計算
    "qld_vol": "quant",
    # 研究（1 月跑）
    "s4": "quant",
    "u1": "quant",  # 依過去報酬換標的＝擇時
    # 基準
    "hold_0050": "long",  # 長期 L1 的對照
    "spy_bh": "long",
    "qqq_bh": "long",
    "old_d6": "quant",  # 舊正二滿倉：站上 40 日線全買 00631L、跌破全賣＝擇時
    # 移除（程式留著；分類照規則本身）
    "vcp": "quant",
    "pullback": "quant",
    "momentum": "quant",
    "revenue": "quant",
    "institutional": "quant",
    "tqqq_vol": "quant",
}


def bucket(key: str) -> str | None:
    """id 歸長期（long）或量化（quant）；沒登記的是 None。"""
    return BUCKET.get(key)


def add_months(d: str, months: int) -> str:
    """YYYY-MM-DD 加幾個月；那個月沒有這一天就用月底。"""
    y, m, day = (int(x) for x in d.split("-"))
    m0 = m - 1 + months
    y, m = y + m0 // 12, m0 % 12 + 1
    return date(y, m, min(day, calendar.monthrange(y, m)[1])).isoformat()


def experiment(key: str) -> dict | None:
    """模擬實驗的登記日和到期日；不是模擬實驗就是 None。"""
    since = EXPERIMENTS.get(key)
    if not since:
        return None
    return {"since": since, "until": add_months(since, EXPERIMENT_MONTHS), "months": EXPERIMENT_MONTHS}


def is_removed_pattern(key: str) -> bool:
    return key in REMOVED_PATTERNS


def normalize_pattern_status(key: str, status: str | None, kept: bool = False) -> str:
    """把回測結果裡的型態狀態換成現在的四種（舊結果有 watch／out 或沒有 status）。

    移除清單裡的一律 removed；舊的 watch／out 沒有對應（沒有「觀察」）→ removed；
    live 但登記成模擬實驗的 → paper。"""
    if key in REMOVED_PATTERNS:
        return "removed"
    s = status or ("live" if kept else "removed")
    if s in ("watch", "out"):
        return "removed"
    if s == "live" and key in EXPERIMENTS:
        return "paper"
    return s if s in STATUS_NAMES else "removed"


def portfolio_status(pid: str, pattern_statuses: dict[str, str] | None = None) -> str | None:
    if pid in PORTFOLIO_STATUS:
        return PORTFOLIO_STATUS[pid]
    if pattern_statuses and pid in pattern_statuses:
        return pattern_statuses[pid]
    return "paper" if pid in EXPERIMENTS else None


# 顯示名稱（第七輪審查 M4）：同一個東西網站上只用一個名字，API 一律照這張表帶 name。
# key 是策略、模擬組合、模擬帳戶配法、型態的 id；沒列的照原本的名字（fallback）。
DISPLAY_NAMES = {
    # 台股 ETF：ETF 新買點＝全部跟規則＝ETF 換檔規則，統一叫「ETF 換檔規則」
    "etf": "ETF 換檔規則",
    "core_satellite": "核心加衛星（七成 ETF 換檔規則＋三成個股）",
    "breakout": "新高突破",
    "hold_0050": "一直拿 0050",
    "old_d6": "舊正二滿倉",
    # 模擬帳戶的配法（sim/paper.py 的 plans）
    "half": "一半照 ETF 換檔規則、一半一直拿 0050",
    "all": "全部照 ETF 換檔規則",
    "stocks": "核心加衛星（七成 ETF 換檔規則＋三成個股）",
    "hold0050": "一直拿 0050",
    "seventy": "七成照 ETF 換檔規則、三成一直拿 0050",
    # 美股
    "qqq_200ma": "QQQ 200 日線",
    "qld_vol": "QLD 波動度版",
    "tqqq_vol": "TQQQ 波動度版",
    "spy_bh": "SPY 一直拿",
    "qqq_bh": "QQQ 一直拿",
    # 研究中（1 月跑）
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
PLAN_BUCKET = {"stocks": "quant", "all": "quant", "hold0050": "long", "seventy": "quant"}


def display_name(key: str, fallback: str | None = None) -> str:
    """網站上這個 id 的名字；表上沒有就用 fallback（再沒有就用 id）。"""
    return DISPLAY_NAMES.get(key) or fallback or key


def label(key: str, fallback: str | None = None) -> dict:
    """API 每一列都帶的名字和長期／量化（bucket 沒登記的是 None，前端就不畫標籤）。"""
    b = BUCKET.get(key) or PLAN_BUCKET.get(key)
    return {"name": display_name(key, fallback), "bucket": b, "bucket_name": BUCKET_NAMES.get(b) if b else None}


def chart_signals(rows, pattern_status: dict[str, str]) -> list[dict]:
    """個股圖上的箭頭：只畫還在算的（實際下單 live、模擬實驗 paper），移除的和讀不到狀態的不畫。

    rows：picks 的列（date、pattern、kind…）；ETF 那一列（kind etf）是 ETF 換檔規則，算 live。
    pattern_status：型態 → 現在的狀態（API 用回測結果換好的 pattern_list）。移除清單裡的一律不畫，
    就算 pattern_status 寫錯也一樣。回傳的每一列多一個 status。"""
    out = []
    for r in rows:
        r = dict(r)
        pat = r.get("pattern")
        if r.get("kind") == "etf":
            st = "live"
        elif not pat or is_removed_pattern(pat):
            st = None
        else:
            st = pattern_status.get(pat)
        if st in ("live", "paper"):
            r["status"] = st
            out.append(r)
    return out
