"""第六輪前瞻監控：正式帳本 R 的重放包裝（spec-v3 2.1、2.3、6；增補 M1；A-review3 6.2 A、C、D）。

這個檔案在 `r_lock` 裡（R 的 import 閉包），判定程式 forward.py（`judge_lock`）不在。所以：
- 不 import twswing.forward（閉包不能含判定程式）、不 import sqlalchemy、不 import twswing.web.*（閉包不能含網站）。
- 不讀 config/strategy.json：台股設定一律由登記快照直接建（`config_from_snapshot`，M1：不經
  `StrategyConfig.load` 的移除清單濾除；status.py 的移除清單在 T0 的值凍結在快照裡）。
- 不讀資料庫、不連網：資料由呼叫端（1 月的 web/forward_io.py，或測試、登記腳本）用 DataFrame 傳進來，
  每天只看得到「資料到那天為止」（`tw_ctx_for`、`us_data_for` 檢查；超過截止日 → LookAhead）。
- S4（A-codereview2）：呼叫端只給資料（`TwData`），不給回呼。設定由登記快照直建、引擎修正從登記檔讀、
  訊號歷史長度從登記檔 `replay.tw_window_days` 讀，都在這裡決定；每天的 Context 再核一次（不同 → ReplayError）。

台股（breakout、core_satellite、etf、基準 0050）：照 sim.paper.run_account_daily 從 T0 收盤現金一天一天往前跑，
成本 PAPER_COSTS（零股加收）、引擎修正照登記（R5 全開）。
美股（qld_vol、基準 QQQ）：U1 base 成本的部位比例重放（`run_us_replay`）：t 收盤用到 t 為止的 QQQ 算部位比例、
t+1 原始開盤價成交（只在比例改變時調整）、股利照 dividend 欄預扣 30%、空手現金 DTB3×70%（U1 qqq_200 慣例）、
本金 100 萬台幣用 DEXTAUS（≤ T0 最新一筆）換美元並扣帳戶層級換匯。
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from twswing.analysis.etf import EtfRule
from twswing.analysis.panel import build_panel
from twswing.analysis.patterns import PatternParams
from twswing.analysis.regime import RegimeParams
from twswing.sim import paper as sim_paper
from twswing.sim.engine import Fixes, State, Trade
from twswing.sim.portfolios import Context, StrategyConfig

ROOT = Path(__file__).resolve().parents[2]


class ReplayError(RuntimeError):
    """登記檔、快照、資料不合重放的前提：拒絕重放（不是 0，也不是無值）。"""


class LookAhead(ReplayError):
    """餵進截止日之後的資料，或某天的資料超過那天。"""


# ================================================================ 對應表（寫死在 r_lock 裡的程式，不是門檻）

# 實驗 → (模擬帳戶配法, 哪一份)；哪一份是 None＝整個帳戶
TW_EXPERIMENTS: dict[str, tuple[str, str | None]] = {
    "breakout": ("stocks", "stocks"),  # 核心加衛星的「個股」那份
    "core_satellite": ("stocks", None),  # 整個帳戶
    "etf": ("all", None),  # 「全部跟規則」帳戶
}
# 基準 → 配法（同一修正版引擎、含息）
TW_BENCHMARKS: dict[str, str] = {"0050": "hold0050"}
ACCOUNT = "_account"  # 帳本列裡整個帳戶那一列的 sleeve 名稱
SLEEVE_KEYS = {v: k for k, v in sim_paper.SLEEVE_NAMES.items()}  # 成交紀錄上的中文名稱 → 份的代號

# 台股設定快照要有的欄位（StrategyConfig.to_dict 去掉 meta）＋T0 的移除清單
SNAPSHOT_FIELDS = ("regime", "etf_rule", "patterns", "kept", "max_positions", "core_weight", "stocks_follow_light",
                   "universe_top_n", "stop_mode", "rebalance", "skip_if_stop_capped")


# ================================================================ 小工具


def _canon(obj) -> str:
    """和 forward._canon 同一種正規 JSON（測試核對兩邊算出的快照 sha 一樣）。"""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def snapshot_sha(values: Mapping, keys: Sequence[str]) -> str:
    """快照鎖定 keys 的 sha256（＝forward.fingerprint(values, keys)）。缺 key → 拒絕。"""
    missing = [k for k in keys if k not in values]
    if missing:
        raise ReplayError(f"快照缺鎖定 keys：{missing}")
    return hashlib.sha256(_canon({k: values[k] for k in keys}).encode("utf-8")).hexdigest()


def _need(d: Mapping, key: str, what: str):
    if not isinstance(d, Mapping) or key not in d or d[key] is None:
        raise ReplayError(f"登記檔缺 {what}.{key}")
    return d[key]


def _snapshot(reg: Mapping, exp_id: str) -> dict:
    """登記檔 config_snapshot[exp_id]：核對 sha256 後回傳快照值。快照 hash 對不上 → 拒絕（2.3：程式錯）。"""
    snap = _need(_need(reg, "config_snapshot", "reg"), exp_id, "config_snapshot")
    values, keys, want = _need(snap, "values", exp_id), _need(snap, "lock_keys", exp_id), _need(snap, "sha256", exp_id)
    got = snapshot_sha(values, keys)
    if got != want:
        raise ReplayError(f"{exp_id} 設定快照 sha256 不符（登記 {want[:12]}…，算出 {got[:12]}…）")
    return values


# ================================================================ M1：快照直建設定


def snapshot_from_config(cfg: StrategyConfig, removed_patterns: Iterable[str]) -> dict:
    """登記時把 T0 的設定（已經過 StrategyConfig.load 的濾除）和 status.py 移除清單凍結成快照值。"""
    d = cfg.to_dict()
    d.pop("meta", None)
    d.pop("removed_by_recheck", None)  # 濾除結果已經反映在 patterns／kept；清單本身另記
    out = {k: d[k] for k in SNAPSHOT_FIELDS}
    out["removed_patterns_t0"] = sorted(set(removed_patterns) | set(cfg.removed_by_recheck or {}))
    return json.loads(_canon(out))


def config_from_snapshot(values: Mapping) -> StrategyConfig:
    """M1：直接用快照建 StrategyConfig，不經 StrategyConfig.load（不讀 status.py 的 is_removed_pattern、
    不讀 config/strategy.json）。之後 status.py 加減移除清單不改 R。

    快照自己要一致：kept 裡的型態要在 patterns 裡、而且不在 T0 凍結的移除清單裡；不一致 → 拒絕（登記錯）。"""
    missing = [k for k in SNAPSHOT_FIELDS + ("removed_patterns_t0",) if k not in values]
    if missing:
        raise ReplayError(f"設定快照缺欄位：{missing}")
    removed = set(values["removed_patterns_t0"])
    bad = [k for k in values["kept"] if k not in values["patterns"] or k in removed]
    if bad:
        raise ReplayError(f"快照的 kept 不一致（不在 patterns 或 T0 已移除）：{bad}")
    return StrategyConfig(
        regime=RegimeParams(**values["regime"]),
        etf_rule=EtfRule(**values["etf_rule"]),
        patterns={k: PatternParams.from_dict(v) for k, v in values["patterns"].items() if k not in removed},
        kept=list(values["kept"]),
        max_positions=int(values["max_positions"]),
        core_weight=float(values["core_weight"]),
        stocks_follow_light=bool(values["stocks_follow_light"]),
        universe_top_n=int(values["universe_top_n"]),
        stop_mode=str(values["stop_mode"]),
        rebalance=str(values["rebalance"]),
        skip_if_stop_capped=bool(values["skip_if_stop_capped"]),
        meta=None,
        removed_by_recheck={},
    )


# ================================================================ 帳本


@dataclass
class Ledger:
    """一個實驗（或基準）的 R 帳本。rows：每天每份一列（date、sleeve、equity、cash、flow、n_pos）；
    fills：買賣成交；actions：除權息、分割、股利入帳；skipped：沒成交的單（引擎原因碼）。"""

    exp_id: str
    market: str
    currency: str
    rows: list[dict] = field(default_factory=list)
    fills: list[dict] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def sleeves(self) -> list[str]:
        return sorted({r["sleeve"] for r in self.rows})

    def equity(self, sleeve: str | None = None) -> pd.Series:
        """這個實驗的日淨值：只有一份就是那份，好幾份就是整個帳戶那一列。"""
        if sleeve is None:
            names = self.sleeves()
            sleeve = names[0] if len(names) == 1 else ACCOUNT
        rows = [r for r in self.rows if r["sleeve"] == sleeve]
        if not rows:
            raise ReplayError(f"{self.exp_id} 沒有 {sleeve} 的帳本列")
        return pd.Series({r["date"]: float(r["equity"]) for r in rows}, dtype=float).sort_index()

    def flow(self, sleeve: str | None = None) -> pd.Series:
        if sleeve is None:
            names = self.sleeves()
            sleeve = names[0] if len(names) == 1 else ACCOUNT
        return pd.Series({r["date"]: float(r["flow"]) for r in self.rows if r["sleeve"] == sleeve},
                         dtype=float).sort_index()

    def trade_fills(self) -> list[dict]:
        """forward.round_trips 要的格式：{date, sid, side, shares, price, fee}（price 含滑價、fee 含稅）。"""
        return [{k: f[k] for k in ("date", "sid", "side", "shares", "price", "fee")} for f in self.fills]

    def sha_inputs(self) -> tuple[list[dict], list[dict]]:
        """forward.ledger_sha(*ledger.sha_inputs())：帳本列＋（成交、除權息、沒成交的單）。"""
        return [dict(r) for r in self.rows], [dict(x) for x in self.fills + self.actions + self.skipped]


# ================================================================ 台股：每天的 Context


@dataclass(frozen=True, eq=False)
class TwData:
    """S4：台股 R 的資料（只有資料，沒有設定、引擎修正、歷史長度：那些由重放器從登記檔決定）。
    prices：日K長表（stock_id、date、open、high、low、close、volume…）；actions：除權息表；cutoff：資料截止日
    （登記、測試時＝本機資料最後一天；1 月起＝判定當天）。"""

    prices: pd.DataFrame
    actions: pd.DataFrame | None
    cutoff: str
    institutional: pd.DataFrame | None = None
    revenue: pd.DataFrame | None = None
    stocks: pd.DataFrame | None = None


def tw_ctx_for(prices: pd.DataFrame, actions: pd.DataFrame | None, cfg: StrategyConfig, fixes: Fixes,
               window_days: int, cutoff: str, institutional: pd.DataFrame | None = None,
               revenue: pd.DataFrame | None = None, stocks: pd.DataFrame | None = None) -> Callable[[str], Context]:
    """回傳 ctx_for(d)：只用 d 以前 window_days 個日曆天的日K、d 以前的除權息（和網站 daily.load_panel 同一種讀法）建 Context。
    d 晚於 cutoff → LookAhead（登記、測試時 cutoff＝本機資料截止日；1 月起是判定當天）。"""
    px = prices.copy()
    px["stock_id"] = px["stock_id"].astype(str)
    px["date"] = px["date"].astype(str)
    acts = actions.copy() if actions is not None and not actions.empty else None
    if acts is not None:
        acts["stock_id"] = acts["stock_id"].astype(str)
        acts["date"] = acts["date"].astype(str)
    if str(px["date"].max()) > cutoff:
        raise LookAhead(f"台股日K有截止日 {cutoff} 之後的資料（到 {px['date'].max()}），拒收")
    if acts is not None and str(acts["date"].max()) > cutoff:
        raise LookAhead(f"除權息表有截止日 {cutoff} 之後的資料，拒收")

    def upto(df: pd.DataFrame | None, d: str, since: str | None = None) -> pd.DataFrame | None:
        if df is None or df.empty:
            return None
        out = df[df["date"].astype(str) <= d]
        return out if since is None else out[out["date"].astype(str) >= since]

    def ctx_for(d: str) -> Context:
        if d > cutoff:
            raise LookAhead(f"要 {d} 的資料，超過截止日 {cutoff}")
        since = (date.fromisoformat(d) - timedelta(days=window_days)).isoformat()
        p = upto(px, d, since)
        panel = build_panel(p, upto(acts, d), upto(institutional, d, since), upto(revenue, d), stocks)
        return Context(panel, cfg, fixes)
    return ctx_for


def actions_upto(actions: pd.DataFrame | None, start: str, end: str) -> dict:
    """(start, end] 之間的除權息（sim.paper.actions_by_date 格式）。"""
    if actions is None or actions.empty:
        return {}
    a = actions[(actions["date"].astype(str) > start) & (actions["date"].astype(str) <= end)]
    return sim_paper.actions_by_date(a)


# ================================================================ 台股重放


def _tw_check(reg: Mapping, exp_ids: Sequence[str]) -> None:
    """登記的成本要和 r_lock 裡的 PAPER_COSTS 一字不差（run_account 用的是程式裡那一套）。"""
    for exp_id in exp_ids:
        exp = _need(_need(reg, "experiments", "reg"), exp_id, "experiments")
        costs = _need(exp, "costs", exp_id)
        if costs != asdict(sim_paper.PAPER_COSTS):
            raise ReplayError(f"{exp_id} 登記成本和 PAPER_COSTS 不同：{costs} vs {asdict(sim_paper.PAPER_COSTS)}")


def _fixes(reg: Mapping, exp_id: str) -> Fixes:
    exp = _need(_need(reg, "experiments", "reg"), exp_id, "experiments")
    return Fixes(**_need(exp, "engine_fixes", exp_id))


def board_odd(shares: int, price: float, factor: float) -> tuple[int, int]:
    """S3：一筆成交的 (整張部分實際股數, 零股部分實際股數)。引擎一筆 Trade 不拆整張／零股，股數是引擎的股數
    （還原價基準）；實際股數照 Costs.real_odd 的算法（factor＝成交當天實際價 ÷ 還原價）。
    例：00631L 4,800 股 → (4,000, 800)：4,000 股整張進 C4 平均、800 股零股另報（2.4）。"""
    odd, _ = sim_paper.PAPER_COSTS.real_odd(int(shares), float(price), float(factor))
    real = int(shares) if (factor == 1.0 or not factor > 0) else int(round(int(shares) / factor))
    return real - odd, odd


def _trade_rows(trades: Sequence[Trade], prev_day: Mapping[str, str],
                open_px: Callable[[str, str], float],
                factor: Callable[[str, str], float]) -> tuple[list[dict], list[dict]]:
    fills, acts = [], []
    for t in trades:
        sleeve = SLEEVE_KEYS.get(t.sleeve, t.sleeve)
        if t.side in ("buy", "sell"):
            board, odd = board_odd(int(t.shares), float(t.price), factor(t.date, t.sid))
            fills.append({"date": t.date, "fill_date": t.date, "signal_date": prev_day.get(t.date), "sid": t.sid,
                          "side": t.side, "shares": int(t.shares), "board_shares": board, "odd_shares": odd,
                          "price": float(t.price), "sim_price": float(t.price), "data_open": open_px(t.date, t.sid),
                          "fee": float(t.fee), "sleeve": sleeve, "reason": t.reason})
        else:
            acts.append({"date": t.date, "sid": t.sid, "side": t.side, "shares": int(t.shares),
                         "price": float(t.price), "amount": None if t.pnl is None else float(t.pnl),
                         "sleeve": sleeve, "reason": t.reason})
    return fills, acts


def _ctx_ok(ctx: Context, d: str, cfg: StrategyConfig, fixes: Fixes, window_days: int) -> Context:
    """S4：每天的 Context 一定要用重放器決定的設定、引擎修正、歷史長度；不同 → ReplayError。"""
    if ctx.cfg is not cfg and ctx.cfg != cfg:
        raise ReplayError(f"{d} 的 Context 設定不是登記快照建的設定（不收呼叫端換過的設定）")
    if ctx.fixes != fixes:
        raise ReplayError(f"{d} 的 Context 引擎修正 {asdict(ctx.fixes)} 不是登記的 {asdict(fixes)}")
    dates = [str(x) for x in ctx.book.dates]
    since = (date.fromisoformat(d) - timedelta(days=int(window_days))).isoformat()
    if not dates or dates[-1] != d or dates[0] < since:
        raise ReplayError(f"{d} 的 Context 資料範圍 {dates[:1]}～{dates[-1:]} 不是登記的 {window_days} 日曆天")
    return ctx


def _run_plans(plan_ids: Sequence[str], ctx_for: Callable[[str], Context], days: Sequence[str], capital: float,
               actions: Mapping, cfg: StrategyConfig, fixes: Fixes, window_days: int) -> dict[str, dict]:
    """幾個配法一起從 days[0]（T0）收盤現金開始，一天一天跑：每天只建一次「資料到那天為止」的 Context，
    每個配法各叫一次 run_account_daily（等於網站逐日更新）；Context 用完就丟（全市場個股一天一份，留著會吃光記憶體）。
    cfg、fixes、window_days 是重放器自己從登記檔決定的；每天的 Context 都核一次（S4）。
    回傳 {配法: 每天每份的淨值、成交、除權息、沒成交的單}。"""
    checked = lambda x: _ctx_ok(ctx_for(x), x, cfg, fixes, window_days)  # noqa: E731
    ctx0 = checked(days[0])
    plans = sim_paper.plans(cfg.core_weight)
    prev_day = {d: p for p, d in zip(days[:-1], days[1:])}
    run = {}
    for pid in plan_ids:
        plan = plans[pid]
        run[pid] = {"plan": plan, "states": sim_paper.new_states(plan, capital), "names": [k for k, _ in plan.parts],
                    "rows": [], "fills": [], "actions": [], "skipped": []}
    for d in days:
        ctx = ctx0 if d == days[0] else checked(d)
        one = lambda x, _c=ctx, _d=d: _c if x == _d else checked(x)  # noqa: E731

        def open_px(day: str, sid: str, _c=ctx) -> float:
            return float(_c.book.px(_c.book.open, _c.book.index[day], sid))  # 當天的 Book：d 的價格沒被還原過＝原始開盤

        def factor(day: str, sid: str, _c=ctx) -> float:
            return float(_c.book.real_factor(_c.book.index[day], sid))  # 成交當天實際價 ÷ 還原價（S3）
        for pid in plan_ids:
            r = run[pid]
            sk: list[dict] = []
            _, tr = sim_paper.run_account_daily(r["plan"], one, r["states"], [d], start=days[0], actions=actions,
                                                skipped=sk)
            fills, acts = _trade_rows(tr, prev_day, open_px, factor)
            r["fills"] += fills
            r["actions"] += acts
            r["skipped"] += [{"date": x["date"], "sid": str(x.get("stock_id")), "side": "skip", "code": x.get("kind"),
                              "reason": x.get("reason"), "sleeve": SLEEVE_KEYS.get(x.get("sleeve"), x.get("sleeve"))}
                             for x in sk]
            total_eq, total_cash = 0.0, 0.0
            for k, st in zip(r["names"], r["states"]):
                if st.last_date != d:
                    raise ReplayError(f"{pid} {k} 沒跑到 {d}（最後 {st.last_date}）")
                r["rows"].append({"date": d, "sleeve": k, "equity": float(st.equity), "cash": float(st.cash),
                                  "flow": 0.0, "n_pos": len(st.positions)})
                total_eq += float(st.equity)
                total_cash += float(st.cash)
            if len(r["names"]) > 1:
                r["rows"].append({"date": d, "sleeve": ACCOUNT, "equity": total_eq, "cash": total_cash, "flow": 0.0,
                                  "n_pos": sum(len(st.positions) for st in r["states"])})
    return run


def _subset(run: dict, sleeve: str | None) -> dict:
    if sleeve is None:
        return run
    keep = lambda x: x["sleeve"] == sleeve  # noqa: E731
    return {"rows": [r for r in run["rows"] if keep(r)], "fills": [f for f in run["fills"] if keep(f)],
            "actions": [a for a in run["actions"] if keep(a)], "skipped": [s for s in run["skipped"] if keep(s)]}


def tw_window_days(reg: Mapping) -> int:
    """S4：台股訊號的歷史長度（日曆天）從登記檔 replay.tw_window_days 讀，不由呼叫端傳。"""
    w = _need(_need(reg, "replay", "reg"), "tw_window_days", "replay")
    if isinstance(w, bool) or not isinstance(w, int) or w <= 0:
        raise ReplayError(f"replay.tw_window_days 要是正整數：{w!r}")
    return w


TW_CALENDAR_ID = "TAIEX"  # M-k：台股交易日曆＝資料裡 TAIEX 有日K的日子


def tw_calendar(prices: pd.DataFrame) -> list[str]:
    """M-k：資料本身的台股交易日（TAIEX 有日K的日子，排序）。"""
    if prices is None or prices.empty or "stock_id" not in prices:
        return []
    return sorted({str(d) for d in prices.loc[prices["stock_id"].astype(str) == TW_CALENDAR_ID, "date"]})


def tw_replay_days(data: TwData, t0: str, end: str) -> list[str]:
    """M-k：重放要跑的日子＝資料裡 [T0, end] 的 TAIEX 交易日（呼叫端可以直接用這個，不用自己排）。"""
    return [d for d in tw_calendar(data.prices) if t0 <= d <= end]


def check_tw_days_and_history(data: TwData, days: Sequence[str], window_days: int) -> None:
    """M-k：days 要剛好等於資料裡 [T0, days[-1]] 的 TAIEX 交易日（少一天、多一天、排錯都拒絕）；
    日K 要涵蓋 T0−window_days 日曆天：最早一筆 ≤ T0−window_days，或兩者之間只隔週末（容第一個交易日）。"""
    cal = tw_calendar(data.prices)
    if not cal:
        raise ReplayError(f"日K沒有 {TW_CALENDAR_ID}：重放器沒辦法從資料決定交易日曆（M-k）")
    days = [str(d) for d in days]
    if not days:
        raise ReplayError("days 是空的")
    t0, last = days[0], days[-1]
    want = [d for d in cal if t0 <= d <= last]
    if days != want:
        lack = sorted(set(want) - set(days))
        extra = sorted(set(days) - set(want))
        raise ReplayError(f"days 不是資料裡 {t0}～{last} 的交易日（M-k）：少 {lack[:5]}、多 {extra[:5]}"
                          + ("、順序不對" if not lack and not extra else ""))
    since = date.fromisoformat(t0) - timedelta(days=int(window_days))
    first = date.fromisoformat(cal[0])
    if first > since:
        gap = [since + timedelta(days=i) for i in range((first - since).days)]
        if any(x.weekday() < 5 for x in gap):
            raise ReplayError(f"日K歷史不足（M-k）：最早 {cal[0]}，要涵蓋 T0 {t0} 往前 {window_days} 日曆天"
                              f"（{since.isoformat()}）")


def run_tw_replay(reg: Mapping, data: TwData, days: Sequence[str], exp_ids: Sequence[str] = tuple(TW_EXPERIMENTS),
                  benchmarks: Sequence[str] = tuple(TW_BENCHMARKS)) -> dict[str, Ledger]:
    """台股 R：每個實驗用自己的登記快照直建設定（M1），從 T0 收盤現金跑到 days[-1]。
    S4：呼叫端只給資料（TwData）；設定（快照直建）、引擎修正（登記 engine_fixes）、訊號歷史長度（登記
    replay.tw_window_days）、(T0, days[-1]] 的除權息都由這裡決定，每天的 Context 再核一次。給回呼 → ReplayError。
    M-k：days 要等於資料裡 [T0, days[-1]] 的 TAIEX 交易日（`tw_replay_days` 可直接產生），日K 要涵蓋
    T0−tw_window_days（容第一個交易日）；不合 → ReplayError。
    同一份快照、引擎修正、本金的實驗和基準一起逐日跑（每天一個 Context）；共用同一帳戶的實驗（breakout、
    core_satellite）只跑一次。基準用第一個實驗的快照和本金。回傳 {實驗 id: Ledger, "bench:0050": Ledger}。"""
    if not isinstance(data, TwData):
        raise ReplayError("run_tw_replay 只收資料（TwData），不收回呼：設定、引擎修正、歷史長度由重放器從登記檔決定（S4）")
    _tw_check(reg, exp_ids)
    window_days = tw_window_days(reg)
    exps = _need(reg, "experiments", "reg")
    days = [str(d) for d in days]
    check_tw_days_and_history(data, days, window_days)  # M-k：交易日曆、歷史長度由資料本身決定並核
    t0 = days[0]
    groups: dict[tuple, dict] = {}  # (快照 sha, 引擎修正, 本金) → {values, fixes, cap, plans: set}
    wanted: list[tuple[str, tuple, str, str | None]] = []
    for exp_id in exp_ids:
        plan_id, sleeve = TW_EXPERIMENTS[exp_id]
        exp = _need(exps, exp_id, "experiments")
        if _need(exp, "t0", exp_id) != t0:
            raise ReplayError(f"{exp_id} 的 T0 {exp['t0']} 不是重放第一天 {t0}")
        cap = float(_need(exp, "capital_twd", exp_id))
        values, fixes = _snapshot(reg, exp_id), _fixes(reg, exp_id)
        key = (snapshot_sha(values, sorted(values)), _canon(asdict(fixes)), cap)
        groups.setdefault(key, {"values": values, "fixes": fixes, "cap": cap, "plans": []})
        if plan_id not in groups[key]["plans"]:
            groups[key]["plans"].append(plan_id)
        wanted.append((exp_id, key, plan_id, sleeve))
    for b in benchmarks:
        if not wanted:
            raise ReplayError("基準要跟著至少一個實驗跑（用它的快照、本金）")
        key = wanted[0][1]
        if TW_BENCHMARKS[b] not in groups[key]["plans"]:
            groups[key]["plans"].append(TW_BENCHMARKS[b])
    actions = actions_upto(data.actions, days[0], days[-1])
    runs = {}
    for key, g in groups.items():
        cfg = config_from_snapshot(g["values"])
        ctx_for = tw_ctx_for(data.prices, data.actions, cfg, g["fixes"], window_days, data.cutoff,
                             institutional=data.institutional, revenue=data.revenue, stocks=data.stocks)
        runs[key] = _run_plans(g["plans"], ctx_for, days, g["cap"], actions, cfg, g["fixes"], window_days)
    out: dict[str, Ledger] = {}
    for exp_id, key, plan_id, sleeve in wanted:
        part = _subset(runs[key][plan_id], sleeve)
        out[exp_id] = Ledger(exp_id, "tw", "TWD", part["rows"], part["fills"], part["actions"], part["skipped"],
                             {"plan": plan_id, "sleeve": sleeve, "slip_model": sim_paper.PAPER_COSTS.slippage,
                              "capital": groups[key]["cap"], "snapshot_sha256": _snapshot_sha_of(reg, exp_id),
                              "engine_fixes": asdict(groups[key]["fixes"]), "window_days": window_days})
    for b in benchmarks:
        key = wanted[0][1]
        r = runs[key][TW_BENCHMARKS[b]]
        out[f"bench:{b}"] = Ledger(f"bench:{b}", "tw", "TWD", r["rows"], r["fills"], r["actions"], r["skipped"],
                                   {"plan": TW_BENCHMARKS[b], "slip_model": sim_paper.PAPER_COSTS.slippage,
                                    "capital": groups[key]["cap"]})
    return out


def _snapshot_sha_of(reg: Mapping, exp_id: str) -> str:
    return reg["config_snapshot"][exp_id]["sha256"]


# ================================================================ 美股：訊號（和 web/us_daily.py 同一份程式碼）
# web/us_daily.py 在模組層 import sqlalchemy（G4），R 不能 import 它；這兩個函式逐字抄過來，
# 測試用 AST 核對和 us_daily 的一字不差（改了那邊沒改這邊 → 測試失敗）。


def band_trend(p: pd.Series, n: int = 200, band: float = 0.01) -> pd.Series:
    """收盤 > 均線×(1+band) 進場，< 均線×(1−band) 出場，中間維持。均線不足 n 天為 0。"""
    ma = p.rolling(n).mean()
    s = pd.Series(np.nan, index=p.index)
    s[p > ma * (1 + band)] = 1.0
    s[p < ma * (1 - band)] = 0.0
    return s.ffill().fillna(0.0).where(ma.notna(), 0.0)


def vol_target(qqq: pd.Series, lev: int, target: float = 0.30) -> pd.Series:
    """研究裡的對照規則：QQQ 站上 200 日線時，部位 = 目標波動 ÷（槓桿 × QQQ 近 20 日年化波動），四段、跨一格才換。"""
    trend = band_trend(qqq, 200, 0.0)
    vol = qqq.pct_change().rolling(20).std() * np.sqrt(252)
    raw = ((trend * (target / (lev * vol)).clip(upper=1.0)).fillna(0) * 4).round() / 4
    out, cur = [], 0.0
    for x in raw.to_numpy():
        if x == 0 or abs(x - cur) >= 0.25:
            cur = float(x)
        out.append(cur)
    return pd.Series(out, index=qqq.index)


# ================================================================ 美股：成本、資料


@dataclass(frozen=True)
class UsCosts:
    """U1 base：手續費率、最低手續費（美元）、滑價（成交價再乘 1±）、帳戶層級換匯（期初台幣→美元扣一次）、
    股利預扣稅、空手現金拿 DTB3 的幾成。"""

    commission_rate: float
    min_commission: float
    slippage: float
    fx: float
    div_tax: float
    cash_share: float

    def commission(self, value: float) -> float:
        return max(self.min_commission, value * self.commission_rate) if value > 0 else 0.0


_US_COST_KEYS = ("commission_rate", "min_commission_usd", "slippage", "fx", "dividend_withholding",
                 "cash_interest_share")


def _us_costs(c: Mapping, what: str) -> UsCosts:
    return UsCosts(*(float(_need(c, k, what)) for k in _US_COST_KEYS))


def us_costs_from(exp: Mapping) -> UsCosts:
    return _us_costs(_need(exp, "costs", "美股實驗"), "costs")


def us_report_costs(exp: Mapping) -> dict[str, UsCosts]:
    """判斷點（A-codereview2 有條件同意）：E4、site 兩組只報告的成本登記時就寫死在 costs_report_only，
    報告用哪組不是事後選。回傳 {"e4": UsCosts, "site": UsCosts}；缺 → ReplayError。"""
    rep = _need(exp, "costs_report_only", "美股實驗")
    out = {k: _us_costs(_need(rep, k, "costs_report_only"), f"costs_report_only.{k}") for k in ("e4", "site")}
    if set(rep) - {"e4", "site", "note"}:
        raise ReplayError(f"costs_report_only 只准 e4、site：{sorted(rep)}")
    return out


def asof(s: pd.Series, d: str, strict: bool) -> float:
    """s（index 日期字串）在 d 以前（strict：< d；否則 ≤ d）最新的非空值；沒有 → nan。"""
    x = s.dropna()
    if len(x) == 0:
        return float("nan")
    idx = np.asarray([str(i)[:10] for i in x.index])
    x = x[idx < d] if strict else x[idx <= d]
    return float(x.iloc[-1]) if len(x) else float("nan")


def us_frames(us_px: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """us_prices 長表（stock_id、date、open、close、adj_close、dividend；dividend＝除息日每股稅前股利）→ 每檔一張表。"""
    need = ["stock_id", "date", "open", "close", "dividend"]
    miss = [c for c in need if c not in us_px.columns]
    if miss:
        raise ReplayError(f"美股價格表缺欄位 {miss}（股利照 U1 的 dividend 欄，不從 adj_close 推）")
    out = {}
    for t, g in us_px.groupby("stock_id", sort=False):
        g = g.assign(date=g["date"].astype(str)).sort_values("date")
        if g["date"].duplicated().any():
            raise ReplayError(f"{t} 有重複日期")
        out[str(t)] = g.set_index("date")
    return out


def dividend_check(df: pd.DataFrame, tol: float = 0.005) -> list[dict]:
    """只檢查（2.1）：除息日 adj_close／close 比值的跳動和 dividend 欄推出來的比值差 > tol 的日子列出，不改帳。"""
    if "adj_close" not in df.columns:
        return []
    r = (df["adj_close"] / df["close"]).astype(float)
    out = []
    dates = list(df.index)
    for i in range(1, len(dates)):
        dv = float(df["dividend"].iloc[i] or 0.0)
        want = 1.0 - dv / float(df["close"].iloc[i - 1]) if dv > 0 else 1.0
        got = float(r.iloc[i - 1] / r.iloc[i]) if r.iloc[i] > 0 else float("nan")
        # 往前還原：除息日前一天的比值＝除息日比值×(1−股利÷前收)
        if math.isfinite(got) and abs(got - want) > tol:
            out.append({"date": dates[i], "dividend": dv, "implied": got, "expected": want})
    return out


def us_data_for(frames: Mapping[str, pd.DataFrame], cutoff: str) -> Callable[[str], dict[str, pd.DataFrame]]:
    """回傳 data_for(d)：每檔只到 d 的資料。d 晚於 cutoff，或資料本身超過 cutoff → LookAhead。"""
    for t, df in frames.items():
        if len(df) and str(df.index.max()) > cutoff:
            raise LookAhead(f"{t} 有截止日 {cutoff} 之後的資料（到 {df.index.max()}），拒收")

    def data_for(d: str) -> dict[str, pd.DataFrame]:
        if d > cutoff:
            raise LookAhead(f"要 {d} 的美股資料，超過截止日 {cutoff}")
        return {t: df[df.index <= d] for t, df in frames.items()}
    return data_for


# ================================================================ 美股：部位比例重放（核心迴圈）


class RfGap(ReplayError):
    """DTB3 缺值沿用超過登記上限（U1 rf_fallback.max_gap_trading_days），或整條沒有值。"""


def rf_lookup(rf_y: pd.Series | None, cal: Sequence[str], max_gap: int | None) -> Callable[[str], float]:
    """回傳 rate(d)：日期 < d 最新一筆有值的 DTB3（年化 %）。判斷點 3（A-codereview2 有條件同意）：
    沿用的那筆和 d 之間缺幾個交易日（cal 裡的日子；cal 開始前用利率表自己的日子）> max_gap → RfGap；
    整條沒有值 → RfGap（不再靜默不計息）。max_gap＝None 只給和 U1 對照的測試用。"""
    x = rf_y.dropna() if rf_y is not None else pd.Series(dtype=float)
    if len(x) == 0:
        raise RfGap("DTB3 整條沒有值：空手現金沒辦法計息（不靜默當 0）")
    idx = np.asarray([str(i)[:10] for i in x.index])
    order = np.argsort(idx, kind="stable")
    idx, vals = idx[order], x.to_numpy(float)[order]
    first = str(cal[0]) if len(cal) else ""
    raw_days = [str(i)[:10] for i in rf_y.index] if rf_y is not None else []
    known = np.asarray(sorted({str(d) for d in cal} | {d for d in raw_days if d < first}))

    def rate(d: str) -> float:
        pos = int(np.searchsorted(idx, d, side="left")) - 1
        if pos < 0:
            raise RfGap(f"{d} 以前沒有 DTB3")
        obs = idx[pos]
        gap = int(np.searchsorted(known, d, side="left") - np.searchsorted(known, obs, side="right"))
        if max_gap is not None and gap > max_gap:
            raise RfGap(f"{d} 的 DTB3 要沿用 {obs} 的值，中間缺 {gap} 個交易日，超過登記上限 {max_gap}")
        return float(vals[pos])
    return rate


def exposure_replay(cal: Sequence[str], o: np.ndarray, c: np.ndarray, dv: np.ndarray, want: Sequence[float],
                    rf_y: pd.Series, capital: float, costs: UsCosts, units: str, sid: str,
                    sleeve: str, rf_max_gap: int | None = None) -> dict:
    """cal[0]＝T0（收盤現金 capital）；want[i]＝cal[i] 收盤決定的部位比例，cal[i+1] 開盤照做（只在比例改變時調整，
    不追漂移；U1 exposure_sim 同一做法）。

    每天順序：股利（cal[i-1] 收盤有持股才拿，預扣 div_tax）→ 開盤調整 → 現金計息（日期 < cal[i] 最新的 DTB3 年化 %，
    ×cash_share，按日曆天複利；U1 是調整後的現金計息，照抄）→ 收盤估值。
    units＝"whole"：整股（買進從 floor(比例×淨值÷(開盤×(1＋滑價))) 往下減到付得起）；
    units＝"fractional"：可分割單位（U1 exposure_sim 的做法，只拿來和它對照）。
    一筆交易＝部位 0→>0→0；episodes 記每筆的現金流（買進含費用為負、賣出扣費用為正、股利入帳為正）。"""
    if units not in ("whole", "fractional"):
        raise ReplayError(f"units 只能 whole／fractional：{units}")
    n = len(cal)
    rate = rf_lookup(rf_y, cal, rf_max_gap)
    u, cash, level = 0.0, float(capital), 0.0
    rows = [{"date": cal[0], "sleeve": sleeve, "equity": float(capital), "cash": float(capital), "flow": 0.0,
             "n_pos": 0}]
    fills, divs, episodes = [], [], []
    cur: dict | None = None
    for i in range(1, n):
        d = cal[i]
        op, cl, dvi = float(o[i]), float(c[i]), float(dv[i]) if np.isfinite(dv[i]) else 0.0
        if u > 0 and dvi > 0:
            gross = u * dvi
            net = gross * (1 - costs.div_tax)
            cash += net
            cur["flows"] += net
            divs.append({"date": d, "sid": sid, "side": "dividend", "shares": u if units == "fractional" else int(u),
                         "price": dvi, "dividend": gross, "tax": gross - net, "amount": net, "sleeve": sleeve})
        w = float(want[i - 1])
        val = u * op + cash
        if np.isfinite(op) and op > 0 and val > 0 and w != level:
            level = w
            if units == "fractional":
                new_u = w * val / op
                dlt = new_u - u
                side = "buy" if dlt > 0 else "sell"
                px = op * (1 + costs.slippage) if dlt > 0 else op * (1 - costs.slippage)
                fee = costs.commission(abs(dlt) * px)
                k = abs(dlt)
            else:
                target = int(math.floor(w * val / (op * (1 + costs.slippage)))) if w > 0 else 0
                k = abs(target - int(u))
                side = "buy" if target > u else "sell"
                px = op * (1 + costs.slippage) if side == "buy" else op * (1 - costs.slippage)
                fee = costs.commission(k * px)
                if side == "buy":
                    while k > 0 and k * px + costs.commission(k * px) > cash + 1e-9:
                        k -= 1
                    fee = costs.commission(k * px)
                dlt = k if side == "buy" else -k
            if k > 0:
                cf = -(dlt * px) - fee  # 買：−(金額＋費用)；賣：金額−費用
                cash += cf
                if u == 0 and dlt > 0:
                    cur = {"sid": sid, "buy": d, "sell": None, "flows": 0.0}
                    episodes.append(cur)
                cur["flows"] += cf
                u = u + dlt
                if units == "fractional" and w == 0:
                    u = 0.0
                prev = cal[i - 1]
                fills.append({"date": d, "fill_date": d, "signal_date": prev, "sid": sid, "side": side,
                              "shares": k if units == "fractional" else int(k),
                              "board_shares": k if units == "fractional" else int(k), "odd_shares": 0, "price": px,
                              "sim_price": px, "data_open": op, "fee": fee, "sleeve": sleeve,
                              "reason": f"部位比例 {w:.2f}"})
                if u <= 0:
                    u = 0.0
                    cur["sell"] = d
                    cur = None
        y = rate(d)
        days = (date.fromisoformat(d) - date.fromisoformat(cal[i - 1])).days
        cash *= (1 + costs.cash_share * y / 100) ** (days / 365)
        eq = u * cl + cash
        rows.append({"date": d, "sleeve": sleeve, "equity": eq, "cash": cash, "flow": 0.0, "n_pos": int(u > 0)})
    return {"rows": rows, "fills": fills, "divs": divs, "episodes": episodes, "shares": u, "cash": cash}


def episode_pnls(res: Mapping, mark_date: str, mark_close: float) -> list[float]:
    """U1 的 pnls：mark_date（含）以前賣完的筆＋那天收盤還沒賣完的那筆照收盤估值（不扣賣出成本，同 U1）。"""
    out = [e["flows"] for e in res["episodes"] if e["sell"] is not None and e["sell"] <= mark_date]
    if any(e["sell"] is not None and e["sell"] > mark_date for e in res["episodes"]):
        raise ReplayError("只支援在重放最後一天估未平倉")
    return out + ([res["episodes"][-1]["flows"] + res["shares"] * mark_close]
                  if res["episodes"] and res["episodes"][-1]["sell"] is None else [])


def capital_usd(capital_twd: float, fx_twd_per_usd: pd.Series, t0: str, fx_cost: float) -> float:
    """本金台幣 → 美元：DEXTAUS（日期 ≤ T0 最新一筆）換、扣帳戶層級換匯一次（U1 capital_usd 同一做法）。"""
    rate = asof(fx_twd_per_usd, t0, strict=False)
    if not (rate > 0):
        raise ReplayError(f"{t0} 以前沒有 DEXTAUS")
    return capital_twd / rate * (1 - fx_cost)


US_RULES = ("vol_target", "band_trend")


def us_signal(values: Mapping, closes: pd.Series) -> float:
    """快照的規則在 closes 最後一天收盤的部位比例（closes 只到那天）。
    vol_target：QLD 波動度版（us_daily.vol_target，槓桿 leverage、目標 TARGET_VOL、四段）；
    band_trend：QQQ 200 日線（us_daily.band_trend，n、BAND）。"""
    rule = values["rule"]
    if rule == "vol_target":
        return float(vol_target(closes, int(values["leverage"]), float(values["TARGET_VOL"])).iloc[-1])
    if rule == "band_trend":
        return float(band_trend(closes, int(values["n"]), float(values["BAND"])).iloc[-1])
    raise ReplayError(f"不認得的美股規則：{rule}")


def _us_snapshot_ok(values: Mapping) -> None:
    """檔位、BAND、均線天數是 us_daily 寫死的；快照只是記錄，和 r_lock 程式不一樣 → 登記錯。"""
    rule = values.get("rule")
    if rule not in US_RULES:
        raise ReplayError(f"不認得的美股規則：{rule}")
    if float(values["BAND"]) != 0.01:
        raise ReplayError("快照的 BAND 和 r_lock 程式（us_daily）不一樣")
    if rule == "vol_target" and (values.get("steps") != [0.0, 0.25, 0.5, 0.75, 1.0] or int(values["leverage"]) != 2):
        raise ReplayError("快照的檔位／槓桿和 r_lock 程式不一樣")
    if rule == "band_trend" and int(values["n"]) != 200:
        raise ReplayError("快照的均線天數和 r_lock 程式不一樣")


def run_us_replay(reg: Mapping, data_for: Callable[[str], dict[str, pd.DataFrame]], days: Sequence[str],
                  rf_y: pd.Series, fx: pd.Series, exp_ids: Sequence[str] = ("qld_vol",),
                  benchmark: str | None = "QQQ") -> dict[str, Ledger]:
    """美股 R：qld_vol（QLD，us_daily 的 vol_target）、qqq_200ma（QQQ 200 日線，實際下單）和基準 QQQ
    （T0 後第一個開盤全買、一直抱、含息）。days[0]＝T0（美股）；每天 d 收盤只用 data_for(d)（到 d 為止）的
    訊號標的收盤算明天的部位比例。訊號的歷史長度照快照 signal_window_days（日曆天；和網站資料庫留的天數一樣；
    None＝全部）。基準用第一個實驗的成本、本金。"""
    exps = _need(reg, "experiments", "reg")
    out: dict[str, Ledger] = {}
    last = data_for(days[-1])
    first = None
    for exp_id in exp_ids:
        exp = _need(exps, exp_id, "experiments")
        t0 = _need(exp, "t0", exp_id)
        if days[0] != t0:
            raise ReplayError(f"{exp_id} 的 T0 {t0} 不是重放第一天 {days[0]}")
        snap = _snapshot(reg, exp_id)
        _us_snapshot_ok(snap)
        costs = us_costs_from(exp)
        units = _need(exp, "units", exp_id)
        gap = _need(exp, "rf_max_gap_trading_days", exp_id)
        if isinstance(gap, bool) or not isinstance(gap, int) or gap < 0:
            raise ReplayError(f"{exp_id}.rf_max_gap_trading_days 要是非負整數：{gap!r}")
        rp = reg.get("replay") if isinstance(reg, Mapping) else None
        if isinstance(rp, Mapping) and "us_signal_window_days" in rp and \
                rp["us_signal_window_days"] != snap.get("signal_window_days"):
            raise ReplayError(f"{exp_id} 快照的 signal_window_days 和登記 replay.us_signal_window_days 不同")
        cap = capital_usd(float(_need(exp, "capital_twd", exp_id)), fx, t0, costs.fx)
        first = first or (costs, units, cap, gap)
        signal, window = snap["signal_asset"], snap.get("signal_window_days")
        want = []
        for d in days:
            q = data_for(d)[signal]["close"].astype(float)
            if len(q) == 0 or q.index[-1] != d:
                raise ReplayError(f"{d} 沒有 {signal} 收盤（資料要補齊才往前，3.5）")
            if window is not None:
                q = q[q.index >= (date.fromisoformat(d) - timedelta(days=int(window))).isoformat()]
            want.append(us_signal(snap, q))
        out[exp_id] = _us_ledger(exp_id, snap["asset"], want, days, last, rf_y, cap, costs, units, gap)
        out[exp_id].meta["snapshot_sha256"] = _snapshot_sha_of(reg, exp_id)
    if benchmark is not None:
        if first is None:
            raise ReplayError("基準要跟著至少一個實驗跑（用它的成本、本金）")
        costs, units, cap, gap = first
        out[f"bench:{benchmark}"] = _us_ledger(f"bench:{benchmark}", benchmark, [1.0] * len(days), days, last,
                                               rf_y, cap, costs, units, gap)
    return out


def _us_ledger(key: str, tk: str, want: Sequence[float], days: Sequence[str], last: Mapping[str, pd.DataFrame],
               rf_y: pd.Series, cap: float, costs: UsCosts, units: str, rf_max_gap: int) -> Ledger:
    df = last[tk].reindex(list(days))
    if df[["open", "close"]].iloc[1:].isna().any().any():
        miss = list(df.index[df[["open", "close"]].isna().any(axis=1)])
        raise ReplayError(f"{tk} 缺 {miss[:3]} 的開盤或收盤")
    res = exposure_replay(list(days), df["open"].to_numpy(float), df["close"].to_numpy(float),
                          df["dividend"].fillna(0.0).to_numpy(float), want, rf_y, cap, costs, units, tk, key,
                          rf_max_gap=rf_max_gap)
    return Ledger(key, "us", "USD", res["rows"], res["fills"], res["divs"], [],
                  {"capital_usd": cap, "slip_model": costs.slippage, "units": units, "want": list(want),
                   "episodes": res["episodes"], "dividend_check": dividend_check(last[tk])})


# ================================================================ 6 節的 run_replay：台股、美股一起


def run_replay(reg: Mapping, *, tw_data: TwData | None = None, tw_days: Sequence[str] | None = None,
               us_data_for: Callable | None = None,
               us_days: Sequence[str] | None = None, rf_y: pd.Series | None = None, fx: pd.Series | None = None,
               us_exp_ids: Sequence[str] = ("qld_vol",)) -> dict[str, Ledger]:
    """spec 6 節 run_replay：給了台股資料就跑台股三個實驗＋0050 基準，給了美股資料就跑美股實驗＋QQQ 基準；
    回傳 {id: Ledger}（基準的 id 是 "bench:0050"、"bench:QQQ"）。"""
    out: dict[str, Ledger] = {}
    if tw_data is not None:
        out.update(run_tw_replay(reg, tw_data, list(tw_days)))
    if us_data_for is not None:
        out.update(run_us_replay(reg, us_data_for, list(us_days), rf_y, fx, exp_ids=us_exp_ids))
    if not out:
        raise ReplayError("台股、美股資料都沒給")
    return out


# ================================================================ import 閉包（2.3：r_lock 自動收集）


def import_closure(entry: str, root: Path | str = ROOT, args: Sequence[str] = ()) -> list[str]:
    """在乾淨的新 Python 裡跑一次 entry（"套件.模組:函式" 或 "路徑.py:函式"），收 sys.modules 裡 twswing.* 的檔案
    （相對 repo 根目錄、排序）。forward_replay.py 本身（R 包裝）一定在裡面。entry 函式自己要能拿到資料（不帶參數，
    或用 args 傳字串）。子行程裡如果 import 了 sqlalchemy → 報錯（R 不准碰資料庫）。"""
    root = Path(root)
    mod, fn = entry.rsplit(":", 1)
    code = (
        "import json, sys, runpy, importlib\n"
        f"mod, fn, args = {mod!r}, {fn!r}, {list(args)!r}\n"
        "if mod.endswith('.py'):\n"
        "    f = runpy.run_path(mod)[fn]\n"
        "else:\n"
        "    f = getattr(importlib.import_module(mod), fn)\n"
        "f(*args)\n"
        "files = sorted({m.__file__ for k, m in list(sys.modules.items())\n"
        "                if (k == 'twswing' or k.startswith('twswing.')) and getattr(m, '__file__', None)})\n"
        "print(json.dumps({'files': files, 'sqlalchemy': 'sqlalchemy' in sys.modules}))\n"
    )
    env_path = str(root / "src")
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(root), capture_output=True, text=True,
                          env={"PYTHONPATH": env_path, "PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"})
    if proc.returncode != 0:
        raise ReplayError(f"閉包收集失敗：{proc.stderr[-2000:]}")
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    if res["sqlalchemy"]:
        raise ReplayError("R 的閉包 import 了 sqlalchemy")
    out = []
    for f in res["files"]:
        p = Path(f).resolve()
        try:
            out.append(str(p.relative_to(root.resolve())))
        except ValueError as exc:
            raise ReplayError(f"閉包裡有 repo 外的 twswing 檔案：{p}") from exc
    if "src/twswing/forward_replay.py" not in out:
        raise ReplayError("閉包沒有 forward_replay.py：entry 沒有跑 R 包裝")
    return sorted(out)
