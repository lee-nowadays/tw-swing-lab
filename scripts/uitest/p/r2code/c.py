"""ruser 的走查重跑（和 ui-out/ruser-new＝cd92600 的結果比）"""
import sys
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H.parent / "ruser")); sys.path.insert(0, str(H))
import check as C, click as K  # noqa: E402,E401
from kit import run_all  # noqa: E402
from load import load  # noqa: E402
L = load("ruser/run.py")
OK = C.OK
run_all([(getattr(C, "g_" + k), k, OK) for k in ("screen", "text", "real", "slow", "input", "name", "ledger", "race", "set", "lost", "paper", "watch")] + [(L["go"], "last", OK), (K.probes, "probe", OK)])
