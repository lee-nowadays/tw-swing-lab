"""10 組模擬組合，各 50 萬。回測和每天更新的模擬組合都從這裡建。

組合可以有好幾個「袖子」（例如核心加衛星：ETF 七成、個股三成），各自獨立記帳，加總就是組合淨值。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from twswing.analysis.etf import EtfRule, EtfStrategy, on_signal, target_assets
from twswing.analysis.panel import Panel
from twswing.analysis.patterns import PATTERNS, Features, PatternParams
from twswing.analysis.regime import RegimeParams, combine_with_etf, compute_regime
from twswing.sim.engine import Book, Engine, State
from twswing.sim.stock_strategy import StockStrategy

INITIAL_CAPITAL = 500_000
CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "strategy.json"


@dataclass
class StrategyConfig:
    regime: RegimeParams
    etf_rule: EtfRule
    patterns: dict[str, PatternParams]
    kept: list[str]
    max_positions: int = 5
    core_weight: float = 0.7
    stocks_follow_light: bool = False  # 個股買點要不要看大盤燈號（預設不看）
    meta: dict | None = None

    @classmethod
    def load(cls, path: str | Path = CONFIG_PATH) -> "StrategyConfig":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            regime=RegimeParams(**d["regime"]),
            etf_rule=EtfRule(**d["etf_rule"]),
            patterns={k: PatternParams.from_dict(v) for k, v in d["patterns"].items()},
            kept=list(d["kept"]),
            max_positions=d.get("max_positions", 5),
            core_weight=d.get("core_weight", 0.7),
            stocks_follow_light=d.get("stocks_follow_light", False),
            meta=d.get("meta"),
        )

    def to_dict(self) -> dict:
        return {
            "regime": self.regime.to_dict(),
            "etf_rule": self.etf_rule.to_dict(),
            "patterns": {k: v.to_dict() for k, v in self.patterns.items()},
            "kept": self.kept,
            "max_positions": self.max_positions,
            "core_weight": self.core_weight,
            "stocks_follow_light": self.stocks_follow_light,
            "meta": self.meta or {},
        }

    def save(self, path: str | Path = CONFIG_PATH) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Context:
    """一次算好燈號、ETF 目標、個股指標，給所有組合共用。"""

    def __init__(self, panel: Panel, cfg: StrategyConfig):
        self.panel = panel
        self.cfg = cfg
        self.book = Book(panel)
        regime = compute_regime(panel, cfg.regime)
        self.etf_on = on_signal(cfg.etf_rule, panel.market, regime["score"])
        self.regime = combine_with_etf(regime, self.etf_on, cfg.regime, cfg.core_weight, cfg.stocks_follow_light)
        self.etf_targets = target_assets(cfg.etf_rule, panel.market, regime["score"])
        self.has_stocks = len(panel.stocks()) > 0
        self.features = Features(panel) if self.has_stocks else None

    def stock_strategy(self, params: list[PatternParams]) -> StockStrategy:
        return StockStrategy(self.book, self.features, params, self.regime["stock_exposure"], self.cfg.max_positions)

    def satellite_params(self) -> list[PatternParams]:
        return [self.cfg.patterns[k] for k in self.cfg.kept if k in self.cfg.patterns]


@dataclass(frozen=True)
class PortfolioDef:
    id: str
    name: str
    description: str
    needs_stocks: bool = False


def portfolio_defs() -> list[PortfolioDef]:
    defs = [
        PortfolioDef("etf", "ETF 新買點", "照 ETF 新買點在 00631L 和 0050（或現金）之間切換"),
        PortfolioDef("core_satellite", "核心加衛星", "ETF 新買點七成、個股三成（只用留下來的型態）", True),
    ]
    for key, (_, name) in PATTERNS.items():
        defs.append(PortfolioDef(key, name, f"只做「{name}」型態，最多 5 檔，看大盤燈號", True))
    defs += [
        PortfolioDef("hold_0050", "0050 一直抱", "第一天全部買 0050 一直抱（比較基準）"),
        PortfolioDef("old_d6", "舊正二滿倉", "加權站上 40 日線全買 00631L、跌破全賣（舊策略，比較基準）"),
    ]
    return defs


def sleeves(pid: str, ctx: Context) -> list[tuple[float, object]]:
    """回傳 [(資金比例, 策略)]。"""
    if pid == "etf":
        return [(1.0, EtfStrategy(ctx.etf_targets))]
    if pid == "hold_0050":
        return [(1.0, EtfStrategy(pd.Series("0050", index=ctx.panel.dates)))]
    if pid == "old_d6":
        rule = EtfRule("ma", n=40)
        return [(1.0, EtfStrategy(target_assets(rule, ctx.panel.market)))]
    if pid == "core_satellite":
        params = ctx.satellite_params()
        out = [(ctx.cfg.core_weight, EtfStrategy(ctx.etf_targets))]
        if params and ctx.has_stocks:
            out.append((1 - ctx.cfg.core_weight, ctx.stock_strategy(params)))
        else:
            # 沒有留下任何個股型態時，衛星部位放現金
            out.append((1 - ctx.cfg.core_weight, EtfStrategy(pd.Series("", index=ctx.panel.dates))))
        return out
    if pid in PATTERNS:
        if not ctx.has_stocks:
            return []
        return [(1.0, ctx.stock_strategy([ctx.cfg.patterns[pid]]))]
    raise KeyError(pid)


def new_state(pid: str, ctx: Context, capital: float = INITIAL_CAPITAL) -> list[State]:
    return [State(cash=capital * w, equity=capital * w) for w, _ in sleeves(pid, ctx)]


def run_portfolio(pid: str, ctx: Context, states: list[State], start: str | None = None, end: str | None = None):
    """跑一個組合，回傳 (每日淨值 Series, 成交紀錄)。states 會被更新。"""
    curves, trades = [], []
    for (w, strat), st in zip(sleeves(pid, ctx), states):
        curve, tr = Engine(ctx.book, strat).run(st, start, end)
        curves.append(pd.Series(dict(curve), dtype=float))
        trades += tr
    if not curves:
        return pd.Series(dtype=float), []
    total = pd.concat(curves, axis=1).ffill().sum(axis=1)
    return total, sorted(trades, key=lambda t: (t.date, t.side != "sell"))
