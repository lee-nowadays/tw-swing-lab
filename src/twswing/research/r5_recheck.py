"""第五輪 N1：引擎修正後，照 config/r5_recheck_registration.json（事前登記，已先單獨 commit）重驗新高突破並判定去留。

    python -m twswing.research.r5_recheck --db data/twswing.sqlite     # 結果寫到 results/r5_recheck.json
    python -m twswing.research.r5_recheck --db ... --no-attribution    # 不跑變動歸因表（只報告的部分，比較快）

為什麼不用一般回測（backtest.run）：一般回測的凍結機制會把「重跑後沒過」寫成「只報告、不換」，判定的對象還是格點
最佳、不一定是實際在跑的參數。這裡只跑登記的凍結參數，判定直接決定去留：
- 成交 (A) 隔天開盤、(B) 2020-10-26 以前零股改成交日收盤，各自用 pattern_status 的原門檻（raw 數字）判定；
- 兩種都過才留在模擬實驗；任何一種沒過就移除：把型態從 config/strategy.json 的 kept／patterns 拿掉、寫進
  removed_by_recheck（之後一般回測包括 --reselect-patterns 都不能選回來），核心加衛星跟著移除。
  twswing/status.py 的模擬實驗登記要人照結果改（程式會印提醒）。
- 0050 基準用同一套成本、同一個成交選項重跑。
只報告（不參與判定）：下市部位當 0 元、零股每邊 0.5%、手續費 6 折＋零股 0.2%、變動歸因表。

凍結：results/r5_recheck.json 已經存在時，記的登記 sha256 跟現在不同 → 拒絕執行（--force 也不行）；
相同 → 不重跑（要 --force）。
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from twswing.analysis.panel import Panel
from twswing.analysis.patterns import PatternParams
from twswing.research import backtest as bt
from twswing.sim.engine import INTRADAY_ODD_LOT_FROM, LEGACY_FIXES, R5_FIXES, Costs, Fixes, State
from twswing.sim.portfolios import INITIAL_CAPITAL, Context, StrategyConfig, engine_for, new_state, run_portfolio

ROOT = Path(__file__).resolve().parents[3]
REG_PATH = ROOT / "config" / "r5_recheck_registration.json"
RESULTS_PATH = ROOT / "results" / "r5_recheck.json"
FILLS = {"A": "open", "B": "after_hours_before_2020"}
# 結果檔一起列的已知偏差（不參與判定；分析師程式審查建議 3、4）
KNOWN_BIASES = [
    "(B) 盤後零股的買進金額和賣出所得在開盤那一刻就入帳：同一天開盤其他買單看到的現金用到了當天收盤價（量很小，只有零股部分）",
    "(B) 賣出時成交日收盤鎖跌停，盤後零股不一定賣得掉：照登記仍算成交，次數在 fills_skipped 的 report_counts"
    "（sell_odd_after_hours_close_limit_down）",
    "(B) 年度再平衡的部分賣出不套用盤後零股（登記的設定不再平衡，不影響判定）",
]
# 登記 engine.fixes 的代號 → Fixes 的開關（Fixes 每個開關都要在這裡，新增開關沒對到登記就拒絕執行）
REG_FIX_FLAGS = {"F1": "delist_exit", "F2": "ma_traded_days", "F6": "cash_floor"}


def load_registration(path: str | Path = REG_PATH) -> tuple[dict, str]:
    raw = Path(path).read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def judge_costs(reg: dict) -> Costs:
    c = reg["costs"]
    return Costs(commission_rate=c["commission_rate"], commission_discount=c["commission_discount"],
                 min_commission=c["min_commission"], stock_tax=c["stock_tax"], etf_tax=c["etf_tax"],
                 slippage=c["slippage"], odd_lot_extra=c["odd_lot_extra"], board_lot=c["board_lot"],
                 odd_lot_separate_order=c["odd_lot_separate_order"])


def check_fixes(reg: dict, fixes: Fixes = R5_FIXES) -> list[str]:
    """登記 engine.fixes 列的修正（F1、F2、F6）跟重驗要用的 fixes（R5_FIXES）一致；回傳對不上的地方。"""
    listed = set(reg.get("engine", {}).get("fixes", {}))
    problems = []
    unmapped = set(dataclasses.asdict(fixes)) - set(REG_FIX_FLAGS.values())
    if unmapped:
        problems.append(f"引擎開關 {sorted(unmapped)} 沒有對到登記的修正代號")
    for code, flag in REG_FIX_FLAGS.items():
        if (code in listed) != getattr(fixes, flag):
            problems.append(f"登記{'有' if code in listed else '沒有'} {code}，重驗用的 {flag}={getattr(fixes, flag)}")
    return problems


def check_registration(reg: dict, cfg: StrategyConfig, fixes: Fixes = R5_FIXES) -> PatternParams:
    """登記和程式、設定檔對不上就拒絕執行（不准默默用別的參數、門檻或引擎修正）。回傳要重驗的參數。"""
    t = reg["target"]
    key = t["pattern"]
    p = PatternParams.from_dict(t["params"])
    problems = []
    if key not in cfg.patterns or cfg.patterns[key].to_dict() != p.to_dict():
        problems.append(f"設定檔的 {key} 參數 {cfg.patterns.get(key) and cfg.patterns[key].to_dict()} 跟登記 {p.to_dict()} 不同")
    for k, v in t["fixed_by_config"].items():
        if getattr(cfg, k) != v:
            problems.append(f"設定檔 {k}={getattr(cfg, k)}，登記是 {v}")
    th = reg["thresholds"]
    want = [
        (th["in_sample"]["start"], bt.IS_START), (th["in_sample"]["end"], bt.IS_END),
        (th["in_sample"]["min_trades"], bt.MIN_TRADES), (th["in_sample"]["profit_factor_gt"], 1.05),
        (th["in_sample_halves"]["first"], list(bt.IS_HALVES["first"])),
        (th["in_sample_halves"]["second"], list(bt.IS_HALVES["second"])),
        (th["out_of_sample"]["start"], bt.OOS_START), (th["out_of_sample"]["profit_factor_ge"], bt.OOS_MIN_PF),
        (th["out_of_sample"]["cagr_ge_ratio_of_0050"], bt.OOS_MIN_BENCH_RATIO),
        (th["cost_stress"]["slippage"], bt.STRESS_SLIPPAGE),
        (th["cost_stress"]["in_sample_profit_factor_ge"], bt.STRESS_MIN_PF),
        (reg["fills"]["B_cutoff"], INTRADAY_ODD_LOT_FROM),
    ]
    problems += [f"登記的門檻 {a} 跟程式的 {b} 不同" for a, b in want if a != b]
    problems += check_fixes(reg, fixes)
    if problems:
        raise ValueError("登記和程式／設定檔對不上，拒絕執行：" + "；".join(problems))
    return p


class Runs:
    """同一份資料、同一組參數的 Context（照修正開關）和 0050 基準（照成本、成交選項）只算一次。"""

    def __init__(self, panel: Panel, cfg: StrategyConfig, p: PatternParams):
        self.panel, self.p = panel, p
        self.cfg = dataclasses.replace(cfg, patterns={**cfg.patterns, p.pattern: p}, kept=[p.pattern])
        self._ctx: dict = {}
        self._bench: dict = {}

    def ctx(self, fixes: Fixes) -> Context:
        if fixes not in self._ctx:
            self._ctx[fixes] = Context(self.panel, self.cfg, fixes)
        return self._ctx[fixes]

    def bench(self, costs: Costs, fill: str) -> dict:
        if (costs, fill) not in self._bench:
            self._bench[(costs, fill)] = bt.bench_0050(self.panel, costs=costs, raw=True, odd_fill=fill,
                                                       fixes=R5_FIXES)
        return self._bench[(costs, fill)]

    def fill(self, costs: Costs, fill: str, fixes: Fixes = R5_FIXES, delist_value: str = "last_close") -> dict:
        """fixes 沒給就是登記的 R5_FIXES（明確，不靠 Fixes() 的預設值）。"""
        return run_fill(self.ctx(fixes), self.p, costs, fill, delist_value, self.bench(costs, fill))


def run_fill(ctx: Context, p: PatternParams, costs: Costs, fill: str, delist_value: str = "last_close",
             bench: dict | None = None) -> dict:
    """一種成交選項：跟一般回測同樣的幾段（樣本內和兩半、兩種樣本外、成本壓力、0050 基準），照 pattern_status 判定。"""

    def go(c: Costs, start, end, counts: dict | None = None):
        eng = engine_for(ctx, ctx.stock_strategy([p]), costs=c, odd_fill=fill, delist_value=delist_value)
        out = eng.run(State(cash=INITIAL_CAPITAL), start, end)
        if counts is not None:
            counts.update({"skipped": dict(eng.skipped), "report_counts": dict(eng.report_counts)})
        return out

    is_counts: dict = {}
    curve, trades = go(costs, bt.IS_START, bt.IS_END, is_counts)
    row = {"params": p.to_dict(), "in_sample": bt.stats_of(curve, trades, raw=True),
           "in_sample_halves": bt.halves(curve, trades, raw=True)}
    row["out_of_sample"] = bt.stats_of(*go(costs, bt.OOS_START, None), raw=True)
    skipped: dict = {}
    engines: list = []
    curve, trades = run_portfolio(p.pattern, ctx, new_state(p.pattern, ctx), bt.IS_START, None, costs=costs,
                                  odd_fill=fill, delist_value=delist_value, stats=skipped, engines_out=engines)
    continuous = bt.cut_stats(curve, trades, bt.OOS_START, None, raw=True)
    stress = bt.stats_of(*go(dataclasses.replace(costs, slippage=bt.STRESS_SLIPPAGE), bt.IS_START, bt.IS_END), raw=True)
    bench = bench if bench is not None else bt.bench_0050(ctx.panel, costs=costs, raw=True, odd_fill=fill,
                                                          fixes=ctx.fixes)
    status, reasons = bt.pattern_status(p.pattern, row, continuous, stress, bench)
    report_counts: dict = {}
    for e in engines:
        for k, v in e.report_counts.items():
            report_counts[k] = report_counts.get(k, 0) + v
    # 沒成交和只報告的次數（建議 6）：例如 (B) 有幾次零股沒買（buy_odd_after_hours_skip）
    fills_skipped = {"in_sample": is_counts, "from_2015": {"skipped": skipped, "report_counts": report_counts}}
    return {"status": status, "reasons": reasons, "best": row, "out_of_sample_continuous": continuous,
            "cost_stress": {"slippage": bt.STRESS_SLIPPAGE, "in_sample": stress}, "bench_0050": bench,
            "fills_skipped": fills_skipped}


def decide(fills: dict[str, dict]) -> tuple[str, list[str]]:
    """(A)、(B) 兩種都過才留（paper）；任何一種沒過就移除（removed）。"""
    failed = [k for k, r in fills.items() if r["status"] != "paper"]
    if not failed:
        return "paper", ["成交 (A)、(B) 兩種都過原門檻（raw 數字、共識成本）：留在模擬實驗"]
    return "removed", [f"成交 ({k}) 沒過：{'；'.join(fills[k]['reasons'])}" for k in failed] + ["照登記移除，不延期、不調參數"]


def _brief(r: dict) -> dict:
    """只報告用的精簡數字。"""
    b = r["best"]
    return {"status": r["status"], "in_sample": b["in_sample"], "in_sample_halves": b["in_sample_halves"],
            "out_of_sample": b["out_of_sample"], "out_of_sample_continuous": r["out_of_sample_continuous"],
            "cost_stress": r["cost_stress"]["in_sample"],
            "fills_skipped": r["fills_skipped"]}


def attribution(runs: Runs, costs: Costs, log=print) -> list[dict]:
    """變動歸因表：修正前（LEGACY_FIXES、引擎預設成本 6 折不加零股、開盤成交）→ 每個修正單獨打開 → 全部打開。"""
    legacy = Costs()
    rows = [("修正前", LEGACY_FIXES, legacy, "open"),
            ("F1 下市出場", dataclasses.replace(LEGACY_FIXES, delist_exit=True), legacy, "open"),
            ("F2 均線只算有成交的日子", dataclasses.replace(LEGACY_FIXES, ma_traded_days=True), legacy, "open"),
            ("F6 現金不變負", dataclasses.replace(LEGACY_FIXES, cash_floor=True), legacy, "open"),
            ("F3a／零股成本（判定成本）", LEGACY_FIXES, costs, "open"),
            ("F3b 2020-10-26 以前零股盤後成交", LEGACY_FIXES, legacy, FILLS["B"]),
            ("全部打開 (A)", R5_FIXES, costs, FILLS["A"]),
            ("全部打開 (B)", R5_FIXES, costs, FILLS["B"])]
    out = []
    for name, fixes, c, fill in rows:
        r = runs.fill(c, fill, fixes)
        out.append({"name": name, "fixes": fixes.to_dict(), "costs": dataclasses.asdict(c), "odd_fill": fill,
                    **_brief(r)})
        log(f"歸因 {name}：→ {r['status']}")
    return out


def r5_recheck(panel: Panel, cfg: StrategyConfig, reg: dict, sha: str, with_attribution: bool = True,
               log=print) -> dict:
    p = check_registration(reg, cfg)
    costs = judge_costs(reg)
    runs = Runs(panel, cfg, p)
    fills = {}
    for k, fill in FILLS.items():
        fills[k] = runs.fill(costs, fill, R5_FIXES)
        log(f"成交 ({k})：{fills[k]['status']}（{'；'.join(fills[k]['reasons'])}）")
    status, reasons = decide(fills)
    report: dict = {}
    for k, fill in FILLS.items():
        report[f"delist_zero_{k}"] = _brief(runs.fill(costs, fill, R5_FIXES, delist_value="zero"))
        report[f"odd_lot_0.5%_{k}"] = _brief(runs.fill(dataclasses.replace(costs, odd_lot_extra=0.005), fill, R5_FIXES))
        report[f"discount_0.6_{k}"] = _brief(runs.fill(dataclasses.replace(costs, commission_discount=0.6), fill,
                                                         R5_FIXES))
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "data_through": str(panel.dates[-1]),
           "registration": {"file": "config/r5_recheck_registration.json", "sha256": sha,
                            "doc": "docs/r5_recheck_registration.md", "registered_on": reg["registered_on"]},
           "pattern": p.pattern, "params": p.to_dict(), "costs": dataclasses.asdict(costs),
           "engine_fixes": R5_FIXES.to_dict(),
           "status": status, "status_reasons": reasons,
           "core_satellite": status, "core_satellite_reason": "跟著衛星型態（新高突破）走",
           "fills": fills, "report_only": report,
           "known_biases": KNOWN_BIASES}
    if with_attribution:
        out["attribution"] = attribution(runs, costs, log)
    return out


def apply_decision(result: dict, config_path: str | Path) -> StrategyConfig:
    """移除時改設定檔：型態從 kept／patterns 拿掉、寫進 removed_by_recheck。留下時設定檔不動。"""
    cfg = StrategyConfig.load(config_path)
    if result["status"] != "removed":
        return cfg
    key = result["pattern"]
    cfg.kept = [k for k in cfg.kept if k != key]
    cfg.patterns.pop(key, None)
    cfg.removed_by_recheck = {**cfg.removed_by_recheck,
                              key: {"reason": "第五輪引擎修正後重驗沒過（results/r5_recheck.json）",
                                    "date": result["generated_at"][:10],
                                    "registration_sha256": result["registration"]["sha256"]}}
    cfg.save(config_path)
    return cfg


def status_conflicts(removed: dict, experiments: dict, portfolio_status: dict) -> list[str]:
    """設定檔 removed_by_recheck 有的型態，status.py 不能還登記成模擬實驗；新高突破（核心加衛星的衛星）移除時，
    核心加衛星也不能還是模擬實驗（分析師程式審查建議 2；測試擋住，人沒照結果改 status.py 就過不了 CI）。"""
    out = [f"status.py EXPERIMENTS 還有 {k}（設定檔已 removed_by_recheck）" for k in removed if k in experiments]
    if "breakout" in removed:
        if "core_satellite" in experiments:
            out.append("status.py EXPERIMENTS 還有 core_satellite（衛星新高突破已移除，核心加衛星跟著走）")
        if portfolio_status.get("core_satellite") not in (None, "removed"):
            out.append(f"status.py PORTFOLIO_STATUS 的 core_satellite 是 {portfolio_status['core_satellite']}，要改 removed")
    return out


def freeze_check(out: Path, sha: str, force: bool) -> str | None:
    """None = 可以跑；否則回傳不跑的原因。sha256 不同一律拒絕（--force 也不行）。"""
    if not out.exists():
        return None
    try:
        old = json.loads(out.read_text(encoding="utf-8"))["registration"]["sha256"]
    except Exception:  # noqa: BLE001
        old = None
    if old != sha:
        return f"{out} 已經有結果，記的登記 sha256 {str(old)[:12]}… 跟現在 {sha[:12]}… 不同：登記結果出來後不能改，拒絕執行"
    if not force:
        return f"{out} 已經有同一份登記的結果；要重跑加 --force"
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="第五輪：引擎修正後照登記重驗新高突破")
    ap.add_argument("--db", required=True, help="完整資料庫 data/twswing.sqlite")
    ap.add_argument("--out", default=str(RESULTS_PATH))
    ap.add_argument("--config", default=str(bt.CONFIG_PATH))
    ap.add_argument("--registration", default=str(REG_PATH))
    ap.add_argument("--no-attribution", action="store_true", help="不跑變動歸因表")
    ap.add_argument("--force", action="store_true", help="同一份登記已經有結果也重跑（登記不同時無效）")
    args = ap.parse_args(argv)
    reg, sha = load_registration(args.registration)
    why = freeze_check(Path(args.out), sha, args.force)
    if why:
        print(why)
        return 1 if "拒絕" in why else 0
    t0 = time.monotonic()
    panel = bt.load_sqlite(args.db)
    cfg = StrategyConfig.load(args.config)
    result = r5_recheck(panel, cfg, reg, sha, with_attribution=not args.no_attribution,
                        log=lambda m: print(m, flush=True))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    apply_decision(result, args.config)
    print(f"新高突破：{result['status']}（{'；'.join(result['status_reasons'])}）；寫入 {args.out}"
          f"（{time.monotonic() - t0:.0f} 秒）")
    if result["status"] == "removed":
        print("設定檔已拿掉新高突破（removed_by_recheck）。請照結果改 twswing/status.py："
              "EXPERIMENTS 拿掉 breakout、core_satellite，PORTFOLIO_STATUS 的 core_satellite 改 removed"
              "（tests/test_r5_recheck.py 的一致性測試沒改就過不了）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
