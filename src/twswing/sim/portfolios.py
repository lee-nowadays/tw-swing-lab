"""模擬組合（原本 10 組，第三輪移除五種個股型態後剩 5 組），各 50 萬。回測和每天更新的模擬組合都從這裡建。

組合可以有好幾個「袖子」（例如核心加衛星：ETF 七成、個股三成），各自獨立記帳，加總就是組合淨值。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.analysis.etf import EtfRule, EtfStrategy, on_signal, target_assets
from twswing.analysis.panel import Panel
from twswing.analysis.patterns import PATTERNS, UNIVERSE_TOP_N, Features, PatternParams, active_patterns
from twswing.analysis.regime import RegimeParams, combine_with_etf, compute_regime
from twswing.sim.engine import Book, Costs, Engine, Fixes, Order, State, Trade, default_fixes
from twswing.sim.stock_strategy import StockStrategy
from twswing.status import is_removed_pattern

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
    universe_top_n: int = UNIVERSE_TOP_N  # 個股候選只看當天成交值前 N 名（0 = 不限）
    stop_mode: str = "close"  # close：收盤跌破、隔天開盤賣（網站教的做法）；intraday：盤中觸價停損
    rebalance: str = "none"  # none / annual：核心加衛星每年 1 月第一個交易日調回 core_weight
    skip_if_stop_capped: bool = False  # 型態算出的停損比 max_stop 還遠時不買（預設關，回測另外報告）
    meta: dict | None = None
    # 第五輪 N1：引擎修正後重驗判定移除的型態（research/r5_recheck.py 寫入）：{型態: {"reason", "date", ...}}，
    # 讀設定檔時就不讀這些型態，一般回測（包括 --reselect-patterns）也不能選回來
    removed_by_recheck: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path = CONFIG_PATH) -> "StrategyConfig":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        # 第三輪移除的型態：舊設定檔裡就算還有也不讀（每天不算、模擬帳戶不買）；程式留著，重驗用 backtest --recheck
        # 第五輪引擎修正後重驗移除的（removed_by_recheck）也一樣
        gone = dict(d.get("removed_by_recheck") or {})
        out = lambda k: is_removed_pattern(k) or k in gone  # noqa: E731
        return cls(
            regime=RegimeParams(**d["regime"]),
            etf_rule=EtfRule(**d["etf_rule"]),
            patterns={k: PatternParams.from_dict(v) for k, v in d["patterns"].items() if not out(k)},
            kept=[k for k in d["kept"] if not out(k)],
            max_positions=d.get("max_positions", 5),
            core_weight=d.get("core_weight", 0.7),
            stocks_follow_light=d.get("stocks_follow_light", False),
            universe_top_n=d.get("universe_top_n", UNIVERSE_TOP_N),
            stop_mode=d.get("stop_mode", "close"),
            rebalance=d.get("rebalance", "none"),
            skip_if_stop_capped=d.get("skip_if_stop_capped", False),
            meta=d.get("meta"),
            removed_by_recheck=gone,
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
            "universe_top_n": self.universe_top_n,
            "stop_mode": self.stop_mode,
            "rebalance": self.rebalance,
            "skip_if_stop_capped": self.skip_if_stop_capped,
            # 空的時候不寫：設定檔和指紋（模擬帳戶的 config_history）跟以前一字不差
            **({"removed_by_recheck": self.removed_by_recheck} if self.removed_by_recheck else {}),
            "meta": self.meta or {},
        }

    def fingerprint(self) -> str:
        """設定指紋：規則部分（不含 meta 的回測時間）的短 hash，模擬帳戶記下每天用的是哪一版。"""
        d = self.to_dict()
        d.pop("meta", None)
        return hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]

    def save(self, path: str | Path = CONFIG_PATH) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Context:
    """一次算好燈號、ETF 目標、個股指標，給所有組合共用。fixes：第五輪引擎修正的開關。沒給用 engine.DEFAULT_FIXES
    （r5_recheck 判定前 = LEGACY_FIXES）；重驗用 R5_FIXES、模擬帳戶和每天候選用 FORWARD_FIXES，見 sim/engine.py。"""

    def __init__(self, panel: Panel, cfg: StrategyConfig, fixes: Fixes | None = None):
        self.panel = panel
        self.cfg = cfg
        self.fixes = fixes if fixes is not None else default_fixes()
        self.book = Book(panel)
        regime = compute_regime(panel, cfg.regime)
        self.etf_on = on_signal(cfg.etf_rule, panel.market, regime["score"])
        self.regime = combine_with_etf(regime, self.etf_on, cfg.regime, cfg.core_weight, cfg.stocks_follow_light)
        self.etf_targets = target_assets(cfg.etf_rule, panel.market, regime["score"])
        self.has_stocks = len(panel.stocks()) > 0
        self.features = (Features(panel, universe_top_n=cfg.universe_top_n, ma_traded_days=self.fixes.ma_traded_days)
                         if self.has_stocks else None)

    def stock_strategy(self, params: list[PatternParams]) -> StockStrategy:
        return StockStrategy(self.book, self.features, params, self.regime["stock_exposure"], self.cfg.max_positions,
                             skip_capped=self.cfg.skip_if_stop_capped)

    def satellite_params(self) -> list[PatternParams]:
        return [self.cfg.patterns[k] for k in self.cfg.kept if k in self.cfg.patterns]


@dataclass(frozen=True)
class PortfolioDef:
    id: str
    name: str
    description: str
    needs_stocks: bool = False


def pattern_description(name: str, follow_light: bool = False) -> str:
    """單一型態組合的說明。個股看不看大盤燈號照設定檔 stocks_follow_light（預設不看）。"""
    light = "個股照大盤燈號減碼" if follow_light else "個股不看大盤燈號，只照型態自己的條件"
    return f"只做「{name}」型態，最多 5 檔，{light}"


def with_drawdown(description: str, stats: dict | None) -> str:
    """單一型態組合的說明加上「單獨照做最大跌幅約 −xx%」（數字從回測結果的 all.max_drawdown 讀）。"""
    dd = (stats or {}).get("max_drawdown")
    if dd is None or "單獨照做最大跌幅" in description:
        return description
    return f"{description}；單獨照做最大跌幅約 −{abs(dd):.0%}"


def portfolio_defs(follow_light: bool = False) -> list[PortfolioDef]:
    """模擬組合：ETF 換檔規則、核心加衛星、還在算的單一型態（第三輪移除的五種不列）、兩個比較基準。"""
    defs = [
        PortfolioDef("etf", "ETF 換檔規則", "照 ETF 換檔規則在 00631L（兩倍槓桿）和 0050（或現金）之間切換"),
        PortfolioDef("core_satellite", "核心加衛星", "ETF 換檔規則七成、個股三成（只用模擬實驗中的型態）", True),
    ]
    for key in active_patterns():
        name = PATTERNS[key][1]
        defs.append(PortfolioDef(key, name, pattern_description(name, follow_light), True))
    defs += [
        PortfolioDef("hold_0050", "一直拿 0050", "第一天全部買 0050 就一直拿著（比較基準）"),
        PortfolioDef("old_d6", "舊規則：全拿 00631L", "加權站上 40 日線全買 00631L、跌破全賣（舊策略，比較基準）"),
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


def engine_for(ctx: Context, strat, stop_mode: str | None = None, actions: dict | None = None,
               costs: Costs | None = None, odd_fill: str = "open", delist_value: str = "last_close") -> Engine:
    return Engine(ctx.book, strat, costs or Costs(), stop_mode=stop_mode or ctx.cfg.stop_mode, actions=actions,
                  skip_capped=ctx.cfg.skip_if_stop_capped, odd_fill=odd_fill, fixes=ctx.fixes,
                  delist_value=delist_value)


def run_portfolio(pid: str, ctx: Context, states: list[State], start: str | None = None, end: str | None = None,
                  stop_mode: str | None = None, rebalance: str | None = None, stats: dict | None = None,
                  actions: dict | None = None, costs: Costs | None = None, odd_fill: str = "open",
                  delist_value: str = "last_close", engines_out: list | None = None):
    """跑一個組合，回傳 (每日淨值 Series, 成交紀錄)。states 會被更新。

    stop_mode、rebalance 沒給就用 ctx.cfg 的設定。stats 有給的話，會填入沒成交的次數統計。
    actions：每天往前跑時才給（除權息、分割），回測不用，見 Engine。
    costs：沒給用 engine 預設（手續費打 6 折）；法人重驗用不打折、零股另加 0.2% 的。
    odd_fill：成交選項（見 sim/engine.py；預設 "open" 照舊，第五輪重驗的 (B) 用 "after_hours_before_2020"）。
    delist_value："zero" 是下市部位當 0 元的敏感度（只報告）。engines_out 有給的話放進用到的 Engine（診斷用）。
    """
    rebalance = rebalance or ctx.cfg.rebalance
    sl = sleeves(pid, ctx)
    engines = [engine_for(ctx, strat, stop_mode, actions, costs, odd_fill, delist_value) for _, strat in sl]
    if engines_out is not None:
        engines_out += engines
    if rebalance == "annual" and len(sl) > 1:
        curve, trades = _run_rebalanced(engines, [w for w, _ in sl], states, start, end)
    else:
        curves, trades = [], []
        for eng, st in zip(engines, states):
            c, tr = eng.run(st, start, end)
            curves.append(pd.Series(dict(c), dtype=float))
            trades += tr
        if not curves:
            return pd.Series(dtype=float), []
        curve = pd.concat(curves, axis=1).ffill().sum(axis=1)
    if stats is not None:
        for eng in engines:
            for k, v in eng.skipped.items():
                stats[k] = stats.get(k, 0) + v
    return curve, sorted(trades, key=lambda t: (t.date, t.side != "sell"))


REBALANCE_MIN_DRIFT = 0.01  # 偏離目標不到總資產 1% 就不動（省手續費）


def _run_rebalanced(engines: list[Engine], weights: list[float], states: list[State],
                    start: str | None, end: str | None) -> tuple[pd.Series, list[Trade]]:
    """各袖子一起逐日跑；每年第一個交易日開盤（先做完前一天排好的單），把各袖子調回 weights。

    多的那邊：先拿現金，不夠就每個部位按比例賣一部分。少的那邊：收到現金；
    ETF 袖子把錢加碼到手上的 ETF（手上沒有就放現金，等訊號），個股袖子放現金、之後新部位用新的總資產算。
    """
    book = engines[0].book
    dates = book.dates
    lo = 0 if start is None else int(np.searchsorted(dates, start))
    hi = len(dates) if end is None else int(np.searchsorted(dates, end, side="right"))
    last = [st.last_date for st in states if st.last_date is not None]
    if last:
        lo = max(lo, int(np.searchsorted(dates, max(last), side="right")))
    for eng in engines:
        eng.check_catch_up(lo, hi)  # 每天往前跑一次補好幾天、中間有還原進價格的除權息：報錯（要逐日重建）
    curve, trades = [], []
    for i in range(lo, hi):
        started = all(st.last_date is not None for st in states)  # 第一天建倉不算再平衡
        for eng, st in zip(engines, states):
            eng.open_phase(i, st, trades)
        if started and i > 0 and dates[i][:4] != dates[i - 1][:4]:
            _rebalance(i, engines, weights, states, trades)
        total = sum(eng.close_phase(i, st, trades) for eng, st in zip(engines, states))
        curve.append((dates[i], total))
    return pd.Series(dict(curve), dtype=float), trades


def _rebalance(i: int, engines: list[Engine], weights: list[float], states: list[State], trades: list[Trade]) -> None:
    values = [eng.open_value(i, st) for eng, st in zip(engines, states)]
    total = sum(values)
    if total <= 0:
        return
    wsum = sum(weights)
    excess = [v - total * w / wsum for v, w in zip(values, weights)]
    if max(abs(e) for e in excess) < total * REBALANCE_MIN_DRIFT:
        return
    pool = 0.0
    for eng, st, v, e in zip(engines, states, values, excess):
        if e <= 0:
            continue
        need = e - st.cash
        if need > 0:
            invested = v - st.cash
            if invested > 0:
                eng.trim(i, st, need / invested, "年度再平衡", trades)
        give = min(e, st.cash)
        st.cash -= give
        pool += give
    deficits = [max(-e, 0.0) for e in excess]
    dsum = sum(deficits)
    if dsum <= 0:
        return
    for eng, st, d in zip(engines, states, deficits):
        if d <= 0:
            continue
        st.cash += pool * d / dsum
        if isinstance(eng.strategy, EtfStrategy):
            for sid in list(st.positions):
                _buy_more(eng, i, st, sid, trades)


def _buy_more(eng: Engine, i: int, st: State, sid: str, trades: list[Trade]) -> None:
    """用 ETF 袖子的現金在今天開盤加碼手上的 ETF。"""
    saved = st.pending
    st.pending = [Order(sid, "buy", value=None, reason="年度再平衡", add=True)]
    eng._execute_open(i, st, trades)
    st.pending = saved
