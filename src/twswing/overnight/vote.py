"""隔日沖投票版：同樣的資料和規則，只差挑股的預測是 8 個模型的平均。模型、登記、怎麼跟上線版比都鎖住（config/overnight_vote_lock.json）。

8 個模型由研究分支的 research_flip/r3/freeze_vote.py 產生，存在同一個檔案，名稱前面加「1/」～「8/」。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from twswing.overnight import book
from twswing.overnight.lock import FILES
from twswing.overnight.model import CONFIG, Model, file_sha

MODELS = 8
MODEL_PATH = CONFIG / "overnight_vote_model.npz"
REGISTRATION_PATH = CONFIG / "overnight_vote_registration.json"
# 規則鎖：（鎖的檔案, 鎖住哪些）。資料、算帳、記錄規則和上線版共用同一份程式
LOCK = (CONFIG / "overnight_vote_lock.json",
        ("config/overnight_vote_registration.json", "config/overnight_vote_model.npz", "src/twswing/overnight/vote.py", *FILES[2:]))


class _Part:
    """一個檔案裡的其中一個模型。"""

    def __init__(self, z, prefix: str):
        self.z, self.prefix = z, prefix
        self.files = [k[len(prefix):] for k in z.files if k.startswith(prefix)]

    def __getitem__(self, k):
        return self.z[self.prefix + k]


class Vote:
    def __init__(self, models: list[Model], sha: str):
        self.models, self.sha = models, sha

    def predict(self, side) -> np.ndarray:
        return np.mean([m.predict(side) for m in self.models], axis=0)


def load(path: Path = MODEL_PATH, sha: str | None = None) -> Vote:
    got = file_sha(path)
    if sha is not None and got != sha:
        raise RuntimeError("投票版的模型檔和登記的檢查碼不一樣")
    with np.load(path) as z:
        return Vote([Model(_Part(z, f"{i}/")) for i in range(1, MODELS + 1)], got)


# ---------- 和上線版比 ----------

def day_return(r) -> float:
    """那天的決定賺多少：有買就是那筆扣成本後的報酬，沒買（沒有夠好的、鎖漲停、前一檔還沒賣掉）是 0。"""
    return float(r["net"]) if r["status"] == "bought" else 0.0


def paired(vote: pd.DataFrame, main: pd.DataFrame) -> pd.DataFrame:
    """兩版同一天各一列。任何一版漏記的那天兩版都不算；有一版還沒賣完，就只算到它前一天。"""
    m = vote.merge(main, on="date", suffixes=("_v", "_m")).sort_values("date")
    open_ = m[((m["status_v"] == "bought") & m["sell_date_v"].isna()) | ((m["status_m"] == "bought") & m["sell_date_m"].isna())]["date"]
    if len(open_):
        m = m[m["date"] < min(open_)]
    m = m[(m["status_v"] != "missed") & (m["status_m"] != "missed")]
    side = lambda x: [day_return({"status": s, "net": n}) for s, n in zip(m[f"status_{x}"], m[f"net_{x}"])]  # noqa: E731
    got = lambda x: [s if t == "bought" else None for s, t in zip(m[f"stock_id_{x}"], m[f"status_{x}"])]  # noqa: E731
    sold = [s if t == "bought" else d for s, t, d in zip(m["sell_date_m"], m["status_m"], m["date"])]
    return pd.DataFrame({"date": m["date"].tolist(), "vote": np.array(side("v"), float), "main": np.array(side("m"), float),
                         "vote_id": pd.Series(got("v"), dtype=object), "main_id": pd.Series(got("m"), dtype=object), "sold": sold})


def compare(rule: dict, start: str, today: str, p: pd.DataFrame) -> dict:
    """照登記的標準比：每天的差（投票版 − 上線版）平均夠不夠明顯。state：running／vote／main／same（分不出來）。"""
    n = len(p)
    if today < book.add_months(start, rule["months"]):
        return {"state": "running"}
    if n < rule["min_days"]:
        return {"state": "same" if today >= book.add_months(start, rule["max_months"]) else "running"}
    t = book.nw_t(p["vote"] - p["main"])
    if t is None or abs(t) < rule["t"]:
        return {"state": "same", "t": t}
    return {"state": "vote" if t > 0 else "main", "t": t}
