"""docs/SPEC.md 中的規則參數。要改規則，先改 SPEC.md 再改這裡。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class UniverseConfig:
    top_n_by_turnover: int = 200
    turnover_lookback_days: int = 20
    always_include: tuple[str, ...] = ()


@dataclass(frozen=True)
class AccountConfig:
    initial_capital: float = 500_000
    max_positions: int = 5
    risk_per_trade: float = 0.01
    max_position_weight: float = 0.20


@dataclass(frozen=True)
class CostConfig:
    commission_rate: float = 0.001425
    commission_discount: float = 0.6
    min_commission: float = 20
    sell_tax_rate: float = 0.003
    slippage: float = 0.001


@dataclass(frozen=True)
class RiskConfig:
    stop_loss_pct: float = 0.07
    max_holding_days: int = 10
    market_ma_days: int = 60


@dataclass(frozen=True)
class BacktestConfig:
    in_sample_start: str = "2015-01-01"
    in_sample_end: str = "2021-12-31"
    out_of_sample_start: str = "2022-01-01"
    benchmark: str = "0050"


@dataclass(frozen=True)
class Config:
    universe: UniverseConfig = UniverseConfig()
    account: AccountConfig = AccountConfig()
    cost: CostConfig = CostConfig()
    risk: RiskConfig = RiskConfig()
    backtest: BacktestConfig = BacktestConfig()
