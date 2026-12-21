"""第六輪前瞻監控：登記檔草稿、基底檢查、登記 sha（spec-v3 4.1～4.4、增補、A-review3 6.2 B、第 19、21 項）。

    PYTHONPATH=src python scripts/r6_registration.py draft          # 寫 config/r6_registration.draft.json（草稿，不 commit）
    PYTHONPATH=src python scripts/r6_registration.py check-base --commit <r_lock commit> --qld-commit <QLD 重放器 commit>
    PYTHONPATH=src python scripts/r6_registration.py seal --qld-commit <QLD 重放器 commit>
        # 正式登記（兩位簽完才做）：讀 config/r6_forward_registration.json，基底檢查過了才寫 config/r6_reg.sha256

基底檢查（A-review3 B）：r_lock.commit 一定要同時含 57f7308、aa001b9（漏除權息修正）和 QLD 重放器那個 commit
（`git merge-base --is-ancestor`），而且登記在 r6-forward 分支；不符 → 拒絕產生 sha 檔。
這支程式只讀 repo 和本機資料，不連網、不讀資料庫、不 commit、不 push。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import runpy
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from twswing import forward as fw  # noqa: E402
from twswing import forward_replay as fr  # noqa: E402
from twswing.sim.portfolios import StrategyConfig  # noqa: E402
from twswing.status import REMOVED_PATTERNS  # noqa: E402

PROBE_PATH = ROOT / "scripts" / "r6_closure_probe.py"
PROBE = runpy.run_path(str(PROBE_PATH))

REG_BRANCH = "r6-forward"  # 登記 commit 在這個分支（A-review3 B）
REQUIRED_BASE = ("57f7308", "aa001b9")  # 漏除權息修正：r_lock.commit 一定要含
DRAFT_PATH = ROOT / "config" / "r6_registration.draft.json"
REG_PATH = ROOT / "config" / "r6_forward_registration.json"
SHA_PATH = ROOT / "config" / "r6_reg.sha256"
POLICY_PATH = ROOT / "config" / "account_policy.json"
SPEC_FILES = ("docs/r6/spec-v3.md", "docs/r6/spec-v3-addendum.md")
CLOSURE_ENTRY = "scripts/r6_closure_probe.py:probe"
WEB_LOCK_FILES = ("src/twswing/web/paper.py", "src/twswing/web/daily.py")
JUDGE_LOCK_FILES = ("src/twswing/forward.py",)
T0 = "2026-12-18"
LOCAL_THROUGH = PROBE["LOCAL_THROUGH"]
KNOWN_STATE_MONTH = "2026-11-30"  # 第 21 項：只算到 11/30；不得算 T0 之後任何月份（L5）


class RefuseError(RuntimeError):
    """基底、分支、登記內容不合：拒絕產生登記 sha。"""


# ================================================================ git


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RefuseError(f"git {' '.join(args)} 失敗：{p.stderr.strip()}")
    return p


def is_ancestor(repo: Path, ancestor: str, commit: str) -> bool:
    """git merge-base --is-ancestor：0＝是、1＝不是、其他（認不得 commit）→ 拒絕。"""
    p = git(repo, "merge-base", "--is-ancestor", ancestor, commit, check=False)
    if p.returncode not in (0, 1):
        raise RefuseError(f"認不得 commit：{ancestor} 或 {commit}（{p.stderr.strip()}）")
    return p.returncode == 0


def check_base(repo: Path, commit: str | None, qld_commit: str | None, branch: str = REG_BRANCH,
               required: tuple[str, ...] = REQUIRED_BASE) -> list[str]:
    """A-review3 B：r_lock.commit 要含漏除權息修正和 QLD 重放器，而且在登記分支上。回傳不合的原因（空＝過）。"""
    errs: list[str] = []
    cur = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if cur != branch:
        errs.append(f"目前在 {cur} 分支，登記要在 {branch}")
    if not commit:
        return errs + ["r_lock.commit 沒填"]
    if not qld_commit:
        errs.append("QLD 重放器的 commit 沒給")
    for c in required + ((qld_commit,) if qld_commit else ()):
        try:
            if not is_ancestor(repo, c, commit):
                errs.append(f"r_lock.commit {commit[:12]} 不含 {c}")
        except RefuseError as exc:
            errs.append(str(exc))
    if qld_commit:
        show = git(repo, "show", f"{qld_commit}:src/twswing/forward_replay.py", check=False)
        if show.returncode != 0 or "def exposure_replay(" not in show.stdout:
            errs.append(f"{qld_commit} 裡沒有 QLD 重放器（forward_replay.exposure_replay）")
    try:
        if not is_ancestor(repo, commit, f"refs/heads/{branch}"):
            errs.append(f"r_lock.commit {commit[:12]} 不在 {branch} 分支上")
    except RefuseError as exc:
        errs.append(str(exc))
    return errs


# ================================================================ 小工具


def sha_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump_json(obj) -> bytes:
    """登記檔的 bytes：UTF-8、LF、縮排 2、結尾換行（sha 就是這串 bytes 的）。"""
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def rel_shas(repo: Path, files) -> dict[str, str]:
    return {f: sha_file(repo / f) for f in files}


def load_policy(path: Path = POLICY_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def e9_type_check(reg: dict, policy: dict) -> list[str]:
    """第 20 項／D8：登記檔每個實驗的 etf_type、e9_type 要和 account_policy 一樣（forward.py 執行時只讀登記檔）。"""
    errs = []
    strategies = policy.get("strategies", {})
    for k, exp in reg["experiments"].items():
        s = strategies.get(k)
        if s is None:
            errs.append(f"account_policy 沒有 {k}")
            continue
        for f in ("etf_type", "e9_type"):
            if s.get(f) != exp.get(f):
                errs.append(f"{k}.{f}：登記 {exp.get(f)!r}、account_policy {s.get(f)!r}")
    return errs


# ================================================================ 第 21 項：known_state（粗估）


def known_state_etf(m: str = KNOWN_STATE_MONTH, through: str = LOCAL_THROUGH, start: str = "2016-01-04") -> dict:
    """ETF 換檔規則（「全部跟規則」帳戶）和一直拿 0050 用 R 同一支重放器（快照直建、PAPER_COSTS、R5 修正、逐日、含息）
    從 start 收盤現金跑到 through（本機資料最後一天，T0 之前），算 m 的 excess_roll6、從高點跌幅。
    本機資料只到 12-16：cutoff 月（12 月）算不到，不得為此下載、不得算 T0 之後。"""
    if m > through or through >= T0:
        raise RefuseError("known_state 只能用 T0 以前的本機資料")
    px = pd.read_csv(ROOT / "data" / "market" / "prices.csv", dtype={"stock_id": str})
    acts = pd.read_csv(ROOT / "data" / "market" / "corporate_actions.csv", dtype={"stock_id": str})
    if str(px["date"].max()) > through:
        raise RefuseError(f"本機 prices.csv 超過 {through}")
    px, acts = px[px["date"] <= through], acts[acts["date"] <= through]
    cfg = StrategyConfig.load(ROOT / "config" / "strategy.json")
    values = fr.snapshot_from_config(cfg, REMOVED_PATTERNS)
    days = sorted(d for d in px.loc[px["stock_id"] == "TAIEX", "date"].unique() if start <= d <= through)
    reg = PROBE["replay_parts"](values, days[0], days[0])

    def mk(c, f):
        return fr.tw_ctx_for(px, acts, c, f, 600, through)
    led = fr.run_tw_replay(reg, mk, days, fr.actions_upto(acts, days[0], days[-1]), exp_ids=("etf",))
    nav_s, nav_b = led["etf"].equity(), led["bench:0050"].equity()
    mes = fw.month_ends(days)
    if m not in mes:
        raise RefuseError(f"{m} 不是本機資料裡的月底")
    roll = fw.excess_roll6(nav_s, nav_b, m, mes, 6, None)
    y, mo = int(m[:4]), int(m[5:7]) - 6
    ym6 = f"{y + (mo - 1) // 12:04d}-{(mo - 1) % 12 + 1:02d}"
    m6 = [x for x in mes if x[:7] == ym6][-1]

    def dd(nav: pd.Series, asof: str) -> float:
        x = nav[nav.index <= asof]
        return float(x.iloc[-1] / x.max() - 1)
    r6 = lambda s: float(s[m] / s[m6] - 1)  # noqa: E731
    return {
        "label": "粗估；資料只到 12-16、不得算 T0 之後",
        "source": "本機 data/market/prices.csv、corporate_actions.csv（到 2026-12-16）",
        "method": (f"R 同一支重放器（forward_replay.run_tw_replay：設定快照直建、PAPER_COSTS、R5 修正全開、逐日 ctx_for、"
                   f"除權息入帳）從 {days[0]} 收盤現金跑「全部跟規則」帳戶和一直拿 0050；excess_roll6＝"
                   "(規則淨值(m)/規則淨值(m₆)−1)−(0050 淨值(m)/0050 淨值(m₆)−1)；從高點跌幅＝收盤淨值÷起跑以來最高−1"),
        "etf_rule_excess_roll6": {m: roll, "m6": m6, "rule_ret_6m": r6(nav_s), "hold0050_ret_6m": r6(nav_b),
                                  "cutoff_month": "無法算（本機資料到 2026-12-16；不得為此下載 12 月資料，L5）"},
        "drawdown_from_peak": {"rule": {m: dd(nav_s, m), through: dd(nav_s, through)},
                               "hold0050": {m: dd(nav_b, m), through: dd(nav_b, through)},
                               "peak_since": days[0]},
    }


# ================================================================ 草稿


THRESHOLDS = {
    "c3_min_trades": 30, "c5_min_pf": 1.1, "c6_mult": 0.5, "c6_rule": "u1_ratio",
    "c4_tol": 0.001, "c4_rule": "d12", "c4_ci_level": 0.90,
    "dd_mult": 1.5, "pf_min": 1.0, "min_trades": 5, "pf_window_months": 12,
    "lag_pp": 0.15, "lag_months": 6, "roll_months": 6,
    "live_ratio": 0.95, "live_streak": 60, "undetermined_grace_days": 20,
}

DECISIONS = {
    "D1": {"q": "6 個月到不了 30 筆", "adopted": "照共識 6 個月（T_end 2027-06-18）",
           "if_user_yes": "breakout、core_satellite 固定 12 個月到 2027-12-17、不提早結束；分布用 12 個月窗",
           "status": "兩位同意做法；要使用者在登記前答（登記時沒答 → 6 個月，之後不得延長）"},
    "D2": {"q": "E10-PF 最少幾筆才判", "adopted": "min_trades＝5（{1,5,10,15} 只在 3.2 揭露）",
           "status": "兩位同意；A-review3 簽", "unsigned": 1},
    "D3": {"q": "回測分布做法", "adopted": "方法 A（從現金起跑、全期、21 日步長）", "status": "兩位同意",
           "unsigned": "A、B 取較嚴"},
    "D4": {"q": "美股基準", "adopted": "QQQ；0050 台幣只報告", "status": "兩位同意"},
    "D5": {"q": "實際下單落後定義", "adopted": "(a)(b) 任一觸發", "status": "兩位同意"},
    "D6": {"q": "基準負時「一半」", "adopted": "U1 ratio_rule", "status": "兩位同意", "unsigned": "照字面"},
    "D7": {"q": "ETF 型全窗 0 曝險", "adopted": "不過；E11 後重測", "status": "兩位同意"},
    "D8": {"q": "QLD 分類", "adopted": "account_policy 加 e9_type；qld_vol、qqq_200ma＝etf；etf_type 不動",
           "status": "兩位同意；A-review3 簽；account_policy 改動單獨 commit", "unsigned": "非 ETF 型、C3 適用"},
    "D9": {"q": "breakout 跌幅線形同虛設", "adopted": "MDD_bt 用 3.1 方法 A 同長度窗最深一窗", "status": "兩位同意",
           "unsigned": "原文＋「不可能觸發」"},
    "D10": {"q": "網站帳戶在 E9 的角色", "adopted": "績效只用 R；即時運行改列晉升前置條件（95%、連續 60 日）；"
            "etf 退回後半額恢復前同樣適用（不適用熔斷恢復）", "status": "兩位同意；A-review3 簽（含交易員那句）",
            "unsigned": "C0 是 E9 必要"},
    "D11": {"q": "core_satellite 基準", "adopted": "C6～C8 對 0050 和 comp 都要過；E10 落後任一觸發",
            "status": "兩位同意；A-review3 簽", "unsigned": "只比 0050"},
    "D12": {"q": "C4 定義", "adopted": "等價檢定版＋N2 三段", "status": "兩位同意；A-review3 N2 段核對無誤",
            "unsigned": "U1 原文＋N2 三段"},
    "D13": {"q": "QLD 成本", "adopted": "U1 base 判定，E4／site 只報告", "status": "兩位同意", "unsigned": "E4 每邊 0.2%"},
}
for _d in DECISIONS.values():
    _d.setdefault("signed_by", [])
    _d.setdefault("date", None)

KNOWN_BIASES = [
    "登記時前瞻已過 N 個交易日（forward_days_elapsed），行情已公開。",
    "T0 台股：status.py 登記 12-19 00:44（台北）晚於 12/18 收盤；收盤訊號登記時已知（不影響報酬）。",
    "breakout、core_satellite 共用交易；QLD 和實際下單的 qqq_200ma 共用訊號；同期 3 個實驗。",
    "breakout E10 跌幅線可能不會觸發（D9 未簽時）；6 個月版落後條件只有 5/31 一次機會。",
    "E10-PF 在 min_trades＝5 時對 etf 實質不判（D2）。",
    "QLD e9_type＝etf：免 30 筆，對 QLD 有利（D8）；美股第二來源找不到 → 最多 undetermined。",
    "3.2 H0 帳戶層級是近似（不重算複利、不改持倉）。",
    "網站帳戶 1 月才開；12/18～L0 全為補跑、不算即時；修正前網站紀錄漏除權息。",
    "QLD 分布含 2008（P10 較鬆，分年段已揭露）。",
    "status.py 在 R 的 import 閉包內，但 R 不讀它的移除清單（快照直建）；改狀態不影響 R 由 ledger_sha 重跑驗證。",
    "本規格依賴的 r5-engine 修正（57f7308、aa001b9）：r_lock.commit 必須含它們（基底檢查）。",
    "R 的美股訊號函式是 web/us_daily.py 的逐字複製（us_daily 在模組層 import sqlalchemy，R 不能 import）；"
    "測試核對 AST 一字不差，us_daily 之後改了不影響 R，只讓那個測試失敗。",
]

DEVIATIONS = [
    {"what": "D10 加一句：etf 退回後半額恢復前同樣要滿足 2.2 即時運行", "direction": "較嚴",
     "vs": "adv3 2.3（已簽）", "note": "只管 E10 降級後的恢復；不適用熔斷恢復（留給 account_policy 1 月檢討）",
     "signed_by": [], "date": None},
]


def draft_experiments(values: dict) -> dict:
    rp = PROBE["replay_parts"](values, T0, T0)
    e = rp["experiments"]
    tw_common = {"market": "tw", "currency": "TWD", "trade_def": "U1 metrics.trade：買進成交到全部賣出成交"}
    us_common = {"market": "us", "currency": "USD", "trade_def": "部位 0→>0→0 為一筆"}
    return {
        "breakout": {**tw_common, **e["breakout"], "etf_type": False, "e9_type": "non_etf", "kind": "paper",
                     "t_end": "2027-06-18", "t_end_if_d1": "2027-12-17", "benchmarks": ["0050"],
                     "ledger": "核心加衛星「個股」那份（30%、最多 5 檔）"},
        "core_satellite": {**tw_common, **e["core_satellite"], "etf_type": False, "e9_type": "non_etf",
                           "kind": "paper", "t_end": "2027-06-18", "t_end_if_d1": "2027-12-17",
                           "benchmarks": ["0050", "comp"], "linked_to": "breakout",
                           "core_weight": values["core_weight"], "ledger": "整個帳戶；交易只算個股那份",
                           "comp": "nav_comp＝0.7·nav_all/nav_all(T0)＋0.3·nav_0050/nav_0050(T0)（rebalance＝none，不再平衡）"},
        "qld_vol": {**us_common, **e["qld_vol"], "etf_type": False, "e9_type": "etf", "kind": "paper",
                    "t_end": "2027-06-17", "benchmarks": ["QQQ"], "report_only": ["0050（台幣）", "vs qqq_200ma"]},
        "etf": {**tw_common, **e["etf"], "etf_type": True, "e9_type": "etf", "kind": "live", "single_live": True,
                "t_end": "2027-06-18", "benchmarks": ["0050"], "ledger": "「全部跟規則」帳戶重放"},
        "qqq_200ma": {**us_common, **e["qqq_200ma"], "etf_type": False, "e9_type": "etf", "kind": "live",
                      "single_live": True, "t_end": "2027-06-17", "benchmarks": ["QQQ"],
                      "note": "待使用者確認有照做（8.2 第 6 題）"},
    }


def build_draft(repo: Path = ROOT, known_state: dict | None = None, closure: list[str] | None = None) -> dict:
    cfg = StrategyConfig.load(repo / "config" / "strategy.json")
    values = fr.snapshot_from_config(cfg, REMOVED_PATTERNS)
    if values["rebalance"] != "none":
        raise RefuseError("core_satellite rebalance 不是 none：comp 要改用同一再平衡規則重放（1 節）")
    rp = PROBE["replay_parts"](values, T0, T0)
    closure = closure if closure is not None else fr.import_closure(CLOSURE_ENTRY, repo)
    us = pd.read_csv(repo / "data" / "market" / "us_prices.csv", usecols=["stock_id", "date"])
    tw = pd.read_csv(repo / "data" / "market" / "prices.csv", usecols=["stock_id", "date"], dtype={"stock_id": str})
    reg = {
        "draft": True,
        "draft_note": "草稿：兩位簽完才改名成 config/r6_forward_registration.json、填 registered_at／known_market_cutoff／"
                      "三份鎖的 commit，再用 scripts/r6_registration.py seal 產生 config/r6_reg.sha256（同一單獨 commit）",
        "registration_branch": REG_BRANCH,
        "registered_at": None,
        "spec_sha256": rel_shas(repo, SPEC_FILES),
        "known_market_cutoff": {"tw": None, "us": None, "forward_days_elapsed": {"tw": None, "us": None},
                                "note": "登記 commit 當下最後已收盤交易日；這段行情登記時已公開"},
        "local_data_through": {"tw": str(tw["date"].max()), "us": str(us["date"].max()),
                               "us_note": "us_prices.csv 沒有 QQQ、QLD（只有 TSM、指數）；價格檔 sha 1 月下載時記"},
        "known_state": known_state,
        "experiments": draft_experiments(values),
        "config_snapshot": rp["config_snapshot"],
        "replay": {"tw_window_days": 600, "tw_window_note": "和網站 web/daily.py WINDOW_DAYS 一樣（每天讀 600 日曆天日K）",
                   "us_signal_window_days": 760, "us_note": "和網站美股資料庫留的天數 KEEP_DAYS 一樣"},
        "base_check": {"must_contain": list(REQUIRED_BASE), "qld_replayer_commit": None,
                       "how": "git merge-base --is-ancestor <每個> <r_lock.commit>；r_lock.commit 在 r6-forward 分支上"},
        "r_lock": {"commit": None, "closure_entry": CLOSURE_ENTRY, "files": rel_shas(repo, closure),
                   "ref_ledger_sha": None,
                   "env": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__}},
        "web_lock": {"commit": None, "files": rel_shas(repo, WEB_LOCK_FILES)},
        "judge_lock": {"commit": None, "files": rel_shas(repo, JUDGE_LOCK_FILES)},
        "thresholds": dict(THRESHOLDS),
        "e10": {"dd_rule": "MDD_bt＝3.1 方法 A 同長度窗中最深一窗（D9）",
                "single_live_no_dd_line": "account_policy demotion.single_live_strategy"},
        "distribution": {"method": "A", "step": 21, "q": 10, "percentile_method": "linear",
                         "cutoff": {"tw": T0, "us": T0}, "window_months": 6,
                         "periods": {"tw": ["2015-01-05", T0], "qld_vol": ["2006-07", T0]},
                         "qld_year_segments": [["2006", "2009"], ["2010", "2021"], ["2022", None]],
                         "dist_sha": None},
        "oc": {"seed_trade": 20261218, "seed_boot": 20261219, "n_paths": 20000, "b": 2000,
               "pf_targets": [1.0, 1.1, 1.3, "backtest"], "min_trades_grid": [1, 5, 10, 15],
               "shift_tol": 1e-6, "ci_level": 0.90, "oc_sha": None},
        # C4 第二來源（forward.c4_sources 讀這個格式）：official_open＝來源 id（照備援順序）或 "unverifiable"；
        # same_source＝和模擬價（prices.csv／us_prices.csv）同源的 id：e9_type＝etf 的實驗（C4 要過）不算它（D8）
        "sources": {
            "breakout": {"official_open": ["twse", "tpex", "finmind"], "same_source": ["finmind"],
                         "official_open_note": "上市證交所、上櫃櫃買公開行情 → FinMind（模擬價也來自 FinMind）",
                         "odd_lot": "盤中零股日行情開盤（第一次撮合）"},
            "core_satellite": {"official_open": ["twse", "tpex", "finmind"], "same_source": ["finmind"],
                               "official_open_note": "上市證交所、上櫃櫃買公開行情 → FinMind（模擬價也來自 FinMind）",
                               "odd_lot": "盤中零股日行情開盤（第一次撮合）"},
            "etf": {"official_open": ["twse", "finmind"], "same_source": ["finmind"],
                    "official_open_note": "證交所公開行情 → FinMind；etf 的 e9_type＝etf，FinMind 和模擬價同源不算已驗"},
            "qld_vol": {"official_open": "unverifiable", "same_source": ["yfinance"],
                        "note": "還指不出非 yfinance 同源的美股開盤價來源；登記前指名得出就改成那家，否則 C4 最多 undetermined（D8）"},
            "qqq_200ma": {"official_open": "unverifiable", "same_source": ["yfinance"], "note": "同 qld_vol"},
        },
        # 2.2 對帳（forward.reconcile 讀）：已知原因白名單只准規格列的三種；engine_unfixed 不准列（M2）
        "reconcile": {"tol_daily": 0.0005, "share_tol": {"board": 1000, "odd": 1},
                      "known_causes": ["dividend_late", "data_source", "capital_change"],
                      "note": "除權息資料晚到、資料源差異、改本金；網站跑未修正引擎造成的差異不得排除（M2）"},
        "decisions": DECISIONS,
        "user_answers": {},
        "deviations": DEVIATIONS,
        "known_biases": KNOWN_BIASES,
        "amendments": [],
    }
    errs = e9_type_check(reg, load_policy(repo / "config" / "account_policy.json"))
    if errs:
        raise RefuseError("e9_type 和 account_policy 不一致：" + "；".join(errs))
    return reg


# ================================================================ 正式登記：基底檢查過了才寫 sha


def seal(repo: Path, reg_path: Path, sha_path: Path, qld_commit: str | None, branch: str = REG_BRANCH,
         required: tuple[str, ...] = REQUIRED_BASE) -> str:
    """4.1／4.4：讀正式登記檔，基底檢查、e9_type 一致、不是草稿 → 寫 r6_reg.sha256（一行 64 位 hex）。回傳 sha。"""
    raw = Path(reg_path).read_bytes()
    reg = json.loads(raw.decode("utf-8"))
    errs = []
    if reg.get("draft"):
        errs.append("這是草稿（draft＝true）")
    if reg.get("registration_branch") != branch:
        errs.append(f"registration_branch 不是 {branch}")
    if reg.get("base_check", {}).get("qld_replayer_commit") != qld_commit:
        errs.append("登記檔 base_check.qld_replayer_commit 和給的不同")
    errs += check_base(repo, (reg.get("r_lock") or {}).get("commit"), qld_commit, branch, required)
    errs += e9_type_check(reg, load_policy(repo / "config" / "account_policy.json"))
    if errs:
        raise RefuseError("拒絕產生登記 sha：" + "；".join(errs))
    sha = hashlib.sha256(raw).hexdigest()
    Path(sha_path).write_text(sha + "\n", encoding="utf-8")
    if not fw.reg_sha_ok(raw, Path(sha_path).read_text(encoding="utf-8")):
        raise RefuseError("寫出的 sha 檔驗不過")
    return sha


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="第六輪登記檔草稿／基底檢查／登記 sha")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft")
    d.add_argument("--out", default=str(DRAFT_PATH))
    d.add_argument("--skip-known-state", action="store_true")
    c = sub.add_parser("check-base")
    c.add_argument("--commit", required=True)
    c.add_argument("--qld-commit", required=True)
    s = sub.add_parser("seal")
    s.add_argument("--qld-commit", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "draft":
        ks = None if a.skip_known_state else known_state_etf()
        Path(a.out).write_bytes(dump_json(build_draft(ROOT, ks)))
        print(f"寫好 {a.out}（草稿）")
        return 0
    if a.cmd == "check-base":
        errs = check_base(ROOT, a.commit, a.qld_commit)
        print("過" if not errs else "\n".join(errs))
        return 0 if not errs else 1
    sha = seal(ROOT, REG_PATH, SHA_PATH, a.qld_commit)
    print(f"{SHA_PATH.name}：{sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
