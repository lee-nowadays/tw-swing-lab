"""前瞻檢查：每次跑完 R 之後，把帳本交給判定程式（forward.py），整理成網站的一列、事件和月結。純函式，不讀檔、不連網。

這裡不定任何規則：門檻、期限、判法都在登記檔和 forward.py（鎖住）。這裡只負責
- 正式資料（台股＝每週的完整資料庫、美股＝Yahoo）才寫事件、月結、期滿判定；台股平日用網站資料先算的叫「暫算」，只更新進度。
- 事件只加不改：記過的退場觸發，之後資料修正也不收回（兩版取較嚴）；期滿判定定案後整列凍結。
- 事後補算的日子（隔天開盤前沒算完的）照實標出來。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Mapping, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

from twswing import forward as fw
from twswing import forward_inputs as fi
from twswing.data.us import nyse_open
from twswing.sitenames import display_name

TAIPEI, NEW_YORK = ZoneInfo("Asia/Taipei"), ZoneInfo("America/New_York")
MARKET_IDS = {"tw": ("breakout", "core_satellite", "etf"), "us": ("qld_vol", "qqq_200ma")}
BENCH_KEY = {"0050": "bench:0050", "QQQ": "bench:QQQ"}
REPORT_ONLY = frozenset({"qqq_200ma"})  # 登記檔：只報告、不產生正式事件
ETF_SIDS = frozenset({"0050", "00631L", "QLD", "QQQ"})
GAP = -0.02  # spec-v3 3.5：持有 ETF 隔夜跳空超過 2% 又沒有除權息
MONTHS = {"breakout": 12, "core_satellite": 12, "qld_vol": 6, "etf": 6, "qqq_200ma": 6}


class CheckError(RuntimeError):
    """檢查跑不下去：停下來、讓排程變紅，不寫任何東西。"""


# ---------------------------------------------------------------- 日曆

def planned_days(after: str, until: str, market: str, closed: Sequence[str]) -> list[str]:
    d, out, shut = date.fromisoformat(after) + timedelta(days=1), [], set(closed)
    while d.isoformat() <= until:
        s = d.isoformat()
        if nyse_open(s) if market == "us" else (d.weekday() < 5 and s not in shut):
            out.append(s)
        d += timedelta(days=1)
    return out


def full_calendar(actual: Sequence[str], market: str, closed: Sequence[str], until: str) -> list[str]:
    """已經過的日子照資料本身（颱風假就會少一天），之後的照證交所公布的休市表、紐約證交所規則。"""
    act = sorted(set(actual))
    return act + planned_days(act[-1], until, market, closed)


def opens_at(day: str, market: str) -> datetime:
    """那天開盤的時間（台股 09:00 台北、美股 09:30 紐約）。"""
    y, m, d = (int(x) for x in day.split("-"))
    return datetime(y, m, d, 9, 0, tzinfo=TAIPEI) if market == "tw" else datetime(y, m, d, 9, 30, tzinfo=NEW_YORK)


def note_runs(runs: Mapping[str, str], days: Sequence[str], now: datetime) -> dict[str, str]:
    """{交易日: 第一次算到那天的時間}：已經有的不動。"""
    out = dict(runs)
    for d in days:
        out.setdefault(d, now.astimezone(TAIPEI).isoformat(timespec="seconds"))
    return out


def backfilled(runs: Mapping[str, str], cal: Sequence[str], market: str) -> list[str]:
    """隔一個交易日開盤前沒算完的日子＝事後補算。"""
    nxt = dict(zip(cal[:-1], cal[1:]))
    return [d for d in sorted(runs) if d in nxt and datetime.fromisoformat(runs[d]) >= opens_at(nxt[d], market)]


# ---------------------------------------------------------------- 帳本 → 判定的輸入

def normalized(ledger):
    """分割、減資換成分割後的股數（forward_inputs.adjust_splits）。沒有分割就是原本那本，一個字都沒動。"""
    if not any(a.get("side") == "split" for a in ledger.actions):
        return ledger, {}
    fills, ratios = fi.adjust_splits(ledger.fills, ledger.actions)
    keep = [dict(a) for a in ledger.actions if a.get("side") != "split"]
    return replace(ledger, fills=fills, actions=keep), ratios


def bench_navs(exp: Mapping, ledgers: Mapping) -> dict[str, pd.Series]:
    out = {}
    for b in exp["benchmarks"]:
        out[b] = fw.composite_nav(ledgers["etf"].equity(), ledgers["bench:0050"].equity(), float(exp["core_weight"])) \
            if b == "comp" else ledgers[BENCH_KEY[b]].equity()
    return out


def with_history(nav: pd.Series, hist: Mapping[str, float] | None, t0: str) -> pd.Series:
    """T0 以前的淨值接在前面（用 T0 那天的比例），落後條件 (b) 才有 6 個月前的月底可以比。"""
    if not hist:
        return nav
    h = pd.Series(hist, dtype=float).sort_index()
    if t0 not in h.index or h.index[-1] != t0:
        raise CheckError(f"T0 以前的淨值要剛好到 {t0}")
    return pd.concat([h[h.index < t0], nav * float(h[t0]) / float(nav[t0])])


def with_opens(fills: Sequence[Mapping], opens: Mapping[str, Mapping], slip: float) -> list[dict]:
    """每筆成交配上第二來源的開盤價（找不到就是 None＝未驗）和帳本記的滑價。opens：{"日期|股票": {"open", "source"}}。
    只有零股的那筆不配：登記的零股要比盤中零股第一次撮合價，整股開盤價不能拿來充數（零股未驗）。"""
    out = []
    for f in fills:
        o = (opens.get(f"{f['date']}|{f['sid']}") or {}) if f.get("board_shares", 1) > 0 else {}
        out.append({**f, "slip_model": slip, "official_open": o.get("open"), "open_source": o.get("source")})
    return out


def exp_inputs(exp_id: str, reg: Mapping, ledgers: Mapping, cal: Sequence[str], closes: Mapping, opens: Mapping,
               asof: str) -> dict:
    """e10_check、e9_verdict 共用的輸入。"""
    exp = reg["experiments"][exp_id]
    lg, ratios = normalized(ledgers[exp_id])
    part = fw.E9_FILL_SLEEVE.get(exp_id)
    fills = [f for f in fi.only_sleeve(lg.fills, part) if f.get("side") in ("buy", "sell")]
    if exp_id == "etf":  # spec-v3 1 節：ETF 換檔規則的一筆交易＝每次 00631L 進出
        fills = [f for f in fills if str(f["sid"]) == "00631L"]
    mes = fw.complete_month_ends(cal)
    days = sorted({d for d in [exp["t0"], *mes, asof, max(x for x in cal if x <= exp["t_end"])] if exp["t0"] <= d <= asof})
    return {"exp_id": exp_id, "asof": asof, "calendar": list(cal), "nav": lg.equity(), "bench_nav": bench_navs(exp, ledgers),
            "fills": with_opens(fills, opens, float(lg.meta["slip_model"])), "divs": fi.dividends(fi.only_sleeve(lg.actions, part)),
            "marks": fi.marks_for(closes, [f["sid"] for f in fills], days, ratios), "exit_cost": fi.exit_cost_for(exp),
            "month_ends": mes, "ledger": lg}


def e10_of(x: Mapping, reg: Mapping, dist_bytes: bytes, history: Mapping | None, asof: str) -> fw.E10Result:
    exp = reg["experiments"][x["exp_id"]]
    y = {k: x[k] for k in ("exp_id", "nav", "bench_nav", "fills", "divs", "marks", "exit_cost", "month_ends")}
    if exp["kind"] == "paper":
        y["mdd_bt"] = fw.dist_entry(dist_bytes, reg, x["exp_id"])["mdd_bt"]
    elif history:
        h = history[x["exp_id"]]
        y["nav"] = with_history(y["nav"], h[x["exp_id"]], exp["t0"])
        y["bench_nav"] = {b: with_history(s, h[BENCH_KEY[b]], exp["t0"]) for b, s in y["bench_nav"].items()}
        y["month_ends"] = fw.complete_month_ends(set(x["calendar"]) | set(h[x["exp_id"]]))
    return fw.e10_check(y, reg, asof)


def merge_e10(results: Sequence[fw.E10Result], events: Sequence[Mapping], exp_id: str) -> fw.E10Result:
    """兩版程式、以前記過的觸發合在一起（取較嚴）：同一種條件、同一個基準只留最早的一次；記過的不收回。"""
    got: dict[tuple, fw.Trigger] = {}
    for r in results:
        for t in r.triggers:
            k = (t.kind, t.bench)
            if k not in got or t.date < got[k].date:
                got[k] = t
    for e in events:
        if e.get("strategy") == exp_id and e.get("kind") == "e10_trigger":
            for v in (e["values"], *e["values"].get("also", ())):
                k = (v["kind"], v.get("bench"))
                if k not in got or v["date"] <= got[k].date:  # 同一天就用當初記的數字，不會一直多出更正
                    got[k] = fw.Trigger(v["kind"], v["date"], v["value"], v["limit"], v.get("bench"))
    return fw.E10Result(tuple(sorted(got.values(), key=lambda t: (t.date, t.kind, t.bench or ""))), dict(results[0].checks))


def one_event_a_day(triggers: Sequence[Mapping]) -> list[dict]:
    """事件的鍵是（策略、種類、日期）：同一天碰到兩條（例如同時落後兩個基準）要合成一筆，不然兩筆會一直互相取代。"""
    out: dict[str, dict] = {}
    for t in triggers:
        if t["date"] in out:
            out[t["date"]].setdefault("also", []).append(dict(t))
        else:
            out[t["date"]] = dict(t)
    return list(out.values())


def not_looser(e9: fw.Verdict, e10: fw.E10Result, win: fw.Window) -> fw.Verdict:
    """窗內記過退場觸發、後來資料修正又算不到了：C9 照記過的算（兩版取較嚴），不能因此變成過。"""
    hit = [t for t in e10.triggers if win.start < t.date <= win.end]
    if e9.state in ("pending", "fail") or not hit or not e9.checks.get("C9"):
        return e9
    checks = {**e9.checks, "C9": {**e9.checks["C9"], "pass": False, "value": len(hit), "note": "記過的退場條件，資料修正後不收回"}}
    return replace(e9, state="fail", final=True, checks=checks, reasons=("沒過：C9（中途記過退場條件，資料修正後不收回）", *e9.reasons))


def after_limit(e9: fw.Verdict, cal: Sequence[str], win: fw.Window, grace: int, today: str) -> fw.Verdict:
    """增補 S6：期滿後第 grace 個交易日還沒定案就是無法判定，之後才補齊也不能翻成過（沒過照樣是沒過）。"""
    after = [d for d in cal if d > win.end]
    if len(after) < grace or today <= after[grace - 1] or e9.state not in ("pass", "undetermined") or \
            (e9.state == "undetermined" and e9.final):
        return e9
    return replace(e9, state="undetermined", final=True, reasons=(
        f"期滿後第 {grace} 個交易日還沒定案；照共識不延期，建議移除；原因不是策略本身；要不要移除由你決定", *e9.reasons))


# ---------------------------------------------------------------- 事件檔

def check_events(events: Sequence[Mapping], today: str) -> None:
    """M-p：事件檔照寫入順序 detected_on 只能往後、不能是未來；event_id 要和內容對得上。不合 → 不判。"""
    last = ""
    for n, e in enumerate(events, 1):
        d = str(e.get("detected_on") or "")
        if len(d) != 10 or d < last or d > today:
            raise CheckError(f"事件檔第 {n} 筆的偵測日 {d or '空的'} 不對（前一筆 {last or '沒有'}、今天 {today}）")
        if e.get("event_id") != fw._event_id(e):
            raise CheckError(f"事件檔第 {n} 筆的內容和編號對不上，被改過")
        last = d


def suspects(ledger, closes: Mapping[str, pd.Series], opens: Mapping[str, pd.Series]) -> list[dict]:
    """3.5：持有 ETF、隔夜跳空超過 2%、那天又沒有除權息或分割 → missing_action_suspect（只記，不改帳本）。"""
    acts = {(a["date"], str(a["sid"])) for a in ledger.actions}
    pos: dict[str, int] = {}
    fills: dict[str, list] = {}
    for f in ledger.fills:
        fills.setdefault(f["date"], []).append(f)
    out, prev = [], None
    for d in sorted({r["date"] for r in ledger.rows}):
        for sid, n in sorted(pos.items()):
            if n > 0 and prev and sid in ETF_SIDS and (d, sid) not in acts:
                c, o = closes[sid].get(prev), opens[sid].get(d)
                if c and o and o / c - 1 < GAP:
                    if out and out[-1]["trigger_date"] == d:  # 事件一天一筆：同一天第二檔記在同一筆
                        out[-1]["values"].setdefault("also", []).append(sid)
                    else:
                        out.append({"kind": "missing_action_suspect", "trigger_date": d,
                                    "values": {"sid": sid, "gap": round(o / c - 1, 4)}})
        for a in ledger.actions:
            if a.get("side") == "split" and a["date"] == d:
                pos[str(a["sid"])] = pos.get(str(a["sid"]), 0) + int(a["shares"])
        for f in fills.get(d, ()):
            sid = str(f["sid"])
            pos[sid] = pos.get(sid, 0) + (int(f["shares"]) if f["side"] == "buy" else -int(f["shares"]))
        prev = d
    return out


# ---------------------------------------------------------------- 月結

def month_close(exp_id: str, ledger, bench: Mapping[str, pd.Series], month_ends: Sequence[str], through: str) -> dict[str, dict]:
    """2.5：每個結束的月份一份：到那天為止的帳本檢查碼、累計報酬、相對基準。下個月重算變了就是資料被改過。"""
    rows, fills = ledger.sha_inputs()
    nav, out = ledger.equity(), {}
    for m in month_ends:
        if not nav.index[0] < m <= through:
            continue
        r = float(nav[m] / nav.iloc[0] - 1)
        out[m] = {"ledger_sha": fw.ledger_sha([x for x in rows if x["date"] <= m], [x for x in fills if x["date"] <= m]),
                  "R": r, "excess": {b: r - float(s[m] / s.iloc[0] - 1) for b, s in bench.items()}}
    return out


# ---------------------------------------------------------------- 一個市場跑一次

def skipped_count(ledger, part: str | None) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in fi.only_sleeve(ledger.skipped, part):
        out[str(x.get("code"))] = out.get(str(x.get("code")), 0) + 1
    return out


def oc_of(oc: Mapping | None, exp_id: str, linked_to: str | None = None) -> dict:
    """作業特性（期初揭露用，退場條件照真的判法算的那張表）：真的有用時過的機會、沒用時過的機會、有用卻碰到退場條件的機會。"""
    w = (((oc or {}).get("experiments") or {}).get(exp_id) or {}).get("full_rule")
    if not w:
        return {"pass_if_edge": None, "pass_if_no_edge": None, "e10_false_kill": None}
    out = {"pass_if_edge": w["h1"]["pass_rate"], "pass_if_no_edge": w["h0"]["pass_rate"], "e10_false_kill": w["h1"]["e10"]["pf12"]}
    if linked_to:  # 連動的那個沒過，它也不會過：機會不會比那個高
        up = oc_of(oc, linked_to)
        out.update({k: min(out[k], up[k]) for k in ("pass_if_edge", "pass_if_no_edge") if up[k] is not None})
    return out


def run_market(market: str, *, reg: Mapping, reg_sha: str, dist: Mapping, dist_bytes: bytes, oc: Mapping | None,
               versions: Mapping[str, Mapping], closes: Mapping[str, pd.Series], data_opens: Mapping[str, pd.Series],
               second_opens: Mapping[str, Mapping[str, Mapping]], prev: Mapping[str, Mapping], events: Sequence[Mapping],
               closings: Mapping, runs: Mapping[str, str], now: datetime, formal: bool,
               statuses: Mapping[str, str], close_through: str | None = None) -> dict:
    """versions：{"locked": {帳本}, "current": {帳本}}（暫算只給 current）。回傳 {rows, events（新增的）, closings, runs}。"""
    fw.require_frozen(reg)
    today = now.astimezone(TAIPEI).date().isoformat()
    check_events(events, today)
    ids = MARKET_IDS[market]
    cur = versions["current"]
    locked = versions.get("locked", cur)
    actual = list(cur[ids[0]].equity().index)
    through, t0 = actual[-1], actual[0]
    closed = dist["calendar"]["tw_closed_after_t0"]
    last_end = max(reg["experiments"][i]["t_end"] for i in ids)
    until = (date.fromisoformat(max(last_end, today)) + timedelta(days=60)).isoformat()
    cal = full_calendar(actual, market, closed, until)
    runs = note_runs(runs, actual[1:], now)
    bf = backfilled(runs, cal, market)
    all_events, new, rows, verdicts = list(events), [], {}, {}
    closings = {k: dict(v) for k, v in closings.items()}
    for i in ids:
        exp = reg["experiments"][i]
        fin = next((e for e in reversed(all_events) if e.get("strategy") == i and e.get("kind") == "e9_verdict"), None)
        if fin is not None:  # 定案了：整列凍結，之後資料再改也不翻
            verdicts[i] = fw.Verdict(fin["values"]["state"], {}, (fin["values"]["reason"],), True)
            rows[i] = dict(prev[i])
            continue
        win = fw.window(i, reg, cal)
        ended = through >= win.end
        # 期滿了資料還沒補齊：過了上限（第 20 個交易日）照規則定案成無法判定，不會一直等
        passed = [d for d in cal if win.end < d < today]
        late = formal and not ended and len(passed) >= reg["thresholds"]["undetermined_grace_days"]
        asof = passed[-1] if late else through
        a10 = min(through, win.end) if exp["kind"] == "paper" else through
        xs = {v: exp_inputs(i, reg, lg, cal, closes, second_opens.get(i, {}), min(through, win.end) if exp["kind"] == "paper" else through)
              for v, lg in (("locked", locked), ("current", cur))}
        hist = dist.get("history") if exp["kind"] != "paper" else None
        e10 = merge_e10([e10_of(xs[v], reg, dist_bytes, hist, a10) for v in ("locked", "current")], all_events, i)
        c2 = fw.c2_from_ledgers({"locked": locked[i], "current": cur[i]}, reg, i)
        extra, issues = [], []
        e9 = None
        if formal and exp["kind"] == "paper" and (ended or late):
            base = {"track": "new", "ledgers": {v: xs[v]["ledger"] for v in xs}, "dist_bytes": dist_bytes,
                    "events": all_events, "asof": asof}
            if exp.get("linked_to"):
                base["linked"] = verdicts[exp["linked_to"]]
            keys = ("exp_id", "calendar", "nav", "bench_nav", "fills", "divs", "marks", "exit_cost")
            pair = [{**{k: xs[v][k] for k in keys}, **base} for v in ("locked", "current")]
            e9, two = fw.e9_two_versions(pair[0], pair[1], reg)
            e9 = after_limit(not_looser(e9, e10, win), cal, win, reg["thresholds"]["undetermined_grace_days"], today)
            if two and e9.final:
                extra.append({**two, "trigger_date": win.end})
            verdicts[i] = e9
            if e9.state == "fail" and e9.checks.get("C11", {}).get("pass") is None and "C11" in e9.checks:
                issues.append("還有沒解決的資料問題（只列出來，不影響這次的結果）")
        elif exp["kind"] == "paper" and today > win.end:
            issues.append("期滿了，等完整資料")
        else:
            verdicts[i] = fw.Verdict("pending")
        part = fw.E9_FILL_SLEEVE.get(i)
        x = xs["locked"]
        trades = fw.round_trips(x["fills"], x["divs"], x["marks"], t0, a10, x["exit_cost"])
        unv = sum(1 for f in x["fills"] if f["official_open"] is None and f.get("board_shares", 1) > 0)
        if formal and unv:
            issues.append(f"{unv} 筆成交還沒核到第二家的開盤價")
        if formal:
            bench = bench_navs(exp, locked)
            old = closings.get(i, {})
            for m, c in month_close(i, locked[i], bench, xs["locked"]["month_ends"], min(through, close_through or through)).items():
                was = old.get(m)
                if was is None:
                    old[m] = {**c, "closed_on": today, "c2": c2.state}
                elif was["ledger_sha"] != c["ledger_sha"] and was.get("latest_sha") != c["ledger_sha"]:
                    extra.append({"kind": "data_revised", "trigger_date": m,
                                  "values": {"old": was["ledger_sha"], "new": c["ledger_sha"],
                                             "R_change": round(c["R"] - was["R"], 8)}})
                    was["latest_sha"] = c["ledger_sha"]
            closings[i] = old
            extra += suspects(locked[i], closes, data_opens)
            seen = {d for e in all_events if e.get("kind") == "backfill" and e.get("strategy") == i for d in e["values"]["days"]}
            fresh = [d for d in bf if d not in seen and d <= min(through, win.end)]
            if fresh:
                extra.append({"kind": "backfill", "trigger_date": fresh[-1], "values": {"days": fresh}})
            if c2.state == "two_versions" and not any(e["kind"] == "code_change" and e["strategy"] == i for e in all_events):
                extra.append({"kind": "code_change", "trigger_date": through, "values": {"lock": "r_lock"}})
        meta = {"id": i, "name": display_name(i), "kind": exp["kind"], "status": statuses[i], "window": win,
                "asof": min(through, win.end), "data_through": through, "registration_sha": reg_sha, "oc": oc_of(oc, i, exp.get("linked_to")),
                "issues": issues, "backfilled_dates": [d for d in bf if d <= win.end], "c2": c2,
                "live_streak_need": reg["thresholds"]["live_streak"],
                "n_closed": fw.n_closed(trades), "c3_limit": None if exp["e9_type"] == "etf" else reg["thresholds"]["c3_min_trades"],
                "window_months": exp.get("months") or MONTHS[i], "pf_window_months": reg["thresholds"]["pf_window_months"],
                "thresholds": reg["thresholds"], "skipped": skipped_count(locked[i], part),
                "disclosure": {"show": exp["kind"] == "paper", "d1_extended": True, "d8_signed": True}}
        row = fw.status_row(e9, e10, meta)
        row["provisional"] = not formal
        known = {(v["kind"], v.get("bench")) for e in all_events if e.get("strategy") == i and e.get("kind") == "e10_trigger"
                 for v in (e["values"], *e["values"].get("also", ()))}
        row["provisional_trigger"] = not formal and bool(e10.triggers) and not any((t.kind, t.bench) in known for t in e10.triggers)
        if formal and i not in REPORT_ONLY:
            merged = {**row["e10"], "triggers": one_event_a_day(row["e10"]["triggers"])}
            got = fw.new_events(all_events, {**row, "e10": merged, "extra_events": extra}, today,
                                fw.ledger_sha(*locked[i].sha_inputs()))
            all_events += got
            new += got
        rows[i] = row
    return {"rows": rows, "events": new, "closings": closings, "runs": runs, "through": through}
