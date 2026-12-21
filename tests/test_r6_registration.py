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


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    base1 = _commit(r, "a.txt", "1", "漏息修正 1")
    base2 = _commit(r, "a.txt", "2", "漏息修正 2")
    _git(r, "checkout", "-q", "-b", "r6-forward")
    qld = _commit(r, "src/twswing/forward_replay.py", "def exposure_replay(\n    pass\n", "QLD 重放器")
    _git(r, "checkout", "-q", "main")
    other = _commit(r, "b.txt", "x", "main 上別的")
    _git(r, "checkout", "-q", "r6-forward")
    return {"path": r, "base": (base1, base2), "qld": qld, "other": other}


def test_check_base_passes_when_commit_contains_fixes_and_replayer(repo):
    r, base, qld = repo["path"], repo["base"], repo["qld"]
    assert REG["check_base"](r, qld, qld, "r6-forward", base) == []


def test_check_base_refuses(repo):
    r, base, qld, other = repo["path"], repo["base"], repo["qld"], repo["other"]
    cb = REG["check_base"]
    errs = cb(r, base[1], qld, "r6-forward", base)  # r_lock.commit 在 QLD 重放器之前
    assert any("不含" in e for e in errs)
    errs = cb(r, other, qld, "r6-forward", base)  # 在 main 上、不含 QLD 重放器、不在 r6-forward
    assert any("不在 r6-forward" in e for e in errs) and any("不含" in e for e in errs)
    errs = cb(r, qld, base[0], "r6-forward", base)  # 給錯 QLD commit（那邊沒有 forward_replay.py）
    assert any("沒有 QLD 重放器" in e for e in errs)
    errs = cb(r, qld, None, "r6-forward", base)
    assert any("QLD 重放器的 commit 沒給" in e for e in errs)
    errs = cb(r, qld, qld, "r6-forward", base + ("deadbeef",))
    assert any("認不得" in e for e in errs)
    _git(r, "checkout", "-q", "main")
    errs = cb(r, qld, qld, "r6-forward", base)
    assert any("登記要在 r6-forward" in e for e in errs)


def test_this_repo_head_contains_dividend_fixes():
    """這個工作區（r6-forward）已含 57f7308、aa001b9；QLD 重放器還沒 commit。"""
    for c in REG["REQUIRED_BASE"]:
        assert REG["is_ancestor"](ROOT, c, "HEAD")


def _policy():
    return json.loads((ROOT / "config" / "account_policy.json").read_text(encoding="utf-8"))


def _final_reg(draft: dict, commit: str) -> dict:
    reg = copy.deepcopy(draft)
    reg.pop("draft")
    reg.pop("draft_note")
    reg["r_lock"]["commit"] = reg["web_lock"]["commit"] = reg["judge_lock"]["commit"] = commit
    reg["base_check"]["qld_replayer_commit"] = commit
    reg["registered_at"] = "2026-12-22T10:00:00+08:00"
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
    sha = REG["seal"](repo["path"], reg_path, sha_path, qld, "r6-forward", repo["base"])
    text = sha_path.read_text(encoding="utf-8")
    assert text == sha + "\n" and len(sha) == 64
    assert fw.reg_sha_ok(reg_path.read_bytes(), text)
    assert fw.load_registration(reg_path.read_bytes(), text)["registration_branch"] == "r6-forward"


@pytest.mark.parametrize("what", ["draft", "base", "e9", "branch_field", "qld_mismatch"])
def test_seal_refuses_and_writes_nothing(repo, draft, what):
    qld, base = repo["qld"], repo["base"]
    reg = _final_reg(draft, qld)
    if what == "draft":
        reg["draft"] = True
    elif what == "base":
        reg["r_lock"]["commit"] = base[1]
    elif what == "e9":
        reg["experiments"]["qld_vol"]["e9_type"] = "non_etf"
    elif what == "branch_field":
        reg["registration_branch"] = "main"
    else:
        reg["base_check"]["qld_replayer_commit"] = base[0]
    reg_path, sha_path = _setup_seal(repo, reg)
    with pytest.raises(REG["RefuseError"]):
        REG["seal"](repo["path"], reg_path, sha_path, qld, "r6-forward", base)
    assert not sha_path.exists()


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
