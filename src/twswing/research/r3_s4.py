"""第三輪 S4 營收加速每月換股：照 config/r3_s4_registration.json（事前登記，已先單獨 commit）回測並判定。

    python -m twswing.research.r3_s4 --db data/twswing.sqlite          # 結果寫到 results/r3_s4.json
    python -m twswing.research.r3_s4 --db ... --force                  # 已經是同一份登記的正式結果也重跑覆寫
    python -m twswing.research.r3_s4 --db ... --data-source "研究資料下載 run 123"   # 記在結果裡的資料來源

為什麼是獨立模組、不是 r3.py 的 --only s4：S4 有自己的登記檔（不能改 r3_registration.json，它的 sha256 已經記在
results/r3.json）、自己的結果檔（results/r3_s4.json，不能動 results/r3.json）和自己的「不覆寫」規則（覆蓋不足的初步
結果可以重跑）。放進 r3.py 要讓它的 main 同時認兩套登記和兩個結果檔，S1～S3 已經凍結的程式路徑也會被改到。
這裡只 import r3.py 的共用零件（成本模型、限價成交、Market、成績、現行 ETF 規則的淨值），不改它。

凍結（登記的 freeze）：results/r3_s4.json 已經存在（不論初步或正式）時
- 記的登記 sha256 跟現在的登記檔不同（或讀不懂）→ 拒絕執行、非 0 結束（--force 也不行：結果出來之後登記一字不改）；
- sha256 相同而且是正式結果（月營收覆蓋足夠）→ 不重跑、不覆寫，印一行說明就結束（要重跑得加 --force）；
- sha256 相同而且是初步結果 → 資料補齊後可以直接重跑覆寫。
每次寫結果都帶上第一次結果（registration.first_result）的登記 sha256；正式結果要確認它跟現在的登記相同。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.analysis.panel import Panel
from twswing.research import r3
from twswing.research.r3 import CostModel, Market, Periods, Pos, json_safe, pf_value, stats, strip

ROOT = Path(__file__).resolve().parents[3]
REG_PATH = ROOT / "config" / "r3_s4_registration.json"
RESULTS_PATH = ROOT / "results" / "r3_s4.json"
BACKTEST_PATH = ROOT / "results" / "backtest.json"


def load_registration(path: str | Path = REG_PATH) -> tuple[dict, str]:
    return r3.load_registration(path)


def cost_models(reg: dict) -> dict[str, CostModel]:
    c = reg["costs"]
    base = CostModel("tw", c["commission_rate"], c["commission_discount"], c["min_commission"], c["stock_tax"],
                     c["etf_tax"], c["slippage"], c["slippage"], c["odd_lot_extra_slippage"], c["board_lot"])
    return {"tw": base,
            "tw_stress": replace(base, stock_slippage=c["stress_stock_slippage"], etf_slippage=c["stress_etf_slippage"])}


def r3_exe(reg: dict) -> dict:
    """r3.py 共用零件（run_weights）要的 execution 格式。"""
    e = reg["execution"]
    return {"tw_buy_limit_mult": e["buy_limit_mult"], "us_buy_limit_mult": 1.01, "us_sell_limit_mult": 0.97,
            "max_adv_fraction": e["max_adv_fraction"], "adv_days": e["adv_days"]}


# ---------- 換股日 ----------

def signal_days(dates: list[str], anchor_day: int = 10, after: int = 1) -> list[int]:
    """每月 anchor_day 日（含）以後第一個交易日，再往後 after 個交易日的位置（登記：10 日以後第一個交易日的下一個）。

    申報期限 10 日遇假日順延到下一個上班日；「10 日以後第一個交易日」可能就是延後的期限當天，所以再晚一個交易日。
    資料到不了那一天的月份沒有換股日。
    """
    out, seen = [], set()
    for i, d in enumerate(dates):
        ym = d[:7]
        if ym not in seen and int(d[8:10]) >= anchor_day:
            seen.add(ym)
            if i + after < len(dates):
                out.append(i + after)
    return out


def signal_days_from_reg(dates: list[str], cfg: dict) -> list[int]:
    sd = cfg["signal_day"]
    return signal_days(dates, sd["anchor_day_of_month_at_least"], sd["trading_days_after_anchor"])


# ---------- 月營收 ----------

def month_key(year: int, month: int) -> int:
    return int(year) * 12 + int(month) - 1


def known_on(pub_date: pd.Series, year: pd.Series, month: pd.Series, lag_days: int = 10) -> pd.Series:
    """可用日＝max(公布月份 1 日 + lag, 營收月份的下個月 1 日 + lag)。後一項只是防呆（資料的公布月份填錯時不偷看）。"""
    pub = pd.to_datetime(pub_date) + pd.Timedelta(days=lag_days)
    k = year.astype(int) * 12 + month.astype(int)  # 下個月（0 起算的月份序號 + 1）
    nxt = pd.to_datetime(pd.DataFrame({"year": k // 12, "month": k % 12 + 1, "day": 1})) + pd.Timedelta(days=lag_days)
    return pd.Series(np.maximum(pub.to_numpy("datetime64[D]"), nxt.to_numpy("datetime64[D]")), index=pub_date.index)


@dataclass
class RevenueTable:
    """月份 × 股票的營收和可用日（日曆月份對齊；沒有的格子 rev 是 NaN、known 是 NaT）。"""
    m0: int  # 第 0 列的月份序號（year × 12 + month − 1）
    ids: list[str]
    rev: np.ndarray
    known: np.ndarray  # datetime64[D]


def revenue_table(revenue: pd.DataFrame, ids: list[str], lag_days: int = 10) -> RevenueTable:
    r = revenue.copy()
    r["stock_id"] = r["stock_id"].astype(str)
    r = r[r["stock_id"].isin(set(ids))]
    n = len(ids)
    if r.empty:
        return RevenueTable(0, list(ids), np.full((0, n), np.nan), np.full((0, n), np.datetime64("NaT", "D"), "datetime64[D]"))
    r["revenue_year"] = r["revenue_year"].astype(int)
    r["revenue_month"] = r["revenue_month"].astype(int)
    # 同一個營收月份有多筆：用公布月份最晚的一筆（數值和可用日都用它，保守）
    r = r.sort_values("date").drop_duplicates(["stock_id", "revenue_year", "revenue_month"], keep="last")
    r["mk"] = r["revenue_year"] * 12 + r["revenue_month"] - 1
    r["known"] = known_on(r["date"], r["revenue_year"], r["revenue_month"], lag_days)
    m0, m1 = int(r["mk"].min()), int(r["mk"].max())
    col = {s: j for j, s in enumerate(ids)}
    rev = np.full((m1 - m0 + 1, n), np.nan)
    known = np.full((m1 - m0 + 1, n), np.datetime64("NaT", "D"), dtype="datetime64[D]")
    rows = (r["mk"] - m0).to_numpy(int)
    cols = r["stock_id"].map(col).to_numpy(int)
    rev[rows, cols] = pd.to_numeric(r["revenue"], errors="coerce").to_numpy(float)
    known[rows, cols] = r["known"].to_numpy("datetime64[D]")
    return RevenueTable(m0, list(ids), rev, known)


def growth_at(table: RevenueTable, day: str, g3_months: int = 3, g12_months: int = 12, lag: int = 12) -> dict:
    """訊號日 day 收盤時已知的 g3、g12（算不出來是 NaN）和「前一個月的營收已可用」。

    最新月份固定是 day 所在月份的前一個月；用到的每個月份都要有數值、而且可用日 ≤ day。
    """
    n = len(table.ids)
    t = np.datetime64(day, "D")
    m = month_key(int(day[:4]), int(day[5:7])) - 1
    idx = m - table.m0

    def ok_rows(rows):
        rows = list(rows)
        if not rows or min(rows) < 0 or max(rows) >= table.rev.shape[0]:
            return np.zeros(n, bool)
        v, k = table.rev[rows], table.known[rows]
        return (np.isfinite(v) & (k <= t)).all(axis=0)

    def total(rows):
        rows = [x for x in rows if 0 <= x < table.rev.shape[0]]
        return np.nansum(table.rev[rows], axis=0) if rows else np.zeros(n)

    def growth(span):
        cur = range(idx - span + 1, idx + 1)
        prev = range(idx - span + 1 - lag, idx + 1 - lag)
        ok = ok_rows(list(cur) + list(prev))
        num, den = total(cur), total(prev)
        with np.errstate(divide="ignore", invalid="ignore"):
            g = num / den - 1
        return np.where(ok & (den > 0), g, np.nan)

    latest = ok_rows([idx])
    return {"g3": growth(g3_months), "g12": growth(g12_months), "has_latest": latest}


# ---------- 選股 ----------

@dataclass
class Rotation:
    """S4 換股要的東西。signals：市場日位置 → 第幾個換股日；後面的陣列都是「換股日 × 股票」。ids 要照代號排好。"""
    mkt: Market
    signals: dict[int, int]
    g3: np.ndarray
    g12: np.ndarray
    pool: np.ndarray
    ma_ok: np.ndarray
    traded: np.ndarray
    _cache: dict = field(default_factory=dict, repr=False)

    def eligible(self, s: int, y: float) -> np.ndarray:
        g3, g12 = self.g3[s], self.g12[s]
        with np.errstate(invalid="ignore"):
            return self.pool[s] & self.ma_ok[s] & np.isfinite(g3) & np.isfinite(g12) & (g3 > g12) & (g3 > y)

    def ranked(self, s: int, y: float) -> np.ndarray:
        """符合全部條件的股票，g3 由大到小，同分用代號（ids 已經照代號排）。"""
        key = (s, y)
        if key not in self._cache:
            idx = np.flatnonzero(self.eligible(s, y))
            self._cache[key] = idx[np.lexsort((idx, -self.g3[s, idx]))]
        return self._cache[key]


def pick_new(cand: list[int], free: int, g3_row: np.ndarray, rng: np.random.Generator | None = None) -> list[int]:
    """從排好的候選 cand 取 free 檔。rng 有給時，只打亂剛好卡在第 free 名的同分候選；回傳照原本排名順序。"""
    if free <= 0:
        return []
    if len(cand) <= free:
        return list(cand)
    v = g3_row[cand[free - 1]]
    if rng is None or g3_row[cand[free]] != v:  # 第 free 名跟下一名不同分：沒有卡住的同分
        return list(cand[:free])
    better = [j for j in cand if g3_row[j] > v]
    tied = [j for j in cand if g3_row[j] == v]  # 照代號（cand 同分時照代號排）
    chosen = set(better) | set(rng.choice(tied, size=free - len(better), replace=False).tolist())
    return [j for j in cand if j in chosen]


def rebalance_plan(rot: Rotation, s: int, y: float, k: int, held: list[int], keep_mult: int = 2,
                   rng: np.random.Generator | None = None) -> tuple[list[int], list[int], list[int]]:
    """換股日 s 收盤後的決定：(留下, 要賣, 要買)。持股在名單前 keep_mult×K 名才留；空位從名單由上往下補。"""
    ranked = rot.ranked(s, y)
    top = set(ranked[:keep_mult * k].tolist())
    keep = [j for j in held if j in top]
    sell = [j for j in held if j not in top]
    cand = [int(j) for j in ranked if j not in held and rot.traded[s, j]]
    return keep, sell, pick_new(cand, k - len(keep), rot.g3[s], rng)


def run_rotation(rot: Rotation, y: float, k: int, *, costs: CostModel, exe: dict, start: int, end: int,
                 capital: float, keep_mult: int = 2, rng: np.random.Generator | None = None
                 ) -> tuple[pd.Series, list[dict], list[str]]:
    """換股日收盤決定，隔天開盤先賣後買；月中不出場。回傳 (每日淨值, 已平倉交易, 換股次數的日期)。

    賣：開盤市價（跌停價限價）；鎖跌停、停牌順延到下一個能賣的交易日。
    買：限價＝訊號日原始收盤 × buy_limit_mult；開盤漲停不買；沒成交那一格當月放現金。
    每格預算＝訊號日收盤淨值 ÷ K，不超過現金和訊號日 20 日平均成交值 × max_adv_fraction。
    """
    mkt = rot.mkt
    cash = float(capital)
    pos: dict[int, Pos] = {}
    sells: set[int] = set()
    buys: list[tuple[int, float]] = []
    exec_day = -1
    curve, trades, rebalances = [], [], []
    for i in range(start, end + 1):
        traded_today = False
        for j in sorted(sells):
            p = pos[j]
            if not np.isfinite(mkt.open[i, j]) or mkt.locked_limit_down(i, j):
                continue
            fill = mkt.raw(mkt.open, i, j)
            proceeds = costs.sell_proceeds(mkt.ids[j], p.units * mkt.factor[i, j], fill)
            cash += proceeds
            trades.append({"sid": mkt.ids[j], "entry": mkt.dates[p.entry_i], "exit": mkt.dates[i],
                           "hold": i - p.entry_i, "pnl": proceeds - p.cost, "ret": proceeds / p.cost - 1})
            del pos[j]
            sells.discard(j)
            traded_today = True
        for j, budget in buys:
            if j in pos or i == 0 or not np.isfinite(mkt.open[i, j]) or mkt.opens_limit_up(i, j):
                continue
            limit = mkt.close[i - 1, j] / mkt.factor[i - 1, j] * exe["buy_limit_mult"]
            fill = r3.limit_buy_fill(mkt.raw(mkt.open, i, j), mkt.raw(mkt.low, i, j), limit)
            if fill is None:
                continue
            b = min(budget, cash)
            if mkt.adv is not None and np.isfinite(mkt.adv[i - 1, j]):
                b = min(b, exe["max_adv_fraction"] * mkt.adv[i - 1, j])
            n = costs.max_shares(mkt.ids[j], b, fill)
            if n <= 0:
                continue
            spent = costs.buy_cost(mkt.ids[j], n, fill)
            cash -= spent
            pos[j] = Pos(j, n / mkt.factor[i, j], spent, i)
            traded_today = True
        buys = []
        if i == exec_day and traded_today:
            rebalances.append(mkt.dates[i])
        equity = cash + sum(p.units * mkt.close_ffill[i, p.j] for p in pos.values())
        curve.append(equity)
        s = rot.signals.get(i)
        if s is not None and i < end:
            _, sell, new = rebalance_plan(rot, s, y, k, sorted(pos), keep_mult, rng)
            sells = set(sell)  # 還沒賣掉的（鎖跌停）這次又在前 2K 名就改成留下
            buys = [(j, equity / k) for j in new]
            exec_day = i + 1
    return pd.Series(curve, index=mkt.dates[start:end + 1], dtype=float), trades, rebalances


# ---------- 準備資料 ----------

def is_excluded_industry(industry, words: list[str]) -> bool:
    return isinstance(industry, str) and any(w in industry for w in words)


def is_blank_industry(industry) -> bool:
    return not (isinstance(industry, str) and industry.strip())


def blank_rule_reason(stock_id: str, industry, rules: dict) -> str | None:
    """下市股產業別空白的補充規則（登記 S4.universe.blank_industry_rules）。回傳排除原因，不排除回 None。

    - 代號 91xx：存託憑證，不管產業別寫什麼都排除（排名前就拿掉，不是普通股）
    - 產業別空白而代號 28xx：當金融業排除（跟金融業一樣，取前 N 名之後拿掉）
    """
    sid = str(stock_id)
    if sid.startswith(tuple(rules["always_exclude_prefixes"])):
        return "代號 91xx：存託憑證，一律排除"
    if is_blank_industry(industry) and sid.startswith(tuple(rules["blank_industry_financial_prefixes"])):
        return "產業別空白、代號 28xx：當金融業排除"
    return None


@dataclass
class S4Data:
    rot: Rotation
    coverage: dict
    pool_ew: pd.Series  # 同標的池等權（只報告）
    stock_count: int
    sig_pos: list[int] = field(default_factory=list)
    # 每個交易日 × 股票（E7 換股日錯開時用錯開之後那天的）
    pool_full: np.ndarray | None = None
    ma_full: np.ndarray | None = None
    traded_full: np.ndarray | None = None
    rule_excluded: list[dict] = field(default_factory=list)  # 因產業別空白規則被排除的股票（只報告）
    blank_in_pool: list[dict] = field(default_factory=list)  # 產業別空白、曾進標的池的股票（只報告）
    stock_count_with_shifts: int = 0  # 加上「只在 E7 錯開之後那天進過標的池」的股票


def e7_shifts(reg: dict) -> list[int]:
    """E7 第 i 次（i＝0…runs−1）的換股日錯開天數 (i mod 10)。"""
    return [i % 10 for i in range(reg["thresholds"]["E7"]["runs"])]


def shifted_positions(sig_pos: list[int], shifts, n_dates: int) -> list[int]:
    """原換股日加上每種錯開之後那天（超出資料的不算）的位置，排好、不重複。"""
    return sorted({i + sh for i in sig_pos for sh in {0, *shifts} if i + sh < n_dates})


def shifted_rotation(d: S4Data, shift: int) -> Rotation:
    """E7：每個換股訊號日往後錯開 shift 個交易日。g3、g12 沿用原換股日的（原換股日已知的營收，錯開之後那天一定也已知，
    不會用到更晚才公布的）；標的池、均線條件、有沒有成交用錯開之後那天的。錯開之後超出資料的換股日拿掉。"""
    rot = d.rot
    if shift == 0:
        return Rotation(rot.mkt, dict(rot.signals), rot.g3, rot.g12, rot.pool, rot.ma_ok, rot.traded)
    T = len(rot.mkt.dates)
    S, N = rot.g3.shape
    pool, ma_ok, traded = np.zeros((S, N), bool), np.zeros((S, N), bool), np.zeros((S, N), bool)
    signals = {}
    for s, i in enumerate(d.sig_pos):
        j = i + shift
        if j >= T:
            continue
        signals[j] = s
        pool[s], ma_ok[s], traded[s] = d.pool_full[j], d.ma_full[j], d.traded_full[j]
    return Rotation(rot.mkt, signals, rot.g3, rot.g12, pool, ma_ok, traded)


def coverage_summary(rows: list[dict], cfg: dict) -> dict:
    """rows：每個換股日的 date、pool、pool_latest、pool_computable、market、market_latest。"""
    if not rows:
        return {"signal_days": 0, "sufficient": False, "reason": "沒有換股日", "per_signal": []}
    df = pd.DataFrame(rows)
    pool_ratio = (df["pool_latest"] / df["pool"].where(df["pool"] > 0)).fillna(0.0)
    comp = (df["pool_computable"] / df["pool"].where(df["pool"] > 0)).fillna(0.0)
    mkt = (df["market_latest"] / df["market"].where(df["market"] > 0)).fillna(0.0)
    med, low = float(pool_ratio.median()), float(pool_ratio.min())
    ok = med >= cfg["median_at_least"] and low >= cfg["min_at_least"]
    reason = None if ok else (f"標的池有前一個月營收的比例：中位數 {med:.1%}（要 ≥ {cfg['median_at_least']:.0%}）、"
                              f"最低 {low:.1%}（{df['date'].iloc[int(pool_ratio.idxmin())]}，要 ≥ {cfg['min_at_least']:.0%}）")
    return {"signal_days": len(df), "pool_median": round(med, 4), "pool_min": round(low, 4),
            "pool_min_date": str(df["date"].iloc[int(pool_ratio.idxmin())]),
            "pool_computable_median": round(float(comp.median()), 4),
            "market_median": round(float(mkt.median()), 4), "market_min": round(float(mkt.min()), 4),
            "thresholds": {"median_at_least": cfg["median_at_least"], "min_at_least": cfg["min_at_least"]},
            "sufficient": bool(ok), "reason": reason,
            "per_signal": [{**r, "pool_ratio": round(float(x), 4)} for r, x in zip(rows, pool_ratio)]}


def pool_equal_weight(close_ffill: np.ndarray, pool: np.ndarray, signals: dict[int, int], dates: list[str]) -> pd.Series:
    """換股日收盤照當時標的池等權配置，持有到下一個換股日（中間不再平衡），用收盤價、不計成本。"""
    first = min(signals) if signals else len(dates)
    eq, vals, out = 1.0, None, []
    for i in range(first, len(dates)):
        if vals is not None:
            with np.errstate(divide="ignore", invalid="ignore"):
                g = close_ffill[i, members] / close_ffill[i - 1, members]
            vals = vals * np.where(np.isfinite(g), g, 1.0)
            eq = float(vals.sum()) if len(vals) else eq
        s = signals.get(i)
        if s is not None:
            members = np.flatnonzero(pool[s] & np.isfinite(close_ffill[i]))
            vals = np.full(len(members), eq / len(members)) if len(members) else np.zeros(0)
        out.append(eq)
    return pd.Series(out, index=dates[first:], dtype=float)


def prepare_s4(panel: Panel, revenue: pd.DataFrame, industry: dict[str, str], reg: dict, log=print) -> S4Data:
    cfg, uni = reg["S4"], reg["S4"]["universe"]
    exe = reg["execution"]
    dates = [str(d) for d in panel.dates]
    rules = uni["blank_industry_rules"]
    all_stocks = panel.stocks()
    reason = {s: blank_rule_reason(s, industry.get(s), rules) for s in all_stocks}
    dr = {s for s in all_stocks if s.startswith(tuple(rules["always_exclude_prefixes"]))}
    stocks = [s for s in all_stocks if s not in dr]  # 91xx 存託憑證：排名前就拿掉
    nonfin = [s for s in stocks if not is_excluded_industry(industry.get(s), uni["exclude_industry_contains"])
              and reason[s] is None]
    traded_all = panel.close[all_stocks].notna()
    avg_all = r3.avg_turnover(panel.turnover[all_stocks].fillna(0.0), traded_all, exe["adv_days"],
                              exe["adv_min_traded_days"])
    top_raw = r3.top_n_mask(avg_all[stocks], uni["top_n"])  # 先在全部普通股（不含 91xx）取前 N
    top = top_raw[nonfin]  # 再拿掉金融業（含產業別空白的 28xx）
    sig_pos = [i for i in signal_days_from_reg(dates, cfg) if dates[i] >= reg["periods"]["in_sample"][0]]
    sig_dates = [dates[i] for i in sig_pos]
    top_sig = top.iloc[sig_pos].to_numpy(bool)
    ids_sig = sorted(np.array(nonfin)[top_sig.any(axis=0)].tolist()) if sig_pos else []
    # E7 錯開換股日時標的池用錯開之後那天的：要算營收、建 Market 的股票是原換股日和錯開 1～9 個交易日那些日子
    # 曾進標的池的聯集（只在錯開之後那天進前 N 名的股票也要選得到）。原換股日不在標的池的股票 pool 是 False，
    # 不錯開的主結果不受影響；覆蓋率、產業別空白清單照舊只看原換股日。
    all_pos = shifted_positions(sig_pos, e7_shifts(reg), len(dates))
    top_any = top.iloc[all_pos].to_numpy(bool).any(axis=0) if all_pos else np.zeros(len(nonfin), bool)
    ids = sorted(np.array(nonfin)[top_any].tolist()) if sig_pos else []
    log(f"S4 標的池：{len(sig_pos)} 個換股日、曾進標的池的非金融普通股 {len(ids_sig)} 檔"
        f"（加上只在 E7 錯開之後那天進過的共 {len(ids)} 檔；普通股 {len(all_stocks)} 檔，"
        f"排除金融業 {len(stocks) - len(nonfin)} 檔、91xx {len(dr)} 檔）")
    # 只報告：因產業別空白規則被排除的股票；沒有這條規則時（91xx 也一起排名）會進標的池的換股日數
    top_norule = r3.top_n_mask(avg_all, uni["top_n"]).iloc[sig_pos] if sig_pos else None
    rule_excluded = []
    for sid in sorted(s for s in all_stocks if reason[s]):
        days = int(top_norule[sid].sum()) if top_norule is not None else 0
        rule_excluded.append({"stock_id": sid, "name": panel.names.get(sid), "industry": industry.get(sid),
                              "reason": reason[sid], "pool_signal_days_without_rule": days})
    blank_in_pool = [{"stock_id": sid, "name": panel.names.get(sid),
                      "pool_signal_days": int(top_sig[:, nonfin.index(sid)].sum())}
                     for sid in ids_sig if is_blank_industry(industry.get(sid))]
    table = revenue_table(revenue, nonfin, cfg["revenue"]["publish_lag_days"])
    col_all = {s: j for j, s in enumerate(nonfin)}
    pick = np.array([col_all[s] for s in ids], dtype=int)
    close_nf = panel.close[nonfin].to_numpy(float)
    S, N = len(sig_pos), len(ids)
    g3, g12 = np.full((S, N), np.nan), np.full((S, N), np.nan)
    has_latest = np.zeros((S, N), bool)
    cov_rows = []
    for s, (i, d) in enumerate(zip(sig_pos, sig_dates)):
        gr = growth_at(table, d, cfg["g3_months"], cfg["g12_months"], cfg["yoy_lag_months"])
        g3[s], g12[s], has_latest[s] = gr["g3"][pick], gr["g12"][pick], gr["has_latest"][pick]
        in_pool = top_sig[s]
        computable = np.isfinite(gr["g3"]) & np.isfinite(gr["g12"])
        trading = np.isfinite(close_nf[i])
        cov_rows.append({"date": d, "pool": int(in_pool.sum()), "pool_latest": int((in_pool & gr["has_latest"]).sum()),
                         "pool_computable": int((in_pool & computable).sum()), "market": int(trading.sum()),
                         "market_latest": int((trading & gr["has_latest"]).sum())})
    coverage = coverage_summary(cov_rows, reg["coverage"])
    mkt = r3.market_from_panel(panel, ids, exe["adv_days"])
    c = panel.close[ids].ffill()
    ma = r3.sma(c, cfg["trend_ma"])
    ma_full = ((c > ma) & (ma > ma.shift(cfg["trend_ma_rising_lookback"]))).to_numpy(bool)
    traded_full = panel.close[ids].notna().to_numpy(bool)
    pool_full = top[ids].to_numpy(bool) if ids else np.zeros((len(dates), 0), bool)
    rot = Rotation(mkt, {i: s for s, i in enumerate(sig_pos)}, g3, g12, pool_full[sig_pos], ma_full[sig_pos],
                   traded_full[sig_pos])
    ew = pool_equal_weight(mkt.close_ffill, rot.pool, rot.signals, mkt.dates)
    return S4Data(rot, coverage, ew, len(ids_sig), sig_pos, pool_full, ma_full, traded_full, rule_excluded,
                  blank_in_pool, len(ids))


# ---------- 回測、成績 ----------

def window_stats(curve: pd.Series, trades: list[dict], rebalances: list[str], start: str, end: str | None) -> dict:
    out = stats(curve, trades, start, end)
    out["rebalances"] = sum(1 for d in rebalances if d >= start and (end is None or d <= end))
    return out


def evaluate_s4(run, mkt: Market, per: Periods, offset: int = 0) -> dict:
    """run(start_i, end_i) → (淨值, 交易, 換股日期)。樣本內起點一路跑（切樣本內、兩半、樣本外 b），2022 新資金（a）。"""
    last = len(mkt.dates) - 1
    curve, trades, reb = run(mkt.index_from(per.is_start) + offset, last)
    out = {"in_sample": window_stats(curve, trades, reb, per.is_start, per.is_end),
           "halves": {k: window_stats(curve, trades, reb, a, b) for k, (a, b) in per.halves.items()},
           "oos_continuous": window_stats(curve, trades, reb, per.oos_start, None)}
    c2, t2, r2 = run(mkt.index_from(per.oos_start) + offset, last)
    out["oos_new"] = window_stats(c2, t2, r2, per.oos_start, None)
    out["_curve"] = curve
    return out


HALF = {"first": "前半", "second": "後半"}


def judge_e3a(r: dict, bench: dict, th: dict) -> list[str]:
    """E3a 排名型（樣本內）：全期和兩半年化都贏 0050；PF ≥ 1.2；Sharpe ≥ 0050；換股次數 ≥ 60。"""
    out = []
    a, b = r["in_sample"], bench["in_sample"]
    for name, s, bb in [("樣本內", a, b)] + [(f"樣本內{HALF.get(k, k)}", r["halves"][k], bench["halves"][k])
                                             for k in r["halves"]]:
        if not s["cagr"] > bb["cagr"]:
            out.append(f"{name}年化 {s['cagr']:.1%} 沒贏 0050 的 {bb['cagr']:.1%}")
    if pf_value(a) < th["is_pf"]:
        out.append(f"樣本內 PF {pf_value(a):.2f} < {th['is_pf']}")
    if a["sharpe"] < b["sharpe"]:
        out.append(f"樣本內 Sharpe {a['sharpe']:.2f} < 0050 的 {b['sharpe']:.2f}")
    if (a.get("rebalances") or 0) < th["min_rebalances"]:
        out.append(f"樣本內換股 {a.get('rebalances') or 0} 次，少於 {th['min_rebalances']}")
    return out


def judge_e4(r: dict, th: dict) -> list[str]:
    pf = pf_value(r["stress"])
    return [] if pf >= th["stress_is_pf"] else [f"壓力成本下樣本內 PF {pf:.2f} < {th['stress_is_pf']}"]


def judge_e6(r: dict, bench: dict, th: dict) -> list[str]:
    out = []
    for key, name in (("oos_new", "樣本外（2022 起新資金）"), ("oos_continuous", "樣本外（一路跑切 2022 後）")):
        a, b = r[key], bench[key]
        if pf_value(a) < th["oos_pf"]:
            out.append(f"{name} PF {pf_value(a):.2f} < {th['oos_pf']}")
        need = b["cagr"] * th["oos_cagr_vs_0050_ratio"]
        if a["cagr"] < need:
            out.append(f"{name}年化 {a['cagr']:.1%} < 0050 同期一半 {need:.1%}")
        need_s = b["sharpe"] * th["oos_sharpe_vs_0050_ratio"]
        if a["sharpe"] < need_s:
            out.append(f"{name} Sharpe {a['sharpe']:.2f} < 0050 同期一半 {need_s:.2f}")
    return out


def select_main(rows: list[dict], min_rebalances: int) -> int:
    """樣本內換股次數夠的格點中 Sharpe 最高；都不夠就取 Sharpe 最高。同分取格點順序在前。"""
    ok = [k for k, r in enumerate(rows) if (r["in_sample"].get("rebalances") or 0) >= min_rebalances] \
        or list(range(len(rows)))
    return min(ok, key=lambda k: (-rows[k]["in_sample"]["sharpe"], k))


def account_check(base: pd.Series, sleeve: pd.Series, bench0050: pd.Series, frac: float, th: dict,
                  start: str, end: str) -> dict:
    """E8 近似：帳戶＝(1−s)×現行 ETF 規則 + s×S4（每天固定比例），跟同比例 s 放 0050 比。"""
    rb = base.loc[start:end].pct_change().fillna(0)
    rs = sleeve.reindex(rb.index).ffill().pct_change().fillna(0)
    r50 = bench0050.reindex(rb.index).ffill().pct_change().fillna(0)

    def sm(r):
        cur = (1 + r).cumprod()
        sh = float(r.mean() / r.std() * np.sqrt(250)) if r.std() > 0 else 0.0
        return {"sharpe": round(sh, 3), "max_drawdown": round(float((cur / cur.cummax() - 1).min()), 4)}

    a, c = sm((1 - frac) * rb + frac * rs), sm((1 - frac) * rb + frac * r50)
    mb = monthly_returns(bench0050.loc[start:end])
    ex_s = (monthly_returns(sleeve.loc[start:end]) - mb).dropna()
    ex_r = (monthly_returns(base.loc[start:end]) - mb).dropna()
    corr = float(ex_s.corr(ex_r)) if len(ex_s) > 2 else float("nan")
    reasons = []
    if not a["sharpe"] > c["sharpe"]:
        reasons.append(f"放進帳戶（{frac:.0%}）Sharpe {a['sharpe']:.2f} 沒高於同比例放 0050 的 {c['sharpe']:.2f}")
    if a["max_drawdown"] < c["max_drawdown"] - th["max_extra_drawdown"]:
        reasons.append(f"放進帳戶（{frac:.0%}）最大跌幅 {a['max_drawdown']:.1%} 比同比例放 0050 的 "
                       f"{c['max_drawdown']:.1%} 多超過 3 個百分點")
    if np.isfinite(corr) and corr >= th["corr_limit"]:
        reasons.append(f"扣 0050 後月報酬跟現行 ETF 規則相關 {corr:.2f} ≥ {th['corr_limit']}")
    return {"fraction": frac, "with_s4": a, "with_0050": c, "corr_vs_rule": r3._r(corr, 3), "reasons": reasons}


def monthly_returns(s: pd.Series) -> pd.Series:
    x = s.copy()
    x.index = pd.to_datetime(x.index)
    return x.groupby(x.index.to_period("M")).last().pct_change().dropna()


def breakout_corr(s4_curve: pd.Series, bench_curve: pd.Series, per: Periods, path: Path = BACKTEST_PATH) -> dict:
    """扣 0050 後的月報酬跟新高突破的相關（只報告）。新高突破、它的 0050 都取 results/backtest.json（main 資料庫跑的）。"""
    try:
        bt = json.loads(Path(path).read_text(encoding="utf-8"))
        ports = {p["id"]: p for p in bt.get("portfolios", [])}
        bo, h50 = ports["breakout"]["monthly"], ports["hold_0050"]["monthly"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return {"note": f"讀不到 {Path(path).name} 的新高突破月淨值（{type(e).__name__}），沒算"}

    def mser(rows):
        s = pd.Series({pd.Period(m, "M"): float(v) for m, v in rows}).sort_index()
        return s.pct_change().dropna()

    ex_bo = mser(bo) - mser(h50)
    ex_s4 = monthly_returns(s4_curve) - monthly_returns(bench_curve)
    both = pd.concat([ex_s4.rename("s4"), ex_bo.rename("bo")], axis=1).dropna()
    is_end = pd.Period(per.is_end[:7], "M")
    ins = both[both.index <= is_end]

    def c(df):
        return r3._r(float(df["s4"].corr(df["bo"])), 3) if len(df) > 2 else None

    return {"in_sample": c(ins), "all": c(both), "months_in_sample": len(ins), "months_all": len(both),
            "source": "results/backtest.json 的 breakout、hold_0050 月底淨值（main 資料庫跑的）", "note": "只報告，不判定"}


def distinct_paths(runs: list[dict], part: str) -> int:
    """part 那一段交易路徑不同的次數：用已平倉交易的 PF、筆數、換股次數一起比（四捨五入到 1e-9）。
    不用年化、Sharpe：起始日錯開時，光是前面多放幾天現金就會讓它們不同，但交易其實一樣。"""
    def val(v):
        return round(float(v), 9) if isinstance(v, (int, float)) else str(v)

    return len({tuple(val(r[part].get(k)) for k in ("profit_factor", "trades", "rebalances")) for r in runs})


def path_summary(runs: list[dict], bench: dict, th: dict, pct10_pf: float, meta: list[dict] | None = None) -> dict:
    """20 次每個數字取中位數，中位數過 E3a 和兩種樣本外；第 2 差那次的 PF（樣本內、兩種樣本外各自）≥ pct10_pf。
    meta：每次的 seed、錯開方式（寫進 per_run）。"""
    keys = ["cagr", "max_drawdown", "sharpe", "total_return", "trades", "profit_factor", "rebalances"]

    def med_dict(*path):
        out = {}
        for k in keys:
            vals = []
            for r in runs:
                x = r
                for p in path:
                    x = x[p]
                v = pf_value(x) if k == "profit_factor" else x.get(k)
                if v is not None:
                    vals.append(float(v))
            out[k] = float(np.median(vals)) if vals else None
        return out

    median = {"in_sample": med_dict("in_sample"), "halves": {h: med_dict("halves", h) for h in runs[0]["halves"]},
              "oos_new": med_dict("oos_new"), "oos_continuous": med_dict("oos_continuous")}
    reasons = [f"路徑測試中位數：{x}" for x in judge_e3a(median, bench, th["E3a"]) + judge_e6(median, bench, th["E6"])]
    pct10 = {}
    for part in ("in_sample", "oos_new", "oos_continuous"):
        v = sorted(pf_value(r[part]) for r in runs)
        pct10[part] = v[1] if len(v) > 1 else v[0]
        if pct10[part] < pct10_pf:
            reasons.append(f"路徑測試第 10 百分位（第 2 差）{part} PF {pct10[part]:.2f} < {pct10_pf}")
    meta = meta or [{"seed": i} for i in range(len(runs))]
    return {"runs": len(runs), "median": json_safe(median), "pct10_pf": json_safe(pct10), "reasons": reasons,
            "distinct_paths": {p: distinct_paths(runs, p) for p in ("in_sample", "oos_new", "oos_continuous")},
            "per_run": [{**meta[i], "in_sample_pf": json_safe(pf_value(r["in_sample"])),
                         "oos_new_pf": json_safe(pf_value(r["oos_new"])),
                         "oos_continuous_pf": json_safe(pf_value(r["oos_continuous"])),
                         "in_sample_rebalances": r["in_sample"]["rebalances"]} for i, r in enumerate(runs)]}


def dd_caps(mdd: float, caps: list[float]) -> dict:
    return {f"{c:.0%}": bool(abs(mdd) <= c) for c in caps}


def verdict(reasons: list[str], notes: list[str], reg: dict, coverage_ok: bool, pending: str | None = None) -> dict:
    names = reg["status_names"]
    if pending:
        return {"pass": None, "status": f"待定：{pending}", "reasons": reasons, "notes": notes}
    if not coverage_ok:
        return {"pass": None, "status": names["preliminary"], "reasons": reasons or ["登記的門檻（不含資料完整度）都過"],
                "notes": notes}
    ok = not reasons
    return {"pass": ok, "status": names["pass"] if ok else names["fail"],
            "reasons": reasons or ["登記的門檻全部通過"], "notes": notes}


def base_curves(panel: Panel, reg: dict, base_reg: dict, cm: dict) -> tuple[pd.Series, pd.Series, dict]:
    """現行 ETF 規則（0050 版，規則參數取原登記檔的 S1）和 0050 一直抱，都從 S4 樣本內起點一路跑；0050 各段成績。"""
    p = reg["periods"]
    shim = {"S1": base_reg["S1"], "execution": r3_exe(reg), "capital": reg["capital"],
            "periods": {"tw": {"in_sample": p["in_sample"], "halves": p["halves"],
                               "out_of_sample_start": p["out_of_sample_start"]}}}
    return r3.s1_base_curves(panel, shim, {"tw": cm["tw"]})


def run_s4(panel: Panel, revenue: pd.DataFrame, industry: dict[str, str], reg: dict, base_reg: dict,
           backtest_path: Path = BACKTEST_PATH, log=print) -> dict:
    cfg, th = reg["S4"], reg["thresholds"]
    exe, cap = reg["execution"], reg["capital"]
    per = Periods.of(reg["periods"])
    cm = cost_models(reg)
    d = prepare_s4(panel, revenue, industry, reg, log)
    cov = d.coverage
    log(f"S4 月營收覆蓋：標的池中位數 {cov.get('pool_median', 0):.1%}、最低 {cov.get('pool_min', 0):.1%}"
        f"（{cov.get('pool_min_date')}）→ {'足夠' if cov['sufficient'] else '不足（只能算初步）'}")
    rot, mkt = d.rot, d.rot.mkt
    keep_mult = cfg["keep_rank_mult"]

    def runner(y, k, costs, seed=None, rot_=None):
        r_ = rot if rot_ is None else rot_

        def go(a, b):
            rng = None if seed is None else np.random.default_rng(seed)
            return run_rotation(r_, y, k, costs=costs, exe=exe, start=a, end=b, capital=cap, keep_mult=keep_mult,
                                rng=rng)
        return go

    base_curve, bench_curve, bench = base_curves(panel, reg, base_reg, cm)
    rows = []
    for y in cfg["grid"]["g3_above"]:
        for k in cfg["grid"]["top_k"]:
            r = evaluate_s4(runner(y, k, cm["tw"]), mkt, per)
            a, b = mkt.index_from(per.is_start), mkt.index_to(per.is_end)
            cv, tr, rb = runner(y, k, cm["tw_stress"])(a, b)
            r["stress"] = window_stats(cv, tr, rb, per.is_start, per.is_end)
            r["params"], r["label"] = {"g3_above": y, "top_k": k}, f"g3 > {y:.0%}、{k} 檔"
            r["is_reasons"] = judge_e3a(r, bench, th["E3a"]) + judge_e4(r, th["E4"])
            r["oos_reasons"] = judge_e6(r, bench, th["E6"])
            rows.append(r)
            s = r["in_sample"]
            log(f"S4 {r['label']}：樣本內年化 {s['cagr']:.1%} 跌幅 {s['max_drawdown']:.0%} Sharpe {s['sharpe']} "
                f"PF {s['profit_factor']} 換股 {s['rebalances']} 次；樣本外 {r['oos_new']['cagr']:.1%}／"
                f"{r['oos_continuous']['cagr']:.1%}")
    mi = select_main(rows, th["E3a"]["min_rebalances"])
    for k_, r in enumerate(rows):
        r["main"] = k_ == mi
    main = rows[mi]
    y_main, k_main = main["params"]["g3_above"], main["params"]["top_k"]
    reasons = main["is_reasons"] + main["oos_reasons"] + r3.grid_checks(
        rows, mi, ["g3_above", "top_k"], above=th["E3_grid"]["neighbors_pass_fraction_above"])

    acct = {}
    for v, frac in th["E8"]["fractions"].items():
        acct[v] = account_check(base_curve, main["_curve"], bench_curve, frac, th["E8"], per.is_start, per.is_end)
        acct[v]["drawdown_caps"] = dd_caps(acct[v]["with_s4"]["max_drawdown"], th["drawdown_caps_reported"])
    reasons += acct[th["E8"]["main"]]["reasons"]

    e7 = th["E7"]
    if k_main == e7["only_when_main_top_k"]:
        # 判定用：換股日往後錯開 (i mod 10) 個交易日，營收用原換股日的，種子 i；起點不錯開
        shifts = e7_shifts(reg)
        rots = {sh: shifted_rotation(d, sh) for sh in sorted(set(shifts))}
        runs = [strip(evaluate_s4(runner(y_main, k_main, cm["tw"], seed=i, rot_=rots[shifts[i]]), mkt, per))
                for i in range(e7["runs"])]
        path = path_summary(runs, bench, th, e7["pct10_pf"],
                            [{"seed": i, "signal_shift": shifts[i]} for i in range(e7["runs"])])
        path["method"] = e7["run_i"]
        path["note"] = ("因為 i mod 10，每條路徑（signal_shift 0～9）出現兩次（同一種錯開的兩次只差亂數種子，只打亂剛好卡在"
                        "第 K 名的同分候選）：中位數＝10 種錯開的中位數，第 2 差＝10 種錯開裡最差的那種")
        reasons += path["reasons"]
        log(f"S4 路徑測試（換股日錯開）：樣本內 PF 中位數 {path['median']['in_sample']['profit_factor']}，"
            f"第 2 差 {path['pct10_pf']['in_sample']}，不同路徑 {path['distinct_paths']['in_sample']} 條")
        # 只報告：原本的「起始日錯開 i」（種子 i、起點錯開 i、換股日不動），不判定
        runs0 = [strip(evaluate_s4(runner(y_main, k_main, cm["tw"], seed=i), mkt, per, offset=i))
                 for i in range(e7["runs"])]
        p0 = path_summary(runs0, bench, th, e7["pct10_pf"],
                          [{"seed": i, "start_offset": i} for i in range(e7["runs"])])
        would_fail = p0.pop("reasons")  # 只報告：不加進判定的 reasons
        path_start = {**p0, "would_fail_reasons": would_fail, "method": e7["reported_only"]["start_offset"],
                      "note": "只報告、不判定；0050 基準沒有跟著錯開"}
        log(f"S4 路徑測試（起始日錯開，只報告）：不同路徑 {path_start['distinct_paths']['in_sample']} 條")
    else:
        path = {"runs": 0, "note": f"不適用：主選是 K＝{k_main}（E7 只對 K＝{e7['only_when_main_top_k']}）", "reasons": []}
        path_start = {"runs": 0, "note": "不適用（主選不是 K＝10）"}

    ew = d.pool_ew
    pool_ref = {"in_sample": stats(ew, None, per.is_start, per.is_end),
                "halves": {k: stats(ew, None, a, b) for k, (a, b) in per.halves.items()},
                "oos_continuous": stats(ew, None, per.oos_start, None),
                "note": "同標的池（拿掉金融業）等權，換股日收盤配置、持有到下一個換股日，收盤價、不計成本，只報告"}
    notes = ["樣本外只拿來否決",
             *[f"第 3 題未答，跌幅上限只報告：放進帳戶 {a['fraction']:.0%} 時最大跌幅 "
               f"{a['with_s4']['max_drawdown']:.0%}，" + r3.caps_text(a["drawdown_caps"]) for a in acct.values()]]
    if not cov["sufficient"]:
        notes.insert(0, f"月營收覆蓋不足：{cov['reason']}；結果只算初步，不得通過")
    return {"name": cfg["name"], "main": main["params"], "selection_rule": cfg["selection"],
            "grid": [strip(r) for r in rows], "bench_0050": strip(bench), "pool_equal_weight": pool_ref,
            "breakout_corr": breakout_corr(main["_curve"], bench_curve, per, backtest_path),
            "account": acct, "path_test": path, "path_test_start_offset_reported_only": path_start,
            "stock_count": d.stock_count,
            "stock_count_with_e7_shifts": d.stock_count_with_shifts,
            "universe_rule_excluded": {"rule": cfg["universe"]["blank_industry_rules"]["rule"],
                                       "stocks": d.rule_excluded, "note": "只報告，給人核對"},
            "blank_industry_in_pool": {"stocks": d.blank_in_pool,
                                       "note": "產業別空白（多半是已下市）、曾進標的池的股票；不是 28xx 的下市金融股抓不到，給人核對"},
            "verdict": verdict(reasons, notes, reg, cov["sufficient"])}, cov


# ---------- 全部 ----------

def known_biases(reg: dict) -> list[str]:
    return [
        "試驗次數：S4 格點 4 組（拿來挑）＋ 路徑測試 20 次（只有主選 K＝10 時，換股日錯開）＋ 原本起始日錯開的路徑測試 "
        "20 次（同參數，只報告）；同參數換成本、換基準只是報告。「月營收新高」前兩輪用同一種資料試過（已移除）",
        "登記在任何結果出來之前修訂過一次（原登記 179e276，兩位審查後改換股日、E7、下市股產業別、凍結；修訂時沒有任何結果）",
        "樣本內從 2015-12 起算（g12 要 24 個月營收，資料庫的月營收從 2013 年 12 月開始），比 E1 的 2015-01 短 11 個月，"
        "也少了 2015 年 4～8 月那段下跌",
        "營收可用日用「公布月份 1 日 + 10 天」：多數公司更早公布（保守）；但 FinMind 的公布月份是整理過的（營收月份＋1 個月），"
        "不是實際申報日，遲報的公司也會被當成 11 日就知道；數值可能是事後更正過的，不一定是當時第一次公布的數字",
        "金融業用現在的產業別判斷，不是當時的；已下市股票的產業別是空的，只靠代號 28xx 當金融業、91xx 當存託憑證排除，"
        "不是 28xx 的下市金融股（例如 58xx）抓不到（結果裡列了產業別空白、曾進標的池的股票）",
        "50 萬、10～20 檔，每格 2.5～5 萬，幾乎每一筆都是零股：2020-10-26 以前零股只有盤後（14:30 撮合），之後的盤中零股"
        "也是 09:10 才第一次撮合，「零股用開盤價成交」本來就做不到，每邊加 0.2% 只是共識用來近似的估計",
        "全額交割、處置股、注意股沒有歷史名單，可能買到實際上要預收款券或分盤交易的股票",
        "限價成交只看開盤、最高、最低，不知道盤中先碰到哪個價；交割 T+2 不計，賣出的錢當天可以再買",
        "持有中下市或長期停牌的股票照最後收盤價估值，賣掉之前一直佔一格",
        "停牌日的均線用前一天收盤補；只報告的「起始日錯開」路徑測試，比較用的 0050 基準沒有跟著錯開（判定用的換股日錯開"
        "版本起點不動，0050 同一段）；E7 錯開換股日時營收沿用原換股日的（不更新）",
        "同標的池等權基準用收盤價、不計成本；新高突破的相關係數用 results/backtest.json（main 資料庫跑的）",
        "樣本外（2022 以後）的大盤走勢研究者已經看過，不是完全乾淨；這輪的規格是看過前兩輪結果後提的",
        "E8 帳戶檢查用「每天固定比例」近似，實際帳戶的比例會飄；現行 ETF 規則的模擬含「被 1% 成交值上限截掉的買單隔天補買」"
        "（r3 登記後修改，S4 登記時已經是這樣）",
    ]


def load_inputs(db: str) -> tuple[Panel, pd.DataFrame, dict[str, str]]:
    panel = r3.load_tw(db)
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        industry = dict(conn.execute("SELECT stock_id, industry FROM stocks").fetchall())
        try:
            revenue = pd.read_sql_query(
                "SELECT stock_id, date, revenue_year, revenue_month, revenue FROM month_revenue", conn)
        except Exception:  # noqa: BLE001  （沒有這個表）
            revenue = pd.DataFrame(columns=["stock_id", "date", "revenue_year", "revenue_month", "revenue"])
    finally:
        conn.close()
    return panel, revenue, {str(k): v for k, v in industry.items()}


def file_fingerprint(path: str | Path) -> dict:
    """研究資料庫檔案的 sha256 和大小（記在結果裡，之後核對是哪一份資料）。讀不到就記 None 和原因。"""
    p = Path(path)
    try:
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return {"path": str(path), "sha256": h.hexdigest(), "size_bytes": p.stat().st_size}
    except OSError as e:
        return {"path": str(path), "sha256": None, "size_bytes": None, "error": type(e).__name__}


def run_all(panel: Panel, revenue: pd.DataFrame, industry: dict[str, str], reg: dict, sha: str, base_reg: dict,
            data_source: str | None = None, backtest_path: Path = BACKTEST_PATH, log=print,
            data_file: dict | None = None) -> dict:
    t0 = time.monotonic()
    result = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "data_through": str(panel.dates[-1]), "data_source": data_source, "data_file": data_file,
              "registration": {"file": "config/r3_s4_registration.json", "sha256": sha,
                               "doc": "docs/r3_s4_registration.md", "registered_on": reg["registered_on"],
                               "base_registration": reg["base_registration"]},
              "periods": reg["periods"], "costs": reg["costs"], "execution": reg["execution"],
              "capital": reg["capital"], "has_stocks": len(panel.stocks()) > 0,
              "revenue_rows": int(len(revenue)), "revenue_stocks": int(revenue["stock_id"].nunique()) if len(revenue) else 0}
    pending = None
    if not result["has_stocks"]:
        pending = "沒有個股資料（需要完整資料庫）"
    elif revenue.empty:
        pending = "沒有月營收資料（需要全市場月營收的研究用資料庫）"
    if pending:
        s4 = {"name": reg["S4"]["name"], "verdict": verdict([], [], reg, False, pending=pending)}
        cov = {"sufficient": False, "reason": pending}
    else:
        s4, cov = run_s4(panel, revenue, industry, reg, base_reg, backtest_path, log)
    log(f"S4 完成（{time.monotonic() - t0:.0f} 秒）：{s4['verdict']['status']}")
    result["coverage"] = cov
    result["strategies"] = {"S4": s4}
    result["summary"] = {"S4": s4["verdict"]["status"]}
    result["known_biases"] = known_biases(reg)
    result["elapsed_seconds"] = round(time.monotonic() - t0)
    return json_safe(r3._drop_private(result))


def check_existing(out: str | Path, sha: str) -> dict:
    """看輸出檔決定能不能跑（登記的 freeze）。回傳 {"action": "run"|"skip"|"refuse", "message", "first_result"}。

    - 檔案不在 → run（這次就是第一次結果）
    - 讀不懂、記的登記 sha256 跟現在不同、或記的第一次結果的 sha256 跟現在不同 → refuse（--force 也不行）
    - sha256 相同、正式結果（月營收覆蓋足夠）→ skip（要 --force 才重跑）
    - sha256 相同、初步結果 → run（資料補齊後重跑），first_result 沿用舊檔記的（舊檔沒記就是舊檔本身）
    """
    path = Path(out)
    if not path.exists():
        return {"action": "run", "message": None, "first_result": None}
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(old, dict):
            raise TypeError("不是 JSON 物件")
    except (OSError, ValueError, TypeError) as e:
        return {"action": "refuse", "first_result": None,
                "message": f"{out} 已經存在但讀不懂（{type(e).__name__}），無法確認是哪一份登記的結果；"
                           "登記在任何結果出來之後一字不改，拒絕執行"}
    reg = old.get("registration") or {}
    old_sha = reg.get("sha256")
    if old_sha != sha:
        return {"action": "refuse", "first_result": None,
                "message": f"{out} 已經有結果，記的登記 sha256 是 {str(old_sha)[:12]}…，跟現在的登記 {sha[:12]}… 不同。"
                           "任何 S4 結果（包括初步）出來之後登記一字不改；要改就算新候選、下一輪再測，拒絕執行（--force 也不行）"}
    first = reg.get("first_result") or {"sha256": old_sha, "generated_at": old.get("generated_at"),
                                        "status": (old.get("summary") or {}).get("S4"),
                                        "sufficient": (old.get("coverage") or {}).get("sufficient") is True}
    if first.get("sha256") != sha:
        return {"action": "refuse", "first_result": first,
                "message": f"{out} 記的第一次結果的登記 sha256（{str(first.get('sha256'))[:12]}…）跟現在的登記 "
                           f"{sha[:12]}… 不同，拒絕執行"}
    if (old.get("coverage") or {}).get("sufficient") is True:
        return {"action": "skip", "first_result": first,
                "message": f"{out} 已經是這份登記（sha256 {sha[:12]}…）的正式結果，不重跑也不覆寫（同一份登記跑完不能改；"
                           "真的要重跑請加 --force）"}
    return {"action": "run", "first_result": first, "message": f"{out} 是這份登記的初步結果，用同一份登記重跑"}


def frozen_result(out: str | Path, sha: str) -> bool:
    """out 已經是同一份登記的正式結果（不該覆寫）就回 True。"""
    return check_existing(out, sha)["action"] == "skip"


def attach_first_result(result: dict, first: dict | None, sha: str) -> dict:
    """結果記下第一次結果（第一次就是這次）的登記 sha256；正式結果另記第一次初步結果的 sha256（若有）並確認相同。"""
    final = (result.get("coverage") or {}).get("sufficient") is True
    if first is None:
        first = {"sha256": sha, "generated_at": result.get("generated_at"),
                 "status": (result.get("summary") or {}).get("S4"), "sufficient": final}
    reg = result["registration"]
    reg["first_result"] = first
    reg["first_result_sha256_matches"] = first.get("sha256") == sha
    prelim = None if first.get("sufficient") else first.get("sha256")
    reg["first_preliminary_sha256"] = prelim
    reg["first_preliminary_sha256_matches"] = None if prelim is None else prelim == sha
    if final and not reg["first_result_sha256_matches"]:
        raise ValueError(f"第一次結果的登記 sha256 {str(first.get('sha256'))[:12]}… 跟現在的 {sha[:12]}… 不同")
    return result


def print_summary(result: dict) -> None:
    print("\n### 第三輪新策略判定")
    for k, v in result["summary"].items():
        print(f"- {k}：{v}")
        for reason in result["strategies"][k]["verdict"]["reasons"][:6]:
            print(f"  - {reason}")
    cov = result.get("coverage") or {}
    if "pool_median" in cov:
        print(f"- 月營收覆蓋：標的池中位數 {cov['pool_median']:.1%}、最低 {cov['pool_min']:.1%}（{cov['pool_min_date']}）"
              f"→ {'足夠' if cov['sufficient'] else '不足（初步）'}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="第三輪 S4 營收加速每月換股（事前登記）回測")
    ap.add_argument("--db", required=True, help="研究用完整資料庫 data/twswing.sqlite（要有全市場月營收）")
    ap.add_argument("--registration", default=str(REG_PATH))
    ap.add_argument("--out", default=str(RESULTS_PATH))
    ap.add_argument("--backtest-json", default=str(BACKTEST_PATH), help="新高突破相關係數用（只報告）")
    ap.add_argument("--data-source", help="記在結果裡的資料來源說明（例如研究資料下載的 run id）")
    ap.add_argument("--force", action="store_true",
                    help="輸出檔已經是同一份登記的正式結果也重跑覆寫（預設拒絕：同一份登記跑完不能改）；"
                         "登記 sha256 不同時 --force 也不執行")
    args = ap.parse_args(argv)

    t0 = time.monotonic()
    reg, sha = load_registration(args.registration)
    ex = check_existing(args.out, sha)
    if ex["action"] == "refuse":
        print(f"拒絕執行：{ex['message']}", flush=True)
        sys.exit(2)
    if ex["action"] == "skip" and not args.force:
        print(ex["message"], flush=True)
        return
    if ex["message"]:
        print(ex["message"] if ex["action"] == "run" else f"--force：{ex['message']}", flush=True)
    base_reg, base_sha = r3.load_registration(ROOT / reg["base_registration"]["file"])
    if base_sha != reg["base_registration"]["sha256"]:
        print(f"注意：{reg['base_registration']['file']} 的 sha256 跟 S4 登記記的不一樣（{base_sha[:12]}…）", flush=True)
    data_file = file_fingerprint(args.db)  # 讀資料之前先記下是哪一份研究資料庫
    print(f"研究資料庫 {args.db}：sha256 {data_file['sha256']}、{data_file['size_bytes']} bytes", flush=True)
    panel, revenue, industry = load_inputs(args.db)
    print(f"讀入 {len(panel.dates)} 天、{len(panel.stocks())} 檔個股、月營收 {len(revenue)} 筆"
          f"（{time.monotonic() - t0:.0f} 秒）", flush=True)
    result = run_all(panel, revenue, industry, reg, sha, base_reg, args.data_source, Path(args.backtest_json),
                     log=lambda m: print(m, flush=True), data_file=data_file)
    try:
        result = attach_first_result(result, ex["first_result"], sha)
    except ValueError as e:
        print(f"拒絕寫入：{e}", flush=True)
        sys.exit(2)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print_summary(result)
    print(f"\n寫入 {args.out}（共 {time.monotonic() - t0:.0f} 秒）")


if __name__ == "__main__":
    main()
