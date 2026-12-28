"""用登記時鎖住的那一版程式跑 R（spec-v3 2.3 的 C2）。單獨一個行程，PYTHONPATH 指到從 r_lock.commit 取出來的 src。

    PYTHONPATH=<鎖定版>/src python src/twswing/forward_run.py 輸入.pkl 輸出.pkl

輸入檔是 forward_io 自己剛寫的，不是外面來的。這個檔只 import 鎖定版的 forward_replay，資料原樣交給它。
"""

import pickle
import sys
from pathlib import Path


def main(src: str, dst: str) -> int:
    from twswing import forward_replay as fr

    root = Path(fr.__file__).resolve().parents[2]
    with open(src, "rb") as f:
        x = pickle.load(f)
    if str(root) != x["root"]:
        raise SystemExit(f"載到的不是鎖定版：{root}")
    if x["market"] == "tw":
        data = fr.TwData(x["prices"], x["actions"], x["cutoff"], stocks=x["stocks"])
        out = fr.run_tw_replay(x["reg"], data, x["days"])
    else:
        out = fr.run_us_replay(x["reg"], fr.us_data_for(x["frames"], x["cutoff"]), x["days"], x["rf"], x["fx"],
                               exp_ids=x["exp_ids"])
    with open(dst, "wb") as f:
        pickle.dump({k: vars(v) for k, v in out.items()}, f)
    return 0


if __name__ == "__main__":
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent]
    sys.exit(main(*sys.argv[1:3]))
