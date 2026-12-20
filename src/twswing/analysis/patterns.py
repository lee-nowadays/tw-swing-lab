"""六種個股型態（第三輪只剩新高突破在算，其他五種移除、程式留著給重驗，見 active_patterns）。每種回傳收盤後的進場訊號（寬表 bool）與建議停損價（寬表）。

只看流動性夠的股票（20 日平均成交值 ≥ 5,000 萬）。訊號都只用當天收盤（含）以前的資料，
隔天開盤才進場。價格是還原價，所以當天的停損價就是實際股價。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from itertools import product

import numpy as np
import pandas as pd

from twswing.analysis.panel import Panel
from twswing.status import REMOVED_PATTERNS

MIN_TURNOVER = 50_000_000
UNIVERSE_TOP_N = 250  # 跟網站 web/daily.py liquid_ids 一樣：近 40 個日曆天平均成交值前 250 名
UNIVERSE_DAYS = 40


def top_turnover(panel: Panel, n: int = UNIVERSE_TOP_N, days: int = UNIVERSE_DAYS) -> pd.DataFrame:
    """每天收盤後（只用當天和以前的資料）近 days 個日曆天平均成交值前 n 名的個股（寬表 bool）。

    平均只算有成交的日子（跟資料庫 AVG(turnover) 一樣）。回測用它取代「2015～2026 曾進前 200 名」
    這個事後才知道的名單，讓每天的候選股只來自當天已知的成交值排名。
    """
    stocks = panel.stocks()
    t = panel.turnover[stocks].astype(float)
    traded = panel.volume[stocks] > 0
    idx = pd.DatetimeIndex(pd.to_datetime(pd.Index([str(d) for d in t.index])))
    window = f"{days + 1}D"  # 資料庫是 date >= 當天 - days（含頭尾）
    total = t.where(traded, 0.0).set_axis(idx).rolling(window, min_periods=1).sum()
    count = traded.astype(float).set_axis(idx).rolling(window, min_periods=1).sum()
    avg = (total / count.where(count > 0)).set_axis(t.index)
    rank = avg.rank(axis=1, ascending=False, method="first")
    return (rank <= n) & avg.gt(0)


@dataclass(frozen=True)
class PatternParams:
    pattern: str
    trail_ma: int = 20  # 收盤跌破這條均線，隔天賣
    max_stop: float = 0.10  # 停損最多離收盤價這麼遠
    opts: tuple = ()  # 型態自己的參數，(名稱, 值) 的 tuple

    def opt(self, key, default=None):
        return dict(self.opts).get(key, default)

    def to_dict(self):
        d = asdict(self)
        d["opts"] = dict(self.opts)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "PatternParams":
        return cls(d["pattern"], d.get("trail_ma", 20), d.get("max_stop", 0.10), tuple(sorted(d.get("opts", {}).items())))


@dataclass
class Signals:
    entry: pd.DataFrame
    stop: pd.DataFrame
    reason: str
    capped: pd.DataFrame | None = None  # 型態算出的停損比 max_stop 還遠、被截到上限的格子


class Features:
    """各型態共用的指標，一次算好。"""

    def __init__(self, panel: Panel, min_turnover: float = MIN_TURNOVER, universe_top_n: int | None = None,
                 ma_traded_days: bool = True):
        stocks = panel.stocks()
        self.panel = panel
        self.ma_traded_days = ma_traded_days
        # 每天的成交值前 N 名才可以進場（None 或 0 = 不限制）。相對強度照舊在所有流動性夠的股票裡排。
        self.universe = top_turnover(panel, universe_top_n) if universe_top_n else None
        self.c = panel.close[stocks]
        self.h = panel.high[stocks]
        self.l = panel.low[stocks]
        self.v = panel.volume[stocks]
        self._ma: dict[int, pd.DataFrame] = {}
        self.liquid = panel.turnover[stocks].rolling(20, min_periods=15).mean() >= min_turnover
        self.vol50 = self.v.rolling(50, min_periods=40).mean()
        ret126 = self.c / self.c.shift(126) - 1
        self.rs = ret126.where(self.liquid).rank(axis=1, pct=True)

    def ma(self, n: int) -> pd.DataFrame:
        """n 日均線。ma_traded_days=True（第五輪 F2，預設）：每檔只算有成交的日子（先 dropna 再 rolling n，
        再對回日期，沒成交的日子維持 NaN），跟網站 web/api.py 的出場提醒一樣。舊算法（False）一天零成交量
        就讓 n 日線 NaN n 天：這段期間「收盤跌破均線」永遠不成立、「收盤在 200 日線上」的進場也被擋掉。"""
        if n not in self._ma:
            if self.ma_traded_days:
                self._ma[n] = self.c.apply(lambda s: s.dropna().rolling(n, min_periods=n).mean().reindex(s.index))
            else:
                self._ma[n] = self.c.rolling(n, min_periods=n).mean()
        return self._ma[n]

    def cap_stop(self, stop: pd.DataFrame, max_stop: float) -> pd.DataFrame:
        floor = self.c * (1 - max_stop)
        stop = stop.where(stop < self.c * 0.995)  # 停損價高於收盤價沒有意義
        return stop.fillna(floor).clip(lower=floor)

    def too_far(self, stop: pd.DataFrame, max_stop: float) -> pd.DataFrame:
        """型態算出的停損比 max_stop 還遠（cap_stop 會把它截到上限）。"""
        return stop.where(stop < self.c * 0.995) < self.c * (1 - max_stop)

    def stop_signals(self, entry: pd.DataFrame, raw_stop: pd.DataFrame, max_stop: float, reason: str) -> Signals:
        return Signals(entry, self.cap_stop(raw_stop, max_stop), reason, self.too_far(raw_stop, max_stop))


def vcp(f: Features, p: PatternParams) -> Signals:
    w = p.opt("window", 10)
    tight = p.opt("tight", 0.10)
    c, h, l, v = f.c, f.h, f.l, f.v
    ma50, ma150, ma200 = f.ma(50), f.ma(150), f.ma(200)
    template = (
        (c > ma150) & (ma150 > ma200) & (ma50 > ma150) & (ma200 > ma200.shift(20))
        & (c >= l.rolling(250, min_periods=200).min() * 1.3)
        & (c >= h.rolling(250, min_periods=200).max() * 0.75)
    )

    def rng(lag):
        hh = h.shift(lag).rolling(w).max()
        ll = l.shift(lag).rolling(w).min()
        return (hh - ll) / hh

    r1, r2, r3 = rng(2 * w + 1), rng(w + 1), rng(1)
    contracting = (r1 > r2) & (r2 > r3) & (r3 <= tight)
    dry = v.shift(1).rolling(w).mean() < f.vol50 * 0.9
    pivot = h.shift(1).rolling(w).max()
    breakout = (c > pivot) & (v > f.vol50 * 1.5)
    entry = template & contracting & dry & breakout & f.liquid
    return f.stop_signals(entry, l.shift(1).rolling(w).min(), p.max_stop, "波動收縮後帶量突破")


PULLBACK_MAX_EXTENSION = 0.15  # 拉回型態：收盤離 20 日線最多 15%（固定值，不進參數格點）


def pullback(f: Features, p: PatternParams) -> Signals:
    m = p.opt("ma", 20)
    tol = p.opt("tol", 0.02)
    c, h, l = f.c, f.h, f.l
    ma_p, ma50, ma200 = f.ma(m), f.ma(50), f.ma(200)
    trend = (c > ma200) & (ma50 > ma200) & (ma50 > ma50.shift(10))
    # 逐日判斷：近 5 天內有一天的低點碰到「那一天」的均線（舊寫法拿 5 天最低點比今天的均線，
    # 一路噴出、均線跟著往上時也會算成碰到）
    touch_day = (l <= ma_p * (1 + tol)).astype(float).where(ma_p.notna())
    touched = (touch_day.rolling(5).max() == 1) & (l.rolling(5).min() >= ma50 * 0.97)
    not_extended = c <= f.ma(20) * (1 + PULLBACK_MAX_EXTENSION)
    turn = (c > h.shift(1)) & (c > ma_p)
    entry = trend & touched & not_extended & turn & f.liquid
    return f.stop_signals(entry, l.rolling(5).min() * 0.99, p.max_stop, f"上升趨勢中拉回 {m} 日線後轉強")


def breakout(f: Features, p: PatternParams) -> Signals:
    n = p.opt("n", 120)
    k = p.opt("vol", 1.5)
    c, v = f.c, f.v
    new_high = c > c.shift(1).rolling(n, min_periods=int(n * 0.9)).max()
    entry = new_high & (v > f.vol50 * k) & (c > f.ma(200)) & f.liquid
    return f.stop_signals(entry, f.l.rolling(10).min(), p.max_stop, f"創 {n} 日新高且帶量")


def momentum(f: Features, p: PatternParams) -> Signals:
    top = p.opt("top", 0.9)
    c = f.c
    entry = (f.rs >= top) & (c > f.ma(50)) & (c >= c.rolling(20).max()) & f.liquid
    return f.stop_signals(entry, f.ma(50) * 0.98, p.max_stop, f"半年漲幅排前 {1 - top:.0%} 且創 20 日新高")


def revenue(f: Features, p: PatternParams) -> Signals:
    yoy = p.opt("yoy", 0.0)
    panel = f.panel
    c = f.c
    if panel.revenue_high is None:
        empty = pd.DataFrame(False, index=c.index, columns=c.columns)
        return Signals(empty, c * np.nan, "月營收創新高")
    rh = panel.revenue_high.reindex(columns=c.columns) == 1
    ry = panel.revenue_yoy.reindex(columns=c.columns) >= yoy
    price_ok = (c > f.ma(20)) & (f.ma(20) > f.ma(60)) & (c >= c.rolling(20).max())
    entry = rh & ry & price_ok & f.liquid
    label = "月營收創 12 個月新高" + (f"、年增 {yoy:.0%} 以上" if yoy else "") + "，股價創 20 日新高"
    return f.stop_signals(entry, f.l.rolling(10).min(), p.max_stop, label)


def institutional(f: Features, p: PatternParams) -> Signals:
    n = p.opt("days", 3)
    who = p.opt("who", "trust")
    panel = f.panel
    c = f.c
    if panel.trust_net is None:
        empty = pd.DataFrame(False, index=c.index, columns=c.columns)
        return Signals(empty, c * np.nan, "法人連續買超")
    net = panel.trust_net if who == "trust" else panel.trust_net.add(panel.foreign_net, fill_value=0)
    net = net.reindex(columns=c.columns)
    streak = (net > 0).astype(float).rolling(n).sum() == n
    entry = streak & (c > f.ma(20)) & (c > c.shift(n)) & (c > f.ma(60)) & f.liquid
    label = f"{'投信' if who == 'trust' else '外資加投信'}連續 {n} 天買超"
    return f.stop_signals(entry, f.l.rolling(10).min(), p.max_stop, label)


PATTERNS = {
    "vcp": (vcp, "VCP 波動收縮突破"),
    "pullback": (pullback, "上升趨勢拉回"),
    "breakout": (breakout, "新高突破"),
    "momentum": (momentum, "相對強勢動能"),
    "revenue": (revenue, "月營收新高"),
    "institutional": (institutional, "法人連續買超"),
}



def active_patterns() -> list[str]:
    """每天要算、回測要選的型態（第三輪移除的不算，程式留著給重驗，見 twswing.status.REMOVED_PATTERNS）。"""
    return [k for k in PATTERNS if k not in REMOVED_PATTERNS]


PATTERN_OPTS = {
    "vcp": {"window": [8, 12], "tight": [0.08, 0.12]},
    "pullback": {"ma": [10, 20], "tol": [0.01, 0.03]},
    "breakout": {"n": [60, 120, 250], "vol": [1.5]},
    "momentum": {"top": [0.9, 0.95]},
    "revenue": {"yoy": [0.0, 0.2]},
    "institutional": {"days": [3, 5], "who": ["trust", "both"]},
}


def grid(pattern: str, trail=(10, 20, 50)) -> list[PatternParams]:
    opts = PATTERN_OPTS[pattern]
    keys = sorted(opts)
    out = []
    for values in product(*(opts[k] for k in keys)):
        for t in trail:
            out.append(PatternParams(pattern, trail_ma=t, opts=tuple(zip(keys, values))))
    return out


def signals(f: Features, p: PatternParams) -> Signals:
    s = PATTERNS[p.pattern][0](f, p)
    if f.universe is not None:
        s.entry = s.entry & f.universe.reindex(index=s.entry.index, columns=s.entry.columns, fill_value=False)
    return s
