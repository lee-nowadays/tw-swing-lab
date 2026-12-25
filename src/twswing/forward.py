"""第六輪：模擬實驗前瞻監控（E9 晉升、E10 降級）的純函式。

規格：docs/r6/spec-v3.md（主規格）＋docs/r6/spec-v3-addendum.md（A-review3 的 M1～M3）＋docs/r6/A-review3.md。
這個檔案是 `judge_lock`（判定程式本身）。

規則（寫死在設計裡，不是參數）：
- 只做計算，不讀資料庫、不連網、不 import sqlalchemy、web.*；git 讀取、資料下載、網站接線在 web/forward_io.py（1 月）。
- 每個判定門檻都從參數或登記檔 `reg` 讀，這裡沒有任何門檻預設值；`reg` 缺欄位就直接報錯。
- 回測分布、作業特性只准用截止日（T0）以前的資料；餵進截止日之後的日期一律 `LookAheadError`。
- 判定只報告，不改 status.py；狀態改變等使用者原話同意。
- 日期一律用 ISO 字串 'YYYY-MM-DD'；淨值用 pandas Series（index 是日期字串）。
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd


# ================================================================ 例外


class ForwardError(Exception):
    """前瞻監控的一般錯誤。"""


class LookAheadError(ForwardError):
    """拿到截止日（T0）之後的資料：回測分布、作業特性一律拒收。"""


class RegistrationError(ForwardError):
    """登記檔和 r6_reg.sha256 對不上、或凍結順序不對：拒絕執行。"""


class DataMissing(ForwardError):
    """算某個數需要的資料缺了（不是 0，也不是無值）。"""


# ================================================================ 寫死的規則表（規格條文，不是門檻）

# 4.2 只准改嚴的方向表：up＝新值只能 ≥ 舊值；down＝只能 ≤ 舊值。表外的門檻一律不准改。
# 內建、唯讀（MappingProxyType）：amendment_ok 只用這張，呼叫端不能傳表、也不能在執行期改它（A-codereview1 M-g）。
DIRECTION_TABLE: Mapping[str, str] = MappingProxyType({
    "c3_min_trades": "up",
    "c5_min_pf": "up",
    "c6_mult": "up",
    "c4_tol": "down",
    "dd_mult": "down",
    "pf_min": "up",
    "min_trades": "down",
    "lag_pp": "down",
    "lag_months": "down",
    "live_ratio": "up",
    "live_streak": "up",
})

# 4.2 唯一例外：從 null 填一次（4.3 凍結順序）
FILL_ONCE_PATHS: tuple[tuple[str, ...], ...] = (
    ("distribution", "dist_sha"),
    ("oc", "oc_sha"),
    ("r_lock", "ref_ledger_sha"),
)

# 4.3：步驟 2 的 commit（含祖先）樹裡不得出現的前瞻結果檔
FORWARD_RESULT_PATHS: tuple[str, ...] = ("results/forward_status.json", "results/forward_events.jsonl")

# 2.1 ledger_sha 正規化：金額到 0.01、價格到 1e-4、股數整數（規格寫死的格式，不是判定門檻）
MONEY_FIELDS = frozenset({"equity", "flow", "cash", "fee", "amount", "pnl", "dividend", "value", "tax"})
PRICE_FIELDS = frozenset({"sim_price", "data_open", "official_open", "price", "close", "open"})
SHARE_FIELDS = frozenset({"shares", "n_pos", "board_shares", "odd_shares"})
# 2.4 每天的比率欄位（單位淨值、高點、跌幅、曝險、基準淨值、累計超額）和每筆成交的 slip_model、d_exec、gap 到 1e-8
# （A-codereview1 M-e、A-codereview2 L-a；規格 2.1 補句待分析師簽）
RATIO_FIELDS = frozenset({"unit_nav", "peak", "dd", "exposure", "slip_model", "d_exec", "gap"})
RATIO_PREFIXES = ("bench_nav", "excess_cum")  # bench_nav[0050]、excess_cum:comp 這類每個基準一欄
_Q_MONEY, _Q_PRICE, _Q_RATIO, _Q_SHARE = Decimal("0.01"), Decimal("0.0001"), Decimal("1E-8"), Decimal("1")

# 2.2＋M2：這種原因造成的對帳差異不得列為「已知原因」排除（登記檔的白名單裡也不准出現）
NON_EXCLUDABLE_CAUSES = frozenset({"engine_unfixed"})
# 2.2 寫死的三種已知原因（除權息資料晚到、資料源差異、改本金）：登記檔的白名單只能是它的子集（M-d）
SPEC_KNOWN_CAUSES = frozenset({"dividend_late", "data_source", "capital_change"})

# status.py 的四種狀態（STATUS_NAMES）；proposed_status 只能是其中之一或 None（A-codereview1 L1）
STATUS_VALUES = ("live", "paper", "benchmark", "removed")

E9_STATES = ("pass", "undetermined", "fail")  # 由寬到嚴
E10_STATES = ("ok", "triggered")


# ================================================================ 資料型別


@dataclass(frozen=True)
class Window:
    """一個實驗的前瞻窗：start＝T0 收盤（現金），end＝T_end（休市取之前最後交易日）。
    days 含 start 和 end；第一次可成交＝first_fill。"""

    exp_id: str
    market: str
    start: str
    end: str
    first_fill: str | None
    days: tuple[str, ...]

    @property
    def n_days(self) -> int:
        """窗內交易日數（不含 T0 那天）。"""
        return len(self.days) - 1

    def progress(self, asof: str) -> tuple[int, int]:
        """(已跑交易日數, 還剩交易日數)。"""
        done = sum(1 for d in self.days[1:] if d <= asof)
        return done, self.n_days - done


@dataclass(frozen=True)
class DdLine:
    limit: float  # 負數；dd < limit（嚴格更深）才觸發
    impossible: bool  # limit ≤ −100% → 數學上不會觸發


@dataclass(frozen=True)
class RoundTrip:
    """一筆交易：部位 0→>0→0（加碼、減碼併入同一筆）。pnl 含手續費、稅、滑價、窗內股利。"""

    sid: str
    entry_date: str
    exit_date: str | None  # 窗內賣光的日子；None＝窗末還沒賣完（open_at_end）
    cost: float  # 成本：窗內買進金額（含費用）；held_at_start 用窗開始收盤價估
    pnl: float
    closed: bool  # 賣出成交日在窗內 → 計入筆數
    held_at_start: bool
    open_at_end: bool

    @property
    def ret(self) -> float:
        return self.pnl / self.cost if self.cost > 0 else float("nan")


@dataclass(frozen=True)
class PfCheck:
    start: str
    asof: str
    n_closed: int
    min_trades: int
    judged: bool  # 已平倉 ≥ min_trades 才判
    pf: float | None
    triggered: bool


@dataclass(frozen=True)
class LagCheck:
    rows: tuple[dict, ...]  # 每個月底：excess_cum、streak、excess_roll
    a_streak: int  # 最後一個月底的連續月數
    a_first: str | None  # (a) 第一次觸發的月底
    b_first: str | None  # (b) 第一次觸發的月底
    b_last: float | None  # 最後一個月底的 excess_roll（無值 → None）

    @property
    def triggered(self) -> bool:
        return self.a_first is not None or self.b_first is not None


@dataclass(frozen=True)
class ExecCheck:
    state: str  # pass | fail | unverified
    n: int  # 整股成交筆數
    n_v: int  # 其中有第二來源開盤價（已驗）
    mean_d: float | None
    mean_abs_d: float | None
    ci: tuple[float, float] | None
    odd_lot: int
    odd_lot_unverified: int
    reason: str
    # 這次檢查用的參數（S1：e9_verdict 用登記檔的值重算並逐欄核對，呼叫端不能換）
    tol: float | None = None
    rule: str | None = None
    ci_level: float | None = None
    is_new: bool | None = None
    source_verifiable: bool | None = None


@dataclass(frozen=True)
class C2Result:
    state: str  # same | two_versions | broken

    @property
    def same_ledger(self) -> bool:
        return self.state == "same"


@dataclass(frozen=True)
class LiveRun:
    l0: str | None
    eligible_days: int
    live_days: int
    backfilled_days: int
    ratio: float | None
    streak: int
    met: bool


@dataclass(frozen=True)
class ReconCheck:
    mismatches: tuple[dict, ...]
    excluded: tuple[dict, ...]
    events: tuple[dict, ...]

    @property
    def unresolved_dates(self) -> frozenset[str]:
        return frozenset(m["date"] for m in self.mismatches)


@dataclass(frozen=True)
class Trigger:
    kind: str  # dd | pf12 | lag_a | lag_b
    date: str
    value: float | None
    limit: float | None
    bench: str | None = None
    detail: str = ""


@dataclass(frozen=True)
class E10Result:
    triggers: tuple[Trigger, ...]
    checks: dict  # 給網站的距離：dd、pf12、lag_a、lag_b

    @property
    def state(self) -> str:
        return "triggered" if self.triggers else "ok"


@dataclass(frozen=True)
class Verdict:
    state: str  # pending | pass | fail | undetermined
    checks: dict = field(default_factory=dict)  # 每條：applies、required、pass、value、limit
    reasons: tuple[str, ...] = ()
    final: bool = False  # 期滿且不再等資料
    notes: tuple[str, ...] = ()
    exec: ExecCheck | None = None  # e9_verdict 用登記檔參數自己算的 C4（S1）
    dropped: dict = field(default_factory=dict)  # 窗外丟掉的資料（S2）：fills、e10_triggers 各幾筆、哪幾天

    @property
    def reason(self) -> str:
        return "；".join(self.reasons)


# ================================================================ 小工具


def _need(d: Mapping, key: str, what: str):
    """讀登記檔欄位；沒有就報錯（這裡沒有預設值）。"""
    if key not in d or d[key] is None:
        raise RegistrationError(f"登記檔缺 {what}.{key}")
    return d[key]


class _Req(dict):
    """登記檔的一段：讀不到的 key 一律 RegistrationError（沒有預設值）。"""

    def __init__(self, what: str, d: Mapping):
        super().__init__(d)
        self.what = what

    def __getitem__(self, k):
        if k not in self or dict.__getitem__(self, k) is None:
            raise RegistrationError(f"登記檔缺 {self.what}.{k}")
        return dict.__getitem__(self, k)


def _sec(reg: Mapping, name: str) -> _Req:
    return _Req(name, _need(reg, name, "reg"))


def _ym(d: str) -> str:
    return d[:7]


def _shift_ym(ym: str, k: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    m0 = m - 1 + k
    return f"{y + m0 // 12:04d}-{m0 % 12 + 1:02d}"


def month_ends(calendar: Iterable[str]) -> list[str]:
    """日曆中每個月的最後一個交易日。"""
    last: dict[str, str] = {}
    for d in sorted(calendar):
        last[_ym(d)] = d
    return sorted(last.values())


def _month_shift(m: str, k: int, month_end_list: Sequence[str], floor: str | None) -> str | None:
    """m 往前（k>0）或往後（k<0）第 k 個月的月底收盤日。
    floor 有值且那個月在 floor 之前 → None（不判）；在 floor 之後卻查不到 → 資料缺，報錯。"""
    target = _shift_ym(_ym(m), -k)
    if floor is not None and target < _ym(floor):
        return None
    hit = [x for x in month_end_list if _ym(x) == target]
    if not hit:
        raise DataMissing(f"查不到 {target} 的月底（{m} 往前 {k} 個月）")
    me = hit[-1]
    if floor is not None and me < floor:
        return None
    return me


def assert_through(dates: Iterable, cutoff: str, what: str) -> None:
    """dates 裡只要有一天晚於 cutoff 就拒收（防偷看未來）。"""
    bad = sorted(str(d) for d in dates if d is not None and str(d) > cutoff)
    if bad:
        raise LookAheadError(f"{what} 有截止日 {cutoff} 之後的資料（{bad[0]} 起共 {len(bad)} 筆），拒收")


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()


def _parse_ts(s: str) -> datetime:
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ForwardError(f"時間 {s} 沒有時區，無法比先後")
    return t


def _series(x, what: str) -> pd.Series:
    if not isinstance(x, pd.Series):
        raise ForwardError(f"{what} 要是 pandas Series")
    s = x.copy()
    s.index = [str(i)[:10] for i in s.index]
    return s.sort_index()


# ================================================================ 1～3：期間、淨值、跌幅、年化、百分位


def window(exp_id: str, reg: Mapping, calendar: Iterable[str]) -> Window:
    """3.0：T0 收盤起、T_end 收盤止；T_end 休市取之前最後交易日。T0、T_end 都從登記檔讀（D1 決定 6 或 12 個月）。"""
    exp = _need(_need(reg, "experiments", "reg"), exp_id, "experiments")
    t0 = _need(exp, "t0", exp_id)
    t_end = _need(exp, "t_end", exp_id)
    market = _need(exp, "market", exp_id)
    cal = sorted(set(str(d) for d in calendar))
    if t0 not in cal:
        raise ForwardError(f"{exp_id} 的 T0 {t0} 不是交易日")
    if not cal or cal[-1] < t_end:
        raise DataMissing(f"日曆只到 {cal[-1] if cal else '無'}，判斷不了 {t_end} 是不是交易日")
    end = max(d for d in cal if d <= t_end)
    days = tuple(d for d in cal if t0 <= d <= end)
    return Window(exp_id, market, t0, end, days[1] if len(days) > 1 else None, days)


def unit_nav(equity: pd.Series, flow: pd.Series) -> pd.Series:
    """時間加權單位淨值（第一天＝1.0）。flow＝當天收盤時轉入（＋）轉出（−），已含在當天 equity 裡。"""
    eq = _series(equity, "equity")
    fl = _series(flow, "flow").reindex(eq.index).fillna(0.0)
    out = [1.0]
    for i in range(1, len(eq)):
        prev = float(eq.iloc[i - 1])
        if not prev > 0:
            raise ForwardError(f"{eq.index[i - 1]} 淨值 ≤ 0，單位淨值算不下去")
        out.append(out[-1] * (float(eq.iloc[i]) - float(fl.iloc[i])) / prev)
    return pd.Series(out, index=eq.index, dtype=float)


def drawdown(nav: pd.Series) -> tuple[pd.Series, float]:
    """收盤跌幅序列（unit_nav/peak − 1）和最大跌幅（負數或 0）。"""
    s = _series(nav, "nav").astype(float)
    dd = s / s.cummax() - 1
    return dd, float(dd.min()) if len(dd) else 0.0


def dd_line(mdd_bt: float, mult: float) -> DdLine:
    """3.4：線＝−mult×|MDD_bt|；線 ≤ −100% → 標「不可能觸發」。"""
    if mdd_bt is None or not math.isfinite(mdd_bt):
        raise ForwardError("回測最大跌幅缺值")
    limit = -mult * abs(mdd_bt)
    return DdLine(limit, limit <= -1.0)


def deepest_mdd(mdds: Mapping[str, float]) -> float:
    """3.1：同設定樣本內、兩種樣本外、全期取最深。"""
    vals = list(mdds.values())
    if not vals or any(v is None or not math.isfinite(v) or v > 0 for v in vals):
        raise ForwardError(f"最大跌幅要是 ≤ 0 的數：{mdds}")
    return float(min(vals))


def cagr(nav: pd.Series, start: str, end: str) -> float:
    """年化＝(期末/期初)^(1/年)−1，年＝日曆天÷365.25（U1）。"""
    s = _series(nav, "nav")
    if start not in s.index or end not in s.index:
        raise DataMissing(f"淨值缺 {start} 或 {end}")
    years = (date.fromisoformat(end) - date.fromisoformat(start)).days / 365.25
    if years <= 0:
        raise ForwardError("年化的期間要 > 0")
    a, b = float(s[start]), float(s[end])
    if not a > 0:
        raise ForwardError("期初淨值 ≤ 0")
    return (b / a) ** (1 / years) - 1 if b > 0 else -1.0


def percentile(xs: Sequence[float], q: float, method: str) -> float:
    """3.0：百分位（q、方法都從登記檔讀；規格是 q＝10、linear）。"""
    a = np.asarray(list(xs), dtype=float)
    if a.size == 0 or not np.all(np.isfinite(a)):
        raise ForwardError("百分位的樣本是空的或有非數值")
    return float(np.percentile(a, q, method=method))


# ================================================================ 4：交易、PF


def _fill_cash(f: Mapping) -> float:
    amt = float(f["shares"]) * float(f["price"])
    fee = float(f.get("fee", 0.0))
    if f["side"] == "buy":
        return -(amt + fee)
    if f["side"] == "sell":
        return amt - fee
    raise ForwardError(f"side 只能 buy／sell：{f['side']}")


def _mark(marks: Mapping, sid: str, d: str) -> float:
    try:
        v = marks[sid][d]
    except KeyError as exc:
        raise DataMissing(f"{sid} 缺 {d} 收盤價（估值用）") from exc
    if v is None or not math.isfinite(float(v)):
        raise DataMissing(f"{sid} {d} 收盤價無值")
    return float(v)


def round_trips(fills: Sequence[Mapping], divs: Sequence[Mapping], marks: Mapping, start: str, end: str,
                exit_cost: Callable[[str, float], float]) -> list[RoundTrip]:
    """窗 (start, end] 內的交易（U1 metrics.trade、open_at_end、held_at_start）。

    fills：{date, sid, side, shares, price, fee}，price＝成交價（含滑價），fee＝手續費＋稅；同日依輸入順序。
    divs：{date, sid, amount}，date＝除息日（那天前一天收盤有持有才歸這筆），amount＝稅後入帳現金。
    marks：{sid: {date: 收盤}}，用在窗開始已持有（成本＝start 收盤，不扣買進成本）和窗末未平倉（end 收盤當賣出）。
    exit_cost(sid, 市值)：窗末未平倉估值要扣的賣出成本（手續費、稅、滑價），金額照登記的成本。
    """
    order = sorted(range(len(fills)), key=lambda i: (str(fills[i]["date"]), i))
    episodes: list[dict] = []
    open_ep: dict[str, dict] = {}
    for i in order:
        f = fills[i]
        sid, sh = str(f["sid"]), int(f["shares"])
        if sh <= 0:
            raise ForwardError(f"股數要 > 0：{f}")
        ep = open_ep.get(sid)
        if f["side"] == "buy":
            if ep is None:
                ep = {"sid": sid, "open": str(f["date"]), "close": None, "fills": [], "pos": 0}
                open_ep[sid] = ep
                episodes.append(ep)
            ep["pos"] += sh
        else:
            if ep is None or ep["pos"] < sh:
                raise ForwardError(f"{sid} {f['date']} 賣超過持有")
            ep["pos"] -= sh
        ep["fills"].append((str(f["date"]), f["side"], sh, _fill_cash(f)))
        if ep["pos"] == 0:
            ep["close"] = str(f["date"])
            del open_ep[sid]

    out = []
    for ep in episodes:
        if ep["close"] is not None and ep["close"] <= start:
            continue
        if ep["open"] > end:
            continue
        sid = ep["sid"]
        held = ep["open"] <= start
        pos_start = sum(sh if side == "buy" else -sh for d, side, sh, _ in ep["fills"] if d <= start)
        inside = [x for x in ep["fills"] if start < x[0] <= end]
        pnl = sum(cf for *_, cf in inside)
        if held:
            cost = pos_start * _mark(marks, sid, start)
            pnl -= cost
        else:
            cost = -sum(cf for d, side, _, cf in inside if side == "buy")
        pos_end = pos_start + sum(sh if side == "buy" else -sh for _, side, sh, _ in inside)
        last = ep["close"] if (ep["close"] is not None and ep["close"] <= end) else None
        for dv in divs:
            dd_ = str(dv["date"])
            if str(dv["sid"]) == sid and start < dd_ <= end and ep["open"] < dd_ and (last is None or dd_ <= last):
                pnl += float(dv["amount"])
        oae = pos_end > 0
        if oae:
            value = pos_end * _mark(marks, sid, end)
            pnl += value - float(exit_cost(sid, value))
        out.append(RoundTrip(sid, ep["open"], last, float(cost), float(pnl), last is not None, held, oae))
    return out


def pf_value(pnls: Iterable[float]) -> float | None:
    """PF＝獲利總額÷|虧損總額|；無虧損且有獲利 → +∞；0 筆或全 0 → None（無值）。"""
    pnls = list(pnls)
    win = sum(p for p in pnls if p > 0)
    loss = -sum(p for p in pnls if p < 0)
    if loss > 0:
        return win / loss
    return math.inf if win > 0 else None


def profit_factor(rts: Sequence[RoundTrip]) -> float | None:
    """含 open_at_end 的 PF（筆數另數已平倉）。"""
    return pf_value(rt.pnl for rt in rts)


def n_closed(rts: Sequence[RoundTrip]) -> int:
    return sum(1 for rt in rts if rt.closed)


# ================================================================ 5：一半基準


def half_rule(cagr_s: float, cagr_b: float, rule: str, mult: float) -> bool:
    """「年化 ≥ 一半基準」。literal：CAGR_s ≥ mult×CAGR_b（照字面）；
    u1_ratio：基準 > 0 同上，基準 ≤ 0 → CAGR_s ≥ CAGR_b（不打折，U1 ratio_rule、D6）。"""
    for x, what in ((cagr_s, "策略"), (cagr_b, "基準")):
        if x is None or not math.isfinite(x):
            raise ForwardError(f"{what}年化缺值")
    if rule == "literal":
        return cagr_s >= mult * cagr_b
    if rule == "u1_ratio":
        return cagr_s >= mult * cagr_b if cagr_b > 0 else cagr_s >= cagr_b
    raise RegistrationError(f"不認得的一半規則：{rule}")


# ================================================================ 6：滾動 PF


def rolling_pf(fills, divs, marks, asof: str, t0: str, months: int, min_trades: int, pf_min: float,
               month_end_list: Sequence[str], exit_cost) -> PfCheck:
    """3.4：窗＝(max(T0, m−months 個月的月底), m]；含未平倉照 m 收盤估值；已平倉 < min_trades → 不判；
    否則 PF < pf_min → 觸發；PF 無值 → 不判觸發。"""
    back = _month_shift(asof, months, month_end_list, floor=t0)
    start = t0 if back is None else max(t0, back)
    rts = round_trips(fills, divs, marks, start, asof, exit_cost)
    n = n_closed(rts)
    pf = profit_factor(rts)
    judged = n >= min_trades
    return PfCheck(start, asof, n, min_trades, judged, pf, bool(judged and pf is not None and pf < pf_min))


# ================================================================ 7：落後


def excess_roll6(nav_s: pd.Series, nav_b: pd.Series, m: str, month_end_list: Sequence[str], months: int,
                 floor: str | None) -> float | None:
    """L-b：(nav_s(m)/nav_s(m₆)−1) − (nav_b(m)/nav_b(m₆)−1)，m₆＝m 往前 months 個月的月底收盤。
    用淨值比，不用月報酬相加。floor（模擬實驗＝T0）有值時 m₆ < floor → None（不判）。"""
    m6 = _month_shift(m, months, month_end_list, floor)
    if m6 is None:
        return None
    s, b = _series(nav_s, "nav_s"), _series(nav_b, "nav_b")
    for x, what in ((s, "策略"), (b, "基準")):
        if m not in x.index or m6 not in x.index:
            raise DataMissing(f"{what}淨值缺 {m} 或 {m6}")
    return (float(s[m]) / float(s[m6]) - 1) - (float(b[m]) / float(b[m6]) - 1)


def lag_checks(nav_s: pd.Series, nav_b: pd.Series, month_end_list: Sequence[str], t0: str, pp: float,
               months: int, roll_months: int, asof: str, roll_floor: str | None) -> LagCheck:
    """3.4 落後：(a) T0 以來累計超額 < −pp 連續 months 個月底；(b) excess_roll < −pp。任一成立即觸發。
    「< −pp」嚴格（剛好 −pp 不觸發）。月底只看 T0 之後、asof 以前。"""
    s, b = _series(nav_s, "nav_s"), _series(nav_b, "nav_b")
    if t0 not in s.index or t0 not in b.index:
        raise DataMissing(f"淨值缺起點 {t0}")
    s0, b0 = float(s[t0]), float(b[t0])
    rows, streak, a_first, b_first, roll = [], 0, None, None, None
    for m in sorted(x for x in month_end_list if t0 < x <= asof):
        if m not in s.index or m not in b.index:
            raise DataMissing(f"淨值缺月底 {m}")
        ex = (float(s[m]) / s0 - 1) - (float(b[m]) / b0 - 1)
        streak = streak + 1 if ex < -pp else 0
        if streak >= months and a_first is None:
            a_first = m
        roll = excess_roll6(s, b, m, month_end_list, roll_months, roll_floor)
        if roll is not None and roll < -pp and b_first is None:
            b_first = m
        rows.append({"month_end": m, "excess_cum": ex, "streak": streak, "excess_roll": roll})
    return LagCheck(tuple(rows), streak, a_first, b_first, roll)


# ================================================================ 8：執行檢查（C4）


def _betacf(a: float, b: float, x: float) -> float:
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c if abs(c) > 1e-300 else 1.0 + aa / 1e-300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c if abs(c) > 1e-300 else 1.0 + aa / 1e-300
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return h


def _betai(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    bt = math.exp(lbt)
    if x < (a + 1) / (a + b + 2):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1 - x) / b


def t_cdf(t: float, df: int) -> float:
    """Student t 分配的累積機率（不靠 scipy）。"""
    x = df / (df + t * t)
    tail = 0.5 * _betai(df / 2.0, 0.5, x)
    return 1.0 - tail if t >= 0 else tail


def t_quantile(p: float, df: int) -> float:
    """Student t 分配的 p 分位數（二分法）。"""
    if not 0 < p < 1 or df < 1:
        raise ForwardError("t 分位數參數不對")
    if p == 0.5:
        return 0.0
    if p < 0.5:
        return -t_quantile(1 - p, df)
    lo, hi = 0.0, 1.0
    while t_cdf(hi, df) < p:
        hi *= 2
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def d_exec(side: str, sim_price: float, slip_model: float, official_open: float) -> float:
    """2.4：d_exec＝(sim_price ÷ (1±slip_model)) ÷ official_open − 1（買 +、賣 −）。"""
    if side == "buy":
        base = sim_price / (1 + slip_model)
    elif side == "sell":
        base = sim_price / (1 - slip_model)
    else:
        raise ForwardError(f"side 只能 buy／sell：{side}")
    return base / official_open - 1


def lot_split(f: Mapping) -> tuple[float, float]:
    """S3（A-codereview2）：一筆成交的 (整張部分實際股數, 零股部分實際股數)。
    - 有 board_shares／odd_shares（R 帳本的格式；forward_replay.board_odd 照實際股數算）→ 用它們：
      整張加零股混在同一筆（例：00631L 4,800 股＝4,000＋800）時，整張部分照樣進 C4 平均、零股部分另報。
    - 舊格式只有 odd_lot：只收 True／False（整筆零股／整筆整張）；給整數（例如股數 % 1000）→ ForwardError，
      因為分不出混合單（S3 的錯就是把餘數當旗標，整筆當零股）。都沒有 → 整筆整張。"""
    if "board_shares" in f or "odd_shares" in f:
        b, o = f.get("board_shares"), f.get("odd_shares")
        for v, what in ((b, "board_shares"), (o, "odd_shares")):
            if isinstance(v, bool) or not isinstance(v, (int, float, np.integer, np.floating)) or not v >= 0:
                raise ForwardError(f"{f.get('date')} {f.get('sid')} 的 {what} 要是 ≥ 0 的數：{v!r}")
        if b + o <= 0:
            raise ForwardError(f"{f.get('date')} {f.get('sid')} 整張、零股都是 0 股")
        return float(b), float(o)
    ol = f.get("odd_lot", False)
    if not isinstance(ol, (bool, np.bool_)):
        raise ForwardError(f"{f.get('date')} {f.get('sid')} 的 odd_lot 只收 True／False（{ol!r}）："
                           "整張加零股混在一筆要給 board_shares、odd_shares（S3）")
    sh = float(f.get("shares", 1) or 1)
    return (0.0, sh) if ol else (sh, 0.0)


def exec_check(fills: Sequence[Mapping], official_open: Sequence[float | None], tol: float, rule: str,
               is_new: bool, ci_level: float, source_verifiable: bool) -> ExecCheck:
    """3.3 C4（D12＋N2）。只用整股成交；零股另報、不混進平均。
    S3：每筆照 lot_split 拆整張／零股：有整張部分的筆（含整張＋零股混合單）進 n，official_open 是整張的開盤價；
    有零股部分的筆另數 odd_lot（混合單的零股部分要另給 official_open_odd，沒給算零股未驗）。

    1. n＝0 且也沒有零股成交 → 新進（is_new）不過（D7）；etf 退回後過（adv3 2.3）。
       只有零股成交（整股 0 筆）→ unverified（有成交、只是驗不了；M-b）。
    2. 第二來源指不出（source_verifiable＝False）或已驗 < n／2 → unverified。
    3. 用已驗筆：rule＝"d12"：mean|d| ≤ tol 或 平均的 t 區間整段在 ±tol 內 → 過；
       rule＝"u1"：t 區間含 0 或 mean|d| ≤ tol → 過。已驗 < 2 筆算不出區間 → 只看 mean|d|（L2）。"""
    if len(fills) != len(official_open):
        raise ForwardError("fills 和 official_open 長度不同")
    params = (tol, rule, ci_level, bool(is_new), bool(source_verifiable))
    board, odd, odd_unv = [], 0, 0
    for f, o in zip(fills, official_open):
        b, od = lot_split(f)
        if od > 0:
            odd += 1
            odd_unv += int((f.get("official_open_odd") if b > 0 else o) is None)
        if b > 0:
            board.append((f, o))
    n = len(board)
    if n == 0 and odd > 0:
        # M-b：有成交、只是全是零股（零股不進 d_exec 平均，2.4）→ 不是「沒有成交」，是驗不了 → 未驗
        return ExecCheck("unverified", 0, 0, None, None, None, odd, odd_unv,
                         f"資料供應：只有零股成交 {odd} 筆、整股 0 筆（零股不混進平均），C4 驗不了；不是策略", *params)
    if n == 0:
        st = "fail" if is_new else "pass"
        why = "沒有成交：新進策略沒有證據不算過（D7）" if is_new else "沒有成交：沒換檔就沒有可錯的成交（adv3 2.3）"
        return ExecCheck(st, 0, 0, None, None, None, odd, odd_unv, why, *params)
    ds = [d_exec(f["side"], float(f["sim_price"]), float(f["slip_model"]), float(o)) for f, o in board if o is not None]
    n_v = len(ds)
    mean = float(np.mean(ds)) if ds else None
    mabs = float(np.mean(np.abs(ds))) if ds else None
    if not source_verifiable:
        return ExecCheck("unverified", n, n_v, mean, mabs, None, odd, odd_unv,
                         "資料供應：登記時指不出非同源的第二來源開盤價，不是策略", *params)
    if 2 * n_v < n:
        return ExecCheck("unverified", n, n_v, mean, mabs, None, odd, odd_unv,
                         f"資料供應（第二來源開盤價缺：{n_v}/{n} 筆已驗），不是策略", *params)
    ci = None
    if n_v >= 2:
        sd = float(np.std(ds, ddof=1))
        half = t_quantile((1 + ci_level) / 2, n_v - 1) * sd / math.sqrt(n_v)
        ci = (mean - half, mean + half)
    abs_ok = mabs <= tol
    if rule == "d12":
        ok = abs_ok or (ci is not None and -tol <= ci[0] and ci[1] <= tol)
    elif rule == "u1":
        ok = abs_ok or (ci is not None and ci[0] <= 0 <= ci[1])
    else:
        raise RegistrationError(f"不認得的 C4 規則：{rule}")
    return ExecCheck("pass" if ok else "fail", n, n_v, mean, mabs, ci, odd, odd_unv,
                     "" if ok else "模擬成交價和第二來源開盤價有系統差異", *params)


# ================================================================ 9：comp


def composite_nav(nav_all: pd.Series, nav_0050: pd.Series, w_core: float) -> pd.Series:
    """1 節：nav_comp(t)＝w·nav_all(t)/nav_all(T0)＋(1−w)·nav_0050(t)/nav_0050(T0)，T0＝第一天（不再平衡）。"""
    a, b = _series(nav_all, "nav_all"), _series(nav_0050, "nav_0050")
    if list(a.index) != list(b.index):
        raise DataMissing("nav_all 和 nav_0050 日期不一致")
    return w_core * a / float(a.iloc[0]) + (1 - w_core) * b / float(b.iloc[0])


# ================================================================ 10～11：回測分布、作業特性


def window_starts(calendar: Sequence[str], first: str, step: int, n_days: int, cutoff: str) -> list[str]:
    """方法 A 的起點：first 起每隔 step 個交易日，窗終點（起點後第 n_days 個交易日）≤ cutoff。"""
    cal = sorted(calendar)
    if first not in cal:
        raise ForwardError(f"起點 {first} 不是交易日")
    out = []
    i = cal.index(first)
    while i + n_days < len(cal) and cal[i + n_days] <= cutoff:
        out.append(cal[i])
        i += step
    return out


def fresh_start_windows(run_fn: Callable[[str, str], Mapping], starts: Sequence[str], n_days: int, cutoff: str,
                        calendar: Sequence[str]) -> pd.DataFrame:
    """3.1 方法 A：每個起點收盤現金起跑 n_days 個交易日。窗終點 > cutoff 或 run_fn 回傳 cutoff 後的日期 → 拒收。

    run_fn(start, end) 回傳：nav（Series）、bench（{名稱: Series}）、closed（[{r, w, exit}]）、open（[{r, w}]）。"""
    cal = sorted(calendar)
    me_all = month_ends(cal)
    rows = []
    for s in starts:
        if s not in cal:
            raise ForwardError(f"起點 {s} 不是交易日")
        i = cal.index(s)
        if i + n_days >= len(cal):
            raise DataMissing(f"{s} 之後交易日不夠 {n_days} 天")
        e = cal[i + n_days]
        assert_through([e], cutoff, f"窗 {s} 的終點")
        res = run_fn(s, e)
        nav = _series(res["nav"], "nav")
        assert_through(nav.index, cutoff, f"窗 {s} 的淨值")
        bench = {k: _series(v, k) for k, v in res.get("bench", {}).items()}
        for k, v in bench.items():
            assert_through(v.index, cutoff, f"窗 {s} 的基準 {k}")
        closed = list(res.get("closed", []))
        if any(c.get("exit") is None for c in closed):
            raise ForwardError(f"窗 {s} 的已平倉缺出場日（L4）")
        assert_through([c["exit"] for c in closed], cutoff, f"窗 {s} 的出場日")
        days = cal[i:i + n_days + 1]
        pos = {d: k for k, d in enumerate(days)}
        r = float(nav[e] / nav[s] - 1)
        row = {"start": s, "end": e, "R": r, "mdd": drawdown(nav.loc[s:e])[1], "n_w": len(closed),
               "o_w": len(res.get("open", [])),
               "exit_offsets": sorted(pos[c["exit"]] for c in closed),
               "month_end_offsets": [pos[m] for m in me_all if s < m <= e],
               "n_days": n_days, "closed": closed, "open": list(res.get("open", []))}
        for k, v in bench.items():
            rb = float(v[e] / v[s] - 1)
            row[f"R_{k}"] = rb
            row[f"excess_{k}"] = r - rb
        rows.append(row)
    return pd.DataFrame(rows)


def u1_style_windows(nav: pd.Series, month_end_list: Sequence[str], n_months: int, cutoff: str,
                     bench: Mapping[str, pd.Series] | None = None) -> pd.DataFrame:
    """3.1 方法 B（U1）：連續淨值的月底切 n_months 個月的窗；終點 ≤ cutoff。cutoff 後的資料一律拒收。"""
    s = _series(nav, "nav")
    assert_through(s.index, cutoff, "連續淨值")
    assert_through(month_end_list, cutoff, "月底清單")
    bench = {k: _series(v, k) for k, v in (bench or {}).items()}
    for k, v in bench.items():
        assert_through(v.index, cutoff, f"基準 {k}")
    by_ym = {_ym(m): m for m in month_end_list}
    rows = []
    for m in sorted(month_end_list):
        e = by_ym.get(_shift_ym(_ym(m), n_months))
        if e is None:
            continue
        r = float(s[e] / s[m] - 1)
        row = {"start": m, "end": e, "R": r, "mdd": drawdown(s.loc[m:e])[1]}
        for k, v in bench.items():
            row[f"R_{k}"] = float(v[e] / v[m] - 1)
            row[f"excess_{k}"] = r - row[f"R_{k}"]
        rows.append(row)
    return pd.DataFrame(rows)


def _pf_arr(x: np.ndarray) -> float | None:
    win = float(x[x > 0].sum())
    loss = float(-x[x < 0].sum())
    if loss > 0:
        return win / loss
    return math.inf if win > 0 else None


def shift_for_pf(r: Sequence[float], w: Sequence[float], target: float, tol: float) -> float:
    """3.2：解 c 使 PF({w_i·(r_i − c)})＝target（二分法，|PF−target| < tol）。PF 隨 c 單調遞減、連續。"""
    r_, w_ = np.asarray(r, float), np.asarray(w, float)
    if r_.size == 0 or r_.size != w_.size or np.any(w_ <= 0):
        raise ForwardError("shift_for_pf：樣本空、長度不同或權重 ≤ 0")
    if not target > 0:
        raise ForwardError("目標 PF 要 > 0")
    lo, hi = float(r_.min()) - 1.0, float(r_.max()) + 1.0

    def f(c: float) -> float:
        v = _pf_arr(w_ * (r_ - c))
        return math.inf if v is None else v

    for _ in range(500):
        mid = (lo + hi) / 2
        v = f(mid)
        if abs(v - target) < tol:
            return mid
        if v > target:
            lo = mid
        else:
            hi = mid
    raise ForwardError(f"shift_for_pf 沒收斂到 {target}")


def _reg_targets(oc: Mapping) -> list:
    t = _need(oc, "pf_targets", "oc")
    if not t:
        raise RegistrationError("oc.pf_targets 是空的")
    return list(t)


def oc_trade_level(pool: Sequence[Mapping], pool_open: Sequence[Mapping], windows: pd.DataFrame | Sequence[Mapping],
                   reg: Mapping, seed: int, n_paths: int, cutoff: str) -> pd.DataFrame:
    """3.2 表一：交易層級抽樣。每個 p 重設同一種子 → 各 p 共用同一組隨機數。
    已平倉從 pool 抽、窗末未平倉從 pool_open 抽（L-a）；出場日照抽到的窗 w 的順序指派。
    E10-PF：每個月底看滾動 pf_window_months 個月底內的已平倉；最後一個月底若是窗末，併入未平倉。
    p＝"backtest" → c＝0（H1）。"""
    th, oc = _sec(reg, "thresholds"), _sec(reg, "oc")
    c3 = _need(th, "c3_min_trades", "thresholds")
    c5 = _need(th, "c5_min_pf", "thresholds")
    pf_min = _need(th, "pf_min", "thresholds")
    pf_months = _need(th, "pf_window_months", "thresholds")
    grid = list(_need(oc, "min_trades_grid", "oc"))
    tol = _need(oc, "shift_tol", "oc")
    # L4：缺日期一律報錯（不是略過）；已平倉看出場日、窗末未平倉看估值日、窗看終點
    for it in pool:
        if it.get("exit_date") is None:
            raise ForwardError(f"交易池缺 exit_date：{it}")
    for it in pool_open:
        if it.get("mark_date") is None:
            raise ForwardError(f"pool_open 缺 mark_date（窗末估值日）：{it}")
    assert_through([it["exit_date"] for it in pool], cutoff, "交易池")
    assert_through([it["mark_date"] for it in pool_open], cutoff, "pool_open")
    wins = windows.to_dict("records") if isinstance(windows, pd.DataFrame) else list(windows)
    for w_ in wins:
        if w_.get("end") is None:
            raise ForwardError("窗缺 end")
    assert_through([w_["end"] for w_ in wins], cutoff, "窗")
    if not pool or not wins:
        raise ForwardError("交易池或窗是空的")
    r = np.array([float(x["r"]) for x in pool])
    w = np.array([float(x["w"]) for x in pool])
    ro = np.array([float(x["r"]) for x in pool_open]) if pool_open else np.zeros(0)
    wo = np.array([float(x["w"]) for x in pool_open]) if pool_open else np.zeros(0)
    rows = []
    for p in _reg_targets(oc):
        c = 0.0 if p == "backtest" else shift_for_pf(r, w, float(p), tol)
        rng = np.random.default_rng(seed)
        hit_c3 = hit_c5 = hit_both = 0
        hit_e10 = {mt: 0 for mt in grid}
        for _ in range(n_paths):
            win = wins[int(rng.integers(len(wins)))]
            n_w, o_w = int(win["n_w"]), int(win["o_w"])
            ic = rng.integers(len(r), size=n_w)
            if o_w and not len(ro):
                raise ForwardError("窗末有未平倉，但 pool_open 是空的")
            io = rng.integers(len(ro), size=o_w) if o_w else np.zeros(0, int)
            xc = w[ic] * (r[ic] - c)
            xo = wo[io] * (ro[io] - c)
            ok3 = n_w >= c3
            pf = _pf_arr(np.concatenate([xc, xo]))
            ok5 = pf is not None and pf >= c5
            hit_c3 += ok3
            hit_c5 += ok5
            hit_both += ok3 and ok5
            ex = np.asarray(win["exit_offsets"], int)
            mes = list(win["month_end_offsets"])
            fired = {mt: False for mt in grid}
            for k, me in enumerate(mes):
                lo = mes[k - pf_months] if k >= pf_months else 0
                sel = (ex > lo) & (ex <= me)
                xs = xc[sel]
                if me == int(win["n_days"]):
                    xs = np.concatenate([xs, xo])
                pfm = _pf_arr(xs)
                for mt in grid:
                    if int(sel.sum()) >= mt and pfm is not None and pfm < pf_min:
                        fired[mt] = True
            for mt in grid:
                hit_e10[mt] += fired[mt]
        row = {"p": p, "c": c, "p_c3": hit_c3 / n_paths, "p_c5": hit_c5 / n_paths, "p_c3_c5": hit_both / n_paths}
        for mt in grid:
            row[f"p_e10pf_{mt}"] = hit_e10[mt] / n_paths
        rows.append(row)
    return pd.DataFrame(rows)


def _window_e9(win: Mapping, reg: Mapping, exp: Mapping, p10: Mapping, line: DdLine, c0: float) -> dict:
    """單一回測窗套完整 E9／E10（3.2 表二）。c0 ≠ 0 → H0：每筆自出場日起淨值扣 c0×進場金額（不重算複利）。"""
    th = _sec(reg, "thresholds")
    nav = _series(win["nav"], "nav").astype(float)
    trades = list(win["trades"])  # {pnl, amount, exit（None＝窗末未平倉）}；amount 以期初淨值 1.0 為單位
    s, e = nav.index[0], nav.index[-1]
    if c0:
        adj = pd.Series(0.0, index=nav.index)
        for t in trades:
            d = t["exit"] if t["exit"] is not None else e
            adj.loc[adj.index >= d] += c0 * float(t["amount"])
        nav = nav - adj
        trades = [dict(t, pnl=float(t["pnl"]) - c0 * float(t["amount"])) for t in trades]
    e9_type = _e9_type(exp)
    benches = list(exp["benchmarks"])
    out: dict[str, bool] = {}
    nc = sum(1 for t in trades if t["exit"] is not None)
    if e9_type != "etf":
        out["C3"] = nc >= th["c3_min_trades"]
    pf = pf_value(float(t["pnl"]) for t in trades)
    out["C5"] = pf is not None and pf >= th["c5_min_pf"]
    r = float(nav[e] / nav[s] - 1)
    cg = cagr(nav, s, e)
    for b in benches:
        bn = _series(win["bench"][b], b)
        out[f"C6:{b}"] = half_rule(cg, cagr(bn, s, e), th["c6_rule"], th["c6_mult"])
        out[f"C8:{b}"] = (r - float(bn[e] / bn[s] - 1)) >= p10["excess"][b]
    out["C7"] = r >= p10["R"]
    dd = drawdown(nav)[1]
    e10 = {"dd": (not line.impossible) and dd < line.limit}
    mes = [m for m in win["month_ends"] if s < m <= e]
    pf_hit = False
    for k, m in enumerate(mes):
        lo = mes[k - th["pf_window_months"]] if k >= th["pf_window_months"] else s
        sel = [t for t in trades if t["exit"] is not None and lo < t["exit"] <= m]
        xs = [float(t["pnl"]) for t in sel] + ([float(t["pnl"]) for t in trades if t["exit"] is None] if m == e else [])
        v = pf_value(xs)
        if len(sel) >= th["min_trades"] and v is not None and v < th["pf_min"]:
            pf_hit = True
    e10["pf12"] = pf_hit
    lag = False
    for b in benches:
        lc = lag_checks(nav, _series(win["bench"][b], b), list(win["month_ends"]), s, th["lag_pp"], th["lag_months"],
                        th["roll_months"], e, s)
        lag = lag or lc.triggered
    e10["lag"] = lag
    out["C9"] = not any(e10.values())
    return {"checks": out, "e10": e10, "pass": all(out.values())}


def _block_boot(x: np.ndarray, block: int, b: int, seed: int, level: float) -> tuple[float, float]:
    m = len(x)
    rng = np.random.default_rng(seed)
    k = -(-m // block)
    stats = np.empty(b)
    for j in range(b):
        st = rng.integers(0, m, size=k)
        ix = ((st[:, None] + np.arange(block)[None, :]).ravel()[:m]) % m
        stats[j] = x[ix].mean()
    lo, hi = np.percentile(stats, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return float(lo), float(hi)


def oc_window_level(windows: Sequence[Mapping], reg: Mapping, exp_id: str, c0: float, seed: int, b: int,
                    p10: Mapping, mdd_bt: float, cutoff: str) -> dict:
    """3.2 表二：方法 A 每窗原樣（H1）和扣 c0（H0）套完整 E9／E10；塊狀拔靴 90% 區間；有效樣本數。
    C4、即時運行不能從回測模擬，結果標「不含」。"""
    th, oc, dist = _sec(reg, "thresholds"), _sec(reg, "oc"), _sec(reg, "distribution")
    exp = _Req(exp_id, _need(_need(reg, "experiments", "reg"), exp_id, "experiments"))
    level = _need(oc, "ci_level", "oc")
    step = _need(dist, "step", "distribution")
    if not windows:
        raise ForwardError("沒有窗")
    for wn in windows:
        assert_through(_series(wn["nav"], "nav").index, cutoff, "回測窗淨值")
    line = dd_line(mdd_bt, th["dd_mult"])
    n_days = len(_series(windows[0]["nav"], "nav")) - 1
    block = max(1, math.ceil(n_days / step))
    out = {"n_windows": len(windows), "eff_n": len(windows) / (n_days / step), "excluded": ["C4", "live_run"],
           "note": "H0 是近似：自出場日起扣 c×進場金額，不重算複利、不改持倉"}
    for name, c in (("h1", 0.0), ("h0", c0)):
        res = [_window_e9(wn, reg, exp, p10, line, c) for wn in windows]
        passed = np.array([r_["pass"] for r_ in res], float)
        keys = sorted({k for r_ in res for k in r_["checks"]})
        out[name] = {
            "pass_rate": float(passed.mean()),
            "ci": _block_boot(passed, block, b, seed, level),
            "checks": {k: float(np.mean([r_["checks"][k] for r_ in res])) for k in keys},
            "e10": {k: float(np.mean([r_["e10"][k] for r_ in res])) for k in ("dd", "pf12", "lag")},
        }
    return out


# ================================================================ 12：指紋、帳本 sha、C2、較嚴


def fingerprint(cfg_snapshot: Mapping, keys: Sequence[str]) -> str:
    """設定快照鎖定 keys 的 sha256（正規 JSON）。缺 key → 報錯。"""
    missing = [k for k in keys if k not in cfg_snapshot]
    if missing:
        raise ForwardError(f"快照缺鎖定 keys：{missing}")
    return _sha(_canon({k: cfg_snapshot[k] for k in keys}))


def file_shas(paths: Iterable[str | Path]) -> dict[str, str]:
    """每個檔案內容的 sha256。"""
    return {str(p): _sha(Path(p).read_bytes()) for p in paths}


def _half_up(v, q: Decimal) -> Decimal:
    """四捨五入（ROUND_HALF_UP，0.125 → 0.13）；用 repr 取浮點的最短十進位表示再進位，-0 一律寫成 0。"""
    x = float(v)
    if not math.isfinite(x):
        raise ForwardError(f"ledger_sha：數值不是有限數 {v!r}")
    d = Decimal(repr(x)).quantize(q, rounding=ROUND_HALF_UP)
    return d.copy_abs() if d == 0 else d


def _is_ratio(k: str) -> bool:
    return k in RATIO_FIELDS or any(k == p or k.startswith(p + "[") or k.startswith(p + ":") for p in RATIO_PREFIXES)


def _norm_value(k: str, v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    if k in SHARE_FIELDS:
        return f"{_half_up(v, _Q_SHARE):f}"
    if k in MONEY_FIELDS:
        return f"{_half_up(v, _Q_MONEY):f}"
    if k in PRICE_FIELDS:
        return f"{_half_up(v, _Q_PRICE):f}"
    if _is_ratio(k):
        return f"{_half_up(v, _Q_RATIO):f}"
    if isinstance(v, (float, np.floating)):
        raise ForwardError(f"ledger_sha：數值欄位 {k} 不在正規化表（金額／價格／股數／比率）裡")
    return str(v).replace("\n", " ").replace(",", ";")


def _csv(rows: Sequence[Mapping], keys: Sequence[str]) -> list[str]:
    cols = sorted({c for r in rows for c in r})
    lines = [",".join(cols)]
    body = [",".join(_norm_value(c, r.get(c)) for c in cols) for r in rows]
    idx = [cols.index(k) for k in keys if k in cols]
    body.sort(key=lambda ln: ([ln.split(",")[i] for i in idx], ln))
    return lines + body


def ledger_sha(ledger_rows: Sequence[Mapping], fills: Sequence[Mapping]) -> str:
    """2.1：R 輸出的正規化 CSV（UTF-8、LF；依 date／sleeve／欄位排序；金額 0.01、價格 1e-4、股數整數、
    比率欄位（unit_nav、peak、dd、exposure、bench_nav*、excess_cum*）1e-8；一律 ROUND_HALF_UP）之 sha256。
    fills 也進 sha（成交、除權息、沒成交的單）。"""
    lines = ["#ledger"] + _csv(ledger_rows, ("date", "sleeve"))
    lines += ["#fills"] + _csv(fills, ("fill_date", "date", "sleeve", "sid", "side"))
    return _sha("\n".join(lines) + "\n")


def c2_check(ledger_sha_locked: str, ledger_sha_current: str, fp_t0: str, fp_now: str) -> C2Result:
    """2.3：快照 hash 變了 → broken（程式錯，undetermined 到修正）；帳本相同 → same；不同 → two_versions
    （兩版都報、翻盤取較嚴；C2 本身不因此不過，L1）。"""
    if not ledger_sha_locked or not ledger_sha_current or not fp_t0 or not fp_now:
        raise ForwardError("c2_check 缺值")
    if fp_t0 != fp_now:
        return C2Result("broken")
    return C2Result("same" if ledger_sha_locked == ledger_sha_current else "two_versions")


def stricter(verdict_a, verdict_b):
    """翻盤取較嚴：E9 pass < undetermined < fail；E10 ok < triggered。可傳狀態字串或 Verdict（回傳較嚴那個）。"""
    sa = verdict_a.state if isinstance(verdict_a, Verdict) else verdict_a
    sb = verdict_b.state if isinstance(verdict_b, Verdict) else verdict_b
    for order in (E9_STATES, E10_STATES):
        if sa in order and sb in order:
            return verdict_a if order.index(sa) >= order.index(sb) else verdict_b
    raise ForwardError(f"比不了：{sa} vs {sb}")


def r_fix_ok(test_result_old: bool, test_result_new: bool, commit_time: str, first_use_time: str | None,
             test_data_through: str | None, t0: str) -> bool:
    """M3（增補 E）：r_lock 檔案的修改算「修 R 的錯」要同時滿足：
    測試只用合成資料（test_data_through＝None）或 T0 前資料（≤ t0）；舊版失敗、新版通過；
    修正 commit 早於第一次用到那段前瞻帳本的判定（first_use_time＝None → 還沒用過，算早於）。
    時間要帶時區。"""
    if test_data_through is not None and str(test_data_through) > t0:
        return False
    if test_result_old or not test_result_new:
        return False
    if first_use_time is None:
        _parse_ts(commit_time)
        return True
    return _parse_ts(commit_time) < _parse_ts(first_use_time)


def resolve_r_fix(verdict_locked: Verdict, verdict_fixed: Verdict | None, fix_ok: bool, fixed_run_done: bool) -> Verdict:
    """M3：合格 → 修正版跑完前 undetermined、跑完照修正版判並標「程式修正後才判」；
    不合格 → 兩版取較嚴，不准事後簽例外。"""
    if fix_ok:
        if not fixed_run_done or verdict_fixed is None:
            return Verdict("undetermined", verdict_locked.checks, ("R 程式修正中，修正版跑完才判",),
                           False, verdict_locked.notes)
        return Verdict(verdict_fixed.state, verdict_fixed.checks, verdict_fixed.reasons, verdict_fixed.final,
                       verdict_fixed.notes + ("程式修正後才判",))
    if verdict_fixed is None:
        raise ForwardError("不合格的修正要新舊兩版判定都給")
    pick = stricter(verdict_locked, verdict_fixed)
    return Verdict(pick.state, pick.checks, pick.reasons, pick.final,
                   pick.notes + ("R 程式改過、修正不合格：兩版取較嚴",))


# ================================================================ 13～14：即時運行、對帳


def live_run_check(run_log: Sequence[Mapping], l0: str | None, window_end: str, ratio: float, streak: int,
                   recon, calendar: Sequence[str], fixed_from: str | None, asof: str) -> LiveRun:
    """2.2（D10）＋M2：晉升前置條件，不進 E9。

    run_log：每列 {date, run_at, deadline, backfilled}；某天「即時」＝不是補跑且 run_at **嚴格早於** deadline
    （隔天開盤：台股 09:00 台北、美股 09:30 美東，由呼叫端算好；剛好等於不算）。
    條件 1：L0～window_end（窗內）的即時天數 ≥ 窗內 L0 後交易日數×ratio。L0 在窗後（QLD 窗後才有美股模擬帳戶）
            → 窗內沒有 L0 後的交易日，條件 1 不適用，只看條件 2（spec 2.2「晉升前要先另跑滿 60 個交易日」）。
    條件 2：L0 起到 asof（可以超過 window_end：只影響晉升前置，不進 E9；A-codereview1 M-c）連續 ≥ streak 個
            即時交易日，期間沒有未解決對帳差異；只從網站跑修正版那天（fixed_from）起算（M2）。"""
    bf = sum(1 for r in run_log if r.get("backfilled"))
    if l0 is None:
        return LiveRun(None, 0, 0, bf, None, 0, False)
    cal = sorted(str(d) for d in calendar)
    if cal and cal[-1] < asof:
        raise DataMissing(f"日曆只到 {cal[-1]}，算不到 {asof}")
    days = [d for d in cal if l0 <= d <= window_end]
    live = set()
    for r in run_log:
        if r.get("backfilled") or not r.get("run_at") or not r.get("deadline"):
            continue
        if _parse_ts(r["run_at"]) < _parse_ts(r["deadline"]):
            live.add(str(r["date"]))
    bad = recon.unresolved_dates if isinstance(recon, ReconCheck) else frozenset(recon or ())
    n_live = sum(1 for d in days if d in live)
    cond1_applies = l0 <= window_end
    cond1 = (len(days) > 0 and Fraction(n_live) >= Fraction(str(ratio)) * len(days)) if cond1_applies else True
    run = best = 0
    for d in (x for x in cal if l0 <= x <= asof):
        ok = d in live and d not in bad and (fixed_from is None or d >= fixed_from)
        run = run + 1 if ok else 0
        best = max(best, run)
    return LiveRun(l0, len(days), n_live, bf, n_live / len(days) if days else None, best,
                   bool(cond1 and best >= streak))


def _daily_ret(nav: pd.Series) -> pd.Series:
    s = _series(nav, "nav").astype(float)
    return s / s.shift(1) - 1


def reconcile(web_fills: Sequence[Mapping], web_nav: pd.Series, rprime_fills: Sequence[Mapping],
              rprime_nav: pd.Series, reg: Mapping, known_causes: Mapping[str, str]) -> ReconCheck:
    """2.2 對帳：網站 vs R′。交易同日同股同方向、股數差 ≤ share_tol（board／odd）；日報酬差 ≤ tol_daily，
    已知原因日排除。容忍度和「已知原因」白名單都從登記檔 reg["reconcile"] 讀（A-codereview1 M-d）：
    白名單只准 2.2 列的三種（除權息資料晚到、資料源差異、改本金），白名單外的原因一律不排除；
    engine_unfixed（M2）連登記都不准登。只產生作業事件，不影響 E9。"""
    rc = _sec(reg, "reconcile")
    tol_daily = rc["tol_daily"]
    share_tol = _Req("reconcile.share_tol", rc["share_tol"])
    allowed = frozenset(rc["known_causes"])
    if allowed & NON_EXCLUDABLE_CAUSES:
        raise RegistrationError(f"reconcile.known_causes 不准有 {sorted(allowed & NON_EXCLUDABLE_CAUSES)}（M2）")
    if not allowed <= SPEC_KNOWN_CAUSES:
        raise RegistrationError(f"reconcile.known_causes 只准 2.2 的三種，多了 {sorted(allowed - SPEC_KNOWN_CAUSES)}")

    def key(f):
        return (str(f["date"]), str(f["sid"]), str(f["side"]))

    wf, rf = {}, {}
    for f in web_fills:
        wf.setdefault(key(f), []).append(f)
    for f in rprime_fills:
        rf.setdefault(key(f), []).append(f)
    mism, excl = [], []
    for k in sorted(set(wf) | set(rf)):
        a, b = wf.get(k), rf.get(k)
        if a is None or b is None:
            mism.append({"date": k[0], "kind": "fill_missing", "sid": k[1], "side": k[2],
                         "side_missing": "web" if a is None else "replay"})
            continue
        odd = any(lot_split(f)[1] > 0 for f in a + b)
        tol = int(share_tol["odd" if odd else "board"])
        diff = abs(sum(int(f["shares"]) for f in a) - sum(int(f["shares"]) for f in b))
        if diff > tol:
            mism.append({"date": k[0], "kind": "shares", "sid": k[1], "side": k[2], "diff": diff})
    ra, rb = _daily_ret(web_nav), _daily_ret(rprime_nav)
    for d in sorted(set(ra.index) & set(rb.index)):
        x, y = ra[d], rb[d]
        if pd.isna(x) or pd.isna(y):
            continue
        gap = abs(float(x) - float(y))
        if gap <= tol_daily:
            continue
        cause = known_causes.get(d)
        item = {"date": d, "kind": "daily_return", "gap": gap, "cause": cause}
        if cause and cause in allowed and cause not in NON_EXCLUDABLE_CAUSES:
            excl.append(item)
        else:
            mism.append(item)
    events = tuple({"kind": "reconcile_mismatch", "trigger_date": m["date"], "values": m} for m in mism)
    return ReconCheck(tuple(mism), tuple(excl), events)


# ================================================================ 15：E9、E10


def _e9_type(exp: Mapping) -> str:
    """D8：e9_type 只管 E9；登記檔沒寫 → 照 etf_type（未簽讀法）。"""
    t = exp.get("e9_type")
    if t is None:
        return "etf" if _need(exp, "etf_type", "experiment") else "non_etf"
    if t not in ("etf", "non_etf"):
        raise RegistrationError(f"不認得的 e9_type：{t}")
    return t


def require_frozen(reg: Mapping) -> None:
    """4.3：dist_sha、oc_sha、r_lock 參考 ledger_sha 任一為 null → 拒絕算前瞻判定。"""
    for path in FILL_ONCE_PATHS:
        node = reg
        for k in path:
            node = node.get(k) if isinstance(node, Mapping) else None
        if not node:
            raise RegistrationError(f"{'.'.join(path)} 還是 null：分布／作業特性／參考帳本沒凍結前不准算前瞻")


def _chk(applies: bool, required: bool, ok: bool | None, value=None, limit=None, note: str = "") -> dict:
    return {"applies": applies, "required": required, "pass": ok, "value": value, "limit": limit, "note": note}


CS_REASON = "沒過的原因是 ETF 換檔規則落後 0050，不是三成個股那份。"
# A-codereview2 回應第六節 2：etf 恢復欄沒過（或最終無法判定）→ removed；照 adv3 2.3「ETF 型的錢」第 3 點
RECOVERY_REMOVED_MONEY = "那份 0050 留到 1 月檢討、不在移除當天賣。"

# e9_verdict 不收的輸入（S1、S2：呼叫端算好的交易、會讓窗外資料或寬鬆參數混進來）
_E9_REFUSED_INPUTS = ("trades",)


def c4_sources(reg: Mapping, exp_id: str, e9_type: str) -> tuple[bool, tuple[str, ...], str]:
    """S1／D8：從登記檔 sources[exp_id] 讀 C4 第二來源。回傳 (指得出來源, 准用的來源 id, 指不出時的原因)。

    格式：{"official_open": [來源 id，照備援順序] 或 "unverifiable", "same_source": [和模擬價同源的 id]}。
    - sources、sources[exp_id]、official_open 任一缺 → 指不出（C4 未驗；C4 要過的實驗最多 undetermined）。
    - e9_type＝etf（C4 要過）：same_source 要明寫（沒寫 → 證明不了非同源 → 指不出）；同源的來源不算（D8）。"""
    sec = reg.get("sources") if isinstance(reg, Mapping) else None
    if not isinstance(sec, Mapping):
        return False, (), "登記檔沒有 sources：指不出第二來源"
    src = sec.get(exp_id)
    if not isinstance(src, Mapping):
        return False, (), f"登記檔 sources 沒有 {exp_id}：指不出第二來源"
    oo = src.get("official_open")
    if oo is None or oo == "unverifiable" or oo == "" or oo == []:
        return False, (), "登記時指不出第二來源開盤價"
    ids = (oo,) if isinstance(oo, str) else tuple(str(x) for x in oo)
    if e9_type == "etf":
        same = src.get("same_source")
        if same is None:
            return False, (), "登記檔沒寫第二來源是否和模擬價同源：證明不了非同源（D8）"
        ids = tuple(x for x in ids if x not in set(same))
        if not ids:
            return False, (), "登記的第二來源都和模擬價同源（D8）"
    return True, ids, ""


def _in_window(d, win: Window) -> bool:
    return win.start < str(d) <= win.end


# ---------------------------------------------------------------- M-h：e9_verdict 自己重算的輸入


def complete_month_ends(calendar: Iterable[str]) -> list[str]:
    """月底＝某月最後一個交易日，而且日曆裡它之後還有下個月的交易日（U1 month_end_rule）；日曆尾端那個月不算。"""
    cal = sorted({str(d) for d in calendar})
    return [m for m in month_ends(cal) if cal and m < cal[-1]]


def days_after(calendar: Iterable[str], end: str, asof: str) -> int:
    """end 之後到 asof（含）的交易日數（end 隔天＝1）。日曆沒到 asof → DataMissing（L7）。"""
    cal = sorted({str(d) for d in calendar})
    if not cal or cal[-1] < asof:
        raise DataMissing(f"日曆只到 {cal[-1] if cal else '無'}，算不到 {asof} 距 {end} 幾個交易日")
    return sum(1 for d in cal if end < d <= asof)


def dist_entry(dist_bytes: bytes, reg: Mapping, exp_id: str) -> Mapping:
    """M-h：分布結果檔（bytes）的 sha256 要等於登記 distribution.dist_sha，再從裡面讀這個實驗的 p10、mdd_bt。
    格式：{"experiments": {id: {"p10": {"R": x, "excess": {基準: y}}, "mdd_bt": z（模擬實驗）}}}。"""
    if not isinstance(dist_bytes, (bytes, bytearray)):
        raise ForwardError("dist_bytes 要是分布結果檔的原始 bytes（核 dist_sha 用）")
    want = _need(_sec(reg, "distribution"), "dist_sha", "distribution")
    got = _sha(bytes(dist_bytes))
    if got != want:
        raise ForwardError(f"分布結果檔 sha256 {got[:12]}… 不是登記的 dist_sha {str(want)[:12]}…")
    try:
        d = json.loads(bytes(dist_bytes).decode("utf-8"))
    except ValueError as exc:
        raise ForwardError(f"分布結果檔不是 JSON：{exc}") from exc
    return _need(_need(d, "experiments", "分布結果檔"), exp_id, "分布結果檔 experiments")


def _ledger_parts(x, what: str) -> tuple[str, str]:
    """(ledger_sha, 快照 sha)。x＝forward_replay.Ledger（有 sha_inputs()、meta）或 {rows, fills, snapshot_sha256}。"""
    if hasattr(x, "sha_inputs"):
        rows, fills = x.sha_inputs()
        snap = (getattr(x, "meta", None) or {}).get("snapshot_sha256")
    elif isinstance(x, Mapping) and "rows" in x and "fills" in x:
        rows, fills, snap = x["rows"], x["fills"], x.get("snapshot_sha256")
    else:
        raise ForwardError(f"{what} 要是 R 帳本（sha_inputs()）或 {{rows, fills, snapshot_sha256}}")
    if not snap:
        raise ForwardError(f"{what} 沒記快照 sha（snapshot_sha256）")
    return ledger_sha(rows, fills), str(snap)


# ---------------------------------------------------------------- M-l：判定用的淨值、成交綁到核過 C2 的那本帳

LEDGER_ACCOUNT = "_account"  # 和 forward_replay.ACCOUNT 一樣（測試核對；judge 不 import 重放器）
E9_FILL_SLEEVE = {"core_satellite": "stocks"}  # 3.3：core_satellite 的成交、沒成交的單只看個股那份；淨值看整個帳戶
_BIND_FILL_FIELDS = ("date", "sid", "side", "shares", "price", "fee", "sim_price", "board_shares", "odd_shares")


def _ledger_content(x, what: str) -> tuple[list[dict], list[dict], Mapping]:
    if hasattr(x, "sha_inputs"):
        rows, rest = x.sha_inputs()
        return rows, rest, (getattr(x, "meta", None) or {})
    if isinstance(x, Mapping) and "rows" in x and "fills" in x:
        return list(x["rows"]), list(x["fills"]), x
    raise ForwardError(f"{what} 要是 R 帳本（sha_inputs()）或 {{rows, fills, snapshot_sha256}}")


def locked_parts(ledger, exp_id: str) -> dict:
    """M-l：從核過 C2 的鎖定版 R 帳本取判定要的東西：nav（帳本淨值 equity；一份就是那份、好幾份是整個帳戶那一列）、
    fills（買賣成交；core_satellite 只取個股那份）、skipped（沒成交的單）、actions（除權息）、slip_model。
    R 不會有資金進出（2.1：從 T0 收盤現金起跑，改本金不影響 R）：帳本列 flow 不是 0 → 拒絕。"""
    rows, rest, meta = _ledger_content(ledger, "ledgers.locked")
    sleeves = sorted({str(r["sleeve"]) for r in rows})
    if not sleeves:
        raise ForwardError("ledgers.locked 沒有帳本列")
    sleeve = sleeves[0] if len(sleeves) == 1 else LEDGER_ACCOUNT
    pts = sorted((str(r["date"]), float(r["equity"]), float(r.get("flow") or 0.0)) for r in rows
                 if str(r["sleeve"]) == sleeve)
    if not pts:
        raise ForwardError(f"ledgers.locked 沒有 {sleeve} 的帳本列")
    if any(fl != 0 for _, _, fl in pts):
        raise ForwardError("ledgers.locked 有資金進出（flow≠0）：R 不該有（2.1）")
    vals = {d: eq for d, eq, _ in pts}
    part = E9_FILL_SLEEVE.get(exp_id)
    mine = (lambda f: True) if part is None else (lambda f: f.get("sleeve", part) == part)  # noqa: E731
    return {"nav": pd.Series(vals, dtype=float),
            "fills": [f for f in rest if f.get("side") in ("buy", "sell") and mine(f)],
            "skipped": [f for f in rest if f.get("side") == "skip" and mine(f)],
            "actions": [f for f in rest if f.get("side") not in ("buy", "sell", "skip")],
            "slip_model": meta.get("slip_model")}


def _same_num(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) \
            and not isinstance(b, bool):
        return math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=1e-12)
    return _canon(a) == _canon(b)


def bind_to_locked(inputs: Mapping, lk: Mapping) -> list[dict]:
    """M-l：判定用的 nav、fills、r_skipped 要等於核過 C2 的鎖定版帳本（ledger_sha 就是從它算的）。
    nav：有值的日子、每天的值都要和帳本淨值一樣（容 1e-12；整本帳等比例縮放也算不同）；fills：一筆一筆比帳本有的欄位
    （日、股、方向、股數、價、費用、模擬價、整張／零股股數），帳本記了 slip_model 的話每筆也要一樣；
    r_skipped：(日、股、原因碼) 一樣。不同 → ForwardError。回傳 r_skipped（沒給就用帳本的）。"""
    g = _series(inputs["nav"], "nav").dropna().astype(float)
    u = lk["nav"]
    if list(g.index) != list(u.index):
        raise ForwardError(f"判定用的 nav 日子和核過 C2 的鎖定版帳本不同（M-l）：{len(g)} 天 vs {len(u)} 天")
    bad = [d for d in g.index if not math.isclose(float(g[d]), float(u[d]), rel_tol=1e-12, abs_tol=1e-12)]
    if bad:
        raise ForwardError(f"判定用的 nav 和核過 C2 的鎖定版帳本不同（M-l）：{bad[:3]}")
    key = lambda f: (str(f["date"]), str(f["sid"]), str(f["side"]), int(f["shares"]), float(f["price"]))  # noqa: E731
    gf, lf = sorted(inputs["fills"], key=key), sorted(lk["fills"], key=key)
    if len(gf) != len(lf):
        raise ForwardError(f"判定用的 fills {len(gf)} 筆和核過 C2 的鎖定版帳本 {len(lf)} 筆不同（M-l）")
    for a, b in zip(gf, lf):
        for k in _BIND_FILL_FIELDS:
            if k in b and (k not in a or not _same_num(a[k], b[k])):
                raise ForwardError(f"判定用的成交 {a.get('date')} {a.get('sid')} 的 {k} 和鎖定版帳本不同（M-l）")
        if lk.get("slip_model") is not None and "slip_model" in a and not _same_num(a["slip_model"], lk["slip_model"]):
            raise ForwardError(f"判定用的成交 {a.get('date')} {a.get('sid')} 的 slip_model 和鎖定版帳本不同（M-l）")
    sk = lambda x: (str(x["date"]), str(x["sid"]), str(x.get("code")))  # noqa: E731
    led_sk = [dict(x) for x in lk["skipped"]]
    if "r_skipped" in inputs and inputs["r_skipped"] is not None:
        if sorted(map(sk, inputs["r_skipped"])) != sorted(map(sk, led_sk)):
            raise ForwardError("判定用的 r_skipped 和核過 C2 的鎖定版帳本不同（M-l）")
        return list(inputs["r_skipped"])
    return led_sk


def c2_from_ledgers(ledgers: Mapping, reg: Mapping, exp_id: str) -> C2Result:
    """M-h：C2 由這裡從兩版 R 帳本（locked＝r_lock 那版、current＝現行程式）和登記快照 sha 自己算。
    任一版用的快照 sha 不是登記的 → broken。"""
    if not isinstance(ledgers, Mapping) or "locked" not in ledgers or "current" not in ledgers:
        raise ForwardError("C2 要給兩版 R 帳本 ledgers＝{locked, current}，由 e9_verdict 自己算 ledger_sha")
    fp_t0 = _need(_need(_sec(reg, "config_snapshot"), exp_id, "config_snapshot"), "sha256", exp_id)
    sha_l, snap_l = _ledger_parts(ledgers["locked"], "ledgers.locked")
    sha_c, snap_c = _ledger_parts(ledgers["current"], "ledgers.current")
    if snap_l != fp_t0:
        return C2Result("broken")
    return c2_check(sha_l, sha_c, fp_t0, snap_c)


def c10_signals_followed(r_fills: Sequence[Mapping], r_skipped: Sequence[Mapping], web: Mapping,
                         win: Window) -> tuple[bool, list[dict]]:
    """M-h：C10「R 的每個訊號在網站帳戶隔天有對應單或引擎原因碼」由這裡算。R 的訊號＝窗內每筆成交
    （date、sid、side）和每筆沒成交的單（date、sid）；網站那天同股同方向有成交，或同股有原因碼（skipped 的 code）
    → 有對應。回傳 (全部對應, 沒對應的訊號)。網站資料缺那天 → 沒對應（沒有證據不算過）。"""
    wf = {(str(f["date"]), str(f["sid"]), str(f["side"])) for f in web.get("fills", ())}
    ws = {(str(x["date"]), str(x["sid"])) for x in web.get("skipped", ()) if x.get("code")}
    wf2 = {(d, s) for d, s, _ in wf}
    missing = []
    for f in r_fills:
        if not _in_window(f["date"], win):
            continue
        k = (str(f["date"]), str(f["sid"]), str(f["side"]))
        if k not in wf and k[:2] not in ws:
            missing.append({"date": k[0], "sid": k[1], "side": k[2]})
    for x in r_skipped:
        if not _in_window(x["date"], win):
            continue
        k = (str(x["date"]), str(x["sid"]))
        if k not in ws and k not in wf2:
            missing.append({"date": k[0], "sid": k[1], "side": "skip"})
    return not missing, missing


# ---------------------------------------------------------------- S5：C11 的錯誤種類和「已解決」（事前寫死）

# C11 只算真正影響判定正確性的錯：R 的資料缺（data_gap）、R 可能漏除權息（missing_action_suspect）、
# 對帳追查後確認是 R 本身錯（replay_error，指向那筆 reconcile_mismatch）。
# 不算：reconcile_mismatch（2.2／D10：對帳差異是作業事件和晉升前置條件，不進 E9；查出是 R 錯才另記 replay_error）、
# data_revised（2.3／第 3 節：月結 ledger_sha 變了 → 兩版判定取較嚴，不進 C11）。
C11_ERROR_KINDS = ("data_gap", "missing_action_suspect", "replay_error")
C11_NEVER_KINDS = ("reconcile_mismatch", "data_revised")
RESOLVED_KIND = "error_resolved"
# 每種錯誤唯一合格的解決條件（程式核，不准手動標）
C11_RESOLUTIONS = {"data_gap": ("nav_filled",),
                   "missing_action_suspect": ("action_present", "confirmed_none"),
                   "replay_error": ("r_fixed",)}
_PROGRAM_ONLY_KINDS = (RESOLVED_KIND, "replay_error")


def c11_kinds(reg: Mapping) -> frozenset[str]:
    """登記 c11.error_kinds 要剛好是 C11_ERROR_KINDS（不准多 reconcile_mismatch、data_revised，也不准少）。"""
    kinds = _need(_sec(reg, "c11"), "error_kinds", "c11")
    got = [str(k) for k in kinds]
    bad = [k for k in got if k in C11_NEVER_KINDS]
    if bad:
        raise RegistrationError(f"c11.error_kinds 不能有 {bad}：對帳差異不進 E9（2.2、D10），資料修正走兩版取較嚴（2.3）")
    if sorted(set(got)) != sorted(C11_ERROR_KINDS) or len(got) != len(set(got)):
        raise RegistrationError(f"c11.error_kinds 要剛好是 {list(C11_ERROR_KINDS)}：{got}")
    return frozenset(got)


def _eid(e: Mapping) -> str:
    return str(e.get("event_id") or _event_id(e))


def _action_dates(actions: Sequence[Mapping] | None) -> set[tuple[str, str]]:
    return {(str(a["date"]), str(a["sid"])) for a in (actions or ())}


_TPE = timezone(timedelta(hours=8))
VERDICT_KINDS = ("e9_verdict", "two_version_verdict")  # 用到前瞻帳本的判定事件（M-n：first_use_time 由這些算）


def _day_start(d: str) -> datetime:
    """交易日 d 的 00:00（台北）。事件的 detected_on 只有日期，和帶時區的時間比先後用這個（取最早，最嚴）。"""
    return datetime.fromisoformat(str(d)[:10]).replace(tzinfo=_TPE)


def _c11_day(e: Mapping, key: str) -> str:
    """錯誤事件、error_resolved 的日期只收 YYYY-MM-DD：這裡的先後、在不在窗內都是比字串，別的寫法
    （斜線、沒有分隔、帶時間）會靜靜比錯、把未解決的錯誤漏掉，所以直接報錯。"""
    s = str(e.get(key, ""))
    try:
        ok = date.fromisoformat(s).isoformat() == s
    except ValueError:
        ok = False
    if not ok:
        raise ForwardError(f"事件 {_eid(e)[:12]}（{e.get('kind')}）的 {key} 要寫成 YYYY-MM-DD，現在是 {s!r}")
    return s


def _detected(e: Mapping) -> str:
    d = e.get("detected_on")
    if not d:
        raise ForwardError(f"事件 {_eid(e)[:12]}（{e.get('kind')}）沒有 detected_on：判不了判定當天是不是已經知道（S6）")
    if e.get("kind") in C11_ERROR_KINDS or e.get("kind") == RESOLVED_KIND:
        return _c11_day(e, "detected_on")
    return str(d)


def first_use_date(events: Sequence[Mapping], strategy: str) -> str | None:
    """M-n：第一次用到這個策略前瞻帳本的判定＝事件檔裡該策略最早的 e9_verdict／two_version_verdict 的 detected_on
    （strategy＝"all" → 所有策略最早的）。沒有 → None（還沒用過）。"""
    ds = [_detected(e) for e in events
          if e.get("kind") in VERDICT_KINDS and (strategy == "all" or e.get("strategy") == strategy)]
    return min(ds) if ds else None


def resolution_check(err: Mapping, reason: str, evidence: Mapping, reg: Mapping, nav: pd.Series | None = None,
                     actions: Sequence[Mapping] | None = None, *, asof: str | None = None,
                     events: Sequence[Mapping] | None = None,
                     responses: Mapping[str, bytes] | None = None) -> str | None:
    """S5：錯誤事件 err 照 reason 算不算已解決。回傳 None＝成立，字串＝不成立的原因。
    asof＝解決事件的 detected_on；events＝當時的事件檔（r_fixed 算 first_use_time 用）；
    responses＝{response_file: 原始 bytes}（confirmed_none 重算 sha 用）。
    - data_gap／nav_filled：判定用的 R 淨值（核過 C2 的那本帳，M-l）在 trigger_date 有值。
    - missing_action_suspect／action_present：R 帳本的除權息有 (trigger_date, sid)。
    - missing_action_suspect／confirmed_none（M-m）：evidence.checks 有 2 個以上**不同**的登記來源（c11.action_sources）
      都查過、結果 none；每筆都要附 queried_at（帶時區，在錯誤事件 detected_on 當天 00:00 以後、asof 當天以內）、
      response_file、response_sha256，用 responses 裡那個檔的原始 bytes 重算 sha256 要一樣；兩個來源的回應檔不能同一份。
    - replay_error／r_fixed：evidence 照 M3 `r_fix_ok` 合格（只用合成或 T0 前資料、舊版失敗新版通過、修正早於
      第一次用到那段帳本的判定）。M-n：第一次用到的時間由 events 算（first_use_date，取那天 00:00 台北），
      evidence 給的 first_use_time 只核對（日期不同、或事件檔已有判定卻給 None → 不成立）；commit_time 不能晚於 asof 當天。"""
    kind, d = err.get("kind"), str(err.get("trigger_date", ""))
    if reason not in C11_RESOLUTIONS.get(kind, ()):
        return f"{kind} 不能用 {reason} 解決（只准 {list(C11_RESOLUTIONS.get(kind, ()))}）"
    vals = err.get("values") or {}
    if reason == "nav_filled":
        if nav is None:
            return "沒有判定用的 R 淨值，核不了"
        v = nav.get(d)
        return None if v is not None and not pd.isna(v) and math.isfinite(float(v)) else f"R 淨值 {d} 還是缺"
    if reason == "action_present":
        sid = vals.get("sid")
        if sid is None:
            return "missing_action_suspect 沒記 sid"
        return None if (d, str(sid)) in _action_dates(actions) else f"R 帳本的除權息沒有 {d} {sid}"
    if reason == "confirmed_none":
        srcs = set(_need(_sec(reg, "c11"), "action_sources", "c11"))
        if asof is None:
            return "沒有解決日（asof），核不了查詢時間"
        lo, hi = _day_start(_detected(err)), _day_start(asof) + timedelta(days=1)
        ok: dict[str, str] = {}
        for c in evidence.get("checks") or ():
            src = str(c.get("source"))
            if c.get("result") != "none" or src not in srcs:
                continue
            qa, f, sha = c.get("queried_at"), c.get("response_file"), c.get("response_sha256")
            if not qa or not f or not sha:
                return f"{src} 的查詢要附 queried_at、response_file、response_sha256（M-m）"
            try:
                t = _parse_ts(str(qa))
            except (ValueError, ForwardError) as x:
                return f"{src} 的 queried_at 不合格：{x}"
            if not (lo <= t < hi):
                return (f"{src} 的查詢時間 {qa} 要在錯誤偵測日 {_detected(err)} 以後、解決日 {asof} 以內（M-m）")
            if responses is None or str(f) not in responses:
                return f"沒有 {src} 的查詢回應檔 {f}，核不了 sha256（M-m）"
            if _sha(bytes(responses[str(f)])) != str(sha):
                return f"{src} 的查詢回應檔 {f} 重算 sha256 對不上（M-m）"
            ok.setdefault(src, str(sha))
        if len(ok) >= 2 and len(set(ok.values())) == len(ok):
            return None
        if len(ok) >= 2:
            return "不同來源附的是同一份查詢回應檔（M-m）"
        return f"要 2 個不同的登記來源（{sorted(srcs)}）都確認沒有，只有 {sorted(ok)}"
    if reason == "r_fixed":
        exps = _need(reg, "experiments", "reg")
        st = str(err.get("strategy"))
        t0 = _need(_need(exps, st, "experiments"), "t0", st) if st != "all" else \
            min(_need(e, "t0", k) for k, e in exps.items())  # "all"：取最早的 T0（最嚴）
        if events is None:
            return "沒有事件檔，算不了第一次用到那段帳本的判定（M-n）"
        if asof is None:
            return "沒有解決日（asof），核不了修正時間"
        fu = first_use_date(events, st)
        fu_ts = _day_start(fu).isoformat() if fu else None
        try:
            if "first_use_time" in evidence:
                g = evidence["first_use_time"]
                g_day = None if g is None else _parse_ts(str(g)).astimezone(_TPE).date().isoformat()
                if g_day != fu:
                    return (f"給的 first_use_time {g} 和事件檔算的不同（該策略最早的判定事件：{fu or '沒有'}）（M-n）")
            if _parse_ts(evidence["commit_time"]) >= _day_start(asof) + timedelta(days=1):
                return f"修正 commit {evidence['commit_time']} 晚於解決日 {asof}"
            ok = r_fix_ok(evidence["test_result_old"], evidence["test_result_new"], evidence["commit_time"],
                          fu_ts, evidence.get("test_data_through"), t0)
        except (KeyError, ValueError, ForwardError) as x:
            return f"修正證據不完整：{x}"
        return None if ok else "修正不合格（M3）：照兩版取較嚴，這筆不算解決"
    return f"不認得的解決條件 {reason}"


def resolution_event(errors: Sequence[Mapping], target_id: str, reason: str, evidence: Mapping, reg: Mapping,
                     asof: str, nav: pd.Series | None = None, actions: Sequence[Mapping] | None = None,
                     responses: Mapping[str, bytes] | None = None) -> dict:
    """S5：唯一產生 error_resolved 事件的地方。條件不成立 → ForwardError（不准手動標解決）。
    errors＝當時的事件檔（r_fixed 從這裡算 first_use_time，M-n）；responses＝confirmed_none 的查詢回應檔 bytes（M-m）。
    解決日 asof 不能早於錯誤事件的 detected_on（S6）。
    dedup_key＝(strategy, error_resolved, 原事件 event_id)；values 記 resolves、reason、evidence。"""
    by_id = {_eid(e): e for e in errors}
    err = by_id.get(str(target_id))
    if err is None:
        raise ForwardError(f"找不到要解決的事件 {target_id}")
    if str(asof) < _detected(err):
        raise ForwardError(f"{target_id} 是 {_detected(err)} 才偵測到的，不能在 {asof} 解決（S6）")
    why = resolution_check(err, reason, evidence, reg, nav, actions, asof=asof, events=errors, responses=responses)
    if why:
        raise ForwardError(f"{target_id} 不能標已解決：{why}")
    ev = {"dedup_key": [err.get("strategy"), RESOLVED_KIND, str(target_id)], "supersedes": None,
          "strategy": err.get("strategy"), "kind": RESOLVED_KIND, "trigger_date": err.get("trigger_date"),
          "detected_on": asof, "values": {"resolves": str(target_id), "reason": reason, "evidence": dict(evidence)},
          "thresholds": None, "registration_sha": err.get("registration_sha", ""), "ledger_sha": None,
          "after_the_fact": False}
    ev["event_id"] = _event_id(ev)
    return ev


def replay_error_event(recon_event: Mapping, test_id: str, test_result_locked: bool, asof: str) -> dict:
    """S5：對帳差異追查後確認是 R 本身錯 → 記 replay_error（指向那筆 reconcile_mismatch）。要有一個在鎖定版
    失敗的測試（test_result_locked＝False）；只是對帳對不上不算。"""
    if recon_event.get("kind") != "reconcile_mismatch":
        raise ForwardError("replay_error 只能指向 reconcile_mismatch 事件")
    if test_result_locked is not False or not test_id:
        raise ForwardError("確認 R 本身錯要附一個在鎖定版失敗的測試（2.2：查出是 R 錯才影響 E9）")
    ev = {"dedup_key": [recon_event.get("strategy"), "replay_error", recon_event.get("trigger_date")],
          "supersedes": None, "strategy": recon_event.get("strategy"), "kind": "replay_error",
          "trigger_date": recon_event.get("trigger_date"), "detected_on": asof,
          "values": {"from_event": _eid(recon_event), "test": str(test_id), "test_result_locked": False},
          "thresholds": None, "registration_sha": recon_event.get("registration_sha", ""), "ledger_sha": None,
          "after_the_fact": False}
    ev["event_id"] = _event_id(ev)
    return ev


def c11_cutoff(calendar: Iterable[str], win_end: str, asof: str, grace: int) -> tuple[str, str | None]:
    """S6：C11 只看 detected_on ≤ min(asof, F) 的事件，F＝T_end 後第 grace（undetermined_grace_days）個交易日。
    回傳 (cutoff, F)；日曆還沒到 F → F＝None、cutoff＝asof。"""
    after = sorted(d for d in {str(x) for x in calendar} if d > win_end)
    f = after[grace - 1] if grace >= 1 and len(after) >= grace else None
    return (min(str(asof), f) if f else str(asof)), f


def _c11_mine(e: Mapping, exp_id: str, win: Window) -> bool:
    return e.get("strategy") in (exp_id, "all") and _in_window(_c11_day(e, "trigger_date"), win)


def c11_late_events(events: Sequence[Mapping], exp_id: str, win: Window, cutoff: str, asof: str) -> list[Mapping]:
    """S6：cutoff 之後（≤ asof）才產生的 C11 錯誤事件和 error_resolved：不改已定案的判定，只列在報告提醒。"""
    return [e for e in events if (e.get("kind") in C11_ERROR_KINDS or e.get("kind") == RESOLVED_KIND)
            and _c11_mine(e, exp_id, win) and cutoff < _detected(e) <= str(asof)]


def c11_unresolved_events(events: Sequence[Mapping], reg: Mapping, exp_id: str, win: Window,
                          nav: pd.Series | None = None, actions: Sequence[Mapping] | None = None, *,
                          cutoff: str, responses: Mapping[str, bytes] | None = None) -> list[str]:
    """C11「窗內沒有未解決的程式或資料錯誤事件」由這裡從事件檔算（M-h、S5、S6）。
    S6：只看 detected_on ≤ cutoff（＝min(asof, F)，c11_cutoff 算）的事件——錯誤事件、error_resolved、同鍵更正都一樣；
    cutoff 之後才產生的不改判定（判定時還不知道、或 F 已定案）。相關事件沒有 detected_on → ForwardError。
    錯誤事件＝kind 在 c11.error_kinds（要剛好是 C11_ERROR_KINDS）、屬於這個實驗或 "all"、trigger_date 在 (T0, T_end]。
    同鍵更正（supersedes）只是換成新版那筆，新版照樣要解決；「已解決」＝有一筆 error_resolved 指向它
    （values.resolves＝它的 event_id），而且解決條件用這次判定的 R 淨值、R 除權息、cutoff 時的事件檔、
    查詢回應檔（responses）重核仍成立；解決日不能早於錯誤的偵測日。
    error_resolved 指向不存在或不是錯誤的事件、或條件重核不成立 → ForwardError（不准手動標解決）。
    回傳未解決的 event_id（排序）。"""
    kinds = c11_kinds(reg)
    cutoff = str(cutoff)
    replaced = {str(e["supersedes"]) for e in events if e.get("supersedes") and e.get("kind") != RESOLVED_KIND
                and _detected(e) <= cutoff}
    errs: dict[str, Mapping] = {}
    for e in events:
        if e.get("kind") in kinds and _c11_mine(e, exp_id, win) and _detected(e) <= cutoff:
            errs[_eid(e)] = e
    all_errs = {_eid(e): e for e in events if e.get("kind") in C11_ERROR_KINDS}
    known = [e for e in events if not e.get("detected_on") or str(e["detected_on"]) <= cutoff]
    resolved: set[str] = set()
    for r in events:
        if r.get("kind") != RESOLVED_KIND:
            continue
        v = r.get("values") or {}
        tid = str(v.get("resolves"))
        if tid not in all_errs:
            raise ForwardError(f"error_resolved {_eid(r)[:12]} 指向的 {tid} 不是事件檔裡的錯誤事件")
        if _detected(r) > cutoff or tid not in errs:
            continue
        if _detected(r) < _detected(errs[tid]):
            raise ForwardError(f"error_resolved {_eid(r)[:12]} 的解決日 {_detected(r)} 早於錯誤的偵測日 "
                               f"{_detected(errs[tid])}（S6）")
        why = resolution_check(errs[tid], str(v.get("reason")), v.get("evidence") or {}, reg, nav, actions,
                               asof=_detected(r), events=known, responses=responses)
        if why:
            raise ForwardError(f"error_resolved {_eid(r)[:12]}（{tid}）重核不成立：{why}")
        resolved.add(tid)
    return sorted(eid for eid in errs if eid not in replaced and eid not in resolved)


def _trig_key(t: Trigger) -> tuple:
    return (t.kind, t.date, t.bench or "")


def e9_verdict(inputs: Mapping, reg: Mapping) -> Verdict:
    """3.3 E9 期滿判定（只報告）。

    inputs：exp_id、asof、calendar（交易日曆，要到 asof）、nav（R 單位淨值；core_satellite＝整個帳戶）、
    bench_nav（{基準: Series}）、fills（R 那份的原始成交；core_satellite＝個股那份）：每筆 {date, sid, side, shares, price,
    fee（round_trips 用）, sim_price, slip_model, board_shares／odd_shares（或舊格式 odd_lot 布林）,
    official_open（None＝拿不到）, open_source（official_open 有值時必填）}、divs、marks、exit_cost（round_trips 用）、
    track（"new"｜"etf_recovery"）、ledgers（{locked, current} 兩版 R 帳本，C2 用）、
    dist_bytes（分布結果檔原始 bytes，核 dist_sha 後讀 p10、mdd_bt；恢復欄不看 C5～C9 時可不給）；
    選填：web（{fills, skipped} 網站帳戶，C10 用）、r_skipped（R 沒成交的單）、events（事件檔，C11 用）、c11_responses（{response_file: bytes}，
    confirmed_none 查詢回應檔，M-m 重算 sha 用）、
    nav_history／bench_history（實際下單 E10 落後 (b) 要的 T0 前 R 重放淨值）、dd_limit_live（2 個以上實際下單時的 D_i）、
    r_fix_pending（M3 合格修正待跑）、linked（連動對象的 Verdict）。
    只拿來核對、不採用（M-h；給了和重算不同 → ForwardError）：window、days_since_end、c2、p10、e10_triggers、
    c10_ok、c11_unresolved、exec。

    M-h：window 由 calendar 重算；days_since_end 由日曆算；C2 由兩版帳本的 ledger_sha 和登記快照 sha 算；
        p10、mdd_bt 從核過 dist_sha 的分布結果檔讀；C9 由這裡呼叫 e10_check（月底由日曆算、asof＝T_end）；
        C10 由網站帳戶的成交、原因碼和 R 的訊號比對；C11 由事件檔和登記 c11.error_kinds 算。
    M-l：nav、fills、r_skipped 要等於核過 C2 的那本帳（ledgers.locked；兩版並報時現行版那次綁 ledgers.current，
        由 e9_two_versions 設 ledger_version）：nav 每天的值、每筆成交帳本有的欄位、沒成交的單都一樣，不同 → ForwardError；
        沒給就直接從帳本取。
    S5：C11 只算 c11.error_kinds（＝C11_ERROR_KINDS：data_gap、missing_action_suspect、replay_error；不含
        reconcile_mismatch、data_revised）；「已解決」＝有 error_resolved 指向它、而且條件用這次的帳本重核成立；
        未解決 → C11 無法判定（undetermined，原因不是策略本身），不是不過。
    S6：C11 只看 detected_on ≤ min(asof, F) 的事件（錯誤、error_resolved、同鍵更正都一樣），F＝T_end 後第
        undetermined_grace_days 個交易日；asof ≥ F 以 F 那天為準（那時仍未解決 → 最終 undetermined、建議移除，
        之後才解決也不翻成 pass）；F 之後的錯誤或解決只記在 notes、dropped["c11_events"]，不改定案。
        不能在這裡重算的：official_open（第二來源，C4 核來源 id）、
        網站帳戶的成交（資料庫，1 月 forward_io 讀）、T0 前歷史淨值（要整段 R 重放資料）、dd_limit_live
        （account_policy 的 D_i）；這幾項沒給 → 該條沒有證據（要過的條不過）或拒絕判定。

    S1：C4 由這裡用登記檔的 c4_tol、c4_rule、c4_ci_level 重算；is_new 由 track 推（new → True、etf_recovery → False）；
        來源由 sources[exp_id] 決定（c4_sources）；呼叫端給的 exec 和重算的不同 → ForwardError。
    S2：交易（C3、C5）和 C4 只用 (T0, T_end] 的成交（round_trips 的 end＝T_end：窗末未平倉照 T_end 收盤估值）；
        E10 觸發只取 (T0, T_end]；窗外的丟掉，記在 Verdict.dropped 和 notes。
    days_since_end＝T_end 之後已過的交易日數，不含 T_end 本身（T_end 隔天＝1）；≥ undetermined_grace_days → 最終（L7）。
    網站對帳、即時運行都不進來（D10）。"""
    require_frozen(reg)
    for k in _E9_REFUSED_INPUTS:
        if k in inputs:
            raise ForwardError(f"e9_verdict 不收呼叫端算好的 {k}：交易由這裡從原始成交、限在窗內算（S2）")
    th = _sec(reg, "thresholds")
    exp_id = inputs["exp_id"]
    exp = _Req(exp_id, _need(_need(reg, "experiments", "reg"), exp_id, "experiments"))
    if "calendar" not in inputs:
        raise ForwardError("e9_verdict 要交易日曆 calendar：窗、期滿後天數、月底都由這裡算（M-h）")
    cal = sorted({str(d) for d in inputs["calendar"]})
    win = window(exp_id, reg, cal)
    given_win = inputs.get("window")
    if given_win is not None:
        if given_win.exp_id != exp_id:
            raise ForwardError(f"window 是 {given_win.exp_id} 的，不是 {exp_id}")
        if given_win != win:
            raise ForwardError(f"呼叫端給的 window（{given_win.start}～{given_win.end}）和登記檔、日曆重算的"
                               f"（{win.start}～{win.end}）不同")
    asof = inputs["asof"]
    if asof < win.end:
        return Verdict("pending", {}, ("還沒到期",))
    since_end = days_after(cal, win.end, asof)
    if "days_since_end" in inputs and inputs["days_since_end"] != since_end:
        raise ForwardError(f"呼叫端給的 days_since_end {inputs['days_since_end']} 和日曆算的 {since_end} 不同")
    e9_type = _e9_type(exp)
    track = inputs["track"]
    if track not in ("new", "etf_recovery"):
        raise ForwardError(f"track 只能 new／etf_recovery：{track}")
    notes = []
    if track == "etf_recovery" and not _need(exp, "etf_type", exp_id):
        track = "new"
        notes.append("etf_type 不是 true：退回後恢復照完整 E9（e9_type 欄），不走 adv3 2.3 寬鬆欄")
    recovery = track == "etf_recovery"
    grace = _need(th, "undetermined_grace_days", "thresholds")
    checks: dict[str, dict] = {}
    reasons: list[str] = []

    # M-l：判定用的 nav、fills、r_skipped 綁到核過 C2 的那本帳（ledgers.locked）
    c2 = c2_from_ledgers(inputs.get("ledgers"), reg, exp_id)
    ver = inputs.get("ledger_version", "locked")  # 2.3 兩版並報時，現行版那次判定綁 current（e9_two_versions 設）
    if ver not in ("locked", "current"):
        raise ForwardError(f"ledger_version 只能 locked／current：{ver}")
    lk = locked_parts(inputs["ledgers"][ver], exp_id)
    inputs = dict(inputs)
    if inputs.get("nav") is None:  # 沒給 → 直接用核過 C2 的那本帳
        inputs["nav"] = lk["nav"]
    if inputs.get("fills") is None:  # 沒給 → 帳本的成交（沒有第二來源開盤價：C4 算未驗）
        inputs["fills"] = [dict(f) for f in lk["fills"]]
    r_skipped = bind_to_locked(inputs, lk)
    # S2：窗外資料丟掉並記錄
    all_fills = list(inputs["fills"])
    late_fills = [f for f in all_fills if str(f["date"]) > win.end]
    fills = [f for f in all_fills if str(f["date"]) <= win.end]
    all_trig = list(inputs.get("e10_triggers") or ())
    out_trig = [t for t in all_trig if not _in_window(t.date, win)]
    dropped = {}
    if late_fills:
        dropped["fills"] = {"n": len(late_fills), "dates": sorted({str(f["date"]) for f in late_fills})}
        notes.append(f"T_end（{win.end}）之後的成交 {len(late_fills)} 筆不進判定（S2）")
    if out_trig:
        dropped["e10_triggers"] = {"n": len(out_trig), "dates": sorted({t.date for t in out_trig})}
        notes.append(f"窗外的 E10 觸發 {len(out_trig)} 筆不進 C9（S2）")

    # C1：每個交易日都有 R 淨值
    nav = _series(inputs["nav"], "nav")
    missing = [d for d in win.days if d not in nav.index or pd.isna(nav.get(d))]
    checks["C1"] = _chk(True, True, not missing, len(missing), 0)
    if "c2" in inputs and inputs["c2"] != c2:
        raise ForwardError(f"呼叫端給的 C2 {inputs['c2'].state} 和兩版帳本重算的 {c2.state} 不同")
    checks["C2"] = _chk(True, True, c2.state != "broken", c2.state, None,
                        "帳本不同只觸發兩版並報" if c2.state == "two_versions" else "")
    final = since_end >= grace  # T_end 後第 grace 個交易日仍無法判 → 最終
    if missing or c2.state == "broken" or inputs.get("r_fix_pending"):
        why = ("R 淨值缺 %d 天" % len(missing)) if missing else (
            "設定快照 hash 變了（R 程式錯）" if c2.state == "broken" else "R 程式修正中")
        if final:
            reasons.append(f"無法判定；照共識不延期，建議移除；原因不是策略本身（{why}）；要不要移除由你決定")
        else:
            reasons.append(f"等資料或修正：{why}")
        return Verdict("undetermined", checks, tuple(reasons), final, tuple(notes), None, dropped)

    nav = nav.loc[list(win.days)].astype(float)
    s, e = win.start, win.end
    trades = round_trips(fills, inputs["divs"], inputs["marks"], s, e, inputs["exit_cost"])
    benches = list(_need(exp, "benchmarks", exp_id))

    # C3（只數賣出成交日在窗內的已平倉）
    nc = n_closed(trades)
    c3_applies = (e9_type != "etf") and not recovery
    checks["C3"] = _chk(c3_applies, c3_applies, (nc >= th["c3_min_trades"]) if c3_applies else None,
                        nc, th["c3_min_trades"])
    # C4（S1：參數全從登記檔，is_new 由 track 推，來源由登記檔決定）
    verifiable, src_ids, src_why = c4_sources(reg, exp_id, e9_type)
    win_fills = [f for f in fills if _in_window(f["date"], win)]
    opens, foreign = [], 0
    for f in win_fills:
        o = f.get("official_open")
        if o is not None:
            if "open_source" not in f or f["open_source"] is None:
                raise ForwardError(f"{f['date']} {f['sid']} 有 official_open 卻沒寫 open_source")
            if str(f["open_source"]) not in src_ids:
                foreign += 1  # 不是登記檔指名（或是同源）的來源 → 這筆算未驗
                o = None
        opens.append(o)
    ex = exec_check(win_fills, opens, th["c4_tol"], th["c4_rule"], not recovery, th["c4_ci_level"], verifiable)
    given = inputs.get("exec")
    if given is not None and given != ex:
        raise ForwardError("呼叫端給的 ExecCheck 和用登記檔 c4_tol／c4_rule／c4_ci_level、track 推出的 is_new、"
                           f"登記來源重算的不同：給的 {given}，重算 {ex}")
    c4_note = ex.reason or ""
    if not verifiable:
        c4_note = f"{src_why}；{c4_note}" if c4_note else src_why
    if foreign:
        c4_note += f"（{foreign} 筆開盤價不是登記指名的來源，算未驗）"
    c4_req = e9_type == "etf" or recovery
    checks["C4"] = _chk(True, c4_req, {"pass": True, "fail": False, "unverified": None}[ex.state],
                        ex.mean_abs_d, th["c4_tol"], c4_note)
    # C5～C9
    if not recovery:
        de = dist_entry(inputs.get("dist_bytes"), reg, exp_id)
        p10 = _need(de, "p10", f"分布結果檔 {exp_id}")
        if "p10" in inputs and _canon(inputs["p10"]) != _canon(p10):
            raise ForwardError(f"呼叫端給的 p10 {inputs['p10']} 和分布結果檔（dist_sha 核過）的 {p10} 不同")
        pf = profit_factor(trades)
        checks["C5"] = _chk(True, True, pf is not None and pf >= th["c5_min_pf"], pf, th["c5_min_pf"],
                            "PF 無值（0 筆或全 0）→ 不過" if pf is None else "")
        r = float(nav[e] / nav[s] - 1)
        cg = cagr(nav, s, e)
        checks["C7"] = _chk(True, True, r >= p10["R"], r, p10["R"])
        for b in benches:
            bn = _series(inputs["bench_nav"][b], b)
            cb = cagr(bn, s, e)
            checks[f"C6:{b}"] = _chk(True, True, half_rule(cg, cb, th["c6_rule"], th["c6_mult"]), cg, cb)
            xb = r - float(bn[e] / bn[s] - 1)
            checks[f"C8:{b}"] = _chk(True, True, xb >= p10["excess"][b], xb, p10["excess"][b])
        # C9（M-h）：E10 觸發由這裡呼叫 e10_check 重算（月底由日曆算、asof＝T_end），呼叫端給的只核對
        kind = _need(exp, "kind", exp_id)
        nh, bh = inputs.get("nav_history"), inputs.get("bench_history") or {}
        if kind != "paper" and (nh is None or not all(b in bh for b in benches)):
            raise ForwardError(f"{exp_id} 是實際下單：E10 落後 (b) 要 T0 前歷史（nav_history、每個基準的 bench_history，"
                               "R 重放「全部跟規則」帳戶和 hold0050），e9_verdict 沒辦法自己重算這段")
        e10_nav = _series(inputs["nav"], "nav")
        e10_bench = {b: _series(inputs["bench_nav"][b], b) for b in benches}
        hist_days: list[str] = []
        if nh is not None:
            h = _series(nh, "nav_history")
            if len(h) and h.index[-1] > win.start:
                raise ForwardError("nav_history 只能是 T0（含）以前的 R 重放淨值")
            hist_days = list(h.index)
            # T0 以前的歷史接上：用 T0 那天的比例把前瞻淨值接到歷史尾端
            if win.start in h.index:
                e10_nav = pd.concat([h[h.index < win.start], e10_nav * float(h[win.start]) / float(e10_nav[win.start])])
            for b in benches:
                if b in bh:
                    hb = _series(bh[b], b)
                    if win.start in hb.index:
                        e10_bench[b] = pd.concat([hb[hb.index < win.start],
                                                  e10_bench[b] * float(hb[win.start]) / float(e10_bench[b][win.start])])
        e10_in = {"exp_id": exp_id, "nav": e10_nav, "bench_nav": e10_bench, "fills": fills, "divs": inputs["divs"],
                  "marks": inputs["marks"], "exit_cost": inputs["exit_cost"],
                  "month_ends": complete_month_ends(set(cal) | set(hist_days))}
        if kind == "paper":
            e10_in["mdd_bt"] = _need(de, "mdd_bt", f"分布結果檔 {exp_id}")
        elif not _need(exp, "single_live", exp_id):
            if inputs.get("dd_limit_live") is None:
                raise ForwardError(f"{exp_id} 是 2 個以上實際下單之一：要給 dd_limit_live（account_policy 的 D_i）")
            e10_in["dd_limit_live"] = inputs["dd_limit_live"]
        e10 = e10_check(e10_in, reg, win.end)
        trig = [t for t in e10.triggers if _in_window(t.date, win)]
        if "e10_triggers" in inputs:
            given_in = sorted(_trig_key(t) for t in all_trig if _in_window(t.date, win))
            if given_in != sorted(_trig_key(t) for t in trig):
                raise ForwardError(f"呼叫端給的窗內 E10 觸發 {given_in} 和重算的 {[_trig_key(t) for t in trig]} 不同")
        checks["C9"] = _chk(True, True, not trig, len(trig), 0,
                            "；".join(f"{t.kind} {t.date}" + (f"（{t.bench}）" if t.bench else "") for t in trig))
    elif "e10_triggers" in inputs and [t for t in all_trig if _in_window(t.date, win)]:
        raise ForwardError("退回後恢復欄不看 C9，不收窗內 E10 觸發")
    # C10、C11（M-a：要過時沒資料 → 不過，D7「沒有證據不算過」；undetermined 只來自 R 或 C4 第 2 步）
    # M-h：兩條都由這裡從原始資料算，呼叫端給的 c10_ok、c11_unresolved 只核對；沒給原始資料就不收它們
    web = inputs.get("web")
    c10_missing: list[dict] = []
    if web is not None:
        c10, c10_missing = c10_signals_followed(fills, r_skipped, web, win)
    else:
        c10 = None
    if "c10_ok" in inputs:
        if web is None:
            raise ForwardError("不收單獨一個 c10_ok：要給網站帳戶的成交、原因碼（web），由這裡比對（M-h）")
        if bool(inputs["c10_ok"]) != c10:
            raise ForwardError(f"呼叫端給的 c10_ok {inputs['c10_ok']} 和重算的 {c10} 不同")
    events = inputs.get("events")
    # S6：C11 只看 detected_on ≤ min(asof, F)；F＝T_end 後第 grace 個交易日。F 之後的錯誤或解決只列提醒、不改定案
    c11_cut, c11_f = c11_cutoff(cal, win.end, asof, grace)
    c11 = c11_unresolved_events(events, reg, exp_id, win, nav=_series(inputs["nav"], "nav"),
                                actions=lk["actions"], cutoff=c11_cut,
                                responses=inputs.get("c11_responses")) if events is not None else None
    if events is not None:
        late = c11_late_events(events, exp_id, win, c11_cut, asof)
        if late:
            dropped["c11_events"] = {"n": len(late), "ids": sorted(_eid(e) for e in late), "cutoff": c11_cut}
            notes.append(f"T_end 後第 {grace} 個交易日（{c11_f}）已定案：之後才產生的 C11 錯誤或解決事件 {len(late)} 筆"
                         f"（{'、'.join(sorted(_eid(e)[:12] for e in late))}）不改判定，只列提醒；"
                         "已建議移除的要恢復，得重走一個新的恢復窗（S6）")
    if "c11_unresolved" in inputs:
        if events is None:
            raise ForwardError("不收單獨的 c11_unresolved：要給事件檔（events），由這裡算（M-h）")
        g = sorted(str(x.get("event_id") if isinstance(x, Mapping) else x) for x in inputs["c11_unresolved"])
        if g != c11:
            raise ForwardError(f"呼叫端給的 c11_unresolved {g} 和事件檔重算的 {c11} 不同")
    checks["C10"] = _chk(True, recovery, c10 if c10 is not None else False, len(c10_missing), 0,
                         "" if c10 is not None else "沒有資料：沒有證據不算過（D7）")
    # S5：未解決的錯誤事件是 R 本身（資料缺、漏除權息、R 程式錯）的問題 → 那條「無法判定」（3.3：undetermined
    # 只來自 R 本身），不是不過；沒有事件檔 → 沒有證據不算過（D7）
    checks["C11"] = _chk(True, recovery, (None if c11 else True) if c11 is not None else False,
                         len(c11) if c11 is not None else None, 0,
                         ("" if not c11 else "未解決：" + "、".join(x[:12] for x in c11) + "（原因不是策略本身）")
                         if c11 is not None else "沒有事件檔：沒有證據不算過（D7）")
    # 連動
    link_to = exp.get("linked_to")
    if link_to:
        lv: Verdict | None = inputs.get("linked")
        if lv is None:
            raise ForwardError(f"{exp_id} 要連動 {link_to} 的判定")
        checks[f"LINK:{link_to}"] = _chk(True, True, {"pass": True, "fail": False}.get(lv.state), lv.state, None)

    failed = [k for k, c in checks.items() if c["required"] and c["pass"] is False]
    unknown = [k for k, c in checks.items() if c["required"] and c["pass"] is None]
    if failed:
        state = "fail"
        reasons.append("沒過：" + "、".join(failed))
        if "comp" in benches and "0050" in benches:
            only_0050 = all(k.endswith(":0050") and checks.get(k.rsplit(":", 1)[0] + ":comp", {}).get("pass")
                            for k in failed)
            if only_0050:
                reasons.append(CS_REASON)
    elif unknown:
        state = "undetermined"
        if "C4" in unknown:
            reasons.append(f"C4 未驗：{c4_note or '第二來源開盤價缺'}；有 {ex.n} 筆成交、{ex.n_v} 筆可核對")
        if "C11" in unknown:
            reasons.append(f"C11 有 {len(c11 or ())} 筆未解決的資料或 R 程式錯誤事件，等解決才判；原因不是策略本身")
        for k in unknown:
            if k.startswith("LINK:"):
                reasons.append(f"連動的 {k.split(':', 1)[1]} 無法判定")
        if final:
            reasons.append("照共識不延期，建議移除；原因不是策略本身；要不要移除由你決定")
    else:
        state = "pass"
    if state != "undetermined":
        final = True
    return Verdict(state, checks, tuple(reasons), final, tuple(notes), ex, dropped)


def e9_two_versions(inputs_locked: Mapping, inputs_current: Mapping, reg: Mapping) -> tuple[Verdict, dict | None]:
    """2.3：帳本不同 → 新舊兩版都判；一致照報，翻盤取較嚴並回傳 two_version_verdict 事件內容。"""
    # M-l：兩次判定用同一對帳本（ledger_sha 一樣），鎖定版那次綁 locked、現行版那次綁 current
    pair = [tuple(_ledger_parts(x["ledgers"][k], f"ledgers.{k}")[0] for k in ("locked", "current"))
            for x in (inputs_locked, inputs_current)]
    if pair[0] != pair[1]:
        raise ForwardError("兩版判定要用同一對 R 帳本（ledgers 的 ledger_sha 不同）")
    for x, want in ((inputs_locked, "locked"), (inputs_current, "current")):
        if x.get("ledger_version", want) != want:
            raise ForwardError(f"兩版判定的 ledger_version 要是 {want}")
    a = e9_verdict(dict(inputs_locked, ledger_version="locked"), reg)
    b = e9_verdict(dict(inputs_current, ledger_version="current"), reg)
    if a.state == b.state:
        return a, None
    pick = stricter(a, b)
    return pick, {"kind": "two_version_verdict", "values": {"locked": a.state, "current": b.state,
                                                             "used": pick.state}}


def e10_check(inputs: Mapping, reg: Mapping, asof: str) -> E10Result:
    """3.4 E10（只報告）。

    inputs：exp_id、nav（日單位淨值；模擬實驗從 T0 起；實際下單可含 T0 前歷史）、bench_nav、
    fills、divs、marks、exit_cost、month_ends（月底交易日清單，含 T0 前）、
    mdd_bt（模擬實驗必填）；實際下單另有 dd_limit_live（2 個以上實際下單策略時的 D_i）。"""
    require_frozen(reg)
    th = _sec(reg, "thresholds")
    exp_id = inputs["exp_id"]
    exp = _Req(exp_id, _need(_need(reg, "experiments", "reg"), exp_id, "experiments"))
    kind = _need(exp, "kind", exp_id)
    t0 = _need(exp, "t0", exp_id)
    nav = _series(inputs["nav"], "nav").astype(float)
    nav = nav[nav.index <= asof]
    mes = list(inputs["month_ends"])
    triggers: list[Trigger] = []
    checks: dict = {}

    # 跌幅（每交易日收盤）
    fwd = nav[nav.index >= t0]
    fwd = fwd / float(fwd.iloc[0])
    dds = fwd / fwd.cummax() - 1
    if kind == "paper":
        line = dd_line(inputs["mdd_bt"], th["dd_mult"])
    elif _need(exp, "single_live", exp_id):
        line = None  # account_policy demotion.single_live_strategy：不設單策略跌幅線
    else:
        line = DdLine(float(inputs["dd_limit_live"]), float(inputs["dd_limit_live"]) <= -1.0)
    checks["dd"] = {"value": float(dds.min()) if len(dds) else 0.0, "limit": line.limit if line else None,
                    "impossible": bool(line.impossible) if line else None}
    if line is not None and not line.impossible:
        hit = dds[dds < line.limit]
        if len(hit):
            triggers.append(Trigger("dd", hit.index[0], float(hit.iloc[0]), line.limit))

    # 滾動 PF（每月底）
    pf_last = None
    for m in [x for x in mes if t0 < x <= asof]:
        pc = rolling_pf(inputs["fills"], inputs["divs"], inputs["marks"], m, t0, th["pf_window_months"],
                        th["min_trades"], th["pf_min"], mes, inputs["exit_cost"])
        pf_last = pc
        if pc.triggered and not any(t.kind == "pf12" for t in triggers):
            triggers.append(Trigger("pf12", m, pc.pf, th["pf_min"], None, f"已平倉 {pc.n_closed} 筆"))
    checks["pf12"] = {"value": pf_last.pf if pf_last else None, "n": pf_last.n_closed if pf_last else 0,
                      "min_trades": th["min_trades"]}

    # 落後（每月底；多個基準任一觸發）
    roll_floor = t0 if kind == "paper" else None
    la, lb = [], []
    for b in _need(exp, "benchmarks", exp_id):
        bn = _series(inputs["bench_nav"][b], b)
        lc = lag_checks(nav, bn, mes, t0, th["lag_pp"], th["lag_months"], th["roll_months"], asof, roll_floor)
        la.append({"bench": b, "streak": lc.a_streak, "value": lc.rows[-1]["excess_cum"] if lc.rows else 0.0})
        lb.append({"bench": b, "value": lc.b_last})
        by_m = {r_["month_end"]: r_ for r_ in lc.rows}
        if lc.a_first:
            triggers.append(Trigger("lag_a", lc.a_first, by_m[lc.a_first]["excess_cum"], -th["lag_pp"], b,
                                    f"連續 {th['lag_months']} 個月底"))
        if lc.b_first:
            triggers.append(Trigger("lag_b", lc.b_first, by_m[lc.b_first]["excess_roll"], -th["lag_pp"], b))
    checks["lag_a"] = la
    checks["lag_b"] = lb
    triggers.sort(key=lambda t: (t.date, t.kind, t.bench or ""))
    return E10Result(tuple(triggers), checks)


# ================================================================ 16：登記、修訂、凍結順序


def reg_sha_ok(reg_bytes: bytes, sha_file_text: str) -> bool:
    """2.3：r6_reg.sha256（一行 64 位 hex）＝登記檔 bytes 的 sha256。"""
    want = sha_file_text.strip().lower()
    if len(want) != 64 or any(c not in "0123456789abcdef" for c in want) or "\n" in want:
        return False
    return _sha(reg_bytes) == want


def load_registration(reg_bytes: bytes, sha_file_text: str) -> dict:
    """比對 sha 後才解析；不符 → 拒絕執行。"""
    if not reg_sha_ok(reg_bytes, sha_file_text):
        raise RegistrationError("登記檔 sha256 和 config/r6_reg.sha256 不符：拒絕執行")
    return json.loads(reg_bytes.decode("utf-8"))


def _get(d: Mapping, path: Sequence[str]):
    for k in path:
        if not isinstance(d, Mapping) or k not in d:
            return None
        d = d[k]
    return d


def amendment_ok(old_reg: Mapping, new_reg: Mapping) -> tuple[bool, list[str]]:
    """4.2 只准改嚴。回傳 (是否合格, 不合格的原因)。方向表只用內建唯讀的 DIRECTION_TABLE（呼叫端不能傳；M-g）。

    准：thresholds 照方向表改嚴（表外不准動）；experiments[*].benchmarks 只加不減；
    dist_sha、oc_sha、r_lock.ref_ledger_sha 從 null 填一次；amendments 只能在尾端加一筆（含 what、old、new、why、
    known_market_cutoff）；known_biases 只能在尾端加。其餘（T0、T_end、etf_type／e9_type、分布方法、成本、種子、
    快照、三份鎖登記值…）一律不准改。"""
    errs: list[str] = []
    direction_table = DIRECTION_TABLE
    old, new = json.loads(_canon(old_reg)), json.loads(_canon(new_reg))

    ot, nt = old.pop("thresholds", {}), new.pop("thresholds", {})
    if set(ot) != set(nt):
        errs.append(f"門檻欄位不准增減：{sorted(set(ot) ^ set(nt))}")
    for k in sorted(set(ot) & set(nt)):
        if ot[k] == nt[k]:
            continue
        dirn = direction_table.get(k)
        if dirn is None:
            errs.append(f"{k} 不在方向表，不准改")
        elif dirn not in ("up", "down"):
            errs.append(f"{k} 方向表寫錯：{dirn}")
        elif not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (ot[k], nt[k])):
            errs.append(f"{k} 不是數值")
        elif (dirn == "up" and nt[k] < ot[k]) or (dirn == "down" and nt[k] > ot[k]):
            errs.append(f"{k} 改鬆：{ot[k]} → {nt[k]}")
        elif k == "c6_mult" and nt.get("c6_rule") != "u1_ratio":
            # L5：literal 規則下基準 < 0 時倍數調高其實是改鬆；只有 u1_ratio（基準 ≤ 0 不看倍數）才保證調高是改嚴
            errs.append("c6_mult 只在 c6_rule＝u1_ratio 時准調高（literal 下基準為負時調高是改鬆）")

    oe, ne = old.pop("experiments", {}), new.pop("experiments", {})
    if set(oe) != set(ne):
        errs.append("實驗不准增減")
    for k in sorted(set(oe) & set(ne)):
        ob, nb = list(oe[k].pop("benchmarks", [])), list(ne[k].pop("benchmarks", []))
        if nb[:len(ob)] != ob:
            errs.append(f"{k} 基準只能加不能換或減")
        if oe[k] != ne[k]:
            diff = sorted(x for x in set(oe[k]) | set(ne[k]) if oe[k].get(x) != ne[k].get(x))
            errs.append(f"{k} 不准改：{diff}")

    for path in FILL_ONCE_PATHS:
        a, b = _get(old, path), _get(new, path)
        if a != b and a is not None:
            errs.append(f"{'.'.join(path)} 已填過，不准再改")
        if isinstance(old.get(path[0]), dict):
            old[path[0]].pop(path[1], None)
        if isinstance(new.get(path[0]), dict):
            new[path[0]].pop(path[1], None)

    oa, na = old.pop("amendments", []), new.pop("amendments", [])
    if na[:len(oa)] != oa or len(na) != len(oa) + 1:
        errs.append("amendments 要在尾端加剛好一筆")
    else:
        need = {"what", "old", "new", "why", "known_market_cutoff"}
        if not need <= set(na[-1]):
            errs.append(f"修訂紀錄缺 {sorted(need - set(na[-1]))}")
    ok_, nk = old.pop("known_biases", []), new.pop("known_biases", [])
    if nk[:len(ok_)] != ok_:
        errs.append("known_biases 只能加")
    if old != new:
        diff = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
        errs.append(f"不准改：{diff}")
    return (not errs), errs


def freeze_order_ok(dist_commit_tree_paths: Iterable[str]) -> bool:
    """4.3：步驟 2（填 dist_sha／oc_sha）的 commit 和祖先樹裡不得有前瞻結果檔。"""
    paths = {str(p).lstrip("./") for p in dist_commit_tree_paths}
    return not any(p in paths for p in FORWARD_RESULT_PATHS)


# ================================================================ 17：網站列、白話、事件


def _proposed(kind: str, e9: Verdict | None, e10: E10Result, recovery: bool) -> tuple[str | None, str | None]:
    """(proposed_status, proposal)。proposed_status 只用 status.py 的四種（L1）；proposal 說明是哪一種提議：
    e10_remove（模擬實驗觸發 E10 → 移除）、e10_demote（實際下單觸發 E10 → 退回模擬）、
    promotion_review（E9 過：可以開始談真錢，pass ≠ 晉升，還要晉升前置條件和使用者同意）、
    live_half（etf 退回後恢復欄過：建議半額恢復）、e9_remove（E9 不過或最終無法判定 → 建議移除）。"""
    if e10.triggers:
        return ("removed", "e10_remove") if kind == "paper" else ("paper", "e10_demote")
    if e9 is None or not e9.final or e9.state == "pending":
        return None, None
    if e9.state == "pass":
        return "live", ("live_half" if recovery else "promotion_review")
    return "removed", "e9_remove"


def status_row(e9: Verdict | None, e10: E10Result, meta: Mapping) -> dict:
    """5.1 forward_status.json 的一列。status 只來自 status.py（meta["status"]）；
    proposed_status 只在 E9 期滿或 E10 觸發時有值。"""
    win: Window = meta["window"]
    done, left = win.progress(meta["asof"])
    kind = meta["kind"]
    ex: ExecCheck | None = e9.exec if (e9 is not None and e9.exec is not None) else meta.get("exec")
    lr: LiveRun | None = meta.get("live_run")
    c2: C2Result | None = meta.get("c2")
    e9_state = "pending" if e9 is None else e9.state
    prog = [{"id": "C1", "value": done, "limit": win.n_days}]
    if meta.get("c3_limit") is not None:
        prog.append({"id": "C3", "value": meta.get("n_closed", 0), "limit": meta["c3_limit"]})
    first = e10.triggers[0] if e10.triggers else None
    proposed, proposal = _proposed(kind, e9, e10, bool(meta.get("recovery")))
    if proposed is not None and proposed not in STATUS_VALUES:
        raise ForwardError(f"proposed_status {proposed} 不在 status.py 的四種裡")
    row = {
        "id": meta["id"], "name": meta.get("name", meta["id"]), "kind": kind,
        "status": meta["status"], "recovery": bool(meta.get("recovery")),
        "proposed_status": proposed, "proposal": proposal,
        "window": {"start": win.start, "end": win.end, "trading_days_done": done, "trading_days_left": left},
        "data_through": meta.get("data_through", ""), "ledger": "replay",
        "live_run": {"L0": lr.l0 if lr else None, "live_days": lr.live_days if lr else 0,
                     "backfilled_days": lr.backfilled_days if lr else 0, "ratio": lr.ratio if lr else None,
                     "streak": lr.streak if lr else 0, "met": bool(lr.met) if lr else False},
        "e9": {"state": e9_state, "reason": e9.reason if e9 else "", "progress": prog,
               "final": bool(e9.final) if e9 else False,
               "failed": [k for k, c in (e9.checks.items() if e9 else []) if c["required"] and c["pass"] is False]},
        "e10": {"state": e10.state,
                "checks": [dict(id="dd", **e10.checks.get("dd", {})), dict(id="pf12", **e10.checks.get("pf12", {})),
                           {"id": "lag_a", "items": e10.checks.get("lag_a", [])},
                           {"id": "lag_b", "items": e10.checks.get("lag_b", [])}],
                "first_trigger": None if first is None else {"kind": first.kind, "date": first.date,
                                                              "value": first.value, "bench": first.bench},
                "triggers": [{"kind": t.kind, "date": t.date, "value": t.value, "limit": t.limit, "bench": t.bench}
                             for t in e10.triggers]},
        "c2": {"same_ledger": c2.same_ledger if c2 else True, "two_versions": bool(c2 and c2.state == "two_versions")},
        "oc": dict(meta.get("oc") or {"pass_if_edge": None, "pass_if_no_edge": None, "e10_false_kill": None}),
        "execution": {"state": ex.state if ex else None, "fills": ex.n if ex else 0, "verified": ex.n_v if ex else 0,
                      "mean_d": ex.mean_d if ex else None, "mean_abs_d": ex.mean_abs_d if ex else None,
                      "odd_lot_unverified": ex.odd_lot_unverified if ex else 0,
                      "skipped": dict(meta.get("skipped", {}))},
        "issues": list(meta.get("issues", [])),
        "backfilled_dates": list(meta.get("backfilled_dates", [])),
        "registration_sha": meta.get("registration_sha", ""),
        "disclosure": dict(meta.get("disclosure", {})),
        "live_streak_need": meta.get("live_streak_need"),
        "n_closed": meta.get("n_closed", 0), "c3_limit": meta.get("c3_limit"),
        "pace_note": meta.get("pace_note", ""),
        # L2：白話裡的月數從登記檔來（D1 改 12 個月時不會寫錯）；L3：事件要記當時的門檻
        "window_months": meta["window_months"], "pf_window_months": meta["pf_window_months"],
        "thresholds": dict(meta["thresholds"]),
    }
    row["needs_user"] = row["proposed_status"] is not None
    row["plain"] = plain_text(row)
    return row


def _md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}"


def _pct(x: float | None) -> str:
    return "（1 月算出）" if x is None else f"{x * 100:.0f}%"


def plain_text(row: Mapping) -> str:
    """5.2 白話說明（範本）。數字全從 row 來。"""
    name = row["name"]
    w = row["window"]
    lines: list[str] = []
    oc = row.get("oc") or {}
    disc = row.get("disclosure") or {}
    trig = row["e10"]["triggers"]
    e9 = row["e9"]
    if disc.get("show"):
        if row["id"] in ("breakout", "core_satellite"):
            if disc.get("d1_extended"):
                lines.append(f"延長到 {w['end'].replace('-', '/')}，粗估約五成到九成多的機會湊滿 {row.get('c3_limit')} 次。")
            else:
                lines.append(f"照現行規則，這兩個 {_md(w['end'])} 幾乎一定以『出場不到 {row.get('c3_limit')} 次』被建議移除。")
        if row["id"] == "qld_vol" and disc.get("d8_signed"):
            lines.append("QLD 版不看交易次數；能不能過，取決於報酬檢查和『模擬成交價對不對』，"
                         "後者要有第二家美股開盤價資料，找不到的話最多只能『無法判定』。")
        lines.append(f"就算策略真的跟回測一樣好，通過機會約 {_pct(oc.get('pass_if_edge'))}；"
                     f"完全沒優勢也有約 {_pct(oc.get('pass_if_no_edge'))} 會過——這套檢查分不太出好壞。")
    if row.get("backfilled_dates"):
        lines.append("這幾天是事後補算的。規則沒改所以照樣算數，但那幾天如果真要照做，當時其實沒有訊號可看。")
    for t in trig:
        if t["kind"] == "pf12" and row["kind"] == "paper":
            lines.append(f"{name}在 {_md(t['date'])} 碰到『最近 {row['pf_window_months']} 個月賺的不夠賠的』條件。"
                         f"參考：跟回測一樣好的策略，在這條也有約 {_pct(oc.get('e10_false_kill'))} 會碰到。"
                         "照事先定的規則建議移除這個模擬實驗；不影響真錢。你同意前網站照舊。")
        elif t["kind"] in ("lag_a", "lag_b") and row["kind"] == "live":
            lines.append(f"{name}（你真的在照做的）在 {_md(t['date'])} 碰到『落後 {t['bench']}』條件："
                         f"差距 {t['value'] * 100:.1f} 個百分點。照規則建議退回模擬 6 個月，那份錢照規則出場狀態放 0050"
                         "（不賣成現金）。你同意前什麼都不動。")
        elif row["kind"] == "paper":
            what = {"dd": "跌幅超過退場線", "lag_a": f"連續落後 {t['bench']}", "lag_b": f"近半年落後 {t['bench']}"}[t["kind"]]
            lines.append(f"{name}在 {_md(t['date'])} 碰到退場條件（{what}）。照事先定的規則建議移除這個模擬實驗；"
                         "不影響真錢。你同意前網站照舊。")
    if e9["state"] == "pending" and not trig:
        dd = row["e10"]["checks"][0]
        dd_txt = "跌幅那條因為回測本來就跌很深，實際上不會碰到；另外兩條目前沒碰到" if dd.get("impossible") \
            else "退場條件目前都沒碰到"
        n_txt = ""
        if row.get("c3_limit") is not None:
            n_txt = f"出場 {row.get('n_closed', 0)} 筆（期滿要 {row['c3_limit']} 筆{row.get('pace_note', '')}）。"
        lines.insert(0, f"{name}（模擬，不是真錢）：{_md(w['start'])} 起跑，跑了 {w['trading_days_done']} 個交易日，"
                        f"還有 {w['trading_days_left']} 天到 {_md(w['end'])}。{n_txt}退場條件：{dd_txt}。期滿才判定。")
    elif e9["state"] == "pass":
        need = row.get("live_streak_need")
        lines.append(f"{name}全部檢查都過。這只代表可以開始談要不要用真錢，不是建議投入。還要先：網站模擬帳戶即時跑滿"
                     f" {need} 個交易日……。這套檢查沒優勢時也有約 {_pct(oc.get('pass_if_no_edge'))} 會過。")
    elif e9["state"] == "fail" and row.get("recovery"):
        lines.append(f"{name}退回後的恢復檢查期滿沒過：{'、'.join(e9['failed'])}。照共識建議移除。{RECOVERY_REMOVED_MONEY}")
    elif e9["state"] == "fail":
        lines.append(f"{name}期滿沒過：{'、'.join(e9['failed'])}。照規則不延期，建議移除；要再試要等新的 {row['window_months']} 個月資料。")
        if CS_REASON in e9["reason"]:
            lines.append(CS_REASON)
    elif e9["state"] == "undetermined":
        ex = row["execution"]
        if ex.get("state") == "unverified":
            lines.append(f"{name}期滿無法判定：有 {ex['fills']} 筆成交，但只有 {ex['verified']} 筆找得到第二家開盤價可核對。"
                         "原因是資料供應，不是策略。照規則不延期，建議移除；原因不是策略本身；要不要移除由你決定。")
        else:
            lines.append(f"{name}期滿無法判定：{e9['reason']}")
        if row.get("recovery") and row.get("proposal") == "e9_remove":
            lines.append(RECOVERY_REMOVED_MONEY)
    return "\n".join(lines)


def _event_id(ev: Mapping) -> str:
    keep = {k: v for k, v in ev.items() if k not in ("event_id", "detected_on", "after_the_fact")}
    return _sha(_canon(keep))


def new_events(prev: Sequence[Mapping], row: Mapping, asof: str, ledger_sha_: str | None = None) -> list[dict]:
    """5.3 只能新增的事件。dedup_key＝(strategy, kind, trigger_date)；同鍵同內容 → 不重複；
    同鍵內容不同 → 新增一筆 supersedes 舊的 event_id。補跑天觸發的標 after_the_fact。"""
    cands = []
    for t in row["e10"]["triggers"]:
        cands.append({"kind": "e10_trigger", "trigger_date": t["date"], "values": t})
    if row["e9"]["state"] != "pending" and row["e9"].get("final"):
        cands.append({"kind": "e9_verdict", "trigger_date": row["window"]["end"],
                      "values": {"state": row["e9"]["state"], "reason": row["e9"]["reason"]}})
    if row["execution"].get("state") == "unverified":
        cands.append({"kind": "exec_unverified", "trigger_date": row["window"]["end"],
                      "values": {"fills": row["execution"]["fills"], "verified": row["execution"]["verified"]}})
    for x in row.get("extra_events", []):
        if x.get("kind") in _PROGRAM_ONLY_KINDS:
            raise ForwardError(f"{x.get('kind')} 只能由 resolution_event／replay_error_event 依條件產生（S5：不准手動標）")
        cands.append(dict(x))
    latest: dict[tuple, Mapping] = {}
    for p in prev:
        latest[tuple(p["dedup_key"])] = p
    bf = set(row.get("backfilled_dates", []))
    out = []
    for c in cands:
        key = (row["id"], c["kind"], c["trigger_date"])
        old = latest.get(key)
        if old is not None and _canon(old.get("values")) == _canon(c.get("values")):
            continue
        ev = {"dedup_key": list(key), "supersedes": old["event_id"] if old else None, "strategy": row["id"],
              "kind": c["kind"], "trigger_date": c["trigger_date"], "detected_on": asof,
              "values": c.get("values"), "thresholds": c.get("thresholds", row.get("thresholds")),
              "registration_sha": row.get("registration_sha", ""), "ledger_sha": ledger_sha_,
              "after_the_fact": c["trigger_date"] in bf}
        ev["event_id"] = _event_id(ev)
        latest[key] = ev
        out.append(ev)
    return out
