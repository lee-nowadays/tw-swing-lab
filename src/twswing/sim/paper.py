"""模擬帳戶：每天收盤後照網站的配法自己「下單」，隔天開盤成交，不動真錢。

和回測用同一套引擎（sim/engine.py）：收盤決定、隔天開盤成交、扣手續費、證交稅、滑價。
不一樣的是它每天往前跑一天，所以除權息要另外處理（股利入帳、分割調股數），見 Engine.apply_actions。

幾種配法同時跑、同一天開始、同樣本金，網站上可以切換來比：
- stocks：七成跟 ETF 規則、三成個股（設定檔 kept 的型態，最多 5 檔）；模擬實驗「核心加衛星」
- half：一半跟規則、一半一直拿 0050，每年 1 月第一個交易日調回一半一半
- all：全部跟規則
- early：全部跟規則，另外加權從一年高點跌超過 20%、之後收盤站回 50 日線，就提早拿 00631L（規則翻多接手、
  或跌破 50 日線就退回規則）。研究見 research/new-ideas-1222 分支 research_new/README.md 的 T3（12/23 使用者同意加進模擬帳戶）
- hold0050：第一天全部買 0050 一直抱（比較基準）
第三輪拿掉了「七成跟規則、三成 0050」（seventy）：資料庫裡的舊帳戶不刪，網站和每天更新都略過；
它的回測數字留在 frontend/src/plans.json，當「七成跟規則＋個股」旁邊的對照線。
這個模組只有計算，不碰資料庫；存取在 twswing.web.paper。
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from typing import Callable

import pandas as pd

from twswing.analysis.etf import EtfStrategy
from twswing.sim.engine import Book, Costs, Engine, Order, State, Trade
from twswing.sim.portfolios import Context, _run_rebalanced

DEFAULT_CAPITAL = 1_000_000

# 模擬帳戶的成本（第五輪 N2，選 (a)）：跟研究判定用同一套共識成本——手續費 0.1425% 不打折（最低 20 元）、
# 零股部分（股數 ÷ 1000 的餘數）每邊另加 0.2%，整張和零股是兩張委託、各自最低 20 元。核心加衛星的個股一格約 3 萬，幾乎全是零股，
# 用引擎預設（6 折、零股不加收）前瞻紀錄每年會高估約 0.8%，E9 要拿這份紀錄判定。四個配法都用這一套。
# 網站的「模擬組合」（daily.step_portfolios，跟 results/backtest.json 對照用）不改，照引擎預設。
PAPER_COSTS = Costs(commission_discount=1.0, odd_lot_extra=0.002, odd_lot_separate_order=True)
DEFAULT_MAIN = "half"  # 網站先顯示使用者自己的配法
# 換檔時舊的那檔停牌沒賣掉，就先不買新的那檔（見 Engine）；只有模擬帳戶用，換上的日子記在帳本指紋（ledger_parts）
HOLD_BUY_WHEN_SELL_BLOCKED = True
SKIPPED_KEEP = 30  # 帳戶狀態裡留最近幾筆沒成交的單
BENCHMARK = "hold0050"

SLEEVE_NAMES = {"rule": "跟規則", "early": "跟規則＋跌深收復", "0050": "固定 0050", "stocks": "個股", "cash": "現金"}
# 跌深收復（研究 T3）：從一年（250 個交易日）高點跌超過 EARLY_DD 之後，收盤站回 EARLY_MA 日線就先拿 00631L
EARLY_DD, EARLY_MA, EARLY_HIGH_DAYS = 0.20, 50, 250


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    description: str
    parts: tuple[tuple[str, float], ...]  # (哪一份, 比例)；比例 None 表示用設定檔的 core_weight
    rebalance: str = "none"  # none / annual / config（照設定檔）


def plans(core_weight: float = 0.7) -> dict[str, Plan]:
    cw = round(core_weight, 4)
    out = [
        Plan("stocks", "七成跟規則＋個股",
             f"{cw:.0%} 跟 ETF 規則（0050／00631L 互換），{1 - cw:.0%} 買網站列出的個股，最多 5 檔，跌破停損或均線就賣",
             (("rule", cw), ("stocks", round(1 - cw, 4))), "config"),
        Plan("half", "一半跟規則、一半 0050", "一半跟 ETF 規則，一半一直拿 0050，每年 1 月調回一半一半",
             (("rule", 0.5), ("0050", 0.5)), "annual"),
        Plan("all", "全部跟規則", "全部跟 ETF 規則，在 0050 和 00631L 之間換", (("rule", 1.0),)),
        Plan("early", "跌深收復提早拿正二",
             f"全部跟 ETF 規則；另外加權從一年高點跌超過 {EARLY_DD:.0%}、之後收盤站回 {EARLY_MA} 日線，就提早拿 00631L"
             f"（規則翻多就交給規則，跌破 {EARLY_MA} 日線就退回規則）", (("early", 1.0),)),
        Plan(BENCHMARK, "一直拿 0050", "第一天全部買 0050，之後都不動（比較基準）", (("0050", 1.0),)),
    ]
    return {p.id: p for p in out}


def rule_reason(ctx: Context, i: int) -> str:
    """ETF 規則在第 i 天收盤的狀態，例如「加權 38,267 在 200 日線 42,135 之下（-9.2%）」。"""
    r = ctx.cfg.etf_rule
    m = ctx.panel.market
    if r.kind == "ma" and i >= 0:
        ma = m.rolling(r.n).mean().iloc[i]
        if pd.notna(ma) and ma > 0:
            v = m.iloc[i]
            return f"加權 {v:,.0f} 在 {r.n} 日線 {ma:,.0f} 之{'上' if v >= ma else '下'}（{v / ma - 1:+.1%}）"
    return r.describe()


class ExplainedEtf(EtfStrategy):
    """和 EtfStrategy 一樣持有目標資產，但每筆單寫清楚為什麼（成交紀錄上看得到）。"""

    def __init__(self, targets: pd.Series, explain: Callable[[int, str], str]):
        super().__init__(targets)
        self.explain = explain

    def decide(self, i: int, book: Book, state: State) -> list[Order]:
        orders = super().decide(i, book, state)
        target = self.targets[i] if i < len(self.targets) else ""
        for o in orders:
            o.reason = self.explain(i, target)
        return orders


def early_flags(ctx: Context) -> pd.Series:
    """每天收盤後「跌深收復」是否在提早持有（True/False），和研究 research_new/bt_tw2.py 的 T3 同一個寫法：
    跌超過 EARLY_DD 就準備；規則本身翻多時交給規則（準備和提早都取消）；提早持有中跌破 EARLY_MA 日線就退；
    準備中收盤站上 EARLY_MA 日線就開始提早持有。"""
    m = ctx.panel.market
    hi = m.rolling(EARLY_HIGH_DAYS, min_periods=120).max()
    m50 = m.rolling(EARLY_MA).mean()
    site = ctx.etf_targets.reindex(m.index) == ctx.cfg.etf_rule.on
    out, armed, on_ = [], False, False
    for v, h, ma, s_ in zip(m.to_numpy(), hi.to_numpy(), m50.to_numpy(), site.to_numpy()):
        if pd.notna(h) and pd.notna(v) and v <= h * (1 - EARLY_DD):
            armed = True
        if s_:
            armed, on_ = False, False
        elif on_ and pd.notna(ma) and v < ma:
            on_ = False
        elif armed and pd.notna(ma) and v > ma:
            on_, armed = True, False
        out.append(on_)
    return pd.Series(out, index=m.index)


def early_targets(ctx: Context) -> pd.Series:
    flags = early_flags(ctx)
    return ctx.etf_targets.where(~flags.reindex(ctx.etf_targets.index).fillna(False).astype(bool), ctx.cfg.etf_rule.on)


def sleeve_strategy(kind: str, ctx: Context):
    if kind == "rule":
        on, off = ctx.cfg.etf_rule.on, ctx.cfg.etf_rule.off or "現金"
        band = ctx.cfg.etf_rule.band

        def explain(i: int, target: str) -> str:
            want = target or "現金"
            side = f"站上 {ctx.cfg.etf_rule.n} 日線 {band:.0%} 以上拿 {on}" if want == on else \
                f"跌破 {ctx.cfg.etf_rule.n} 日線 {band:.0%} 以上拿 {off}"
            return f"ETF 規則：{rule_reason(ctx, i)}，{side}"
        return ExplainedEtf(ctx.etf_targets, explain)
    if kind == "early":
        rule = sleeve_strategy("rule", ctx)
        flags = early_flags(ctx).to_numpy()
        on = ctx.cfg.etf_rule.on
        m = ctx.panel.market

        def explain_early(i: int, target: str) -> str:
            if i < len(flags) and flags[i] and target == on:
                ma = m.rolling(EARLY_MA).mean().iloc[i]
                return (f"跌深收復：加權曾從一年高點跌超過 {EARLY_DD:.0%}，現在 {m.iloc[i]:,.0f} 站回 {EARLY_MA} 日線"
                        f" {ma:,.0f}，先拿 {on}")
            if 0 < i < len(flags) and flags[i - 1] and not flags[i] and target != on:
                ma = m.rolling(EARLY_MA).mean().iloc[i]
                return (f"跌深收復結束：加權 {m.iloc[i]:,.0f} 跌破 {EARLY_MA} 日線 {ma:,.0f}，"
                        f"回到 ETF 規則拿 {target or '現金'}")
            return rule.explain(i, target)
        return ExplainedEtf(early_targets(ctx), explain_early)
    if kind == "0050":
        return ExplainedEtf(pd.Series("0050", index=ctx.panel.dates), lambda i, t: "這一份固定拿 0050")
    if kind == "stocks":
        params = ctx.satellite_params()
        if params and ctx.has_stocks:
            return ctx.stock_strategy(params)
        # 沒有個股資料或沒有留下的型態：這一份放現金
        return EtfStrategy(pd.Series("", index=ctx.panel.dates))
    raise KeyError(kind)


def new_states(plan: Plan, capital: float) -> list[State]:
    return [State(cash=capital * w, equity=capital * w) for _, w in plan.parts]


def run_account(plan: Plan, ctx: Context, states: list[State], start: str | None = None, end: str | None = None,
                actions: dict | None = None, skipped: list | None = None) -> tuple[pd.Series, list[Trade]]:
    """往前跑一個模擬帳戶，回傳 (每日淨值, 成交紀錄)。states 會被更新。

    skipped 有給的話，填入這段期間沒成交的單（日期、股票、原因、哪一份）。"""
    engines = [Engine(ctx.book, sleeve_strategy(kind, ctx), PAPER_COSTS, stop_mode=ctx.cfg.stop_mode, actions=actions,
                      label=SLEEVE_NAMES.get(kind, kind), skip_capped=ctx.cfg.skip_if_stop_capped, fixes=ctx.fixes,
                      hold_buy_when_sell_blocked=HOLD_BUY_WHEN_SELL_BLOCKED)
               for kind, _ in plan.parts]
    rebalance = ctx.cfg.rebalance if plan.rebalance == "config" else plan.rebalance
    if rebalance == "annual" and len(engines) > 1:
        curve, trades = _run_rebalanced(engines, [w for _, w in plan.parts], states, start, end)
        for t in trades:
            if t.reason == "年度再平衡":
                t.reason = "每年 1 月第一個交易日把比例調回來"
    else:
        curves, trades = [], []
        for eng, st in zip(engines, states):
            c, tr = eng.run(st, start, end)
            curves.append(pd.Series(dict(c), dtype=float))
            trades += tr
        curve = pd.concat(curves, axis=1).ffill().sum(axis=1) if curves else pd.Series(dtype=float)
    if skipped is not None:
        for eng in engines:
            skipped += eng.skip_log
        skipped.sort(key=lambda x: x["date"])
    order = {"dividend": 0, "split": 0, "sell": 1, "buy": 2}
    return curve, sorted(trades, key=lambda t: (t.date, order.get(t.side, 3)))


def catch_up_days(ctx: Context, since: str | None, day: str) -> list[str]:
    """since（不含）之後到 day（含）的交易日（照 ctx 的日子）。since 是 None 就只有 day。"""
    if since is None:
        return [day]
    return [d for d in ctx.book.dates if since < d <= day] or [day]


def daily_contexts(ctx_for: Callable[[str], Context]) -> Callable[[str], Context]:
    """包一層：每天的 Context 只建一次，而且一定是「資料到那天為止」（最後一天就是那天），不是就報錯。"""
    cache: dict[str, Context] = {}

    def get(d: str) -> Context:
        if d not in cache:
            c = ctx_for(d)
            last = str(c.book.dates[-1]) if len(c.book.dates) else None
            if last != d:
                raise ValueError(f"逐日重建：{d} 的資料最後一天是 {last}，不是 {d}")
            cache[d] = c
        return cache[d]
    return get


def run_account_daily(plan: Plan, ctx_for: Callable[[str], Context], states: list[State], days: list[str],
                      start: str | None = None, actions: dict | None = None,
                      skipped: list | None = None) -> tuple[pd.Series, list[Trade]]:
    """一次補好幾天（第五輪 F4b）：一天一天往前跑，每天用「到那天為止」的資料重建的 Context，
    等於重複每天只跑一天的做法（單日本來就是對的）。ctx_for(d) 要回傳資料最後一天是 d 的 Context。"""
    get = daily_contexts(ctx_for)
    curves, trades = [], []
    for d in days:
        c, t = run_account(plan, get(d), states, start=start, end=d, actions=actions, skipped=skipped)
        curves.append(c)
        trades += t
    curve = pd.concat([c for c in curves if len(c)]) if any(len(c) for c in curves) else pd.Series(dtype=float)
    order = {"dividend": 0, "split": 0, "sell": 1, "buy": 2}
    if skipped is not None:
        skipped.sort(key=lambda x: x["date"])
    return curve, sorted(trades, key=lambda t: (t.date, order.get(t.side, 3)))


def actions_by_date(df: pd.DataFrame) -> dict[str, list[tuple[str, str, float, float]]]:
    """corporate_actions 表（stock_id, date, kind, before_price, after_price）轉成 Engine 要的格式。"""
    out: dict[str, list[tuple[str, str, float, float]]] = {}
    if df is None or df.empty:
        return out
    for r in df.itertuples(index=False):
        out.setdefault(str(r.date), []).append((str(r.stock_id), str(r.kind), float(r.before_price), float(r.after_price)))
    return out


def merged_positions(states: list[State], plan: Plan) -> list[dict]:
    """各份資金的持股合在一起（跟規則和固定 0050 可能都拿 0050）。"""
    by: dict[str, dict] = {}
    for st, (kind, _) in zip(states, plan.parts):
        for pos in st.positions.values():
            d = by.setdefault(pos.sid, {"stock_id": pos.sid, "shares": 0, "cost_total": 0.0, "stop": None,
                                       "entry_date": pos.entry_date, "sleeves": []})
            d["shares"] += pos.shares
            d["cost_total"] += pos.shares * pos.entry_price
            d["entry_date"] = min(d["entry_date"], pos.entry_date)
            if pos.stop is not None:
                d["stop"] = round(pos.stop, 2)
            name = SLEEVE_NAMES.get(kind, kind)
            if name not in d["sleeves"]:
                d["sleeves"].append(name)
    out = []
    for d in by.values():
        d["cost"] = d.pop("cost_total") / d["shares"] if d["shares"] else None
        out.append(d)
    return out


def pending_orders(states: list[State], plan: Plan) -> list[dict]:
    """明天開盤要做的單（收盤後排好的）。"""
    out = []
    for st, (kind, _) in zip(states, plan.parts):
        held = st.positions
        for o in st.pending:
            if o.side == "buy" and o.sid in held and not o.add:
                continue
            out.append({"stock_id": o.sid, "side": o.side, "reason": o.reason,
                        "shares": held[o.sid].shares if o.side == "sell" and o.sid in held else None,
                        # 用掉這一份全部的錢時，金額大約是這一份現在的淨值
                        "value": round(st.equity) if o.side == "buy" and o.value is None else
                        (None if o.value is None else round(o.value)),
                        "stop": None if o.stop is None or math.isnan(o.stop) else round(o.stop, 2),
                        "sleeve": SLEEVE_NAMES.get(kind, kind)})
    return out


SAME_TOL = 0.01  # 每檔和現金的比例差不到 1 個百分點，就當作一樣


def weights(positions: list[dict], cash: float, orders: list[dict] | None = None) -> dict[str, float] | None:
    """持股和現金各佔多少（positions 要有 value）。總值不是正數就回傳 None。
    有排好的單（orders，pending_orders 的格式）時，算成交之後的比例：例如剛開始全是現金，
    一個帳戶明天要買 0050、另一個要買個股，兩個就不算一樣。"""
    vals: dict[str, float] = {}
    for p in positions:
        vals[p["stock_id"]] = vals.get(p["stock_id"], 0.0) + float(p.get("value") or 0)
    for o in orders or []:
        sid = o["stock_id"]
        if o.get("side") == "sell":
            cash += vals.pop(sid, 0.0)
        elif o.get("side") == "buy":
            v = min(float(o.get("value") or 0), max(cash, 0.0))
            vals[sid] = vals.get(sid, 0.0) + v
            cash -= v
    total = sum(vals.values()) + cash
    if total <= 0:
        return None
    out = {k: v / total for k, v in vals.items() if v > 0}
    out["現金"] = cash / total
    return out


def same_as(by_account: dict[str, dict[str, float] | None], benchmark: str = BENCHMARK,
            tol: float = SAME_TOL) -> dict[str, str | None]:
    """持股和現金比例都一樣的帳戶，指到同一個代表帳戶（比較基準優先，其次是排前面的）；代表自己是 None。"""
    order = sorted(by_account, key=lambda k: k != benchmark)  # 比較基準先當代表
    reps: list[str] = []
    out: dict[str, str | None] = {k: None for k in by_account}
    for k in order:
        w = by_account[k]
        if w is None:
            continue
        for r in reps:
            o = by_account[r]
            if all(abs(w.get(s, 0.0) - o.get(s, 0.0)) <= tol for s in set(w) | set(o)):
                out[k] = r
                break
        else:
            reps.append(k)
    return out


# ---------- 帳本欄位（web/paper.step 存進帳戶狀態） ----------

def ledger_parts(ctx: Context, costs: Costs = PAPER_COSTS) -> dict:
    """帳本指紋的組成：策略設定指紋＋模擬帳戶成本（N2）＋引擎修正開關（F1／F2／F6）＋賣不掉時先不買。"""
    return {"strategy": ctx.cfg.fingerprint(), "costs": asdict(costs), "engine_fixes": ctx.fixes.to_dict(),
            "hold_buy_when_sell_blocked": HOLD_BUY_WHEN_SELL_BLOCKED}


def ledger_fingerprint(ctx: Context, costs: Costs = PAPER_COSTS) -> str:
    """模擬帳戶帳本的指紋（12 碼）。策略設定、成本、引擎修正任何一個換了指紋就變，config_history 自動多一筆
    {"from": 切換日, "hash": …}，E9 判定時知道哪天起用哪套成本和引擎（分析師程式審查必改 2，不用改資料庫 schema）。"""
    raw = json.dumps(ledger_parts(ctx, costs), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def ledger_switch_day(last_date: str | None, days: list[str], day: str) -> str:
    """這次 step 這個帳戶實際從哪一天開始用新的帳本指紋（config_history 的 from）。一次補好幾天時（前面有資料不完整
    被擋住的日子），新成本和新引擎從補跑的第一天（上次更新以後的第一個交易日）就用了，不是最後一天
    （分析師第二次程式審查建議 1）。新帳戶（last_date 是 None）從 day 開始。"""
    if not last_date:
        return day
    return next((d for d in days if d > last_date), day)


def ledger_state(prev: dict, skipped: list[dict], fingerprint: str, day: str, parts: dict | None = None) -> dict:
    """帳戶狀態裡的帳本欄位：沒成交的單（留最近 SKIPPED_KEEP 筆）、帳本指紋和換指紋的日期。
    parts（指紋的組成，見 ledger_parts）有給的話一起記在那一筆 config_history，hash 看不出來是什麼也查得到。
    day：指紋換了時記成 from 的日子，一次補好幾天時傳 ledger_switch_day（補跑的第一天）。"""
    keep = [{k: x.get(k) for k in ("date", "stock_id", "reason", "sleeve")} for x in skipped]
    seen = {(x["date"], x["stock_id"], x["reason"], x.get("sleeve")) for x in prev.get("skipped", [])}
    new = [x for x in keep if (x["date"], x["stock_id"], x["reason"], x["sleeve"]) not in seen]
    history = list(prev.get("config_history", []))
    if not history or history[-1].get("hash") != fingerprint:
        history.append({"from": day, "hash": fingerprint, **({"parts": parts} if parts else {})})
    return {"skipped": (list(prev.get("skipped", [])) + new)[-SKIPPED_KEEP:], "config_hash": fingerprint,
            "config_history": history}
