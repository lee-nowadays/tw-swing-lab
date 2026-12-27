"""凍結紙上記錄用的模型（規則：網站分支 docs/overnight.md 第 6 點）。只訓練、不評估，紀錄和輸出都沒有任何報酬數字。
用法：python freeze_1.py <db> <root> <out.npz>；要 LOCKBOX=1（工作代號 lock_ 開頭）才讀得到 2026-12-22。"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from freeze_lib import *  # noqa: E402,F403

g = prepare(sys.argv[2])
m = train(g)
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
a = export(g, m)
np.savez_compressed(sys.argv[3], **a)
print(str(a["meta"]), "節點", len(a["value"]), "和 sklearn 差", check(sys.argv[3], g, m), flush=True)
