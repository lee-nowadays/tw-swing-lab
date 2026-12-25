"""第六輪前瞻監控：登記檔草稿、正式登記、基底檢查、登記 sha（spec-v3 4.1～4.4、增補、A-review3 6.2 B、第 19、21 項）。

    PYTHONPATH=src python scripts/r6_registration.py draft          # 寫 config/r6_registration.draft.json（草稿）
    PYTHONPATH=src python scripts/r6_registration.py check-base --commit <r_lock commit> [--reg <登記檔或草稿>]
    PYTHONPATH=src python scripts/r6_registration.py finalize --draft-sha <給使用者看那版草稿的 sha256> --answers <使用者答覆.json>
        # 使用者看過規則、說可以之後才做：草稿 → config/r6_forward_registration.json（填登記時間、已過幾個交易日、三份鎖的
        # commit），接著 seal，草稿刪掉。兩個檔要在同一個單獨 commit

12/23 的清理把這支程式拿掉，12/25 從 git 歷史還原，改了四件事（docs/r6/spec-v3-addendum.md「登記前更新」）：
commit 編號換成改寫歷史之後的、登記分支換成 forward-registration、修正「內容還在」改成逐行核、期限照 B1 是 12 個月。

基底檢查（A-review3 B；A-codereview2 M-i）：
- r_lock.commit 是 b0df7bde、467d63fb（漏除權息修正；改寫歷史前是 57f7308、aa001b9）的後代，**而且修正內容還在**：
  兩個 commit 對它們改過的檔（src、tests 底下）加的每一行程式都還在、拿掉的那幾行沒有回來；之後被 revert 或手動改回 → 拒絕。
- 三份鎖（r_lock、web_lock、judge_lock）登記的每個檔 sha256＝各自 commit 裡那個檔（`git show <commit>:<path>`）；
  QLD 重放器＝r_lock.files 裡的 src/twswing/forward_replay.py（不再另傳 QLD commit）。
- 三份鎖的 commit 都在登記分支上；目前也在登記分支。
finalize 另擋：草稿不是使用者看過的那版、草稿和程式重出的不同（有人手改門檻）、使用者有任何一題不是「同意」。
seal 另擋：已經登記過、草稿、registered_at／known_market_cutoff（tw、us、forward_days_elapsed）／三份鎖的 commit 任一為 null；
使用者還沒全部同意（registration、D1、sources_us）；known_state 沒填；dist_sha、oc_sha、ref_ledger_sha 這時不是 null（4.3 第 1 步）。
不符 → 拒絕產生 sha 檔。
設定快照（M-j）從 T0 那個 commit（T0_COMMIT：status.py 登記 T0 的 commit）的 config/strategy.json、status.py 取，不是現在的檔。
這支程式只讀 repo 和本機資料，不連網、不讀資料庫、不 commit、不 push。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import platform
import runpy
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from twswing import forward as fw  # noqa: E402
from twswing import forward_replay as fr  # noqa: E402
from twswing.analysis.etf import EtfRule  # noqa: E402
from twswing.analysis.patterns import PatternParams  # noqa: E402
from twswing.analysis.regime import RegimeParams  # noqa: E402
from twswing.data.us import nyse_open  # noqa: E402
from twswing.sim.portfolios import UNIVERSE_TOP_N, StrategyConfig  # noqa: E402

PROBE_PATH = ROOT / "scripts" / "r6_closure_probe.py"
PROBE = runpy.run_path(str(PROBE_PATH))

REG_BRANCH = "forward-registration"  # 登記 commit 在這個分支，再合回 main（原訂的 r6-forward 已經併進 main、分支刪了）
REQUIRED_BASE = ("b0df7bde", "467d63fb")  # 漏除權息修正（改寫歷史前 57f7308、aa001b9）：r_lock.commit 一定要含、內容也要還在（M-i）
# status.py 登記 T0（12-19 00:44 台北）的 commit；快照從這裡取（M-j）。改寫歷史前是 1ae71d379ae26abe4853f3ab8ef80642163b8fa5
T0_COMMIT = "3720b257abaaa908b5481fe6f605d163ba7df126"
REPLAYER = "src/twswing/forward_replay.py"  # QLD 重放器在 r_lock.files 裡
DRAFT_PATH = ROOT / "config" / "r6_registration.draft.json"
REG_PATH = ROOT / "config" / "r6_forward_registration.json"
SHA_PATH = ROOT / "config" / "r6_reg.sha256"
WINDOWS_PATH = ROOT / "config" / "forward_windows.json"  # 網站讀的期限；登記的 t_end 要一樣（B1）
POLICY_PATH = ROOT / "config" / "account_policy.json"
PLAIN_PAGE = "docs/r6/rules-plain.md"  # 給使用者看的白話版：登記檔記它的 sha256，證明看的是哪一版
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


def git_blob_sha(repo: Path, commit: str, path: str) -> str | None:
    """commit 樹裡那個檔內容的 sha256；沒有那個檔 → None。"""
    p = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{path}"], capture_output=True)
    return hashlib.sha256(p.stdout).hexdigest() if p.returncode == 0 else None


def lock_files_ok(repo: Path, commit: str, files: dict | None, what: str) -> list[str]:
    """M-i：登記的每個檔 sha256 要等於 commit 裡那個檔（登記檔不能記一個 commit、配另一棵樹的 sha）。"""
    if not files:
        return [f"{what}.files 沒填"]
    errs = []
    for path, want in sorted(files.items()):
        got = git_blob_sha(repo, commit, path)
        if got is None:
            errs.append(f"{what}.commit {commit[:12]} 裡沒有 {path}")
        elif got != want:
            errs.append(f"{what}.files[{path}] 的 sha 不是 {commit[:12]} 裡那個檔（登記 {str(want)[:12]}…，"
                        f"commit 裡 {got[:12]}…）")
    return errs


def _commit_time(repo: Path, c: str) -> int:
    return int(git(repo, "show", "-s", "--format=%ct", c).stdout.strip())


def _code_lines(text: str) -> Counter:
    """一個檔的程式行（去頭尾空白）：空行、整行註解不算。"""
    return Counter(x for x in (ln.strip() for ln in text.splitlines()) if x and not x.startswith("#"))


def _show(repo: Path, commit: str, path: str) -> str:
    """commit 樹裡那個檔的內容；沒有那個檔 → 空字串。"""
    p = git(repo, "show", f"{commit}:{path}", check=False)
    return p.stdout if p.returncode == 0 else ""


def fixes_present(repo: Path, commit: str, required: tuple[str, ...]) -> list[str]:
    """M-i：修正內容還在 commit 的樹上。required 照時間排、要在同一條線上；對它們改過的檔（src／tests 底下；都不在那兩處
    就用全部改過的檔）逐行核：第一個的父 → 最後一個，**加的每一行程式在 commit 那版都還在，拿掉的行沒有回來**
    （註解、空行不算；同一行出現幾次就要有幾次）。被 revert、手動改回 → 回傳原因。

    原本是把合併 diff 反向套用（git apply -R）：那兩個檔 12/23 之後正常加了別的功能，前後文一變就套不上，修正其實還在也會被擋。"""
    if not required:
        return []
    order = sorted(required, key=lambda c: _commit_time(repo, c))
    for a, b in zip(order, order[1:]):
        if not is_ancestor(repo, a, b):
            return [f"基底 commit {a} 不是 {b} 的祖先：修正不在同一條線上，沒辦法核內容"]
    files: set[str] = set()
    for c in order:
        files |= {f for f in git(repo, "show", "--format=", "--name-only", c).stdout.split("\n") if f}
    keep = sorted(f for f in files if f.startswith(("src/", "tests/"))) or sorted(files)
    errs, checked = [], 0
    for f in keep:
        old, new, now = (_code_lines(_show(repo, c, f)) for c in (f"{order[0]}^", order[-1], commit))
        added, gone = new - old, set(old - new) - set(new)
        checked += len(added) + len(gone)
        lost = [ln for ln, n in added.items() if now[ln] < n]
        back = [ln for ln in gone if now[ln]]
        if lost or back:
            errs.append(f"r_lock.commit {commit[:12]} 的 {f} 找不到 {'、'.join(order)} 的修正內容（被 revert 或改回了）："
                        + "；".join([f"少了「{x[:60]}」" for x in lost[:3]] + [f"又有「{x[:60]}」" for x in back[:3]]))
    if not checked:
        return [f"基底 commit {', '.join(order)} 沒有改到程式行，沒辦法核內容"]
    return errs


def check_base(repo: Path, commit: str | None, r_files: dict | None, branch: str = REG_BRANCH,
               required: tuple[str, ...] = REQUIRED_BASE) -> list[str]:
    """A-review3 B＋M-i：r_lock.commit 含漏除權息修正（祖先關係＋內容還在）、r_lock.files 的 sha＝commit 裡的檔
    （含 QLD 重放器 forward_replay.py）、commit 在登記分支上。回傳不合的原因（空＝過）。"""
    errs: list[str] = []
    cur = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if cur != branch:
        errs.append(f"目前在 {cur} 分支，登記要在 {branch}")
    if not commit:
        return errs + ["r_lock.commit 沒填"]
    anc_ok = True
    for c in required:
        try:
            if not is_ancestor(repo, c, commit):
                errs.append(f"r_lock.commit {commit[:12]} 不含 {c}")
                anc_ok = False
        except RefuseError as exc:
            errs.append(str(exc))
            anc_ok = False
    if anc_ok:
        errs += fixes_present(repo, commit, required)
    if not r_files or REPLAYER not in r_files:
        errs.append(f"r_lock.files 沒有 QLD 重放器 {REPLAYER}")
    errs += lock_files_ok(repo, commit, r_files, "r_lock")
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


def windows_check(reg: dict, windows: dict) -> list[str]:
    """B1：登記的起點、期限和網站顯示的（config/forward_windows.json）一樣。"""
    errs = []
    for k, w in windows["experiments"].items():
        exp = reg["experiments"].get(k) or {}
        if (exp.get("t0"), exp.get("t_end")) != (w["since"], w["until"]):
            errs.append(f"{k}：登記 {exp.get('t0')}～{exp.get('t_end')}、網站 {w['since']}～{w['until']}")
    return errs


# ================================================================ M-j：設定快照從 T0 那個 commit 取


def removed_patterns_from_source(text: str) -> dict:
    """status.py 原始碼裡的 REMOVED_PATTERNS（AST literal_eval，不執行那份程式）。"""
    for node in ast.parse(text).body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "REMOVED_PATTERNS" for t in targets):
                return dict(ast.literal_eval(node.value))
    raise RefuseError("status.py 裡找不到 REMOVED_PATTERNS")


def config_from_json_text(text: str, removed) -> StrategyConfig:
    """和 StrategyConfig.load 同一套讀法，但移除清單用給的（T0 那版 status.py），不是現在 import 的。"""
    d = json.loads(text)
    gone = dict(d.get("removed_by_recheck") or {})
    out = lambda k: k in removed or k in gone  # noqa: E731
    return StrategyConfig(
        regime=RegimeParams(**d["regime"]), etf_rule=EtfRule(**d["etf_rule"]),
        patterns={k: PatternParams.from_dict(v) for k, v in d["patterns"].items() if not out(k)},
        kept=[k for k in d["kept"] if not out(k)], max_positions=d.get("max_positions", 5),
        core_weight=d.get("core_weight", 0.7), stocks_follow_light=d.get("stocks_follow_light", False),
        universe_top_n=d.get("universe_top_n", UNIVERSE_TOP_N), stop_mode=d.get("stop_mode", "close"),
        rebalance=d.get("rebalance", "none"), skip_if_stop_capped=d.get("skip_if_stop_capped", False),
        meta=d.get("meta"), removed_by_recheck=gone)


def _values_from_texts(strategy_text: str, status_text: str) -> dict:
    removed = removed_patterns_from_source(status_text)
    return fr.snapshot_from_config(config_from_json_text(strategy_text, removed), removed)


def t0_snapshot(repo: Path = ROOT, commit: str = T0_COMMIT) -> tuple[dict, dict]:
    """M-j：快照值從 T0 那個 commit 的 config/strategy.json、src/twswing/status.py 取（git show），不讀現在的檔。
    回傳 (快照值, 來源說明)。來源說明記 commit、兩個檔在那個 commit 的 sha256、和現在工作區的檔比：內容（快照值）
    同不同、strategy.json 除了 meta 以外有沒有差、哪些 meta 欄位變了。"""
    if not is_ancestor(repo, commit, "HEAD"):
        raise RefuseError(f"T0 commit {commit[:12]} 不是 HEAD 的祖先")
    st_raw = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:config/strategy.json"], capture_output=True)
    ss_raw = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:src/twswing/status.py"], capture_output=True)
    if st_raw.returncode or ss_raw.returncode:
        raise RefuseError(f"{commit[:12]} 裡讀不到 config/strategy.json 或 src/twswing/status.py")
    st, ss = st_raw.stdout.decode("utf-8"), ss_raw.stdout.decode("utf-8")
    values = _values_from_texts(st, ss)
    now_st = (repo / "config" / "strategy.json").read_text(encoding="utf-8")
    now_ss = (repo / "src" / "twswing" / "status.py").read_text(encoding="utf-8")
    now_values = _values_from_texts(now_st, now_ss)
    a, b = json.loads(st), json.loads(now_st)
    meta_changed = sorted(k for k in set(a.get("meta") or {}) | set(b.get("meta") or {})
                          if (a.get("meta") or {}).get(k) != (b.get("meta") or {}).get(k))
    a.pop("meta", None)
    b.pop("meta", None)
    same = values == now_values
    prov = {
        "commit": commit,
        "files": {"config/strategy.json": hashlib.sha256(st_raw.stdout).hexdigest(),
                  "src/twswing/status.py": hashlib.sha256(ss_raw.stdout).hexdigest()},
        "same_as_worktree": same,
        "strategy_json_non_meta_same": a == b,
        "status_removed_same": removed_patterns_from_source(ss) == removed_patterns_from_source(now_ss),
        "meta_changed_since_t0": meta_changed,
        "note": ("T0 那個 commit 和現在工作區的快照內容相同（strategy.json 只差 meta："
                 + ("、".join(meta_changed) or "無") + "；status.py 移除清單相同）") if same and a == b else
                "T0 那個 commit 和現在工作區的快照內容不同：登記用 T0 的（現在的檔不進快照）",
    }
    return values, prov


# ================================================================ 第 21 項：known_state（粗估）


def known_state_etf(m: str = KNOWN_STATE_MONTH, through: str = LOCAL_THROUGH, start: str | None = None) -> dict:
    """ETF 換檔規則（「全部跟規則」帳戶）和一直拿 0050 用 R 同一支重放器（快照直建、PAPER_COSTS、R5 修正、逐日、含息）
    從 start 收盤現金跑到 through（本機資料最後一天，T0 之前），算 m 的 excess_roll6、從高點跌幅。
    start 沒給 → 本機資料裡第一個「往前 replay.tw_window_days 日曆天都有日K」的交易日（M-k：歷史不足重放器會拒絕）。
    本機資料只到 12-16：cutoff 月（12 月）算不到，不得為此下載、不得算 T0 之後。"""
    if m > through or through >= T0:
        raise RefuseError("known_state 只能用 T0 以前的本機資料")
    px = pd.read_csv(ROOT / "data" / "market" / "prices.csv", dtype={"stock_id": str})
    acts = pd.read_csv(ROOT / "data" / "market" / "corporate_actions.csv", dtype={"stock_id": str})
    if str(px["date"].max()) > through:
        raise RefuseError(f"本機 prices.csv 超過 {through}")
    px, acts = px[px["date"] <= through], acts[acts["date"] <= through]
    values, _ = t0_snapshot(ROOT)  # M-j：T0 那個 commit 的設定
    cal = sorted(d for d in px.loc[px["stock_id"] == fr.TW_CALENDAR_ID, "date"].unique() if d <= through)
    if start is None:
        w = fr.tw_window_days(PROBE["replay_parts"](values, cal[0], cal[0]))
        first = date.fromisoformat(cal[0])
        start = next(d for d in cal if date.fromisoformat(d) - timedelta(days=w) >= first)
    days = [d for d in cal if start <= d]
    reg = PROBE["replay_parts"](values, days[0], days[0])
    led = fr.run_tw_replay(reg, fr.TwData(px, acts, through), days, exp_ids=("etf",))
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
        "method": (f"R 同一支重放器（forward_replay.run_tw_replay：T0 commit 的設定快照直建、PAPER_COSTS、R5 修正全開、逐日 ctx_for、"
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

REVIEWERS = ["交易員（AI 審查角色）", "分析師（AI 審查角色）"]  # 不是真人；使用者的答覆另外記在 user_answers
SIGNED_ON = "2026-12-21"  # 簽核紀錄：docs/r6/A-review3.md、archive/research-2026-12/docs/r6-review/A-codereview5.md；D1 是 12/21 的 T-decisions-v3 B1

DECISIONS = {
    "D1": {"q": "6 個月到不了 30 筆", "adopted": "breakout、core_satellite 固定 12 個月到 2027-12-17，不提早結束、不再延；C3 還是 30 筆；"
           "分布用 12 個月窗。qld_vol 不看筆數，還是 6 個月", "unsigned": "照共識 6 個月",
           "status": "對實驗有利的放寬，兩位簽（T-decisions-v3 B1）；使用者的答覆見 user_answers.D1"},
    "D2": {"q": "E10-PF 最少幾筆才判", "adopted": "min_trades＝5（{1,5,10,15} 只在 3.2 揭露）", "unsigned": 1},
    "D3": {"q": "回測分布做法", "adopted": "方法 A（從現金起跑、全期、21 日步長）", "unsigned": "A、B 取較嚴"},
    "D4": {"q": "美股基準", "adopted": "QQQ；0050 台幣只報告"},
    "D5": {"q": "實際下單落後定義", "adopted": "(a)(b) 任一觸發"},
    "D6": {"q": "基準負時「一半」", "adopted": "U1 ratio_rule", "unsigned": "照字面"},
    "D7": {"q": "ETF 型全窗 0 曝險", "adopted": "不過；E11 後重測"},
    "D8": {"q": "QLD 分類", "adopted": "account_policy 加 e9_type；qld_vol、qqq_200ma＝etf；etf_type 不動。"
           "C4 第二來源登記前指名（sources.qld_vol）", "unsigned": "非 ETF 型、C3 適用"},
    "D9": {"q": "breakout 跌幅線形同虛設", "adopted": "MDD_bt 用 3.1 方法 A 同長度窗最深一窗", "unsigned": "原文＋「不可能觸發」"},
    "D10": {"q": "網站帳戶在 E9 的角色", "adopted": "績效只用 R；即時運行改列晉升前置條件（95%、連續 60 日）；"
            "etf 退回後半額恢復前同樣適用（不適用熔斷恢復）", "unsigned": "C0 是 E9 必要"},
    "D11": {"q": "core_satellite 基準", "adopted": "C6～C8 對 0050 和 comp 都要過；E10 落後任一觸發", "unsigned": "只比 0050"},
    "D12": {"q": "C4 定義", "adopted": "等價檢定版＋N2 三段", "unsigned": "U1 原文＋N2 三段"},
    "D13": {"q": "QLD 成本", "adopted": "U1 base 判定，E4／site 只報告", "unsigned": "E4 每邊 0.2%"},
}
for _d in DECISIONS.values():
    _d.setdefault("status", "兩位簽")
    _d.update(signed_by=list(REVIEWERS), date=SIGNED_ON)

KNOWN_BIASES = [
    "登記時前瞻已過幾個交易日，寫在 known_market_cutoff.forward_days_elapsed；那幾天的行情已公開，網站的模擬帳戶也已經照它跑、大家都看得到賺賠。",
    "三個實驗的規則值（config_snapshot）是 T0 那天的，之後沒動過；門檻是 12/21 簽的，那時只過了 1 個交易日。但登記檔晚到這一天才 commit："
    "中間沒有「不能改」的保證，只有 git 紀錄可以查。",
    "r_lock 的引擎在 T0 之後改過兩批：12/20～21 的第五輪修正（成本、除權息入帳、下市出場、個股均線只算有成交的日子，會影響進出場），"
    "和 12/25 健檢的兩處（換檔時舊的那檔停牌或鎖跌停沒賣掉就先不買；分割或減資後剩不到 1 股折成現金）。"
    "12/25 那次改的時候前瞻已過 4 個交易日。",
    "judge_lock（判定程式）和資料修正造成的翻盤，spec-v3 2.3 還留了一個例外：兩個 AI 審查角色都簽、寫進 known_biases，就可以不取較嚴的那版。"
    "r_lock 沒有這個例外（增補 M3）。",
    "D1 延長成 12 個月是對實驗有利的放寬，在前瞻開始之後才定。",
    "網站的 ETF 換檔規則在前瞻開始之後決定改成減碼版（12/25 從 72 個設定挑的），core_satellite 沒有跟著換；決定不換之前算過一次"
    "「七成換成減碼版」的回測（月底淨值：最大跌幅 45.7%→44.1%、年化 29.6%→25.8%，行情到 2026-12-16），所以不換也是看過回測才選的。",
    "sources.qld_vol 的第二來源是 12/25 才指名的；指名前拿 2026-09-04～10-20 的 32 個交易日比過（T0 以前），兩家開盤價一分不差。",
    "T0 台股：status.py 登記 12-19 00:44（台北）晚於 12/18 收盤；收盤訊號登記時已知（不影響報酬）。",
    "breakout、core_satellite 共用交易；QLD 和 QQQ 200 日線那條規則（qqq_200ma）共用訊號；同期 3 個實驗。",
    "breakout E10 跌幅線要等 1 月算出同長度窗最深跌幅（D9）才知道碰不碰得到；線深過 −100% 就標「不可能觸發」。"
    "qld_vol 只有 6 個月：落後條件 (a) 只有 2027-05-28 那個月底一次機會，(b) 在窗內不會成立。",
    "E10-PF 在 min_trades＝5 時對 etf 實質不判（D2）。",
    "QLD e9_type＝etf：免 30 筆，對 QLD 有利（D8）；美股第二來源到時候拿不到 → 最多 undetermined。",
    "3.2 H0 帳戶層級是近似（不重算複利、不改持倉）。",
    "網站每日更新 12/22 恢復（第一次成功是台北 12/23 凌晨），比規格寫的 1 月早，修正版引擎同一天上線；L0（即時運行的起點）1 月接線時照執行紀錄定，補跑的天數不算即時。"
    "網站帳戶可以自己選開始日，和 R 的起點不一定相同，只影響談真錢前的對帳，不影響判定。",
    "QLD 分布含 2008（P10 較鬆，分年段已揭露）。",
    "status.py 在 R 的 import 閉包內，但 R 不讀它的移除清單（快照直建）；改狀態不影響 R 由 ledger_sha 重跑驗證。",
    "本規格依賴的漏除權息修正（b0df7bde、467d63fb；改寫歷史前 57f7308、aa001b9）：r_lock.commit 必須含它們（基底檢查）。",
    "R 的美股訊號函式是 web/us_daily.py 的逐字複製（us_daily 在模組層 import sqlalchemy，R 不能 import）；"
    "測試核對 AST 一字不差，us_daily 之後改了不影響 R，只讓那個測試失敗。",
]

DEVIATIONS = [
    {"what": "D10 加一句：etf 退回後半額恢復前同樣要滿足 2.2 即時運行", "direction": "較嚴",
     "vs": "adv3 2.3（已簽）", "note": "只管 E10 降級後的恢復；不適用熔斷恢復（留給 account_policy 1 月檢討）",
     "signed_by": list(REVIEWERS), "date": SIGNED_ON},
    {"what": "美股 R 是 t 收盤算、t+1 原始開盤直接成交（不掛限價、不算交割天數）", "direction": "不定",
     "vs": "U1 主版本（限價單 ±1%、交割 T+1～T+3、期間現金不計息）",
     "note": "spec-v3 2.1 已定；U1 的 ideal 敏感度就是這個做法", "signed_by": list(REVIEWERS), "date": SIGNED_ON},
    {"what": "QLD（qld_vol）整股：floor(比例×淨值÷(開盤×(1＋滑價)))，付不起往下減", "direction": "較嚴（取整、最低手續費）",
     "vs": "U1 qqq_200 基準可分割單位；U1 主版本本身也是整股 floor",
     "note": "A-codereview2 判斷點同意；tests 有付不起往下減的測試", "signed_by": list(REVIEWERS), "date": SIGNED_ON},
    {"what": "另加 qqq_200ma 重放：同一支美股重放器、U1 base 成本、整股", "direction": "較嚴（比 U1 qqq_200 基準）",
     "vs": "U1 qqq_200 基準（每邊 0.05%、可分割）", "note": "規格 1 節有 qqq_200ma；更貼近真錢",
     "signed_by": list(REVIEWERS), "date": SIGNED_ON},
    {"what": "DTB3 缺值沿用前一筆有值的，最多 5 個交易日；超過、或整條沒有值 → 拒絕重放", "direction": "不定",
     "vs": "U1 data.rf_fallback（缺值逐日用 ^IRX 補、max_gap_trading_days＝5）",
     "note": "R 不另下載 ^IRX；上限照 U1；A-codereview2 判斷點 3 有條件同意", "signed_by": list(REVIEWERS), "date": SIGNED_ON},
]

# C11「程式或資料錯誤事件」（S5，A-codereview3；S6、M-m、M-n，A-codereview4；forward.c11_kinds 核要剛好等於 forward.C11_ERROR_KINDS；兩位已簽，A-codereview5）
C11 = {"error_kinds": ["data_gap", "missing_action_suspect", "replay_error"],
       "resolutions": {"data_gap": ["nav_filled"], "missing_action_suspect": ["action_present", "confirmed_none"],
                       "replay_error": ["r_fixed"]},
       "action_sources": ["twse", "finmind"],
       "resolved_by": "error_resolved 事件（values.resolves＝原 event_id、reason、evidence），只由 forward.resolution_event "
                      "依條件產生；判定時用核過 C2 的那本帳重核，不成立 → 拒絕。同鍵更正（supersedes）不算解決",
       "conditions": {"nav_filled": "判定用的 R 淨值（ledgers.locked）在那天有值",
                      "action_present": "R 帳本的除權息有 (那天, 那支)",
                      "confirmed_none": "c11.action_sources 裡 2 個不同來源都查過、結果沒有；每筆附 queried_at（錯誤偵測日"
                                        "以後、解決日以內）、response_file、response_sha256，判定時重算回應檔 sha（M-m）",
                      "r_fixed": "修正照 M3 r_fix_ok 合格（不合格照兩版取較嚴，這筆不算解決）；first_use_time 由事件檔算"
                                 "（該策略最早的 e9_verdict／two_version_verdict 的 detected_on 當天 00:00 台北），給的只核對（M-n）"},
       "dates": "錯誤事件、error_resolved 的 trigger_date、detected_on 都要寫成 YYYY-MM-DD；缺或格式不對 → 拒絕判定（M-o）",
       "cutoff": "C11 只看 detected_on ≤ min(asof, F) 的事件（錯誤、error_resolved、同鍵更正都一樣），F＝T_end 後第 "
                 "undetermined_grace_days 個交易日；asof ≥ F 以 F 那天為準，F 仍未解決 → 最終 undetermined、建議移除，"
                 "之後才解決不翻成 pass（要恢復重走新的恢復窗）；F 之後的錯誤或解決只列報告提醒、不改定案（S6）",
       "unresolved": "C11 無法判定（不是不過）→ E9 undetermined，原因不是策略本身；T_end 後 20 交易日仍未解決照 3.3",
       "note": "reconcile_mismatch 不算（2.2、D10），追查出是 R 本身錯（附在鎖定版失敗的測試）才記 replay_error；"
               "data_revised 不算（2.3 兩版取較嚴）；fingerprint_change、code_change、backfill、two_version_verdict "
               "是作業紀錄；兩位已簽（A-codereview5）"}


# D8：美股 C4 第二來源。登記後不准再改（amendment_ok），所以要在登記前指名
US_OPEN_SOURCE = {
    "official_open": ["stockanalysis"], "same_source": ["yfinance", "finmind"],
    "official_open_note": "StockAnalysis 網站的歷史股價頁（QLD：https://stockanalysis.com/etf/qld/history），取 Open 欄。那一頁寫的資料提供者是 "
                          "S&P Global Market Intelligence，網站的資料說明寫開盤、收盤來自 Nasdaq UTP 的合併報價；模擬價用的 Yahoo Finance，"
                          "美股歷史價由 Commodity Systems, Inc. 提供（Yahoo 說明頁 SLN2310），兩家不同。FinMind 的美股欄位和 Yahoo 一樣、"
                          "沒寫來源，證明不了不同源，不算第二來源",
    "how": "每筆成交日各取一個開盤價，連同查詢時間和頁面存檔；頁上的價格還原過分割，窗內有分割就先換回當天實際價。拿不到就照 N2 標未驗，不換別家",
    "chosen": "D8 留到登記前指名、當時沒定；2026-12-25 查證後選這家，使用者的答覆見 user_answers.sources_us",
    "checked_before_registration": "2026-09-04～2026-10-20（T0 以前）32 個交易日，QLD 開盤價和 Yahoo Finance 每天都一樣"
                                   "（2026-12-25 核對，看的是兩家網頁的存檔副本）",
}


def draft_experiments(values: dict) -> dict:
    rp = PROBE["replay_parts"](values, T0, T0)
    e = rp["experiments"]
    tw_common = {"market": "tw", "currency": "TWD", "trade_def": "U1 metrics.trade：買進成交到全部賣出成交"}
    us_common = {"market": "us", "currency": "USD", "trade_def": "部位 0→>0→0 為一筆"}
    return {
        "breakout": {**tw_common, **e["breakout"], "etf_type": False, "e9_type": "non_etf", "kind": "paper",
                     "t_end": "2027-12-17", "months": 12, "benchmarks": ["0050"],
                     "ledger": "核心加衛星「個股」那份（30%、最多 5 檔）"},
        "core_satellite": {**tw_common, **e["core_satellite"], "etf_type": False, "e9_type": "non_etf",
                           "kind": "paper", "t_end": "2027-12-17", "months": 12,
                           "benchmarks": ["0050", "comp"], "linked_to": "breakout",
                           "core_weight": values["core_weight"], "ledger": "整個帳戶；交易只算個股那份",
                           "comp": "nav_comp＝0.7·nav_all/nav_all(T0)＋0.3·nav_0050/nav_0050(T0)（rebalance＝none，不再平衡）"},
        "qld_vol": {**us_common, **e["qld_vol"], "etf_type": False, "e9_type": "etf", "kind": "paper",
                    "costs_note": "判定用 costs（U1 base）；costs_report_only 的 e4、site 只報告，登記時寫死",
                    "t_end": "2027-06-17", "months": 6, "benchmarks": ["QQQ"], "report_only": ["0050（台幣）", "vs qqq_200ma"]},
        "etf": {**tw_common, **e["etf"], "etf_type": True, "e9_type": "etf", "kind": "live", "single_live": True,
                "t_end": "2027-06-18", "benchmarks": ["0050"], "ledger": "「全部跟規則」帳戶重放",
                "note": "原本的 ETF 換檔規則（T0 快照）：網站決定改成減碼版，核心加衛星那七成還照這條。每個月底看落後條件，碰到只報告；"
                        "kind＝live 是 T0 那天的狀態，不代表使用者的持股。減碼版不在登記裡"},
        "qqq_200ma": {**us_common, **e["qqq_200ma"], "etf_type": False, "e9_type": "etf", "kind": "live",
                      "single_live": True, "t_end": "2027-06-17", "benchmarks": ["QQQ"],
                      "note": "只報告、不產生正式事件（T-decisions-v3 B6）：這是網站每天照算的規則，不代表使用者有照做"},
    }


def build_draft(repo: Path = ROOT, known_state: dict | None = None, closure: list[str] | None = None,
                local_through: dict | None = None) -> dict:
    """登記檔草稿。known_state、closure、local_through 沒給就現算（要解開的行情檔）；finalize 核對時給草稿裡那份。"""
    values, snap_source = t0_snapshot(repo)  # M-j：T0 那個 commit 的 strategy.json、status.py
    if values["rebalance"] != "none":
        raise RefuseError("core_satellite rebalance 不是 none：comp 要改用同一再平衡規則重放（1 節）")
    rp = PROBE["replay_parts"](values, T0, T0)
    closure = closure if closure is not None else fr.import_closure(CLOSURE_ENTRY, repo)
    if local_through is None:
        mk = repo / "data" / "market"
        local_through = {k: str(pd.read_csv(mk / f, usecols=["date"])["date"].max())
                         for k, f in (("tw", "prices.csv"), ("us", "us_prices.csv"))}
    reg = {
        "draft": True,
        "draft_note": "草稿，還沒生效：使用者看過規則、說可以之後，用 scripts/r6_registration.py finalize 填登記時間、已過幾個交易日、"
                      "三份鎖的 commit，寫成 config/r6_forward_registration.json 和 config/r6_reg.sha256（同一個單獨 commit）",
        "registration_branch": REG_BRANCH,
        "registered_at": None,
        "spec_sha256": rel_shas(repo, SPEC_FILES),
        "plain_page": {"file": PLAIN_PAGE, "sha256": sha_file(repo / PLAIN_PAGE),
                       "note": "登記前給使用者看的白話版；和規格不一樣的地方以規格為準"},
        "known_market_cutoff": {"tw": None, "us": None, "forward_days_elapsed": {"tw": None, "us": None},
                                "note": "登記 commit 當下最後已收盤交易日；這段行情登記時已公開"},
        "local_data_through": {"tw": local_through["tw"], "us": local_through["us"],
                               "us_note": "us_prices.csv 沒有 QQQ、QLD（只有 TSM、指數）；價格檔 sha 1 月下載時記",
                               "note": "這是 repo 裡那份小資料的截止日（12/16 停止更新），不是登記時已知的行情；已知的行情看 known_market_cutoff"},
        "known_state": known_state,
        "experiments": draft_experiments(values),
        "config_snapshot": rp["config_snapshot"],
        "config_snapshot_source": snap_source,
        "replay": {**rp["replay"],
                   "tw_window_note": "和網站 web/daily.py WINDOW_DAYS 一樣（每天讀 600 日曆天日K）；重放器自己讀這個值（S4）",
                   "us_note": "和網站美股資料庫留的天數 KEEP_DAYS 一樣；要等於美股快照的 signal_window_days"},
        "base_check": {"must_contain": list(REQUIRED_BASE),
                       "how": ("每個是 r_lock.commit 的祖先，而且它們加的每一行程式在 r_lock.commit 那版都還在、拿掉的沒有回來（擋 revert）；"
                               "三份鎖的 files sha＝各自 commit 裡的檔；QLD 重放器＝r_lock.files 的 "
                               f"{REPLAYER}；三份鎖的 commit 在 {REG_BRANCH} 分支上"),
                       "old_ids": {"b0df7bde": "57f7308", "467d63fb": "aa001b9", T0_COMMIT[:8]: "1ae71d3"},
                       "old_ids_note": "2026-12-23 改寫過 git 歷史，規格和審查紀錄裡寫的是舊編號；對照表 archive/research-2026-12/commit-map.tsv"},
        "r_lock": {"commit": None, "closure_entry": CLOSURE_ENTRY, "files": rel_shas(repo, closure),
                   "ref_ledger_sha": None,
                   "env": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__}},
        "web_lock": {"commit": None, "files": rel_shas(repo, WEB_LOCK_FILES)},
        "judge_lock": {"commit": None, "files": rel_shas(repo, JUDGE_LOCK_FILES)},
        "thresholds": dict(THRESHOLDS),
        "e10": {"dd_rule": "MDD_bt＝3.1 方法 A 同長度窗中最深一窗（D9）",
                "single_live_no_dd_line": "account_policy demotion.single_live_strategy"},
        "distribution": {"method": "A", "step": 21, "q": 10, "percentile_method": "linear",
                         "cutoff": {"tw": T0, "us": T0},
                         "window_months": {"breakout": 12, "core_satellite": 12, "qld_vol": 6},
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
            "qld_vol": json.loads(json.dumps(US_OPEN_SOURCE)),
            "qqq_200ma": {**json.loads(json.dumps(US_OPEN_SOURCE)), "note": "同 qld_vol，換成 QQQ 那一頁；這條規則只報告"},
        },
        # 2.2 對帳（forward.reconcile 讀）：已知原因白名單只准規格列的三種；engine_unfixed 不准列（M2）
        "c11": dict(C11),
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
    errs = windows_check(reg, json.loads((repo / "config" / "forward_windows.json").read_text(encoding="utf-8")))
    if errs:
        raise RefuseError("期限和 config/forward_windows.json 不一致：" + "；".join(errs))
    return reg


# ================================================================ 正式登記：基底檢查過了才寫 sha


ANSWERS_NEEDED = ("registration", "D1", "sources_us")  # 使用者要看過、答過的：整份規則、延長 12 個月、QLD 第二來源
APPROVED = "同意"  # 只收這兩個字：不同意、要改的，重出草稿再給使用者看，不能照原樣登記


def answer_errors(answers, since: str | None = None, until: str | None = None) -> list[str]:
    """三題都要是「同意」、日期是 YYYY-MM-DD（給了 since、until 就要在那之間：草稿定稿那天～登記那天），而且只有這三題、只有這兩欄（公開的 repo：不放對話原話或備註）。"""
    if not isinstance(answers, dict) or set(answers) != set(ANSWERS_NEEDED):
        return [f"user_answers 要剛好有 {'、'.join(ANSWERS_NEEDED)}：使用者看過規則、答覆之後才能登記"]
    errs = []
    for k, a in answers.items():
        if not isinstance(a, dict) or set(a) != {"answer", "date"}:
            errs.append(f"user_answers.{k} 只收 answer、date 兩欄")
            continue
        if a["answer"] != APPROVED:
            errs.append(f"user_answers.{k} 不是「{APPROVED}」：不能登記")
        try:
            ok = date.fromisoformat(a["date"]).isoformat() == a["date"]
        except (TypeError, ValueError):
            ok = False
        if not ok:
            errs.append(f"user_answers.{k}.date 要是 YYYY-MM-DD")
        elif (since and a["date"] < since) or (until and a["date"] > until):
            errs.append(f"user_answers.{k}.date {a['date']} 不在 {since}（草稿定稿）～{until}（登記）之間：同意的不是這一版")
    return errs


def _near(a, b) -> bool:
    """兩份 JSON 一樣；浮點數差在 1e-9 以內算一樣（套件版本不同，known_state 尾數會差）。"""
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_near(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_near, a, b))
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1e-9
    return a == b


def draft_diff(have: dict, want: dict) -> dict:
    """草稿和重出的一份不同的段落（env 看機器，不比）。"""
    have, want = (json.loads(json.dumps(x)) for x in (have, want))
    for x in (have, want):
        (x.get("r_lock") or {}).pop("env", None)
    return {k: want.get(k) for k in sorted(set(have) | set(want)) if not _near(have.get(k), want.get(k))}


TAIPEI, NEW_YORK = ZoneInfo("Asia/Taipei"), ZoneInfo("America/New_York")
TW_CLOSED_2026 = {"2026-12-25"}  # T0 之後、2026 年底前台股平日休市的日子（和 web/trading_calendar.KNOWN_CLOSED 一樣，測試核對）


def market_cutoff(at: datetime, tw_closed: set[str] | None = None) -> dict:
    """登記當下最後一個已收盤的交易日，和 T0 之後已經過了幾個交易日（台股 13:30、美股紐約 16:00 收盤後才算過）。
    2027 年以後要給台股休市日（tw_closed），沒給 → 拒絕，不猜。"""
    if at.tzinfo is None:
        raise RefuseError("登記時間要帶時區")
    tw_now, us_now = at.astimezone(TAIPEI), at.astimezone(NEW_YORK)
    if tw_now.year > 2026 and tw_closed is None:
        raise RefuseError("2027 年才登記要給台股休市日（--tw-closed），不然算不出已經過了幾個交易日")
    closed = TW_CLOSED_2026 | set(tw_closed or ())
    for d in closed:
        try:
            ok = date.fromisoformat(d).isoformat() == d and date.fromisoformat(d).weekday() < 5
        except ValueError:
            ok = False
        if not ok:
            raise RefuseError(f"台股休市日要寫成 YYYY-MM-DD、而且是平日：{d!r}")
    if tw_now.year > 2026 and "2027-01-01" not in closed:
        raise RefuseError("給的台股休市日沒有 2027-01-01，看起來不完整")

    def passed(now: datetime, close: tuple[int, int], is_open) -> list[str]:
        last = now.date() if (now.hour, now.minute) >= close else now.date() - timedelta(days=1)
        d, out = date.fromisoformat(T0) + timedelta(days=1), []
        while d <= last:
            if is_open(d):
                out.append(d.isoformat())
            d += timedelta(days=1)
        return out
    tw = passed(tw_now, (13, 30), lambda d: d.weekday() < 5 and d.isoformat() not in closed)
    us = passed(us_now, (16, 0), lambda d: nyse_open(d.isoformat()))
    return {"tw": tw[-1] if tw else T0, "us": us[-1] if us else T0,
            "forward_days_elapsed": {"tw": len(tw), "us": len(us)}}


def finalize(repo: Path, answers: dict, draft_sha: str, at: datetime, tw_closed: set[str] | None = None,
             now: datetime | None = None) -> str:
    """使用者說可以之後：草稿 → 正式登記檔＋sha。規則一個字都不改，只填登記時間、已過幾個交易日、使用者的答覆、三份鎖的 commit。

    - draft_sha：給使用者看規則那時的草稿檔 sha256；草稿之後改過 → 拒絕，重給使用者看。
    - 草稿要和程式重出的一份一樣（門檻、期限、來源、鎖住的檔、規格、白話版），手改過 → 拒絕。
      web_lock（網站每日更新）只用來切對帳段、不影響判定：不比，照現在的檔重算。
      import 閉包重新收集（要有解開的行情檔）；known_state 不重算，靠 GitHub 測試核對（那個 commit 要是綠的）。
    - at 就是現在（差 10 分鐘以內），不能倒填，不然「已過幾個交易日」會少算。
    - 已經登記過、工作區有沒 commit 的改動 → 拒絕。"""
    draft_path, reg_path, sha_path = (repo / p.relative_to(ROOT) for p in (DRAFT_PATH, REG_PATH, SHA_PATH))
    if reg_path.exists() or sha_path.exists():
        raise RefuseError("已經登記過了：之後只能照 4.2 改嚴")
    if git(repo, "status", "--porcelain").stdout.strip():
        raise RefuseError("工作區有沒 commit 的改動：三份鎖的 commit 對不上檔案")
    if sha_file(draft_path) != draft_sha:
        raise RefuseError("草稿不是使用者看過的那一版（sha256 不同）：重給使用者看")
    if at.tzinfo is None:
        raise RefuseError("登記時間要帶時區")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    if not timedelta(0) <= (now or datetime.now(TAIPEI)) - at <= timedelta(minutes=10):
        raise RefuseError("登記時間要是現在：不能是未來，也不能倒填")
    reg = json.loads(draft_path.read_text(encoding="utf-8"))
    again = json.loads(dump_json(build_draft(repo, reg.get("known_state"), None, reg.get("local_data_through"))))
    diff = draft_diff({**reg, "web_lock": None}, {**again, "web_lock": None})
    if diff:
        raise RefuseError(f"草稿和程式重出的不同（{'、'.join(diff)}）：重出草稿、再給使用者看")
    drafted = git(repo, "log", "-1", "--format=%ct", "--", str(draft_path.relative_to(repo))).stdout.strip()
    errs = answer_errors(answers, datetime.fromtimestamp(int(drafted), TAIPEI).date().isoformat(),
                         at.astimezone(TAIPEI).date().isoformat())
    if errs:
        raise RefuseError("；".join(errs))
    reg.pop("draft")
    reg.pop("draft_note")
    reg["registered_at"] = at.astimezone(TAIPEI).isoformat(timespec="seconds")
    reg["known_market_cutoff"].update(market_cutoff(at, tw_closed))
    reg["user_answers"] = answers
    reg["draft_sha256"] = draft_sha
    reg["web_lock"]["files"] = rel_shas(repo, WEB_LOCK_FILES)
    for lock in ("r_lock", "web_lock", "judge_lock"):
        reg[lock]["commit"] = head
    reg_path.write_bytes(dump_json(reg))
    try:
        sha = seal(repo, reg_path, sha_path)
    except RefuseError:
        reg_path.unlink()
        raise
    draft_path.unlink()
    return sha


def _ts_ok(x) -> bool:
    try:
        return isinstance(x, str) and datetime.fromisoformat(x).tzinfo is not None
    except ValueError:
        return False


def seal_content_errors(reg: dict, branch: str = REG_BRANCH) -> list[str]:
    """M-i 第 3 點：登記檔本身的欄位（不碰 git）。"""
    errs = []
    if reg.get("draft"):
        errs.append("這是草稿（draft＝true）")
    if reg.get("registration_branch") != branch:
        errs.append(f"registration_branch 不是 {branch}")
    if not _ts_ok(reg.get("registered_at")):
        errs.append("registered_at 沒填（要台北時間 ISO、含時區）")
    kmc = reg.get("known_market_cutoff") or {}
    for m in ("tw", "us"):
        if not kmc.get(m):
            errs.append(f"known_market_cutoff.{m} 沒填")
        n = (kmc.get("forward_days_elapsed") or {}).get(m)
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            errs.append(f"known_market_cutoff.forward_days_elapsed.{m} 沒填（要非負整數）")
    for lock in ("r_lock", "web_lock", "judge_lock"):
        if not (reg.get(lock) or {}).get("commit"):
            errs.append(f"{lock}.commit 沒填")
    errs += answer_errors(reg.get("user_answers"))
    if not reg.get("known_state"):
        errs.append("known_state 沒填（4.1：登記時已知 ETF 規則落後多少，要寫進去）")
    for path in (("distribution", "dist_sha"), ("oc", "oc_sha"), ("r_lock", "ref_ledger_sha")):
        if ((reg.get(path[0]) or {}).get(path[1])) is not None:
            errs.append(f"{'.'.join(path)} 登記時要是 null（4.3 第 1 步：登記後才凍結、走修訂填一次）")
    return errs


def seal(repo: Path, reg_path: Path, sha_path: Path, branch: str = REG_BRANCH,
         required: tuple[str, ...] = REQUIRED_BASE) -> str:
    """4.1／4.4：讀正式登記檔，欄位齊全、基底檢查（含內容、三份鎖 sha＝commit 裡的檔）、e9_type 一致 →
    寫 r6_reg.sha256（一行 64 位 hex）。回傳 sha。"""
    if Path(sha_path).exists():
        raise RefuseError("已經登記過了：修訂要照 4.2（forward.amendment_ok 核過才更新 sha），不能重新 seal")
    raw = Path(reg_path).read_bytes()
    reg = json.loads(raw.decode("utf-8"))
    errs = seal_content_errors(reg, branch)
    r_lock = reg.get("r_lock") or {}
    errs += check_base(repo, r_lock.get("commit"), r_lock.get("files"), branch, required)
    for lock in ("web_lock", "judge_lock"):
        c = (reg.get(lock) or {}).get("commit")
        if not c:
            continue
        try:
            if not is_ancestor(repo, c, f"refs/heads/{branch}"):
                errs.append(f"{lock}.commit {c[:12]} 不在 {branch} 分支上")
        except RefuseError as exc:
            errs.append(str(exc))
            continue
        errs += lock_files_ok(repo, c, (reg.get(lock) or {}).get("files"), lock)
    errs += e9_type_check(reg, load_policy(repo / "config" / "account_policy.json"))
    errs += windows_check(reg, json.loads((repo / "config" / "forward_windows.json").read_text(encoding="utf-8")))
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
    c.add_argument("--reg", default=str(DRAFT_PATH), help="讀 r_lock.files 的登記檔（預設草稿）")
    f = sub.add_parser("finalize")
    f.add_argument("--answers", required=True, help="使用者答覆的 JSON：registration、D1、sources_us 各 {answer: 同意, date}")
    f.add_argument("--draft-sha", required=True, help="給使用者看規則那時，草稿檔的 sha256")
    f.add_argument("--tw-closed", default=None, help="2027 年起要給：T0 之後台股平日休市的日子，逗號分開")
    a = ap.parse_args(argv)
    if a.cmd == "draft":
        ks = None if a.skip_known_state else known_state_etf()
        Path(a.out).write_bytes(dump_json(build_draft(ROOT, ks)))
        print(f"寫好 {a.out}（草稿）")
        return 0
    if a.cmd == "check-base":
        files = json.loads(Path(a.reg).read_text(encoding="utf-8"))["r_lock"]["files"]
        errs = check_base(ROOT, a.commit, files)
        print("過" if not errs else "\n".join(errs))
        return 0 if not errs else 1
    if a.cmd == "finalize":
        closed = None if a.tw_closed is None else {x.strip() for x in a.tw_closed.split(",") if x.strip()}
        sha = finalize(ROOT, json.loads(Path(a.answers).read_text(encoding="utf-8")), a.draft_sha, datetime.now(TAIPEI), closed)
        print(f"{REG_PATH.name} 和 {SHA_PATH.name} 寫好了：{sha}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
