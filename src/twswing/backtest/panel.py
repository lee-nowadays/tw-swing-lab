"""把資料庫的資料整理成「日期 × 股票」的寬表，供策略與回測引擎使用。價格皆為還原價。"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from twswing.data.adjust import adjust_prices
from twswing.data.store import Store
from twswing.universe import is_common_stock, monthly_universe

BENCHMARK = "0050"
INDEX = "TAIEX"


@dataclass
class Panel:
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    trust_net: pd.DataFrame
    in_universe: pd.DataFrame  # bool：當月是否在標的池
    index_close: pd.Series     # 加權指數
    benchmark_close: pd.Series  # 0050 還原收盤
    names: dict[str, str]
    delisted_on: dict[str, str] = field(default_factory=dict)  # 已公告的下市日

    @property
    def dates(self) -> pd.Index:
        return self.close.index

    @property
    def stocks(self) -> pd.Index:
        return self.close.columns


def universe_mask(universe: dict[str, list[str]], dates: pd.Index, stocks: pd.Index) -> pd.DataFrame:
    mask = pd.DataFrame(False, index=dates, columns=stocks)
    by_month = {day[:7]: ids for day, ids in universe.items()}
    for month, rows in pd.Series(dates, index=dates).groupby(lambda d: d[:7]):
        ids = [s for s in by_month.get(month, []) if s in mask.columns]
        if ids:
            mask.loc[rows.index, ids] = True
    return mask


def build_panel(
    prices: pd.DataFrame,
    actions: pd.DataFrame,
    institutional: pd.DataFrame,
    trading_days: pd.Series,
    universe: dict[str, list[str]],
    names: dict[str, str] | None = None,
    delisted_on: dict[str, str] | None = None,
) -> Panel:
    days = pd.Index(sorted(trading_days))
    adj = adjust_prices(prices, actions)

    def wide(df: pd.DataFrame, col: str) -> pd.DataFrame:
        return df.pivot(index="date", columns="stock_id", values=col).reindex(days).astype(float)

    stock_ids = sorted({s for ids in universe.values() for s in ids})
    stocks_adj = adj[adj["stock_id"].isin(stock_ids)]
    close = wide(stocks_adj, "adj_close").reindex(columns=stock_ids)
    trust = (
        wide(institutional[institutional["stock_id"].isin(stock_ids)], "trust_net")
        if not institutional.empty
        else pd.DataFrame(index=days, columns=stock_ids, dtype=float)
    ).reindex(columns=stock_ids)

    index_close = wide(adj[adj["stock_id"] == INDEX], "close").get(INDEX, pd.Series(index=days, dtype=float))
    bench_close = wide(adj[adj["stock_id"] == BENCHMARK], "adj_close").get(BENCHMARK, pd.Series(index=days, dtype=float))

    return Panel(
        open=wide(stocks_adj, "adj_open").reindex(columns=stock_ids),
        high=wide(stocks_adj, "adj_high").reindex(columns=stock_ids),
        low=wide(stocks_adj, "adj_low").reindex(columns=stock_ids),
        close=close,
        volume=wide(stocks_adj, "volume").reindex(columns=stock_ids),
        trust_net=trust,
        in_universe=universe_mask(universe, days, close.columns),
        index_close=index_close,
        benchmark_close=bench_close,
        names=names or {},
        delisted_on=delisted_on or {},
    )


def load_panel(store: Store, start: str, end: str, top_n: int, always_include: tuple[str, ...] = ()) -> Panel:
    stocks = store.read("SELECT stock_id, name, market, industry, delisted_on FROM stocks")
    common = stocks[
        stocks.apply(lambda r: is_common_stock(r.stock_id, r.industry, r["name"]) and r.market != "emerging", axis=1)
    ]["stock_id"]
    days = store.trading_days(start, end)

    turnover = store.read("SELECT stock_id, date, turnover FROM prices WHERE date BETWEEN ? AND ?", (start, end))
    turnover = turnover[turnover["stock_id"].isin(set(common))]
    universe = monthly_universe(turnover, days, top_n=top_n)
    if always_include:
        universe = {d: ids + [s for s in always_include if s not in ids] for d, ids in universe.items()}

    ids = sorted({s for v in universe.values() for s in v} | {INDEX, BENCHMARK})
    marks = ",".join("?" * len(ids))
    prices = store.read(
        f"SELECT * FROM prices WHERE stock_id IN ({marks}) AND date BETWEEN ? AND ?", (*ids, start, end)
    )
    # 只用回測期間內的公司事件，避免樣本內價格受樣本外事件影響
    actions = store.read(
        f"SELECT * FROM corporate_actions WHERE stock_id IN ({marks}) AND date <= ?", (*ids, end)
    )
    inst = store.read(
        f"SELECT stock_id, date, trust_net FROM institutional WHERE stock_id IN ({marks}) AND date BETWEEN ? AND ?",
        (*ids, start, end),
    )
    names = dict(zip(stocks["stock_id"], stocks["name"]))
    delisted = {s: d for s, d in zip(stocks["stock_id"], stocks["delisted_on"]) if isinstance(d, str) and d <= end}
    return build_panel(prices, actions, inst, days, universe, names, delisted)
