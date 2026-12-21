"""第 20 項（D8）：account_policy 加 e9_type。這個檔和 config/account_policy.json 要單獨 commit。

config/account_policy.json＝r4-arch 分支 259c612 的同名檔，只加每個策略的 e9_type 和一行 e9_type_note；etf_type 一個都不動。
forward.py 執行時只從登記檔讀 e9_type，不讀 account_policy（登記時 scripts/r6_registration.py 檢查兩邊一致）。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from twswing import forward as fw  # noqa: E402

POLICY = ROOT / "config" / "account_policy.json"
BASE_REF = "11a393d"  # 整合分支：r5-walk 最後一次改 account_policy（adv3 修正 1），之後只加 e9_type
D8_ETF = {"qld_vol", "qqq_200ma"}  # D8：etf_type 仍 false、e9_type＝etf


def _policy() -> dict:
    return json.loads(POLICY.read_text(encoding="utf-8"))


def test_every_strategy_has_e9_type_per_d8():
    for k, s in _policy()["strategies"].items():
        assert s["e9_type"] in ("etf", "non_etf"), k
        want = "etf" if (s["etf_type"] or k in D8_ETF) else "non_etf"
        assert s["e9_type"] == want, k
    st = _policy()["strategies"]
    assert st["qld_vol"]["etf_type"] is False and st["qqq_200ma"]["etf_type"] is False
    assert st["etf"]["etf_type"] is True


def test_forward_reads_e9_type_same_way():
    """forward._e9_type 讀同一個欄位：account_policy 的每個策略餵進去，回傳值＝e9_type。"""
    for k, s in _policy()["strategies"].items():
        assert fw._e9_type(s) == s["e9_type"], k
    assert fw._e9_type({"etf_type": False}) == "non_etf"  # 沒寫 e9_type → 照 etf_type（未簽讀法）
    with pytest.raises(fw.RegistrationError):
        fw._e9_type({"etf_type": False, "e9_type": "etf_like"})


def test_only_e9_type_added_relative_to_r4_arch():
    p = subprocess.run(["git", "-C", str(ROOT), "show", f"{BASE_REF}:config/account_policy.json"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        pytest.skip("這個 repo 沒有 r4-arch 的 259c612")
    old, new = json.loads(p.stdout), _policy()
    assert new.pop("e9_type_note")
    for s in new["strategies"].values():
        s.pop("e9_type")
    assert new == old  # etf_type 和其他所有欄位一字不動


def test_forward_does_not_read_account_policy():
    """forward.py 只在註解提到 account_policy；不讀那個檔（也不讀任何檔：檔案讀取都在呼叫端）。"""
    text = (SRC / "twswing" / "forward.py").read_text(encoding="utf-8")
    assert "account_policy.json" not in text
    assert "read_text(" not in text and "open(" not in text
