"""第五輪 B：長期＋量化架構的歷史演練（規格 v4；事前登記 config/r5_b_registration.json）。

    PYTHONPATH=src python3 -m twswing.research.r5_walk           # 主跑（只能跑一次；輸出已存在就拒跑）

描述性演練：照 account_policy（含 adv3-amend1）和 policy.py 的規則，把方案 A／B／C 在 2015-01-05～2026-12-16
的真資料上逐日跑一遍。不挑參數、不改門檻、只報告。

交易引擎全部沿用 r4_risk（不改、不複製改寫）：R4Engine、EtfStrategy、r4_rebalance、RawOddLot、主表成本、2.1 被擋單。
新寫的只有規格 2.1 表列的 N1～N6：
- N1 收盤先算市值、單位淨值 → breaker_step → 改量化當天目標（含拆份、併份記帳）→ 才讓策略下單。
  做法：收盤先用 Engine.equity（純函式）算市值，改完 strategy.targets[i] 再呼叫 R4Engine.close_phase。
- N2 目標＝現金：targets[i]＝""（EtfStrategy 全賣、不買、不 topup）；Q_idle 用 CashStrategy（不是 EtfStrategy，
  r4_rebalance 不會把錢補給它）。
- N3 半額期拆份、併份（規格 2.6）。
- N4 breaker_step 的 tradable 用引擎當天開盤實際結果餵（停牌、鎖跌停＝False）；熔斷相關成交以引擎成交紀錄為準，
  成交原因標「熔斷 D／熔斷 H／恢復／半額結束」。
- N5 hold0050：量化目標強制 0050，走既有換檔路徑。
- N6 move_out 轉長期：0050 直接轉長期（股數原樣）、只賣 00631L、現金照金額轉。

凍結：results/r5_b_replay.json、.sha256、r5_b_replay_x.json 任一已存在就拒跑；登記檔 sha256 跟寫死的
REG_SHA256 不同、資料／r4_risk.json／blob 不符、src/ config/ 有未 commit 的修改都不跑。
這支程式本身不做任何 git 寫入。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.analysis.etf import CORE, EtfStrategy, rule_id, target_assets
from twswing.research import r4_risk as r4
from twswing.research.r4_risk import (
    CORE_LABEL, ETFS, RULE_LABEL, SOLO_LABEL, R4Abort, R4Engine, RunResult, Setup, check_targets, file_sha256,
    r4_rebalance,
)
from twswing.sim.engine import Order, Position, State, Trade
from twswing.sim.policy import (
    BreakerState, Strat, allocate, annual_transfer, annual_transfer_recheck, breaker_step, stress_total, unit_nav,
)

ROOT = Path(__file__).resolve().parents[3]
REG_PATH = ROOT / "config" / "r5_b_registration.json"
REG_SHA256 = "3542db7a9a0b6b04dd3b56f4d6e01aaca6e806bd99bcbe22f91239bbe6eea4e8"  # 登記修訂 1 之後
REG_COMMIT = "6a2d92e4a540c1ac19d677a291cf25f2ce30b4a5"  # 原登記
REG_REV_COMMIT = "223f6c4030f9e8ea98f496eb97210f8985507003"  # 登記修訂 1（主跑前、沒有任何結果）
RESULT_PATH = ROOT / "results" / "r5_b_replay.json"
SHA_PATH = ROOT / "results" / "r5_b_replay.json.sha256"
X_PATH = ROOT / "results" / "r5_b_replay_x.json"
META_PATH = ROOT / "results" / "r5_b_replay.meta.json"
FAIL_PATH = ROOT / "results" / "r5_b_replay.failed.json"  # 只有 validation pass/fail、中止在哪一步（可回報）
ABORT_PATH = ROOT / "results" / "r5_b_replay_abort.txt"   # 中止的完整訊息（封存，不進回報，比照 X 封存檔）
ANSWERS_PATH = ROOT / "config" / "account_policy_answers.json"

S_REF = 0.68025
D_MAIN = 0.6745
MIN_DRIFT = 0.01
WAN = 1_000_000  # 「每 100 萬」
USER_D_YEARS = tuple(range(2016, 2027))  # 登記 user_table_fields：逐年 D 版列 2016～2026 每年的值和生效日
Q_LABEL_0050, Q_LABEL_IDLE = "rule_0050", "idle"
BREAKER_REASONS = ("熔斷 D", "熔斷 H", "恢復", "半額結束")
ETF_STRAT = Strat("etf", S_REF, D_MAIN, etf_type=True, phase="full", groups={"etf_rule": 1.0})


class WalkAbort(RuntimeError):
    """規格要求「不符就中止」的情況（assert 對不上、驗證沒過）。"""


DIR_TINY = 0.001  # |amount| < 總值 0.1% 時不比正負（審查小建議 1）


def direction_ok(qf: float, amount: float, total: float, n_quant: int) -> bool:
    """年度轉帳做完後：實際量化淨流入 qf 和 policy 的 amount 方向一致。

    |amount| < 總值 0.1%（例如量化內部兩小份相抵做完、量化合計幾乎剛好在目標）時正負可能因一股價格、手續費反號：
    只核 |qf − amount| 在相抵殘差內（r4_rebalance 每份剩下的偏離 < 總值 1%，量化有 n_quant 份）。"""
    if abs(amount) < DIR_TINY * total:
        return abs(qf - amount) <= n_quant * MIN_DRIFT * total
    return (qf > 0) == (amount > 0)


# ---------------------------------------------------------------- 份

class CashStrategy:
    """Q_idle：目標一律現金（N2）。不是 EtfStrategy：r4_rebalance 不會把錢補給它、也不和它軋差收股。"""

    def __init__(self, n: int):
        self.targets = [""] * n

    def decide(self, i, book, state):
        return [Order(sid, "sell", reason="出場") for sid in state.positions]


@dataclass
class Sleeve:
    kind: str  # rule／q0050／idle／long／solo
    eng: R4Engine
    st: State
    quant: bool


@dataclass(frozen=True)
class WalkCfg:
    """一次演練的設定。controlled=False＝無管制（關掉警戒不補、熔斷、H；其餘含 1% 慣例相同）。

    q：量化比例（0＝方案 A，只有長期一份；1＝只有量化一份，V-c2 用）。
    d_schedule：逐年 D 版 {年: D_y}；None＝固定 D。H：假設線或使用者的線（量化單位淨值跌幅）。
    inject：V-d 用，{年度轉帳觸發日: 取消那天}（無管制時照這張表不做／延後後取消）。"""
    q: float
    controlled: bool = True
    D: float = D_MAIN
    d_schedule: dict | None = None
    H: float | None = None
    dest: str = "cash"
    inject: dict | None = None
    name: str = ""


def _move_shares(src: State, dst: State, sid: str, n: int) -> int:
    """記帳把 n 股從 src 移到 dst（不成交、不收費），回傳實際移的股數。"""
    pos = src.positions.get(sid)
    n = min(n, pos.shares if pos else 0)
    if n <= 0:
        return 0
    old = dst.positions.get(sid)
    if old is None:
        dst.positions[sid] = Position(sid, n, pos.entry_price, pos.entry_date, None, pos.tag)
    else:
        old.entry_price = (old.shares * old.entry_price + n * pos.entry_price) / (old.shares + n)
        old.shares += n
    pos.shares -= n
    if pos.shares <= 0:
        del src.positions[sid]
    return n


def _merge_state(src: State, dst: State) -> None:
    """src 整份併進 dst（記帳）：持股、現金、留著的賣單（同一檔只留一張）。"""
    for sid in list(src.positions):
        _move_shares(src, dst, sid, src.positions[sid].shares)
    dst.cash += src.cash
    src.cash = 0.0
    have = {o.sid for o in dst.pending if o.side == "sell"}
    for o in src.pending:
        if o.side == "sell" and o.sid not in have:
            dst.pending.append(o)
            have.add(o.sid)
    src.pending = []


# ---------------------------------------------------------------- 單位淨值（增量；結尾和 policy.unit_nav 核對）

class NavTracker:
    def __init__(self):
        self.values: list[float] = []
        self.flows: list[float] = []
        self.base: list[float | None] = []
        self.nav: list[float] = []
        self.units = 0.0
        self.error: str | None = None

    def add(self, value: float, flow: float = 0.0, base: float | None = None) -> float:
        if not self.values:
            if value <= 0:
                raise WalkAbort("單位淨值第一天要有錢")
            self.units = value
            nav = 1.0
        else:
            nav = self.nav[-1]
            if flow != 0:
                nav_o = base / self.units if self.units > 1e-12 else nav
                self.units = max(self.units + flow / nav_o, 0.0)
            if self.units > 1e-12:
                nav = value / self.units
        self.values.append(value)
        self.flows.append(flow)
        self.base.append(base)
        self.nav.append(nav)
        return nav

    def check(self) -> bool:
        """和 policy.unit_nav（adv3-amend1）逐日核對。policy.unit_nav 在「全部轉出」時可能因浮點誤差（單位數
        算成 −1e-11）raise「轉出超過持有的單位數」：這裡不吞掉、記成不相符（V-f 不過 → 中止），
        等修正 1 補容忍（要兩位簽）。只有 N6（轉長期）走得到，主跑、逐年 D 版、X 都走不到。"""
        if not self.values:
            return True
        try:
            ref = unit_nav(self.values, self.flows, flow_base_values=self.base)
        except ValueError as e:
            self.error = str(e)
            return False
        return all(abs(a - b) <= 1e-12 * max(1.0, abs(b)) for a, b in zip(self.nav, ref))


def _trade_cost(eng: R4Engine, i: int, t: Trade) -> float:
    """這筆成交相對開盤價的損失：滑價（股數×|成交價−開盤價|）＋手續費、稅、零股加收。"""
    op = eng.book.px(eng.book.open, i, t.sid)
    return t.shares * abs(t.price - op) + t.fee


# ---------------------------------------------------------------- 演練本體

@dataclass
class WalkResult:
    cfg: WalkCfg
    dates: list[str]
    account: np.ndarray
    quant: np.ndarray
    long: np.ndarray
    quant_nav: list[float]
    long_nav: list[float]
    sleeve_values: list[dict]
    sleeve_equity_r4: list[np.ndarray]  # 無管制兩份時，照 run_accounts 的順序（量化、長期）
    trades: list[Trade]
    log: list[dict]
    rebalances: list[dict]
    transfers: list[dict]
    engines: list[R4Engine]
    labels: list[str]
    shares: dict
    cash: np.ndarray
    rule_targets: list[str]
    unfinished: dict | None
    events: list[dict]
    annual: list[dict]
    triggers: list[dict]
    gaps: list[dict]
    mode: list[str]
    alert: list[bool]
    dd: list[float]
    d_eff: list[float | None]
    d_changes: list[dict]
    d_years: list[dict]
    stress: list[dict]
    stress_daily: dict
    idle_0050_days: int
    checks: dict


class Walk:
    def __init__(self, setup: Setup, targets, cfg: WalkCfg):
        self.setup, self.cfg = setup, cfg
        self.book = setup.book
        self.dates = self.book.dates
        self.n = len(self.dates)
        tg = pd.Series([str(x) for x in list(targets)], index=self.dates)
        if len(tg) != self.n:
            raise ValueError("targets 長度跟日曆不同")
        check_targets(tg)
        self.rule_targets = list(tg)
        self.log: list[dict] = []
        self.trades: list[Trade] = []
        self.transfers: list[dict] = []
        self.rebalances: list[dict] = []
        self.events: list[dict] = []
        self._ctx: dict = {}  # 每筆事件都帶：當時跌幅、線別、當時的 D（規格第 4 節）
        self.engines_all: list[R4Engine] = []
        q = cfg.q
        if not 0 <= q <= 1:
            raise ValueError("q 要在 0～1")
        cap = setup.capital
        core = pd.Series(CORE, index=self.dates)
        if q <= 0:
            self.sleeves = [self._sleeve("solo", EtfStrategy(core), SOLO_LABEL, False, cap)]
        elif q >= 1:
            self.sleeves = [self._sleeve("rule", EtfStrategy(tg), SOLO_LABEL, True, cap)]
        else:
            self.sleeves = [self._sleeve("rule", EtfStrategy(tg), RULE_LABEL, True, cap * q),
                            self._sleeve("long", EtfStrategy(core), CORE_LABEL, False, cap * (1 - q))]
        self.two = len(self.sleeves) > 1
        self.has_quant = q > 0 and any(s.quant for s in self.sleeves)
        self.breaker_on = cfg.controlled and self.has_quant and 0 < q < 1

    def _sleeve(self, kind, strategy, label, quant, cash) -> Sleeve:
        eng = R4Engine(self.book, strategy, self.setup.costs, self.setup.limits, self.setup.odd, self.setup.odd_rate,
                       self.setup.idle_cash, label, self.log)
        self.engines_all.append(eng)
        return Sleeve(kind, eng, State(cash=cash, equity=cash), quant)

    def get(self, kind: str) -> Sleeve | None:
        return next((s for s in self.sleeves if s.kind == kind), None)

    def ev(self, i: int, kind: str, **kw) -> None:
        """事件。ctx_dd／ctx_line／ctx_D／ctx_at：當時的量化單位淨值跌幅、線別、D，和取自哪個收盤
        （開盤發生的事件用前一天收盤，熔斷檢查之後的用當天收盤）。kw 自己帶的欄位優先。"""
        self.events.append({"date": self.dates[i], "kind": kind, **self._ctx, **kw})

    def _line_name(self, mode: str, line: str | None) -> str | None:
        if not self.breaker_on:
            return None
        if mode != "normal":
            return line
        return "D、H" if self.cfg.H is not None else "D"

    # ---- 份數和權重（年度轉帳用）
    def weights(self) -> list[float]:
        q = self.cfg.q
        out = []
        half = self.get("q0050") is not None
        for s in self.sleeves:
            if s.kind == "rule":
                out.append(q / 2 if half else (q if self.two else 1.0))
            elif s.kind == "q0050":
                out.append(q / 2)
            elif s.kind == "idle":
                out.append(0.0)
            else:
                out.append(1 - q if self.two else 1.0)
        return out

    def tradable(self, i: int) -> dict:
        eng = self.sleeves[0].eng
        out = {}
        for sid in ETFS:
            op = self.book.px(self.book.open, i, sid)
            out[sid] = not math.isnan(op) and not eng.locked_limit_down(i, sid)
        return out

    # ---- 主迴圈
    def run(self) -> WalkResult:
        cfg, n, dates = self.cfg, self.n, self.dates
        q = cfg.q
        qnav, lnav = NavTracker(), NavTracker()
        account, quant, long_ = np.zeros(n), np.zeros(n), np.zeros(n)
        sh = {sid: np.zeros(n) for sid in ETFS}
        cash = np.zeros(n)
        sleeve_values: list[dict] = []
        r4_sleeves = [np.zeros(n) for _ in self.sleeves]
        bst = BreakerState(peak=1.0)
        prev_mode, prev_alert = "normal", False
        mode_l, alert_l, dd_l, d_l = [], [], [], []
        pending = None  # 還沒做完的年度轉帳
        annual: list[dict] = []
        triggers: list[dict] = []
        gaps: list[dict] = []
        stress_rec: list[dict] = []
        half_until = None
        d_eff = None if cfg.d_schedule is not None else cfg.D
        d_pending = None
        d_changes: list[dict] = []
        d_years: dict[int, dict] = {}  # 逐年 D：每年一筆（照登記固定列 2016～2026，不依結果增減）
        half_follow = None  # 半額結束那天 Q_rule 下的賣單；它們做完後引擎補買的那筆也標「半額結束」
        gap_open = None  # 熔斷觸發後等著出場成交的那筆
        review_today = None
        idle0050_days = 0
        n_alloc_checks = {"ok": 0, "bad": []}
        run_peak = 1.0
        xfer_days: list[dict] = []
        for i in range(n):
            day = dates[i]
            started = all(s.st.last_date is not None for s in self.sleeves)
            for s in self.sleeves:
                s.eng.open_phase(i, s.st, self.trades)
            qflow = lflow = 0.0
            qbase = lbase = None
            qpost = lpost = None
            review_today = None
            self._ctx = {"ctx_dd": dd_l[-1] if dd_l else 0.0, "ctx_D": d_l[-1] if d_l else d_eff,
                         "ctx_line": self._line_name(prev_mode, bst.line), "ctx_at": "前一天收盤"}

            # N6：轉長期出場中，開盤成交後把量化的 0050、現金轉長期
            if self.breaker_on and bst.mode == "exit" and cfg.dest == "long":
                f, b, lb = self._move_out_long(i)
                if f:
                    qflow, qbase, lflow, lbase = -f, b, f, lb
                    qpost, lpost = b - f, lb + f

            # 熔斷出場成交（Q9）：量化沒有留著的賣單＝熔斷的單做完
            if gap_open is not None and not any(o.side == "sell" for s in self.sleeves if s.quant for o in s.st.pending):
                vq = sum(s.eng.open_value(i, s.st) for s in self.sleeves if s.quant)
                if qbase is not None:
                    vq = qbase
                nav_exec = vq / qnav.units if qnav.units > 1e-12 else qnav.nav[-1]
                dd_exec = 1 - nav_exec / gap_open["peak"]
                gap_open.update({"exec_date": day, "exec_delay_days": i - gap_open["_i"], "dd_exec": dd_exec,
                                 "extra_vs_line_wan": (dd_exec - gap_open["line_value"]) * 100,
                                 "extra_vs_close_wan": (dd_exec - gap_open["dd_close"]) * 100})
                gap_open.pop("_i")
                gaps.append(gap_open)
                gap_open = None

            # 年度轉帳
            if self.two and q > 0:
                if pending is None and started and i > 0 and dates[i][:4] != dates[i - 1][:4]:
                    pending = {"start": i, "trigger": day}
                if pending is not None:
                    res = self._annual_step(i, pending, prev_mode, prev_alert, annual)
                    if res["done"]:
                        if res.get("flows"):
                            qf, qb, lf, lb = res["flows"]
                            qflow, qbase, lflow, lbase = qf, qb, lf, lb
                            qpost, lpost = res["post"]
                        if res.get("review"):
                            review_today = res["review"]
                        pending = None

            # 收盤：市值、單位淨值
            pre = {id(s): s.eng.equity(i, s.st) for s in self.sleeves}
            vq = sum(pre[id(s)] for s in self.sleeves if s.quant)
            vl = sum(pre[id(s)] for s in self.sleeves if not s.quant)
            if self.has_quant:
                qnav.add(vq, qflow, qbase)
            if any(not s.quant for s in self.sleeves):
                lnav.add(vl, lflow, lbase)
            nav = qnav.nav[-1] if self.has_quant else None
            if self.has_quant:
                run_peak = max(run_peak, nav)
            # V-f(2) 獨立檢查的材料：轉帳日前一天收盤市值、轉帳前開盤市值、轉帳後開盤市值＋成交成本、當天收盤市值
            for tag, base, post, vprev, vnow, tr in (("quant", qbase, qpost, quant[i - 1] if i else 0.0, vq, qnav),
                                                     ("long", lbase, lpost, long_[i - 1] if i else 0.0, vl, lnav)):
                if base is not None and post is not None and post > 1e-9 and vprev > 0 and len(tr.nav) >= 2:
                    exp = (base / vprev) * (vnow / post)
                    act = tr.nav[-1] / tr.nav[-2]
                    xfer_days.append({"date": day, "sleeve": tag, "err": exp - act})

            # 逐年 D：生效、凍結延後
            if cfg.d_schedule is not None:
                if i > 0 and day[:4] != dates[i - 1][:4] and int(day[:4]) in cfg.d_schedule:
                    if d_pending is not None:  # 前一年的 D_y 整年都沒生效（一直警戒／熔斷）
                        self.ev(i, "d_update_never_effective", year=d_pending["year"], D_new=d_pending["D"])
                        d_years[d_pending["year"]]["status"] = "never"
                    d_pending = {"year": int(day[:4]), "D": cfg.d_schedule[int(day[:4])], "first": day}
                    d_years[d_pending["year"]] = {"year": d_pending["year"], "D": d_pending["D"],
                                                  "first_trading_day": day, "effective": None, "status": "pending"}
                if d_pending is not None:
                    if prev_mode == "normal" and not prev_alert:
                        d_eff = d_pending["D"]
                        d_changes.append({"year": d_pending["year"], "D": d_eff, "effective": day,
                                          "first_trading_day": d_pending["first"], "delayed": day != d_pending["first"]})
                        d_years[d_pending["year"]].update(
                            {"effective": day, "status": "delayed" if day != d_pending["first"] else "on_time"})
                        if day != d_pending["first"]:
                            self.ev(i, "d_update_effective_after_delay", year=d_pending["year"], D=d_eff)
                        d_pending = None
                    elif day == d_pending["first"]:
                        self.ev(i, "d_update_delayed", year=d_pending["year"], D_new=d_pending["D"], D_now=d_eff,
                                why="警戒中" if prev_alert else "熔斷中")
            d_today = d_eff if d_eff is not None else math.inf

            # 熔斷檢查（N1、N4）
            tripped = recovered = half_end = None
            if self.breaker_on:
                old = bst
                bst, bev = breaker_step(bst, day=day, nav=nav, D=d_today, strats=[ETF_STRAT], H=cfg.H,
                                        dest=cfg.dest, tradable=self.tradable(i), can_recover=True)
                dd_now = 1 - nav / bst.peak if bst.peak > 0 else 0.0
                self._ctx = {"ctx_dd": dd_now, "ctx_D": d_eff, "ctx_line": self._line_name(bst.mode, bst.line),
                             "ctx_at": "當天收盤"}
                for e in bev:
                    if e["kind"] in ("executed", "cancelled"):
                        self.ev(i, "breaker_order_" + e["kind"], order=list(e["order"]))
                    if e["kind"] in ("breaker", "retrigger"):
                        line = e["line"]
                        lv = cfg.H if line == "H" else d_today
                        rec = {"date": day, "kind": "first" if e["kind"] == "breaker" else "restart", "line": line,
                               "line_value": lv, "dd_close": e["dd"], "mode": bst.mode, "D_in_effect": d_eff}
                        triggers.append(rec)
                        self.ev(i, e["kind"], line=line, dd=e["dd"], D=d_eff, H=cfg.H, mode=bst.mode)
                        if e["kind"] == "breaker":
                            tripped = e
                            if gap_open is None:
                                gap_open = {"trigger_date": day, "line": line, "line_value": lv, "dd_close": e["dd"],
                                            "peak": bst.peak, "_i": i}
                    elif e["kind"] == "recover":
                        recovered = e
                        self.ev(i, "recover", half_until=e["half_until"])
                    elif e["kind"] in ("alert_on", "alert_off"):
                        self.ev(i, e["kind"], dd=e["dd"], line=0.5 * (min(cfg.H, d_today) if cfg.H is not None else d_today),
                                D=d_eff)
                if tripped is not None:
                    if self.get("q0050") is not None:
                        self._merge_half(i, why="熔斷")
                    half_until = None
                elif recovered is not None:
                    self._split(i, prev_mode=old.mode, pre=pre, stress_rec=stress_rec, n_checks=n_alloc_checks)
                    half_until = bst.half_until
                elif half_until is not None and day >= half_until and bst.mode == "normal":
                    self._merge_half(i, why="半額結束")
                    half_end = True
                    half_until = None
            else:
                dd_now = 0.0 if not self.has_quant else 1 - nav / run_peak
            self._ctx = {"ctx_dd": dd_now, "ctx_D": d_eff,
                         "ctx_line": self._line_name(bst.mode, bst.line) if self.breaker_on else None,
                         "ctx_at": "當天收盤"}

            # 1 月內部檢討（年度轉帳做完或 small 那天收盤）。轉帳在開盤做完、收盤才觸發熔斷的那天跳過：
            # 不拿熔斷後的現金（Q_idle）併回 Q_rule 買 0050（account_policy breaker），比照熔斷跳過那年不檢討。
            if review_today is not None:
                if self.breaker_on and bst.mode != "normal":
                    self.ev(i, "review_skipped_breaker_same_day", mode=bst.mode)
                else:
                    self._review(i, review_today, stress_rec, n_alloc_checks)

            # 目標（N1、N2、N5）
            label = None
            if self.breaker_on:
                mode = bst.mode
                rule = self.get("rule")
                if rule is not None:
                    if mode == "hold0050":
                        rule.eng.strategy.targets[i] = CORE
                    elif mode == "exit":
                        rule.eng.strategy.targets[i] = ""
                    else:
                        rule.eng.strategy.targets[i] = self.rule_targets[i]
                if mode != "normal":
                    label = f"熔斷 {bst.line}"
                    half_follow = None
                elif recovered is not None:
                    label = "恢復"
                elif half_end:
                    label = "半額結束"

            # 收盤下單
            vals = []
            for s in self.sleeves:
                before_objs = list(s.st.pending)  # 拿著參照：id() 在比對完以前不會被新單重用
                before = {id(o) for o in before_objs}
                v = s.eng.close_phase(i, s.st, self.trades)
                vals.append(v)
                if s.quant:
                    new = [o for o in s.st.pending if id(o) not in before]
                    # 熔斷成交只標：熔斷中各單、恢復日當天、半額結束當天和它順延的補買（判斷 5：t+2）。
                    # Q_0050 半額期的補買、1 月內部檢討切出 Q_idle 後的賣單照引擎原因，不算熔斷造成。
                    lab = label
                    if lab is not None:
                        for o in new:
                            o.reason = lab
                        if half_end and s.kind == "rule":
                            half_follow = [o for o in new if o.side == "sell"] or None
                    elif half_follow is not None and s.kind == "rule":
                        if not any(o is x for x in s.st.pending for o in half_follow):
                            t2 = [o for o in new if o.side == "buy" and o.reason == "補買"]
                            for o in t2:
                                o.reason = "半額結束"
                            if t2:
                                self.ev(i, "half_end_topup_t2", sid=[o.sid for o in t2],
                                        note="期滿併回後規則目標已持有：賣 0050 的錢由引擎補買，比賣出晚一天買進（多一天現金）")
                            half_follow = None
                    if self.breaker_on and bst.mode == "exit" and cfg.dest == "long":
                        s.st.pending = [o for o in s.st.pending if not (o.side == "sell" and o.sid == CORE)]
            if abs(sum(vals) - sum(pre.values())) > 1e-6 * max(1.0, sum(vals)):
                raise WalkAbort(f"{day} 收盤拆份／併份後帳戶市值變了")
            vq = sum(v for s, v in zip(self.sleeves, vals) if s.quant)
            vl = sum(v for s, v in zip(self.sleeves, vals) if not s.quant)
            account[i], quant[i], long_[i] = vq + vl, vq, vl
            idle = self.get("idle")
            if idle is not None and CORE in idle.st.positions:
                idle0050_days += 1
            sleeve_values.append({s.kind: v for s, v in zip(self.sleeves, vals)})
            if len(r4_sleeves) == len(self.sleeves) and not self.breaker_on:
                for k, v in enumerate(vals):
                    r4_sleeves[k][i] = v
            for s in self.sleeves:
                cash[i] += s.st.cash
                for sid, pos in s.st.positions.items():
                    sh[sid][i] += pos.shares
            if self.breaker_on:
                prev_mode, prev_alert = bst.mode, bst.alert
            mode_l.append(bst.mode if self.breaker_on else "normal")
            alert_l.append(bst.alert if self.breaker_on else False)
            dd_l.append(dd_now)
            d_l.append(d_eff)

        if d_pending is not None:  # 期末時還在延後中：補記一筆（使用者表第 1 項照列「期內未生效」）
            self.ev(n - 1, "d_update_never_effective", year=d_pending["year"], D_new=d_pending["D"],
                    at_period_end=True)
            d_years[d_pending["year"]]["status"] = "never"
        self.trades.sort(key=lambda t: (t.date, t.side != "sell"))
        unfinished = None if pending is None else {"kind": "年度再平衡", "trigger": pending["trigger"],
                                                   "delay_days_so_far": n - pending["start"]}
        if gap_open is not None:
            gap_open.pop("_i", None)
            gap_open["exec_date"] = None
            gaps.append(gap_open)
        checks = {"unit_nav_quant": qnav.check(), "unit_nav_long": lnav.check(), "transfer_days": xfer_days,
                  "account_sum": bool(np.allclose(account, quant + long_, rtol=0, atol=1e-6)),
                  "alloc_stress": n_alloc_checks}
        stress_daily = self._stress_daily(quant, account, sleeve_values) if self.has_quant and self.two else {}
        return WalkResult(cfg, list(dates), account, quant, long_, qnav.nav, lnav.nav, sleeve_values, r4_sleeves,
                          self.trades, self.log, self.rebalances, self.transfers, self.engines_all,
                          [s.eng.label for s in self.sleeves], sh, cash, self.rule_targets, unfinished, self.events,
                          annual, triggers, gaps, mode_l, alert_l, dd_l, d_l, d_changes,
                          [d_years[y] for y in sorted(d_years)], stress_rec, stress_daily,
                          idle0050_days, checks)

    # ---- 年度轉帳（第 2.2 節第 2 步）
    def _annual_step(self, i: int, pending: dict, prev_mode: str, prev_alert: bool, annual: list) -> dict:
        cfg, q, day = self.cfg, self.cfg.q, self.dates[i]
        first = i == pending["start"]
        engines = [s.eng for s in self.sleeves]
        states = [s.st for s in self.sleeves]
        weights = self.weights()
        before = [e.open_value(i, st) for e, st in zip(engines, states)]
        qv = sum(v for s, v in zip(self.sleeves, before) if s.quant)
        lv = sum(v for s, v in zip(self.sleeves, before) if not s.quant)
        total = qv + lv
        direction = q * total - qv
        sleeves = [{"value": v, "weight": w, "quant": s.quant} for s, v, w in zip(self.sleeves, before, weights)]
        mode, alert = (prev_mode, prev_alert) if cfg.controlled else ("normal", False)
        pol = annual_transfer(qv, lv, q, alert=alert, breaker_mode=mode, sleeves=sleeves, min_drift=MIN_DRIFT)
        rec = {"trigger": pending["trigger"], "date": day, "delay_days": i - pending["start"],
               "intended_amount": None, "direction": None}
        if first:
            pending["intended"] = direction
            pending["intended_small"] = pol["skipped"] == "small"
        rec["intended_amount"] = pending.get("intended")
        injected = (cfg.inject or {}).get(pending["trigger"])
        if not cfg.controlled and injected is not None and injected == day:
            rec.update({"status": "injected_cancel"})
            annual.append(rec)
            return {"done": True}
        why_text = {"breaker": "熔斷跳過", "alert": "警戒不補", "unpriced": "未定價不補"}
        # adv3-amend1 postponed_recheck：延後期間每天開盤「先」用前一天收盤的狀態重判（熔斷 → 取消；補錢且警戒 →
        # 取消），取消就記「延後後取消」、那年不做內部檢討；go 才讓 policy、r4_rebalance 判斷 small 和金額。
        # 第一天照 annual_transfer 的順序（熔斷 → small → 警戒）。
        cancel = None
        if first:
            if pol["skipped"] in why_text:
                cancel = pol["skipped"]
        else:
            rc = annual_transfer_recheck(direction, prev_alert=alert, prev_breaker_mode=mode)
            if not rc["go"]:
                cancel = rc["cancelled"]
            elif pol["skipped"] in why_text:
                raise WalkAbort(f"{day} 延後重判說照做、policy 說 {pol['skipped']}")
        if cancel is not None:
            why = why_text[cancel]
            rec.update({"status": "skipped" if first else "cancelled_after_postpone", "why": why,
                        "direction": "topup" if direction > 0 else "return"})
            annual.append(rec)
            self.ev(i, "annual_skipped" if first else "annual_cancelled", why=why, trigger=pending["trigger"])
            return {"done": True}
        n_tr = len(self.trades)
        r = r4_rebalance(i, engines, weights, states, self.trades, "年度再平衡", self.transfers)
        # 規格 2.2：每次 assert policy 的 small＝r4_rebalance；方向在做完後用實際量化淨流入核對（見下）
        if (r["status"] == "small") != (pol["skipped"] == "small"):
            raise WalkAbort(f"{day} policy small={pol['skipped'] == 'small'}、r4_rebalance={r['status']}：對不上，中止")
        if r["status"] == "postponed":
            legs = r.get("legs") or [{"account": "", "stock_id": "", "side": "", "why": r["why"]}]
            leg = legs[0]
            self.log.append({"i": i, "date": day, "account": leg["account"], "stock_id": leg["stock_id"],
                             "side": leg["side"], "kind": "rebalance_postponed",
                             "reason": f"年度再平衡延後：{leg['why']}", "cause": r["why"],
                             "trigger": pending["trigger"], "legs": legs})
            if pending.get("labels") is not None and pending["labels"] != [s.kind for s in self.sleeves]:
                self.ev(i, "annual_postponed_sleeves_changed", trigger=pending["trigger"],
                        sleeves=[s.kind for s in self.sleeves])
            pending["labels"] = [s.kind for s in self.sleeves]
            if not pending.get("postponed_logged"):
                self.ev(i, "annual_postponed", trigger=pending["trigger"], why=r["why"])
                pending["postponed_logged"] = True
            return {"done": False}
        self.rebalances.append({"kind": "年度再平衡", "trigger": pending["trigger"], "date": day,
                                "delay_days": i - pending["start"], "status": r["status"],
                                "netted": r.get("netted", 0)})
        out: dict = {"done": True}
        if r["status"] == "done":
            after = [e.open_value(i, st) for e, st in zip(engines, states)]
            loss = [0.0] * len(self.sleeves)
            lab = {s.eng.label: k for k, s in enumerate(self.sleeves)}
            for t in self.trades[n_tr:]:
                loss[lab[t.sleeve]] += _trade_cost(self.sleeves[lab[t.sleeve]].eng, i, t)
            f = [a - b + c for a, b, c in zip(after, before, loss)]
            if abs(sum(f)) > 1e-6 * max(1.0, total):
                raise WalkAbort(f"{day} 年度轉帳各份進出合計不是 0")
            qf = sum(x for s, x in zip(self.sleeves, f) if s.quant)
            lf = sum(x for s, x in zip(self.sleeves, f) if not s.quant)
            if pol["skipped"] is not None or not direction_ok(qf, pol["amount"], total,
                                                              sum(1 for s in self.sleeves if s.quant)):
                raise WalkAbort(f"{day} 年度轉帳實際量化淨流入方向和 policy 的 amount 對不上")
            out["flows"] = (qf, qv, lf, lv)
            out["post"] = (sum(a + c for s, a, c in zip(self.sleeves, after, loss) if s.quant),
                           sum(a + c for s, a, c in zip(self.sleeves, after, loss) if not s.quant))
            rec.update({"status": "done", "actual_amount": qf, "netted": r.get("netted", 0)})
            qa = sum(a for s, a in zip(self.sleeves, after) if s.quant)
            acct = sum(after)
        else:
            rec.update({"status": "small", "actual_amount": 0.0})
            qa, acct = qv, total
        rec["direction"] = "topup" if direction > 0 else "return"
        annual.append(rec)
        self.ev(i, "annual_" + r["status"], trigger=pending["trigger"], amount=rec["actual_amount"],
                delay_days=rec["delay_days"])
        if cfg.controlled:
            out["review"] = {"quant_open": qa, "account_open": acct}
        return out

    # ---- 1 月內部檢討（drift_after_review）
    def _review(self, i: int, rv: dict, stress_rec: list, n_checks: dict) -> None:
        q = self.cfg.q
        B = q * S_REF * rv["account_open"]
        half = self.get("q0050") is not None
        al = allocate(rv["quant_open"], B, [Strat("etf", S_REF, D_MAIN, etf_type=True,
                                                  phase="half" if half else "full", groups={"etf_rule": 1.0})])
        self._check_stress(i, "1 月內部檢討", al, B, rv["account_open"], stress_rec, n_checks)
        idle = self.get("idle")
        rule = self.get("rule")
        if idle is not None:
            _merge_state(idle.st, rule.st)
            self.sleeves.remove(idle)
            self.ev(i, "idle_merged_in_january")
        excess = al["idle_cash"]
        if excess >= MIN_DRIFT * rv["account_open"] - 1e-9:
            self._carve_idle(i, rule, excess, why="1 月內部檢討")

    def _check_stress(self, i, where, al, B, acct, stress_rec, n_checks) -> None:
        st = stress_total(al, [ETF_STRAT])
        ok = st <= B + MIN_DRIFT * acct * S_REF + 1e-6
        stress_rec.append({"date": self.dates[i], "where": where, "stress_total": st, "B": B, "ok": ok})
        if ok:
            n_checks["ok"] += 1
        else:
            n_checks["bad"].append(self.dates[i])

    # ---- 半額期（2.6）
    def _carve_idle(self, i: int, src: Sleeve, amount: float, why: str) -> None:
        """從 src 撥 amount 進 Q_idle：先拿現金，不夠撥 0050 股數（無條件捨去，用 t 收盤價）。"""
        idle = self.get("idle")
        if idle is None:
            idle = self._sleeve("idle", CashStrategy(self.n), Q_LABEL_IDLE, True, 0.0)
            idle.st.last_date = self.dates[i - 1] if i > 0 else None
            self.sleeves.insert(len([s for s in self.sleeves if s.quant]), idle)
        take = min(src.st.cash, amount)
        src.st.cash -= take
        idle.st.cash += take
        moved = 0
        rest = amount - take
        if rest > 1e-9:
            px = self.book.px(self.book.close_ffill, i, CORE)
            moved = _move_shares(src.st, idle.st, CORE, int(math.floor(rest / px + 1e-9))) if px > 0 else 0
        self.ev(i, "idle_carved", why=why, amount=amount, cash=take, shares_0050=moved)

    def _split(self, i: int, prev_mode: str, pre: dict, stress_rec: list, n_checks: dict) -> None:
        q = self.cfg.q
        acct = sum(pre.values())
        rule = self.get("rule")
        vq = sum(pre[id(s)] for s in self.sleeves if s.quant and s.kind != "idle")
        B = q * S_REF * acct
        al = allocate(vq, B, [Strat("etf", S_REF, D_MAIN, etf_type=True, phase="half", groups={"etf_rule": 1.0})])
        self._check_stress(i, "恢復日", al, B, acct, stress_rec, n_checks)
        row = al["strategies"]["etf"]
        inv = row["invest"]
        excess = al["idle_cash"]
        if excess >= MIN_DRIFT * acct - 1e-9:
            self._carve_idle(i, rule, excess, why="恢復日拆份")
        q50 = self._sleeve("q0050", EtfStrategy(pd.Series(CORE, index=self.dates)), Q_LABEL_0050, True, 0.0)
        q50.st.last_date = self.dates[i - 1] if i > 0 else None
        self.sleeves.insert(1, q50)
        halfv = row["etf_0050"]
        if prev_mode == "hold0050":
            px = self.book.px(self.book.close_ffill, i, CORE)
            moved = _move_shares(rule.st, q50.st, CORE, int(math.floor(halfv / px + 1e-9))) if px > 0 else 0
            self.ev(i, "split", origin="hold0050", invest=inv, q0050_shares=moved, excess=excess)
        else:
            give = min(halfv, rule.st.cash)
            rule.st.cash -= give
            q50.st.cash += give
            self.ev(i, "split", origin=prev_mode, invest=inv, q0050_cash=give, excess=excess)

    def _merge_half(self, i: int, why: str) -> None:
        q50, rule = self.get("q0050"), self.get("rule")
        _merge_state(q50.st, rule.st)
        self.sleeves.remove(q50)
        self.ev(i, "merge_half", why=why)

    # ---- N6
    def _move_out_long(self, i: int) -> tuple[float, float, float]:
        """量化各份的 0050 股數原樣、現金照金額轉長期（開盤成交後）。回傳 (轉出金額, 量化轉帳前市值, 長期轉帳前市值)。"""
        lng = self.get("long")
        quants = [s for s in self.sleeves if s.quant]
        vq = sum(s.eng.open_value(i, s.st) for s in quants)
        vl = lng.eng.open_value(i, lng.st)
        p = r4._open_px(lng.eng, i, CORE)
        total = 0.0
        for s in quants:
            pos = s.st.positions.get(CORE)
            if pos is not None:
                n = _move_shares(s.st, lng.st, CORE, pos.shares)
                total += n * p
                self.transfers.append({"date": self.dates[i], "stock_id": CORE, "shares": n, "price": p,
                                       "from": s.eng.label, "to": lng.eng.label, "reason": "熔斷 H 轉長期"})
                s.st.pending = [o for o in s.st.pending if o.sid != CORE]
            if s.st.cash > 0:
                total += s.st.cash
                lng.st.cash += s.st.cash
                s.st.cash = 0.0
        if total > 0:
            self.ev(i, "move_out_long", amount=total)
        return total, vq, vl

    # ---- 每天的 stress/B（只報告）
    def _stress_daily(self, quant, account, sleeve_values) -> dict:
        q = self.cfg.q
        r = []
        for k, sv in enumerate(sleeve_values):
            excl = quant[k] - sv.get("idle", 0.0)
            B = q * account[k]
            r.append(excl / B if B > 0 else 0.0)
        r = np.array(r)
        return {"max": float(r.max()) if len(r) else 0.0, "days_over_1": int((r > 1 + 1e-12).sum())}


def run_walk(setup: Setup, targets, cfg: WalkCfg) -> WalkResult:
    return Walk(setup, targets, cfg).run()


# ---------------------------------------------------------------- 轉成 r4 的 RunResult（V-b、V-c、V-c2 用 r4 的指標函式）

def as_run_result(w: WalkResult) -> RunResult:
    curve = pd.Series(w.account, index=pd.Index(w.dates))
    first = [e for e in w.engines if e.label in (RULE_LABEL, SOLO_LABEL)][:1] or w.engines[:1]
    engines = first + [e for e in w.engines if e not in first]
    return RunResult(curve, w.trades, w.log, w.rebalances, w.transfers, engines, w.labels, w.shares, w.cash,
                     w.sleeve_equity_r4, [], w.unfinished)


def r4_actual_entry(w: WalkResult, r4reg: dict, panel, us_ret: dict) -> dict:
    """照 r4_risk.compute 的 actual[w] 欄位重算（同一組函式）。"""
    run = as_run_result(w)
    events = [tuple(e) for e in r4reg["definitions"]["events"]]
    out = {**r4.period_metrics(run.curve, events),
           "from_2015_11_02": r4.curve_metrics(run.curve.loc[r4reg["rule"]["warmup_report_from"]:]),
           "trades": r4.trade_stats(run), "blocked": r4.blocked_summary(run)}
    nights = r4.account_nights(run, panel, us_ret, r4reg["gaps"]["top"])
    out["worst_night"] = nights[0] if nights else None
    return json.loads(json.dumps(r4._json_safe(out), ensure_ascii=False))


def diff_keys(a, b, path: str = "") -> list[str]:
    """兩個 JSON 物件不同的路徑（只列路徑，不列值）。"""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}/{k}（缺）")
            else:
                out += diff_keys(a[k], b[k], f"{path}/{k}")
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}（長度不同）"]
        out = []
        for k, (x, y) in enumerate(zip(a, b)):
            out += diff_keys(x, y, f"{path}[{k}]")
        return out
    return [] if a == b else [path]


# ---------------------------------------------------------------- 逐年 D

def yearly_d(curve: pd.Series) -> dict[int, float]:
    """D_y＝1.5 × 100% 規則單位淨值從第一天到 y−1 年最後一個交易日收盤的最大跌幅（含暖機期）。"""
    s = pd.Series(np.asarray(curve, dtype=float), index=[str(d) for d in curve.index])
    years = sorted({int(d[:4]) for d in s.index})
    out = {}
    for y in years[1:]:
        sub = s[[d[:4] < str(y) for d in s.index]]
        mdd = -float((sub / sub.cummax() - 1).min())
        out[y] = 1.5 * mdd
    return out


# ---------------------------------------------------------------- 指標

def dd_info(s: pd.Series) -> dict:
    """跌幅＝min(V/cummax(V) − 1)；萬元＝跌幅×100 萬（未四捨五入＋顯示 0.1 萬）。"""
    s = s.dropna()
    if len(s) == 0 or (s <= 0).all():
        return {"drop": 0.0, "wan": 0.0, "wan_display": 0.0, "peak": None, "trough": None, "recovered": None}
    dd = s / s.cummax() - 1
    low = dd.idxmin()
    peak = s.loc[:low].idxmax()
    rec = s.loc[low:]
    rec = rec[rec >= s.loc[peak]]
    drop = float(dd.min())
    return {"drop": drop, "wan": -drop * 100, "wan_display": round(-drop * 100, 1), "peak": str(peak),
            "trough": str(low), "recovered": str(rec.index[0]) if len(rec) else None}


def wave_info(s: pd.Series, start: str, end: str) -> dict:
    """這一波：start 收盤起的區間最高點到 end 的最深跌幅。"""
    sub = s.loc[start:end]
    return dd_info(sub)


def wave_info_cummax(s: pd.Series, start: str, end: str) -> dict:
    """r4 event_drops 的算法（只給審查者核對）：區間內每天對「全期累計最高點」的跌幅，取最深；高點日＝最深那天以前的最高點。"""
    s = s.dropna()
    top = s.cummax()
    win = s.loc[start:end]
    if not len(win):
        return {"drop": 0.0, "peak": None, "trough": None}
    dd = win / top.loc[start:end] - 1
    low = dd.idxmin()
    return {"drop": float(dd.min()), "peak": str(s.loc[:low].idxmax()), "trough": str(low)}


def periods(s: pd.Series, reg: dict) -> dict:
    p = reg["period"]
    tw = wave_info(s, p["this_wave"]["peak_from"], p["this_wave"]["to"])
    r4w = wave_info_cummax(s, p["this_wave"]["peak_from"], p["this_wave"]["to"])
    r4w["same_as_this_wave"] = bool(abs(r4w["drop"] - tw["drop"]) <= 1e-12 and r4w["peak"] == tw["peak"])
    return {"all": dd_info(s), "from_2015_11_02": dd_info(s.loc[p["from"]:]),
            "in_sample": dd_info(s.loc[p["in_sample"][0]:p["in_sample"][1]]),
            "out_of_sample": dd_info(s.loc[p["out_of_sample"][0]:]),
            "this_wave": tw, "this_wave_r4_cummax_reviewer_only": r4w}


def episodes(w: WalkResult) -> list[dict]:
    """熔斷段：觸發（mode 從 normal 變熔斷）→ 恢復；段內重新起算另列；半額期起訖。"""
    out, cur = [], None
    for e in w.events:
        if e["kind"] == "breaker":
            cur = {"trigger": e["date"], "line": e["line"], "restarts": [], "recover": None, "half_end": None}
            out.append(cur)
        elif e["kind"] == "retrigger" and cur is not None:
            cur["restarts"].append({"date": e["date"], "line": e["line"]})
        elif e["kind"] == "recover" and cur is not None:
            cur["recover"] = e["date"]
            cur["half_until"] = e["half_until"]
        elif e["kind"] == "merge_half" and cur is not None and e["why"] == "半額結束":
            cur["half_end"] = e["date"]
    idx = {d: k for k, d in enumerate(w.dates)}
    for c in out:
        c["trading_days_out"] = (idx[c["recover"]] - idx[c["trigger"]]) if c["recover"] else None
    return out


def alert_segments(w: WalkResult) -> dict:
    segs, cur = [], None
    for k, (d, a) in enumerate(zip(w.dates, w.alert)):
        if a and cur is None:
            cur = {"start": d, "end": None, "deepest": w.dd[k], "days": 0}
        if a:
            cur["days"] += 1
            cur["deepest"] = max(cur["deepest"], w.dd[k])
            cur["end"] = d
        elif cur is not None:
            segs.append(cur)
            cur = None
    if cur is not None:
        cur["ongoing"] = True
        segs.append(cur)
    n = len(w.dates)
    longest = max(segs, key=lambda x: x["days"]) if segs else None
    return {"segments": segs, "count": len(segs), "alert_days": int(sum(w.alert)),
            "alert_share": sum(w.alert) / n if n else 0.0, "longest": longest}


def closest_to_d(w: WalkResult) -> dict | None:
    best = None
    for d, m, dd, D in zip(w.dates, w.mode, w.dd, w.d_eff):
        if m != "normal" or D is None:
            continue
        gap = D - dd
        if best is None or gap < best["gap"]:
            best = {"gap": gap, "gap_pp": gap * 100, "date": d, "D": D}
    return best


def trade_summary(w: WalkResult) -> dict:
    fills = [t for t in w.trades if t.side in ("buy", "sell")]
    br = {k: sum(1 for t in fills if t.reason == k) for k in BREAKER_REASONS}
    br_cost = sum(t.fee for t in fills if t.reason in BREAKER_REASONS)
    return {"rule_switches": len(r4.switch_days(w.rule_targets)), "fill_rounds": len(r4.switch_days(w.rule_targets)) + 1,
            "trades": len(fills), "cost_yuan": sum(e.fees for e in w.engines),
            "odd_lot_cost_yuan": sum(e.odd_fee for e in w.engines),
            "breaker_trades": sum(br.values()), "breaker_trades_by_reason": br, "breaker_fee_yuan": br_cost,
            "transfers": len(w.transfers)}


def monthly_share(w: WalkResult, target: float) -> dict:
    s = pd.Series(np.where(w.account > 0, w.quant / np.where(w.account > 0, w.account, 1), 0.0), index=w.dates)
    month = [d[:7] for d in w.dates]
    last = {}
    for d, m in zip(w.dates, month):
        last[m] = d
    vals = {m: float(s[d]) for m, d in last.items()}
    v = list(vals.values())
    return {"month_end": vals, "min": min(v) if v else None, "max": max(v) if v else None,
            "end": float(s.iloc[-1]), "target": target}


def walk_report(w: WalkResult, reg: dict, plan: str) -> dict:
    acct = pd.Series(w.account, index=w.dates)
    out = {"plan": plan, "q": w.cfg.q, "name": w.cfg.name,
           "Q4": {"account": periods(acct, reg)},
           "Q5": trade_summary(w), "end_value": float(w.account[-1])}
    if w.long_nav:
        out["Q4"]["long_unit_nav"] = periods(pd.Series(w.long_nav, index=w.dates), reg)
    if w.cfg.q > 0 and w.quant_nav:
        out["Q4"]["quant_unit_nav"] = periods(pd.Series(w.quant_nav, index=w.dates), reg)
    if 0 < w.cfg.q < 1:
        out["Q1"] = {"episodes": episodes(w), "first_triggers": [t for t in w.triggers if t["kind"] == "first"],
                     "restarts": [t for t in w.triggers if t["kind"] == "restart"],
                     "touched_D": any(t["line"] == "D" for t in w.triggers),
                     "closest_to_D": closest_to_d(w), "D_changes": w.d_changes, "D_years": w.d_years,
                     "D_fixed": w.cfg.D if w.cfg.d_schedule is None else None,
                     "fixed_text": reg["fixed_text"]["q1_main"] if w.cfg.d_schedule is None else None}
        out["Q2"] = alert_segments(w)
        out["Q3"] = w.annual
        out["Q6"] = monthly_share(w, w.cfg.q)
        out["Q9"] = w.gaps
        out["events"] = w.events
        out["stress_checks"] = w.stress
        out["stress_daily"] = w.stress_daily
        out["idle_0050_days"] = w.idle_0050_days
    out["checks"] = w.checks
    return out


def diff_vs(w: WalkResult, ref: WalkResult, reg: dict) -> dict:
    a, b = pd.Series(w.account, index=w.dates), pd.Series(ref.account, index=ref.dates)
    da, db = dd_info(a), dd_info(b)
    p = reg["period"]["this_wave"]
    wa, wb = wave_info(a, p["peak_from"], p["to"]), wave_info(b, p["peak_from"], p["to"])
    ta, tb = trade_summary(w), trade_summary(ref)
    causes = [e for e in w.events if e["kind"] in (
        "breaker", "retrigger", "recover", "split", "merge_half", "idle_carved", "idle_merged_in_january",
        "annual_skipped", "annual_cancelled", "move_out_long")]
    return {"max_drawdown_diff": da["drop"] - db["drop"], "this_wave_diff": wa["drop"] - wb["drop"],
            "trades_diff": ta["trades"] - tb["trades"], "cost_diff_yuan": ta["cost_yuan"] - tb["cost_yuan"],
            "end_value_diff_reviewer_only": float(w.account[-1] - ref.account[-1]), "events": causes}


# ---------------------------------------------------------------- 驗證

def first_breaker_index(w: WalkResult) -> int | None:
    for e in w.events:
        if e["kind"] == "breaker":
            return w.dates.index(e["date"])
    return None


def blocked_transfer_inject(w: WalkResult) -> dict:
    """V-d：有管制那次被擋／取消的年度轉帳 {觸發日: 不做的那天}。"""
    return {a["trigger"]: a["date"] for a in w.annual if a["status"] in ("skipped", "cancelled_after_postpone")}


def v_d(setup: Setup, targets, controlled: WalkResult) -> dict:
    """被擋／取消清單注入無管制引擎，第一次熔斷前逐日各份市值完全相同（全期沒熔斷就全期）。"""
    cfg = controlled.cfg
    free = run_walk(setup, targets, WalkCfg(q=cfg.q, controlled=False, inject=blocked_transfer_inject(controlled),
                                            name="inject"))
    k = first_breaker_index(controlled)
    end = len(controlled.dates) if k is None else k + 1
    same = all(controlled.sleeve_values[j] == free.sleeve_values[j] for j in range(end))
    return {"pass": bool(same), "compared_days": end, "first_breaker": None if k is None else controlled.dates[k]}


def v_f(w: WalkResult, s_ref: float = S_REF) -> dict:
    out = {"1_account_sum": w.checks["account_sum"],
           "unit_nav_matches_policy": w.checks["unit_nav_quant"] and w.checks["unit_nav_long"],
           "2_transfer_day_nav": transfer_day_check(w),
           "3_D_le_S": all((x["D"] <= s_ref + 1e-12) for x in w.d_changes),
           "4_alloc_stress": not w.checks["alloc_stress"]["bad"],
           "4_alloc_stress_days": w.checks["alloc_stress"]["ok"], "stress_daily": w.stress_daily,
           "idle_0050_days": w.idle_0050_days}
    out["pass"] = all(out[k] if not isinstance(out[k], dict) else out[k].get("pass", True)
                      for k in ("1_account_sum", "unit_nav_matches_policy", "2_transfer_day_nav", "3_D_le_S",
                                "4_alloc_stress"))
    return out


def transfer_day_check(w: WalkResult) -> dict:
    """V-f(2) 獨立檢查（不用 unit_nav）：轉帳日單位淨值報酬
    ＝(1＋轉帳前持股前收→開盤報酬，含開盤成交成本)×(1＋轉帳後開盤→收盤報酬，含當天轉帳成交成本)−1，誤差 < 1bp。
    這裡從年度轉帳紀錄的轉帳前、後開盤市值和成交成本直接算，和 NavTracker 無關。"""
    errs = w.checks.get("transfer_days", [])
    return {"pass": all(abs(e["err"]) < 1e-4 for e in errs), "days": len(errs),
            "max_abs_err": max((abs(e["err"]) for e in errs), default=0.0)}


def v_g(main: WalkResult, x: WalkResult) -> dict:
    """X 跑到第一個「和主跑不同的決定」（年度轉帳開關結果不同、或 H 觸發）前逐日相同。"""
    first_h = next((x.dates.index(t["date"]) for t in x.triggers if t["line"] == "H"), None)
    am = {a["trigger"]: (a["status"], a["date"]) for a in main.annual}
    ax = {a["trigger"]: (a["status"], a["date"]) for a in x.annual}
    diff_days = [x.dates.index(min(am.get(k, ("", "9999"))[1], ax.get(k, ("", "9999"))[1]))
                 for k in set(am) | set(ax) if am.get(k) != ax.get(k)]
    cands = ([first_h + 1] if first_h is not None else []) + diff_days
    end = min(cands) if cands else len(x.dates)
    same = all(main.sleeve_values[j] == x.sleeve_values[j] for j in range(end))
    return {"pass": bool(same), "compared_days": end, "first_h": None if first_h is None else x.dates[first_h]}


def monotonic_explain(xs: dict) -> dict:
    """X 越小首次 H 觸發不晚；不成立時逐筆列出（不直接判 fail）。"""
    firsts = {k: next((t["date"] for t in w.triggers if t["line"] == "H" and t["kind"] == "first"), None)
              for k, w in xs.items()}
    keys = sorted(firsts)
    bad = []
    for a, b in zip(keys, keys[1:]):
        fa, fb = firsts[a], firsts[b]
        if fb is not None and (fa is None or fa > fb):
            bad.append({"smaller_X": a, "larger_X": b, "first_h_smaller": fa, "first_h_larger": fb,
                        "explain": "要逐筆解釋：警戒線、被擋補錢、零股、最低手續費造成的路徑差"})
    return {"first_h": firsts, "violations": bad, "monotonic": not bad}


# ---------------------------------------------------------------- 使用者版（4.1，從 JSON 機械產生）

def user_table(out: dict) -> str:
    """固定欄位，不依結果增減；不放期末值、Q7 期末差額、任何報酬率。依風險由小到大 A、B、C。"""
    lines = ["| 項目 | 方案 | 主跑 | 逐年 D 版 |", "|---|---|---|---|"]

    def cell(r, key):
        if r is None:
            return "—"
        return key(r)

    for plan in ("A", "B", "C"):
        p = out["plans"].get(plan, {})
        m, y = p.get("main"), p.get("yearly_d")
        if plan == "A":
            lines.append(f"| 6 最大跌幅（帳戶每 100 萬，萬元）全期 | A | {m['Q4']['account']['all']['wan_display']} | — |")
            lines.append(f"| 6 最大跌幅 這一波 | A | {m['Q4']['account']['this_wave']['wan_display']} | — |")
            continue
        rows = [
            ("1 量化線 D（萬元）", lambda r: _d_text(r)),
            ("2 D 碰到幾次", lambda r: _touch_text(r)),
            ("3 全期離 D 最近", lambda r: _closest_text(r)),
            ("4 警戒", lambda r: _alert_text(r)),
            ("5 年度轉帳被擋／延後後取消", lambda r: _annual_text(r)),
            ("6 最大跌幅（每 100 萬長期／每 100 萬量化／每 100 萬帳戶，萬元，全期）", lambda r: _dd_text(r, "all")),
            ("6 最大跌幅（同上，這一波）", lambda r: _dd_text(r, "this_wave")),
            ("7 量化占比（月底）最小～最大", lambda r: f"{r['Q6']['min'] * 100:.1f}%～{r['Q6']['max'] * 100:.1f}%"),
            ("8 成交筆數／熔斷造成／成本元",
             lambda r: f"{r['Q5']['trades']}／{r['Q5']['breaker_trades']}／{round(r['Q5']['cost_yuan']):,}"),
            ("9 和不分兩份比（同比例／50/50）最大跌幅差、這一波差", lambda r: _diff_text(r)),
        ]
        for name, fn in rows:
            lines.append(f"| {name} | {plan} | {cell(m, fn)} | {cell(y, fn)} |")
    lines.append("")
    lines.append("附文：" + out["fixed_text"]["q1_main"])
    lines.append("附文：" + out["fixed_text"]["yearly_bound"])
    for k in ("1", "2", "3", "5"):
        lines.append(f"限制 {k}：" + out["limits"][k])
    return "\n".join(lines) + "\n"


def _d_text(r):
    """量化線 D 用「量化每 100 萬」：D × 100 萬（萬元）。
    主跑：固定 D 一個值。逐年 D 版：照登記固定列 USER_D_YEARS 每一年（不依結果增減），
    生效日欄＝實際日期／「延後至 日期」／「期內未生效」；那年沒有 D_y 值就是「—」。"""
    q1 = r["Q1"]
    if q1.get("D_fixed") is not None:
        return f"{q1['D_fixed'] * 100:.1f}"
    by = {x["year"]: x for x in q1.get("D_years", [])}
    out = []
    for y in USER_D_YEARS:
        x = by.get(y)
        if x is None:
            out.append(f"{y}：—")
            continue
        when = {"on_time": x["effective"], "delayed": f"延後至 {x['effective']}"}.get(x["status"], "期內未生效")
        out.append(f"{y}：{x['D'] * 100:.1f}（{when}）")
    return "；".join(out)


def _touch_text(r):
    eps = [e for e in r["Q1"]["episodes"] if e["line"] == "D"]
    if not eps:
        return "0 次"
    return f"{len(eps)} 次：" + "；".join(f"{e['trigger']}→{e['recover'] or '未恢復'}（{e['trading_days_out']} 交易日）"
                                         for e in eps)


def _closest_text(r):
    c = r["Q1"]["closest_to_D"]
    return "—" if c is None else f"{c['gap_pp']:.1f} 個百分點（{c['date']}）"


def _alert_text(r):
    a = r["Q2"]
    lo = a["longest"]
    s = f"{a['count']} 段、{a['alert_share'] * 100:.1f}% 天數"
    return s + (f"、最長 {lo['start']}～{lo['end']}" if lo else "")


def _annual_text(r):
    bad = [a for a in r["Q3"] if a["status"] in ("skipped", "cancelled_after_postpone")]
    return "無" if not bad else "；".join(f"{a['trigger'][:4]}：{a['why']}" for a in bad)


def _dd_text(r, k):
    q4 = r["Q4"]
    parts = [q4.get("long_unit_nav", {}).get(k), q4.get("quant_unit_nav", {}).get(k), q4["account"][k]]
    return "／".join("—" if x is None else f"{x['wan_display']}" for x in parts)


def _diff_text(r):
    a, b = r["Q7"]["same_w"], r["Q7"]["fifty"]
    return (f"{a['max_drawdown_diff'] * 100:+.1f}、{a['this_wave_diff'] * 100:+.1f}／"
            f"{b['max_drawdown_diff'] * 100:+.1f}、{b['this_wave_diff'] * 100:+.1f}")


def review_table(out: dict) -> str:
    """審查者用中文表（每 100 萬、萬元、0.1 萬，含期末值）。只給審查者，不給使用者。"""
    lines = ["| 方案 | 版本 | 帳戶最大跌幅 | 這一波 | 量化單位淨值最大跌幅 | 碰 D | 碰 H | 警戒段 | 成交 | 熔斷成交 | 成本元 | 期末（萬） |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for plan, p in out["plans"].items():
        for k, r in p.items():
            q4 = r["Q4"]
            qn = q4.get("quant_unit_nav", {}).get("all")
            q1 = r.get("Q1", {})
            eps = q1.get("episodes", [])
            lines.append("| " + " | ".join([
                plan, k, f"{q4['account']['all']['wan_display']}", f"{q4['account']['this_wave']['wan_display']}",
                "—" if qn is None else f"{qn['wan_display']}",
                str(sum(1 for e in eps if e["line"] == "D")), str(sum(1 for e in eps if e["line"] == "H")),
                str(r.get("Q2", {}).get("count", "—")), str(r["Q5"]["trades"]), str(r["Q5"]["breaker_trades"]),
                f"{round(r['Q5']['cost_yuan']):,}", f"{r['end_value'] / 10_000:.1f}"]) + " |")
    differ = [f"{plan} {k} {part}" for plan, p in out["plans"].items() for k, r in p.items()
              for part, q4 in (("帳戶", r["Q4"]["account"]), ("量化", r["Q4"].get("quant_unit_nav")),
                               ("長期", r["Q4"].get("long_unit_nav"))) if q4 is not None
              and not q4["this_wave_r4_cummax_reviewer_only"]["same_as_this_wave"]]
    lines.append("")
    lines.append("「這一波」兩種算法（登記：區間最高點；r4 event_drops：全期累計最高點）不同的："
                 + ("、".join(differ) if differ else "無"))
    return "\n".join(lines) + "\n"


def bootstrap_cell(saved_r4: dict, H: float) -> dict:
    """使用者的線旁邊附 r4_risk 已存的 100% 規則拔靴尾端中最接近他那條線的一格（不新跑）。"""
    b = saved_r4["bootstrap"]["60"]["weights"]["100"]["drawdown"]
    cells = {0.30: "P_gt_30", 0.40: "P_gt_40", 0.50: "P_gt_50"}
    k = min(cells, key=lambda x: (abs(x - H), x))
    return {"cell": cells[k], "value": b[cells[k]], "line": H, "text": "歷史 0 次不代表不會碰到"}


def user_line_preflight(root: Path = ROOT) -> None:
    """第 7 節第 3 步命令列入口（還沒加）要先過這關：config/account_policy_answers.json 已 commit、沒有未 commit 的修改。"""
    rel = str(ANSWERS_PATH.relative_to(ROOT))
    if not (root / rel).exists():
        raise R4Abort(f"{rel} 還沒有：使用者答了第 2、3 題、存檔並 commit 之後才准另跑")
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", rel], capture_output=True,
                             text=True)
    dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", rel], capture_output=True,
                           text=True).stdout.strip()
    if tracked.returncode != 0 or dirty:
        raise R4Abort(f"{rel} 還沒 commit：不准另跑")


def user_line_runs(setup: Setup, targets, dsched: dict, H: float, dest: str, note_2015: str | None = None,
                   reg: dict | None = None) -> dict:
    """第 7 節第 3 步（使用者答了第 2、3 題、存檔並 commit 之後才准呼叫，見 user_line_preflight）：同登記、只換 H、dest，
    方案 B、C 的主跑和逐年 D 版各一次。
    dest="long"（N6）：判斷 9 的修正 1 小修正（unit_nav 相對容忍）兩位簽完、重新登記 blob 之前不准跑。
    note_2015：逐年 D 版加上 H 時 2015 會有警戒（alert_line(H, inf)＝0.5H），和限制 1「2015 全年沒有警戒」字面不一致；
    那句話已寫進登記 user_line_run.note_2015（登記修訂 1），這裡一律讀登記原文寫進輸出；呼叫時另給的話要和登記
    一字相同，否則不跑。reg 不給就讀登記檔並核 REG_SHA256。"""
    if dest not in ("cash", "long"):
        raise ValueError("dest 只有 cash／long")
    if dest == "long":
        raise WalkAbort("轉長期另跑要等修正 1 的小修正簽完、重新登記 blob")
    if reg is None:
        reg, reg_sha = load_registration()
        if reg_sha != REG_SHA256:
            raise R4Abort("登記檔 sha256 跟寫死的不同：不跑")
    registered = (reg.get("user_line_run", {}).get("note_2015") or "").strip()
    if not registered:
        raise ValueError("登記裡沒有逐年 D 版加 H 的 2015 那句話，不跑")
    if note_2015 is not None and note_2015.strip() != registered:
        raise ValueError("note_2015 跟登記 user_line_run.note_2015 不同，不跑")
    out = {"note_2015": registered}
    for plan, q in (("B", 0.3), ("C", 0.5)):
        out[plan] = {"main": run_walk(setup, targets, WalkCfg(q=q, H=H, dest=dest, name=f"{plan}_user_main")),
                     "yearly_d": run_walk(setup, targets, WalkCfg(q=q, H=H, dest=dest, d_schedule=dsched,
                                                                  name=f"{plan}_user_yearly"))}
    return out


# ---------------------------------------------------------------- 登記、雜湊、前置檢查

def load_registration(path: Path = REG_PATH) -> tuple[dict, str]:
    return json.loads(Path(path).read_text(encoding="utf-8")), file_sha256(path)


def git_blob(root: Path, rel: str) -> str:
    return subprocess.run(["git", "-C", str(root), "rev-parse", f"HEAD:{rel}"], capture_output=True, text=True,
                          check=True).stdout.strip()


def v_a(reg: dict, reg_sha: str, root: Path = ROOT) -> dict:
    """V-a：登記、r4_risk.json、r4 登記、全部 blob 相符（資料 sha256 在 load_data 核）。"""
    out = {"registration": reg_sha == REG_SHA256,
           "r4_risk_json": file_sha256(root / reg["r4_risk"]["file"]) == reg["r4_risk"]["sha256"],
           "r4_registration": file_sha256(root / reg["r4_risk"]["registration"]) == reg["r4_risk"]["registration_sha256"]}
    blobs = {**reg["amend1"]["blobs"], **reg["blobs_at_259c612"]}
    out["blobs"] = {k: git_blob(root, k) == v for k, v in blobs.items()}
    for k, v in reg["data"]["sha256"].items():
        out[f"data_{k}"] = file_sha256(root / reg["data"][f"{k}_csv"]) == v
    out["pass"] = all(v if not isinstance(v, dict) else all(v.values()) for v in out.values())
    return out


def check_outputs(after_failure: str | None = None) -> None:
    """輸出已存在就拒跑；有失敗紀錄（上次驗證沒過或中止）就要明示 --after-failure 原因才准重跑（審查建議 5）。"""
    existing = [p.name for p in (RESULT_PATH, SHA_PATH, X_PATH) if p.exists()]
    if existing:
        raise R4Abort(f"{existing} 已經存在：只能跑一次，拒絕執行（不覆寫）")
    if FAIL_PATH.exists() and not (after_failure or "").strip():
        raise R4Abort(f"{FAIL_PATH.name} 存在（上次驗證沒過或中止）：要重跑得帶 --after-failure 原因"
                      "（登記 freeze.rule：保留舊輸出、寫明原因、兩位同意，記入 known_biases）")
    if after_failure is not None and not FAIL_PATH.exists():
        raise R4Abort("沒有失敗紀錄，不能帶 --after-failure")


def preflight(root: Path = ROOT, after_failure: str | None = None) -> tuple[dict, str, dict, dict]:
    check_outputs(after_failure)
    reg, reg_sha = load_registration()
    if reg_sha != REG_SHA256:
        raise R4Abort(f"登記檔 sha256 {reg_sha[:12]}… 跟寫死的 {REG_SHA256[:12]}… 不同：不跑")
    va = v_a(reg, reg_sha, root)
    if not va["pass"]:
        raise R4Abort(f"V-a 沒過：{[k for k, v in va.items() if v is False]}")
    return reg, reg_sha, r4.program_state(root), va


# ---------------------------------------------------------------- 真資料上的無管制核對（V-b、V-c、V-c2、V-c3）

def uncontrolled_checks(setup: Setup, targets, r4reg: dict, saved: dict, panel, us_ret: dict) -> dict:
    """只回傳 pass/fail 和不同的欄位路徑，不回傳任何數字。"""
    out = {}
    runs = {}
    for key, q in (("0", 0.0), ("30", 0.3), ("50", 0.5), ("100", 1.0)):
        w = run_walk(setup, targets, WalkCfg(q=q, controlled=False, name=f"uncontrolled_{key}"))
        runs[key] = w
        bad = diff_keys(r4_actual_entry(w, r4reg, panel, us_ret), saved["actual"][key])
        out[{"0": "V-b", "30": "V-c_B", "50": "V-c_C", "100": "V-c2"}[key]] = {"pass": not bad, "diff_paths": bad}
    w1 = runs["100"]
    curve = pd.Series(w1.account, index=w1.dates)
    nav_eq = all(abs(a * setup.capital - b) <= 1e-9 * b for a, b in zip(w1.quant_nav, curve))
    out["V-c2"]["unit_nav_equals_value"] = nav_eq
    out["V-c2"]["pass"] = out["V-c2"]["pass"] and nav_eq
    for key in ("30", "50"):
        ref = r4.run_accounts(setup, targets, float(key) / 100, "annual")
        mine = runs[key].sleeve_equity_r4
        same = len(ref.sleeve_equity) == len(mine) and all(np.array_equal(a, b) for a, b in zip(ref.sleeve_equity, mine))
        out[f"V-c3_{'B' if key == '30' else 'C'}"] = {"pass": bool(same)}
    out["pass"] = all(v["pass"] for v in out.values())
    return out, runs


# ---------------------------------------------------------------- 主程式

def compute(reg: dict, reg_sha: str, setup: Setup, targets, r4reg: dict, saved: dict, panel, us_ret: dict,
            stage: dict | None = None) -> tuple[int, dict, dict]:
    """stage["now"]：現在在哪一步（主跑／逐年 D／X／驗證名稱）。中止時 main 只印這個，不印例外訊息（結果隔離）。
    步驟名稱不帶 X 值、日期或任何數字。"""
    stage = {} if stage is None else stage

    def at(name: str) -> None:
        stage["now"] = name

    validation = {}
    at("無管制核對（V-b～V-c3）")
    unc, runs = uncontrolled_checks(setup, targets, r4reg, saved, panel, us_ret)
    validation["uncontrolled"] = unc
    if not unc["pass"]:
        return 1, {"validation": validation}, {}
    at("逐年 D")
    dsched = yearly_d(pd.Series(runs["100"].account, index=runs["100"].dates))
    if not all(v <= S_REF + 1e-12 for v in dsched.values()):
        validation["V-f3"] = False
        return 1, {"validation": validation}, {}
    plans = {}
    x_arch = {}
    for plan, pq in (("A", 0.0), ("B", 0.3), ("C", 0.5)):
        res = {}
        at(f"主跑 {plan}")
        main = run_walk(setup, targets, WalkCfg(q=pq, controlled=True, name=f"{plan}_main"))
        variants = {"main": main}
        if 0 < pq < 1:
            at(f"逐年 D 版 {plan}")
            variants["yearly_d"] = run_walk(setup, targets, WalkCfg(q=pq, controlled=True, d_schedule=dsched,
                                                                     name=f"{plan}_yearly_d"))
        same_w = runs["0" if pq == 0 else ("30" if pq == 0.3 else "50")]
        fifty = runs["50"]
        for k, w in variants.items():
            ver = "主跑" if k == "main" else "逐年 D 版"
            at(f"報表 {plan} {ver}")
            rep = walk_report(w, reg, plan)
            rep["Q7"] = {"same_w": diff_vs(w, same_w, reg), "fifty": diff_vs(w, fifty, reg)}
            res[k] = rep
            at(f"V-f {plan} {ver}")
            vf = v_f(w)
            validation[f"V-f_{plan}_{k}"] = vf
            if 0 < pq < 1:
                vname = "V-d" if plan == "C" else "V-e"
                at(f"{vname} {plan} {ver}")
                validation[f"{vname}_{k}"] = v_d(setup, targets, w)
        plans[plan] = res
        if 0 < pq < 1:
            xs = {}
            for xv in reg["x_lines"]["values"]:
                at(f"X {plan}")
                xw = run_walk(setup, targets, WalkCfg(q=pq, controlled=True, H=xv, dest="cash",
                                                      name=f"{plan}_x{int(round(xv * 100))}"))
                xs[int(round(xv * 100))] = xw
                at(f"V-g {plan}")
                validation[f"V-g_{plan}_x{int(round(xv * 100))}"] = {"pass": v_g(main, xw)["pass"]}
            at(f"X 封存報表 {plan}")
            x_arch[plan] = {str(k): {**walk_report(w, reg, plan), "diff_vs_main": diff_vs(w, main, reg),
                                     "v_g": v_g(main, w)} for k, w in xs.items()}
            x_arch[plan]["monotonic"] = monotonic_explain(xs)
    at("彙整")
    flat = [v["pass"] for k, v in validation.items() if isinstance(v, dict) and "pass" in v]
    out = {"plans": plans, "validation": validation, "yearly_D": dsched,
           "fixed_text": reg["fixed_text"], "limits": reg["limits"]}
    return (0 if all(flat) else 1), out, x_arch


def dump(obj) -> str:
    return json.dumps(r4._json_safe(obj), ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _record_failure(entry: dict) -> None:
    """失敗紀錄：只有 validation pass/fail 或中止在哪一步，不含任何演練數字（時間只記寫入時間）。逐次累加。"""
    old = json.loads(FAIL_PATH.read_text(encoding="utf-8")) if FAIL_PATH.exists() else []
    FAIL_PATH.write_text(json.dumps(old + [{"at": _now(), **entry}], ensure_ascii=False, indent=1) + "\n",
                         encoding="utf-8")


def _seal_abort(where: str, exc: BaseException) -> bool:
    """中止的完整訊息寫進封存檔（不印、不進回報）；失敗紀錄只記步驟。寫不進去就回 False（也不印訊息）。"""
    import traceback
    try:
        text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        with ABORT_PATH.open("a", encoding="utf-8") as f:
            f.write(f"=== {_now()} 中止：{where}\n{text}\n")
        _record_failure({"kind": "abort", "stage": where})
        return True
    except BaseException:  # noqa: BLE001 — 這裡也不能把例外訊息印出來
        return False


def _load_inputs(reg: dict) -> tuple:
    r4reg, _r4sha = r4.load_registration()
    data = r4.load_data(r4reg)
    rule = r4.load_rule()
    if rule_id(rule.to_dict()) != reg["rule"]["rule_id"]:
        raise R4Abort("rule_id 不符")
    dates = [str(d) for d in data.panel.dates]
    setup = r4.actual_setup(r4reg, data, r4.actual_limits(dates))
    t = target_assets(rule, data.panel.market)
    t.index = pd.Index(dates)
    saved = json.loads((ROOT / reg["r4_risk"]["file"]).read_text(encoding="utf-8"))
    us_ret = {s: r4.us_overnight(dates, data.us, s) for s in r4reg["gaps"]["us"]}
    return r4reg, data, setup, t, saved, us_ret


def _run(stage: dict, after_failure: str | None) -> int:
    stage["now"] = "前置檢查"
    try:
        reg, reg_sha, program, va = preflight(after_failure=after_failure)
    except (R4Abort, subprocess.CalledProcessError) as e:
        print(f"中止：前置檢查：{e}")  # 還沒碰任何結果（輸出已存在、sha、blob、未 commit 的修改）
        return 2
    stage["now"] = "載入資料"
    r4reg, data, setup, t, saved, us_ret = _load_inputs(reg)
    code, out, x_arch = compute(reg, reg_sha, setup, t, r4reg, saved, data.panel, us_ret, stage=stage)
    status = {k: (v.get("pass") if isinstance(v, dict) else v) for k, v in out["validation"].items()}
    if code != 0:
        stage["now"] = "寫失敗紀錄"
        _record_failure({"kind": "validation", "validation": r4._json_safe(status)})
        print("驗證沒過，中止（不寫結果；失敗紀錄只有 pass/fail）：")
        print(json.dumps(r4._json_safe(status), ensure_ascii=False))
        return code
    stage["now"] = "寫檔"
    x_text = dump(x_arch)
    top = {"registration_sha": reg_sha, "data_sha256": data.sha, "blobs": va["blobs"],
           "r4_risk_sha256": reg["r4_risk"]["sha256"], "trials_added": reg["trials"]["trials_added"],
           "program": program, "x_archive_sha256": hashlib.sha256(x_text.encode("utf-8")).hexdigest(),
           "validation_a": va, **out}
    if after_failure is not None:
        prev = json.loads(FAIL_PATH.read_text(encoding="utf-8"))
        top["rerun"] = {"reason": after_failure.strip(),
                        "previous_attempts": [{k: v for k, v in x.items() if k != "at"} for x in prev]}
        top["known_biases"] = ["這次是驗證沒過或中止之後的重跑（登記 freeze.rule：兩位同意）；原因見 rerun.reason，"
                               "之前每次嘗試的 pass/fail、中止步驟見 rerun.previous_attempts"]
    stage["now"] = "使用者表"
    top["user_table"] = user_table(top)
    top["review_table"] = review_table(top)
    stage["now"] = "寫檔"
    X_PATH.write_text(x_text, encoding="utf-8")
    RESULT_PATH.write_text(dump(top), encoding="utf-8")
    SHA_PATH.write_text(file_sha256(RESULT_PATH) + "\n", encoding="utf-8")
    META_PATH.write_text(json.dumps({"run_at": _now()}) + "\n", encoding="utf-8")
    print("寫好 r5_b_replay.json、.sha256、r5_b_replay_x.json、meta；回報只能有 validation pass/fail 和雜湊：")
    print(json.dumps(r4._json_safe(status), ensure_ascii=False))
    print(file_sha256(RESULT_PATH))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="第五輪 B 演練（只能跑一次）")
    ap.add_argument("--after-failure", metavar="原因", default=None,
                    help="上次驗證沒過或中止之後重跑（要兩位同意；寫進結果的 rerun 和 known_biases）")
    args = ap.parse_args(argv)
    stage = {"now": "開始"}
    try:
        return _run(stage, args.after_failure)
    except BaseException as e:  # noqa: BLE001 — 必改 2：任何例外都只印「中止：哪一步」，完整訊息封存
        if isinstance(e, SystemExit):
            raise
        sealed = _seal_abort(stage["now"], e)
        print(f"中止：{stage['now']}" + ("" if sealed else "（封存檔寫不進去）"))
        return 3


if __name__ == "__main__":
    sys.exit(main())
