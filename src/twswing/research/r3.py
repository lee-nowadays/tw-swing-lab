"""第三輪新策略 S1～S3：照 config/r3_registration.json（事前登記，已先 commit）回測並判定。

    python -m twswing.research.r3 --db data/twswing.sqlite          # 結果寫到 results/r3.json
    python -m twswing.research.r3 --db ... --no-download            # 不用 yfinance 抓 SPY、QQQ（S2 美股部分待定）
    python -m twswing.research.r3 --db ... --us-csv us.csv          # 自己給 SPY、QQQ 日K（欄位同 us_prices，加 volume）
    python -m twswing.research.r3 --db ... --force                  # results/r3.json 已經是同一份登記的結果也重跑覆寫

results/r3.json 已經存在、而且記的登記 sha256 跟現在的 config/r3_registration.json 一樣時，不重跑、不覆寫
（E0／E11：同一份登記跑完不能改、不重測），印一行說明就結束；要重跑得加 --force。

- S1 台股槓桿 ETF 波動度控管：加權 200 日線 ±2% 狀態 × 近 20 日波動定 00631L 比重（五檔），餘額放現金或 0050。
- S2 指數 ETF 短線超跌：RSI(2) 低於門檻、在趨勢線之上就買，收盤站上 5 日線或滿 7 天賣；0050 挑參數，SPY、QQQ 驗證。
- S3 台股大型股超跌反彈：成交金額前 100 名普通股，5 日跌幅 ≥ X、RSI(2) < 5、在 200 日線之上；同時最多 M 檔。
- S4 只登記，資料補齊後才跑。

這裡自己有一套簡單的模擬（限價成交模型、零股、手續費不打折），不動 sim/engine.py，現有策略的回測不受影響。
訊號用還原價；成交用原始價（限價 = 原始收盤 × 倍數），部位用「還原單位」記帳，所以除權息自動算進報酬。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.analysis.etf import EtfRule, on_signal
from twswing.analysis.panel import MARKET_ID, Panel, build_panel
from twswing.sim.engine import LIMIT_MARGIN, has_price_limit, limit_pct
from twswing.sim.metrics import summarize
from twswing.universe import is_common_stock

ROOT = Path(__file__).resolve().parents[3]
REG_PATH = ROOT / "config" / "r3_registration.json"
RESULTS_PATH = ROOT / "results" / "r3.json"
MARKET_DIR = ROOT / "data" / "market"
TIER_STEP = 0.25


# ---------- 登記檔 ----------

def load_registration(path: str | Path = REG_PATH) -> tuple[dict, str]:
    raw = Path(path).read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


# ---------- 指標 ----------

def rsi_wilder(close: pd.Series | pd.DataFrame, n: int = 2) -> pd.Series | pd.DataFrame:
    """Wilder 的 RSI：前 n 個漲跌取簡單平均當起點，之後 avg = (前一個 avg × (n−1) + 今天) ÷ n。

    停牌的日子用前一天收盤補（漲跌為 0），當天沒有收盤的格子回傳 NaN。都沒跌時 RSI = 100，都沒動時 50。
    """
    frame = close.to_frame() if isinstance(close, pd.Series) else close
    c = frame.ffill().to_numpy(float)
    d = np.diff(c, axis=0, prepend=np.full((1, c.shape[1]), np.nan))
    valid = ~np.isnan(d)
    gain = np.where(valid & (d > 0), d, 0.0)
    loss = np.where(valid & (d < 0), -d, 0.0)
    T, N = c.shape
    cnt = np.zeros(N, dtype=int)
    sum_g, sum_l = np.zeros(N), np.zeros(N)
    ag, al = np.full(N, np.nan), np.full(N, np.nan)
    out = np.full((T, N), np.nan)
    for t in range(T):
        v = valid[t]
        seeding = v & (cnt < n)
        update = v & (cnt >= n)
        sum_g[seeding] += gain[t, seeding]
        sum_l[seeding] += loss[t, seeding]
        cnt[seeding] += 1
        done = seeding & (cnt == n)
        ag[done], al[done] = sum_g[done] / n, sum_l[done] / n
        ag[update] = (ag[update] * (n - 1) + gain[t, update]) / n
        al[update] = (al[update] * (n - 1) + loss[t, update]) / n
        ready = cnt >= n
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(al > 0, 100 - 100 / (1 + ag / al), np.where(ag > 0, 100.0, 50.0))
        out[t, ready] = r[ready]
    out[np.isnan(frame.to_numpy(float))] = np.nan
    res = pd.DataFrame(out, index=frame.index, columns=frame.columns)
    return res.iloc[:, 0] if isinstance(close, pd.Series) else res


def sma(x: pd.Series | pd.DataFrame, n: int):
    return x.rolling(n, min_periods=n).mean()


def avg_turnover(turnover: pd.DataFrame, traded: pd.DataFrame, days: int = 20, min_days: int = 15) -> pd.DataFrame:
    """近 days 個交易日、只算有成交那幾天的平均成交金額（跟資料庫 AVG 一樣）；有成交的天數不到 min_days 為 NaN。"""
    t = turnover.where(traded, 0.0)
    total = t.rolling(days, min_periods=1).sum()
    count = traded.astype(float).rolling(days, min_periods=1).sum()
    return (total / count.where(count >= min_days))


def top_n_mask(avg: pd.DataFrame, n: int) -> pd.DataFrame:
    rank = avg.rank(axis=1, ascending=False, method="first")
    return (rank <= n) & avg.gt(0)


# ---------- S1 檔位 ----------

def floor_tier(w: float, step: float = TIER_STEP) -> float:
    if not np.isfinite(w) or w <= 0:
        return 0.0
    return min(1.0, math.floor(min(w, 1.0) / step + 1e-9) * step)


def apply_min_step(tiers, min_steps: int = 1, step: float = TIER_STEP) -> list[float]:
    """跟目前檔位差 ≥ min_steps 檔才換；回到 0（空方）一定換。"""
    out, cur = [], None
    for x in tiers:
        x = float(x)
        if cur is None or x == 0 or abs(x - cur) >= min_steps * step - 1e-9:
            cur = x
        out.append(cur)
    return out


def s1_tiers(market: pd.Series, target_vol: float, cfg: dict) -> pd.Series:
    """每天收盤後要的 00631L 比重（0、0.25、…、1）。"""
    state = on_signal(EtfRule("ma", n=cfg["trend_ma"], band=cfg["band"]), market)
    vol = np.log(market).diff().rolling(cfg["vol_days"], min_periods=cfg["vol_days"]).std() * math.sqrt(252)
    w = target_vol / (cfg["leverage"] * vol)
    raw = [floor_tier(x) if on else 0.0 for x, on in zip(w.to_numpy(), state.to_numpy())]
    return pd.Series(apply_min_step(raw, cfg["min_tier_change"]), index=market.index)


# ---------- 成交 ----------

def limit_buy_fill(open_: float, low: float, limit: float) -> float | None:
    """限價買：開盤 ≤ 限價用開盤價；開盤 > 限價但最低 ≤ 限價用限價；否則不成交。"""
    if not (np.isfinite(open_) and np.isfinite(limit)) or open_ <= 0:
        return None
    if open_ <= limit:
        return float(open_)
    if np.isfinite(low) and low <= limit:
        return float(limit)
    return None


def limit_sell_fill(open_: float, high: float, limit: float) -> float | None:
    """限價賣：開盤 ≥ 限價用開盤價；開盤 < 限價但最高 ≥ 限價用限價；否則不成交。"""
    if not (np.isfinite(open_) and np.isfinite(limit)) or open_ <= 0:
        return None
    if open_ >= limit:
        return float(open_)
    if np.isfinite(high) and high >= limit:
        return float(limit)
    return None


@dataclass(frozen=True)
class CostModel:
    kind: str = "tw"  # tw / us
    commission_rate: float = 0.001425
    commission_discount: float = 1.0
    min_commission: float = 20.0
    stock_tax: float = 0.003
    etf_tax: float = 0.001
    stock_slippage: float = 0.001
    etf_slippage: float = 0.001
    odd_lot_extra: float = 0.002
    lot: int = 1000
    us_per_side: float = 0.002

    def slippage(self, sid: str) -> float:
        if self.kind == "us":
            return self.us_per_side
        return self.stock_slippage if has_price_limit(sid) else self.etf_slippage

    def _commission(self, value: float) -> float:
        return 0.0 if self.kind == "us" else max(self.min_commission, value * self.commission_rate * self.commission_discount)

    def _odd(self, shares: float, fill: float) -> float:
        if self.kind == "us" or self.lot <= 0:
            return 0.0
        return (shares % self.lot) * fill * self.odd_lot_extra

    def buy_cost(self, sid: str, shares: float, fill: float) -> float:
        """買 shares 股（原始價 fill）總共要付的現金。"""
        value = shares * fill * (1 + self.slippage(sid))
        return value + self._commission(value) + self._odd(shares, fill)

    def sell_proceeds(self, sid: str, shares: float, fill: float) -> float:
        value = shares * fill * (1 - self.slippage(sid))
        tax = 0.0 if self.kind == "us" else value * (self.stock_tax if has_price_limit(sid) else self.etf_tax)
        return value - self._commission(value) - tax - self._odd(shares, fill)

    def max_shares(self, sid: str, budget: float, fill: float) -> int:
        if budget <= 0 or fill <= 0:
            return 0
        rate = self.slippage(sid) + (0 if self.kind == "us" else self.commission_rate * self.commission_discount
                                     + self.odd_lot_extra)
        n = int(budget / (fill * (1 + rate)))
        while n > 0 and self.buy_cost(sid, n, fill) > budget:
            n -= 1
        while self.buy_cost(sid, n + 1, fill) <= budget:  # 估計偏保守（零股加碼算全部），往上補到剛好
            n += 1
        return n


def cost_models(reg: dict) -> dict[str, CostModel]:
    c = reg["costs"]
    tw = c["tw"]
    base = CostModel("tw", tw["commission_rate"], tw["commission_discount"], tw["min_commission"], tw["stock_tax"],
                     tw["etf_tax"], tw["slippage"], tw["slippage"], tw["odd_lot_extra_slippage"], tw["board_lot"])
    extra = c["short_term_extra_per_side"]
    return {
        "tw": base,
        "tw_stress": replace(base, stock_slippage=c["tw_stress_slippage"]["stock"],
                             etf_slippage=c["tw_stress_slippage"]["etf"]),
        "tw_extra": replace(base, stock_slippage=extra, etf_slippage=extra),
        "us": CostModel("us", us_per_side=c["us_per_side"]),
        "us_stress": CostModel("us", us_per_side=c["us_stress_per_side"]),
        "us_extra": CostModel("us", us_per_side=extra),
    }


# ---------- 資料 ----------

@dataclass
class Market:
    """一組可交易標的（寬表轉 numpy）。價格都是還原價；原始價 = 還原價 ÷ factor。"""
    dates: list[str]
    ids: list[str]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    factor: np.ndarray  # 還原價 ÷ 原始價（往前補）
    adv: np.ndarray | None = None  # 近 20 日平均成交金額（原始幣別）
    kind: str = "tw"
    close_ffill: np.ndarray = field(init=False)
    col: dict = field(init=False)

    def __post_init__(self):
        self.close_ffill = pd.DataFrame(self.close).ffill().to_numpy()
        self.col = {s: j for j, s in enumerate(self.ids)}

    def index_from(self, day: str) -> int:
        return int(np.searchsorted(self.dates, day, side="left"))

    def index_to(self, day: str | None) -> int:
        return len(self.dates) - 1 if day is None else int(np.searchsorted(self.dates, day, side="right")) - 1

    def raw(self, arr: np.ndarray, i: int, j: int) -> float:
        return float(arr[i, j] / self.factor[i, j])

    def prev_close(self, i: int, j: int) -> float:
        return float("nan") if i <= 0 else float(self.close_ffill[i - 1, j])

    def opens_limit_up(self, i: int, j: int) -> bool:
        if self.kind != "tw" or not has_price_limit(self.ids[j]):
            return False
        op, prev = self.open[i, j], self.prev_close(i, j)
        return bool(np.isfinite(op) and np.isfinite(prev) and prev > 0
                    and op >= prev * (1 + limit_pct(self.dates[i]) - LIMIT_MARGIN))

    def locked_limit_down(self, i: int, j: int) -> bool:
        if self.kind != "tw" or not has_price_limit(self.ids[j]):
            return False
        hi, lo, prev = self.high[i, j], self.low[i, j], self.prev_close(i, j)
        if not (np.isfinite(hi) and np.isfinite(lo) and np.isfinite(prev)) or prev <= 0:
            return False
        return bool(hi <= lo * (1 + 1e-6) and hi <= prev * (1 - limit_pct(self.dates[i]) + LIMIT_MARGIN))


def market_from_panel(panel: Panel, ids: list[str], adv_days: int = 20) -> Market:
    close = panel.close.reindex(columns=ids)
    raw_close = panel.raw_close.reindex(columns=ids)
    factor = (close / raw_close).ffill().bfill().fillna(1.0)
    traded = close.notna()
    adv = avg_turnover(panel.turnover.reindex(columns=ids).fillna(0.0), traded, adv_days)
    return Market([str(d) for d in panel.dates], list(ids),
                  panel.open.reindex(columns=ids).to_numpy(float), panel.high.reindex(columns=ids).to_numpy(float),
                  panel.low.reindex(columns=ids).to_numpy(float), close.to_numpy(float), factor.to_numpy(float),
                  adv.to_numpy(float), "tw")


def market_from_us(df: pd.DataFrame, sid: str, adv_days: int = 20) -> Market:
    """df：一檔美股的 date、open、high、low、close、adj_close（、volume）。"""
    d = df.sort_values("date").drop_duplicates("date", keep="last").set_index("date")
    f = (d["adj_close"] / d["close"]).to_numpy(float)
    one = lambda col: (d[col].to_numpy(float) * f).reshape(-1, 1)  # noqa: E731
    adv = None
    if "volume" in d.columns and d["volume"].notna().any():
        dollar = (d["volume"].astype(float) * d["close"]).to_frame()
        adv = avg_turnover(dollar, dollar.gt(0), adv_days).to_numpy(float)
    return Market([str(x) for x in d.index], [sid], one("open"), one("high"), one("low"), one("close"),
                  f.reshape(-1, 1), adv, "us")


def load_market_csv() -> tuple[pd.DataFrame, pd.DataFrame]:
    prices = pd.read_csv(MARKET_DIR / "prices.csv", dtype={"stock_id": str})
    actions = pd.read_csv(MARKET_DIR / "corporate_actions.csv", dtype={"stock_id": str})
    return prices, actions


def load_tw(path: str) -> Panel:
    """完整資料庫（只讀日K、除權息、股票清單）；00631L 用 data/market 的 CSV 補。"""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    q = lambda sql: pd.read_sql_query(sql, conn)  # noqa: E731
    stocks = q("SELECT stock_id, name, market, industry FROM stocks")
    prices = q("SELECT stock_id, date, open, high, low, close, volume, turnover FROM prices")
    actions = q("SELECT stock_id, date, kind, before_price, after_price FROM corporate_actions")
    conn.close()
    stocks["is_common"] = [is_common_stock(r.stock_id, r.industry, r.name) and r.market != "emerging"
                           for r in stocks.itertuples(index=False)]
    mp, ma = load_market_csv()
    have = set(prices["stock_id"].unique())
    prices = pd.concat([prices, mp[~mp["stock_id"].isin(have)]], ignore_index=True)
    actions = pd.concat([actions, ma[~ma["stock_id"].isin(set(actions["stock_id"]))]], ignore_index=True)
    return build_panel(prices, actions, stocks=stocks)


def fetch_us_yfinance(tickers: list[str], start: str) -> pd.DataFrame:
    import yfinance as yf  # noqa: PLC0415  （pyproject 的 us 選用套件；只在 CI 用）

    raw = yf.download(tickers, start=start, auto_adjust=False, actions=False, progress=False,
                      group_by="ticker", threads=False)
    out = []
    for t in tickers:
        df = raw[t] if isinstance(raw.columns, pd.MultiIndex) and t in raw.columns.get_level_values(0) else raw
        df = df.dropna(subset=["Close"])
        if df.empty:
            continue
        out.append(pd.DataFrame({
            "stock_id": t, "date": [d.strftime("%Y-%m-%d") for d in df.index],
            "open": df["Open"].to_numpy(float), "high": df["High"].to_numpy(float), "low": df["Low"].to_numpy(float),
            "close": df["Close"].to_numpy(float), "adj_close": df["Adj Close"].to_numpy(float),
            "volume": df["Volume"].fillna(0).to_numpy(float),
        }))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def load_us(db: str | None, tickers: list[str], data_start: str, us_csv: str | None = None,
            download: bool = True, need_before: str = "2000-01-31", log=print) -> tuple[dict | None, str]:
    """SPY、QQQ 長歷史：--us-csv → 完整資料庫 us_prices（要有 2000 年以前的）→ yfinance（CI 網路）。"""
    def enough(df: pd.DataFrame) -> bool:
        return all(((df["stock_id"] == t) & (df["date"] <= need_before)).any() for t in tickers)

    def split(df):
        return {t: df[df["stock_id"] == t].reset_index(drop=True) for t in tickers}

    if us_csv:
        df = pd.read_csv(us_csv)
        if enough(df):
            return split(df), f"檔案 {Path(us_csv).name}"
    if db:
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            df = pd.read_sql_query(
                f"SELECT * FROM us_prices WHERE stock_id IN ({','.join('?' * len(tickers))})", conn, params=tickers)
            conn.close()
            if not df.empty and enough(df):
                return split(df), "完整資料庫 us_prices"
        except Exception as e:  # noqa: BLE001
            log(f"讀資料庫美股失敗：{e}")
    if download:
        try:
            df = fetch_us_yfinance(tickers, data_start)
            if not df.empty and enough(df):
                return split(df), f"yfinance（CI 下載，{datetime.now(timezone.utc):%Y-%m-%d}）"
            return None, "yfinance 抓到的資料不夠長"
        except Exception as e:  # noqa: BLE001
            return None, f"需要 CI 網路：yfinance 抓不到（{type(e).__name__}）"
    return None, "沒有資料（沒開下載）"


# ---------- 模擬：短線（S2、S3） ----------

@dataclass
class Pos:
    j: int
    units: float  # 還原單位：市值 = units × 還原價
    cost: float  # 買進總付出（含費用）
    entry_i: int
    days: int = 0


def run_short(mkt: Market, signal: np.ndarray, rank: np.ndarray, exit_ma: np.ndarray, *, slots: int, max_hold: int,
              costs: CostModel, exe: dict, start: int, end: int, capital: float,
              rng: np.random.Generator | None = None) -> tuple[pd.Series, list[dict]]:
    """收盤後看訊號，隔天開盤限價買；收盤站上出場均線或持有滿 max_hold 天，隔天開盤賣。

    rank 越小越優先（同分用代號）；rng 不是 None 時，候選多於空位改用抽籤。回傳 (每日淨值, 已平倉交易)。
    """
    cash = float(capital)
    pos: dict[int, Pos] = {}
    sells: set[int] = set()
    buys: list[tuple[int, float]] = []  # (j, 每格金額)
    curve, trades = [], []
    buy_mult = exe["us_buy_limit_mult"] if mkt.kind == "us" else exe["tw_buy_limit_mult"]
    for i in range(start, end + 1):
        # 開盤：先賣後買
        for j in sorted(sells):
            p = pos[j]
            op = mkt.open[i, j]
            if not np.isfinite(op) or mkt.locked_limit_down(i, j):
                continue  # 停牌、鎖跌停：明天再賣
            if mkt.kind == "us":
                limit = mkt.close_ffill[i - 1, j] / mkt.factor[i - 1, j] * exe["us_sell_limit_mult"]
                fill = limit_sell_fill(mkt.raw(mkt.open, i, j), mkt.raw(mkt.high, i, j), limit)
                if fill is None:
                    continue
            else:
                fill = mkt.raw(mkt.open, i, j)
            shares = p.units * mkt.factor[i, j]
            proceeds = costs.sell_proceeds(mkt.ids[j], shares, fill)
            cash += proceeds
            trades.append({"sid": mkt.ids[j], "entry": mkt.dates[p.entry_i], "exit": mkt.dates[i],
                           "hold": i - p.entry_i, "pnl": proceeds - p.cost, "ret": proceeds / p.cost - 1})
            del pos[j]
            sells.discard(j)
        for j, budget in buys:
            if j in pos or i == 0:
                continue
            op = mkt.open[i, j]
            if not np.isfinite(op) or mkt.opens_limit_up(i, j):
                continue
            limit = mkt.close[i - 1, j] / mkt.factor[i - 1, j] * buy_mult
            fill = limit_buy_fill(mkt.raw(mkt.open, i, j), mkt.raw(mkt.low, i, j), limit)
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
        buys = []
        # 收盤：出場訊號、淨值、新訊號
        for j, p in pos.items():
            p.days += 1
            c = mkt.close[i, j]
            if p.days >= max_hold or (np.isfinite(c) and np.isfinite(exit_ma[i, j]) and c > exit_ma[i, j]):
                sells.add(j)
        equity = cash + sum(p.units * mkt.close_ffill[i, p.j] for p in pos.values())
        curve.append(equity)
        free = slots - sum(1 for j in pos if j not in sells)
        if free > 0 and i < end:
            cand = [j for j in np.flatnonzero(signal[i]) if j not in pos]
            if len(cand) > free:
                if rng is None:
                    cand.sort(key=lambda j: (rank[i, j], mkt.ids[j]))
                    cand = cand[:free]
                else:
                    cand = sorted(rng.choice(sorted(cand, key=lambda j: mkt.ids[j]), size=free, replace=False).tolist())
            buys = [(j, equity / slots) for j in cand]
    return pd.Series(curve, index=mkt.dates[start:end + 1], dtype=float), trades


def pick(cand: list[int], free: int, rank_row: np.ndarray, ids: list[str], rng: np.random.Generator | None) -> list[int]:
    """S3 的挑法（給測試用，邏輯同 run_short）：照 rank 由小到大、同分用代號；rng 有給就抽籤。"""
    if len(cand) <= free:
        return list(cand)
    if rng is None:
        return sorted(cand, key=lambda j: (rank_row[j], ids[j]))[:free]
    return sorted(rng.choice(sorted(cand, key=lambda j: ids[j]), size=free, replace=False).tolist())


# ---------- 模擬：比重（S1、基準） ----------

def run_weights(mkt: Market, keys: list, weights_for, *, costs: CostModel, exe: dict, start: int, end: int,
                capital: float, min_trade: float = 0.005) -> tuple[pd.Series, dict]:
    """keys[i]：第 i 天收盤後要的狀態（例如 S1 的檔位）。跟目前實際持有的狀態不同，隔天開盤調到 weights_for(狀態)。

    先賣後買；買單照限價模型，沒成交、或被「每筆 ≤ 20 日平均成交值 1%」截掉一部分，就不算換過，隔天再補。
    小於淨值 min_trade 的調整不做。
    """
    cash = float(capital)
    units = np.zeros(len(mkt.ids))
    held, pending = None, None
    curve, rebalances, fees = [], 0, 0.0
    buy_mult = exe["us_buy_limit_mult"] if mkt.kind == "us" else exe["tw_buy_limit_mult"]
    for i in range(start, end + 1):
        if pending is not None:
            w = weights_for(pending)
            px = np.where(np.isfinite(mkt.open[i]), mkt.open[i], mkt.close_ffill[i - 1] if i > 0 else np.nan)
            value = cash + np.nansum(units * px)
            ok = True
            traded = False
            for j, sid in enumerate(mkt.ids):  # 賣
                cur, tgt = units[j] * px[j] if units[j] else 0.0, w.get(sid, 0.0) * value
                if units[j] <= 0 or (tgt > 0 and cur - tgt < min_trade * value):
                    continue
                if not np.isfinite(mkt.open[i, j]):
                    ok = False
                    continue
                sell_units = units[j] if tgt <= 0 else (cur - tgt) / px[j]
                shares, fill = sell_units * mkt.factor[i, j], mkt.raw(mkt.open, i, j)
                got = costs.sell_proceeds(sid, shares, fill)
                fees += shares * fill - got
                cash += got
                units[j] -= sell_units
                traded = True
            for j, sid in enumerate(mkt.ids):  # 買
                tgt = w.get(sid, 0.0) * value
                cur = units[j] * px[j] if units[j] else 0.0
                if tgt - cur < min_trade * value:
                    continue
                limit = mkt.close[i - 1, j] / mkt.factor[i - 1, j] * buy_mult if i > 0 else float("nan")
                fill = limit_buy_fill(mkt.raw(mkt.open, i, j), mkt.raw(mkt.low, i, j), limit)
                if fill is None:
                    ok = False
                    continue
                b = min(tgt - cur, cash)
                if mkt.adv is not None and i > 0 and np.isfinite(mkt.adv[i - 1, j]):
                    cap_ = exe["max_adv_fraction"] * mkt.adv[i - 1, j]
                    if cap_ < b:
                        b, ok = cap_, False  # 超過流動性上限的部分隔天再買
                n = costs.max_shares(sid, b, fill)
                if n <= 0:
                    continue
                spent = costs.buy_cost(sid, n, fill)
                fees += spent - n * fill
                cash -= spent
                units[j] += n / mkt.factor[i, j]
                traded = True
            rebalances += int(traded)
            if ok:
                held = pending
            pending = None
        equity = cash + float(np.nansum(units * mkt.close_ffill[i]))
        curve.append(equity)
        if i < end and keys[i] != held:
            pending = keys[i]
    return pd.Series(curve, index=mkt.dates[start:end + 1], dtype=float), {"rebalances": rebalances,
                                                                           "fees": round(fees)}


# ---------- 成績 ----------

def _r(x, nd=4):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def trade_stats(trades: list[dict]) -> dict:
    n = len(trades)
    if not n:
        return {"trades": 0, "profit_factor": None, "avg_net": None, "exposure_cagr": None, "win_rate": None,
                "avg_hold": None}
    pnl = np.array([t["pnl"] for t in trades])
    ret = np.array([t["ret"] for t in trades])
    hold = sum(max(1, t["hold"]) for t in trades)
    win, loss = pnl[pnl > 0].sum(), -pnl[pnl <= 0].sum()
    growth = float(np.prod(1 + ret))
    return {
        "trades": n,
        "profit_factor": _r(win / loss, 3) if loss > 0 else (float("inf") if win > 0 else None),
        "avg_net": _r(ret.mean(), 5),
        "exposure_cagr": _r(growth ** (252 / hold) - 1) if growth > 0 else -1.0,
        "win_rate": _r((pnl > 0).mean(), 3),
        "avg_hold": _r(hold / n, 2),
    }


def stats(curve: pd.Series, trades: list[dict] | None, start: str, end: str | None) -> dict:
    c = curve.loc[start:end] if end else curve.loc[start:]
    out = summarize(c)
    out.pop("final", None)
    if trades is not None:
        out.update(trade_stats([t for t in trades if t["exit"] >= start and (end is None or t["exit"] <= end)]))
    return out


def pf_value(s: dict) -> float:
    pf = s.get("profit_factor")
    if pf is None:
        return float("inf") if (s.get("trades") or 0) > 0 else 0.0
    return float(pf)


def calmar(s: dict) -> float:
    dd = abs(s.get("max_drawdown") or 0.0)
    return s["cagr"] / dd if dd > 0 else float("inf")


def json_safe(x):
    if isinstance(x, dict):
        return {k: json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


@dataclass
class Periods:
    is_start: str
    is_end: str
    halves: dict
    oos_start: str

    @classmethod
    def of(cls, p: dict) -> "Periods":
        return cls(p["in_sample"][0], p["in_sample"][1], p["halves"], p["out_of_sample_start"])


def evaluate(run, mkt: Market, per: Periods, offset: int = 0, with_trades: bool = True) -> dict:
    """run(start_i, end_i) → (淨值, 交易)。跑兩次：樣本內起點一路跑到最後（切樣本內、兩半、樣本外 b）、樣本外起點新資金（a）。"""
    last = len(mkt.dates) - 1
    s_is, s_oos = mkt.index_from(per.is_start) + offset, mkt.index_from(per.oos_start) + offset
    curve, trades = run(s_is, last)
    tr = trades if with_trades else None
    out = {"in_sample": stats(curve, tr, per.is_start, per.is_end),
           "halves": {k: stats(curve, tr, a, b) for k, (a, b) in per.halves.items()},
           "oos_continuous": stats(curve, tr, per.oos_start, None)}
    c2, t2 = run(s_oos, last)
    out["oos_new"] = stats(c2, t2 if with_trades else None, per.oos_start, None)
    out["_curve"] = curve
    return out


def strip(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


# ---------- 判定 ----------

def judge_short_is(r: dict, bench: dict, th: dict, min_trades: int, min_half: int, min_avg: float,
                   bench_name: str = "0050") -> list[str]:
    """短線資金型的樣本內門檻（E3c＋共識覆蓋＋E4）。r 要有 in_sample、halves、stress、extra。回傳沒過的原因。"""
    out = []
    a = r["in_sample"]
    if (a.get("trades") or 0) < min_trades:
        out.append(f"樣本內只有 {a.get('trades') or 0} 筆，少於 {min_trades}")
    for k, h in r["halves"].items():
        if (h.get("trades") or 0) < min_half:
            out.append(f"樣本內{'前' if k == 'first' else '後'}半只有 {h.get('trades') or 0} 筆，少於 {min_half}")
    for name, s in [("樣本內", a)] + [(f"樣本內{'前' if k == 'first' else '後'}半", h) for k, h in r["halves"].items()]:
        if s["total_return"] <= 0:
            out.append(f"{name}沒賺錢（{s['total_return']:.1%}）")
    if pf_value(a) < th["is_pf"]:
        out.append(f"樣本內 PF {pf_value(a):.2f} < {th['is_pf']}")
    if a.get("avg_net") is None or a["avg_net"] < min_avg:
        out.append(f"每筆平均淨報酬 {a.get('avg_net') or 0:.2%} < {min_avg:.1%}")
    ec, bc = a.get("exposure_cagr"), bench["in_sample"]["cagr"]
    if ec is None or ec <= bc:
        out.append(f"有部位時年化 {ec if ec is not None else 0:.1%} 沒贏 {bench_name} 的 {bc:.1%}")
    if pf_value(r["stress"]) < th["stress_is_pf"]:
        out.append(f"壓力成本下樣本內 PF {pf_value(r['stress']):.2f} < {th['stress_is_pf']}")
    ex = r["extra"].get("avg_net")
    if ex is None or ex <= 0:
        out.append(f"每邊 0.5% 成本下每筆平均淨報酬 {ex or 0:.2%} 不是正的")
    return out


def judge_short_oos(r: dict, bench: dict, th: dict, bench_name: str = "0050") -> list[str]:
    out = []
    for key, name in (("oos_new", "樣本外（2022 起新資金）"), ("oos_continuous", "樣本外（一路跑切 2022 後）")):
        a, b = r[key], bench[key]
        if pf_value(a) < th["oos_pf"]:
            out.append(f"{name} PF {pf_value(a):.2f} < {th['oos_pf']}")
        ec = a.get("exposure_cagr")
        need = b["cagr"] * th["oos_exposure_cagr_vs_bench_ratio"]
        if ec is None or ec < need:
            out.append(f"{name}有部位時年化 {ec if ec is not None else 0:.1%} < {bench_name} 同期一半 {need:.1%}")
        need_s = b["sharpe"] * th["oos_sharpe_vs_bench_ratio"]
        if a["sharpe"] < need_s:
            out.append(f"{name} Sharpe {a['sharpe']:.2f} < {bench_name} 同期一半 {need_s:.2f}")
    return out


def judge_s1_is(r: dict, rule: dict, bench: dict, th: dict) -> list[str]:
    out = []
    a = r["in_sample"]
    for name, s, b in [("樣本內", a, bench["in_sample"])] + [
            (f"樣本內{'前' if k == 'first' else '後'}半", r["halves"][k], bench["halves"][k]) for k in r["halves"]]:
        if s["cagr"] < b["cagr"]:
            out.append(f"{name}年化 {s['cagr']:.1%} < 0050 {b['cagr']:.1%}")
    need = calmar(rule["in_sample"]) * th["is_calmar_vs_rule_ratio"]
    if calmar(a) < need:
        out.append(f"樣本內 年化÷最大跌幅 {calmar(a):.2f} < 現行規則的 1.1 倍 {need:.2f}")
    if a["sharpe"] < rule["in_sample"]["sharpe"]:
        out.append(f"樣本內 Sharpe {a['sharpe']:.2f} < 現行規則 {rule['in_sample']['sharpe']:.2f}")
    if r["stress"]["cagr"] <= bench["in_sample"]["cagr"]:
        out.append(f"壓力成本下樣本內年化 {r['stress']['cagr']:.1%} 沒贏 0050 {bench['in_sample']['cagr']:.1%}")
    return out


def judge_s1_oos(r: dict, rule: dict) -> list[str]:
    out = []
    for key, name in (("oos_new", "樣本外（2022 起新資金）"), ("oos_continuous", "樣本外（一路跑切 2022 後）")):
        if calmar(r[key]) < calmar(rule[key]):
            out.append(f"{name} 年化÷最大跌幅 {calmar(r[key]):.2f} < 現行規則 {calmar(rule[key]):.2f}")
    return out


def grid_checks(rows: list[dict], main_idx: int, params: list[str], key=lambda r: r["in_sample"]["sharpe"],
                above: float = 0.5) -> list[str]:
    """E3 共同：格點中位數那組（依 key 由高到低第 n//2 名）要過樣本內；主選的鄰居（一個參數差一格）過的比例 > above。
    rows 每列要有 params（dict）、is_reasons（list），並照格點順序排。"""
    out = []
    order = sorted(range(len(rows)), key=lambda k: (-key(rows[k]), k))
    med = rows[order[len(rows) // 2]]
    if med["is_reasons"]:
        out.append(f"格點中位數那組（{med['label']}）樣本內沒過")
    levels = {p: sorted({r["params"][p] for r in rows}) for p in params}
    main = rows[main_idx]["params"]

    def is_neighbor(other):
        diff = [p for p in params if other[p] != main[p]]
        if len(diff) != 1:
            return False
        p = diff[0]
        return abs(levels[p].index(other[p]) - levels[p].index(main[p])) == 1

    nb = [r for r in rows if is_neighbor(r["params"])]
    if nb:
        ok = sum(1 for r in nb if not r["is_reasons"])
        if not ok / len(nb) > above:
            out.append(f"主選的鄰居只有 {ok}/{len(nb)} 組過樣本內（要過半）")
    return out


def select_main(rows: list[dict], min_trades: int) -> int:
    """短線資金 Sharpe 最高且筆數夠的；都不夠就取 Sharpe 最高的。同分取格點順序在前。"""
    ok = [k for k, r in enumerate(rows) if (r["in_sample"].get("trades") or 0) >= min_trades] or list(range(len(rows)))
    return min(ok, key=lambda k: (-rows[k]["in_sample"]["sharpe"], k))


def account_check(base: pd.Series, sleeve: pd.Series, bench0050: pd.Series, frac: float, th: dict,
                  start: str, end: str) -> dict:
    """E8 近似：帳戶 = (1−s)×現行 ETF 規則 + s×短線資金（每天固定比例），跟 s 放現金比。"""
    rb = base.loc[start:end].pct_change().fillna(0)
    rs = sleeve.reindex(rb.index).ffill().pct_change().fillna(0)
    with_s = (1 - frac) * rb + frac * rs
    with_c = (1 - frac) * rb

    def sm(r):
        cur = (1 + r).cumprod()
        sh = float(r.mean() / r.std() * math.sqrt(250)) if r.std() > 0 else 0.0
        return {"sharpe": round(sh, 3), "max_drawdown": round(float((cur / cur.cummax() - 1).min()), 4)}

    a, c = sm(with_s), sm(with_c)

    def monthly(s):
        x = s.copy()
        x.index = pd.to_datetime(x.index)
        return x.groupby(x.index.to_period("M")).last().pct_change().dropna()

    b = bench0050.loc[start:end]
    mb = monthly(b)
    ex_s = (monthly(sleeve.loc[start:end]) - mb).dropna()
    ex_r = (monthly(base.loc[start:end]) - mb).dropna()
    corr = float(ex_s.corr(ex_r)) if len(ex_s) > 2 else float("nan")
    reasons = []
    if not a["sharpe"] > c["sharpe"]:
        reasons.append(f"放進帳戶（{frac:.0%}）Sharpe {a['sharpe']:.2f} 沒高於放現金 {c['sharpe']:.2f}")
    if a["max_drawdown"] < c["max_drawdown"] - th["e8_max_extra_drawdown"]:
        reasons.append(f"放進帳戶（{frac:.0%}）最大跌幅 {a['max_drawdown']:.1%} 比放現金 {c['max_drawdown']:.1%} 多超過 3 個百分點")
    if np.isfinite(corr) and corr >= th["e8_corr_limit"]:
        reasons.append(f"扣 0050 後月報酬跟現行 ETF 規則相關 {corr:.2f} ≥ {th['e8_corr_limit']}")
    return {"fraction": frac, "with_sleeve": a, "with_cash": c, "corr_vs_rule": _r(corr, 3), "reasons": reasons}


def dd_caps(mdd: float, caps: list[float]) -> dict:
    return {f"{c:.0%}": bool(abs(mdd) <= c) for c in caps}


def caps_text(caps: dict) -> str:
    return "；".join(f"{k} 上限{'符合' if ok else '不符'}" for k, ok in caps.items())


def acct_notes(acct: dict) -> list[str]:
    return [f"第 3 題未答，跌幅上限只報告：放進帳戶 {a['fraction']:.0%} 時最大跌幅 {a['with_sleeve']['max_drawdown']:.0%}，"
            f"{caps_text(a['drawdown_caps'])}" for a in acct.values() if "drawdown_caps" in a]


def verdict(reasons: list[str], extra_notes: list[str] | None = None, pending: str | None = None) -> dict:
    if pending:
        return {"pass": None, "status": f"待定：{pending}", "reasons": reasons, "notes": extra_notes or []}
    ok = not reasons
    return {"pass": ok, "status": "通過 → 模擬實驗（6 個月）" if ok else "不通過 → 移除",
            "reasons": reasons or ["登記的門檻全部通過"], "notes": extra_notes or []}


# ---------- S1 ----------

def run_s1(panel: Panel, reg: dict, cm: dict, log=print) -> dict:
    cfg, th, exe, cap = reg["S1"], reg["thresholds"]["S1"], reg["execution"], reg["capital"]
    per = Periods.of(reg["periods"]["tw"])
    lev = cfg["levered"]
    last = panel.close[lev].last_valid_index()
    p = panel.slice(None, str(last))
    mkt = market_from_panel(p, [lev, "0050"], exe["adv_days"])
    market = p.close[MARKET_ID]

    def evaluate_w(keys, weights_for, costs=cm["tw"]):
        info = {}

        def go(a, b):
            c, inf = run_weights(mkt, keys, weights_for, costs=costs, exe=exe, start=a, end=b, capital=cap)
            info.setdefault("runs", []).append(inf)
            return c, []
        r = evaluate(go, mkt, per, with_trades=False)
        is_run = info["runs"][0]
        years = len(mkt.dates[mkt.index_from(per.is_start):]) / 252
        r["rebalances"] = is_run["rebalances"]
        r["rebalances_per_year"] = round(is_run["rebalances"] / years, 1)
        return r

    def stress_is(keys, weights_for):
        a, b = mkt.index_from(per.is_start), mkt.index_to(per.is_end)
        c, _ = run_weights(mkt, keys, weights_for, costs=cm["tw_stress"], exe=exe, start=a, end=b, capital=cap)
        return stats(c, None, per.is_start, per.is_end)

    hold = ["hold"] * len(mkt.dates)
    bench = evaluate_w(hold, lambda k: {"0050": 1.0})
    rule_on = on_signal(EtfRule("ma", n=cfg["trend_ma"], band=cfg["band"]), market).astype(float).tolist()
    out = {"name": cfg["name"], "data_through": str(last), "bench_0050": strip(bench), "versions": {}}
    for version, resid in cfg["residual_versions"].items():
        def wf(tier, resid=resid):
            w = {lev: float(tier)}
            if resid == "0050":
                w["0050"] = 1.0 - float(tier)
            return w
        rule = evaluate_w(rule_on, wf)
        rule["stress"] = stress_is(rule_on, wf)
        rows = []
        for tv in sorted([cfg["target_vol_main"], *cfg["target_vol_neighbors"]]):
            keys = s1_tiers(market, tv, cfg).tolist()
            r = evaluate_w(keys, wf)
            r["stress"] = stress_is(keys, wf)
            r["params"], r["label"] = {"target_vol": tv}, f"目標波動 {tv:.0%}"
            r["is_reasons"] = judge_s1_is(r, rule, bench, th)
            r["oos_reasons"] = judge_s1_oos(r, rule)
            r["drawdown_caps"] = dd_caps(r["in_sample"]["max_drawdown"], reg["thresholds"]["drawdown_caps_reported"])
            r["main"] = tv == cfg["target_vol_main"]
            rows.append(r)
            log(f"S1 {version} T={tv:.0%}：樣本內年化 {r['in_sample']['cagr']:.1%} 跌幅 {r['in_sample']['max_drawdown']:.0%}"
                f" Sharpe {r['in_sample']['sharpe']}；樣本外 {r['oos_new']['cagr']:.1%}／{r['oos_continuous']['cagr']:.1%}")
        mi = next(k for k, r in enumerate(rows) if r["main"])
        reasons = rows[mi]["is_reasons"] + rows[mi]["oos_reasons"] + grid_checks(rows, mi, ["target_vol"],
                                                                                   above=reg["thresholds"]["grid_neighbors_pass_fraction_above"])
        notes = [f"第 3 題未答，跌幅上限只報告：{caps_text(rows[mi]['drawdown_caps'])}（樣本內最大跌幅 "
                 f"{rows[mi]['in_sample']['max_drawdown']:.0%}）"]
        out["versions"][version] = {"residual": resid, "rule": strip(rule), "grid": [strip(r) for r in rows],
                                    "verdict": verdict(reasons, notes)}
    main_v = cfg["residual_main"]
    out["main"] = {"target_vol": cfg["target_vol_main"], "residual_version": main_v,
                   "residual": cfg["residual_versions"][main_v], "reason": cfg["residual_main_reason"]}
    out["verdict"] = out["versions"][main_v]["verdict"]
    return out


# ---------- S2 ----------

def s2_signals(close_adj: pd.Series, trend: pd.Series, rsi_below: float, trend_ma: int, rsi_days: int = 2) -> pd.Series:
    rsi = rsi_wilder(close_adj, rsi_days)
    return (trend > sma(trend, trend_ma)) & (rsi < rsi_below) & close_adj.notna()


def run_s2(panel: Panel, us: dict | None, us_source: str, reg: dict, cm: dict, base_curve: pd.Series | None,
           bench_curve: pd.Series | None, log=print) -> dict:
    cfg, th, exe, cap = reg["S2"], reg["thresholds"]["short"], reg["execution"], reg["capital"]
    per_tw, per_us = Periods.of(reg["periods"]["tw"]), Periods.of(reg["periods"]["us"])
    combos = [(t, n) for t in cfg["grid"]["rsi_below"] for n in cfg["grid"]["trend_ma"]]

    def one(mkt: Market, close_adj: pd.Series, trend: pd.Series, t, n, per, costs, max_hold, with_cost_checks=True):
        sig = s2_signals(close_adj, trend, t, n, cfg["rsi_days"]).to_numpy().reshape(-1, 1)
        ex_ma = sma(close_adj.ffill(), cfg["exit_ma"]).to_numpy().reshape(-1, 1)
        rank = np.zeros_like(ex_ma)

        def go(costs_):
            return lambda a, b: run_short(mkt, sig, rank, ex_ma, slots=1, max_hold=max_hold, costs=costs_, exe=exe,
                                          start=a, end=b, capital=cap)
        r = evaluate(go(costs[0]), mkt, per)
        if with_cost_checks:
            a, b = mkt.index_from(per.is_start), mkt.index_to(per.is_end)
            for key, c in (("stress", costs[1]), ("extra", costs[2])):
                cv, tr = go(c)(a, b)
                r[key] = stats(cv, tr, per.is_start, per.is_end)
        return r

    def bench_hold(mkt, per, costs):
        return evaluate(lambda a, b: (run_weights(mkt, ["hold"] * len(mkt.dates), lambda k: {mkt.ids[0]: 1.0},
                                                  costs=costs, exe=exe, start=a, end=b, capital=cap)[0], []),
                        mkt, per, with_trades=False)

    # 台股 0050
    mkt = market_from_panel(panel, ["0050"], exe["adv_days"])
    close_adj, trend = panel.close["0050"], panel.close[MARKET_ID]
    tw_costs = (cm["tw"], cm["tw_stress"], cm["tw_extra"])
    bench = bench_hold(mkt, per_tw, cm["tw"])
    rows = []
    for t, n in combos:
        r = one(mkt, close_adj, trend, t, n, per_tw, tw_costs, cfg["max_hold_days"])
        r["params"], r["label"] = {"rsi_below": t, "trend_ma": n}, f"RSI(2) < {t}、{n} 日線"
        r["is_reasons"] = judge_short_is(r, bench, th, cfg["min_trades"], cfg["min_trades_half"], cfg["min_avg_net"])
        r["oos_reasons"] = judge_short_oos(r, bench, th)
        rows.append(r)
        log(f"S2 0050 {r['label']}：樣本內 {r['in_sample']['trades']} 筆 PF {r['in_sample']['profit_factor']} "
            f"每筆 {r['in_sample']['avg_net'] or 0:.2%}；樣本外 PF {r['oos_new']['profit_factor']}／"
            f"{r['oos_continuous']['profit_factor']}")
    mi = select_main(rows, cfg["min_trades"])
    for k, r in enumerate(rows):
        r["main"] = k == mi
    main = rows[mi]
    t_main, n_main = main["params"]["rsi_below"], main["params"]["trend_ma"]
    reasons = main["is_reasons"] + main["oos_reasons"] + grid_checks(
        rows, mi, ["rsi_below", "trend_ma"], above=reg["thresholds"]["grid_neighbors_pass_fraction_above"])
    acct = {}
    if base_curve is not None and bench_curve is not None:
        for v, frac in reg["sleeve"]["fractions"].items():
            acct[v] = account_check(base_curve, main["_curve"], bench_curve, frac, th, per_tw.is_start, per_tw.is_end)
        reasons += acct[reg["sleeve"]["main"]]["reasons"]
        for v in acct:
            acct[v]["drawdown_caps"] = dd_caps(acct[v]["with_sleeve"]["max_drawdown"],
                                               reg["thresholds"]["drawdown_caps_reported"])
    appendix = {"0050": strip(one(mkt, close_adj, trend, t_main, n_main, per_tw, tw_costs,
                                  cfg["appendix_max_hold_days"], with_cost_checks=False))}
    out = {"name": cfg["name"], "main": main["params"], "bench_0050": strip(bench),
           "grid_0050": [strip(r) for r in rows], "account": acct, "us_source": us_source, "us": {}}

    # 美股驗證：同一組參數
    us_pending = None
    if us is None:
        us_pending = f"S2 美股（SPY、QQQ）沒有資料：{us_source}"
    else:
        us_costs = (cm["us"], cm["us_stress"], cm["us_extra"])
        for sid in cfg["validate_markets"]:
            df = us[sid]
            df = df[df["date"] >= reg["periods"]["us"]["data_start"]]
            m = market_from_us(df, sid, exe["adv_days"])
            ca = pd.Series(m.close[:, 0], index=m.dates)
            b = bench_hold(m, per_us, cm["us"])
            r = one(m, ca, ca, t_main, n_main, per_us, us_costs, cfg["max_hold_days"])
            r["is_reasons"] = judge_short_is(r, b, th, cfg["min_trades"], cfg["min_trades_half"], cfg["min_avg_net"],
                                             bench_name=sid)
            r["oos_reasons"] = judge_short_oos(r, b, th, bench_name=sid)
            reasons += [f"{sid}：{x}" for x in r["is_reasons"] + r["oos_reasons"]]
            ap = one(m, ca, ca, t_main, n_main, per_us, us_costs, cfg["appendix_max_hold_days"], with_cost_checks=False)
            appendix[sid] = strip(ap)
            out["us"][sid] = {"data": [m.dates[0], m.dates[-1]], "bench_hold": strip(b), **strip(r)}
            log(f"S2 {sid} 同參數：樣本內 {r['in_sample']['trades']} 筆 PF {r['in_sample']['profit_factor']}；"
                f"樣本外 PF {r['oos_new']['profit_factor']}／{r['oos_continuous']['profit_factor']}")
    out["appendix_5day"] = appendix
    notes = ["需要每天開盤前下單；不能每天下單時通過也只放模擬實驗", "樣本外只拿來否決", *acct_notes(acct)]
    out["verdict"] = verdict(reasons, notes, pending=us_pending if not reasons else None)
    if us_pending and reasons:
        out["verdict"]["notes"].append(us_pending)
    return out


# ---------- S3 ----------

@dataclass
class S3Data:
    mkt: Market
    in_top: dict  # n → bool 陣列
    base_sig: np.ndarray  # 收盤 > 200 日線、RSI(2) < 5、不是收跌停、有收盤（還沒套標的池和跌幅）
    ret5: np.ndarray
    ex_ma: np.ndarray
    pool_ref: dict


def prepare_s3(panel: Panel, reg: dict, log=print) -> S3Data:
    cfg = reg["S3"]
    stocks = panel.stocks()
    traded = panel.close[stocks].notna()
    avg = avg_turnover(panel.turnover[stocks].fillna(0.0), traded, cfg["turnover_days"])
    tops = {n: top_n_mask(avg, n) for n in (cfg["universe_top_n"], cfg["universe_sensitivity_top_n"])}
    ever = tops[cfg["universe_sensitivity_top_n"]].any(axis=0)
    ids = [s for s in stocks if ever.get(s, False)]
    log(f"S3 標的池：曾進前 {cfg['universe_sensitivity_top_n']} 名的普通股 {len(ids)} 檔")
    mkt = market_from_panel(panel, ids, reg["execution"]["adv_days"])
    close = panel.close[ids]
    c = close.ffill()
    ma = sma(c, cfg["trend_ma"])
    rsi = rsi_wilder(close, cfg["rsi_days"])
    ret5 = c / c.shift(5) - 1
    day_ret = close / c.shift(1) - 1
    thr = np.array([-(limit_pct(str(d)) - LIMIT_MARGIN) for d in close.index])
    limit_down = day_ret.le(pd.Series(thr, index=close.index), axis=0)
    base = close.notna() & (close > ma) & (rsi < cfg["rsi_below"]) & ~limit_down
    in_top = {n: m[ids].to_numpy(bool) for n, m in tops.items()}
    # 參考：前 100 名等權、每月第一個交易日換（用前一天的排名），不計成本
    top = tops[cfg["universe_top_n"]][ids].to_numpy(bool)
    months = [str(x)[:7] for x in close.index]
    members = np.zeros_like(top)
    cur = np.zeros(top.shape[1], dtype=bool)
    for t in range(1, len(months)):
        if months[t] != months[t - 1]:
            cur = top[t - 1]
        members[t] = cur
    pool = c.pct_change().where(members).mean(axis=1).fillna(0.0)
    pool_curve = (1 + pool).cumprod()
    return S3Data(mkt, in_top, base.to_numpy(bool), ret5.to_numpy(float), sma(c, cfg["exit_ma"]).to_numpy(float),
                  {"curve": pool_curve})


def run_s3(panel: Panel, reg: dict, cm: dict, base_curve: pd.Series | None, bench_curve: pd.Series | None,
           bench: dict, log=print) -> dict:
    cfg, th, exe, cap = reg["S3"], reg["thresholds"]["short"], reg["execution"], reg["capital"]
    per = Periods.of(reg["periods"]["tw"])
    d = prepare_s3(panel, reg, log)
    mkt = d.mkt

    def runner(x, m, costs, top_n, max_hold, rng_seed=None):
        sig = d.base_sig & d.in_top[top_n] & (d.ret5 <= -x)

        def go(a, b):
            rng = None if rng_seed is None else np.random.default_rng(rng_seed)
            return run_short(mkt, sig, d.ret5, d.ex_ma, slots=m, max_hold=max_hold, costs=costs, exe=exe,
                             start=a, end=b, capital=cap, rng=rng)
        return go

    def full(x, m, top_n=cfg["universe_top_n"], max_hold=cfg["max_hold_days"], seed=None, offset=0, costs_checks=True):
        r = evaluate(runner(x, m, cm["tw"], top_n, max_hold, seed), mkt, per, offset=offset)
        if costs_checks:
            a, b = mkt.index_from(per.is_start) + offset, mkt.index_to(per.is_end)
            for key, c in (("stress", cm["tw_stress"]), ("extra", cm["tw_extra"])):
                cv, tr = runner(x, m, c, top_n, max_hold, seed)(a, b)
                r[key] = stats(cv, tr, per.is_start, per.is_end)
        return r

    judge_is = lambda r: judge_short_is(r, bench, th, cfg["min_trades"], cfg["min_trades_half"], cfg["min_avg_net"])  # noqa: E731
    rows = []
    for x in cfg["grid"]["drop5_at_least"]:
        for m in cfg["grid"]["slots"]:
            r = full(x, m)
            r["params"], r["label"] = {"drop5_at_least": x, "slots": m}, f"5 日跌 ≥ {x:.0%}、最多 {m} 檔"
            r["is_reasons"], r["oos_reasons"] = judge_is(r), judge_short_oos(r, bench, th)
            rows.append(r)
            log(f"S3 {r['label']}：樣本內 {r['in_sample']['trades']} 筆 PF {r['in_sample']['profit_factor']} "
                f"每筆 {r['in_sample']['avg_net'] or 0:.2%}；樣本外 PF {r['oos_new']['profit_factor']}／"
                f"{r['oos_continuous']['profit_factor']}")
    mi = select_main(rows, cfg["min_trades"])
    for k, r in enumerate(rows):
        r["main"] = k == mi
    main = rows[mi]
    x_main, m_main = main["params"]["drop5_at_least"], main["params"]["slots"]
    reasons = main["is_reasons"] + main["oos_reasons"] + grid_checks(
        rows, mi, ["drop5_at_least", "slots"], above=reg["thresholds"]["grid_neighbors_pass_fraction_above"])
    acct = {}
    if base_curve is not None and bench_curve is not None:
        for v, frac in reg["sleeve"]["fractions"].items():
            acct[v] = account_check(base_curve, main["_curve"], bench_curve, frac, th, per.is_start, per.is_end)
            acct[v]["drawdown_caps"] = dd_caps(acct[v]["with_sleeve"]["max_drawdown"],
                                               reg["thresholds"]["drawdown_caps_reported"])
        reasons += acct[reg["sleeve"]["main"]]["reasons"]

    # E7 路徑測試
    runs = []
    for i in range(cfg["path_runs"]):
        r = full(x_main, m_main, seed=i, offset=i)
        runs.append(strip(r))
    path = path_summary(runs, bench, th, cfg)
    reasons += path["reasons"]
    log(f"S3 路徑測試：樣本內 PF 中位數 {path['median']['in_sample']['profit_factor']}，"
        f"第 2 差 {path['pct10_pf']['in_sample']}")

    appendix = strip(full(x_main, m_main, max_hold=cfg["appendix_max_hold_days"], costs_checks=False))
    sens = None
    if not reasons:
        s = full(x_main, m_main, top_n=cfg["universe_sensitivity_top_n"])
        s_reasons = judge_is(s) + judge_short_oos(s, bench, th)
        sens = {**strip(s), "reasons": s_reasons}
        reasons += [f"前 {cfg['universe_sensitivity_top_n']} 名敏感度：{x}" for x in s_reasons]
    pool = d.pool_ref["curve"]
    pool_ref = {"in_sample": stats(pool, None, per.is_start, per.is_end),
                "oos_continuous": stats(pool, None, per.oos_start, None),
                "note": "前 100 名等權、每月第一個交易日換，不計成本，只參考"}
    notes = ["需要每天開盤前下單；不能每天下單時通過也只放模擬實驗", "全額交割、處置股沒有歷史名單（已知偏差）",
             "樣本外只拿來否決", *acct_notes(acct)]
    return {"name": cfg["name"], "main": main["params"], "grid": [strip(r) for r in rows], "account": acct,
            "path_test": path, "appendix_5day": appendix, "universe_250": sens if sens else "S3 沒通過，沒跑（只在通過後否決用）",
            "pool_equal_weight": pool_ref, "stock_count": len(mkt.ids), "verdict": verdict(reasons, notes)}


def path_summary(runs: list[dict], bench: dict, th: dict, cfg: dict) -> dict:
    """20 次的每個數字取中位數，拿中位數過短線樣本內門檻和兩種樣本外；第 2 差那次的 PF ≥ 1.0（三段各自）。"""
    def med(path):
        vals = []
        for r in runs:
            x = r
            for k in path:
                x = x[k]
            vals.append(x)
        return vals

    keys = ["cagr", "max_drawdown", "sharpe", "total_return", "trades", "profit_factor", "avg_net", "exposure_cagr"]

    def med_dict(*path):
        out = {}
        for k in keys:
            v = [pf_value(x) if k == "profit_factor" else x.get(k) for x in med(path)]
            v = [float(y) for y in v if y is not None]
            out[k] = float(np.median(v)) if v else None
        return out

    median = {"in_sample": med_dict("in_sample"), "halves": {h: med_dict("halves", h) for h in runs[0]["halves"]},
              "oos_new": med_dict("oos_new"), "oos_continuous": med_dict("oos_continuous"),
              "stress": med_dict("stress"), "extra": med_dict("extra")}
    reasons = [f"路徑測試中位數：{x}" for x in judge_short_is(median, bench, th, cfg["min_trades"], cfg["min_trades_half"],
                                                         cfg["min_avg_net"]) + judge_short_oos(median, bench, th)]
    pct10 = {}
    for part in ("in_sample", "oos_new", "oos_continuous"):
        v = sorted(pf_value(r[part]) for r in runs)
        pct10[part] = v[1] if len(v) > 1 else v[0]
        if pct10[part] < th["path_pct10_pf"]:
            reasons.append(f"路徑測試第 10 百分位（第 2 差）{part} PF {pct10[part]:.2f} < {th['path_pct10_pf']}")
    return {"runs": len(runs), "median": json_safe(median), "pct10_pf": json_safe(pct10), "reasons": reasons,
            "per_run": [{"seed": i, "offset": i, "in_sample_pf": json_safe(pf_value(r["in_sample"])),
                         "oos_new_pf": json_safe(pf_value(r["oos_new"])),
                         "oos_continuous_pf": json_safe(pf_value(r["oos_continuous"])),
                         "in_sample_trades": r["in_sample"]["trades"]} for i, r in enumerate(runs)]}


# ---------- 全部 ----------

# 登記後才改的地方（E0：留紀錄；docs/r3_registration.md 最後一節「登記後修改」），known_biases 列一行
POST_REGISTRATION_NOTE = (
    "登記後修改（事後加的，留紀錄）：「權重型買單被每筆 ≤ 20 日平均成交值 1% 上限截掉的部分，隔天補買」"
    "是事前登記（078af47）之後、看過冒煙測試結果（S1、S2-0050 初步不通過）才加的；"
    "同時套用到現行 ETF 規則等所有權重型模擬（現行規則樣本內 29.6%／−37.3%，跟既有回測結果一樣）；"
    "改之前和改之後 S1、S2 都不通過；冒煙測試也算進試驗次數。詳見 docs/r3_registration.md「登記後修改」"
)


def known_biases(reg: dict, us_source: str) -> list[str]:
    return [
        "試驗次數：S1 6 次（主選事先固定）；S2 0050 格點 6 組（拿來挑）＋ SPY、QQQ 驗證 2 ＋ 5 天附錄 3；"
        "S3 格點 6 組（拿來挑）＋ 5 天附錄 1 ＋ 路徑測試 20 次＋（通過才跑）前 250 名 1。法人連續買超重驗另計",
        "全額交割、處置股、注意股沒有歷史名單，S3 可能買到實際上要預收款券或分盤交易的股票",
        "除權息只有「2015～2026 曾進成交值前 200 名」的股票；S3 的前 100 名大多在內，少數沒有的除息日會被當成下跌",
        "限價成交只看開盤、最高、最低，不知道盤中先碰到哪個價；開盤之後才碰到限價也算成交",
        "台股 ETF（0050、00631L）不檢查漲跌停；交割 T+2 不計，賣出的錢當天可以再買",
        "停牌日的均線、RSI 用前一天收盤補；S3 路徑測試錯開起始日時，比較用的 0050 基準沒有跟著錯開",
        "資料從 2015-01 開始，200 日線要到 2015 年 10 月才有，之前 S1、現行規則都是空方、S2、S3 沒有訊號",
        f"S2 美股資料：{us_source}；美股成本只用每邊固定比例，沒算匯差、複委託低消和股息預扣稅",
        "樣本外（2022 以後）的大盤走勢研究者已經看過，不是完全乾淨；這輪的規格是看過前兩輪結果後提的",
        "E8 帳戶檢查用「每天固定比例」近似，實際帳戶的比例會飄",
        "持有中下市或長期停牌的股票照最後收盤價估值，賣掉之前一直佔一格",
        POST_REGISTRATION_NOTE,
    ]


def run_all(panel: Panel, reg: dict, sha: str, us: dict | None, us_source: str, log=print) -> dict:
    t0 = time.monotonic()
    cm = cost_models(reg)
    result = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "data_through": str(panel.dates[-1]),
              "registration": {"file": "config/r3_registration.json", "sha256": sha,
                               "doc": "docs/r3_registration.md", "registered_on": reg["registered_on"]},
              "periods": reg["periods"], "costs": reg["costs"], "execution": reg["execution"],
              "capital": reg["capital"], "has_stocks": len(panel.stocks()) > 0}
    s1 = run_s1(panel, reg, cm, log)
    log(f"S1 完成（{time.monotonic() - t0:.0f} 秒）：{s1['verdict']['status']}")
    # E8 的帳戶底：現行 ETF 規則（0050 版）從樣本內起點一路跑的淨值
    base_curve, bench_curve, bench = s1_base_curves(panel, reg, cm)
    s2 = run_s2(panel, us, us_source, reg, cm, base_curve, bench_curve, log)
    log(f"S2 完成（{time.monotonic() - t0:.0f} 秒）：{s2['verdict']['status']}")
    if result["has_stocks"]:
        s3 = run_s3(panel, reg, cm, base_curve, bench_curve, bench, log)
        log(f"S3 完成（{time.monotonic() - t0:.0f} 秒）：{s3['verdict']['status']}")
    else:
        s3 = {"name": reg["S3"]["name"], "verdict": verdict([], pending="沒有個股資料（需要完整資料庫）")}
    s4 = {"name": reg["S4"]["name"], "verdict": {"pass": None, "status": reg["S4"]["status"], "reasons": [], "notes": []}}
    result["strategies"] = {"S1": s1, "S2": s2, "S3": s3, "S4": s4}
    result["summary"] = {k: v["verdict"]["status"] for k, v in result["strategies"].items()}
    result["known_biases"] = known_biases(reg, us_source)
    result["elapsed_seconds"] = round(time.monotonic() - t0)
    return json_safe(_drop_private(result))


def _drop_private(x):
    if isinstance(x, dict):
        return {k: _drop_private(v) for k, v in x.items() if not str(k).startswith("_")}
    if isinstance(x, list):
        return [_drop_private(v) for v in x]
    return x


def s1_base_curves(panel: Panel, reg: dict, cm: dict) -> tuple[pd.Series, pd.Series, dict]:
    """現行 ETF 規則（0050 版）和 0050 一直抱，從樣本內起點一路跑；也回傳 0050 的各段成績（S2、S3 的基準）。"""
    cfg, exe, cap = reg["S1"], reg["execution"], reg["capital"]
    per = Periods.of(reg["periods"]["tw"])
    mkt = market_from_panel(panel, [cfg["levered"], "0050"], exe["adv_days"])
    on = on_signal(EtfRule("ma", n=cfg["trend_ma"], band=cfg["band"]), panel.close[MARKET_ID]).astype(float).tolist()
    a, last = mkt.index_from(per.is_start), len(mkt.dates) - 1
    base, _ = run_weights(mkt, on, lambda t: {cfg["levered"]: t, "0050": 1 - t}, costs=cm["tw"], exe=exe,
                          start=a, end=last, capital=cap)
    m50 = market_from_panel(panel, ["0050"], exe["adv_days"])
    hold = ["hold"] * len(m50.dates)
    go = lambda s, e: (run_weights(m50, hold, lambda k: {"0050": 1.0}, costs=cm["tw"], exe=exe, start=s, end=e,  # noqa: E731
                                   capital=cap)[0], [])
    bench = evaluate(go, m50, per, with_trades=False)
    return base, bench["_curve"], bench


def frozen_result(out: str | Path, sha: str) -> bool:
    """out 已經是同一份登記（sha256 一樣）跑出來的結果就回 True（不該覆寫）。檔案不在或讀不懂回 False。"""
    path = Path(out)
    if not path.is_file():
        return False
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(old, dict) and (old.get("registration") or {}).get("sha256") == sha


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="第三輪新策略（事前登記）回測")
    ap.add_argument("--db", required=True, help="完整資料庫 data/twswing.sqlite")
    ap.add_argument("--registration", default=str(REG_PATH))
    ap.add_argument("--out", default=str(RESULTS_PATH))
    ap.add_argument("--us-csv", help="SPY、QQQ 日K（stock_id,date,open,high,low,close,adj_close[,volume]）")
    ap.add_argument("--no-download", action="store_true", help="不用 yfinance 下載 SPY、QQQ")
    ap.add_argument("--force", action="store_true",
                    help="輸出檔已經是同一份登記（sha256 一樣）的結果也重跑覆寫（預設拒絕：同一份登記跑完不能改）")
    args = ap.parse_args(argv)

    t0 = time.monotonic()
    reg, sha = load_registration(args.registration)
    if not args.force and frozen_result(args.out, sha):
        print(f"{args.out} 已經是這份登記（sha256 {sha[:12]}…）的結果，不重跑也不覆寫（同一份登記跑完不能改；"
              "真的要重跑請加 --force）", flush=True)
        return
    panel = load_tw(args.db)
    print(f"讀入 {len(panel.dates)} 天、{len(panel.stocks())} 檔個股（{time.monotonic() - t0:.0f} 秒）", flush=True)
    s2 = reg["S2"]
    us, src = load_us(args.db, s2["validate_markets"], reg["periods"]["us"]["data_start"], args.us_csv,
                      download=not args.no_download, log=lambda m: print(m, flush=True))
    print(f"S2 美股資料來源：{src}", flush=True)
    result = run_all(panel, reg, sha, us, src, log=lambda m: print(m, flush=True))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("\n### 第三輪新策略判定")
    for k, v in result["summary"].items():
        print(f"- {k}：{v}")
        for reason in result["strategies"][k]["verdict"]["reasons"][:6]:
            print(f"  - {reason}")
    print(f"\n寫入 {args.out}（共 {time.monotonic() - t0:.0f} 秒）")


if __name__ == "__main__":
    main()
