"""分鐘資料共用：把 Yahoo 60 分 K 對到 lib 的日 K 列（規則見 RULES_minute.md）。只讀 2025 年以前。"""
import os
import sqlite3
import sys

import numpy as np
import pandas as pd

from lib import EPS, tick

HS = (9, 10, 11, 12, 13)


def bars60(db, lo, hi):
    """回傳逐日表 Y（每列一檔一天）：BO/BH/BL/BC/BV（n×5，已縮放成日 K 價位）、日 K 的 O/H/L/C/V、ok（通過比對）、qc 統計。"""
    z = np.load(os.path.join(os.environ["EXTRA"], "yf_60m.npz"))
    y = pd.DataFrame({{"h": "h_"}.get(k, k): z[k] for k in z.files})
    y = y[(y.ymd >= lo) & (y.ymd < hi) & (y.hm >= 900) & (y.hm < 1325)]
    y["h"] = y.hm // 100 - 9
    y["key"] = y.sid.astype(np.int64) * 100000000 + y.ymd
    y = y.drop_duplicates(["key", "h"])
    ky, row = np.unique(y.key.values, return_inverse=True)
    A = {}
    for a, b in (("BO", "o"), ("BH", "h_"), ("BL", "l"), ("BC", "c"), ("BV", "v")):
        m = np.full((len(ky), 5), np.nan)
        m[row, y.h.values] = y[b].values
        A[a] = m
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    d2 = lambda k: f"{k//10000}-{k//100%100:02d}-{k%100:02d}"  # noqa: E731
    p = pd.read_sql("SELECT stock_id, date, open, high, low, close, volume, turnover FROM prices WHERE date>=? AND date<?", con, params=(d2(lo), d2(hi)))
    con.close()
    p = p[p.stock_id.str.fullmatch(r"[1-9]\d{3}") & (p.open > 0) & (p.close > 0)]
    p["key"] = p.stock_id.astype(np.int64) * 100000000 + p.date.str.replace("-", "").astype(np.int64)
    p = p.set_index("key").reindex(ky)
    O, H, L, C, V = (p[k].values.astype(float) for k in ("open", "high", "low", "close", "volume"))
    fo = np.full(len(ky), np.nan)
    for h in range(4, -1, -1):
        fo = np.where(np.isfinite(A["BO"][:, h]), A["BO"][:, h], fo)
    k = O / fo
    sc = np.abs(k - 1) > .003
    for a in ("BO", "BH", "BL", "BC"):
        x = np.where(sc[:, None], A[a] * k[:, None], A[a])
        t = tick(np.nan_to_num(x, nan=1.0))
        A[a] = np.where(sc[:, None], np.round(np.round(x / t) * t, 2), np.round(x, 2))
    A["BV"] = np.nan_to_num(A["BV"]) / np.where(sc, k, 1)[:, None]
    yh, yl = np.nanmax(A["BH"], 1), np.nanmin(A["BL"], 1)
    has = np.isfinite(O)
    t13 = np.isfinite(A["BC"][:, 4])
    good = (yh <= H * 1.002) & (yh >= H * .97) & (yl >= L * .998) & (yl <= L * 1.03)
    ok = has & t13 & good
    # 補中間缺的小時（前一根收盤）
    for h in range(1, 5):
        pc = A["BC"][:, h - 1]
        for a in ("BO", "BH", "BL", "BC"):
            A[a][:, h] = np.where(np.isfinite(A[a][:, h]), A[a][:, h], pc)
    qc = {"stock_days": int(len(ky)), "no_daily_row_pct": round(100 * float((~has).mean()), 2), "scaled_pct": round(100 * float(sc[has].mean()), 2),
          "no_13h_bar_pct": round(100 * float((~t13[has]).mean()), 2), "hl_mismatch_pct": round(100 * float((~good[has & t13]).mean()), 2), "ok_pct": round(100 * float(ok[has].mean()), 2),
          "missing_mid_bar_pct": round(100 * float((y.groupby("key").size() < 5).mean()), 2)}
    Y = {**A, "key": ky, "sid": ky // 100000000, "ymd": ky % 100000000, "O": O, "H": H, "L": L, "C": C, "V": V, "TV": p.turnover.values.astype(float), "ok": ok, "scaled": sc, "qc": qc}
    return Y


def add_trailing(Y):
    """前 20 天的量校正（不含今天）。Yahoo 的 9 點那根有三分之二的量是 0，所以一律只用 10:00 以後的量。"""
    Y["BV"][:, 0] = 0
    cv = np.cumsum(Y["BV"], 1)
    s = pd.Series(Y["sid"])
    Y["CV"] = np.c_[np.zeros(len(cv)), cv]                       # CV[:,j]＝第 j 根開始前的累計量；CV[:,5]＝到 13:24
    x = pd.Series(np.where((cv[:, 4] > 0) & Y["ok"], Y["V"] / np.where(cv[:, 4] > 0, cv[:, 4], 1), np.nan))
    Y["cal"] = x.groupby(s).transform(lambda q: q.shift(1).rolling(20, min_periods=5).median()).values
    Y["CVm"] = np.c_[[pd.Series(np.where(Y["ok"], Y["CV"][:, j], np.nan)).groupby(s).transform(lambda q: q.shift(1).rolling(20, min_periods=5).mean()).values for j in range(6)]].T
    tp = (Y["BH"] + Y["BL"] + Y["BC"]) / 3
    w = np.nansum(tp * Y["BV"], 1) / np.where(cv[:, 4] > 0, cv[:, 4], np.nan)
    Y["estTV"] = cv[:, 4] * Y["cal"] * w                          # 13:24 時估的全天成交金額
    return Y


def find(Y, key):
    i = np.searchsorted(Y["key"], key)
    i = np.minimum(i, len(Y["key"]) - 1)
    return np.where(Y["key"][i] == key, i, -1)


def tcl(g, di):
    """交易平均、以日分群的 t。"""
    g = np.asarray(g, float)
    if len(g) < 20 or len(np.unique(di)) < 10:
        return None
    e = g - g.mean()
    s = np.bincount(di - di.min(), weights=e)
    v = float((s ** 2).sum())
    return round(float(g.mean() * len(g) / np.sqrt(v)), 2) if v > 0 else None
