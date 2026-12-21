"""第六輪登記腳本 scripts/r6_registration.py 的測試（spec-v3 4.1～4.4；A-review3 6.2 B、第 19、21 項）。

基底檢查、seal 都在暫存的 git repo 裡做（不碰這個 repo 的分支、不 commit 這個 repo）。
"""

from __future__ import annotations

import copy
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from twswing import forward as fw  # noqa: E402

REG = runpy.run_path(str(ROOT / "scripts" / "r6_registration.py"))
DRAFT = ROOT / "config" / "r6_registration.draft.json"


# ================================================================ 暫存 git repo


def _git(repo: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "PATH": "/usr/bin:/bin", "HOME": str(repo)}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


def _commit(repo: Path, path: str, text: str, msg: str) -> str:
    f = repo / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "commit", "-q", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


PAPER_V0 = "def step():\n    since = state.get('last_date')\n    return since\n"
PAPER_V1 = "def step():\n    since = row['updated_on']  # 修正 1\n    return since\n"
PAPER_V2 = "def step():\n    since = row['updated_on']  # 修正 1、2：每天都查得到除權息\n    return since\n"


@pytest.fixture()
def repo(tmp_path):
    """main：起點 → 漏息修正 1 → 漏息修正 2；r6-forward：QLD 重放器、判定程式；main 上另有一個 commit。"""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _commit(r, "src/twswing/web/paper.py", PAPER_V0, "起點")
    base1 = _commit(r, "src/twswing/web/paper.py", PAPER_V1, "漏息修正 1")
    base2 = _commit(r, "src/twswing/web/paper.py", PAPER_V2, "漏息修正 2")
    _git(r, "checkout", "-q", "-b", "r6-forward")
    _commit(r, "src/twswing/forward.py", "def e9_verdict():\n    pass\n", "判定程式")
    qld = _commit(r, "src/twswing/forward_replay.py", "def exposure_replay(\n    pass\n", "QLD 重放器")
    _git(r, "checkout", "-q", "main")
    other = _commit(r, "b.txt", "x", "main 上別的")
    _git(r, "checkout", "-q", "r6-forward")
    return {"path": r, "base": (base1, base2), "qld": qld, "other": other}


def _sha_text(t: str) -> str:
    import hashlib
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


R_FILES = {"src/twswing/forward_replay.py": _sha_text("def exposure_replay(\n    pass\n")}


def test_check_base_passes_when_commit_contains_fixes_and_replayer(repo):
    r, base, qld = repo["path"], repo["base"], repo["qld"]
    assert REG["check_base"](r, qld, R_FILES, "r6-forward", base) == []


def test_check_base_refuses(repo):
    r, base, qld, other = repo["path"], repo["base"], repo["qld"], repo["other"]
    cb = REG["check_base"]
    errs = cb(r, base[1], R_FILES, "r6-forward", base)  # r_lock.commit 在 QLD 重放器之前：樹裡沒有 forward_replay.py
    assert any("裡沒有 src/twswing/forward_replay.py" in e for e in errs)
    errs = cb(r, other, R_FILES, "r6-forward", base)  # 在 main 上、不含重放器、不在 r6-forward
    assert any("不在 r6-forward" in e for e in errs) and any("forward_replay.py" in e for e in errs)
    errs = cb(r, qld, {}, "r6-forward", base)
    assert any("沒有 QLD 重放器" in e for e in errs)
    only_judge = {"src/twswing/forward.py": _sha_text("def e9_verdict():\n    pass\n")}  # sha 對、但沒有重放器
    errs = cb(r, qld, only_judge, "r6-forward", base)
    assert errs and all("沒有 QLD 重放器" in e for e in errs)
    errs = cb(r, qld, R_FILES, "r6-forward", base + ("deadbeef",))
    assert any("認不得" in e for e in errs)
    _git(r, "checkout", "-q", "main")
    errs = cb(r, qld, R_FILES, "r6-forward", base)
    assert any("登記要在 r6-forward" in e for e in errs)


def test_mi_check_base_refuses_revert_of_fix(repo):
    """M-i 第 1 點：漏息修正被 git revert（或手動改回）之後，祖先關係還在，但內容不在 → 拒絕。"""
    r, base = repo["path"], repo["base"]
    cb = REG["check_base"]
    _git(r, "revert", "--no-edit", base[1])
    reverted = _git(r, "rev-parse", "HEAD")
    assert REG["is_ancestor"](r, base[1], reverted)  # 舊檢查（只看祖先）會過
    errs = cb(r, reverted, R_FILES, "r6-forward", base)
    assert any("被 revert 或改回" in e for e in errs)
    manual = _commit(r, "src/twswing/web/paper.py", PAPER_V0, "手動改回舊的")
    assert any("被 revert 或改回" in e for e in cb(r, manual, R_FILES, "r6-forward", base))
    fixed = _commit(r, "src/twswing/web/paper.py", PAPER_V2, "再改回修正版")
    assert cb(r, fixed, R_FILES, "r6-forward", base) == []


def test_n17_revert_only_src_keeps_tests_refused(tmp_path):
    """N17：真 repo 的修正 commit 同時改 src／tests；只把 src 改回（測試檔留著）也要拒絕。
    （fixes_present 要核 src 和 tests 兩處，不能只比 tests。）"""
    r = tmp_path / "repo2"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _commit(r, "src/twswing/web/paper.py", PAPER_V0, "起點")
    _commit(r, "tests/test_r5_ledger.py", "def test_a():\n    assert True\n", "測試起點")

    def both(paper, test, msg):
        for path, text in (("src/twswing/web/paper.py", paper), ("tests/test_r5_ledger.py", test)):
            (r / path).write_text(text, encoding="utf-8")
            _git(r, "add", path)
        _git(r, "commit", "-q", "-m", msg)
        return _git(r, "rev-parse", "HEAD")
    t1 = "def test_a():\n    assert True\n\n\ndef test_since():\n    assert 'updated_on' in SRC\n"
    t2 = t1 + "\n\ndef test_since_each_day():\n    assert 'since' in SRC\n"
    b1 = both(PAPER_V1, t1, "漏息修正 1（含測試）")
    b2 = both(PAPER_V2, t2, "漏息修正 2（含測試）")
    _git(r, "checkout", "-q", "-b", "r6-forward")
    head = _commit(r, "src/twswing/forward.py", "def e9_verdict():\n    pass\n", "判定程式")
    assert REG["fixes_present"](r, head, (b1, b2)) == []
    only_src = _commit(r, "src/twswing/web/paper.py", PAPER_V0, "只把 src 改回，測試檔不動")
    errs = REG["fixes_present"](r, only_src, (b1, b2))
    assert errs and "被 revert 或改回" in errs[0] and "src/twswing/web/paper.py" in errs[0]
    back = _commit(r, "src/twswing/web/paper.py", PAPER_V2, "改回修正版")
    assert REG["fixes_present"](r, back, (b1, b2)) == []
    only_tests = _commit(r, "tests/test_r5_ledger.py", "def test_a():\n    assert True\n", "只把測試改回")
    assert REG["fixes_present"](r, only_tests, (b1, b2))


def test_mi_lock_file_sha_must_match_commit_tree(repo):
    """M-i 第 2 點：登記檔記一個 commit、配另一棵樹的檔案 sha → 拒絕（QLD 重放器的 sha 也這樣核）。"""
    r, base, qld = repo["path"], repo["base"], repo["qld"]
    bad = {"src/twswing/forward_replay.py": _sha_text("def exposure_replay(\n    return 1\n")}
    errs = REG["check_base"](r, qld, bad, "r6-forward", base)
    assert any("forward_replay.py] 的 sha 不是" in e for e in errs)
    assert REG["lock_files_ok"](r, qld, {"src/twswing/forward.py": _sha_text("def e9_verdict():\n    pass\n")},
                                "judge_lock") == []
    assert REG["lock_files_ok"](r, qld, {"src/twswing/nope.py": "0" * 64}, "judge_lock")


def test_c2_required_base_pinned():
    """改壞 C2：REQUIRED_BASE 少一個不能沒人發現。釘死成這兩個，而且都認得到。"""
    assert REG["REQUIRED_BASE"] == ("57f7308", "aa001b9")
    full = [REG["git"](ROOT, "rev-parse", c).stdout.strip() for c in REG["REQUIRED_BASE"]]
    assert full == ["57f7308e49f4899ec565278d3eda5b47e2136c39", "aa001b9377dee888cd4e12ac765f003ac75ec81d"]


def test_this_repo_head_contains_dividend_fixes():
    """這個工作區（r6-forward）已含 57f7308、aa001b9，而且內容還在（M-i）。"""
    for c in REG["REQUIRED_BASE"]:
        assert REG["is_ancestor"](ROOT, c, "HEAD")
    assert REG["fixes_present"](ROOT, "HEAD", REG["REQUIRED_BASE"]) == []


def _policy():
    return json.loads((ROOT / "config" / "account_policy.json").read_text(encoding="utf-8"))


def _final_reg(draft: dict, commit: str) -> dict:
    reg = copy.deepcopy(draft)
    reg.pop("draft")
    reg.pop("draft_note")
    reg["r_lock"]["commit"] = reg["web_lock"]["commit"] = reg["judge_lock"]["commit"] = commit
    reg["r_lock"]["files"] = dict(R_FILES)
    reg["web_lock"]["files"] = {"src/twswing/web/paper.py": _sha_text(PAPER_V2)}
    reg["judge_lock"]["files"] = {"src/twswing/forward.py": _sha_text("def e9_verdict():\n    pass\n")}
    reg["registered_at"] = "2026-12-22T10:00:00+08:00"
    reg["known_market_cutoff"].update({"tw": "2026-12-21", "us": "2026-12-19",
                                       "forward_days_elapsed": {"tw": 1, "us": 1}})
    return reg


def _setup_seal(repo, reg: dict):
    r = repo["path"]
    (r / "config").mkdir(exist_ok=True)
    (r / "config" / "account_policy.json").write_text(json.dumps(_policy(), ensure_ascii=False), encoding="utf-8")
    p = r / "config" / "r6_forward_registration.json"
    p.write_bytes(REG["dump_json"](reg))
    return p, r / "config" / "r6_reg.sha256"


@pytest.fixture(scope="module")
def draft() -> dict:
    """工作區有草稿檔就讀它（草稿不 commit）；沒有就現建一份（不算 known_state，要一分多鐘）。"""
    if DRAFT.exists():
        return json.loads(DRAFT.read_text(encoding="utf-8"))
    return REG["build_draft"](ROOT, None)


def test_seal_writes_sha_that_forward_accepts(repo, draft):
    qld = repo["qld"]
    reg_path, sha_path = _setup_seal(repo, _final_reg(draft, qld))
    sha = REG["seal"](repo["path"], reg_path, sha_path, "r6-forward", repo["base"])
    text = sha_path.read_text(encoding="utf-8")
    assert text == sha + "\n" and len(sha) == 64
    assert fw.reg_sha_ok(reg_path.read_bytes(), text)
    assert fw.load_registration(reg_path.read_bytes(), text)["registration_branch"] == "r6-forward"


SEAL_BREAKS = ["draft", "base", "e9", "branch_field", "replayer_sha", "registered_at", "cutoff_tw", "cutoff_us",
               "elapsed_tw", "elapsed_us", "web_commit", "judge_commit", "web_sha", "judge_sha", "dist_sha", "oc_sha",
               "ref_ledger_sha", "revert"]


@pytest.mark.parametrize("what", SEAL_BREAKS)
def test_seal_refuses_and_writes_nothing(repo, draft, what):
    """M-i 第 3 點：registered_at、known_market_cutoff、web_lock／judge_lock commit 為 null 不准 seal；
    dist_sha、oc_sha、ref_ledger_sha 這時要是 null；三份鎖的 sha＝commit 裡的檔；漏息修正被 revert 不准 seal。"""
    qld, base = repo["qld"], repo["base"]
    reg = _final_reg(draft, qld)
    kmc = reg["known_market_cutoff"]
    if what == "draft":
        reg["draft"] = True
    elif what == "base":
        reg["r_lock"]["commit"] = base[1]
    elif what == "e9":
        reg["experiments"]["qld_vol"]["e9_type"] = "non_etf"
    elif what == "branch_field":
        reg["registration_branch"] = "main"
    elif what == "replayer_sha":
        reg["r_lock"]["files"]["src/twswing/forward_replay.py"] = "0" * 64
    elif what == "registered_at":
        reg["registered_at"] = None
    elif what in ("cutoff_tw", "cutoff_us"):
        kmc[what[-2:]] = None
    elif what in ("elapsed_tw", "elapsed_us"):
        kmc["forward_days_elapsed"][what[-2:]] = None
    elif what == "web_commit":
        reg["web_lock"]["commit"] = None
    elif what == "judge_commit":
        reg["judge_lock"]["commit"] = None
    elif what == "web_sha":
        reg["web_lock"]["files"]["src/twswing/web/paper.py"] = _sha_text(PAPER_V0)
    elif what == "judge_sha":
        reg["judge_lock"]["files"] = {"src/twswing/forward.py": "1" * 64}
    elif what == "dist_sha":
        reg["distribution"]["dist_sha"] = "b" * 64
    elif what == "oc_sha":
        reg["oc"]["oc_sha"] = "b" * 64
    elif what == "ref_ledger_sha":
        reg["r_lock"]["ref_ledger_sha"] = "b" * 64
    else:
        _git(repo["path"], "revert", "--no-edit", base[1])
        head = _git(repo["path"], "rev-parse", "HEAD")
        reg["r_lock"]["commit"] = reg["web_lock"]["commit"] = reg["judge_lock"]["commit"] = head
        reg["web_lock"]["files"] = {"src/twswing/web/paper.py": _sha_text(PAPER_V1)}
    reg_path, sha_path = _setup_seal(repo, reg)
    with pytest.raises(REG["RefuseError"]):
        REG["seal"](repo["path"], reg_path, sha_path, "r6-forward", base)
    assert not sha_path.exists()


def test_seal_content_errors_list_every_null():
    """登記檔欄位檢查不碰 git：一次列出全部缺的。"""
    reg = {"registration_branch": "r6-forward", "registered_at": "2026-12-22T10:00:00",  # 沒時區
           "known_market_cutoff": {"tw": None, "us": None, "forward_days_elapsed": {"tw": None, "us": -1}},
           "r_lock": {"commit": "x", "ref_ledger_sha": None}, "web_lock": {}, "judge_lock": {"commit": None},
           "distribution": {"dist_sha": None}, "oc": {"oc_sha": None}}
    errs = REG["seal_content_errors"](reg)
    for k in ("registered_at", "known_market_cutoff.tw", "known_market_cutoff.us", "forward_days_elapsed.tw",
              "forward_days_elapsed.us", "web_lock.commit", "judge_lock.commit"):
        assert any(k in e for e in errs), k


# ================================================================ M-j：快照從 T0 那個 commit 取


def test_mj_t0_snapshot_from_t0_commit_and_same_as_now():
    values, prov = REG["t0_snapshot"](ROOT)
    assert prov["commit"] == REG["T0_COMMIT"]
    st = subprocess.run(["git", "-C", str(ROOT), "show", f"{REG['T0_COMMIT']}:config/strategy.json"],
                        capture_output=True).stdout
    import hashlib
    assert prov["files"]["config/strategy.json"] == hashlib.sha256(st).hexdigest()
    # 這個 repo：T0（1ae71d3）到現在 strategy.json 只差 meta.backtest_at，status.py 移除清單相同 → 內容相同
    assert prov["same_as_worktree"] and prov["strategy_json_non_meta_same"] and prov["status_removed_same"]
    assert prov["meta_changed_since_t0"] == ["backtest_at"] and "內容相同" in prov["note"]
    assert values["removed_patterns_t0"] == sorted(REG["removed_patterns_from_source"](
        subprocess.run(["git", "-C", str(ROOT), "show", f"{REG['T0_COMMIT']}:src/twswing/status.py"],
                       capture_output=True, text=True).stdout))


def test_mj_snapshot_ignores_later_edits(tmp_path):
    """T0 之後改了 strategy.json（max_positions）和 status.py（多移除 breakout）：快照照 T0 commit，不照現在的檔。"""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "r6-forward")
    st = (ROOT / "config" / "strategy.json").read_text(encoding="utf-8")
    ss = (ROOT / "src" / "twswing" / "status.py").read_text(encoding="utf-8")
    _commit(r, "src/twswing/status.py", ss, "status")
    t0 = _commit(r, "config/strategy.json", st, "T0")
    d = json.loads(st)
    d["max_positions"] = 9
    (r / "config" / "strategy.json").write_text(json.dumps(d), encoding="utf-8")
    (r / "src" / "twswing" / "status.py").write_text(ss.replace('REMOVED_PATTERNS = {', 'REMOVED_PATTERNS = {\n    "breakout": "測試",'),
                                                     encoding="utf-8")
    values, prov = REG["t0_snapshot"](r, t0)
    assert values["max_positions"] == json.loads(st)["max_positions"] != 9
    assert "breakout" in values["kept"] and "breakout" not in values["removed_patterns_t0"]
    assert prov["same_as_worktree"] is False and not prov["strategy_json_non_meta_same"]
    assert not prov["status_removed_same"] and "不同" in prov["note"]


def test_mj_t0_removed_list_filters_snapshot():
    """改壞 Mj2：T0 那版 status.py 的移除清單要真的濾掉快照裡的型態（不是只記在 removed_patterns_t0）。"""
    st = (ROOT / "config" / "strategy.json").read_text(encoding="utf-8")
    cfg = REG["config_from_json_text"](st, {"breakout": "T0 時已移除（測試）"})
    assert "breakout" not in cfg.kept and "breakout" not in cfg.patterns
    ss = (ROOT / "src" / "twswing" / "status.py").read_text(encoding="utf-8")
    ss2 = ss.replace("REMOVED_PATTERNS = {", 'REMOVED_PATTERNS = {\n    "breakout": "測試",')
    v = REG["_values_from_texts"](st, ss2)
    assert "breakout" not in v["kept"] and "breakout" in v["removed_patterns_t0"]


def test_mj_config_from_json_text_equals_load_with_same_removed():
    st = (ROOT / "config" / "strategy.json").read_text(encoding="utf-8")
    from twswing import status
    from twswing.sim.portfolios import StrategyConfig
    a = REG["config_from_json_text"](st, status.REMOVED_PATTERNS).to_dict()
    b = StrategyConfig.load(ROOT / "config" / "strategy.json").to_dict()
    assert a == b


# ================================================================ 草稿內容（第 19 項）


def test_draft_has_spec_fields_and_is_marked_draft(draft):
    need = {"registered_at", "spec_sha256", "known_market_cutoff", "local_data_through", "known_state", "experiments",
            "config_snapshot", "r_lock", "web_lock", "judge_lock", "thresholds", "distribution", "oc", "sources",
            "reconcile", "decisions", "user_answers", "deviations", "known_biases", "amendments"}
    assert need <= set(draft)
    assert draft["draft"] is True and draft["registration_branch"] == "r6-forward"
    assert draft["distribution"]["dist_sha"] is None and draft["oc"]["oc_sha"] is None
    assert draft["r_lock"]["ref_ledger_sha"] is None and draft["r_lock"]["commit"] is None
    with pytest.raises(fw.RegistrationError):
        fw.require_frozen(draft)
    assert set(draft["experiments"]) == {"breakout", "core_satellite", "qld_vol", "etf", "qqq_200ma"}
    assert set(draft["decisions"]) == {f"D{i}" for i in range(1, 14)}
    assert {"python", "numpy", "pandas"} <= set(draft["r_lock"]["env"])


def test_draft_locks(draft):
    files = set(draft["r_lock"]["files"])
    assert "src/twswing/forward_replay.py" in files and "src/twswing/status.py" in files
    assert "src/twswing/forward.py" not in files and not [f for f in files if "/web/" in f]
    assert set(draft["judge_lock"]["files"]) == {"src/twswing/forward.py"}
    assert set(draft["web_lock"]["files"]) == {"src/twswing/web/paper.py", "src/twswing/web/daily.py"}
    assert set(draft["spec_sha256"]) == {"docs/r6/spec-v3.md", "docs/r6/spec-v3-addendum.md"}


def test_draft_works_with_forward_functions(draft):
    tw = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-12-01", "2028-01-31")]
    for k, exp in draft["experiments"].items():
        win = fw.window(k, draft, tw)
        assert win.start == "2026-12-18"
        assert fw._e9_type(exp) == exp["e9_type"]
    th = draft["thresholds"]
    assert th["min_trades"] == 5 and th["c3_min_trades"] == 30 and th["c6_rule"] == "u1_ratio"
    for k, snap in draft["config_snapshot"].items():
        assert fw.fingerprint(snap["values"], snap["lock_keys"]) == snap["sha256"], k
    # 4.2：dist_sha 從 null 填一次、附修訂紀錄 → 准；把 C5 改鬆 → 不准
    new = copy.deepcopy(draft)
    new["distribution"]["dist_sha"] = "b" * 64
    new["amendments"] = [{"what": "dist_sha", "old": None, "new": "b" * 64, "why": "4.3", "known_market_cutoff": {}}]
    assert fw.amendment_ok(draft, new)[0]
    new["thresholds"]["c5_min_pf"] = 1.0
    assert not fw.amendment_ok(draft, new)[0]


def test_draft_sources_and_reconcile_readable_by_forward(draft):
    """S1：forward.c4_sources 讀得懂草稿的 sources；QLD 指不出 → 未驗；etf（C4 要過）不算同源的 FinMind。
    M-d：forward.reconcile 讀得懂草稿的 reconcile（白名單只有規格的三種）。"""
    got = {k: fw.c4_sources(draft, k, exp["e9_type"]) for k, exp in draft["experiments"].items()}
    assert got["breakout"][0] and "finmind" in got["breakout"][1]
    assert got["etf"] == (True, ("twse",), "")
    assert got["qld_vol"][0] is False and got["qqq_200ma"][0] is False
    days = ["2027-01-04", "2027-01-05"]
    nav = pd.Series([1.0, 1.0], index=days)
    assert fw.reconcile([], nav, [], nav, draft, {}).mismatches == ()
    assert set(draft["reconcile"]["known_causes"]) == fw.SPEC_KNOWN_CAUSES


def test_draft_judgement_conditions(draft):
    """A-codereview2 判斷點的條件：E4／site 成本、DTB3 上限、deviations 三條、C11 種類、快照來源、歷史長度都在草稿。"""
    from twswing import forward_replay as fr
    for k in ("qld_vol", "qqq_200ma"):
        exp = draft["experiments"][k]
        rc = fr.us_report_costs(exp)
        assert rc["e4"].commission_rate == 0.002 and rc["e4"].min_commission == 0.0
        assert rc["site"].commission_rate == 0.0005 and rc["site"].slippage == 0.0
        assert fr.us_costs_from(exp).commission_rate == 0.0025  # 判定照 U1 base
        assert exp["rf_max_gap_trading_days"] == 5
    whats = " ".join(d["what"] for d in draft["deviations"])
    for word in ("t+1 原始開盤直接成交", "整股", "qqq_200ma", "DTB3"):
        assert word in whats, word
    assert sorted(draft["c11"]["error_kinds"]) == sorted(fw.C11_ERROR_KINDS)  # S5：不含對帳差異、資料修正
    fw.c11_kinds(draft)
    assert draft["config_snapshot_source"]["commit"] == REG["T0_COMMIT"]
    assert draft["replay"]["tw_window_days"] == 600 and draft["replay"]["us_signal_window_days"] == 760
    assert "qld_replayer_commit" not in draft["base_check"]


def test_s5_registration_c11_matches_code():
    """S5：登記腳本寫的 c11 和判定程式寫死的一樣（錯誤種類、每種的解決條件、兩個以上除權息來源）。"""
    c11 = REG["C11"]
    assert sorted(c11["error_kinds"]) == sorted(fw.C11_ERROR_KINDS)
    assert "reconcile_mismatch" not in c11["error_kinds"] and "data_revised" not in c11["error_kinds"]
    assert {k: tuple(v) for k, v in c11["resolutions"].items()} == fw.C11_RESOLUTIONS
    assert len(set(c11["action_sources"])) >= 2
    assert fw.c11_kinds({"c11": c11}) == frozenset(fw.C11_ERROR_KINDS)


def test_draft_e9_type_matches_account_policy(draft):
    assert REG["e9_type_check"](draft, _policy()) == []
    bad = copy.deepcopy(draft)
    bad["experiments"]["qqq_200ma"]["e9_type"] = "non_etf"
    assert REG["e9_type_check"](bad, _policy())


def test_build_draft_refuses_e9_mismatch(tmp_path, monkeypatch):
    pol = _policy()
    pol["strategies"]["qld_vol"]["e9_type"] = "non_etf"
    fake = tmp_path / "account_policy.json"
    fake.write_text(json.dumps(pol, ensure_ascii=False), encoding="utf-8")
    real = REG["load_policy"]
    monkeypatch.setitem(REG["build_draft"].__globals__, "load_policy", lambda p: real(fake))
    with pytest.raises(REG["RefuseError"], match="e9_type"):
        REG["build_draft"](ROOT, None, closure=[])


# ================================================================ 第 21 項：known_state


def test_known_state_only_before_t0(draft):
    ks = draft["known_state"]
    if ks is None:
        pytest.skip("沒有草稿檔（現建的不算 known_state）")
    assert "資料只到 12-16" in ks["label"] and "不得算 T0 之後" in ks["label"]
    roll = ks["etf_rule_excess_roll6"]
    assert set(k for k in roll if k[:2] == "20") == {"2026-11-30"}
    assert roll["m6"] == "2026-05-29" and "無法算" in roll["cutoff_month"]
    dates = [d for part in ks["drawdown_from_peak"].values() if isinstance(part, dict) for d in part]
    assert max(dates) <= "2026-12-16"
    assert roll["2026-11-30"] == pytest.approx(roll["rule_ret_6m"] - roll["hold0050_ret_6m"])


def test_known_state_refuses_months_after_local_data():
    with pytest.raises(REG["RefuseError"]):
        REG["known_state_etf"](m="2026-12-31")
    with pytest.raises(REG["RefuseError"]):
        REG["known_state_etf"](m="2026-11-30", through="2026-12-18")
