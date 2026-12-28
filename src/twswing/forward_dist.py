"""前瞻檢查：「過去最差」那條線（spec-v3 3.1 方法 A）和作業特性（3.2）。只算、不讀檔、不連網。

- 每個起點都用 R 的程式（forward_replay、sim/paper）從那天收盤的現金跑一段和前瞻一樣長的時間。
  台股每天的 Context 很貴，同一天的 Context 給所有正在跑的起點共用（`run_tw_windows`）；
  逐日那一段和 forward_replay._run_plans 一樣，測試和正式計算時都抽幾段跟 run_tw_replay 比帳本 sha，不一樣就停。
- 起點：登記的期間裡，R 跑得起來的第一個交易日起，每 21 個交易日一個（`first_start`）。R 要 T0 往前 600 個日曆天的日K，
  資料從 2015-01-05 開始，所以第一個起點是 2016 年 8 月底（和登記檔 known_state 的起跑日同一個道理）。
- 只准用 2026-12-18（登記的 cutoff）以前的資料，多一天就拒收。
"""

from __future__ import annotations

import copy
import math
from typing import Callable, Mapping, Sequence

import numpy as np
import pandas as pd

from twswing import forward as fw
from twswing import forward_inputs as fi
from twswing import forward_replay as fr
from twswing.sim import paper as sim_paper

TW_PLANS = ("stocks", "all", "hold0050")
TW_IDS = ("breakout", "core_satellite", "etf")
BOOT_BLOCK_NOTE = "塊狀拔靴：塊長＝窗長 ÷ 起點間隔（重疊的窗放在同一塊）"


# ---------------------------------------------------------------- 起點

def first_start(calendar: Sequence[str], first_price: str, window_days: int, period_start: str) -> str:
    """登記期間裡 R 收得下的第一個起點：起點往前 window_days 個日曆天的日K要齊（forward_replay 的 M-k 同一條）。"""
    from datetime import date, timedelta
    lo = date.fromisoformat(first_price)
    for d in calendar:
        if d < period_start:
            continue
        since = date.fromisoformat(d) - timedelta(days=window_days)
        if lo <= since or all((since + timedelta(days=i)).weekday() >= 5 for i in range((lo - since).days)):
            return d
    raise fw.DataMissing("資料太短，沒有任何起點")


def reg_at(reg: Mapping, t0: str) -> dict:
    """登記檔的副本，只把 T0 換成某個起點（回測分布、試跑用）；其他一個字都不動。"""
    out = copy.deepcopy(dict(reg))
    for e in out["experiments"].values():
        e["t0"] = t0
    return out


# ---------------------------------------------------------------- 台股：很多起點一起跑

def run_tw_windows(reg: Mapping, data: fr.TwData, windows: Sequence[tuple[str, str]],
                   log: Callable[[str], None] = lambda s: None, workers: int = 1) -> dict[tuple[str, str], dict[str, fr.Ledger]]:
    """每個 (起點, 終點) 各一套 R 帳本：{實驗或 bench:0050: Ledger}，和 run_tw_replay(reg_at(reg, 起點), …) 一樣。

    workers > 1：建 Context 分給幾個行程（一天要好幾秒），帳戶狀態照日子一天一天接力傳下去，順序和一個行程跑一樣。"""
    fr._tw_check(reg, TW_IDS)
    wd = fr.tw_window_days(reg)
    shas = {i: fr._snapshot_sha_of(reg, i) for i in TW_IDS}
    if len(set(shas.values())) != 1:
        raise fr.ReplayError("三個台股實驗的設定快照不一樣，不能共用同一份 Context")
    values, fixes = fr._snapshot(reg, TW_IDS[0]), fr._fixes(reg, TW_IDS[0])
    caps = {float(reg["experiments"][i]["capital_twd"]) for i in TW_IDS}
    if len(caps) != 1 or any(fr._fixes(reg, i) != fixes for i in TW_IDS):
        raise fr.ReplayError("三個台股實驗的本金或引擎修正不一樣")
    cap = caps.pop()
    cfg = fr.config_from_snapshot(values)
    plans = sim_paper.plans(cfg.core_weight)
    cal = fr.tw_calendar(data.prices)
    ctx_for = fr.tw_ctx_for(data.prices, data.actions, cfg, fixes, wd, data.cutoff, institutional=data.institutional,
                            revenue=data.revenue, stocks=data.stocks)
    info, states, runs = {}, {}, {}
    for s, e in windows:
        days = [d for d in cal if s <= d <= e]
        fr.check_tw_days_and_history(data, days, wd)
        if not days or days[0] != s or days[-1] != e:
            raise fr.ReplayError(f"起點或終點不是交易日：{s}～{e}")
        k = (s, e)
        info[k] = {"prev": {d: p for p, d in zip(days[:-1], days[1:])}, "actions": fr.actions_upto(data.actions, s, e)}
        states[k] = {p: sim_paper.new_states(plans[p], cap) for p in TW_PLANS}
        runs[k] = {p: {"rows": [], "fills": [], "actions": [], "skipped": []} for p in TW_PLANS}
    lo, hi = min(s for s, _ in windows), max(e for _, e in windows)
    todo = [d for d in cal if lo <= d <= hi and any(s <= d <= e for s, e in windows)]

    def context(d: str):
        ctx = fr._ctx_ok(ctx_for(d), d, cfg, fixes, wd)
        # 個股訊號表同一天每個起點都一樣（StockStrategy 只看 Context，不記帳戶），建一次就好
        build, cache = ctx.stock_strategy, {}

        def once(params):
            k = repr(params)
            if k not in cache:
                cache[k] = build(params)
            return cache[k]
        ctx.stock_strategy = once
        return ctx

    def one_day(ctx, d: str, states: dict) -> dict:
        return {k: {p: _step(plans[p], states[k][p], ctx, d, k[0], w["prev"], w["actions"]) for p in TW_PLANS}
                for k, w in info.items() if k[0] <= d <= k[1]}

    for n, (d, got) in enumerate(_days(todo, context, one_day, states, workers), 1):
        for k, by_plan in got.items():
            for p, x in by_plan.items():
                for name, rows in x.items():
                    runs[k][p][name] += rows
        if n % 50 == 0 or n == len(todo):
            log(f"{n}/{len(todo)} 天（{d}）")
    return {k: _ledgers(reg, r, fixes, wd, cap) for k, r in runs.items()}


def _days(todo: Sequence[str], context, one_day, states: dict, workers: int):
    """照順序吐出 (日子, 那天每個起點的帳)。好幾個行程時：第 n 天的 Context 由第 n % workers 個行程先建好，
    等前一天的帳戶狀態傳過來才往前跑一天，再傳給下一個。"""
    if workers <= 1 or len(todo) < 2:
        for d in todo:
            yield d, one_day(context(d), d, states)
        return
    import multiprocessing as mp
    import queue
    m = mp.get_context("fork")
    ring, out = [m.Queue() for _ in range(workers)], m.Queue()

    def work(w: int) -> None:
        try:
            for n in range(w, len(todo), workers):
                ctx = context(todo[n])
                st = ring[w].get()
                got = one_day(ctx, todo[n], st)
                ring[(w + 1) % workers].put(st)
                out.put((n, got, None))
                del ctx
        except BaseException as exc:  # noqa: BLE001 子行程的錯要帶回來，不能默默少幾天
            out.put((-1, None, f"{type(exc).__name__}: {exc}"))
    procs = [m.Process(target=work, args=(w,), daemon=True) for w in range(workers)]
    for p in procs:
        p.start()
    ring[0].put(states)
    held, want = {}, 0
    try:
        while want < len(todo):
            try:
                n, got, err = out.get(timeout=30)
            except queue.Empty:
                if any(p.exitcode not in (None, 0) for p in procs):
                    raise fr.ReplayError("有一個行程中途停掉（多半是記憶體不夠）") from None
                continue
            if err:
                raise fr.ReplayError(f"逐日重放失敗：{err}")
            held[n] = got
            while want in held:
                yield todo[want], held.pop(want)
                want += 1
    finally:
        for p in procs:
            p.terminate()


def _step(plan, states: list, ctx, d: str, start: str, prev: Mapping, actions: Mapping) -> dict:
    """forward_replay._run_plans 裡「一天、一個配法」那一段，一樣的寫法。states 會往前跑一天。"""
    b, i = ctx.book, ctx.book.index[d]
    sk: list[dict] = []
    _, tr = sim_paper.run_account_daily(plan, lambda _d: ctx, states, [d], start=start, actions=actions, skipped=sk)
    fills, acts = fr._trade_rows(tr, prev, lambda day, sid: float(b.px(b.open, i, sid)),
                                 lambda day, sid: float(b.real_factor(i, sid)))
    skipped = [{"date": x["date"], "sid": str(x.get("stock_id")), "side": "skip", "code": x.get("kind"),
                "reason": x.get("reason"), "sleeve": fr.SLEEVE_KEYS.get(x.get("sleeve"), x.get("sleeve"))} for x in sk]
    rows, eq, cash = [], 0.0, 0.0
    for (k, _), st in zip(plan.parts, states):
        if st.last_date != d:
            raise fr.ReplayError(f"{plan.id} {k} 沒跑到 {d}（最後 {st.last_date}）")
        rows.append({"date": d, "sleeve": k, "equity": float(st.equity), "cash": float(st.cash), "flow": 0.0,
                     "n_pos": len(st.positions)})
        eq += float(st.equity)
        cash += float(st.cash)
    if len(plan.parts) > 1:
        rows.append({"date": d, "sleeve": fr.ACCOUNT, "equity": eq, "cash": cash, "flow": 0.0,
                     "n_pos": sum(len(st.positions) for st in states)})
    return {"rows": rows, "fills": fills, "actions": acts, "skipped": skipped}


def _ledgers(reg: Mapping, plans: Mapping, fixes, wd: int, cap: float) -> dict[str, fr.Ledger]:
    from dataclasses import asdict
    out = {}
    for i in TW_IDS:
        pid, sleeve = fr.TW_EXPERIMENTS[i]
        p = fr._subset(plans[pid], sleeve)
        out[i] = fr.Ledger(i, "tw", "TWD", p["rows"], p["fills"], p["actions"], p["skipped"],
                           {"plan": pid, "sleeve": sleeve, "slip_model": sim_paper.PAPER_COSTS.slippage, "capital": cap,
                            "snapshot_sha256": fr._snapshot_sha_of(reg, i), "engine_fixes": asdict(fixes), "window_days": wd})
    h = plans["hold0050"]
    out["bench:0050"] = fr.Ledger("bench:0050", "tw", "TWD", h["rows"], h["fills"], h["actions"], h["skipped"],
                                  {"plan": "hold0050", "slip_model": sim_paper.PAPER_COSTS.slippage, "capital": cap})
    return out


def ledger_shas(ledgers: Mapping[str, fr.Ledger]) -> dict[str, str]:
    return {k: fw.ledger_sha(*v.sha_inputs()) for k, v in sorted(ledgers.items())}


def combined_sha(shas: Mapping[str, str]) -> str:
    """幾本帳合成一個檢查碼（登記檔 r_lock.ref_ledger_sha 用）：{帳本: ledger_sha} 的正規 JSON 再取 sha256。"""
    return fw._sha(fw._canon(dict(shas)))


# ---------------------------------------------------------------- 一段帳本 → 分布要的東西

def window_result(exp_id: str, ledgers: Mapping[str, fr.Ledger], reg: Mapping, closes: Mapping[str, pd.Series]) -> dict:
    """一個起點、一個實驗：單位淨值、每個基準的單位淨值、已平倉和未平倉的每一筆（{r, w, pnl, amount, exit}）。

    w＝進場金額 ÷ 進場前一天那份的淨值；amount、pnl 以這個帳戶的期初淨值為 1。"""
    exp = reg["experiments"][exp_id]
    lg = ledgers[exp_id]
    nav = lg.equity()
    part = fw.E9_FILL_SLEEVE.get(exp_id)
    base = lg.equity(part) if part else nav  # 個股那份自己的淨值（core_satellite 的交易只數個股那份）
    fills, ratios = fi.adjust_splits(fi.only_sleeve(lg.fills, part), fi.only_sleeve(lg.actions, part))
    s, e = nav.index[0], nav.index[-1]
    marks = fi.marks_for(closes, [f["sid"] for f in fills], [e], ratios)
    rts = fw.round_trips(fills, fi.dividends(fi.only_sleeve(lg.actions, part)), marks, s, e, fi.exit_cost_for(exp))
    prev = dict(zip(base.index[1:], base.index[:-1]))
    cap = float(nav.iloc[0])
    trades = [{"r": t.ret, "w": t.cost / float(base[prev[t.entry_date]]), "pnl": t.pnl / cap, "amount": t.cost / cap,
               "exit": t.exit_date, "sid": t.sid, "entry": t.entry_date} for t in rts]
    bench = {}
    for b in exp["benchmarks"]:
        if b == "comp":
            bench[b] = fw.composite_nav(ledgers["etf"].equity(), ledgers["bench:0050"].equity(), float(exp["core_weight"]))
        else:
            x = ledgers[f"bench:{b}"].equity()
            bench[b] = x / float(x.iloc[0])
    return {"start": s, "end": e, "nav": nav / cap, "bench": bench, "trades": trades}


def closes_of(prices: pd.DataFrame) -> dict[str, pd.Series]:
    """{股票: 收盤（日期 index）}；成交量 0 的日子不算有收盤（和引擎一樣，加權指數除外）。"""
    p = prices[["stock_id", "date", "close"] + (["volume"] if "volume" in prices else [])]
    if "volume" in p:
        p = p[(p["volume"] > 0) | (p["stock_id"] == fr.TW_CALENDAR_ID)]
    return {str(k): g.set_index("date")["close"].astype(float).sort_index() for k, g in p.groupby("stock_id", sort=False)}


# ---------------------------------------------------------------- 美股

def us_calendar(frames: Mapping[str, pd.DataFrame], tk: str = "QQQ") -> list[str]:
    return [str(d) for d in frames[tk].index]


def run_us_window(reg: Mapping, frames: Mapping[str, pd.DataFrame], cal: Sequence[str], s: str, e: str, rf: pd.Series,
                  fx: pd.Series, cutoff: str, exp_ids: Sequence[str] = ("qld_vol", "qqq_200ma")) -> dict[str, fr.Ledger]:
    days = [d for d in cal if s <= d <= e]
    data_for = fr.us_data_for(frames, cutoff)
    return fr.run_us_replay(reg_at(reg, s), data_for, days, rf, fx, exp_ids=exp_ids)


# ---------------------------------------------------------------- 分布

def _boot_p10(x: np.ndarray, q: float, method: str, block: int, b: int, seed: int, level: float) -> list[float]:
    rng = np.random.default_rng(seed)
    m, k = len(x), -(-len(x) // block)
    out = np.empty(b)
    for j in range(b):
        st = rng.integers(0, m, size=k)
        ix = ((st[:, None] + np.arange(block)[None, :]).ravel()[:m]) % m
        out[j] = np.percentile(x[ix], q, method=method)
    lo, hi = np.percentile(out, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return [float(lo), float(hi)]


def distribution(exp_id: str, results: Sequence[Mapping], reg: Mapping, calendar: Sequence[str], n_days: int) -> tuple[dict, pd.DataFrame]:
    """3.1：每個起點一列 → P10（絕對、減基準）、最深跌幅、有效樣本數、拔靴區間、每窗筆數；QLD 另分年段。"""
    d = reg["distribution"]
    cutoff = d["cutoff"][reg["experiments"][exp_id]["market"]]
    by = {r["start"]: r for r in results}

    def run_fn(s: str, e: str) -> dict:
        r = by[s]
        if r["end"] != e:
            raise fw.ForwardError(f"{exp_id} {s} 那段跑到 {r['end']}，不是 {e}")
        return {"nav": r["nav"], "bench": r["bench"], "closed": [t for t in r["trades"] if t["exit"] is not None],
                "open": [t for t in r["trades"] if t["exit"] is None]}
    df = fw.fresh_start_windows(run_fn, sorted(by), n_days, cutoff, calendar)
    q, meth, step = d["q"], d["percentile_method"], d["step"]
    block = max(1, math.ceil(n_days / step))
    oc = reg["oc"]
    boot = lambda x: _boot_p10(np.asarray(x, float), q, meth, block, oc["b"], oc["seed_boot"], oc["ci_level"])  # noqa: E731
    bs = list(reg["experiments"][exp_id]["benchmarks"])
    out = {
        "p10": {"R": fw.percentile(df["R"], q, meth), "excess": {b: fw.percentile(df[f"excess_{b}"], q, meth) for b in bs}},
        "mdd_bt": float(df["mdd"].min()),
        "n_windows": len(df), "n_days": n_days, "first_start": df["start"].iloc[0], "last_start": df["start"].iloc[-1],
        "last_end": df["end"].iloc[-1], "eff_n": len(df) / (n_days / step),
        "p10_ci": {"R": boot(df["R"]), "excess": {b: boot(df[f"excess_{b}"]) for b in bs}},
        "median": {"R": float(df["R"].median()), "excess": {b: float(df[f"excess_{b}"].median()) for b in bs}},
        "closed_per_window": {str(k): float(np.percentile(df["n_w"], k)) for k in (0, 10, 25, 50, 75, 90, 100)},
    }
    out["windows"] = [{"start": r["start"], "end": r["end"], "R": r["R"], "mdd": r["mdd"], "n_closed": int(r["n_w"]),
                       "n_open": int(r["o_w"]), **{f"excess_{b}": r[f"excess_{b}"] for b in bs}} for r in df.to_dict("records")]
    if exp_id == "qld_vol":
        out["p10_by_years"] = {}
        for a, z in d["qld_year_segments"]:
            m = df[(df["start"].str[:4] >= a) & (df["start"].str[:4] <= (z or "9999"))]
            out["p10_by_years"][f"{a}-{z or ''}"] = {"n": len(m), **({"R": fw.percentile(m["R"], q, meth),
                "excess": {b: fw.percentile(m[f"excess_{b}"], q, meth) for b in bs}} if len(m) else {})}
    return out, df


# ---------------------------------------------------------------- 作業特性

def operating(exp_id: str, results: Sequence[Mapping], df: pd.DataFrame, full: Mapping, dist: Mapping, reg: Mapping,
              calendar: Sequence[str]) -> dict:
    """3.2：表一（交易層級抽樣）、表二（每個起點套完整 E9）。只揭露，不拿來挑門檻。"""
    oc = reg["oc"]
    cutoff = reg["distribution"]["cutoff"][reg["experiments"][exp_id]["market"]]
    pool = [{"r": t["r"], "w": t["w"], "exit_date": t["exit"]} for t in full["trades"] if t["exit"] is not None]
    pool_open = [{"r": t["r"], "w": t["w"], "mark_date": r["end"]} for r in results for t in r["trades"] if t["exit"] is None]
    t1 = fw.oc_trade_level(pool, pool_open, df, reg, oc["seed_trade"], oc["n_paths"], cutoff)
    c0 = float(t1.loc[t1["p"].map(lambda p: p == 1.0), "c"].iloc[0])
    mes = fw.month_ends(calendar)
    wins = [{"nav": r["nav"], "bench": r["bench"], "trades": r["trades"], "month_ends": mes} for r in results]
    t2 = fw.oc_window_level(wins, reg, exp_id, c0, oc["seed_boot"], oc["b"], dist["p10"], dist["mdd_bt"], cutoff)
    return {"c0": c0, "pool_n": len(pool), "pool_open_n": len(pool_open),
            "pool_pf": fw._pf_arr(np.array([t["w"] * t["r"] for t in full["trades"] if t["exit"] is not None])),
            "trade_level": t1.to_dict("records"), "window_level": t2}


def full_rule(exp_id: str, ledgers: Sequence[Mapping[str, fr.Ledger]], results: Sequence[Mapping], dist: Mapping, reg: Mapping,
              closes: Mapping[str, pd.Series], calendar: Sequence[str], c0: float) -> dict:
    """表二再算一次，退場條件「最近 12 個月賺的不夠賠的」照真的判法（forward.rolling_pf：含月底還沒賣的那幾筆照收盤估值）。

    forward.oc_window_level 的月底只看已經賣掉的，賺的還抱著、賠的先賣，會高估碰到這條的機會。登記的那張表照留，這張另外放，
    網站的「通過機會」用這張。其他每一條都用同一支 forward._window_e9。"""
    th, exp = reg["thresholds"], fw._Req(exp_id, reg["experiments"][exp_id])
    line, mes = fw.dd_line(dist["mdd_bt"], th["dd_mult"]), fw.month_ends(calendar)
    part, out = fw.E9_FILL_SLEEVE.get(exp_id), {}
    pf_by_window = []
    for lg, r in zip(ledgers, results):
        x = lg[exp_id]
        s, e = r["start"], r["end"]
        fills, ratios = fi.adjust_splits(fi.only_sleeve(x.fills, part), fi.only_sleeve(x.actions, part))
        ms = [m for m in mes if s < m <= e]
        backs = [s if k < th["pf_window_months"] else ms[k - th["pf_window_months"]] for k in range(len(ms))]
        marks = fi.marks_for(closes, [f["sid"] for f in fills], sorted({s, e, *ms}), ratios)
        divs, cost = fi.dividends(fi.only_sleeve(x.actions, part)), fi.exit_cost_for(exp)
        pf_by_window.append([fw.round_trips(fills, divs, marks, b, m, cost) for b, m in zip(backs, ms)])
    for name, c in (("h1", 0.0), ("h0", c0)):
        rows = []
        for r, months in zip(results, pf_by_window):
            w = fw._window_e9({**r, "month_ends": mes}, reg, exp, dist["p10"], line, c)
            hit = any(sum(t.closed for t in rts) >= th["min_trades"] and (v := fw.pf_value(t.pnl - c * t.cost for t in rts)) is not None
                      and v < th["pf_min"] for rts in months)
            e10 = {**w["e10"], "pf12": hit}
            checks = {**w["checks"], "C9": not any(e10.values())}
            rows.append({"pass": all(checks.values()), "checks": checks, "e10": e10})
        out[name] = {"pass_rate": float(np.mean([x["pass"] for x in rows])),
                     "checks": {k: float(np.mean([x["checks"][k] for x in rows])) for k in sorted(rows[0]["checks"])},
                     "e10": {k: float(np.mean([x["e10"][k] for x in rows])) for k in ("dd", "pf12", "lag")}}
    return out


def etf_lag_history(full: Mapping[str, fr.Ledger], reg: Mapping, calendar: Sequence[str]) -> dict:
    """etf：兩種落後定義在過去的觸發率（3.2）。(a) 每個月底當起點往後看 12 個月；(b) 每個月底看近 6 個月。"""
    th = reg["thresholds"]
    s, b = full["etf"].equity(), full["bench:0050"].equity()
    mes = [m for m in fw.month_ends(calendar) if s.index[0] <= m <= s.index[-1]]
    roll = [x for x in (fw.excess_roll6(s, b, m, mes, th["roll_months"], s.index[0]) for m in mes[:-1]) if x is not None]
    hits, n = 0, 0
    for k in range(len(mes) - 13):
        lc = fw.lag_checks(s[s.index >= mes[k]], b[b.index >= mes[k]], mes, mes[k], th["lag_pp"], th["lag_months"],
                           th["roll_months"], mes[k + 12], mes[k])
        hits += lc.a_first is not None
        n += 1
    return {"months": len(roll), "b_rate": float(np.mean([x < -th["lag_pp"] for x in roll])), "a_starts": n,
            "a_rate_12m": hits / n if n else None}
