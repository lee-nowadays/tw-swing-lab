"""把長表（每列一檔一天）轉成寬表（列 = 日期、欄 = 股票），計算訊號都用寬表。

價格一律用還原價計算訊號與報酬；raw_close 留著顯示用。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from twswing.data.adjust import adjust_prices

MARKET_ID = "TAIEX"
ETF_IDS = ("0050", "00631L")


@dataclass
class Panel:
    dates: pd.Index
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    raw_close: pd.DataFrame
    volume: pd.DataFrame
    turnover: pd.DataFrame
    foreign_net: pd.DataFrame | None = None
    trust_net: pd.DataFrame | None = None
    revenue_high: pd.DataFrame | None = None  # 當天已公布的最新月營收是否創 12 個月新高
    revenue_yoy: pd.DataFrame | None = None  # 當天已公布的最新月營收年增率
    names: dict[str, str] = field(default_factory=dict)
    common: list[str] = field(default_factory=list)  # 普通股（算大盤寬度、選股用）
    # 還原價用到的除權息（股票, 日期）：每天往前跑的模擬帳戶用來檢查一次補好幾天時有沒有還原錯位（Engine.check_catch_up）
    actions_applied: frozenset = frozenset()
    # 正式下市日（stocks.delisted_on，公告就知道）：持有中的部位在這天出場（第五輪 F1，見 Engine）
    delisted: dict[str, str] = field(default_factory=dict)

    @property
    def market(self) -> pd.Series:
        return self.close[MARKET_ID]

    def stocks(self) -> list[str]:
        return [c for c in self.common if c in self.close.columns]

    def slice(self, start: str | None = None, end: str | None = None) -> "Panel":
        def cut(df):
            return None if df is None else df.loc[start:end]

        p = Panel(
            dates=self.close.loc[start:end].index,
            **{k: cut(getattr(self, k)) for k in
               ["open", "high", "low", "close", "raw_close", "volume", "turnover",
                "foreign_net", "trust_net", "revenue_high", "revenue_yoy"]},
            names=self.names,
            common=self.common,
            actions_applied=self.actions_applied,
            delisted=self.delisted,
        )
        return p


def _wide(df: pd.DataFrame, col: str, dates: pd.Index) -> pd.DataFrame:
    return df.pivot(index="date", columns="stock_id", values=col).reindex(dates).astype(float)


def build_panel(
    prices: pd.DataFrame,
    actions: pd.DataFrame | None = None,
    institutional: pd.DataFrame | None = None,
    revenue: pd.DataFrame | None = None,
    stocks: pd.DataFrame | None = None,
) -> Panel:
    """prices 需含 TAIEX。dates 以加權指數有資料的日子為準。"""
    prices = prices.copy()
    prices["stock_id"] = prices["stock_id"].astype(str)
    actions = actions if actions is not None else pd.DataFrame(columns=["stock_id", "date", "before_price", "after_price"])
    adj = adjust_prices(prices, actions)
    dates = pd.Index(sorted(adj.loc[adj["stock_id"] == MARKET_ID, "date"].unique()), name="date")

    # 停牌或沒成交的日子：價格留空，回測視為不能成交
    tradable = adj[(adj["volume"] > 0) | (adj["stock_id"] == MARKET_ID)]
    wide = {c: _wide(tradable, f"adj_{c}", dates) for c in ["open", "high", "low", "close"]}
    panel = Panel(
        dates=dates,
        open=wide["open"],
        high=wide["high"],
        low=wide["low"],
        close=wide["close"],
        raw_close=_wide(tradable, "close", dates),
        volume=_wide(tradable, "volume", dates).fillna(0),
        turnover=_wide(tradable, "turnover", dates).fillna(0),
    )

    if institutional is not None and not institutional.empty:
        inst = institutional.copy()
        inst["stock_id"] = inst["stock_id"].astype(str)
        panel.foreign_net = _wide(inst, "foreign_net", dates)
        panel.trust_net = _wide(inst, "trust_net", dates)

    if revenue is not None and not revenue.empty:
        panel.revenue_high, panel.revenue_yoy = revenue_signals(revenue, dates)

    if stocks is not None and not stocks.empty:
        panel.names = dict(zip(stocks["stock_id"].astype(str), stocks["name"]))
        if "is_common" in stocks.columns:
            panel.common = sorted(stocks.loc[stocks["is_common"].astype(bool), "stock_id"].astype(str))
        if "delisted_on" in stocks.columns:
            d = stocks.dropna(subset=["delisted_on"])
            panel.delisted = {str(k): str(v)[:10] for k, v in zip(d["stock_id"], d["delisted_on"]) if str(v).strip()}
    if not panel.common:
        panel.common = sorted(c for c in panel.close.columns if c != MARKET_ID and c not in ETF_IDS)
    if not actions.empty:
        a = actions[(actions["before_price"] > 0) & (actions["after_price"] > 0)]
        a = a[(a["after_price"] / a["before_price"] - 1).abs() >= 1e-9]
        have = set(prices["stock_id"])
        panel.actions_applied = frozenset((str(s), str(d)) for s, d in zip(a["stock_id"], a["date"]) if str(s) in have)
    return panel


REVENUE_PUBLISH_LAG_DAYS = 10  # 月營收法定在次月 10 日前公布；以公布月份 1 日 + 10 天後才當作已知


def revenue_signals(revenue: pd.DataFrame, dates: pd.Index) -> tuple[pd.DataFrame, pd.DataFrame]:
    rev = revenue.copy()
    rev["stock_id"] = rev["stock_id"].astype(str)
    rev = rev.sort_values(["stock_id", "revenue_year", "revenue_month"])
    g = rev.groupby("stock_id")["revenue"]
    rev["is_high"] = (rev["revenue"] >= g.transform(lambda s: s.rolling(12, min_periods=12).max())).astype(float)
    rev.loc[g.cumcount() < 11, "is_high"] = np.nan
    rev["yoy"] = g.transform(lambda s: s / s.shift(12) - 1)
    rev["known"] = (pd.to_datetime(rev["date"]) + pd.Timedelta(days=REVENUE_PUBLISH_LAG_DAYS)).dt.strftime("%Y-%m-%d")
    out = []
    for col in ["is_high", "yoy"]:
        w = rev.pivot_table(index="known", columns="stock_id", values=col, aggfunc="last")
        w = w.reindex(w.index.union(dates)).sort_index().ffill(limit=45).reindex(dates)
        out.append(w)
    return out[0], out[1]
