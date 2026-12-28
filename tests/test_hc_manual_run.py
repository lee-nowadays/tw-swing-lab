"""workflow：手動執行填的日期和天數怎麼傳給程式；完整資料庫用哪一份。"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
FLOWS = ROOT / ".github" / "workflows"
TYPED = ("inputs.date", "inputs.chips_days")  # 可以自己打字的欄位（其他都是勾選）


def load(name):
    return yaml.safe_load((FLOWS / name).read_text(encoding="utf-8"))


def step(name, title):
    job = next(iter(load(name)["jobs"].values()))
    return next(s for s in job["steps"] if s.get("name", "").startswith(title))


def test_typed_inputs_come_from_env():
    found = [(f.name, s.get("name")) for f in sorted(FLOWS.glob("*.yml")) for job in load(f.name)["jobs"].values()
             for s in job.get("steps", []) if any(x in str(s.get("run", "")) for x in TYPED)]
    assert found == []


@pytest.fixture()
def shell(tmp_path):
    """在空資料夾跑一段 shell，python 換成假的：把拿到的參數一行一個寫下來。"""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "python").write_text('#!/bin/bash\nprintf "%s\\n" "$@" > args\nexit "${FAKE_EXIT:-0}"\n')
    (bin_ / "python").chmod(0o755)

    def run(s, **env):
        flags = ["--noprofile", "--norc", "-eo", "pipefail"] if s.get("shell") == "bash" else ["-e"]
        assert not re.search(r"\$\{\{", s["run"])
        r = subprocess.run(["bash", *flags, "-c", s["run"]], cwd=tmp_path, capture_output=True, text=True, env={
            **os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            **{k: "" for k in s.get("env", {})}, **env})
        return r.returncode, (tmp_path / "args").read_text().splitlines()
    return run


TYPED_WITH_SPACES, ODD = " 2026-12-24 ", "2026/12/24(四)*"  # 手機鍵盤常多一個空白；別的寫法整串交給程式，由它說看不懂


def test_daily_update_arguments(shell):
    s, base = step("daily.yml", "更新"), ["-m", "twswing.web.daily"]
    assert shell(s, EVENT="schedule") == (0, base)
    assert shell(s, EVENT="workflow_dispatch", FORCE="true") == (0, [*base, "--force"])
    assert shell(s, EVENT="workflow_dispatch", FORCE="false") == (0, base)  # 保險流程和連接器
    assert shell(s, EVENT="workflow_dispatch", FORCE="true", DAY="2026-12-24") == (0, [*base, "--date", "2026-12-24"])
    assert shell(s, EVENT="workflow_dispatch", DAY=TYPED_WITH_SPACES) == (0, [*base, "--date", "2026-12-24"])
    assert shell(s, EVENT="workflow_dispatch", FORCE="true", DAY=" ") == (0, [*base, "--force"])  # 只打了空白＝沒填
    assert shell(s, EVENT="workflow_dispatch", DAY=ODD) == (0, [*base, "--date", ODD])
    assert shell(s, EVENT="schedule", FAKE_EXIT="1")[0] == 1  # 失敗要變紅，不會被 tee 蓋掉


def test_dashboard_arguments(shell):
    chips, again = step("dashboard.yml", "抓籌碼"), step("dashboard.yml", "重算")
    assert chips["continue-on-error"] is True
    assert shell(chips)[1] == ["-m", "twswing.web.chips", "update", "--days", "5"]
    assert shell(chips, CHIPS_DAYS="130")[1] == ["-m", "twswing.web.chips", "backfill", "--days", "130"]
    assert shell(chips, CHIPS_DAYS="130 ")[1] == ["-m", "twswing.web.chips", "backfill", "--days", "130"]
    assert shell(again, DAY=TYPED_WITH_SPACES)[1] == ["-m", "twswing.web.dashboard", "--date", "2026-12-24"]
    assert shell(again)[1] == ["-m", "twswing.web.dashboard"]
    assert shell(again, DAY=ODD)[1] == ["-m", "twswing.web.dashboard", "--date", ODD]
    assert shell(again, FAKE_EXIT="1")[0] == 1


def artifact(run, repo=1, branch="main", expired=False):
    return {"expired": expired, "workflow_run": {"id": run, "repository_id": 1, "head_repository_id": repo, "head_branch": branch}}


@pytest.mark.skipif(shutil.which("jq") is None, reason="沒有 jq")
@pytest.mark.parametrize("items, want", [
    ([artifact(9, repo=2), artifact(8, branch="try"), artifact(7, expired=True), artifact(6), artifact(5)], "6"),
    ([artifact(9, repo=2), artifact(8, branch="try")], None),
])
def test_full_database_comes_from_main(tmp_path, items, want):
    """真的跑 get_full_db.sh，gh 換成假的：清單用真的 jq 篩，看它去下載哪一次。"""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (tmp_path / "list.json").write_text(json.dumps({"artifacts": items}))
    (bin_ / "gh").write_text('#!/bin/bash\nif [ "$1" = api ]; then jq -r "${@: -1}" list.json; else echo "$3" > picked; exit 1; fi\n')
    (bin_ / "gh").chmod(0o755)
    r = subprocess.run(["bash", str(ROOT / "scripts" / "get_full_db.sh")], cwd=tmp_path, capture_output=True, text=True,
                       env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "GITHUB_REPOSITORY": "o/r", "DB_ZIP_PASSWORD": "x"})
    picked = tmp_path / "picked"
    assert r.returncode == 1 and (picked.read_text().strip() if picked.exists() else None) == want
    assert want or "找不到完整資料庫" in r.stdout


def test_backtest_follows_the_download_run():
    rule = load("backtest.yml")["jobs"]["backtest"]["if"]
    assert "github.event.workflow_run.head_repository.full_name == github.repository" in rule
    assert "github.event_name != 'workflow_run' ||" in rule  # 手動執行不受影響
