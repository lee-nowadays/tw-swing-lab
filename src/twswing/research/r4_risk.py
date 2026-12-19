"""第四輪 R4-H1 真錢帳戶風險體檢：照 config/r4_h1_registration.json（事前登記，已先單獨 commit）跑。

    PYTHONPATH=src python3 -m twswing.research.r4_risk      # 寫 results/r4_risk.json 和 results/r4_risk.json.sha256

規格：對抗式第 1 題 v4。這個模組只「新增」行為，不改 sim/engine.py、sim/portfolios.py：
- R4Engine(Engine)：ETF 也檢查漲跌停（lim 只從陣列讀，不呼叫 limit_pct）、零股用實際股數另算、
  買進股數自己算（往下減股到現金付得起）、被擋單之後的規則（2.1：等賣單、撤單、閒置現金補買）。
- r4_rebalance：同檔軋差（相抵的股數按開盤價直接轉帳，不收費、不算成交）、任一腿被擋整個延後。
- 6.2 對帳一律用原 Engine、原 _run_rebalanced（allocations.plan_curve）。

凍結：results/r4_risk.json、.sha256、第 3 題答案檔任一已存在就拒絕執行（不覆寫）；登記檔 sha256 跟寫死的
REG_SHA256 不一致就不跑；src/、config/ 有未 commit 的修改就不跑，輸出記 git HEAD。主程式跑完寫 r4_risk.json 和它的 sha256 檔，
兩個檔要一起 commit（主結果 commit C1）；之後才問第 3 題，答案另外 commit，research/r4_q3.py 再核對。
這支程式本身不做任何 git 寫入。
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from dataclasses import dataclass, field, replace
from datetime import date as _date
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from twswing.analysis.etf import CORE, LEVERED, EtfRule, EtfStrategy, rule_id, target_assets
from twswing.analysis.panel import MARKET_ID, Panel
from twswing.research import allocations as alloc
from twswing.research.backtest import IS_END, IS_START, MARKET_DIR, OOS_START
from twswing.research.r4_q3 import REG_COMMIT, REG_SHA256
from twswing.sim.engine import LIMIT_MARGIN, Book, Costs, Engine, Order, Position, State, Trade, limit_pct
from twswing.sim.metrics import summarize
from twswing.sim.portfolios import REBALANCE_MIN_DRIFT, _buy_more

ROOT = Path(__file__).resolve().parents[3]
REG_PATH = ROOT / "config" / "r4_h1_registration.json"
RESULT_PATH = ROOT / "results" / "r4_risk.json"
SHA_PATH = ROOT / "results" / "r4_risk.json.sha256"
ANSWER_PATH = ROOT / "config" / "r4_h1_q3_answer.json"

ETFS = (CORE, LEVERED)
ALLOWED_TARGETS = frozenset(ETFS)
RULE_LABEL, CORE_LABEL, SOLO_LABEL = "rule", "0050", "solo"

EVENT_TEXT = {
    "wait_sell": "等賣單",
    "cancel": "撤單",
    "topup": "補買",
    "rebalance_postponed": "再平衡延後",
    "buy_limit": "買單開盤漲停被擋",
    "buy_halt": "買單停牌被擋",
    "sell_limit": "賣單鎖跌停被擋",
    "sell_halt": "賣單停牌被擋",
}
RULE_21_KINDS = ("wait_sell", "cancel", "topup", "rebalance_postponed")
BLOCK_KINDS = ("buy_limit", "buy_halt", "sell_limit", "sell_halt")


class R4Abort(RuntimeError):
    """規格要求「不符就中止」的情況。"""


# ---------------------------------------------------------------- 登記、雜湊

def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_registration(path: str | Path = REG_PATH) -> tuple[dict, str]:
    return json.loads(Path(path).read_text(encoding="utf-8")), file_sha256(path)


def check_registration(reg_sha: str) -> None:
    """登記 freeze.program：登記檔 sha256 跟寫死的 REG_SHA256（8913cf3 那一份）不一致就不跑（程式審查必改 1）。"""
    if reg_sha != REG_SHA256:
        raise R4Abort(f"登記檔 sha256 {reg_sha[:12]}… 跟登記的 {REG_SHA256[:12]}…（{REG_COMMIT[:8]}）不同：不跑")


def program_state(root: Path = ROOT) -> dict:
    """主結果記程式版本（程式審查建議 7）：git rev-parse HEAD；src/、config/ 有未 commit 的修改（含未追蹤檔）就不跑。
    只用唯讀 git 指令。"""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout

    head = git("rev-parse", "HEAD").strip()
    dirty = git("status", "--porcelain", "--untracked-files=all", "--", "src", "config").splitlines()
    if dirty:
        raise R4Abort(f"src/、config/ 有未 commit 的修改，不跑：{dirty[:10]}")
    return {"commit": head, "src_config_clean": True}


def preflight(root: Path = ROOT, result: Path = RESULT_PATH, sha: Path = SHA_PATH, answer: Path = ANSWER_PATH,
              reg_path: Path = REG_PATH) -> tuple[dict, str, dict]:
    """主程式跑之前的全部檢查（不讀市場資料）：主結果、.sha256、第 3 題答案檔任一已存在就拒跑（程式審查必改 2）；
    登記檔 sha256 不符就不跑（必改 1）；src/、config/ 有未 commit 的修改就不跑（建議 7）。"""
    existing = [str(x.relative_to(root)) if x.is_relative_to(root) else str(x) for x in (result, sha, answer)
                if x.exists()]
    if existing:
        raise R4Abort(f"{existing} 已經存在：主結果只能跑一次、答案不能先存在，拒絕執行（不覆寫）")
    reg, reg_sha = load_registration(reg_path)
    check_registration(reg_sha)
    return reg, reg_sha, program_state(root)


def main_costs(reg: dict) -> Costs:
    """主表成本：手續費不打折、最低 20 元、ETF 稅 0.1%、滑價 0.1%；零股加收在 R4Engine 外算，所以這裡 odd_lot_extra=0。"""
    c = reg["costs"]["main"]
    return Costs(commission_rate=c["commission_rate"], commission_discount=c["commission_discount"],
                 min_commission=c["min_commission"], etf_tax=c["etf_tax"], slippage=c["slippage"],
                 odd_lot_extra=0.0, board_lot=c["board_lot"])


# ---------------------------------------------------------------- 漲跌停陣列

@dataclass
class Limits:
    """每天每檔的漲跌幅（天 × 檔）。R4Engine 只從這裡讀。"""
    arr: np.ndarray
    col: dict[str, int]

    def get(self, i: int, sid: str) -> float | None:
        j = self.col.get(sid)
        return None if j is None else float(self.arr[i, j])


def actual_limits(dates) -> Limits:
    """實際路徑：0050＝limit_pct(d)、00631L＝2×limit_pct(d)（2015-06-01 前 7%／14%，之後 10%／20%）。"""
    arr = np.array([[limit_pct(str(d)), 2 * limit_pct(str(d))] for d in dates], dtype=float)
    return Limits(arr, {CORE: 0, LEVERED: 1})


# ---------------------------------------------------------------- 零股成本

class RawOddLot:
    """主表：實際股數＝floor(還原股數×φ_t＋1e-9)，零股金額＝(實際股數 mod 1000)×原始開盤價×(1±滑價)。"""

    def __init__(self, phi: pd.DataFrame, raw_open: pd.DataFrame, rate: float, slippage: float, lot: int = 1000):
        cols = list(phi.columns)
        self.col = {c: j for j, c in enumerate(cols)}
        self.phi = phi.to_numpy(dtype=float)
        self.raw_open = raw_open.reindex(columns=cols).to_numpy(dtype=float)
        self.rate, self.slip, self.lot = rate, slippage, lot

    def actual_shares(self, i: int, sid: str, adj_shares: int) -> int:
        return int(math.floor(adj_shares * self.phi[i, self.col[sid]] + 1e-9))

    def __call__(self, i: int, sid: str, adj_shares: int, value: float, side: str) -> tuple[float, float]:
        actual = self.actual_shares(i, sid, adj_shares)
        px = self.raw_open[i, self.col[sid]] * (1 + self.slip if side == "buy" else 1 - self.slip)
        odd_value = (actual % self.lot) * px
        return odd_value, odd_value * self.rate


class FractionOddLot:
    """拔靴：零股金額＝成交金額×f_w（沒有原始價）。"""

    def __init__(self, f: float, rate: float):
        self.f, self.rate = f, rate

    def __call__(self, i: int, sid: str, adj_shares: int, value: float, side: str) -> tuple[float, float]:
        odd_value = value * self.f
        return odd_value, odd_value * self.rate


def no_odd_lot(i: int, sid: str, adj_shares: int, value: float, side: str) -> tuple[float, float]:
    return 0.0, 0.0


# ---------------------------------------------------------------- R4Engine

class R4Engine(Engine):
    """研究用：ETF 漲跌停、零股實際股數、自己算買進股數、被擋單之後的規則（規格 2.1）。

    原 Engine 不動；這個子類別只在 R4 研究裡用。targets 從 strategy（EtfStrategy）讀，所以撤單用的是
    「該版本自己餵給 EtfStrategy 的 targets」。
    """

    def __init__(self, book: Book, strategy: EtfStrategy, costs: Costs, limits: Limits,
                 odd: Callable = no_odd_lot, odd_rate: float = 0.002, idle_cash: float = 0.01, label: str = "",
                 log: list | None = None):
        super().__init__(book, strategy, costs, stop_mode="intraday", price_limits=True, label=label)
        self.limits = limits
        self.odd = odd
        self.odd_rate = odd_rate
        self.idle_cash = idle_cash
        self.log: list[dict] = log if log is not None else []
        self.trade_value = 0.0  # Σ成交金額（還原價×還原股數，含滑價）
        self.odd_value = 0.0  # Σ零股金額
        self.odd_fee = 0.0  # Σ零股加收
        self.fees = 0.0  # Σ手續費＋稅＋零股加收

    # ---- 紀錄
    def event(self, i: int, kind: str, sid: str, side: str = "", detail: str = "") -> None:
        self.log.append({"i": i, "date": self.book.dates[i], "account": self.label, "stock_id": sid, "side": side,
                         "kind": kind, "reason": EVENT_TEXT.get(kind, kind) + detail})

    # ---- 漲跌停（只讀 lim 陣列）
    def _ohlc_prev(self, i: int, sid: str):
        b = self.book
        return (b.px(b.open, i, sid), b.px(b.high, i, sid), b.px(b.low, i, sid), b.px(b.close, i, sid),
                self._prev_close(i, sid))

    def opens_limit_up(self, i: int, sid: str) -> bool:
        lim = self.limits.get(i, sid)
        if lim is None:
            return False
        op, prev = self.book.px(self.book.open, i, sid), self._prev_close(i, sid)
        if math.isnan(op) or math.isnan(prev) or prev <= 0:
            return False
        return op >= prev * (1 + lim - LIMIT_MARGIN)

    def locked_limit_down(self, i: int, sid: str) -> bool:
        lim = self.limits.get(i, sid)
        if lim is None:
            return False
        _, hi, lo, cl, prev = self._ohlc_prev(i, sid)
        if any(math.isnan(x) for x in (hi, lo, cl, prev)) or prev <= 0:
            return False
        return hi <= lo * (1 + 1e-6) and cl <= prev * (1 - lim + LIMIT_MARGIN)

    def locked_limit_up(self, i: int, sid: str) -> bool:
        """鎖漲停（只供列出）：最高＝最低 且 收盤 ≥ 前收×(1+lim−0.5%)。賣單照常成交。"""
        lim = self.limits.get(i, sid)
        if lim is None:
            return False
        _, hi, lo, cl, prev = self._ohlc_prev(i, sid)
        if any(math.isnan(x) for x in (hi, lo, cl, prev)) or prev <= 0:
            return False
        return hi <= lo * (1 + 1e-6) and cl >= prev * (1 + lim - LIMIT_MARGIN)

    # ---- 成本
    def _odd(self, i: int, sid: str, shares: int, value: float, side: str) -> tuple[float, float]:
        return self.odd(i, sid, shares, value, side)

    def _book_fee(self, value: float, odd_value: float, extra: float, fee: float) -> None:
        self.trade_value += value
        self.odd_value += odd_value
        self.odd_fee += extra
        self.fees += fee

    def _sell(self, i: int, state: State, pos: Position, price: float, reason: str, trades: list[Trade]) -> None:
        value = pos.shares * price
        odd_value, extra = self._odd(i, pos.sid, pos.shares, value, "sell")
        fee = self.costs.commission(value) + self.costs.tax(pos.sid, value) + extra
        self._book_fee(value, odd_value, extra, fee)
        state.cash += value - fee
        trades.append(Trade(self.book.dates[i], pos.sid, "sell", pos.shares, price, reason,
                            value - fee - pos.shares * pos.entry_price, fee, self.label))
        del state.positions[pos.sid]

    def trim(self, i: int, state: State, fraction: float, reason: str, trades: list[Trade]) -> None:
        """同 Engine.trim（停牌、鎖跌停的不賣），只多零股加收。"""
        fraction = min(max(fraction, 0.0), 1.0)
        for pos in list(state.positions.values()):
            op = self.book.px(self.book.open, i, pos.sid)
            if math.isnan(op) or self.locked_limit_down(i, pos.sid):
                continue
            n = min(pos.shares, math.ceil(pos.shares * fraction - 1e-9))
            if n <= 0:
                continue
            if n == pos.shares:
                self._sell(i, state, pos, op * (1 - self.costs.slippage), reason, trades)
                continue
            price = op * (1 - self.costs.slippage)
            value = n * price
            odd_value, extra = self._odd(i, pos.sid, n, value, "sell")
            fee = self.costs.commission(value) + self.costs.tax(pos.sid, value) + extra
            self._book_fee(value, odd_value, extra, fee)
            state.cash += value - fee
            trades.append(Trade(self.book.dates[i], pos.sid, "sell", n, price, reason,
                                value - fee - n * pos.entry_price, fee, self.label))
            pos.shares -= n

    def buy_shares(self, i: int, sid: str, budget: float, price: float) -> int:
        """A1：從 int((現金−20)÷(價×1.001425)) 起一次減一股，直到 成交金額＋手續費＋零股加收 ≤ 現金。"""
        c = self.costs
        n = int((budget - c.min_commission) / (price * (1 + c.commission_rate)))
        while n > 0:
            value = n * price
            _, extra = self._odd(i, sid, n, value, "buy")
            if value + c.commission(value) + extra <= budget:
                return n
            n -= 1
        return 0

    def _execute_open(self, i: int, state: State, trades: list[Trade]) -> None:
        slip = self.costs.slippage
        keep: list[Order] = []
        for o in [o for o in state.pending if o.side == "sell"]:
            pos = state.positions.get(o.sid)
            if pos is None:
                continue
            op = self.book.px(self.book.open, i, o.sid)
            if math.isnan(op):
                keep.append(o)
                self._skip(i, o.sid, "sell_no_open")
                self.event(i, "sell_halt", o.sid, "sell")
                continue
            if self.locked_limit_down(i, o.sid):
                keep.append(o)
                self._skip(i, o.sid, "sell_locked_limit_down")
                self.event(i, "sell_limit", o.sid, "sell")
                continue
            self._sell(i, state, pos, op * (1 - slip), o.reason, trades)
        waiting = bool(keep)  # 2.1(a)：有賣單沒成交，這個帳戶今天不下任何非加碼買單
        for o in [o for o in state.pending if o.side == "buy"]:
            if o.sid in state.positions and not o.add:
                continue
            if waiting and not o.add:
                self.event(i, "wait_sell", o.sid, "buy")
                continue
            op = self.book.px(self.book.open, i, o.sid)
            if math.isnan(op) or op <= 0:
                self._skip(i, o.sid, "buy_no_open")
                self.event(i, "buy_halt", o.sid, "buy")
                continue
            if self.opens_limit_up(i, o.sid):
                self._skip(i, o.sid, "buy_open_limit_up")
                self.event(i, "buy_limit", o.sid, "buy")
                continue
            price = op * (1 + slip)
            budget = state.cash if o.value is None else min(o.value, state.cash)
            shares = self.buy_shares(i, o.sid, budget, price)
            if shares <= 0:
                if not o.add:
                    self._skip(i, o.sid, "buy_no_cash")
                continue
            value = shares * price
            odd_value, extra = self._odd(i, o.sid, shares, value, "buy")
            fee = self.costs.commission(value) + extra
            self._book_fee(value, odd_value, extra, fee)
            state.cash -= value + fee
            old = state.positions.get(o.sid)
            if old is not None:
                total = old.shares + shares
                old.entry_price = (old.shares * old.entry_price + value + fee) / total
                old.shares = total
            else:
                state.positions[o.sid] = Position(o.sid, shares, (value + fee) / shares, self.book.dates[i], None, o.tag)
            trades.append(Trade(self.book.dates[i], o.sid, "buy", shares, price, o.reason, None, fee, self.label))
        state.pending = keep

    def target(self, i: int) -> str:
        t = self.strategy.targets
        return t[i] if i < len(t) else ""

    def close_phase(self, i: int, state: State, trades: list[Trade]) -> float:
        """收盤 → 撤單（b）→ 策略下單 → 檢查閒置現金（c）。留著的賣單同一檔只留一張。"""
        self._check_stops(i, state, trades)
        for pos in state.positions.values():
            pos.days += 1
        state.equity = self.equity(i, state)
        target = self.target(i)
        kept, seen = [], set()
        for o in state.pending:
            if o.side == "sell":
                if o.sid == target:
                    self.event(i, "cancel", o.sid, "sell")
                    continue
                if o.sid in seen:
                    continue
                seen.add(o.sid)
            kept.append(o)
        new = [o for o in self.strategy.decide(i, self.book, state) if not (o.side == "sell" and o.sid in seen)]
        state.pending = kept + new
        if (target and target in state.positions and not any(o.side == "sell" for o in state.pending)
                and state.cash > self.idle_cash * state.equity):
            state.pending.append(Order(target, "buy", value=None, reason="補買", add=True))
            self.event(i, "topup", target, "buy")
        state.last_date = self.book.dates[i]
        return state.equity


# ---------------------------------------------------------------- 再平衡（軋差、被擋整個延後）

def _open_px(eng: Engine, i: int, sid: str) -> float:
    px = eng.book.px(eng.book.open, i, sid)
    return eng._prev_close(i, sid) if math.isnan(px) else px


def r4_rebalance(i: int, engines: list[Engine], weights: list[float], states: list[State], trades: list[Trade],
                 reason: str = "年度再平衡", transfers: list | None = None) -> dict:
    """把各份資金調回 weights。回傳 {"status": done／small／postponed, ...}。

    沒有同檔相抵、沒有被擋的腿時，跟 portfolios._rebalance 逐筆相同（同樣的算式、同樣呼叫 trim、_buy_more）。
    同檔相抵：多的那份要賣、少的那份要加碼的是同一檔 → 相抵的股數 t＝min(持股, floor(min(多出, 不足)÷開盤價))
    直接按開盤價轉帳（不收費、不算成交）；剩下的偏離 < 總資產 1% 就算做完，否則照 _rebalance 的做法處理剩下的。
    任一腿被擋（賣：停牌、鎖跌停；買：停牌、開盤漲停）或任一帳戶有留著的賣單 → 什麼都不動，回傳 postponed。
    """
    values = [eng.open_value(i, st) for eng, st in zip(engines, states)]
    total = sum(values)
    if total <= 0:
        return {"status": "small"}
    wsum = sum(weights)
    excess = [v - total * w / wsum for v, w in zip(values, weights)]
    if max(abs(e) for e in excess) < total * REBALANCE_MIN_DRIFT:
        return {"status": "small"}
    if any(o.side == "sell" for st in states for o in st.pending):
        return {"status": "postponed", "why": "留著的換檔賣單", "legs": []}

    # 同檔相抵：先算，不動帳
    plan = []  # (賣方 k, 買方 m, 檔, 股數, 價)
    res = list(excess)
    vals = list(values)
    for k, (eng_k, st_k) in enumerate(zip(engines, states)):
        if res[k] <= 0:
            continue
        for m, (eng_m, st_m) in enumerate(zip(engines, states)):
            if res[m] >= 0 or not isinstance(eng_m.strategy, EtfStrategy):
                continue
            for sid in sorted(set(st_k.positions) & set(st_m.positions)):
                p = _open_px(eng_k, i, sid)
                if not p > 0:
                    continue
                held = st_k.positions[sid].shares - sum(t[3] for t in plan if t[0] == k and t[2] == sid)
                t = min(held, int(math.floor(min(res[k], -res[m]) / p + 1e-9)))
                if t <= 0:
                    continue
                plan.append((k, m, sid, t, p))
                res[k] -= t * p
                res[m] += t * p
                vals[k] -= t * p
                vals[m] += t * p
    netted_done = bool(plan) and max(abs(e) for e in res) < total * REBALANCE_MIN_DRIFT

    # 要成交的每一腿（照 _rebalance 的做法，用軋差後剩下的偏離）
    legs = []
    if not netted_done:
        for k, (eng, st) in enumerate(zip(engines, states)):
            e = res[k]
            if e > 0:
                need = e - st.cash
                invested = vals[k] - st.cash
                if need > 0 and invested > 0:
                    frac = min(max(need / invested, 0.0), 1.0)
                    for pos in st.positions.values():
                        left = pos.shares - sum(t[3] for t in plan if t[0] == k and t[2] == pos.sid)
                        if min(left, math.ceil(left * frac - 1e-9)) > 0:
                            legs.append((k, pos.sid, "sell"))
            elif e < 0 and isinstance(eng.strategy, EtfStrategy):
                for sid in st.positions:
                    legs.append((k, sid, "buy"))
    blocked = []
    for k, sid, side in legs:
        eng = engines[k]
        op = eng.book.px(eng.book.open, i, sid)
        if math.isnan(op):
            blocked.append({"account": eng.label, "stock_id": sid, "side": side, "why": "停牌"})
        elif side == "sell" and eng.locked_limit_down(i, sid):
            blocked.append({"account": eng.label, "stock_id": sid, "side": side, "why": "鎖跌停"})
        elif side == "buy" and eng.opens_limit_up(i, sid):
            blocked.append({"account": eng.label, "stock_id": sid, "side": side, "why": "開盤漲停"})
    if blocked:
        return {"status": "postponed", "why": "腿被擋", "legs": blocked}

    # 動帳：先轉股
    date = engines[0].book.dates[i]
    for k, m, sid, t, p in plan:
        src, dst = states[k].positions[sid], states[m].positions[sid]
        src.shares -= t
        if src.shares <= 0:
            del states[k].positions[sid]
        dst.entry_price = (dst.shares * dst.entry_price + t * p) / (dst.shares + t)
        dst.shares += t
        if transfers is not None:
            transfers.append({"date": date, "stock_id": sid, "shares": t, "price": p,
                              "from": engines[k].label, "to": engines[m].label, "reason": reason})
    if netted_done:
        return {"status": "done", "netted": len(plan)}

    # 剩下的照 _rebalance（沒有相抵時 res＝excess、vals＝values，跟 _rebalance 一模一樣）
    pool = 0.0
    for eng, st, v, e in zip(engines, states, vals, res):
        if e <= 0:
            continue
        need = e - st.cash
        if need > 0:
            invested = v - st.cash
            if invested > 0:
                eng.trim(i, st, need / invested, reason, trades)
        give = min(e, st.cash)
        st.cash -= give
        pool += give
    deficits = [max(-e, 0.0) for e in res]
    dsum = sum(deficits)
    if dsum <= 0:
        return {"status": "done", "netted": len(plan)}
    for eng, st, d in zip(engines, states, deficits):
        if d <= 0:
            continue
        st.cash += pool * d / dsum
        if isinstance(eng.strategy, EtfStrategy):
            for sid in list(st.positions):
                _buy_more(eng, i, st, sid, trades)
    return {"status": "done", "netted": len(plan)}


# ---------------------------------------------------------------- 帳戶逐日跑

def check_targets(targets, where: str = "") -> None:
    """2.1(b)、U4：targets 只准 0050、00631L；不符就中止並列出。"""
    vals = pd.Series(list(targets))
    bad = sorted(set(vals) - ALLOWED_TARGETS)
    if bad:
        raise R4Abort(f"targets 出現 0050／00631L 以外的值{('（' + where + '）') if where else ''}：{bad}")


@dataclass
class RunResult:
    curve: pd.Series
    trades: list[Trade]
    log: list[dict]
    rebalances: list[dict]
    transfers: list[dict]
    engines: list[R4Engine]
    labels: list[str]
    shares: dict[str, np.ndarray]  # 每天收盤全部帳戶加總持股（還原股數），key＝檔
    cash: np.ndarray  # 每天收盤全部帳戶現金
    sleeve_equity: list[np.ndarray] = field(default_factory=list)
    pending_log: list[list[tuple]] = field(default_factory=list)  # 每天收盤後留著／新下的單（帳戶、檔、買賣、加碼）
    unfinished: dict | None = None  # 最後一天還沒做完的再平衡（觸發日、已延後天數）

    def counts(self) -> dict:
        c = {k: 0 for k in (*RULE_21_KINDS, *BLOCK_KINDS)}
        for e in self.log:
            c[e["kind"]] = c.get(e["kind"], 0) + 1
        c["topup_fills"] = sum(1 for t in self.trades if t.reason == "補買" and t.side == "buy")  # 補買實際成交筆數
        return c


@dataclass
class Setup:
    """一次跑需要的固定東西：Book、lim、成本、零股模型。"""
    book: Book
    limits: Limits
    costs: Costs
    odd: Callable
    odd_rate: float = 0.002
    idle_cash: float = 0.01
    capital: float = 1_000_000
    threshold_pp: float = 0.10


def run_accounts(setup: Setup, targets, w: float, rebalance: str = "annual", targets_name: str = "") -> RunResult:
    """一個占比、一種再平衡方式，逐日跑。rebalance：annual（每年 1 月第一個交易日）、threshold（偏離 10 個百分點）、none。

    每天順序：開盤（各帳戶留著的單、補買）→ 該做的再平衡（被擋整個延後）→ 收盤（撤單、策略下單、閒置現金）。
    """
    if rebalance not in ("annual", "threshold", "none"):
        raise ValueError(rebalance)
    book = setup.book
    n = len(book.dates)
    tg = pd.Series([str(x) for x in list(targets)], index=book.dates)
    if len(tg) != n:
        raise ValueError("targets 長度跟日曆不同")
    check_targets(tg, targets_name)
    core = pd.Series(CORE, index=book.dates)
    if w <= 0:
        sl = [(1.0, core, SOLO_LABEL)]
    elif w >= 1:
        sl = [(1.0, tg, SOLO_LABEL)]
    else:
        sl = [(w, tg, RULE_LABEL), (1 - w, core, CORE_LABEL)]
    log: list[dict] = []
    engines = [R4Engine(book, EtfStrategy(t), setup.costs, setup.limits, setup.odd, setup.odd_rate,
                        setup.idle_cash, label, log) for _, t, label in sl]
    weights = [x for x, _, _ in sl]
    states = [State(cash=setup.capital * x, equity=setup.capital * x) for x in weights]
    dates = book.dates
    trades: list[Trade] = []
    transfers: list[dict] = []
    rebalances: list[dict] = []
    curve = np.empty(n)
    sh = {sid: np.zeros(n) for sid in ETFS}
    cash = np.zeros(n)
    sleeve_eq = [np.zeros(n) for _ in sl]
    pending = None  # 還沒做完的再平衡：{"kind", "start", "trigger"}
    pending_log: list[list[tuple]] = []
    two = len(sl) > 1
    for i in range(n):
        started = all(st.last_date is not None for st in states)
        for eng, st in zip(engines, states):
            eng.open_phase(i, st, trades)
        if two and rebalance != "none":
            if (rebalance == "annual" and pending is None and started and i > 0
                    and dates[i][:4] != dates[i - 1][:4]):
                pending = {"kind": "年度再平衡", "start": i, "trigger": dates[i]}
            if pending is not None:
                r = r4_rebalance(i, engines, weights, states, trades, pending["kind"], transfers)
                if r["status"] == "postponed":
                    legs = r.get("legs") or [{"account": "", "stock_id": "", "side": "", "why": r["why"]}]
                    leg = legs[0]
                    # 一天記一筆延後（帳戶、檔列第一個被擋的腿），legs 另存當天所有被擋的腿
                    log.append({"i": i, "date": dates[i], "account": leg["account"], "stock_id": leg["stock_id"],
                                "side": leg["side"], "kind": "rebalance_postponed",
                                "reason": f"{pending['kind']}延後：{leg['why']}",
                                "cause": r["why"], "trigger": pending["trigger"], "legs": legs})
                else:
                    rebalances.append({"kind": pending["kind"], "trigger": pending["trigger"], "date": dates[i],
                                       "delay_days": i - pending["start"], "status": r["status"],
                                       "netted": r.get("netted", 0)})
                    pending = None
        eqs = [eng.close_phase(i, st, trades) for eng, st in zip(engines, states)]
        curve[i] = sum(eqs)
        for k, (st, e) in enumerate(zip(states, eqs)):
            sleeve_eq[k][i] = e
            cash[i] += st.cash
            for sid, pos in st.positions.items():
                sh[sid][i] += pos.shares
        pending_log.append([(lab, o.sid, o.side, o.add) for (_, _, lab), st in zip(sl, states) for o in st.pending])
        if two and rebalance == "threshold" and pending is None and curve[i] > 0:
            share = eqs[0] / curve[i]
            if abs(share - weights[0]) >= setup.threshold_pp - 1e-9:
                pending = {"kind": "門檻再平衡", "start": i + 1, "trigger": dates[i]}
    trades.sort(key=lambda t: (t.date, t.side != "sell"))
    unfinished = None if pending is None else {"kind": pending["kind"], "trigger": pending["trigger"],
                                               "delay_days_so_far": n - pending["start"]}
    return RunResult(pd.Series(curve, index=pd.Index(dates)), trades, log, rebalances, transfers, engines,
                     [x for _, _, x in sl], sh, cash, sleeve_eq, pending_log, unfinished)


# ---------------------------------------------------------------- 訊號版本

def switch_days(targets) -> list[int]:
    t = list(targets)
    return [i for i in range(1, len(t)) if t[i] != t[i - 1]]


def delayed(targets: pd.Series) -> pd.Series:
    """晚一天：targets.shift(1)，第一天補 0050 → t 日訊號 t+2 開盤成交。"""
    s = targets.shift(1)
    s.iloc[0] = CORE
    return s.astype(str)


def iso_key(d: str) -> tuple[int, int]:
    y, w, _ = _date.fromisoformat(str(d)[:10]).isocalendar()
    return (y, w)


def weekday(d: str) -> int:
    return _date.fromisoformat(str(d)[:10]).weekday()


def weekly_signal_days(dates, phase: int | None = None) -> list[int]:
    """主版本（phase=None）：每個 ISO 週最後一個台股交易日（可能是週六）。
    相位 k（0＝週一…4＝週五）：該週星期一～五中 ≤ k 的最後一個交易日；同週沒有就不看。"""
    weeks: dict[tuple[int, int], list[int]] = {}
    for i, d in enumerate(dates):
        weeks.setdefault(iso_key(d), []).append(i)
    out = []
    for key in sorted(weeks):
        days = weeks[key]
        if phase is None:
            out.append(days[-1])
        else:
            ok = [i for i in days if weekday(dates[i]) <= phase]
            if ok:
                out.append(ok[-1])
    return sorted(out)


def weekly_targets(targets: pd.Series, signal_days: list[int]) -> pd.Series:
    """targets_w[t]＝targets[最近一個 ≤ t 的訊號日]；第一個訊號日前用 targets[0]。"""
    vals = list(targets)
    out, cur, sig = [], vals[0], set(signal_days)
    for i, v in enumerate(vals):
        if i in sig:
            cur = v
        out.append(cur)
    return pd.Series(out, index=targets.index)


# ---------------------------------------------------------------- 指標

def to_yuan(frac: float, capital: float = 1_000_000) -> int:
    """跌幅（負數）→ 每 100 萬少多少元，四捨五入到千元。"""
    return int(round(-frac * capital, -3))


def to_wan(yuan: float) -> float:
    return round(yuan / 10_000, 1)


def _dt(s: pd.Series) -> pd.Series:
    out = s.copy()
    out.index = pd.to_datetime(out.index)
    return out


def drawdown_info(s: pd.Series, data_through: str | None = None) -> dict:
    s = _dt(s)
    dd = s / s.cummax() - 1
    low = dd.idxmin()
    peak = s.loc[:low].idxmax()
    after = s.loc[low:]
    rec = after[after >= s.loc[peak]]
    through = data_through or str(s.index[-1].date())
    return {"max_drawdown": round(float(dd.min()), 4), "yuan": to_yuan(float(dd.min())),
            "wan": to_wan(to_yuan(float(dd.min()))), "peak": str(peak.date()), "trough": str(low.date()),
            "recovered": str(rec.index[0].date()) if len(rec) else f"到 {through} 還沒回到"}


def underwater(s: pd.Series) -> dict:
    s = _dt(s)
    out = {"longest_days": alloc._underwater(s)}
    top = s.cummax()
    if s.iloc[-1] < top.iloc[-1]:
        peak_day = s.loc[s == top.iloc[-1]].index[0]
        out["ongoing_days"] = int((s.index[-1] - peak_day).days)
    return out


def worst_moves(s: pd.Series, k: int) -> dict:
    r = s / s.shift(k) - 1
    d = r.idxmin()
    return {"return": round(float(r.min()), 4), "date": str(d)[:10], "yuan": to_yuan(float(r.min()))}


def event_drops(s: pd.Series, events: list) -> list[dict]:
    s = _dt(s)
    top = s.cummax()
    out = []
    for a, b, note in events:
        win = s.loc[a:b]
        if not len(win):
            continue
        dd = win / top.loc[a:b] - 1
        low = dd.idxmin()
        peak = s.loc[:low].idxmax()
        row = {"window": [a, b], "drop": round(float(dd.min()), 4), "yuan": to_yuan(float(dd.min())),
               "peak": str(peak.date()), "trough": str(low.date()), "note": note}
        if b >= str(s.index[-1].date()) and s.iloc[-1] < top.iloc[-1]:
            row["note"] = (note + "；" if note else "") + "還沒結束，可能更深"
        out.append(row)
    return out


def year_returns(s: pd.Series) -> dict[str, float]:
    """同 allocations.describe 的逐年報酬（第一年從第一天算）。"""
    s = _dt(s)
    ye = s.groupby(s.index.year).last()
    prev = pd.concat([pd.Series([s.iloc[0]], index=[ye.index[0] - 1]), ye]).shift(1).iloc[1:]
    return {str(k): float(v) for k, v in (ye / prev - 1).round(4).items()}


def worst_year(s: pd.Series, data_years: tuple[str, str] | None = None) -> dict:
    """data_years＝整段資料的（第一年, 最後一年）：只有這兩年是不完整年（2015 另加規則暖機）。
    切段（樣本內、樣本外）時傳全期的年份，切段的頭尾年（2021、2022）不會被誤標（程式審查建議 2）。"""
    years = year_returns(s)
    y = min(years, key=lambda k: years[k])
    first, last = data_years or (str(s.index[0])[:4], str(s.index[-1])[:4])
    notes = {first: "不完整年；規則暖機" if first == "2015" else "不完整年", last: "不完整年"}
    return {"year": int(y), "return": years[y], "yuan": to_yuan(years[y]), "note": notes.get(y, ""), "years": years}


def curve_metrics(s: pd.Series, data_through: str | None = None, events: list | None = None,
                  data_years: tuple[str, str] | None = None) -> dict:
    out = {"drawdown": drawdown_info(s, data_through), "underwater": underwater(s),
           "worst_year": worst_year(s, data_years),
           "worst_1d": worst_moves(s, 1), "worst_5d": worst_moves(s, 5)}
    sm = summarize(s)
    out["research_only"] = {"cagr": sm["cagr"], "sharpe": sm.get("sharpe")}
    if events:
        out["events"] = event_drops(s, events)
    return out


def period_metrics(s: pd.Series, events: list) -> dict:
    """全期、樣本內、樣本外。「沒回到高點」寫到該段自己的最後一天（樣本內＝2021 最後一個交易日，程式審查建議 2）。"""
    yrs = (str(s.index[0])[:4], str(s.index[-1])[:4])
    ins, oos = s.loc[IS_START:IS_END], s.loc[OOS_START:]
    return {"all": curve_metrics(s, str(s.index[-1])[:10], events, yrs),
            "in_sample": curve_metrics(ins, str(ins.index[-1])[:10], data_years=yrs),
            "out_of_sample": curve_metrics(oos, str(oos.index[-1])[:10], data_years=yrs)}


def return_over_dd(s: pd.Series) -> float:
    sm = summarize(s)
    dd = abs(sm["max_drawdown"])
    return float("nan") if dd == 0 else sm["cagr"] / dd


def _raw_return_over_dd(s: pd.Series) -> float:
    """不四捨五入的 年化÷|最大跌幅|（判讀①用）。"""
    s = _dt(s.dropna())
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    cagr = (s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1
    dd = abs(float((s / s.cummax() - 1).min()))
    return float("nan") if dd == 0 else float(cagr / dd)


def _raw_sharpe(s: pd.Series) -> float:
    r = s.pct_change().dropna()
    return float(r.mean() / r.std() * np.sqrt(250)) if r.std() > 0 else 0.0


def group_episodes(log: list[dict], kinds) -> list[dict]:
    """把每天一筆的被擋紀錄併成「一段」：同帳戶、同檔、同方向、同種類，連續交易日。"""
    rows = sorted((e for e in log if e["kind"] in kinds),
                  key=lambda e: (e["account"], e["stock_id"], e["side"], e["kind"], e["i"]))
    out: list[dict] = []
    for e in rows:
        last = out[-1] if out else None
        if (last and last["account"] == e["account"] and last["stock_id"] == e["stock_id"]
                and last["side"] == e["side"] and last["kind"] == e["kind"] and last["_i"] + 1 == e["i"]):
            last["days"] += 1
            last["_i"] = e["i"]
            last["last"] = e["date"]
        else:
            out.append({"kind": e["kind"], "text": EVENT_TEXT.get(e["kind"], e["kind"]), "account": e["account"],
                        "stock_id": e["stock_id"], "side": e["side"], "first": e["date"], "last": e["date"],
                        "days": 1, "_i": e["i"], "reason": e["reason"]})
    for x in out:
        x.pop("_i")
    return sorted(out, key=lambda x: x["first"])


def blocked_summary(run: RunResult) -> dict:
    return {"counts": run.counts(), "episodes": group_episodes(run.log, (*RULE_21_KINDS, *BLOCK_KINDS)),
            "rebalances": run.rebalances, "transfers": run.transfers, "unfinished_rebalance": run.unfinished}


LEG_LIMIT_WHY = ("鎖跌停", "開盤漲停")


def rebalance_summary(run: RunResult) -> dict:
    """3.5 的再平衡次數（程式審查必改 4）：
    - done：真的做了（有成交或軋差轉股）；small：觸發了但偏離 < 1%、沒動（另報，不算再平衡）。
    - postponed：被延後的「次數」＝延後 ≥ 1 天的再平衡段數（含最後一天還沒做完的那段），days＝延後總天數；
      分兩種原因：腿被擋（停牌、鎖跌停、開盤漲停）和留著的換檔賣單；一段兩種都碰到就兩邊各算一次。
    - limit_postponed：被漲跌停延後的段數和天數（腿被擋且當天被擋的腿裡有鎖跌停或開盤漲停）。"""
    done = [r for r in run.rebalances if r["status"] == "done"]
    small = [r for r in run.rebalances if r["status"] == "small"]
    ev = [e for e in run.log if e["kind"] == "rebalance_postponed"]
    by_trigger: dict[str, list[dict]] = {}
    for e in ev:
        by_trigger.setdefault(e["trigger"], []).append(e)

    def seg(pred) -> dict:
        hit = {k: [e for e in v if pred(e)] for k, v in by_trigger.items()}
        return {"episodes": sum(1 for v in hit.values() if v), "days": sum(len(v) for v in hit.values())}

    limit_pred = lambda e: (e.get("cause") == "腿被擋"  # noqa: E731
                            and any(x["why"] in LEG_LIMIT_WHY for x in e.get("legs") or []))
    return {"rebalances": len(done), "small": len(small),
            "postponed": {"episodes": len(by_trigger), "days": len(ev),
                          "legs_blocked": seg(lambda e: e.get("cause") == "腿被擋"),
                          "pending_switch_sell": seg(lambda e: e.get("cause") == "留著的換檔賣單")},
            "limit_postponed": seg(limit_pred),
            "unfinished": run.unfinished}


def fed_targets(run: RunResult) -> list[str]:
    """這個帳戶實際餵給 EtfStrategy 的 targets：0<w<1 是「跟規則」那份，w＝0、1 是唯一那份（w＝0 就是常數 0050）。"""
    return run.engines[0].strategy.targets


def trade_stats(run: RunResult, targets=None) -> dict:
    """換檔、成交輪數用「這個帳戶實際餵的 targets」（程式審查必改 3：w＝0 不能報規則的 14／15）。
    給了 targets 就核對它跟實際餵的一樣，不一樣就中止。"""
    fed = fed_targets(run)
    if targets is not None and [str(x) for x in list(targets)] != list(fed):
        raise R4Abort("trade_stats：給的 targets 跟帳戶實際餵給 EtfStrategy 的不同")
    sw = len(switch_days(fed))
    fills = [t for t in run.trades if t.side in ("buy", "sell")]
    return {"switches": sw, "fill_rounds": sw + 1, "trades": len(fills),
            "cost_yuan": round(sum(e.fees for e in run.engines)),
            "odd_lot_cost_yuan": round(sum(e.odd_fee for e in run.engines)),
            "transfers": len(run.transfers)}


def odd_lot_fraction(run: RunResult) -> float:
    tv = sum(e.trade_value for e in run.engines)
    ov = sum(e.odd_value for e in run.engines)
    return 0.0 if tv <= 0 else ov / tv


def leverage_split(panel: Panel) -> list[dict]:
    """每年：路徑效果＝(Π(1+2×r_0050)−1) − 2×R_0050；商品成本＝R_00631L − (Π(1+2×r_0050)−1)。停牌日報酬 0。"""
    c = panel.close[[CORE, LEVERED]].ffill()
    r = (c / c.shift(1) - 1).fillna(0.0)
    r.index = pd.to_datetime(r.index)
    out = []
    for y, g in r.groupby(r.index.year):
        r50 = float((1 + g[CORE]).prod() - 1)
        r2 = float((1 + 2 * g[CORE]).prod() - 1)
        rl = float((1 + g[LEVERED]).prod() - 1)
        out.append({"year": int(y), "r_0050": round(r50, 4), "r_00631L": round(rl, 4), "daily_2x": round(r2, 4),
                    "path_effect": round(r2 - 2 * r50, 4), "product_cost": round(rl - r2, 4)})
    return out


# ---------------------------------------------------------------- 資料

@dataclass
class Data:
    panel: Panel
    raw_open: pd.DataFrame
    raw_close: pd.DataFrame
    phi: pd.DataFrame
    us: pd.DataFrame
    sha: dict


def load_data(reg: dict, market_dir: Path = MARKET_DIR, check_sha: bool = True) -> Data:
    from twswing.analysis.panel import build_panel  # noqa: PLC0415

    files = {"prices": market_dir / "prices.csv", "actions": market_dir / "corporate_actions.csv",
             "us": market_dir / "us_prices.csv"}
    sha = {k: file_sha256(p) for k, p in files.items()}
    if check_sha and sha != reg["data"]["sha256"]:
        raise R4Abort(f"資料 sha256 跟登記不同：{sha}")
    prices = pd.read_csv(files["prices"], dtype={"stock_id": str})
    actions = pd.read_csv(files["actions"], dtype={"stock_id": str})
    panel = build_panel(prices, actions)
    trad = prices[prices["volume"] > 0]
    raw_open = trad.pivot(index="date", columns="stock_id", values="open").reindex(panel.dates)[list(ETFS)]
    raw_close = trad.pivot(index="date", columns="stock_id", values="close").reindex(panel.dates)[list(ETFS)]
    phi = (panel.close[list(ETFS)] / raw_close).ffill()
    us = pd.read_csv(files["us"])
    return Data(panel, raw_open.astype(float), raw_close.astype(float), phi, us, sha)


def load_rule() -> EtfRule:
    return alloc.load_rule()


# ---------------------------------------------------------------- 美股隔夜（只 3.6 用）

def us_overnight(tw_dates, us: pd.DataFrame, sid: str) -> pd.Series:
    """台股第 t 天的隔夜美股＝美國日期 d 滿足 t_prev ≤ d < t 的所有美股交易日報酬連乘（不准 d＝t；沒有就 0）。
    TSM 用 adj_close，指數用 close。第一個台股日沒有 t_prev → NaN。"""
    col = "adj_close" if sid == "TSM" else "close"
    u = us[us["stock_id"] == sid].sort_values("date")
    px = u[col].astype(float).to_numpy()
    ud = u["date"].astype(str).to_numpy()
    ret = np.full(len(px), np.nan)
    ret[1:] = px[1:] / px[:-1] - 1
    tw = [str(d) for d in tw_dates]
    out = [np.nan]
    for k in range(1, len(tw)):
        lo = np.searchsorted(ud, tw[k - 1], side="left")
        hi = np.searchsorted(ud, tw[k], side="left")
        g = ret[lo:hi]
        g = g[~np.isnan(g)]
        out.append(float(np.prod(1 + g) - 1) if len(g) else 0.0)
    return pd.Series(out, index=pd.Index(tw))


# ---------------------------------------------------------------- 拔靴

@dataclass
class Vectors:
    """每個交易日一組（同一天綁在一起）。第 k 組＝實際第 k+1 天（第 0 天當起點價）。"""
    mkt_r: np.ndarray  # (N,)
    po: np.ndarray  # (N, 2) 前收→開
    oh: np.ndarray
    ol: np.ndarray
    oc: np.ndarray
    flag: np.ndarray  # (N, 2) 可成交
    lim: np.ndarray  # (N, 2)
    day0: dict  # 第 0 天的實際值

    @property
    def n(self) -> int:
        return len(self.mkt_r)


def build_vectors(panel: Panel, limits: Limits) -> Vectors:
    m = panel.close[MARKET_ID].to_numpy(dtype=float)
    cols = list(ETFS)
    o = panel.open[cols].to_numpy(dtype=float)
    h = panel.high[cols].to_numpy(dtype=float)
    lo = panel.low[cols].to_numpy(dtype=float)
    c = panel.close[cols].to_numpy(dtype=float)
    cf = panel.close[cols].ffill().to_numpy(dtype=float)
    lim = limits.arr[:, [limits.col[s] for s in cols]]
    with np.errstate(invalid="ignore", divide="ignore"):
        vec = Vectors(mkt_r=m[1:] / m[:-1] - 1, po=o[1:] / cf[:-1], oh=h[1:] / o[1:], ol=lo[1:] / o[1:],
                      oc=c[1:] / o[1:], flag=~np.isnan(o[1:]), lim=lim[1:].copy(),
                      day0={"mkt": m[0], "o": o[0], "h": h[0], "l": lo[0], "c": c[0], "cf": cf[0], "lim": lim[0]})
    return vec


def block_indices(n: int, L: int, rng: np.random.Generator) -> np.ndarray:
    """循環式移動區塊拔靴：起點均勻抽 0…n−1，每塊 L 天，超過尾端接回頭，接到 n 天為止。"""
    nb = -(-n // L)
    starts = rng.integers(0, n, size=nb)
    return ((starts[:, None] + np.arange(L)[None, :]) % n).ravel()[:n]


def bootstrap_paths(n: int, L: int, paths: int, seed_base: int) -> list[np.ndarray]:
    rng = np.random.default_rng(seed_base + L)
    return [block_indices(n, L, rng) for _ in range(paths)]


def zero_drift(vec: Vectors) -> Vectors:
    """S1：加權、0050 每天對數報酬減自己的平均對數日報酬 μ（幾何漲幅剛好 0）；00631L 每天毛報酬乘 e^{−2μ_0050}。
    係數只乘在「前收→開」上（等於同一天開高低收乘同一係數）。停牌日（沒有向量值）不動。"""
    lm = np.log1p(vec.mkt_r)
    mu_m = float(np.mean(lm))
    g50 = vec.po[:, 0] * vec.oc[:, 0]
    ok = vec.flag[:, 0]
    mu_50 = float(np.mean(np.log(g50[ok])))
    po = vec.po.copy()
    po[ok, 0] = po[ok, 0] * math.exp(-mu_50)
    okl = vec.flag[:, 1]
    po[okl, 1] = po[okl, 1] * math.exp(-2 * mu_50)
    return Vectors(np.expm1(lm - mu_m), po, vec.oh, vec.ol, vec.oc, vec.flag, vec.lim, vec.day0)


def rebuild_panel(dates, vec: Vectors, idx: np.ndarray) -> tuple[Panel, Limits]:
    """假 Panel：第 i 天的日期＝實際日曆第 i 天；第 0 天＝實際值；之後照抽到的向量重建。不可成交日 NaN。"""
    n = len(idx) + 1
    d0 = vec.day0
    mkt = np.empty(n)
    mkt[0] = d0["mkt"]
    mkt[1:] = d0["mkt"] * np.cumprod(1 + vec.mkt_r[idx])
    cols = list(ETFS)
    O, H, Lo, C = (np.full((n, 2), np.nan) for _ in range(4))
    O[0], H[0], Lo[0], C[0] = d0["o"], d0["h"], d0["l"], d0["c"]
    for j in range(2):
        flag = vec.flag[idx, j]
        po, oc = vec.po[idx, j], vec.oc[idx, j]
        g = np.where(flag, po * oc, 1.0)
        cf = np.empty(n)
        cf[0] = d0["cf"][j]
        cf[1:] = d0["cf"][j] * np.cumprod(g)
        op = cf[:-1] * po
        O[1:, j] = np.where(flag, op, np.nan)
        H[1:, j] = np.where(flag, op * vec.oh[idx, j], np.nan)
        Lo[1:, j] = np.where(flag, op * vec.ol[idx, j], np.nan)
        C[1:, j] = np.where(flag, op * oc, np.nan)
    di = pd.Index([str(d) for d in dates], name="date")
    allc = [MARKET_ID, *cols]

    def frame(etf: np.ndarray) -> pd.DataFrame:
        return pd.DataFrame(np.column_stack([mkt, etf]), index=di, columns=allc)

    vol = pd.DataFrame(np.column_stack([np.ones(n), (~np.isnan(O)).astype(float)]), index=di, columns=allc)
    panel = Panel(dates=di, open=frame(O), high=frame(H), low=frame(Lo), close=frame(C),
                  raw_close=frame(np.full((n, 2), np.nan)), volume=vol, turnover=vol.copy())
    lim = np.empty((n, 2))
    lim[0] = d0["lim"]
    lim[1:] = vec.lim[idx]
    return panel, Limits(lim, {CORE: 0, LEVERED: 1})


def order_stat(sorted_vals: np.ndarray, q: float) -> float:
    """第 round(n·q) 名（1 起算）。"""
    n = len(sorted_vals)
    r = min(max(int(round(n * q)), 1), n)
    return float(sorted_vals[r - 1])


def ci_ranks(n: int, q: float, z: float = 1.96) -> tuple[int, int]:
    half = z * math.sqrt(n * q * (1 - q))
    return int(round(n * q - half)), int(round(n * q + half))


def dist_report(losses: list[float], quantiles, exceed, z: float = 1.96) -> dict:
    """losses：每條路徑的最大跌幅（正數）。"""
    a = np.sort(np.asarray(losses, dtype=float))
    n = len(a)
    out = {"n": n}
    for q in quantiles:
        v = order_stat(a, q)
        row = {"drop": round(v, 4), "yuan": to_yuan(-v)}
        if q >= 0.95:
            lo, hi = ci_ranks(n, q, z)
            lo, hi = max(lo, 1), min(hi, n)
            row["ci_ranks"] = [lo, hi]
            row["ci"] = [round(float(a[lo - 1]), 4), round(float(a[hi - 1]), 4)]
            row["ci_yuan"] = [to_yuan(-float(a[lo - 1])), to_yuan(-float(a[hi - 1]))]
        out[f"P{int(round(q * 100))}"] = row
    for x in exceed:
        out[f"P_gt_{int(round(x * 100))}"] = round(float(np.mean(a > x)), 4)
    return out


def path_stats(curve: pd.Series) -> dict:
    v = curve.to_numpy(dtype=float)
    dd = v / np.maximum.accumulate(v) - 1
    return {"loss": float(-dd.min()), "underwater": alloc._underwater(_dt(curve))}


def s10_losses(curve: pd.Series, start: int, horizons) -> dict:
    v = curve.to_numpy(dtype=float)
    out = {}
    for h in horizons:
        seg = v[start + 1:start + h + 1]
        out[h] = float(seg.min() / v[start] - 1) if len(seg) else float("nan")
    return out


def s10_start_index(reg: dict) -> int:
    """S10「從第 251 天起」：第 251 天（1 起算）＝索引 250。"""
    return reg["bootstrap"]["S10"]["start_day"] - 1


def s3_ratio(daily_ratio: float, weekly_ratio: float) -> float:
    """S3 的 R＝週版÷每天版（年化÷|最大跌幅|）。每天版 ≤ 0 或 NaN 時比例的正負沒有意義 → NaN，不計入，另報條數
    （程式審查建議 5）。"""
    if daily_ratio is None or math.isnan(daily_ratio) or daily_ratio <= 0:
        return float("nan")
    return weekly_ratio / daily_ratio


def run_bootstrap(reg: dict, data: Data, rule: EtfRule, setup_actual: Setup, f_w: dict[float, float],
                  L: int, vec: Vectors, with_extras: bool = False, paths: int | None = None, log=print) -> dict:
    """一個 L：每條路徑 5 個占比（每年 1 月再平衡、軋差、2.1）、主表成本（零股用各自 f_w）。"""
    b = reg["bootstrap"]
    n_paths = paths or b["paths"]
    idxs = bootstrap_paths(vec.n, L, n_paths, b["seed_base"])
    weights = reg["weights"]
    dates = list(data.panel.dates)
    losses = {w: [] for w in weights}
    uw = {w: [] for w in weights}
    sw = []
    s10 = {w: {h: [] for h in b["S10"]["horizons"]} for w in weights}
    s3 = []
    events = {w: 0 for w in weights}
    rate = reg["costs"]["main"]["odd_lot_extra"]
    for p, idx in enumerate(idxs):
        panel, lim = rebuild_panel(dates, vec, idx)
        book = Book(panel)
        tg = target_assets(rule, panel.market)
        check_targets(tg, f"拔靴 L{L} 第 {p} 條")
        sw.append(len(switch_days(tg)))
        daily50 = None
        for w in weights:
            st = Setup(book, lim, setup_actual.costs, FractionOddLot(f_w[w], rate), rate, setup_actual.idle_cash,
                       setup_actual.capital, setup_actual.threshold_pp)
            run = run_accounts(st, tg, w, "annual", f"拔靴 L{L} 第 {p} 條")
            ps = path_stats(run.curve)
            losses[w].append(ps["loss"])
            uw[w].append(ps["underwater"])
            events[w] += sum(1 for e in run.log if e["kind"] in (*RULE_21_KINDS, *BLOCK_KINDS))
            if with_extras:
                for h, v in s10_losses(run.curve, s10_start_index(reg), b["S10"]["horizons"]).items():
                    s10[w][h].append(v)
                if w == b["S3"]["weight"]:
                    daily50 = run.curve
        if with_extras and daily50 is not None:
            tw = weekly_targets(tg, weekly_signal_days(dates))
            st = Setup(book, lim, setup_actual.costs, FractionOddLot(f_w[b["S3"]["weight"]], rate), rate,
                       setup_actual.idle_cash, setup_actual.capital, setup_actual.threshold_pp)
            wk = run_accounts(st, tw, b["S3"]["weight"], "annual", f"拔靴週版 L{L} 第 {p} 條").curve
            s3.append(s3_ratio(_raw_return_over_dd(daily50), _raw_return_over_dd(wk)))
        if (p + 1) % 100 == 0:
            log(f"  L{L}：{p + 1}/{n_paths}")
    out = {"L": L, "paths": n_paths, "seed": f"default_rng({b['seed_base']} + {L})", "weights": {}}
    for w in weights:
        a = np.sort(np.asarray(uw[w], dtype=float))
        row = {"drawdown": dist_report(losses[w], b["quantiles"], b["exceed"], b["ci_z"]),
               "underwater_days": {"P50": order_stat(a, 0.5), "P95": order_stat(a, 0.95)},
               "rule21_and_blocked_events": events[w]}
        if with_extras:
            row["S10"] = {}
            for h, vals in s10[w].items():
                z = np.sort(-np.asarray(vals, dtype=float))  # 正數＝比本金少
                row["S10"][str(h)] = {"P50_yuan": int(round(order_stat(z, 0.5) * 1e6, -3)),
                                      "P95_yuan": int(round(order_stat(z, 0.95) * 1e6, -3))}
        out["weights"][_wkey(w)] = row
    out["switches_P50"] = order_stat(np.sort(np.asarray(sw, dtype=float)), 0.5)
    if with_extras:
        r = np.sort(np.asarray([x for x in s3 if not math.isnan(x)]))
        out["S3"] = {"weight": b["S3"]["weight"], "n": len(r), "n_excluded_daily_le_0_or_nan": len(s3) - len(r),
                     "R_P10": round(order_stat(r, 0.1), 4) if len(r) else None,
                     "R_P50": round(order_stat(r, 0.5), 4) if len(r) else None}
    return out


def _wkey(w: float) -> str:
    return f"{int(round(w * 100))}"


# ---------------------------------------------------------------- 週版逐筆對照、拿掉最有利一次

def _switch_fills(run: RunResult, targets, label: str = RULE_LABEL) -> list[dict]:
    """每次換檔：訊號日、成交日（新標的買進那天）、買賣價、成交金額（label 那份帳戶）。"""
    t = list(targets)
    dates = run.curve.index
    out = []
    tr = [x for x in run.trades if x.sleeve == label and x.side in ("buy", "sell")]
    for i in switch_days(t):
        old, new = t[i - 1], t[i]
        sd = dates[i]
        buy = next((x for x in tr if x.side == "buy" and x.sid == new and x.date > sd), None)
        sell = next((x for x in tr if x.side == "sell" and x.sid == old and x.date > sd), None)
        out.append({"signal_i": i, "signal_date": sd, "from": old, "to": new,
                    "buy": None if buy is None else {"date": buy.date, "price": buy.price, "value": buy.shares * buy.price},
                    "sell": None if sell is None else {"date": sell.date, "price": sell.price,
                                                       "value": sell.shares * sell.price}})
    return out


def switch_table(daily: RunResult, weekly: RunResult, t_daily, t_weekly, label: str = RULE_LABEL) -> list[dict]:
    """逐筆對照（weekly 可以是任何「晚看到」的版本）。差多少元：成交金額（後者）×(每天版價÷後者價−1)，
    買進照這個號、賣出反號，正＝後者有利。"""
    a, b = _switch_fills(daily, t_daily, label), _switch_fills(weekly, t_weekly, label)
    if len(a) != len(b) or any((x["from"], x["to"]) != (y["from"], y["to"]) for x, y in zip(a, b)):
        raise R4Abort(f"週版和每天版換檔次數或方向不同（{len(a)} vs {len(b)}）")
    idx = {d: i for i, d in enumerate(daily.curve.index)}
    rows = []
    for k, (x, y) in enumerate(zip(a, b)):
        diff = 0.0
        legs = {}
        for side in ("buy", "sell"):
            if x[side] and y[side]:
                pd_, pw = x[side]["price"], y[side]["price"]
                v = y[side]["value"]
                g = v * (pd_ / pw - 1)
                diff += g if side == "buy" else -g
                legs[side] = {"daily_date": x[side]["date"], "weekly_date": y[side]["date"], "daily_price": pd_,
                              "weekly_price": pw, "value": round(v),
                              "trading_days_late": idx[y[side]["date"]] - idx[x[side]["date"]]}
        rows.append({"k": k, "from": x["from"], "to": x["to"], "daily_signal": x["signal_date"],
                     "weekly_signal": y["signal_date"], "daily_signal_i": x["signal_i"],
                     "weekly_signal_i": y["signal_i"], "legs": legs, "yuan_weekly_minus_daily": round(diff)})
    return rows


def drop_best_targets(t_daily: pd.Series, t_weekly: pd.Series, table: list[dict]) -> tuple[pd.Series, dict]:
    """拿掉對週版最有利的一次：週版在「每天版第 k* 次訊號日～週版第 k* 次訊號日前一天」改用每天版 targets。"""
    if len(switch_days(t_daily)) != len(switch_days(t_weekly)):
        raise R4Abort("拿掉最有利一次：兩版換檔次數不同")
    best = max(table, key=lambda r: r["yuan_weekly_minus_daily"])
    a, b = best["daily_signal_i"], best["weekly_signal_i"]
    out = t_weekly.copy()
    if b > a:
        out.iloc[a:b] = t_daily.iloc[a:b].to_numpy()
    sa, sb = switch_days(t_daily), switch_days(out)
    if len(sa) != len(sb) or [t_daily.iloc[i] for i in sa] != [out.iloc[i] for i in sb]:
        raise R4Abort("拿掉最有利一次之後換檔次數或方向跟每天版不同")
    return out, {"k": best["k"], "daily_signal": best["daily_signal"], "weekly_signal": best["weekly_signal"],
                 "yuan": best["yuan_weekly_minus_daily"]}


# ---------------------------------------------------------------- 3.6 隔夜跳空

def gap_series(panel: Panel) -> pd.DataFrame:
    """開/前收 − 1（還原價；前收往前補）。"""
    cols = list(ETFS)
    return panel.open[cols] / panel.close[cols].ffill().shift(1) - 1


def limit_days(panel: Panel, limits: Limits) -> dict:
    """第 2 節定義下：兩檔、兩個方向的鎖住日；開盤就在漲跌停 0.5% 內的日子。"""
    cols = list(ETFS)
    prev = panel.close[cols].ffill().shift(1)
    lim = pd.DataFrame(limits.arr[:, [limits.col[s] for s in cols]], index=panel.close.index, columns=cols)
    hi, lo, cl, op = panel.high[cols], panel.low[cols], panel.close[cols], panel.open[cols]
    flat = hi <= lo * (1 + 1e-6)
    out = {}
    for s in cols:
        down = flat[s] & (cl[s] <= prev[s] * (1 - lim[s] + LIMIT_MARGIN))
        up = flat[s] & (cl[s] >= prev[s] * (1 + lim[s] - LIMIT_MARGIN))
        oup = op[s] >= prev[s] * (1 + lim[s] - LIMIT_MARGIN)
        odown = op[s] <= prev[s] * (1 - lim[s] + LIMIT_MARGIN)
        f = lambda m: [str(d) for d in m[m.fillna(False)].index]  # noqa: E731
        out[s] = {"locked_down": f(down), "locked_up": f(up), "open_near_up": f(oup), "open_near_down": f(odown)}
    return out


def halt_yuan(runs_by_w: dict[float, RunResult], sid: str, first: int, move: float, capital: float = 1_000_000) -> dict:
    """3.6(e) 換成元（程式審查建議 8）：停牌前一天收盤該檔占帳戶淨值的比例 × 停牌前收→復牌開盤漲跌 × 每 100 萬。"""
    out = {}
    for w, r in runs_by_w.items():
        k = first - 1
        book = r.engines[0].book
        px = book.px(book.close_ffill, k, sid)
        frac = r.shares[sid][k] * px / float(r.curve.iloc[k]) if r.curve.iloc[k] > 0 else 0.0
        out[_wkey(w)] = {"holding_fraction": round(frac, 4), "yuan": int(round(frac * move * capital, -3))}
    return out


def account_nights(run: RunResult, panel: Panel, us_ret: dict[str, pd.Series], top: int) -> list[dict]:
    """前一天收盤持股 × 今天開盤價（停牌用前收）＋前一天現金 vs 前一天淨值；最差 top 晚。"""
    cols = list(ETFS)
    op = panel.open[cols].to_numpy(dtype=float)
    pc = panel.close[cols].ffill().to_numpy(dtype=float)
    v = run.curve.to_numpy(dtype=float)
    dates = list(run.curve.index)
    rows = []
    for i in range(1, len(v)):
        val = run.cash[i - 1]
        for j, s in enumerate(cols):
            px = op[i, j] if not math.isnan(op[i, j]) else pc[i - 1, j]
            val += run.shares[s][i - 1] * px
        rows.append((val / v[i - 1] - 1, i))
    rows.sort()
    out = []
    for r, i in rows[:top]:
        out.append({"date": dates[i], "return": round(r, 4), "yuan": to_yuan(r),
                    "us": {k: (None if math.isnan(s.iloc[i]) else round(float(s.iloc[i]), 4)) for k, s in us_ret.items()}})
    return out


def gaps_report(reg: dict, data: Data, limits: Limits, runs_by_w: dict[float, RunResult], t_daily: pd.Series,
                all_runs: dict[str, RunResult], us_ret: dict[str, pd.Series] | None = None) -> dict:
    g = reg["gaps"]
    panel = data.panel
    dates = list(panel.dates)
    gaps = gap_series(panel)
    suspect = reg["data"]["suspect_price"]["date"]
    if us_ret is None:
        us_ret = {s: us_overnight(dates, data.us, s) for s in g["us"]}
    full = runs_by_w[1.0]
    held_lev = pd.Series(full.shares[LEVERED], index=gaps.index).shift(1).fillna(0) > 0
    out: dict = {"distribution": {}}
    for s in ETFS:
        for name, mask in (("all", pd.Series(True, index=gaps.index)), ("rule_holds_00631L", held_lev)):
            x = gaps[s][mask].dropna()
            worst = x.nsmallest(g["top"])
            out["distribution"].setdefault(s, {})[name] = {
                "n": int(len(x)), **{f"P{int(round(q * 100))}": round(float(x.quantile(q)), 4) for q in g["quantiles"]},
                "worst": [{"date": str(d), "gap": round(float(v), 4), "note": "疑似錯價" if str(d) == suspect else ""}
                          for d, v in worst.items()]}
    # (b) 對美股
    corr = {}
    for s in ETFS:
        for u, r in us_ret.items():
            m = pd.concat([gaps[s], r], axis=1).dropna()
            corr[f"{s}~{u}"] = round(float(m.iloc[:, 0].corr(m.iloc[:, 1])), 4) if len(m) > 2 else None
    m = pd.concat([gaps[LEVERED], us_ret["^SOX"]], axis=1).dropna()
    slope = float(np.polyfit(m.iloc[:, 1], m.iloc[:, 0], 1)[0]) if len(m) > 2 else None
    out["us"] = {"corr": corr, "ols_00631L_on_SOX": None if slope is None else round(slope, 4)}
    # (c) 帳戶最壞一晚
    out["account_worst_nights"] = {_wkey(w): account_nights(r, panel, us_ret, g["top"]) for w, r in runs_by_w.items()}
    # (d) 換檔成交差（14 次、w＝50%）
    half = runs_by_w[0.5]
    rows = []
    cl = panel.close[list(ETFS)].ffill()
    for x in _switch_fills(half, t_daily):
        sd = x["signal_date"]
        row = {"signal_date": sd, "from": x["from"], "to": x["to"]}
        yuan = 0.0
        for side in ("buy", "sell"):
            leg = x[side]
            if leg is None:
                continue
            sid = x["to"] if side == "buy" else x["from"]
            o = float(panel.open.loc[leg["date"], sid])
            ref = float(cl.loc[sd, sid])
            gp = o / ref - 1
            yuan += -leg["value"] * gp if side == "buy" else leg["value"] * gp
            row[side] = {"date": leg["date"], "open_vs_signal_close": round(gp, 4)}
        row["yuan_vs_signal_close"] = round(yuan)
        rows.append(row)
    out["switch_fill_gap"] = rows
    # (e) 停牌卡單：停牌期間規則有沒有要換檔；各版本在停牌期間（到復牌第一天）的被擋紀錄；停牌前收→復牌開盤漲跌
    halts = []
    cf = panel.close[list(ETFS)].ffill()
    sw_days = switch_days(t_daily)
    for s in ETFS:
        nan = panel.open[s].isna().to_numpy()
        i = 0
        while i < len(nan):
            if not nan[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(nan) and nan[j + 1]:
                j += 1
            ev = sorted({(name, e["kind"], e["date"]) for name, r in all_runs.items() for e in r.log
                         if e["stock_id"] == s and i <= e["i"] <= j + 1})
            reopen = float(panel.open[s].iloc[j + 1]) if j + 1 < len(nan) else float("nan")
            move = reopen / float(cf[s].iloc[i - 1]) - 1
            halts.append({"stock_id": s, "first": dates[i], "last": dates[j],
                          "rule_switch_in_halt": [dates[k] for k in sw_days if i - 1 <= k <= j - 1],
                          "move_prev_close_to_reopen": round(move, 4),
                          "yuan_by_weight": halt_yuan(runs_by_w, s, i, move),
                          "events": [list(x) for x in ev]})
            i = j + 1
    out["halts"] = halts
    # (f) 漲跌停
    ld = limit_days(panel, limits)
    bad = set()
    for s in ETFS:
        for k in ("locked_down", "locked_up", "open_near_up", "open_near_down"):
            bad |= {(s, d) for d in ld[s][k]}
    hits = {}
    for name, r in all_runs.items():
        hits[name] = sum(1 for t in r.trades if t.side in ("buy", "sell") and (t.sid, t.date) in bad)
    out["limit_days"] = ld
    out["fills_on_limit_days"] = hits
    out["rule21"] = {name: {k: v for k, v in r.counts().items()} for name, r in all_runs.items()}
    # (g) 零股開盤假設：2020-10-26 前零股改用收盤價
    cut = g["odd_lot_intraday_from"]
    odd_rows = {}
    for w, r in runs_by_w.items():
        tot = 0.0
        for t in r.trades:
            if t.side not in ("buy", "sell") or t.date >= cut:
                continue
            i = dates.index(t.date)
            j = list(ETFS).index(t.sid)
            actual = int(math.floor(t.shares * data.phi.iloc[i, j] + 1e-9))
            odd = actual % 1000
            ro, rc = float(data.raw_open.iloc[i, j]), float(data.raw_close.iloc[i, j])
            tot += odd * (rc - ro) * (1 if t.side == "buy" else -1)
        odd_rows[_wkey(w)] = {"yuan_extra_cost_if_close": round(tot)}
    out["odd_lot_close_assumption"] = odd_rows
    return out


# ---------------------------------------------------------------- 6.2 對帳

def _alloc_compare(fresh: dict, saved: dict) -> list[str]:
    bad = []
    for per in ("all", "in_sample", "out_of_sample"):
        for k in ("cagr", "max_drawdown"):
            if round(fresh[per][k], 4) != round(saved[per][k], 4):
                bad.append(f"{per}.{k}")
    if fresh["worst_year"] != saved["worst_year"]:
        bad.append("worst_year")
    for k in ("longest_underwater_days", "recent_drop", "recent_drop_dates"):
        if fresh.get(k) != saved.get(k):
            bad.append(k)
    return bad


def reproduce_allocations(panel: Panel, rule: EtfRule, saved: dict) -> dict[str, list[str]]:
    """原 Engine、原 _run_rebalanced、CAP＝500,000、Costs() 預設（allocations.plan_curve）。回傳每個配法不相等的欄位名。"""
    out = {}
    for pid in ("hold0050", "all", "half", "seventy"):
        p = alloc.PLANS[pid]
        fresh = alloc.describe(alloc.plan_curve(panel, rule, p["parts"], p["rebalance"]))
        out[pid] = _alloc_compare(fresh, saved["plans"][pid])
    return out


def original_plan_curve(panel: Panel, rule: EtfRule, parts, rebalance: bool, capital: float) -> pd.Series:
    """allocations.plan_curve 的本金參數版（原 Engine、原成本），只給本金縮放檢查。"""
    from twswing.sim.portfolios import _run_rebalanced  # noqa: PLC0415

    book = Book(panel)
    tg = target_assets(rule, panel.market)
    strats = {"rule": lambda: EtfStrategy(tg), "0050": lambda: EtfStrategy(pd.Series("0050", index=panel.dates))}
    engs = [Engine(book, strats[k]()) for _, k in parts]
    ws = [w for w, _ in parts]
    states = [State(cash=capital * w, equity=capital * w) for w in ws]
    if rebalance and len(engs) > 1:
        curve, _ = _run_rebalanced(engs, ws, states, IS_START, None)
    else:
        cs = [pd.Series(dict(e.run(s, IS_START, None)[0]), dtype=float) for e, s in zip(engs, states)]
        curve = pd.concat(cs, axis=1).ffill().sum(axis=1)
    return curve


def data_checks(reg: dict, data: Data, limits: Limits) -> dict:
    p = data.panel
    out = {}
    out["sha256"] = data.sha == reg["data"]["sha256"]
    rows = {MARKET_ID: int(p.close[MARKET_ID].notna().sum()), CORE: int(p.close[CORE].notna().sum()),
            LEVERED: int(p.close[LEVERED].notna().sum())}
    out["rows"] = rows == reg["data"]["rows"]
    out["close_on_tradable_days"] = bool(not (p.open[list(ETFS)].notna() & p.close[list(ETFS)].isna()).any().any())
    cf = p.close[list(ETFS)].ffill()
    r = cf / cf.shift(1) - 1
    out["split_days_lt_10pct"] = bool(abs(r.loc["2025-06-18", CORE]) < 0.10 and abs(r.loc["2026-03-31", LEVERED]) < 0.10)
    g = gap_series(p)
    odd = (g[LEVERED] - 2 * g[CORE]).abs()
    days = [str(d) for d in odd[odd > reg["gaps"]["jump_mismatch_pct"]].index]
    out["jump_mismatch_days"] = days
    out["jump_mismatch_ok"] = days == [reg["data"]["suspect_price"]["date"]]
    ld = limit_days(p, limits)
    expect = ["2025-04-07", "2025-04-10", "2026-11-24"]
    locked = {s: sorted(ld[s]["locked_down"] + ld[s]["locked_up"]) for s in ETFS}
    out["locked_days"] = locked
    out["locked_days_ok"] = all(v == expect for v in locked.values())
    return out


def blocked_expectations(runs: dict[str, RunResult]) -> list[str]:
    """6.2「被擋單」：主要版本全部 0 次；週一相位只有 2026-11-24 買 0050 被開盤漲停擋、11-25 買進；其他相位 0。"""
    bad = []
    for name, r in runs.items():
        c = r.counts()
        n = sum(c[k] for k in (*RULE_21_KINDS, *BLOCK_KINDS))
        if name.startswith("phase0"):
            ev = [(e["kind"], e["stock_id"], e["date"]) for e in r.log]
            buys = [t for t in r.trades if t.side == "buy" and t.sid == CORE and t.date in ("2026-11-24", "2026-11-25")]
            if ev != [("buy_limit", CORE, "2026-11-24")] or [t.date for t in buys if t.sleeve != CORE_LABEL] != ["2026-11-25"]:
                bad.append(f"{name}: {ev}")
        elif name.startswith(("daily", "delay", "weekly", "drop_best", "phase")) and n != 0:
            bad.append(f"{name}: {[(e['kind'], e['stock_id'], e['date']) for e in r.log]}")
    return bad


# ---------------------------------------------------------------- 已知限制、偏誤

KNOWN_BIASES = [
    "占比只能從登記的 5 個裡選、用使用者的跌幅上限、只看跌幅欄（③，試驗 1 次）",
    "每天或每週下單（①，試驗 1 次）",
    "再平衡方式（3.5）只報告、不給選，記 0",
    "晚一天（②）只標示，記 0",
    "規則是從 88 條裡看這段資料挑的，實際路徑跌幅偏樂觀",
]

LIMITS_TEXT = [
    "樣本太短、太好：2015–2026 大多是多頭，沒有 2000、2008 式長空頭；拔靴只重排出現過的日子，跌幅會低估；零漂移版只是粗略補強",
    "規則是看這段資料挑的：從 88 條裡挑、樣本內只有 7 次換檔，實際路徑跌幅偏樂觀",
    "換檔太少：全期只有 14 次，其中 3 次在 2026-11 的 8 個交易日；週版、晚一天的結論都只根據這 14 次",
    "拔靴破壞長趨勢：L＝20 來回洗偏多、L＝120 多樣性低；主值 L＝60；P95、P99 尾端各只有 100、20 條，附信賴區間",
    "成交假設：全部在開盤價（＋滑價）成交；漲跌停只用日線判斷；2020-10-26 前零股不能在開盤成交（只報告）；拔靴零股用固定比例 f_w；被擋單照 2.1",
    "再平衡股數用當天開盤價決定；門檻版大漲跌後觸發，誤差可到本金約 1%",
    "股利再投入、不扣股利稅和二代健保，0050 那份略高估",
    "集中：只有 3 檔，0050 和 00631L 都以台積電為最大權重",
    "00631L 折溢價沒單獨量",
    "券商委託額度、下單失誤不模擬",
    "使用者可能已看過網站「我的錢」的舊跌幅數字",
    "週版、晚一天只是描述，不是新策略",
    "表上數字是照規則不中途放棄",
    "2015-01-23 00631L 開盤價疑似錯價，沒改資料，只標註",
    "登記和規格的差異（登記檔已凍結不改，在這裡註明）：登記 definitions.netting_expected_dates 寫了 2019-01-02、2023-01-03，"
    "其中 2019-01-02 是規格原文寫錯（當時沒套 1% 門檻；那天兩份都只拿 0050、偏離 < 1%，不會成交也不會軋差）；"
    "實際軋差日見 checks.netting_actual_dates（期望只有 2023-01-03）。程式不拿登記的這兩天當檢查",
    "軋差時多的那份先轉股、再用 _rebalance 的做法（先拿現金、不夠才賣）處理剩下的偏離；沒有先用多的那份的現金去抵"
    "（實際路徑兩份現金都很少，不影響）",
    "R4 主表成本和原 Engine＋Costs()（6.2）的再平衡在偏離剛好 1% 附近時可能一邊做、一邊不做（成本不同，例：w＝50% 的 "
    "2017-01-03）；6.2 以外拿兩邊比較時要知道，不是錯",
]


# ---------------------------------------------------------------- 主程式

def actual_setup(reg: dict, data: Data, limits: Limits) -> Setup:
    c = reg["costs"]["main"]
    odd = RawOddLot(data.phi, data.raw_open, c["odd_lot_extra"], c["slippage"], c["board_lot"])
    return Setup(Book(data.panel), limits, main_costs(reg), odd, c["odd_lot_extra"],
                 reg["execution"]["blocked_orders"]["c_idle_cash"]["threshold"], reg["capital"],
                 reg["rebalance_variants"]["threshold_pp"])


def stress_setup(reg: dict, data: Data, limits: Limits) -> Setup:
    """壓力版成本（第 2 節「壓力版 ETF 滑價每邊 0.15% 只報告」、登記 costs.stress）：只把滑價換成 0.15%
    （成交價和零股金額的 1±滑價都換），其餘跟主表成本相同；R4Engine、軋差、2.1 都一樣。"""
    base = actual_setup(reg, data, limits)
    c = reg["costs"]["main"]
    slip = reg["costs"]["stress"]["etf_slippage"]
    odd = RawOddLot(data.phi, data.raw_open, c["odd_lot_extra"], slip, c["board_lot"])
    return replace(base, costs=replace(base.costs, slippage=slip), odd=odd)


def actual_runs(reg: dict, data: Data, rule: EtfRule, setup: Setup) -> dict:
    """實際路徑的所有版本（主表成本、R4Engine）。"""
    dates = list(data.panel.dates)
    t = target_assets(rule, data.panel.market)
    t.index = pd.Index([str(d) for d in t.index])
    check_targets(t, "每天版")
    runs: dict[str, RunResult] = {}
    for w in reg["weights"]:
        runs[f"daily_{_wkey(w)}"] = run_accounts(setup, t, w, "annual", "每天版")
    td = delayed(t)
    tw = weekly_targets(t, weekly_signal_days(dates))
    for w in reg["delay"]["weights"]:
        runs[f"delay_{_wkey(w)}"] = run_accounts(setup, td, w, "annual", "晚一天")
    for w in reg["weekly"]["weights"]:
        runs[f"weekly_{_wkey(w)}"] = run_accounts(setup, tw, w, "annual", "週版")
    phases = {}
    for ph in reg["weekly"]["phases"]["weekdays"]:
        tp = weekly_targets(t, weekly_signal_days(dates, ph))
        phases[ph] = tp
        for w in reg["weekly"]["weights"]:
            runs[f"phase{ph}_{_wkey(w)}"] = run_accounts(setup, tp, w, "annual", f"週版相位 {ph}")
    table = switch_table(runs["daily_50"], runs["weekly_50"], t, tw)
    tb, best = drop_best_targets(t, tw, table)
    for w in reg["weekly"]["weights"]:
        runs[f"drop_best_{_wkey(w)}"] = run_accounts(setup, tb, w, "annual", "拿掉最有利一次")
    for w in reg["rebalance_variants"]["weights"]:
        runs[f"rebal_none_{_wkey(w)}"] = run_accounts(setup, t, w, "none", "不再平衡")
        runs[f"rebal_threshold_{_wkey(w)}"] = run_accounts(setup, t, w, "threshold", "門檻再平衡")
    return {"targets": t, "delay": td, "weekly": tw, "phases": phases, "drop_best": tb, "table": table,
            "best": best, "runs": runs}


def judgement(reg: dict, runs: dict, t: pd.Series) -> dict:
    j = reg["judgement"]
    r = runs["runs"]
    base = _raw_return_over_dd(r["daily_50"].curve)
    main = _raw_return_over_dd(r["weekly_50"].curve) / base
    ph = [_raw_return_over_dd(r[f"phase{k}_50"].curve) / base for k in reg["weekly"]["phases"]["weekdays"]]
    db = _raw_return_over_dd(r["drop_best_50"].curve) / base
    dl = _raw_return_over_dd(r["delay_50"].curve) / base  # 第二張小表「晚一天」那列用，不進判讀
    th = j["1_thresholds"]
    ok1 = main >= th["main"] and min(ph) >= th["phase_min"] and db >= th["drop_best"]
    n = len(switch_days(t))
    s_daily, s_delay = _raw_sharpe(r["daily_100"].curve), _raw_sharpe(r["delay_100"].curve)
    ok2 = (s_daily - s_delay) > j["2_threshold"]
    return {
        "1_weekly": {"ratio_main": round(main, 4), "ratio_phases": [round(x, 4) for x in ph],
                     "ratio_phase_min": round(min(ph), 4), "ratio_drop_best": round(db, 4), "pass": ok1,
                     "text": f"根據 {n} 次換檔，ETF 規則每週下一次單就夠" if ok1 else "週版明顯變差，要每天看"},
        "2_delay": {"sharpe_daily": round(s_daily, 4), "sharpe_delay": round(s_delay, 4), "flag": ok2,
                    "text": f"對執行延誤敏感（根據 {n} 次換檔）" if ok2 else ""},
        "3_weight": "等第 3 題（research/r4_q3.py）",
        "ratio_delay_50": round(dl, 4),
        "ratio_delay_50_note": "晚一天（w＝50%）年化÷|最大跌幅| 相對每天版，未四捨五入的值算、顯示 4 位；只給第二張小表，不進判讀",
    }


def compute(reg: dict, reg_sha: str, data: Data, rule: EtfRule, saved: dict, paths: int | None = None,
            skip_checks: bool = False, log=print) -> tuple[int, dict]:
    """全部算完回傳 (結束碼, 輸出)。6.2 對帳不過 → (1, {"checks": ...})。
    paths、skip_checks 只給「假資料」冒煙測試用；主程式一律照登記（paths=None、skip_checks=False）。"""
    rid = rule_id(rule.to_dict())
    dates = [str(d) for d in data.panel.dates]
    limits = actual_limits(dates)
    setup = actual_setup(reg, data, limits)

    # ---- 6.2 對帳（不過就中止）
    checks: dict = {"rule_id": rid == saved["rule_id"] == reg["rule"]["rule_id"]}
    checks.update(data_checks(reg, data, limits))
    t0 = target_assets(rule, data.panel.market)
    sw = switch_days(t0)
    checks["switches"] = len(sw) == 14 and [dates[i] for i in sw] == reg["definitions"]["expected_switch_dates"]
    checks["fill_rounds"] = all(len(sw) + 1 == v["switches"] for v in saved["fill_rule"].values())
    scale = {}
    if not skip_checks:
        repro = reproduce_allocations(data.panel, rule, saved)
        checks["reproduce_allocations"] = {k: (not v) for k, v in repro.items()}
        for pid in ("hold0050", "all", "half", "seventy"):
            p = alloc.PLANS[pid]
            a = original_plan_curve(data.panel, rule, p["parts"], p["rebalance"], 1_000_000)
            b = original_plan_curve(data.panel, rule, p["parts"], p["rebalance"], 500_000)
            scale[pid] = abs(float((a / a.cummax() - 1).min()) - float((b / b.cummax() - 1).min())) < 0.002
    checks["capital_scaling"] = scale
    runs = actual_runs(reg, data, rule, setup)
    bad = blocked_expectations({k: v for k, v in runs["runs"].items()
                                if k.startswith(("daily", "delay", "weekly", "drop_best", "phase"))})
    checks["blocked_expectations"] = bad or True
    # 登記的 netting_expected_dates 含 2019-01-02 是規格原文寫錯（沒套 1% 門檻）；登記檔已凍結不改，這裡記實際軋差日
    # （只記錄、不當中止條件；期望只有 2023-01-03，程式審查建議 1）
    net = {_wkey(w): sorted({x["date"] for x in runs["runs"][f"daily_{_wkey(w)}"].transfers})
           for w in reg["weights"] if 0 < w < 1}
    checks["netting_registered_dates"] = reg["definitions"]["netting_expected_dates"]
    checks["netting_actual_dates"] = net
    checks["netting_actual_is_only_2023_01_03"] = all(v == ["2023-01-03"] for v in net.values())
    flat = [checks["rule_id"], checks["sha256"], checks["rows"], checks["close_on_tradable_days"],
            checks["split_days_lt_10pct"], checks["jump_mismatch_ok"], checks["locked_days_ok"], checks["switches"],
            checks["fill_rounds"], *checks.get("reproduce_allocations", {}).values(), *scale.values(), not bad]
    if not all(flat) and not skip_checks:
        return 1, {"checks": checks}
    # ---- 3.1 實際路徑
    events = [tuple(e) for e in reg["definitions"]["events"]]
    r = runs["runs"]
    t = runs["targets"]
    actual = {}
    f_w = {}
    for w in reg["weights"]:
        run = r[f"daily_{_wkey(w)}"]
        f_w[w] = odd_lot_fraction(run)
        actual[_wkey(w)] = {**period_metrics(run.curve, events),
                            "from_2015_11_02": curve_metrics(run.curve.loc[reg["rule"]["warmup_report_from"]:]),
                            "trades": trade_stats(run), "blocked": blocked_summary(run)}
    lev = leverage_split(data.panel)
    us_ret = {s_: us_overnight(dates, data.us, s_) for s_ in reg["gaps"]["us"]}

    # ---- 壓力版成本（只報告）：3.1 五個占比實際路徑、滑價每邊 0.15%
    sset = stress_setup(reg, data, limits)
    actual_stress = {"slippage": reg["costs"]["stress"]["etf_slippage"], "use": reg["costs"]["stress"]["use"],
                     "note": "只報告：ETF 滑價每邊 0.15%，其餘同主表成本（R4Engine、軋差、2.1 相同）", "weights": {}}
    for w in reg["weights"]:
        sr = run_accounts(sset, t, w, "annual", "壓力版成本")
        actual_stress["weights"][_wkey(w)] = {"drawdown": drawdown_info(sr.curve), "underwater": underwater(sr.curve),
                                              "trades": trade_stats(sr), "blocked": sr.counts()}

    # ---- 3.3～3.5
    delay = {_wkey(w): {**period_metrics(r[f"delay_{_wkey(w)}"].curve, events),
                        "trades": trade_stats(r[f"delay_{_wkey(w)}"], runs["delay"]),
                        "switch_table": switch_table(r[f"daily_{_wkey(w)}"], r[f"delay_{_wkey(w)}"], t, runs["delay"],
                                                     RULE_LABEL if w < 1 else SOLO_LABEL)}
             for w in reg["delay"]["weights"]}
    weekly = {"main": {}, "phases": {}, "switch_table": runs["table"], "drop_best": {"removed": runs["best"]}}
    for w in reg["weekly"]["weights"]:
        k = _wkey(w)
        weekly["main"][k] = {**period_metrics(r[f"weekly_{k}"].curve, events),
                             "trades": trade_stats(r[f"weekly_{k}"], runs["weekly"])}
        weekly["drop_best"][k] = {**period_metrics(r[f"drop_best_{k}"].curve, events),
                                  "trades": trade_stats(r[f"drop_best_{k}"], runs["drop_best"])}
        rng = [summarize(r[f"phase{ph}_{k}"].curve) for ph in reg["weekly"]["phases"]["weekdays"]]
        dd_yuan = [drawdown_info(r[f"phase{ph}_{k}"].curve)["yuan"] for ph in reg["weekly"]["phases"]["weekdays"]]
        weekly["phases"][k] = {
            "max_drawdown": [min(x["max_drawdown"] for x in rng), max(x["max_drawdown"] for x in rng)],
            "drawdown_yuan": [min(dd_yuan), max(dd_yuan)],
            "cagr": [min(x["cagr"] for x in rng), max(x["cagr"] for x in rng)],
            "switches": [len(switch_days(runs["phases"][ph])) for ph in reg["weekly"]["phases"]["weekdays"]],
            "blocked": {str(ph): r[f"phase{ph}_{k}"].counts() for ph in reg["weekly"]["phases"]["weekdays"]}}
    rebalance = {}
    for w in reg["rebalance_variants"]["weights"]:
        k = _wkey(w)
        rebalance[k] = {}
        for kind, name in (("none", f"rebal_none_{k}"), ("annual", f"daily_{k}"), ("threshold", f"rebal_threshold_{k}")):
            run = r[name]
            nights = account_nights(run, data.panel, us_ret, 1)
            # 3.5「報 3.1 的跌幅欄」（程式審查必改 5b）＋再平衡次數只算做了的（必改 4）
            rebalance[k][kind] = {**period_metrics(run.curve, events), "worst_night": nights[0] if nights else None,
                                  **rebalance_summary(run),
                                  "cost_yuan": round(sum(e.fees for e in run.engines)),
                                  "blocked": blocked_summary(run)}

    # ---- 3.6
    runs_by_w = {w: r[f"daily_{_wkey(w)}"] for w in reg["weights"]}
    gaps = gaps_report(reg, data, limits, runs_by_w, t, r, us_ret)
    for w in reg["weights"]:
        nights = gaps["account_worst_nights"][_wkey(w)]
        actual[_wkey(w)]["worst_night"] = nights[0] if nights else None

    # ---- 3.2 拔靴
    vec = build_vectors(data.panel, limits)
    boot = {}
    for L in reg["bootstrap"]["L"]:
        log(f"拔靴 L＝{L}")
        boot[str(L)] = run_bootstrap(reg, data, rule, setup, f_w, L, vec, with_extras=(L == reg["bootstrap"]["L_main"]),
                                     paths=paths, log=log)
    log("零漂移壓力版")
    boot["zero_drift"] = run_bootstrap(reg, data, rule, setup, f_w, reg["bootstrap"]["S1"]["L"], zero_drift(vec),
                                       paths=paths, log=log)
    boot["zero_drift"]["label"] = reg["bootstrap"]["S1"]["label"]

    out = {
        "registration_sha": reg_sha, "data_sha256": data.sha, "rule_id": rid, "data_through": dates[-1],
        "costs": reg["costs"], "odd_lot_f": {_wkey(w): f for w, f in f_w.items()},
        "blocked": {name: blocked_summary(run) for name, run in r.items()},
        "trials_added": reg["trials"]["trials_added"], "known_biases": KNOWN_BIASES,
        "actual": actual, "actual_stress": actual_stress, "leverage_split": lev, "bootstrap": boot, "delay": delay, "weekly": weekly,
        "rebalance": rebalance, "gaps": gaps, "limit_days": gaps["limit_days"], "checks": checks,
        "judgement": judgement(reg, runs, t), "limits": LIMITS_TEXT,
        "last_target": str(t.iloc[-1]),
    }
    return 0, _json_safe(out)


def main(argv: list[str] | None = None) -> int:
    log = print
    try:
        reg, reg_sha, program = preflight()
    except R4Abort as e:
        log(f"中止：{e}")
        return 2
    data = load_data(reg)
    rule = load_rule()
    saved = json.loads((ROOT / "results" / "allocations.json").read_text(encoding="utf-8"))
    code, out = compute(reg, reg_sha, data, rule, saved, log=log)
    if code != 0:
        log("6.2 對帳沒過，中止：")
        log(json.dumps(_json_safe(out["checks"]), ensure_ascii=False)[:4000])
        return code
    out["program"] = program
    RESULT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    SHA_PATH.write_text(file_sha256(RESULT_PATH) + "\n", encoding="utf-8")
    log(f"寫好 {RESULT_PATH.name} 和 {SHA_PATH.name}：兩個檔要一起 commit（主結果 commit C1），之後才問第 3 題")
    return 0


def _json_safe(x):
    if isinstance(x, dict):
        return {str(k): _json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_safe(v) for v in x]
    if isinstance(x, (np.floating,)):
        x = float(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return x


if __name__ == "__main__":
    sys.exit(main())
