"""單一 ETF 的模擬：正二波段（策略 D）與 0050 長期投入（策略 E）。規則見 docs/SPEC.md。

時序與個股引擎相同：收盤後判斷，隔一個交易日開盤成交。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from twswing.backtest.engine import OPEN_POSITION_COLUMNS, TRADE_COLUMNS, BacktestResult, commission
from twswing.config import Config
from twswing.data.adjust import adjust_prices
from twswing.data.store import Store
from twswing.indicators import rsi, sma


@dataclass
class Bars:
    """單一商品的還原日K，index 為交易日。"""

    open: pd.Series
    high: pd.Series
    low: pd.Series
    close: pd.Series
    volume: pd.Series


def bars_from_frames(prices: pd.DataFrame, actions: pd.DataFrame, days: pd.Series) -> Bars:
    """prices 為單一商品的原始日K（資料庫欄位），actions 為其公司事件。指數沒有公司事件，傳空表即可。"""
    adj = adjust_prices(prices, actions) if not actions.empty else prices.assign(
        **{f"adj_{c}": prices[c] for c in ("open", "high", "low", "close")}
    )
    adj = adj.set_index("date").reindex(pd.Index(days))
    return Bars(adj["adj_open"], adj["adj_high"], adj["adj_low"], adj["adj_close"], adj["volume"])


def load_bars(store: Store, stock_id: str, start: str, end: str) -> Bars:
    prices = store.read(
        "SELECT * FROM prices WHERE stock_id = ? AND date BETWEEN ? AND ?", (stock_id, start, end)
    )
    actions = store.read("SELECT * FROM corporate_actions WHERE stock_id = ? AND date <= ?", (stock_id, end))
    return bars_from_frames(prices, actions, store.trading_days(start, end))


def locked(bars: Bars, threshold: float) -> tuple[np.ndarray, np.ndarray]:
    change = bars.close / bars.close.ffill().shift(1) - 1
    one_line = (bars.high == bars.low).to_numpy()
    return one_line & (change >= threshold).to_numpy(), one_line & (change <= -threshold).to_numpy()


@dataclass(frozen=True)
class LeveragedRules:
    mode: str                         # "trend"（D1）、"pullback"（D2）、"trend_pullback"（D3）
    stop_loss: float | None = 0.30    # 平均成本跌幅；None 為不停損
    ma_days: int = 60
    tranches: int = 1
    initial_tranches: int = 1         # D7：第一次進場就買幾份（只用於 trend_pullback）
    exit_buffer: float = 0.0          # D8：收盤跌破「均線 × (1 − 緩衝)」才出場
    exit_confirm: int = 1             # D9：連續幾個交易日收盤在出場線之下才出場
    add_step: float = 0.10
    limit_threshold: float = 0.19     # 00631L 漲跌幅 ±20%
    us_block: float | None = None     # D4：隔夜美股跌幅達此門檻，當天暫停買進
    us_exit: float | None = None      # D5：持有中隔夜美股跌幅達此門檻，當天開盤全部賣出
    fast_ma: int | None = None        # D10：用短均線（而不是收盤價）和 ma_days 日均線比，例如月線 20 × 季線 60


def trend_line(index_close: pd.Series, rules: LeveragedRules) -> pd.Series:
    """和 ma_days 日均線比較的那條線：加權指數收盤價，或 D10 的短均線。"""
    return sma(index_close.to_frame(), rules.fast_ma).iloc[:, 0] if rules.fast_ma else index_close


def entry_units(rules: LeveragedRules, shares: int) -> int:
    """這次買單買幾份：空手時的第一次進場買 initial_tranches 份，加碼一次一份。"""
    return rules.initial_tranches if shares == 0 and rules.mode == "trend_pullback" else 1


def run_leveraged(
    etf: Bars, index_close: pd.Series, rules: LeveragedRules, cfg: Config, start: str, end: str,
    stock_id: str = "00631L", name: str = "元大台灣50正2", strategy: str = "",
    us_overnight: pd.Series | None = None,
) -> BacktestResult:
    """us_overnight：每個台股交易日開盤前的隔夜美股漲跌（twswing.data.us.overnight_return），D4、D5 才需要。"""
    if (rules.us_block is not None or rules.us_exit is not None) and us_overnight is None:
        raise ValueError("美股規則需要 us_overnight")
    cost = cfg.cost
    dates = etf.close.index
    i0, i1 = dates.searchsorted(start), dates.searchsorted(end, side="right") - 1
    O, C = etf.open.to_numpy(), etf.close.to_numpy()
    us = us_overnight.reindex(dates).to_numpy() if us_overnight is not None else np.full(len(dates), np.nan)
    C_last = etf.close.ffill().to_numpy()
    tradable = (etf.volume.to_numpy() > 0) & ~np.isnan(O)
    up_locked, down_locked = locked(etf, rules.limit_threshold)
    idx = index_close.to_frame()
    ma = sma(idx, rules.ma_days).iloc[:, 0]
    line = trend_line(index_close, rules)
    above_ma = (line > ma).to_numpy()
    below_exit = line < ma * (1 - rules.exit_buffer)
    if rules.exit_confirm > 1:
        below_exit = below_exit.astype(float).rolling(rules.exit_confirm).sum() == rules.exit_confirm
    below_ma = below_exit.to_numpy()
    above_ma5 = (index_close > sma(idx, 5).iloc[:, 0]).to_numpy()
    oversold_series = rsi(idx, 2).iloc[:, 0] < 10
    oversold = oversold_series.to_numpy()
    # 新一次超賣：前一天還不是超賣，避免同一次拉回連續幾天重複加碼
    new_oversold = (oversold_series & ~oversold_series.shift(1, fill_value=False)).to_numpy()

    cash = cfg.account.initial_capital
    shares, total_cost, buys, last_buy = 0, 0.0, 0, 0.0
    entry_date, held_days, tranche_value = "", 0, 0.0
    pending_buy, pending_exit = False, ""
    carried, us_events = False, 0  # carried：被美股規則暫停、保留到下一天的買單
    trades, equity_curve, position_counts = [], [], []

    for i in range(i0, i1 + 1):
        date = dates[i]
        # --- 開盤前：隔夜美股（D5 先賣出） ---
        if rules.us_exit is not None and shares and not pending_exit and us[i] <= -rules.us_exit:
            pending_exit, pending_buy, carried = "美股大跌", False, False
            us_events += 1
        # --- 開盤：先賣後買 ---
        if pending_exit and tradable[i] and not down_locked[i]:
            price = O[i] * (1 - cost.slippage)
            proceeds = shares * price
            net = proceeds - commission(proceeds, cfg) - proceeds * cost.sell_tax_rate
            cash += net
            trades.append({
                "strategy": strategy, "stock_id": stock_id, "name": f"{name}（{buys} 份）",
                "entry_date": entry_date, "exit_date": date, "entry_price": total_cost / shares,
                "exit_price": price, "shares": shares, "pnl": net - total_cost,
                "return": net / total_cost - 1, "holding_days": held_days, "exit_reason": pending_exit,
            })
            shares, total_cost, buys, held_days, pending_exit = 0, 0.0, 0, 0, ""
        # D4：隔夜美股大跌時暫停買進，買單保留到下一個交易日；同一張買單只算一次
        blocked = pending_buy and rules.us_block is not None and us[i] <= -rules.us_block
        if blocked:
            us_events += 0 if carried else 1
        elif pending_buy and tradable[i] and not up_locked[i]:
            price = O[i] * (1 + cost.slippage)
            units = entry_units(rules, shares)
            budget = min(tranche_value * units, cash)
            n = math.floor(budget / (price * (1 + cost.commission_rate * cost.commission_discount)))
            if n > 0 and n * price + commission(n * price, cfg) <= cash:
                amount = n * price + commission(n * price, cfg)
                cash -= amount
                if shares == 0:
                    entry_date = date
                shares += n
                total_cost += amount
                buys += units
                last_buy = price
        pending_buy = carried = blocked

        # --- 收盤：評價與訊號 ---
        if shares:
            held_days += 1
        equity = cash + shares * C_last[i]
        if shares and not pending_exit and not np.isnan(C[i]):
            avg_cost = total_cost / shares
            if rules.stop_loss is not None and C[i] <= avg_cost * (1 - rules.stop_loss):
                pending_exit = "停損"
            elif rules.mode in ("trend", "trend_pullback") and below_ma[i]:
                pending_exit = "跌破均線"
            elif rules.mode == "pullback" and above_ma5[i] and C[i] > avg_cost:
                pending_exit = "反彈出場"
            elif rules.mode == "pullback" and buys < rules.tranches and C[i] <= last_buy * (1 - rules.add_step):
                pending_buy = True
            elif rules.mode == "trend_pullback" and buys < rules.tranches and new_oversold[i]:
                pending_buy = True
        elif not shares:
            if rules.mode == "trend" and above_ma[i]:
                tranche_value, pending_buy = equity, True
            elif rules.mode == "trend_pullback" and above_ma[i]:
                tranche_value, pending_buy = equity / rules.tranches, True
            elif rules.mode == "pullback" and above_ma[i] and oversold[i]:
                tranche_value, pending_buy = equity / rules.tranches, True
            else:
                pending_buy = carried = False  # 保留中的買單：空手且進場條件不再成立就取消
        if pending_exit:
            pending_buy = carried = False      # 保留中的加碼單：出現出場訊號就取消

        equity_curve.append(equity)
        position_counts.append(1 if shares else 0)

    index = dates[i0 : i1 + 1]
    open_positions = pd.DataFrame(
        [{
            "stock_id": stock_id, "name": f"{name}（{buys} 份）", "entry_date": entry_date,
            "entry_price": total_cost / shares, "shares": shares, "last_close": C_last[i1],
            "unrealized_return": shares * C_last[i1] / total_cost - 1, "holding_days": held_days,
            "pending_exit": pending_exit,
        }] if shares else [],
        columns=OPEN_POSITION_COLUMNS,
    )
    return BacktestResult(
        equity=pd.Series(equity_curve, index=index, name=strategy),
        trades=pd.DataFrame(trades, columns=TRADE_COLUMNS),
        positions=pd.Series(position_counts, index=index),
        open_positions=open_positions,
        pending={
            "exit": pending_exit,
            "buy_amount": min(tranche_value * entry_units(rules, shares), cash) if pending_buy else 0.0,
            "tranches_held": buys,
            "tranches_max": rules.tranches,
        },
        events={"us": us_events},
    )


@dataclass(frozen=True)
class AccumulationRules:
    mode: str                  # "lump"（E1）、"dca"（E2）、"dip"（E3）
    installments: int = 24
    dip_levels: tuple[tuple[float, float], ...] = ((0.10, 0.5), (0.20, 1.0))  # (跌幅, 動用加碼基金比例)
    rearm_within: float = 0.05
    lookback: int = 245
    limit_threshold: float = 0.095


def run_accumulation(
    etf: Bars, rules: AccumulationRules, cfg: Config, start: str, end: str,
    stock_id: str = "0050", name: str = "元大台灣50", strategy: str = "",
) -> BacktestResult:
    cost = cfg.cost
    dates = etf.close.index
    i0, i1 = dates.searchsorted(start), dates.searchsorted(end, side="right") - 1
    O, C_last = etf.open.to_numpy(), etf.close.ffill().to_numpy()
    tradable = (etf.volume.to_numpy() > 0) & ~np.isnan(O)
    up_locked, _ = locked(etf, rules.limit_threshold)
    drawdown = (etf.close / etf.close.rolling(rules.lookback, min_periods=1).max() - 1).to_numpy()

    total = cfg.account.initial_capital
    installment = total / rules.installments
    window = pd.Series(dates[i0 : i1 + 1])
    schedule_days = set(window.groupby(window.str[:7]).first().iloc[: rules.installments])
    cash, reserve, shares, invested = total, 0.0, 0, 0.0
    armed = [True] * len(rules.dip_levels)
    deploy_fraction = 0.0
    equity_curve, position_counts = [], []
    carry = 0.0  # 因漲停鎖死或不足一股而遞延到下個交易日的金額

    def buy(i: int, amount: float) -> float:
        """買進 amount 元，回傳實際花費。"""
        nonlocal cash, shares, invested
        price = O[i] * (1 + cost.slippage)
        n = math.floor(min(amount, cash) / (price * (1 + cost.commission_rate * cost.commission_discount)))
        if n <= 0:
            return 0.0
        spent = n * price + commission(n * price, cfg)
        if spent > cash:
            return 0.0
        cash -= spent
        shares += n
        invested += spent
        return spent

    for i in range(i0, i1 + 1):
        date = dates[i]
        # --- 開盤：依排程與加碼訊號買進 ---
        want = carry
        if rules.mode == "lump" and i == i0:
            want += total
        elif date in schedule_days:
            if rules.mode == "dca":
                want += installment
            elif rules.mode == "dip":
                want += installment / 2
                reserve += installment / 2
        if deploy_fraction:
            dip_amount = reserve * deploy_fraction
            reserve -= dip_amount
            want += dip_amount
            deploy_fraction = 0.0
        if want > 0:
            spent = buy(i, want) if tradable[i] and not up_locked[i] else 0.0
            carry = max(0.0, want - spent)

        # --- 收盤：評價與加碼判斷 ---
        equity = cash + shares * C_last[i]
        if rules.mode == "dip" and not np.isnan(drawdown[i]):
            if drawdown[i] > -rules.rearm_within:
                armed = [True] * len(rules.dip_levels)
            for k, (level, fraction) in enumerate(rules.dip_levels):
                if armed[k] and drawdown[i] <= -level:
                    armed[k] = False
                    deploy_fraction = max(deploy_fraction, fraction)
        equity_curve.append(equity)
        position_counts.append(1 if shares else 0)

    index = dates[i0 : i1 + 1]
    open_positions = pd.DataFrame(
        [{
            "stock_id": stock_id, "name": name, "entry_date": index[0], "entry_price": invested / shares,
            "shares": shares, "last_close": C_last[i1], "unrealized_return": shares * C_last[i1] / invested - 1,
            "holding_days": len(index), "pending_exit": f"現金 {cash:,.0f}",
        }] if shares else [],
        columns=OPEN_POSITION_COLUMNS,
    )
    return BacktestResult(
        equity=pd.Series(equity_curve, index=index, name=strategy),
        trades=pd.DataFrame(columns=TRADE_COLUMNS),
        positions=pd.Series(position_counts, index=index),
        open_positions=open_positions,
    )
