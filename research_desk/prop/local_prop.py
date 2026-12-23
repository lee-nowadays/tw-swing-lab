"""自營部交易台：本機可測的 ETF／指數層級策略（SPEC §2：L1～L4）＋基準。

用法：python -I research_desk/prop/local_prop.py <repo_root> <out.json>
規則、參數都在 SPEC.md 先寫好；這裡只照做，格子全部輸出。
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(sys.argv[1]).resolve()
OUT = sys.argv[2]
sys.path.insert(0, str(REPO / "research_traders"))
sys.path.insert(0, str(REPO / "research_desk" / "prop"))
from engine import latch, load_tw, sma  # noqa: E402
import deskrisk as dk  # noqa: E402

TW = load_tw(str(REPO))
raw = pd.read_csv(REPO / "data/market/prices.csv", parse_dates=["date"])
idx = TW["0050"].index.intersection(TW["00631L"].index).intersection(TW["TAIEX"].index)
idx = idx[idx >= "2015-01-01"]
SY = ["0050", "00631L"]
O = np.column_stack([TW[s].open.reindex(idx).values for s in SY])
C = np.column_stack([TW[s].close.reindex(idx).values for s in SY])
TV = raw.pivot(index="date", columns="stock_id", values="turnover").reindex(idx)
ADV = TV[SY].rolling(20, min_periods=10).mean().values
KINDS = ["etf", "etf"]
T = len(idx)
taiex = TW["TAIEX"].close.reindex(idx)


def blank():
    return np.full((T, 2), np.nan)


def ev(OT, CT=None, risk=True):
    s, res = dk.evaluate(idx, O, C, OT, CT, kinds=KINDS, adv=ADV, risk=risk)
    return s, res


OUTD = {"meta": {"first": str(idx[0].date()), "last": str(idx[-1].date()), "start": "2016-01-01",
                 "oos": "2022-01-01", "book_ntd": dk.RISK["book"], "risk": dk.RISK}}
R = {}

# ---------------- 基準 ----------------
OT = blank()
OT[:, 0] = 1.0
OT[:, 1] = 0.0
R["BASE 0050 抱著（不套風控）"] = ev(OT, risk=False)[0]
R["BASE 0050 抱著（套交易台風控）"] = ev(OT)[0]
site = latch(taiex > sma(taiex, 200) * 1.02, taiex < sma(taiex, 200) * 0.98)
st = site.shift(1).fillna(False).astype(bool).values       # t−1 收盤決定 → t 開盤
OT = blank()
OT[:, 1] = st.astype(float)
OT[:, 0] = (~st).astype(float)
R["BASE 網站規則 200MA±2% 00631L/0050（不套風控）"] = ev(OT, risk=False)[0]
R["BASE 網站規則（套交易台風控）"] = ev(OT)[0]

# ---------------- L1 ADR／費半 夜間訊號 → 0050 當沖 ----------------
us = pd.read_csv(REPO / "data/market/us_prices.csv", parse_dates=["date"])
o_ret = C[:, 0] / O[:, 0] - 1     # 0050 開盤→收盤


def us_signal(sym):
    u = us[us.stock_id == sym].set_index("date").adj_close.sort_index()
    ud = u.index.values
    k = np.searchsorted(ud, idx.values, side="left") - 1          # 美國日期 < t 的最後一筆
    kp = np.r_[-1, k[:-1]]                                          # 前一個台股交易日能看到的最後一筆
    p = u.values
    s = np.where((k >= 0) & (kp >= 0), p[np.clip(k, 0, None)] / p[np.clip(kp, 0, None)] - 1, np.nan)
    s[k == kp] = 0.0
    return s


DIAG = {}
for sym, nm in (("TSM", "TSM ADR"), ("^SOX", "費半")):
    s = us_signal(sym)
    for th in (0.010, 0.015, 0.020):
        win = idx >= dk.START
        up, dn = (s >= th) & win, (s <= -th) & win
        DIAG[f"L1 {nm} {th*100:.1f}%"] = {
            "n_up": int(up.sum()), "mean_open_to_close_after_up_pct": round(float(np.nanmean(o_ret[up])) * 100, 3),
            "hit_up_pct": round(float((o_ret[up] > 0).mean()) * 100, 1),
            "n_down": int(dn.sum()), "mean_open_to_close_after_down_pct": round(float(np.nanmean(o_ret[dn])) * 100, 3),
            "hit_down_pct": round(float((o_ret[dn] < 0).mean()) * 100, 1),
            "mean_gap_after_up_pct": round(float(np.nanmean((O[:, 0] / np.r_[np.nan, C[:-1, 0]] - 1)[up])) * 100, 3),
            "mean_gap_after_down_pct": round(float(np.nanmean((O[:, 0] / np.r_[np.nan, C[:-1, 0]] - 1)[dn])) * 100, 3)}
        for ls in (True, False):
            OT, CT = blank(), blank()
            OT[s >= th, 0] = 1.0
            if ls:
                OT[s <= -th, 0] = -1.0
            CT[:, 0] = 0.0
            main = (sym == "TSM" and th == 0.015 and ls)
            key = f"L1 {nm} ±{th*100:.1f}% {'多空' if ls else '只做多'}" + (" ★主" if main else "")
            R[key] = ev(OT, CT)[0]

# ---------------- L2 開盤跳空回補 ----------------
gap = O[:, 0] / np.r_[np.nan, C[:-1, 0]] - 1
for th in (0.005, 0.010, 0.015):
    for ls in (False, True):
        OT, CT = blank(), blank()
        OT[gap <= -th, 0] = 1.0
        if ls:
            OT[gap >= th, 0] = -1.0
        CT[:, 0] = 0.0
        main = th == 0.010 and not ls
        R[f"L2 跳空回補 {th*100:.1f}% {'多空' if ls else '只做多'}" + (" ★主" if main else "")] = ev(OT, CT)[0]
win = idx >= dk.START
for th in (0.005, 0.010, 0.015):
    dn, up = (gap <= -th) & win, (gap >= th) & win
    DIAG[f"L2 gap {th*100:.1f}%"] = {"n_gap_down": int(dn.sum()),
                                     "mean_open_to_close_after_gap_down_pct": round(float(np.nanmean(o_ret[dn])) * 100, 3),
                                     "n_gap_up": int(up.sum()),
                                     "mean_open_to_close_after_gap_up_pct": round(float(np.nanmean(o_ret[up])) * 100, 3)}

# ---------------- L3 台幣升值擇時 ----------------
fx = pd.read_csv(REPO / "research_new/data/usdtwd.csv", parse_dates=["observation_date"])
fx = pd.to_numeric(fx.set_index("observation_date").DEXTAUS, errors="coerce").dropna().sort_index()
for L in (10, 20, 40):
    ch = fx / fx.shift(L) - 1
    # 第 t 天收盤決策：只用日期 ≤ t−1 的觀測值
    known = pd.Series(ch.dropna().reindex(idx - pd.Timedelta(days=1), method="ffill").values, index=idx)
    for band in (0.0025, 0.005, 0.010):
        stt = latch(known <= -band, known >= band)
        hold = stt.shift(1).fillna(False).astype(bool).values
        OT = blank()
        OT[:, 0] = hold.astype(float)
        main = L == 20 and band == 0.005
        R[f"L3 台幣升值 {L}日 ±{band*100:.2f}%" + (" ★主" if main else "")] = ev(OT)[0]

# ---------------- L4 隔夜／日內 ----------------
OT, CT = blank(), blank()
OT[:, 0] = 0.0
CT[:, 0] = 1.0
R["L4a 每天收盤買、隔天開盤賣"] = ev(OT, CT)[0]
OT, CT = blank(), blank()
OT[:, 0] = 1.0
CT[:, 0] = 0.0
R["L4b 每天開盤買、收盤賣（當沖）"] = ev(OT, CT)[0]
on = O[1:, 0] / C[:-1, 0] - 1
intra = C[:, 0] / O[:, 0] - 1
w = idx[1:] >= dk.START
yrs = w.sum() / 252
DIAG["L4 零成本拆解"] = {"overnight_cagr_pct": round(float(np.prod(1 + on[w]) ** (1 / yrs) - 1) * 100, 2),
                       "intraday_cagr_pct": round(float(np.prod(1 + intra[1:][w]) ** (1 / yrs) - 1) * 100, 2),
                       "overnight_mean_bp": round(float(on[w].mean()) * 1e4, 2),
                       "intraday_mean_bp": round(float(intra[1:][w].mean()) * 1e4, 2),
                       "is_overnight_mean_bp": round(float(on[w & (idx[1:] < dk.OOS)].mean()) * 1e4, 2),
                       "oos_overnight_mean_bp": round(float(on[w & (idx[1:] >= dk.OOS)].mean()) * 1e4, 2),
                       "is_intraday_mean_bp": round(float(intra[1:][w & (idx[1:] < dk.OOS)].mean()) * 1e4, 2),
                       "oos_intraday_mean_bp": round(float(intra[1:][w & (idx[1:] >= dk.OOS)].mean()) * 1e4, 2)}

OUTD["results"] = R
OUTD["diagnostics"] = DIAG
json.dump(OUTD, open(OUT, "w"), ensure_ascii=False, indent=1)
for k, v in R.items():
    print(dk.fmt_row(k, v))
for k, v in DIAG.items():
    print(k, v)
