"""凍結的模型：樹（預測比大盤多漲多少）＋每日 Ridge（預測大盤平均），存在 config/overnight_model.npz，純 numpy 算。

檔案由研究分支的 research_flip/r2/freeze_1.py 產生；和 sklearn 的預測一樣（研究分支的 recon_1.py 對過）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

CONFIG = Path(__file__).resolve().parents[3] / "config"
MODEL_PATH = CONFIG / "overnight_model.npz"
REGISTRATION_PATH = CONFIG / "overnight_registration.json"


def file_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Model:
    def __init__(self, z):
        self.a = {k: z[k] for k in z.files}  # allow_pickle 預設就是關的
        self.x_names = [str(s) for s in self.a["x_names"]]
        self.g_names = [str(s) for s in self.a["g_names"]]
        self.meta = json.loads(str(self.a["meta"]))
        self.sha = None

    @classmethod
    def load(cls, path: Path = MODEL_PATH, sha: str | None = None) -> "Model":
        got = file_sha(path)
        if sha is not None and got != sha:
            raise RuntimeError("模型檔和登記的檢查碼不一樣")
        with np.load(path) as z:
            m = cls(z)
        m.sha = got
        return m

    def tree(self, X: np.ndarray) -> np.ndarray:
        a = self.a
        X = np.asarray(X, float)
        out = np.full(len(X), float(a["baseline"]))
        r = np.arange(len(X))
        for root in a["roots"]:
            k = np.full(len(X), int(root))
            while True:
                go = ~a["is_leaf"][k]
                if not go.any():
                    break
                x = X[r, a["feature"][k]]
                left = np.where(np.isnan(x), a["missing_left"][k], x <= a["threshold"][k])
                k = np.where(go, np.where(left, a["left"][k], a["right"][k]), k)
            out += a["value"][k]
        return out

    def market(self, g: np.ndarray) -> float:
        a = self.a
        z = np.nan_to_num(np.clip((np.asarray(g, float) - a["mu"]) / a["sd"], -4, 4))
        return float(z @ a["coef"] + a["intercept"])

    def predict(self, side) -> np.ndarray:
        """side＝features.Side。欄位名稱和順序要和訓練時完全一樣。"""
        if side.x_names != self.x_names or side.g_names != self.g_names:
            raise RuntimeError("特徵欄位和模型對不上")
        return self.tree(side.X) + self.market(side.g)
