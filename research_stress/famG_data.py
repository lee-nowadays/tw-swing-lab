"""G 族：把美股個股日 K 整理成 twswing 的 Panel，存快取（只放 scratch，不進 repo）。

清理規則都在看任何策略結果之前定好：
1. 拿掉不是個股的重用代號（SDS、FB、SUB、NSI、ACV：現在是 ETF 或基金）和同公司另一類股（GOOG、FOX、NWS、UA），免得同一家佔兩格。
2. 只留 ^GSPC 有資料的日子；沒有成交量的日子價格留空（跟 build_panel 一樣）。
3. 還原 = 四個價格 × adj_close/close；成交值 = close × volume（兩者都是分割後口徑）。
4. 還原係數一天跳超過 10%、而且當天還原報酬也超過 ±10%：分拆還原錯誤（DHR 2016、XRX 2017、JCI 2007、EXPE 2011…），
   改成當天「開盤 = 前一天收盤」，以前的價格整段等比例調整。
5. open ≤ 0 用收盤代替；high/low 至少包住 open、close。
"""
import glob
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stresslib as S  # noqa: E402
from twswing.analysis.panel import Panel  # noqa: E402

SCR = "/home/claude/scratch/famG"
CACHE = f"{SCR}/panel.pkl"
NOT_STOCK = ["SDS", "FB", "SUB", "NSI", "ACV"]
DUP_CLASS = ["GOOG", "FOX", "NWS", "UA"]


def load_long():
    d = pd.concat([pd.read_csv(f, keep_default_na=False, na_values=[""])
                   for f in sorted(glob.glob(str(S.DATA / "stocks" / "stocks_0*.csv.gz")))], ignore_index=True)
    return d[~d["ticker"].isin(NOT_STOCK + DUP_CLASS)]


def build():
    d = load_long()
    info = {"tickers_raw": int(d["ticker"].nunique()) + len(NOT_STOCK) + len(DUP_CLASS)}
    d.loc[~(d["open"] > 0), "open"] = d["close"]
    d["high"] = d[["open", "high", "close"]].max(axis=1)
    d["low"] = d[["open", "low", "close"]].min(axis=1)
    d = d[d["volume"] > 0].sort_values(["ticker", "date"]).reset_index(drop=True)
    d["f"] = d["adj_close"] / d["close"]
    g = d.groupby("ticker")
    fs = d["f"] / g["f"].shift(1) - 1
    prev = g["adj_close"].shift(1)
    ret = d["adj_close"] / prev - 1
    bad = (fs.abs() > 0.10) & (ret.abs() > 0.10)
    fixes = []
    # k = 之前價格要乘的數，使 當天還原開盤 / 前一天還原收盤 = 1
    mult = np.ones(len(d))
    for i in np.flatnonzero(bad.to_numpy()):
        k = d.at[i, "open"] * d.at[i, "f"] / prev[i]
        same = (d["ticker"].to_numpy() == d.at[i, "ticker"]) & (np.arange(len(d)) < i)
        mult[same] *= k
        fixes.append([d.at[i, "date"], d.at[i, "ticker"], round(float(ret[i]), 3), round(float(d.at[i, "close"] / d.at[i, "open"] - 1), 3)])
    d["f"] *= mult
    dates = pd.Index(S.us_asset("^GSPC").index, name="date")
    dates = dates[(dates >= "1998-01-02")]
    d = d[d["date"].isin(set(dates))]
    def wide(v):
        return pd.DataFrame({"date": d["date"], "t": d["ticker"], "v": v}).pivot(index="date", columns="t", values="v").reindex(dates).astype(float)
    w = {c: wide(d[c] * d["f"]) for c in ["open", "high", "low", "close"]}
    raw, vol, to = wide(d["close"]), wide(d["volume"]).fillna(0), wide(d["close"] * d["volume"]).fillna(0)
    common = sorted(w["close"].columns)
    for name, ticker in (("TAIEX", "^GSPC"),):
        a = S.us_asset(ticker).reindex(dates)
        for c in w:
            w[c][name] = a["close"] if c != "open" else a["open"]
        raw[name] = a["raw_close"]; vol[name] = 0.0; to[name] = 0.0
    p = Panel(dates=dates, open=w["open"], high=w["high"], low=w["low"], close=w["close"], raw_close=raw,
              volume=vol, turnover=to, common=common)
    info.update(tickers_used=len(common), dates=[dates[0], dates[-1], len(dates)], spin_fixes=fixes,
                short_lt_300d=int((w["close"].notna().sum() < 300).sum()))
    pd.to_pickle((p, info), CACHE)
    return p, info


def panel():
    if not os.path.exists(CACHE):
        build()
    return pd.read_pickle(CACHE)


if __name__ == "__main__":
    os.makedirs(SCR, exist_ok=True)
    p, info = build()
    print(info)
