"""長期 × 量化帳戶架構的規則（review r4 adv3 規格 v4，第 2.1～2.3、4.3 節），全部是純函式。

不讀資料庫、不下單、不改既有回測和 engine；門檻在 config/account_policy.json。
跌幅一律是「從最高點少了幾成」的正數（0.6745＝少 67.45%）；日期是 YYYY-MM-DD 字串。

ETF 型（目前只有 etf）＝出場時拿 0050 的規則；停用它＝回到出場狀態（0050），不是連 0050 一起賣。

目前只支援「實際下單的策略全部是 ETF 型、而且都有 S、D」：熔斷的單只有 0050／00631L／現金，
非 ETF 型（例如 QQQ）碰 D 要出場（2.3 (c)）、它的部位也不在單裡。有非 ETF 型或缺 S／D 的實際下單策略時，
allocate、breaker_step 一律 raise（check_live），等逐策略的版本寫好。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from twswing.status import add_months

POLICY_PATH = Path(__file__).resolve().parents[3] / "config" / "account_policy.json"
TW_FLOOR = 0.5109  # 0050 的壓力跌幅；量化裡不屬於任何實際下單策略的 0050 也照它算（V2 不變量）
MDD_MULTIPLIER = 1.5
EPS = 1e-12


def load_policy(path: Path | str | None = None) -> dict:
    return json.loads(Path(path or POLICY_PATH).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 2.1 量和單位

def unit_nav(values: Sequence[float], flows: Sequence[float] | None = None, start: float = 1.0,
             flow_base_values: Sequence[float | None] | None = None) -> list[float]:
    """時間加權單位淨值。

    values[t]＝第 t 天收盤市值（已含當天的轉入轉出）；flows[t]＝第 t 天的淨轉入（存錢、補錢為正，
    撥回長期、提款為負）。轉帳換算單位數、不算損益，所以撥回、存提款那天淨值不會因此跳動。
    第 0 天的 values[0] 是第一筆錢（flows[0] 不看）。單位數變 0（全部轉出）後淨值維持不動。

    flow_base_values=None（預設）：轉帳以當天收盤淨值換算（舊做法，既有行為不變）。
    flow_base_values[t]（adv3-amend1）：第 t 天轉帳前那一刻（開盤成交後、轉帳前）的市值，不是淨值；
    nav_o＝flow_base_values[t] ÷ 目前單位數，單位數 += flows[t] ÷ nav_o，當天淨值＝values[t] ÷ 新單位數。
    單位數為 0 時 nav_o 用前一天淨值。沒有轉帳的那天 flow_base_values[t] 不看（可以是 None）。
    """
    flows = list(flows) if flows is not None else [0.0] * len(values)
    if len(flows) != len(values):
        raise ValueError("values 和 flows 長度不同")
    if flow_base_values is not None and len(flow_base_values) != len(values):
        raise ValueError("values 和 flow_base_values 長度不同")
    if not values:
        return []
    if values[0] <= 0:
        raise ValueError("第一天要有錢")
    nav, units, out = start, values[0] / start, [start]
    for t in range(1, len(values)):
        v, f = values[t], flows[t]
        if flow_base_values is None:
            if units > EPS:
                nav = (v - f) / units
            if nav <= 0:
                raise ValueError("單位淨值 ≤ 0")
            units += f / nav
        else:
            if f != 0:
                base = flow_base_values[t]
                if base is None:
                    raise ValueError(f"第 {t} 天有轉帳但沒有轉帳前市值")
                nav_o = base / units if units > EPS else nav
                if nav_o <= 0:
                    raise ValueError("轉帳前單位淨值 ≤ 0")
                units += f / nav_o
                if units < -EPS:
                    raise ValueError("轉出超過持有的單位數")
                units = max(units, 0.0)
            if units > EPS:
                nav = v / units
            if nav <= 0:
                raise ValueError("單位淨值 ≤ 0")
        out.append(nav)
    return out


def drawdown(nav: float, peak: float) -> float:
    return 0.0 if peak <= 0 else max(0.0, 1.0 - nav / peak)


def stress_dd(mdd: float, p95: float, floor: float | None = None, may_be_all_equity: bool = True) -> float:
    """壓力跌幅 S＝max(1.5 × 回測最大跌幅, 拔靴 L60 P95)，可能整筆都在股票的再和市場下限取大。

    美股下限 1 月才有：floor=None 而 may_be_all_equity=True 時不能算（美股策略算出下限前不能進真錢）。"""
    s = max(MDD_MULTIPLIER * abs(mdd), abs(p95))
    if may_be_all_equity:
        if floor is None:
            raise ValueError("這個市場的下限還沒算（美股要等 1 月 SPY、QQQ）")
        s = max(s, floor)
    return s


def anomaly_dd(mdd: float, p95: float) -> float:
    """異常線 D＝min(1.5 × 回測最大跌幅, 拔靴 L60 P95)；依定義 D ≤ S。"""
    return min(MDD_MULTIPLIER * abs(mdd), abs(p95))


def quant_anomaly_dd(invest: Mapping[str, float], d: Mapping[str, float]) -> float | None:
    """D_量化＝投入加權 Σ投入_i×D_i ÷ Σ投入_i；沒有投入是 None。"""
    tot = sum(v for v in invest.values() if v > 0)
    if tot <= 0:
        return None
    return sum(v * d[k] for k, v in invest.items() if v > 0) / tot


def user_line(wan_per_100: float | None) -> float | None:
    """問卷第 2 題「量化每 100 萬虧到幾萬就停」→ 量化單位淨值跌幅；沒答、不要另外設 → None（沒有 H）。"""
    if wan_per_100 is None:
        return None
    if not 0 < wan_per_100 <= 100:
        raise ValueError("線要在 0～100 萬之間")
    return wan_per_100 / 100.0


def effective_answer(answers: Sequence[tuple[int, object]], report_day: int | None, window: int = 10):
    """第 2 題答案：answers＝[(第幾個交易日, 值), …]，第一個是原答案。

    report_day：使用者看完回報的那個交易日（必填；None＝還沒看完，期限還沒開始算）。
    看完回報後 window 個交易日內（含第 window 天）可以改一次，改過的那個算數；
    之後的、或超過期限的都不算（只在 1 月改）。"""
    if not answers:
        return None
    (d0, v0), rest = answers[0], answers[1:]
    if rest and (report_day is None or rest[0][0] - report_day <= window):
        return rest[0][1]
    return v0


# ---------------------------------------------------------------- 2.2 配錢

@dataclass(frozen=True)
class Strat:
    """配錢用的一個策略。

    phase：full（全額）、half（半額期）、paper（模擬、從沒上線過）、demoted（降級回模擬）、
    removed（24 個月內第二次降級）。其他值一律 raise；config 的 status 用 phase_from_status 轉。
    etf_type：出場時拿 0050 的規則。groups：同一標的或訊號 → 這個策略的風險有幾成在那裡
    （核心加衛星＝{"etf_rule": 0.7, "breakout": 0.3}）。"""
    id: str
    S: float | None
    D: float | None
    etf_type: bool = False
    phase: str = "full"
    groups: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self):
        if self.phase not in PHASES:
            raise ValueError(f"{self.id}：phase {self.phase!r} 不認得（只有 {PHASES}；"
                             "config 的 status 用 phase_from_status 轉）")

    def group_map(self) -> Mapping[str, float]:
        return self.groups or {self.id: 1.0}


LIVE_PHASES = ("full", "half")
PHASES = ("full", "half", "paper", "demoted", "removed")


def phase_from_status(status: str, *, half: bool) -> str:
    """config 的 status → Strat.phase。live 要明確說是不是半額期（half）；paper、research 都不下單 → paper。"""
    if status == "live":
        return "half" if half else "full"
    if status in ("paper", "research"):
        return "paper"
    raise ValueError(f"status {status!r} 不認得（只有 live／paper／research）")


class MixedQuantError(ValueError):
    """量化裡有非 ETF 型、或還沒算出 S／D 的實際下單策略：這個版本的配錢和熔斷不能用。"""


def check_live(strats: Iterable[Strat]) -> list[Strat]:
    """實際下單（全額、半額）的策略要全部是 ETF 型、都有 S 和 D；回傳這些策略。

    否則 raise MixedQuantError：非 ETF 型碰 D 要出場（2.3 (c)），ETF 型碰 D 只停在 0050（2.3 (b)），
    不能用同一個 etf_type 決定；而且非 ETF 型的部位（QQQ 等）不在熔斷的單裡、出場時賣不掉。"""
    live = [s for s in strats if s.phase in LIVE_PHASES]
    bad = [s.id for s in live if not s.etf_type]
    if bad:
        raise MixedQuantError(f"實際下單有非 ETF 型策略 {bad}：要等逐策略的熔斷和出場單寫好")
    nosd = [s.id for s in live if s.S is None or s.D is None]
    if nosd:
        raise MixedQuantError(f"實際下單策略 {nosd} 還沒算出 S／D")
    return live


def _holds_slot(s: Strat) -> bool:
    """這個策略占不占一份 B_i。實際下單（全額、半額）占；ETF 型降級時投入_i 留著抱 0050，照 S_i 算，
    所以也占（不讓出那份風險給別人，V2 不變量才守得住）；非 ETF 型降級、移除不占。"""
    if s.phase in ("full", "half"):
        return True
    return s.phase == "demoted" and s.etf_type


def allocate(capital: float, B: float, strats: Iterable[Strat], *, d_hold: bool = False,
             other_0050: float = 0.0, cap: float = 0.5, floor_0050: float = TW_FLOOR) -> dict:
    """等風險配錢。

    capital：量化本金；B：量化總預算（＝量化比例 × S_ref × 帳戶，和 capital 同單位）。
    d_hold：量化正在「ETF 型碰到 D」的熔斷（2.3 (b)）。
    other_0050：量化裡不屬於任何策略的 0050 市值（移除後留到 1 月的那份），照 0050 壓力跌幅先占掉預算。

    回傳每個策略 {B_i, invest, in_rule, etf_0050, cash}：
      in_rule＝照規則跑的錢；etf_0050＝ETF 型在出場狀態抱的 0050（降級、半額另一半、碰 D）；
      cash＝非 ETF 型的閒錢（照 2.2 去處）。另有 idle_cash（Σ投入 < 本金的差額，加上非 ETF 型的閒錢）。
    """
    strats = list(strats)
    check_live(strats)
    for s in strats:
        if _holds_slot(s) and (s.S is None or s.D is None):
            raise MixedQuantError(f"{s.id}：占份的策略還沒算出 S／D")
        if s.S is not None and s.D is not None and s.D > s.S + EPS:
            raise ValueError(f"{s.id}：D 不能大於 S")
    slot = [s for s in strats if _holds_slot(s)]
    budget = max(0.0, B - other_0050 * floor_0050)
    b = {s.id: (budget / len(slot) if slot else 0.0) for s in slot}
    if len(slot) >= 2:  # 同一標的或同一訊號合併 ≤ B 的 cap；超過就把那群一起縮，縮掉的不再分給別人
        for _ in range(100):
            risk: dict[str, float] = {}
            for s in slot:
                for g, w in s.group_map().items():
                    risk[g] = risk.get(g, 0.0) + b[s.id] * w
            over = {g: cap * B / r for g, r in risk.items() if r > cap * B + EPS}
            if not over:
                break
            for s in slot:
                f = min([over[g] for g in s.group_map() if g in over], default=1.0)
                b[s.id] *= f
    invest = {k: b[k] / next(s.S for s in slot if s.id == k) for k in b}
    tot = sum(invest.values())
    room = max(0.0, capital - other_0050)
    if tot > room:  # Σ投入 ≤ 本金（單一投入也就 ≤ 本金），不融資
        invest = {k: v * room / tot for k, v in invest.items()}
    out: dict[str, dict] = {}
    idle = room - sum(invest.values())
    for s in strats:
        inv = invest.get(s.id, 0.0)
        row = {"B_i": b.get(s.id, 0.0), "invest": inv, "in_rule": 0.0, "etf_0050": 0.0, "cash": 0.0}
        if inv > 0:
            if s.etf_type and (d_hold or s.phase == "demoted"):
                row["etf_0050"] = inv
            elif s.phase == "half":
                row["in_rule"] = inv / 2
                row["etf_0050"] = inv / 2  # check_live 保證實際下單的都是 ETF 型
            else:
                row["in_rule"] = inv
        out[s.id] = row
    idle += sum(r["cash"] for r in out.values())
    return {"strategies": out, "idle_cash": idle, "other_0050": other_0050,
            "D_quant": quant_anomaly_dd(invest, {s.id: s.D for s in slot})}


def stress_total(alloc: dict, strats: Iterable[Strat], floor_0050: float = TW_FLOOR) -> float:
    """V2 不變量左邊：Σ占份策略投入_i × S_i ＋ 量化內其餘 0050 × 0050 壓力跌幅（每份 0050 只算一次）。"""
    S = {s.id: s.S for s in strats}  # 不占份的策略（模擬、非 ETF 降級、移除）invest＝0、S 可能是 None：不加
    return sum(r["invest"] * S[k] for k, r in alloc["strategies"].items() if r["invest"] > 0) \
        + alloc["other_0050"] * floor_0050


# ---------------------------------------------------------------- 錢離開量化（0050 直接轉、只賣 00631L）

def move_out(shares: Mapping[str, int], cash: float, fraction: float, dest: str) -> dict:
    """量化把 fraction（0～1）的部位移出去。

    dest="long"：0050 股數原樣轉長期（沒有賣出成交、單位淨值照轉帳處理），00631L 賣掉，現金照金額轉。
    dest="cash"：0050、00631L 都賣，錢留在交割戶當現金（問卷第 3 題 ①）。
    部分移出時每一項都照同一比例（量化剩下的部位組成不變）；股數無條件捨去，fraction=1 時全部。"""
    if not 0 < fraction <= 1:
        raise ValueError("fraction 要在 (0, 1]")
    if dest not in ("long", "cash"):
        raise ValueError("dest 只有 long／cash")
    take = {k: (n if fraction >= 1 else int(math.floor(n * fraction + 1e-9))) for k, n in shares.items() if n > 0}
    transfer = {"0050": take.pop("0050")} if dest == "long" and "0050" in take else {}
    return {"dest": dest, "transfer_shares": transfer, "sell": {k: v for k, v in take.items() if v > 0},
            "cash": cash * fraction}


# ---------------------------------------------------------------- 2.3 停損和熔斷

@dataclass(frozen=True)
class BreakerState:
    """量化整份的熔斷狀態（日檢查）。

    mode：normal；hold0050（ETF 型碰到 D，停在規則出場狀態）；exit（碰到使用者的線，已出場到第 3 題去處）。
    peak 只在 normal 時跟著創高，熔斷中凍結，只在恢復那天重設。"""
    peak: float
    mode: str = "normal"
    line: str | None = None  # 造成目前 mode 的那條線：H／D（熔斷中再跌破只重新起算，記在事件裡，不改這裡）
    last_trigger: str | None = None
    beyond: frozenset = frozenset()  # 現在跌幅已超過哪幾條線（重新跌破才算新的觸發）
    half_until: str | None = None
    pending: tuple = ()  # 隔天開盤要執行、或被擋住順延的單：(動作, 標的)
    alert: bool = False


def alert_line(H: float | None, D: float) -> float:
    return 0.5 * (min(H, D) if H is not None else D)


def single_dd_line(D_i: float, n_live: int) -> float | None:
    """單策略跌幅降級線；只有 1 個實際下單策略時不設（和熔斷重疊），只留 E10 的 PF、落後兩條。"""
    return None if n_live <= 1 else D_i


def recovery_ok(etf_type: bool, *, execution_ok: bool, e9_ok: bool = False) -> bool:
    """熔斷／降級期滿能不能半額恢復：ETF 型只看執行正確（訊號、成交照規則、沒有系統性差異、沒有錯誤），
    不看 PF、不比 0050；其他策略過各自 E9。"""
    return bool(execution_ok) if etf_type else bool(e9_ok)


def _orders(kind: str, dest: str) -> tuple:
    if kind == "hold0050":
        return (("switch_to_0050", "00631L"),)  # 不買 00631L；手上的換回 0050
    if dest == "long":
        return (("sell", "00631L"), ("transfer_to_long", "0050"), ("transfer_to_long", "cash"))
    return (("sell", "00631L"), ("sell", "0050"))


def breaker_step(state: BreakerState, *, day: str, nav: float, D: float, strats: Sequence[Strat],
                 H: float | None = None, dest: str = "cash", tradable: Mapping[str, bool] | None = None,
                 can_recover: bool = False, demote: Sequence[str] = ()) -> tuple[BreakerState, list[dict]]:
    """一個交易日：先在開盤執行昨天收盤排的單（被擋的留到能賣那天），再用今天收盤的單位淨值檢查。

    nav：今天收盤的量化單位淨值（轉帳不影響它，所以撥回、存提款那天不會觸發）。
    H：使用者的線（None＝沒有）；D：D_量化。兩條分開檢查、同一個最高點、不取 min；D 熔斷中仍檢查 H。
    strats：量化現在的全部策略（必填，含降級的）；實際下單的要全部是 ETF 型、有 S／D（check_live），碰 D → 停在 0050。
      有非 ETF 型（2.3 (c) 碰 D 出場、部位不在單裡）或缺 S／D → raise MixedQuantError。
    dest：第 3 題去處（cash／long）。can_recover：期滿的恢復條件今天有沒有過（recovery_ok 算）。
    demote：今天收盤觸發 E10 的策略；同一天有熔斷 → 只執行熔斷，降級照樣記數（events 的 demote_counted）。
    """
    check_live(strats)
    ev: list[dict] = []
    tradable = tradable or {}
    left = []
    for o in state.pending:  # 開盤：執行昨天排的單；被擋（停牌、鎖跌停）留到能賣那天
        if tradable.get(o[1], True) or o[1] == "cash":
            ev.append({"kind": "executed", "order": o, "day": day})
        else:
            left.append(o)
    st = replace(state, pending=tuple(left))

    if st.mode == "normal":
        st = replace(st, peak=max(st.peak, nav))
    dd = drawdown(nav, st.peak)
    now_beyond = frozenset(x for x, v in (("H", H), ("D", D)) if v is not None and dd >= v - EPS)
    new_cross = now_beyond - st.beyond

    tripped = None
    if "H" in now_beyond and st.mode != "exit":
        tripped = ("H", "exit")
    elif "H" in new_cross and st.mode == "exit":
        tripped = ("H", "exit")  # 已出場：只把 6 個月重新起算
    elif "D" in new_cross or ("D" in now_beyond and st.mode == "normal"):
        if st.mode == "normal":
            tripped = ("D", "hold0050")  # 只有 ETF 型（check_live）；非 ETF 型的 (c) 等逐策略版本
        else:
            tripped = ("D", st.mode)  # 熔斷中再跌破 D：只重新起算
    if tripped:
        line, mode = tripped
        if mode != st.mode:
            keep = st.pending
            if mode == "exit":  # 還在排隊的 switch_to_0050（被擋住）換掉：出場單會賣 00631L，兩張不能並存
                keep = tuple(o for o in st.pending if o[0] != "switch_to_0050")
                for o in st.pending:
                    if o[0] == "switch_to_0050":
                        ev.append({"kind": "cancelled", "order": o, "day": day, "by": "exit"})
            st = replace(st, pending=keep + _orders(mode, dest))
            ev.append({"kind": "breaker", "line": line, "mode": mode, "day": day, "dd": dd, "execute": "next_open"})
        else:
            ev.append({"kind": "retrigger", "line": line, "day": day, "dd": dd})
        st = replace(st, mode=mode, line=line if mode != st.mode else st.line, last_trigger=day, half_until=None)
        for k in demote:
            ev.append({"kind": "demote_counted", "id": k, "day": day, "executed": False})
    elif st.mode == "normal":
        for k in demote:
            ev.append({"kind": "demote", "id": k, "day": day, "executed": True})
    else:  # 熔斷中觸發 E10：不另外執行（策略都已停），次數照記
        for k in demote:
            ev.append({"kind": "demote_counted", "id": k, "day": day, "executed": False})
    st = replace(st, beyond=now_beyond)

    if st.mode != "normal" and not tripped and st.last_trigger and day >= add_months(st.last_trigger, 6) and can_recover:
        st = replace(st, mode="normal", line=None, peak=nav, beyond=frozenset(), half_until=add_months(day, 6))
        ev.append({"kind": "recover", "day": day, "half_until": st.half_until})
        dd = 0.0

    alert = st.mode == "normal" and dd >= alert_line(H, D) - EPS
    if alert != st.alert:
        ev.append({"kind": "alert_on" if alert else "alert_off", "day": day, "dd": dd})
    return replace(st, alert=alert), ev


# ---------------------------------------------------------------- 年度轉帳

def annual_transfer(quant_value: float, long_value: float, quant_ratio: float, *, alert: bool,
                    breaker_mode: str = "normal", unpriced_live: bool = False,
                    sleeves: Sequence[Mapping] | None = None, min_drift: float = 0.01) -> dict:
    """每年 1 月調回方案比例。正數＝長期補錢給量化，負數＝量化撥回長期。

    adv3-amend1：alert、breaker_mode 是前一個交易日收盤的狀態（gate_state）；quant_value、long_value 是當天開盤
    （開盤先執行各份留著的單之後）的市值（valuation）。
    sleeves：各份開盤市值和權重 [{"value", "weight", "quant": bool}, …]（量化各小份＋長期）；None＝量化、長期兩份，
    權重 q、1−q。權重可為 0（閒置現金那份：只撥出、不買進）。量化各份合計要等於 quant_value、其餘等於 long_value。
    判斷順序：熔斷中 → skipped="breaker"；逐份 |市值 − 總值×權重| 的最大值 < min_drift × 總值 → "small"；
    方向是補錢且警戒中／有未定價的實際下單策略 → "alert"／"unpriced"；其餘回傳 amount＝q × 總值 − 量化合計。
    回傳形狀不變 {"amount", "skipped"}（真錢 1 月要算金額，不依賴研究用的 r4_rebalance）。"""
    if breaker_mode != "normal":
        return {"amount": 0.0, "skipped": "breaker"}
    total = quant_value + long_value
    if sleeves is None:
        sleeves = ({"value": quant_value, "weight": quant_ratio, "quant": True},
                   {"value": long_value, "weight": 1.0 - quant_ratio, "quant": False})
    sleeves = list(sleeves)
    qv = sum(x["value"] for x in sleeves if x["quant"])
    lv = sum(x["value"] for x in sleeves if not x["quant"])
    qw = sum(x["weight"] for x in sleeves if x["quant"])
    wsum = sum(x["weight"] for x in sleeves)
    if any(x["weight"] < 0 for x in sleeves) or wsum <= 0:
        raise ValueError("sleeves 的權重要 ≥ 0、合計 > 0")
    tol = 1e-9 * max(1.0, abs(total))
    if abs(qv - quant_value) > tol or abs(lv - long_value) > tol or abs(qw / wsum - quant_ratio) > 1e-9:
        raise ValueError("sleeves 跟 quant_value／long_value／quant_ratio 對不上")
    if total > 0 and max(abs(x["value"] - total * x["weight"] / wsum) for x in sleeves) < min_drift * total:
        return {"amount": 0.0, "skipped": "small"}
    target = total * quant_ratio
    amt = target - quant_value
    if amt > 0 and (alert or unpriced_live):
        return {"amount": 0.0, "skipped": "alert" if alert else "unpriced"}
    return {"amount": amt, "skipped": None}


def annual_transfer_recheck(direction: float, *, prev_alert: bool, prev_breaker_mode: str,
                            unpriced_live: bool = False) -> dict:
    """年度轉帳延後期間，每天開盤用前一天收盤的狀態重判（adv3-amend1 postponed_recheck）。

    direction：當天開盤算出的方向（> 0 補錢給量化、< 0 撥回長期）。
    熔斷中 → 取消（breaker）；補錢且警戒中 → 取消（alert）；補錢且有未定價的實際下單策略 → 取消（unpriced）；
    其餘照做（延到做完為止）。取消的記「延後後取消」。"""
    if prev_breaker_mode != "normal":
        return {"go": False, "cancelled": "breaker"}
    if direction > 0 and prev_alert:
        return {"go": False, "cancelled": "alert"}
    if direction > 0 and unpriced_live:
        return {"go": False, "cancelled": "unpriced"}
    return {"go": True, "cancelled": None}


# ---------------------------------------------------------------- 4.3 第 1 題和選定日

def setup_day(answer_index: int, trading_days: Sequence[str], wait: int = 10) -> str:
    """問卷答完（trading_days[answer_index]）後間隔 wait 個交易日的那天：長期第一次設定、量化選定日同一天。"""
    return trading_days[answer_index + wait]


def q1_mode(choice, data_paused: bool = False) -> str:
    """比例選好前出現進場訊號：choice 1＝照原本一半做法（暫時方案 C）；2、不確定、沒答 → 先不買。
    資料更新暫停期間 1 也照 2（不新買 00631L）。"""
    return "temporary_C" if choice == 1 and not data_paused else "wait"


def initial_setup(choice, plan: str | None, *, rule_in: bool, plans: Mapping[str, Mapping[str, float]],
                  breaker_mode: str = "normal", quant_shares: Mapping[str, int] | None = None,
                  quant_cash: float = 0.0, current_ratio: float) -> dict:
    """選定日（答完＋10 個交易日）怎麼做。

    choice＝第 1 題（1、2、None）；plan＝第 5 題選的 A／B／C（None＝都不要／不確定）。
    current_ratio：選定日量化實際占帳戶的比例（必填，不猜）。
    ①（choice 1）：之前暫時當方案 C 在跑。C 不動（占比漂移也不動，交給 1 月年度調整）；B 降量化那部分轉長期；A 量化全部出清——
      都是 0050 直接轉、只賣 00631L。熔斷出場中（現金）→ 延到恢復日；D 熔斷中（0050）→ 0050 直接轉。
      plan None → 暫時方案 C 繼續。
    ②（含沒答）：照規則當天的狀態建立量化：從長期轉 0050 進量化，在進場狀態就換成 00631L，不等下一次訊號；
      A 或 plan None → 不建。
    """
    if choice == 1:
        if plan is None:
            return {"action": "keep_temporary_C"}
        if plan == "C":
            return {"action": "none"}
        target = plans[plan]["quant"]
        if target >= current_ratio - EPS:
            return {"action": "none"}
        if breaker_mode == "exit":
            return {"action": "defer_to_recovery", "target_quant": target}
        frac = 1.0 if target <= EPS else (current_ratio - target) / current_ratio
        return {"action": "reduce", "target_quant": target,
                "orders": move_out(quant_shares or {}, quant_cash, frac, "long")}
    if plan is None or plans[plan]["quant"] <= EPS:
        return {"action": "none"}
    return {"action": "build", "target_quant": plans[plan]["quant"],
            "transfer_0050_from_long": True, "switch_to_00631L": bool(rule_in)}
