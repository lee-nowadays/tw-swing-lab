"""前瞻檢查登記後的第 2、3 步（docs/r6/after-registration.md）：算「過去最差」那條線和作業特性，再填進登記檔一次。

    python scripts/r6_freeze.py compute --db data/twswing.sqlite --out freeze/     # 只用 2026-12-18 以前的資料
    python scripts/r6_freeze.py verify  --db data/twswing.sqlite --dir results/    # 抽幾段用 R 原本的程式重跑，帳本要一字不差
    python scripts/r6_freeze.py amend                                             # 使用者說好之後才跑：填三個 sha、寫修訂紀錄

compute 不看、不算任何 12/18 之後的資料，也不改登記檔。amend 只填 dist_sha、oc_sha、r_lock.ref_ledger_sha，其他一個字都不動
（forward.amendment_ok 核），而且 git 歷史裡不能已經有前瞻結果檔。
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402

from twswing import forward as fw  # noqa: E402
from twswing import forward_data as data_  # noqa: E402
from twswing import forward_dist as fd  # noqa: E402
from twswing import forward_replay as fr  # noqa: E402
from twswing.data.us import nyse_open  # noqa: E402

REG, SHA = ROOT / "config" / "r6_forward_registration.json", ROOT / "config" / "r6_reg.sha256"
DIST, OC = ROOT / "results" / "r6_forward_dist.json", ROOT / "results" / "r6_forward_oc.json"
TAIPEI = ZoneInfo("Asia/Taipei")
US_FIRST = "2006-07-03"  # 登記的期間從 2006-07 起（QLD 2006-06-21 上市）


def dump(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False, default=float) + "\n").encode("utf-8")


def load_reg() -> dict:
    return fw.load_registration(REG.read_bytes(), SHA.read_text(encoding="utf-8"))


def locked_code_ok(reg: dict) -> None:
    """現在的 R 和判定程式要和登記時鎖住的一字不差，算出來的線才是登記的那條。"""
    for lock in ("r_lock", "judge_lock"):
        for f, want in reg[lock]["files"].items():
            got = fw._sha((ROOT / f).read_bytes())
            if got != want:
                raise SystemExit(f"{f} 和登記時不一樣，不能算")


def tw_window_days(reg: dict, exp_id: str, closed: set[str]) -> int:
    """前瞻窗的台股交易日數（T0 之後到期滿）：平日扣掉證交所公布的休市日。"""
    e = reg["experiments"][exp_id]
    d, end, n = date.fromisoformat(e["t0"]) + timedelta(days=1), e["t_end"], 0
    while d.isoformat() <= end:
        n += d.weekday() < 5 and d.isoformat() not in closed
        d += timedelta(days=1)
    return n


def us_window_days(reg: dict, exp_id: str) -> int:
    e = reg["experiments"][exp_id]
    d, n = date.fromisoformat(e["t0"]) + timedelta(days=1), 0
    while d.isoformat() <= e["t_end"]:
        n += nyse_open(d.isoformat())
        d += timedelta(days=1)
    return n


def tw_closed() -> set[str]:
    """台股休市日：證交所公布的 2027 年休市表，加上 2026-12-25。少於 10 天當作沒抓到。"""
    from twswing.web.sources import Http
    from twswing.web.trading_calendar import KNOWN_CLOSED, fetch_tw_holidays
    days, notes = fetch_tw_holidays(Http(), date(2026, 12, 28))
    out = {d for d in days if d.startswith("2027")}
    if len(out) < 10:
        raise SystemExit(f"沒抓到 2027 年休市表：{notes}")
    return out | set(KNOWN_CLOSED)


def compute(a) -> int:
    reg = load_reg()
    locked_code_ok(reg)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cut = reg["distribution"]["cutoff"]
    say = lambda s: print(s, flush=True)  # noqa: E731
    t0 = time.time()
    closed = tw_closed()
    # ---------- 台股
    tw = data_.load_finmind(a.db, cut["tw"])
    cal = fr.tw_calendar(tw.prices)
    if cal[-1] != cut["tw"]:
        raise SystemExit(f"台股資料只到 {cal[-1]}，不到 {cut['tw']}")
    n_tw = {i: tw_window_days(reg, i, closed) for i in ("breakout", "core_satellite")}
    if len(set(n_tw.values())) != 1:
        raise SystemExit("兩個台股實驗的窗長不一樣")
    n = n_tw["breakout"]
    first = fd.first_start(cal, cal[0], fr.tw_window_days(reg), reg["distribution"]["periods"]["tw"][0])
    starts = fw.window_starts(cal, first, reg["distribution"]["step"], n, cut["tw"])
    wins = [(s, cal[cal.index(s) + n]) for s in starts]
    full = (first, cut["tw"])
    say(f"台股：{len(wins)} 個起點（{starts[0]}～{starts[-1]}），每段 {n} 個交易日；資料 {cal[0]}～{cal[-1]}")
    # ---------- 美股（先跑：抓不到資料就早點停）
    us = data_.us_through(data_.fetch_us(), cut["us"])
    rf, fx = (s[s.index <= cut["us"]] for s in (data_.fetch_fred("DTB3"), data_.fetch_fred("DEXTAUS")))
    frames = fr.us_frames(us)
    ucal = fd.us_calendar(frames)
    m = us_window_days(reg, "qld_vol")
    ustarts = fw.window_starts(ucal, US_FIRST, reg["distribution"]["step"], m, cut["us"])
    uwins = [(s, ucal[ucal.index(s) + m]) for s in ustarts]
    say(f"美股：{len(uwins)} 個起點（{ustarts[0]}～{ustarts[-1]}），每段 {m} 個交易日")
    uled = {w: fd.run_us_window(reg, frames, ucal, *w, rf, fx, cut["us"]) for w in uwins + [(US_FIRST, cut["us"])]}
    # ---------- 台股重放（一個多小時：先把資料的檢查碼算好，跑完存一份在本機，後面算到一半出錯可以接著算）
    shas_tw, shas_us = data_.tw_shas(tw), us_shas(us, rf, fx, ucal)
    key = fw._sha(fw._canon([shas_tw, wins, full, reg["r_lock"]["files"]]))
    kept = Path(a.keep) / f"{key}.pkl" if a.keep else None
    if kept and kept.exists():
        led = {w: {k: fr.Ledger(**v) for k, v in x.items()} for w, x in pickle.loads(kept.read_bytes()).items()}
    else:
        led = fd.run_tw_windows(reg, tw, wins + [full], say, workers=a.workers)
        if kept:
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_bytes(pickle.dumps({w: {k: vars(v) for k, v in x.items()} for w, x in led.items()}))
    say(f"台股重放 {time.time() - t0:.0f} 秒")
    # ---------- 分布、作業特性
    dist = {"note": "過去最差那條線（spec-v3 3.1 方法 A）；只用 2026-12-18 以前的資料。判定讀 p10、mdd_bt，其他是揭露。",
            "made_at": datetime.now(TAIPEI).isoformat(timespec="seconds"), "commit": os.environ.get("GITHUB_SHA") or head(),
            "registration_sha256": fw._sha(REG.read_bytes()), "cutoff": cut,
            "calendar": {"tw_closed_after_t0": sorted(d for d in closed if d > cut["tw"]), "tw_days": n, "us_days": m},
            "data": {"tw": {**shas_tw, "first": cal[0], "last": cal[-1], "source": "FinMind 完整資料庫",
                            "from_run": os.environ.get("DB_RUN_ID", "")},
                     **shas_us},
            "tw_first_start_note": "起點要往前 600 個日曆天都有日K（forward_replay M-k），資料從 2015-01-05 起，所以第一個起點不是 2015 年",
            "env": env(), "experiments": {}}
    oc = {"note": "作業特性（spec-v3 3.2）：策略真的有用、完全沒用時各有多少機會過。只揭露，不改門檻。", "experiments": {}}
    closes = fd.closes_of(tw.prices)
    uclose = {t: f["close"].astype(float) for t, f in frames.items()}
    for i, books, whole, cl, c, days in (*((i, [led[w] for w in wins], led[full], closes, cal, n) for i in ("breakout", "core_satellite")),
                                         ("qld_vol", [uled[w] for w in uwins], uled[(US_FIRST, cut["us"])], uclose, ucal, m)):
        results, whole = [fd.window_result(i, x, reg, cl) for x in books], fd.window_result(i, whole, reg, cl)
        dist["experiments"][i], df = fd.distribution(i, results, reg, c, days)
        oc["experiments"][i] = fd.operating(i, results, df, whole, dist["experiments"][i], reg, c)
        oc["experiments"][i]["full_rule"] = fd.full_rule(i, books, results, dist["experiments"][i], reg, cl, c, oc["experiments"][i]["c0"])
        say(f"{i} 算好（{time.time() - t0:.0f} 秒）")
    oc["experiments"]["etf"] = {"lag_history": fd.etf_lag_history(led[full], reg, cal)}
    shas = {**{f"tw:{k}": v for k, v in fd.ledger_shas(led[wins[-1]]).items()},
            **{f"us:{k}": v for k, v in fd.ledger_shas(uled[uwins[-1]]).items()}}
    dist["ref_ledger"] = {"windows": {"tw": list(wins[-1]), "us": list(uwins[-1])}, "ledgers": shas,
                          "sha256": fd.combined_sha(shas)}
    # 兩條「網站每天照算」的規則，落後條件 (b) 要看 T0 以前 6 個月底：從最早的起點一路跑到 T0 的淨值，留最後 8 個月（T0＝1）
    whole_us = uled[(US_FIRST, cut["us"])]
    dist["history"] = {i: {k: tail(x[k]) for k in (i, b)} for i, x, b in (("etf", led[full], "bench:0050"),
                                                                       ("qqq_200ma", whole_us, "bench:QQQ"))}
    dist["check_windows"] = {"/".join(w): fd.ledger_shas(led[w]) for w in (wins[0], wins[len(wins) // 2], wins[-1])}
    (out / DIST.name).write_bytes(dump(dist))
    (out / OC.name).write_bytes(dump(oc))
    say(f"寫好：dist {fw._sha((out / DIST.name).read_bytes())}、oc {fw._sha((out / OC.name).read_bytes())}（{time.time() - t0:.0f} 秒）")
    return 0


def us_shas(us, rf, fx, ucal) -> dict:
    s = lambda x: data_.content_sha(pd.DataFrame({"d": x.index.astype(str), "v": x.to_numpy(float)}), ["d", "v"], ["d"])  # noqa: E731
    return {"us": {"prices": data_.content_sha(us, ["stock_id", "date", "open", "close", "dividend"], ["stock_id", "date"]),
                   "first": ucal[0], "last": ucal[-1], "source": "Yahoo Finance"}, "rf": s(rf), "fx": s(fx)}


def tail(ledger, since: str = "2026-05-01") -> dict[str, float]:
    """最後一天＝1 的淨值，只留每個月底和最後一天：落後條件只看月底，每天的等於把行情公開出去。"""
    x = ledger.equity()
    return month_ends_only({d: float(v) for d, v in (x / float(x.iloc[-1])).items() if d >= since})


def month_ends_only(h: dict) -> dict:
    keep = set(fw.month_ends(h)) | {max(h)}
    return {d: v for d, v in h.items() if d in keep}


def env() -> dict:
    import numpy
    import pandas
    return {"python": sys.version.split()[0], "numpy": numpy.__version__, "pandas": pandas.__version__}


def head() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def verify(a) -> int:
    """抽三段（第一段、中間、最後一段），用 R 原本的 run_tw_replay 整段重跑，帳本檢查碼要和分布檔記的一樣。"""
    reg = load_reg()
    locked_code_ok(reg)
    dist = json.loads((Path(a.dir) / DIST.name).read_text(encoding="utf-8"))
    cut = dist["cutoff"]["tw"]
    tw = data_.load_finmind(a.db, cut)
    if {k: dist["data"]["tw"][k] for k in ("prices", "actions", "stocks")} != data_.tw_shas(tw):
        print("資料和算分布那次不一樣：FinMind 改過以前的資料，這次不能拿來核")
        return 1
    wins = sorted(dist["check_windows"])
    for k in wins if a.part is None else wins[a.part:a.part + 1]:
        s, e = k.split("/")
        days = [d for d in fr.tw_calendar(tw.prices) if s <= d <= e]
        since = (date.fromisoformat(s) - timedelta(days=fr.tw_window_days(reg) + 30)).isoformat()
        part = fr.TwData(tw.prices[(tw.prices["date"] >= since) & (tw.prices["date"] <= e)],
                         tw.actions[tw.actions["date"] <= e], e, stocks=tw.stocks)
        got = fd.ledger_shas(fr.run_tw_replay(fd.reg_at(reg, s), part, days))
        ok = got == dist["check_windows"][k]
        print(f"{k}：{'一樣' if ok else '不一樣'}", flush=True)
        if not ok:
            return 1
    return 0


# ---------------------------------------------------------------- 修訂登記檔

def amended(reg: dict, dist_raw: bytes, oc_raw: bytes, at: datetime, cutoff: dict) -> dict:
    """新的登記檔：只填三個 sha、加一筆修訂紀錄。不合 forward.amendment_ok → 拒絕。"""
    dist = json.loads(dist_raw)
    if dist["registration_sha256"] != fw._sha(dump_reg(reg)):
        raise SystemExit("分布不是照現在這份登記檔算的")
    new = json.loads(json.dumps(reg))
    fills = {"distribution.dist_sha": fw._sha(dist_raw), "oc.oc_sha": fw._sha(oc_raw),
             "r_lock.ref_ledger_sha": dist["ref_ledger"]["sha256"]}
    for path, v in fills.items():
        a, b = path.split(".")
        new[a][b] = v
    new["amendments"] = [*reg["amendments"], {
        "what": "填三個算出來的檢查碼（4.3 第 2 步，每個只能填一次）", "old": {k: None for k in fills}, "new": fills,
        "why": "過去最差那條線、作業特性、參考帳本算好了，只用 2026-12-18 以前的資料；在這之前沒有算過任何前瞻結果。"
               "台股第一個起點是 2016 年 8 月不是 2015 年：重放器要起點往前 600 天的日K，資料從 2015-01-05 起",
        "at": at.astimezone(TAIPEI).isoformat(timespec="seconds"), "known_market_cutoff": cutoff}]
    ok, errs = fw.amendment_ok(reg, new)
    if not ok:
        raise SystemExit("修訂不合規則：" + "；".join(errs))
    fw.require_frozen(new)
    return new


def dump_reg(reg: dict) -> bytes:
    import runpy
    return runpy.run_path(str(ROOT / "scripts" / "r6_registration.py"))["dump_json"](reg)


def no_results_yet(repo: Path) -> None:
    """4.3：這個 commit 的歷史裡不能有任何前瞻結果檔。"""
    seen = subprocess.run(["git", "log", "--all", "--format=%H", "--", *fw.FORWARD_RESULT_PATHS], cwd=repo, capture_output=True, text=True)
    if seen.returncode or seen.stdout.strip() or not fw.freeze_order_ok(
            p for p in fw.FORWARD_RESULT_PATHS if (repo / p).exists()):
        raise SystemExit("歷史裡已經有前瞻結果：凍結順序不對，不能填")


def amend(a) -> int:
    import runpy
    reg = load_reg()
    locked_code_ok(reg)
    no_results_yet(ROOT)
    now = datetime.now(TAIPEI)
    # T0 之後的休市日照分布檔凍結的那張表；颱風假那種臨時休市用 --tw-closed 補
    closed = (set(json.loads(DIST.read_bytes())["calendar"]["tw_closed_after_t0"]) | set((a.tw_closed or "").split(","))) - {""}
    cutoff = runpy.run_path(str(ROOT / "scripts" / "r6_registration.py"))["market_cutoff"](now, closed)
    new = amended(reg, DIST.read_bytes(), OC.read_bytes(), now, cutoff)
    raw = dump_reg(new)
    REG.write_bytes(raw)
    SHA.write_text(fw._sha(raw) + "\n", encoding="utf-8")
    load_reg()
    print(f"填好了。新的登記檔檢查碼：{fw._sha(raw)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="前瞻檢查：算過去最差那條線、填登記檔")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compute")
    c.add_argument("--db", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--keep", help="重放結果先存這裡（只在自己的機器或快取，不公開）")
    c.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    v = sub.add_parser("verify")
    v.add_argument("--db", required=True)
    v.add_argument("--dir", default=str(ROOT / "results"))
    v.add_argument("--part", type=int, default=None)
    m = sub.add_parser("amend")
    m.add_argument("--tw-closed", default=None, help="休市表以外、臨時休市的日子（颱風假），逗號分開")
    a = ap.parse_args(argv)
    return {"compute": compute, "verify": verify, "amend": amend}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
