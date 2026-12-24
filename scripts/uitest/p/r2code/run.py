"""r2code：第二輪審查。SET=a 持倉（Postgres、對照舊版）；SET=b 前端情境重跑＋這次改動的新情境；SET=c 走查腳本重跑。只用虛構持股。"""
import os, subprocess, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
out = Path(sys.argv[2])
S = os.environ.get("SET", "a")
if S == "a":  # 前端測試也在這裡跑一次（GitHub 的「測試」只跑 pytest）
    t = subprocess.Popen(f"cd {HERE.parents[4]}/site/frontend && npm test > {out}/npmtest.txt 2>&1", shell=True)
    subprocess.call([sys.executable, str(HERE / "a.py"), *sys.argv[1:]])
    t.wait()
else:
    subprocess.call([sys.executable, str(HERE / f"{S}.py"), *sys.argv[1:]])
