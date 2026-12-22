"""第四批（2026-12-22 晚）：
- T3 參數網格（跌幅門檻 × 收復均線），看是不是一片平原
- U6 把 T3 的想法搬到美股（QQQ/SPY 1999 起），當獨立驗證
- U5 QQQ 200MA 空手時改抱 IEF/GLD/現金裡 3 個月動能最強的
- T7 台股規則＋美股規則各半（不含匯率）
用法：python -I research_new/bt_batch4.py <repo_root> <etf.csv.gz> <out.json>"""
import json
import sys

import numpy as np
import pandas as pd

exec(open(__file__.replace("bt_batch4.py", "bt.py"), encoding="utf-8").read().split("R = {}")[0])
OUTF = sys.argv[3]
R = {}
fmt = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}" if x else "-"


def hyst200(px, band):
    m = ma(px, 200)
    st, cur = [], False
    for v, mm in zip(px, m):
        if np.isnan(mm):
            st.append(False); continue
        if not cur and v > mm * (1 + band): cur = True
        elif cur and v < mm * (1 - band): cur = False
        st.append(cur)
    return pd.Series(st, index=px.index)


def early(px, base, dd, n):
    """跌超過 dd 後站回 n 日線 -> 提早進場；base 接手或跌破 n 日線就退。"""
    hi = px.rolling(250, min_periods=120).max()
    mn = ma(px, n)
    st, armed, on_ = [], False, False
    for v, h, m, b in zip(px, hi, mn, base):
        if v <= h * (1 - dd):
            armed = True
        if b:
            armed, on_ = False, False
        elif on_ and v < m:
            on_ = False
        elif armed and v > m:
            on_, armed = True, False
        st.append(on_)
    return pd.Series(st, index=px.index)


def us_known_before(tw_idx, s):
    """美股某天收盤，在台股下一個交易日開盤前已知：取嚴格早於台股日期的最後一筆。"""
    s = s.sort_index()
    pos = s.index.searchsorted(tw_idx, side="left") - 1
    vals = np.where(pos >= 0, s.values[np.clip(pos, 0, None)], np.nan)
    return pd.Series(vals, index=tw_idx)



nxt = lambda s: s.shift(1).fillna(False).astype(bool)

# ---------- 台股 ----------
tw = tw_prices()
us = us_prices()
idx = tw["0050"].index.intersection(tw["00631L"].index)
TWS = {k: tw[k] for k in ("0050", "00631L")}
tx = tw["TAIEX"].close.reindex(idx)
site = hyst200(tx, 0.02)


def tw_w(flag):
    f = flag.reindex(idx).fillna(False).astype(bool)
    return pd.DataFrame({"0050": (~f).astype(float), "00631L": f.astype(float)}, index=idx)


R["TW 0050 一直抱"] = run(pd.DataFrame({"0050": 1.0, "00631L": 0.0}, index=idx), TWS, TW_BUY, TW_SELL), "2016"
R["TW 現行"] = run(tw_w(nxt(site)), TWS, TW_BUY, TW_SELL), "2016"
grid_tw = {}
for dd in (0.10, 0.15, 0.20, 0.25):
    for n in (20, 50, 100):
        r, k = run(tw_w(nxt(site) | nxt(early(tx, site, dd, n))), TWS, TW_BUY, TW_SELL)
        sp = split(r, start="2016-01-01")
        grid_tw[f"dd{int(dd*100)}_ma{n}"] = {"trades": int(k), **sp}

# ---------- 美股 ----------
q = us["QQQ"]
for sym, start in (("QQQ", "1999-03-10"), ("SPY", "1993-02-01")):
    ui = us[sym].index[us[sym].index >= start]
    pc = us[sym].close.reindex(ui)
    base = pc > ma(pc, 200)
    P = {sym: us[sym]}
    w = lambda f: pd.DataFrame({sym: f.astype(float)}, index=ui)
    R[f"US {sym} 一直抱"] = run(w(pd.Series(True, index=ui)), P, US_SIDE, US_SIDE), "2001"
    R[f"US {sym} 200MA"] = run(w(nxt(base)), P, US_SIDE, US_SIDE), "2001"
    for dd in (0.15, 0.20, 0.25):
        for n in (20, 50, 100):
            R[f"U6 {sym} 跌{int(dd*100)}%收復{n}MA提早進"] = run(w(nxt(base) | nxt(early(pc, base, dd, n))), P, US_SIDE, US_SIDE), "2001"

# U5 QQQ 200MA 空手時抱 IEF / GLD / 現金 中 3 個月報酬最高（月底決定）
ui = q.index[q.index >= "2005-01-03"]
qc = q.close.reindex(ui)
qon = nxt(qc > ma(qc, 200))
alts = ["IEF", "GLD", "SHY"]
m3 = pd.DataFrame({a: us[a].close.reindex(ui) / us[a].close.reindex(ui).shift(63) - 1 for a in alts})
me = tom_flag(ui, 1, 0)
pick, cur = [], "SHY"
for d in ui:
    if me[d] and m3.loc[d].notna().all():
        cur = m3.loc[d].idxmax()
        if m3.loc[d, cur] < 0:
            cur = "SHY"
    pick.append(cur)
pick = pd.Series(pick, index=ui).shift(1).fillna("SHY")
W = pd.DataFrame(0.0, index=ui, columns=["QQQ"] + alts)
W["QQQ"] = qon.astype(float)
for a in alts:
    W[a] = ((~qon) & (pick == a)).astype(float)
PX = {s: us[s] for s in ["QQQ"] + alts}
R["U5 QQQ200MA 空手時抱債/金動能"] = run(W, PX, US_SIDE, US_SIDE), "2006"
R["U5 基準 QQQ200MA（同期）"] = run(W[["QQQ"]].assign(), {"QQQ": us["QQQ"]}, US_SIDE, US_SIDE), "2006"
R["U5 基準 QQQ一直抱（同期）"] = run(pd.DataFrame({"QQQ": 1.0}, index=ui), {"QQQ": us["QQQ"]}, US_SIDE, US_SIDE), "2006"

# T7 台股現行＋美股 QQQ200MA 各半，每月初再平衡（台股日曆；QQQ 用前一個美股收盤，無匯率）
qq_tw = pd.DataFrame({"close": us_known_before(idx, us["QQQ"].close)}, index=idx)
qq_tw["open"] = qq_tw["close"].shift(1)
qma = us_known_before(idx, ma(us["QQQ"].close, 200))
q_on = (qq_tw.close > qma)  # 這個 QQQ 袖子沒有盤中，報酬全落在「當天」，所以權重要再晚一天（12/22 修正前視錯誤）
P7 = {"0050": tw["0050"], "00631L": tw["00631L"], "QQQ": qq_tw}
tw_part = tw_w(nxt(site))
W7 = pd.DataFrame({"0050": 0.5 * tw_part["0050"], "00631L": 0.5 * tw_part["00631L"],
                   "QQQ": 0.5 * q_on.shift(1).fillna(False).astype(float)}, index=idx)
R["T7 台股現行＋美股200MA 各半"] = run(W7, P7, TW_BUY, TW_SELL), "2016"
W7b = W7.copy(); W7b["QQQ"] = 0.5
R["T7b 台股現行＋QQQ一直抱 各半"] = run(W7b, P7, TW_BUY, TW_SELL), "2016"
R["T7c 0050＋QQQ 各半一直抱"] = run(pd.DataFrame({"0050": 0.5, "00631L": 0.0, "QQQ": 0.5}, index=idx), P7, TW_BUY, TW_SELL), "2016"

out = {k: {"trades": int(n), **split(r, start=f"{st}-01-01")} for k, ((r, n), st) in R.items()}
out["T3 網格（台股）"] = grid_tw
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    if k.startswith("T3 網格"):
        for g, x in v.items():
            print(f"T3 {g:<10} n={x['trades']:>3} ALL {fmt(x['all'])} IS {fmt(x['is'])} OOS {fmt(x['oos'])}")
    else:
        print(f"{k:<28} n={v['trades']:>4} ALL {fmt(v['all'])} IS {fmt(v['is'])} OOS {fmt(v['oos'])}")
