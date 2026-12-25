"""「下載資料」workflow：把步驟裡的 shell 真的跑一次（假的 timeout），確認沒抓完的資料庫不會當成完整的拿去用。"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
FLOWS = ROOT / ".github" / "workflows"
FIRST, SECOND = "0 18 * * 6", "0 1 * * 0"  # 台灣時間週日 02:00、09:00


def load(name):
    return yaml.safe_load((FLOWS / name).read_text(encoding="utf-8"))


def step(name, title):
    job = next(iter(load(name)["jobs"].values()))
    return next(s for s in job["steps"] if s.get("name") == title)


@pytest.fixture()
def shell(tmp_path):
    """在空資料夾跑一段 shell。timeout 換成假的，回傳指定的結束碼。"""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (tmp_path / "data").mkdir()
    for name, text in (("python", f'exec "{sys.executable}" "$@"'), ("timeout", 'exit "$FAKE_TIMEOUT"')):
        (bin_ / name).write_text(f"#!/bin/bash\n{text}\n")
        (bin_ / name).chmod(0o755)

    def run(text, **env):
        out, summary = tmp_path / "out", tmp_path / "summary"
        out.write_text(""), summary.write_text("")
        r = subprocess.run(["bash", "-e", "-c", text], cwd=tmp_path, capture_output=True, text=True, env={
            **os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "PYTHONPATH": str(ROOT / "src"),
            "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(summary), "FAKE_TIMEOUT": "0", "SCHEDULE": "", **env})
        return r.returncode, out.read_text(), summary.read_text()

    def database(complete):
        path = tmp_path / "data" / "twswing.sqlite"
        path.unlink(missing_ok=True)
        with sqlite3.connect(path) as c:
            c.execute("CREATE TABLE fetch_log (dataset TEXT, stock_id TEXT, fetched_through TEXT, fetched_at TEXT)")
            c.execute("INSERT INTO fetch_log VALUES ('TaiwanStockPrice', 'TAIEX', '2026-12-24', '')")
            if complete:
                c.execute("INSERT INTO fetch_log VALUES ('_complete', '', '2026-12-24', '')")
    run.database = database
    return run


def test_unfinished_database_is_not_packed(shell):
    text = step("download-data.yml", "下載")["run"]
    shell.database(complete=False)
    code, out, summary = shell(text, RUN_DOWNLOAD="false")
    assert code == 1 and "done=true" not in out and "還沒抓完" in summary and "補抓新資料" in summary
    shell.database(complete=True)
    code, out, _ = shell(text, RUN_DOWNLOAD="false")
    assert code == 0 and "done=true" in out and "saved=false" in out


def test_two_weekend_schedules():
    # yaml 把 on 讀成 True
    crons = [x["cron"] for x in load("download-data.yml")[True]["schedule"]]
    assert crons == [FIRST, SECOND]


def test_only_the_last_weekend_run_turns_red_on_timeout(shell):
    s = step("download-data.yml", "下載")
    assert s["env"]["SCHEDULE"] == "${{ github.event.schedule }}"
    for schedule, want in (("", 0), (FIRST, 0), (SECOND, 1)):
        code, out, summary = shell(s["run"], RUN_DOWNLOAD="true", FAKE_TIMEOUT="124", SCHEDULE=schedule)
        assert code == want, schedule
        assert "saved=true" in out and "done=false" in out and "還沒抓完" in summary  # 進度照樣存
    assert shell(s["run"], RUN_DOWNLOAD="true", SCHEDULE=SECOND)[:2] == (0, "saved=true\ndone=true\n")


def test_progress_key_is_new_for_every_attempt():
    """按 Re-run 時 run_id 不變，快取又不能覆蓋：key 要帶第幾次，不然那次的進度存不進去。"""
    save, restore = step("download-data.yml", "存進度"), step("download-data.yml", "接上次的進度")
    assert save["with"]["key"] == restore["with"]["key"] == "twswing-db-${{ github.run_id }}-${{ github.run_attempt }}"
    assert restore["with"]["restore-keys"] == "twswing-db-" and "always()" in save["if"]


def test_backtest_and_bootstrap_refuse_unfinished_progress(shell):
    have = step("backtest.yml", "確認有資料庫")
    assert have["env"]["FROM_CACHE"] == "${{ steps.db.outputs.ok != 'true' }}"
    shell.database(complete=False)
    code, out, summary = shell(have["run"], FROM_CACHE="true")
    assert code == 0 and out == "" and "還沒抓完" in summary
    assert shell(have["run"], FROM_CACHE="false")[1] == "ok=true\n"  # 加密的完整資料庫：以前抓的沒有標記，照用
    check = step("daily.yml", "確認資料庫抓完了")
    assert check["if"] == step("daily.yml", "沒有 Artifact 就用「下載資料」存的進度")["if"]
    assert shell(check["run"])[0] == 1
    shell.database(complete=True)
    assert shell(have["run"], FROM_CACHE="true")[1] == "ok=true\n" and shell(check["run"])[0] == 0
