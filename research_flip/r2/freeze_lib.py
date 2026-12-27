"""freeze_1、recon_* 共用：select_1 的 B 組資料和 S 目標訓練（參數照抄），匯出成純 numpy 陣列，拿網站分支的程式。"""
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile

import numpy as np
import pandas as pd

US5 = ["us_prev_TSM", "us_prev_^GSPC", "us_prev_^IXIC", "us_prev_^SOX", "us_prev_^VIX"]
BRANCH = "feature/overnight-paper"


def prepare(root):
    """跑 select_1 到訓練之前：資料、特徵、raw、ok、um、HP、zs。美股欄位固定用當時選到的 5 個。"""
    src = open(root + "/research_flip/r2/select_1.py", encoding="utf-8").read()
    src = src[:src.index('for nm, f, m in (("A", fA, MA)')]
    a = 'us = sorted(k for k in M if k.startswith("us_prev_") and np.isfinite(M[k]).mean() > .9)'
    assert src.count(a) == 1
    g = {"__name__": "select_front", "US_": US5}
    exec(compile(src.replace(a, "us = list(US_)"), "select_1_front", "exec"), g)
    assert not g["X"]["locked"]
    return g


def train(g):
    """用全部有結果的列訓練一次（和 select_1 每年那次一樣，只差沒有截止年）。"""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    fB, MB, ok, raw, um, di, dt, T = (g[k] for k in ("fB", "MB", "ok", "raw", "um", "di", "dt", "T"))
    Z = g["mat"](fB, MB)
    G = np.column_stack(list(MB.values())).astype(float)
    G[~np.isfinite(G)] = np.nan
    e = raw[ok] - um[di[ok]]
    tree = HistGradientBoostingRegressor(**g["HP"]).fit(Z[ok], np.clip(e, *np.quantile(e, [.005, .995])))
    d = np.where(np.isfinite(um) & (dt >= "2015-07-01"))[0]
    mu, sd = np.nanmean(G[d], 0), np.nanstd(G[d], 0)
    sd[~(sd > 0)] = 1
    a = np.nan_to_num(np.clip((G[d] - mu) / sd, -4, 4))
    assert np.array_equal(a, g["zs"](G[d], G[d])[0])
    ridge = Ridge(alpha=100.).fit(a, np.clip(um[d], *np.quantile(um[d], [.005, .995])))
    return {"tree": tree, "ridge": ridge, "mu": mu, "sd": sd, "Z": Z, "G": G, "days": d}


def export(g, m):
    import sklearn
    nodes, roots, n = [], [], 0
    for it in m["tree"]._predictors:
        assert len(it) == 1
        a = it[0].nodes
        assert not a["is_categorical"].any()
        nodes.append((a, n))
        roots.append(n)
        n += len(a)
    cat = lambda f, off=False: np.concatenate([a[f].astype(np.int64) + o if off else a[f] for a, o in nodes])  # noqa: E731
    leaf = cat("is_leaf").astype(bool)
    dt, di, ok = g["dt"], g["di"], g["ok"]
    meta = {"what": "隔日沖 B 組特徵、S 目標：樹＋每日 Ridge", "source": "research_flip/r2/freeze_1.py", "rows": int(ok.sum()), "days": len(m["days"]),
            "trained_from": str(dt[di[ok].min()].date()), "trained_to": str(dt[di[ok].max()].date()), "data_to": str(dt[-1].date()), "tree_params": g["HP"],
            "ridge_alpha": 100, "clip_target": [.005, .995], "sklearn": sklearn.__version__}
    return {"roots": np.array(roots, np.int32), "feature": cat("feature_idx").astype(np.int16), "threshold": np.where(leaf, 0., cat("num_threshold").astype(float)), "missing_left": cat("missing_go_to_left").astype(bool),
            "left": np.where(leaf, 0, cat("left", True)).astype(np.int32), "right": np.where(leaf, 0, cat("right", True)).astype(np.int32), "is_leaf": leaf, "value": cat("value").astype(float),
            "baseline": np.array(float(np.ravel(m["tree"]._baseline_prediction)[0])), "x_names": np.array(list(g["fB"]) + list(g["MB"])), "g_names": np.array(list(g["MB"])),
            "mu": m["mu"], "sd": m["sd"], "coef": m["ridge"].coef_.astype(float), "intercept": np.array(float(m["ridge"].intercept_)), "meta": np.array(json.dumps(meta, ensure_ascii=False))}


def site():
    """把網站分支的 src、config 拿下來放進 sys.path（公開 repo，只讀）。本機測試用環境變數 SITE_DIR。"""
    d = os.environ.get("SITE_DIR")
    if not d:
        d = tempfile.mkdtemp()
        subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", BRANCH], check=True)
        tar = subprocess.run(["git", "archive", "FETCH_HEAD", "src/twswing", "config"], check=True, stdout=subprocess.PIPE).stdout
        tarfile.open(fileobj=io.BytesIO(tar)).extractall(d, filter="data")
    sys.path.insert(0, d + "/src")
    return d


def check(path, g, m, rows=200000):
    """匯出檔用網站的 model.py 算，和 sklearn 差多少（最近 rows 列）。"""
    site()
    from twswing.overnight.model import Model
    M = Model.load(path)
    k = slice(max(len(m["Z"]) - rows, 0), None)
    t = np.abs(M.tree(m["Z"][k]) - m["tree"].predict(m["Z"][k])).max()
    a = np.nan_to_num(np.clip((m["G"] - m["mu"]) / m["sd"], -4, 4))[-1500:]
    r = np.abs(np.array([M.market(x) for x in m["G"][-1500:]]) - m["ridge"].predict(a)).max()
    return {"tree_max_diff": float(t), "ridge_max_diff": float(r), "rows": int(len(m["Z"][k]))}
