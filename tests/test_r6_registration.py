"""第六輪登記腳本 scripts/r6_registration.py 的測試（spec-v3 4.1～4.4；A-review3 6.2 B、第 19、21 項）。

基底檢查、finalize、seal 都在暫存的 git repo 裡做（不碰這個 repo 的分支、不 commit 這個 repo）。
12/23 拿掉、12/25 還原：編號換成改寫歷史後的、登記分支 forward-registration、期限 12 個月（B1）、QLD 第二來源（D8）。
正式登記之後草稿檔會不見，草稿的測試改讀登記檔；登記檔本身有沒有被改由 test_registered_file_is_sealed 核對。
"""

from __future__ import annotations

import copy
import json
import runpy
import shutil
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
REG_FILE = ROOT / "config" / "r6_forward_registration.json"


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
    """main：起點 → 漏息修正 1 → 漏息修正 2；forward-registration：QLD 重放器、判定程式；main 上另有一個 commit。"""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _commit(r, "src/twswing/web/paper.py", PAPER_V0, "起點")
    base1 = _commit(r, "src/twswing/web/paper.py", PAPER_V1, "漏息修正 1")
    base2 = _commit(r, "src/twswing/web/paper.py", PAPER_V2, "漏息修正 2")
    _git(r, "checkout", "-q", "-b", "forward-registration")
    _commit(r, "src/twswing/forward.py", "def e9_verdict():\n    pass\n", "判定程式")
    qld = _commit(r, "src/twswing/forward_replay.py", "def exposure_replay(\n    pass\n", "QLD 重放器")
    _git(r, "checkout", "-q", "main")
    other = _commit(r, "b.txt", "x", "main 上別的")
    _git(r, "checkout", "-q", "forward-registration")
    return {"path": r, "base": (base1, base2), "qld": qld, "other": other}


def _sha_text(t: str) -> str:
    import hashlib
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


R_FILES = {"src/twswing/forward_replay.py": _sha_text("def exposure_replay(\n    pass\n")}


def test_check_base_passes_when_commit_contains_fixes_and_replayer(repo):
    r, base, qld = repo["path"], repo["base"], repo["qld"]
    assert REG["check_base"](r, qld, R_FILES, "forward-registration", base) == []


def test_check_base_refuses(repo):
    r, base, qld, other = repo["path"], repo["base"], repo["qld"], repo["other"]
    cb = REG["check_base"]
    errs = cb(r, base[1], R_FILES, "forward-registration", base)  # r_lock.commit 在 QLD 重放器之前：樹裡沒有 forward_replay.py
    assert any("裡沒有 src/twswing/forward_replay.py" in e for e in errs)
    errs = cb(r, other, R_FILES, "forward-registration", base)  # 在 main 上、不含重放器、不在 forward-registration
    assert any("不在 forward-registration" in e for e in errs) and any("forward_replay.py" in e for e in errs)
    errs = cb(r, qld, {}, "forward-registration", base)
    assert any("沒有 QLD 重放器" in e for e in errs)
    only_judge = {"src/twswing/forward.py": _sha_text("def e9_verdict():\n    pass\n")}  # sha 對、但沒有重放器
    errs = cb(r, qld, only_judge, "forward-registration", base)
    assert errs and all("沒有 QLD 重放器" in e for e in errs)
    errs = cb(r, qld, R_FILES, "forward-registration", base + ("deadbeef",))
    assert any("認不得" in e for e in errs)
    _git(r, "checkout", "-q", "main")
    errs = cb(r, qld, R_FILES, "forward-registration", base)
    assert any("登記要在 forward-registration" in e for e in errs)


def test_mi_check_base_refuses_revert_of_fix(repo):
    """M-i 第 1 點：漏息修正被 git revert（或手動改回）之後，祖先關係還在，但內容不在 → 拒絕。"""
    r, base = repo["path"], repo["base"]
    cb = REG["check_base"]
    _git(r, "revert", "--no-edit", base[1])
    reverted = _git(r, "rev-parse", "HEAD")
    assert REG["is_ancestor"](r, base[1], reverted)  # 舊檢查（只看祖先）會過
    errs = cb(r, reverted, R_FILES, "forward-registration", base)
    assert any("被 revert 或改回" in e for e in errs)
    manual = _commit(r, "src/twswing/web/paper.py", PAPER_V0, "手動改回舊的")
    assert any("被 revert 或改回" in e for e in cb(r, manual, R_FILES, "forward-registration", base))
    fixed = _commit(r, "src/twswing/web/paper.py", PAPER_V2, "再改回修正版")
    assert cb(r, fixed, R_FILES, "forward-registration", base) == []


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
    _git(r, "checkout", "-q", "-b", "forward-registration")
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
    errs = REG["check_base"](r, qld, bad, "forward-registration", base)
    assert any("forward_replay.py] 的 sha 不是" in e for e in errs)
    assert REG["lock_files_ok"](r, qld, {"src/twswing/forward.py": _sha_text("def e9_verdict():\n    pass\n")},
                                "judge_lock") == []
    assert REG["lock_files_ok"](r, qld, {"src/twswing/nope.py": "0" * 64}, "judge_lock")


def test_c2_required_base_pinned():
    """改壞 C2：REQUIRED_BASE 少一個不能沒人發現。釘死成這兩個，而且都認得到。"""
    assert REG["REQUIRED_BASE"] == ("b0df7bde", "467d63fb")
    full = [REG["git"](ROOT, "rev-parse", c).stdout.strip() for c in REG["REQUIRED_BASE"]]
    assert full == ["b0df7bde4ebd5d0b667d97848b9cd8fe1aa7208f", "467d63fb94f6da9b9c530b186b86eae85ce6463d"]
    rows = [ln.split("\t") for ln in (ROOT / "archive" / "research-2026-12" / "commit-map.tsv").read_text(
        encoding="utf-8").splitlines()]
    new = {a[:7]: b for a, b in (x for x in rows if len(x) == 2)}  # 對照表：改寫歷史前 → 後
    assert [new["57f7308"], new["aa001b9"], new["1ae71d3"]] == full + [REG["T0_COMMIT"]]


def test_fixes_present_survives_normal_edits_nearby(repo):
    """12/25：同一個檔在修正旁邊正常加功能（前後文變了、修正還在）要過；少掉修正那行、或舊的那行回來都要擋。"""
    r, base = repo["path"], repo["base"]
    fp = REG["fixes_present"]
    near = PAPER_V2.replace("    return since", "    want = cfg.get('start_on')\n    first_day = want or since\n    return since")
    near = near.replace("# 修正 1、2：每天都查得到除權息", "# 註解改寫過")
    near = near.replace("def step():", "def step():\n    ids = plans()")
    # 註解寫在程式行尾的那種算同一行：改了就認不得，所以這裡只改前後的行
    near = near.replace("# 註解改寫過", "# 修正 1、2：每天都查得到除權息")
    ok = _commit(r, "src/twswing/web/paper.py", near, "旁邊加功能")
    assert fp(r, ok, base) == []
    gone = _commit(r, "src/twswing/web/paper.py", near.replace("    since = row['updated_on']  # 修正 1、2：每天都查得到除權息\n", ""), "拿掉修正")
    assert any("少了" in e for e in fp(r, gone, base))
    both = _commit(r, "src/twswing/web/paper.py", near.replace("    return since", "    since = state.get('last_date')\n    return since"), "舊的又回來")
    assert any("又有" in e for e in fp(r, both, base))


def test_this_repo_head_contains_dividend_fixes():
    """這個工作區已含漏除權息修正，而且內容還在（M-i）。"""
    # 登記之後核登記的那個 commit：網站檔之後正常改寫不會讓這條紅
    at = json.loads(REG_FILE.read_text(encoding="utf-8"))["r_lock"]["commit"] if REG_FILE.exists() else "HEAD"
    for c in REG["REQUIRED_BASE"]:
        assert REG["is_ancestor"](ROOT, c, at)
    assert REG["fixes_present"](ROOT, at, REG["REQUIRED_BASE"]) == []


def _policy():
    return json.loads((ROOT / "config" / "account_policy.json").read_text(encoding="utf-8"))


ANSWERS = {k: {"answer": "同意", "date": "2026-12-26"} for k in ("registration", "D1", "sources_us")}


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
    reg["user_answers"] = copy.deepcopy(ANSWERS)
    reg["known_state"] = reg["known_state"] or {"label": "測試"}
    return reg


def _setup_seal(repo, reg: dict):
    r = repo["path"]
    (r / "config").mkdir(exist_ok=True)
    (r / "config" / "account_policy.json").write_text(json.dumps(_policy(), ensure_ascii=False), encoding="utf-8")
    (r / "config" / "forward_windows.json").write_text(
        (ROOT / "config" / "forward_windows.json").read_text(encoding="utf-8"), encoding="utf-8")
    p = r / "config" / "r6_forward_registration.json"
    p.write_bytes(REG["dump_json"](reg))
    return p, r / "config" / "r6_reg.sha256"


@pytest.fixture(scope="module")
def draft() -> dict:
    """登記前讀草稿檔；登記後草稿已經刪掉，改讀正式登記檔、把登記時才填的欄位還原成草稿的樣子；都沒有就現建一份
    （不算 known_state，要一分多鐘）。"""
    if DRAFT.exists():
        return json.loads(DRAFT.read_text(encoding="utf-8"))
    if REG_FILE.exists():
        reg = json.loads(REG_FILE.read_text(encoding="utf-8"))
        reg.update(draft=True, draft_note="（測試用）", registered_at=None, user_answers={})
        reg.pop("draft_sha256", None)
        reg["known_market_cutoff"].update(tw=None, us=None, forward_days_elapsed={"tw": None, "us": None})
        for lock in ("r_lock", "web_lock", "judge_lock"):
            reg[lock]["commit"] = None
        reg["distribution"]["dist_sha"] = reg["oc"]["oc_sha"] = reg["r_lock"]["ref_ledger_sha"] = None  # 1 月會填一次
        reg["amendments"] = []
        return reg
    return REG["build_draft"](ROOT, None)


def test_seal_writes_sha_that_forward_accepts(repo, draft):
    qld = repo["qld"]
    reg_path, sha_path = _setup_seal(repo, _final_reg(draft, qld))
    sha = REG["seal"](repo["path"], reg_path, sha_path, "forward-registration", repo["base"])
    text = sha_path.read_text(encoding="utf-8")
    assert text == sha + "\n" and len(sha) == 64
    assert fw.reg_sha_ok(reg_path.read_bytes(), text)
    assert fw.load_registration(reg_path.read_bytes(), text)["registration_branch"] == "forward-registration"


SEAL_BREAKS = ["draft", "base", "e9", "branch_field", "replayer_sha", "registered_at", "cutoff_tw", "cutoff_us",
               "elapsed_tw", "elapsed_us", "web_commit", "judge_commit", "web_sha", "judge_sha", "dist_sha", "oc_sha",
               "ref_ledger_sha", "revert", "no_answer", "answer_without_date", "answer_no", "answer_blank", "extra_answer",
               "extra_note", "known_state", "sealed_already", "t_end"]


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
    elif what == "no_answer":  # 使用者還沒看過、答過
        reg["user_answers"] = {}
    elif what == "answer_without_date":
        reg["user_answers"]["D1"].pop("date")
    elif what == "answer_no":
        reg["user_answers"]["D1"]["answer"] = "不同意，維持 6 個月"
    elif what == "answer_blank":
        reg["user_answers"]["registration"]["answer"] = " "
    elif what == "extra_answer":
        reg["user_answers"]["D9"] = {"answer": "同意", "date": "2026-12-26"}
    elif what == "extra_note":  # 公開的 repo：不收備註、原話
        reg["user_answers"]["D1"]["note"] = "他說……"
    elif what == "known_state":
        reg["known_state"] = None
    elif what == "sealed_already":
        pass
    elif what == "t_end":  # 和網站顯示的期限不同
        reg["experiments"]["breakout"]["t_end"] = "2027-06-18"
    else:
        _git(repo["path"], "revert", "--no-edit", base[1])
        head = _git(repo["path"], "rev-parse", "HEAD")
        reg["r_lock"]["commit"] = reg["web_lock"]["commit"] = reg["judge_lock"]["commit"] = head
        reg["web_lock"]["files"] = {"src/twswing/web/paper.py": _sha_text(PAPER_V1)}
    reg_path, sha_path = _setup_seal(repo, reg)
    if what == "sealed_already":  # 登記過之後改登記檔再 seal 一次 → 不准
        sha_path.write_text("0" * 64 + "\n", encoding="utf-8")
        with pytest.raises(REG["RefuseError"], match="登記過"):
            REG["seal"](repo["path"], reg_path, sha_path, "forward-registration", base)
        assert sha_path.read_text(encoding="utf-8") == "0" * 64 + "\n"
        return
    with pytest.raises(REG["RefuseError"]):
        REG["seal"](repo["path"], reg_path, sha_path, "forward-registration", base)
    assert not sha_path.exists()


def test_seal_content_errors_list_every_null():
    """登記檔欄位檢查不碰 git：一次列出全部缺的。"""
    reg = {"registration_branch": "forward-registration", "registered_at": "2026-12-22T10:00:00",  # 沒時區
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
    if REG_FILE.exists():  # 登記之後 strategy.json 可以照常更新，快照照 T0，不用再和現在的檔一樣
        prov = json.loads(REG_FILE.read_text(encoding="utf-8"))["config_snapshot_source"]
    assert prov["same_as_worktree"] and prov["strategy_json_non_meta_same"] and prov["status_removed_same"]
    assert prov["meta_changed_since_t0"] == ["backtest_at"] and "內容相同" in prov["note"]
    assert values["removed_patterns_t0"] == sorted(REG["removed_patterns_from_source"](
        subprocess.run(["git", "-C", str(ROOT), "show", f"{REG['T0_COMMIT']}:src/twswing/status.py"],
                       capture_output=True, text=True).stdout))


def test_mj_snapshot_ignores_later_edits(tmp_path):
    """T0 之後改了 strategy.json（max_positions）和 status.py（多移除 breakout）：快照照 T0 commit，不照現在的檔。"""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "forward-registration")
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
    assert draft["draft"] is True and draft["user_answers"] == {} and draft["registration_branch"] == "forward-registration"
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
        assert win.end == {"breakout": "2027-12-17", "core_satellite": "2027-12-17", "qld_vol": "2027-06-17",
                           "etf": "2027-06-18", "qqq_200ma": "2027-06-17"}[k]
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
    # D8：登記前指名了非同源的美股第二來源（指名前是 unverifiable → C4 永遠驗不了、QLD 最多「無法判定」）
    assert got["qld_vol"] == (True, ("stockanalysis",), "") == got["qqq_200ma"]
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
    assert all(d["signed_by"] and d["date"] for d in draft["deviations"] + list(draft["decisions"].values()))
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


# ================================================================ 12/25：門檻、期限、來源（和簽過的一樣）


def test_draft_values_are_the_signed_ones(draft):
    """門檻一個一個釘死成 spec-v3 4.1、8.1 簽過的值；多一個少一個、改一個都會紅。"""
    assert draft["thresholds"] == {
        "c3_min_trades": 30, "c5_min_pf": 1.1, "c6_mult": 0.5, "c6_rule": "u1_ratio", "c4_tol": 0.001, "c4_rule": "d12",
        "c4_ci_level": 0.90, "dd_mult": 1.5, "pf_min": 1.0, "min_trades": 5, "pf_window_months": 12, "lag_pp": 0.15,
        "lag_months": 6, "roll_months": 6, "live_ratio": 0.95, "live_streak": 60, "undetermined_grace_days": 20}
    assert {k: (e["benchmarks"], e["e9_type"], e["kind"]) for k, e in draft["experiments"].items()} == {
        "breakout": (["0050"], "non_etf", "paper"), "core_satellite": (["0050", "comp"], "non_etf", "paper"),
        "qld_vol": (["QQQ"], "etf", "paper"), "etf": (["0050"], "etf", "live"), "qqq_200ma": (["QQQ"], "etf", "live")}
    assert draft["experiments"]["core_satellite"]["linked_to"] == "breakout"
    d = draft["distribution"]
    assert (d["method"], d["step"], d["q"], d["percentile_method"]) == ("A", 21, 10, "linear")
    assert d["cutoff"] == {"tw": "2026-12-18", "us": "2026-12-18"}
    assert d["window_months"] == {"breakout": 12, "core_satellite": 12, "qld_vol": 6}
    oc = draft["oc"]
    assert (oc["seed_trade"], oc["seed_boot"], oc["n_paths"], oc["b"]) == (20261218, 20261219, 20000, 2000)


def test_draft_windows_match_site(draft):
    win = json.loads((ROOT / "config" / "forward_windows.json").read_text(encoding="utf-8"))
    assert REG["windows_check"](draft, win) == []
    bad = copy.deepcopy(draft)
    bad["experiments"]["core_satellite"]["t_end"] = "2027-06-18"
    assert REG["windows_check"](bad, win)


def test_draft_has_no_personal_words(draft):
    """公開的 repo：登記檔不放對話原話（授權、答覆只寫答案和日期）。"""
    text = json.dumps(draft, ensure_ascii=False)
    for w in ("把我當不存在", "他們決定就好", "你真錢", "一半 0050"):
        assert w not in text, w


def test_draft_file_matches_current_code():
    """草稿檔＝現在的程式重出一份（含 known_state、資料截止日、import 閉包、檔案 sha）。改了鎖住的檔、規格、登記內容卻沒重出草稿 → 紅。
    env（Python、套件版本）看機器，不比。登記完草稿檔就刪了，這條跟著跳過。"""
    if not DRAFT.exists():
        pytest.skip("沒有草稿檔（已經正式登記，或還沒出草稿）")
    have = json.loads(DRAFT.read_text(encoding="utf-8"))
    want = json.loads(REG["dump_json"](REG["build_draft"](ROOT, REG["known_state_etf"]())))
    diff = REG["draft_diff"](have, want)
    assert not diff, "重出的草稿不同，這幾段要更新：" + json.dumps({**diff, "env": want["r_lock"]["env"]}, ensure_ascii=False)


def test_draft_diff_tolerates_only_float_noise():
    a = {"x": {"y": [0.1, 2]}, "r_lock": {"env": 1, "files": {}}}
    assert REG["draft_diff"](a, {"x": {"y": [0.1 + 1e-12, 2]}, "r_lock": {"env": 2, "files": {}}}) == {}
    assert set(REG["draft_diff"](a, {"x": {"y": [0.1001, 2]}, "r_lock": {"files": {}}})) == {"x"}
    assert set(REG["draft_diff"](a, {"x": {"y": [0.1, 2, 3]}, "z": None, "r_lock": {"files": {"a": 1}}})) == {"x", "r_lock"}


# ================================================================ finalize


def _at(s: str):
    from datetime import datetime
    return datetime.fromisoformat(s)


@pytest.mark.parametrize("at, tw, us, n_tw, n_us", [
    ("2026-12-18T14:00:00+08:00", "2026-12-18", "2026-12-18", 0, 0),
    ("2026-12-21T13:29:00+08:00", "2026-12-18", "2026-12-18", 0, 0),   # 台股還沒收盤
    ("2026-12-21T13:30:00+08:00", "2026-12-21", "2026-12-18", 1, 0),   # 台股收了、美股還沒開
    ("2026-12-22T05:00:00+08:00", "2026-12-21", "2026-12-21", 1, 1),   # 紐約 16:00
    ("2026-12-25T20:00:00+08:00", "2026-12-24", "2026-12-24", 4, 4),   # 12/25 台股、美股都休市
    ("2026-12-28T14:00:00+08:00", "2026-12-28", "2026-12-24", 5, 4),
    ("2026-12-31T13:00:00+08:00", "2026-12-30", "2026-12-30", 7, 7),
])
def test_market_cutoff(at, tw, us, n_tw, n_us):
    got = REG["market_cutoff"](_at(at))
    assert got == {"tw": tw, "us": us, "forward_days_elapsed": {"tw": n_tw, "us": n_us}}


def test_market_cutoff_refuses_to_guess():
    from twswing.web import trading_calendar as tc
    assert REG["TW_CLOSED_2026"] == {d for d in tc.KNOWN_CLOSED if "2026-12-18" < d < "2027-01-01"}
    with pytest.raises(REG["RefuseError"], match="休市日"):
        REG["market_cutoff"](_at("2027-01-05T14:00:00+08:00"))
    got = REG["market_cutoff"](_at("2027-01-05T14:00:00+08:00"), {"2027-01-01"})
    assert got["tw"] == "2027-01-05" and got["forward_days_elapsed"]["tw"] == 10
    for bad in (set(), {"2027-02-08"}, {"2027-01-01", "2027/02/08"}, {"2027-01-01", "2027-02-07"}):  # 缺元旦、格式錯、週日
        with pytest.raises(REG["RefuseError"], match="休市日"):
            REG["market_cutoff"](_at("2027-01-05T14:00:00+08:00"), bad)
    with pytest.raises(REG["RefuseError"], match="時區"):
        REG["market_cutoff"](_at("2026-12-26T14:00:00"))


@pytest.fixture()
def fin_repo(tmp_path, draft):
    """這個 repo 的複本（HEAD 那版的程式和歷史），放一份剛重出的草稿、還沒登記：finalize 用真的規則跑一次。
    正式登記之後 finalize 不會再用，跳過。"""
    if REG_FILE.exists():
        pytest.skip("已經正式登記，finalize 不會再用")
    r = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", str(ROOT), str(r)], check=True)
    _git(r, "checkout", "-q", "-B", "forward-registration", _git(ROOT, "rev-parse", "HEAD"))
    for f in (ROOT / "data" / "market").glob("*.csv"):  # 收 import 閉包要跑一次重放；.gitignore 有擋，不會變成改動
        shutil.copy(f, r / "data" / "market" / f.name)
    d = REG["build_draft"](r, {"label": "測試"}, sorted(draft["r_lock"]["files"]), draft["local_data_through"])
    (r / "config" / "r6_registration.draft.json").write_bytes(REG["dump_json"](d))
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "草稿")
    # 之後網站檔照常改版：web_lock 照登記時的檔重算，不擋
    daily = r / "src" / "twswing" / "web" / "daily.py"
    head = _commit(r, "src/twswing/web/daily.py", daily.read_text(encoding="utf-8") + "\n# 之後的改版\n", "網站改版")
    return {"path": r, "draft": json.loads(REG["dump_json"](d)), "head": head,
            "sha": REG["sha_file"](r / "config" / "r6_registration.draft.json"),
            "at": int(_git(r, "show", "-s", "--format=%ct", "HEAD"))}


def _finalize(fin, answers=None, sha=None, at=None, now=None):
    """登記時間用複本最後一個 commit 的時間（真的跑的時候就是現在）；2027 年以後跑測試要給休市日。"""
    from datetime import datetime
    when = at or datetime.fromtimestamp(fin["at"], REG["TAIPEI"])
    closed = {"2026-12-25", "2027-01-01"} if when.year > 2026 else None
    if answers is None:
        answers = {k: {**v, "date": when.date().isoformat()} for k, v in ANSWERS.items()}
    return REG["finalize"](fin["path"], copy.deepcopy(answers), sha or fin["sha"],
                           when, closed, now or when)


def test_finalize_only_fills_what_is_known_at_registration(fin_repo):
    from datetime import datetime
    r, d = fin_repo["path"], fin_repo["draft"]
    sha = _finalize(fin_repo)
    raw = (r / "config" / "r6_forward_registration.json").read_bytes()
    reg = fw.load_registration(raw, (r / "config" / "r6_reg.sha256").read_text(encoding="utf-8"))
    assert sha == _sha_text(raw.decode("utf-8")) and not (r / "config" / "r6_registration.draft.json").exists()
    when = datetime.fromtimestamp(fin_repo["at"], REG["TAIPEI"])
    assert datetime.fromisoformat(reg["registered_at"]) == when and reg["registered_at"].endswith("+08:00")
    assert {k: v["answer"] for k, v in reg["user_answers"].items()} == dict.fromkeys(ANSWERS, "同意")
    assert reg["draft_sha256"] == fin_repo["sha"]
    kmc = reg["known_market_cutoff"]
    assert kmc["forward_days_elapsed"]["tw"] >= 4 and kmc["forward_days_elapsed"]["us"] >= 4 and kmc["tw"] >= "2026-12-24"
    assert {reg[k]["commit"] for k in ("r_lock", "web_lock", "judge_lock")} == {fin_repo["head"]}
    assert reg["web_lock"]["files"] != d["web_lock"]["files"]
    # 其他一個字都沒變
    same = lambda x: {k: v for k, v in x.items() if k not in (  # noqa: E731
        "draft", "draft_note", "registered_at", "known_market_cutoff", "user_answers", "draft_sha256", "r_lock",
        "web_lock", "judge_lock")}
    assert same(reg) == same(d)
    assert reg["r_lock"]["files"] == d["r_lock"]["files"] and reg["judge_lock"]["files"] == d["judge_lock"]["files"]
    with pytest.raises(fw.RegistrationError):  # 登記完還不准算前瞻：分布、作業特性、參考帳本 1 月才填
        fw.require_frozen(reg)
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "登記")
    with pytest.raises(REG["RefuseError"], match="登記過"):
        _finalize(fin_repo)


def _edit_draft(fin, fn):
    """改草稿檔並 commit；回傳新的 sha（假裝使用者看的就是改過的這份，只剩「和程式重出的不同」擋得住）。"""
    p = fin["path"] / "config" / "r6_registration.draft.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    fn(d)
    _commit(fin["path"], "config/r6_registration.draft.json", REG["dump_json"](d).decode("utf-8"), "手改草稿")
    return REG["sha_file"](p)


FIN_BREAKS = {
    "no_answer": "user_answers", "said_no": "同意", "dirty": "沒 commit", "other_draft": "看過的那一版",
    "looser_threshold": "thresholds", "other_source": "sources", "judge_changed": "judge_lock", "replayer_changed": "r_lock",
    "spec_changed": "spec_sha256", "page_changed": "plain_page", "future": "未來", "backdated": "倒填",
    "answered_before_draft": "同意的不是這一版", "answered_later": "同意的不是這一版", "date_format": "YYYY-MM-DD",
    "fewer_locked_files": "r_lock"}


@pytest.mark.parametrize("what", sorted(FIN_BREAKS))
def test_finalize_refuses(fin_repo, what):
    """使用者沒答或不同意、草稿不是他看過的那版、門檻被手改、看過之後鎖住的程式／規格／白話版改過、時間不對 → 拒絕，不留半套檔案。"""
    from datetime import timedelta, datetime
    r, kw = fin_repo["path"], {}
    append = lambda f: _commit(r, f, (r / f).read_text(encoding="utf-8") + "\n# 改\n", "改")  # noqa: E731
    if what == "no_answer":
        kw["answers"] = {}
    elif what == "said_no":
        kw["answers"] = {**ANSWERS, "D1": {"answer": "不要", "date": "2026-12-26"}}
    elif what == "dirty":
        (r / "b.txt").write_text("y", encoding="utf-8")
    elif what == "other_draft":
        kw["sha"] = "0" * 64
    elif what == "looser_threshold":
        kw["sha"] = _edit_draft(fin_repo, lambda d: d["thresholds"].update(c3_min_trades=1))
    elif what == "other_source":
        kw["sha"] = _edit_draft(fin_repo, lambda d: d["sources"]["qld_vol"].update(official_open=["yfinance"], same_source=[]))
    elif what == "fewer_locked_files":
        kw["sha"] = _edit_draft(fin_repo, lambda d: d["r_lock"]["files"].pop("src/twswing/sim/engine.py"))
    elif what in ("answered_before_draft", "answered_later", "date_format"):
        day = {"answered_before_draft": "2020-01-01", "answered_later": "2099-01-01", "date_format": "20261226"}[what]
        kw["answers"] = {k: {**v, "date": day} for k, v in ANSWERS.items()}
    elif what in ("judge_changed", "replayer_changed", "spec_changed", "page_changed"):
        append({"judge_changed": "src/twswing/forward.py", "replayer_changed": "src/twswing/forward_replay.py",
                "spec_changed": "docs/r6/spec-v3.md", "page_changed": "docs/r6/rules-plain.md"}[what])
    else:
        t = datetime.fromtimestamp(fin_repo["at"], REG["TAIPEI"])
        kw = {"at": t + timedelta(hours=1), "now": t} if what == "future" else {"at": t - timedelta(hours=1), "now": t}
    if what not in ("future", "backdated"):
        fin_repo["at"] = int(_git(r, "show", "-s", "--format=%ct", "HEAD"))
    with pytest.raises(REG["RefuseError"], match=FIN_BREAKS[what]):
        _finalize(fin_repo, **kw)
    for f in ("r6_forward_registration.json", "r6_reg.sha256"):
        assert not (r / "config" / f).exists(), f
    assert (r / "config" / "r6_registration.draft.json").exists()


# ================================================================ 正式登記之後


def test_registered_file_is_sealed():
    """登記之後：登記檔和 r6_reg.sha256 對得上、三份鎖的 commit 在這條歷史上而且檔案 sha 對得上、期限和網站一樣。
    （之後網站檔、引擎正常改版不會讓這條紅：核的是登記當時那個 commit 的檔，不是現在的檔。）"""
    if not REG_FILE.exists():
        assert not (ROOT / "config" / "r6_reg.sha256").exists()
        pytest.skip("還沒正式登記")
    assert not DRAFT.exists()
    reg = fw.load_registration(REG_FILE.read_bytes(), (ROOT / "config" / "r6_reg.sha256").read_text(encoding="utf-8"))
    assert REG["seal_content_errors"]({**reg, "distribution": {}, "oc": {}, "r_lock": {
        **reg["r_lock"], "ref_ledger_sha": None}}) == []  # 三個 sha 1 月會填一次，不在這裡擋
    for lock in ("r_lock", "web_lock", "judge_lock"):
        c = reg[lock]["commit"]
        assert REG["is_ancestor"](ROOT, c, "HEAD")
        assert REG["lock_files_ok"](ROOT, c, reg[lock]["files"], lock) == []
    assert REG["fixes_present"](ROOT, reg["r_lock"]["commit"], REG["REQUIRED_BASE"]) == []
    assert REG["windows_check"](reg, json.loads((ROOT / "config" / "forward_windows.json").read_text(encoding="utf-8"))) == []
