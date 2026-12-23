"""第 1 批補充：第 1 批看起來有用的幾個，換鄰近參數和更長的指數歷史，看是不是剛好挑到。
用法：python -I research_traders/batch1b.py <repo_root> <etf.csv.gz> <rates.csv.gz> <out.json>
長歷史用 ^GSPC、^NDX 價格指數（1994 起，不含股利，抱著和策略都一樣不含，空手賺國庫券會讓策略略占便宜）。
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch1 as B  # noqa: E402  （會先跑一次第 1 批，輸出到同一個 out 參數；下面覆寫）
from engine import evaluate, latch, sma  # noqa: E402

US, RF, TW, TWX = B.US, B.RF, B.TW, B.TWX
OUT = sys.argv[4]
res = {}


def put(k, ev):
    res[k] = ev


def ev_us(sym, f, start="2001-01-01", ex="open"):
    return evaluate(pd.DataFrame({sym: f.astype(float)}), US, start, exec_=ex, rf=RF)[0]


for sym, start in (("SPY", "2001-01-01"), ("QQQ", "2001-01-01"), ("^GSPC", "1995-01-01"), ("^NDX", "1995-01-01")):
    d = US[sym].dropna()
    one = pd.Series(True, index=d.index)
    put(f"{sym} 抱著 {start[:4]}", ev_us(sym, one, start))
    put(f"{sym} 200MA {start[:4]}", ev_us(sym, B.s_ma(d), start))
    for n in (8, 10, 12):  # T02
        me = B.month_end(d.index)
        mc = d.close[me]
        f = B.monthly_hold((mc > mc.rolling(n).mean()).reindex(d.index), d.index)
        put(f"{sym} T02 Faber {n} 月 {start[:4]}", ev_us(sym, f, start))
    put(f"{sym} T03 交叉50/200 {start[:4]}", ev_us(sym, B.s_cross(d), start))
    for n in (20, 30, 40):  # T04
        last = d.index.to_series().groupby(d.index.to_period("W-FRI")).transform("max") == d.index.to_series()
        wc = d.close[last]
        m = wc.rolling(n).mean()
        st = latch((wc > m) & (m > m.shift(1)), wc < m).reindex(d.index)
        f = st.where(last).ffill().fillna(False).astype(bool)
        put(f"{sym} T04 Weinstein {n} 週 {start[:4]}", ev_us(sym, f, start))
    for tgt in (0.10, 0.15, 0.20, 0.25, 0.30):  # V01
        put(f"{sym} V01 目標 {int(tgt*100)}% {start[:4]}",
            evaluate(pd.DataFrame({sym: B.w_voltarget(d, tgt)}), US, start, rf=RF)[0])
    put(f"{sym} S08 避開 9 月 {start[:4]}", ev_us(sym, B.s_nosept(d), start, "close"))
    put(f"{sym} 抱著（收盤成交對照） {start[:4]}", ev_us(sym, one, start, "close"))

# V01 台股鄰近目標
idx = B.idx
for tgt in (0.10, 0.15, 0.20, 0.25):
    put(f"TW 0050 V01 目標 {int(tgt*100)}%",
        evaluate(pd.DataFrame({"0050": B.w_voltarget(TW['0050'].reindex(idx), tgt)}), TWX, "2016-01-01", B.TW_BUY, B.TW_SELL)[0])

# T14 帶寬網格（訊號 QQQ → TQQQ）
c = US["QQQ"].close
m = sma(c, 200)
for up in (0.0, 0.02, 0.03, 0.05, 0.07):
    for dn in (0.0, 0.01, 0.03, 0.05):
        f = latch(c > m * (1 + up), c < m * (1 - dn)).reindex(B.LEV["TQQQ"].index).fillna(False)
        put(f"T14 QQQ +{int(up*100)}/-{int(dn*100)} → TQQQ",
            evaluate(pd.DataFrame({"TQQQ": f.astype(float)}), B.LEV, "2001-01-01", rf=RF)[0])
        f2 = f.reindex(B.LEV["QLD"].index).fillna(False)
        put(f"T14 QQQ +{int(up*100)}/-{int(dn*100)} → QLD",
            evaluate(pd.DataFrame({"QLD": f2.astype(float)}), B.LEV, "2001-01-01", rf=RF)[0])


# T14 延伸：同樣的不對稱帶寬，套在 QQQ 本身（不加槓桿）和台股（正二/0050）
for up in (0.0, 0.02, 0.03, 0.05):
    for dn in (0.0, 0.01, 0.02, 0.03):
        f = latch(c > m * (1 + up), c < m * (1 - dn))
        put(f"T14x QQQ +{int(up*100)}/-{int(dn*100)} QQQ或現金", ev_us("QQQ", f))
        tx = B.TAIEX.reindex(idx).close
        mt = sma(tx, 200)
        ft = latch(tx > mt * (1 + up), tx < mt * (1 - dn))
        w = pd.DataFrame({"00631L": ft.astype(float), "0050": (~ft).astype(float)})
        put(f"T14x TW +{int(up*100)}/-{int(dn*100)} 正二或0050",
            evaluate(w, TWX, "2016-01-01", B.TW_BUY, B.TW_SELL)[0])

# S08 九月：每年 9 月報酬和其他月份平均比較（t 值）
import numpy as np  # noqa: E402
for sym in ("SPY", "^GSPC", "QQQ", "^NDX"):
    cl = US[sym].close.dropna()
    mr = cl.resample("ME").last().pct_change().dropna()
    mr = mr[mr.index >= "1994-01-01"]
    sep, oth = mr[mr.index.month == 9], mr[mr.index.month != 9]
    t = (sep.mean() - oth.mean()) / np.sqrt(sep.var() / len(sep) + oth.var() / len(oth))
    res[f"S08 {sym} 9月統計"] = {"n_sep": len(sep), "sep_mean_pct": round(sep.mean() * 100, 2),
                               "other_mean_pct": round(oth.mean() * 100, 2), "t": round(t, 2),
                               "sep_up_ratio": round((sep > 0).mean(), 2)}
cl = B.TAIEX.close
mr = cl.resample("ME").last().pct_change().dropna()
sep, oth = mr[mr.index.month == 9], mr[mr.index.month != 9]
res["S08 TAIEX 9月統計"] = {"n_sep": len(sep), "sep_mean_pct": round(sep.mean() * 100, 2),
                          "other_mean_pct": round(oth.mean() * 100, 2)}

json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1)
for k, e in res.items():
    print(f"{k:<34} {B.fmt(e) if 'all' in e else e}")
