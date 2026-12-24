"""把別的角色的腳本當模組讀進來，不執行最後那行 run_all"""
import re
from pathlib import Path
P = Path(__file__).resolve().parent.parent


def load(rel, cut=r"^(run_all\(|G = \[)"):
    f = P / rel
    s = f.read_text(encoding="utf-8")
    m = list(re.finditer(cut, s, re.M))
    s = s[:m[0].start()] if m else s
    g = {"__file__": str(f), "__name__": "loaded"}
    exec(compile(s, str(f), "exec"), g)
    return g
