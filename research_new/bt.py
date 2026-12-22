"""新策略研究（2026-12-22）：參數事先固定，IS <=2021、OOS 2022 起。
用法：python -I research_new/bt.py <repo_root> <etf.csv.gz>
規則都在收盤（或美股收盤）決定，下一個可交易的開盤成交。
"""
import json
import sys

import numpy as np
import pandas as pd

REPO, ETF = sys.argv[1], sys.argv[2]

# ---------- 成本 ----------
TW_BUY = 0.001425 * 0.6 + 0.001      # 手續費 6 折 + 滑價
TW_SELL = 0.001425 * 0.6 + 0.001 + 0.001  # + ETF 證交稅 0.1%
US_SIDE = 0.0005 + 0.0005            # 5bp 手續費/價差 + 5bp 滑價


def tw_prices():
    p = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"])
    ca = pd.read_csv(f"{REPO}/data/market/corporate_actions.csv", parse_dates=["date"])
    out = {}
    for sid, d in p.groupby("stock_id"):
        d = d.set_index("date").sort_index()[["open", "close"]].astype(float)
        f = pd.Series(1.0, index=d.index)
        for _, r in ca[ca.stock_id == sid].iterrows():
            f[d.index < r.date] *= r.after_price / r.before_price
        out[sid] = d.mul(f, axis=0)
    return out


def us_prices():
    e = pd.read_csv(ETF, parse_dates=["date"])
    out = {}
    for t, d in e.groupby("ticker"):
        d = d.set_index("date").sort_index()
        k = (d.adj_close / d.close).fillna(1.0)
        out[t] = pd.DataFrame({"open": d.open * k, "close": d.adj_close, "raw": d.close})
    return out


def run(w, px, buy_cost, sell_cost):
    """w: DataFrame 目標權重（index=成交日，在該日開盤調到這個權重）。px: {sym: df(open, close)}。
    回傳日報酬序列。"""
    syms = list(w.columns)
    idx = w.index
    o = pd.DataFrame({s: px[s].open.reindex(idx) for s in syms})
    c = pd.DataFrame({s: px[s].close.reindex(idx) for s in syms})
    prev_c = c.shift(1)
    on = (o / prev_c - 1).fillna(0.0)        # 隔夜（用昨天持倉）
    intra = (c / o - 1).fillna(0.0)           # 盤中（用今天新持倉）
    held = w.shift(1).fillna(0.0)
    r = (held * on).sum(axis=1)
    # 開盤時持倉漂移後調整成 w
    dw = (w - held).fillna(0.0)
    cost = (dw.clip(lower=0) * buy_cost).sum(axis=1) + ((-dw).clip(lower=0) * sell_cost).sum(axis=1)
    r = (1 + r) * (1 + (w * intra).sum(axis=1)) - 1 - cost
    return r, (dw.abs().sum(axis=1) > 1e-9).sum()


def stats(r):
    r = r.dropna()
    if len(r) < 20:
        return None
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    cagr = eq.iloc[-1] ** (1 / yrs) - 1
    mdd = (eq / eq.cummax() - 1).min()
    vol = r.std() * np.sqrt(252)
    sh = r.mean() * 252 / vol if vol > 0 else 0
    return {"cagr": round(cagr * 100, 1), "mdd": round(mdd * 100, 1), "sharpe": round(sh, 2),
            "mar": round(cagr / -mdd, 2) if mdd < 0 else None}


def split(r, oos="2022-01-01", start=None):
    if start:
        r = r[r.index >= start]
    return {"all": stats(r), "is": stats(r[r.index < oos]), "oos": stats(r[r.index >= oos])}


def ma(s, n):
    return s.rolling(n).mean()


def rsi(s, n=2):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d).clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def tom_flag(idx, before=1, after=3):
    """月底最後 before 天 + 月初前 after 天（以交易日算）。"""
    s = pd.Series(idx, index=idx)
    ym = idx.to_period("M")
    rank_fwd = s.groupby(ym).cumcount()                       # 0 = 月初第一天
    rank_back = s.groupby(ym).cumcount(ascending=False)       # 0 = 月底最後一天
    return pd.Series((rank_fwd < after) | (rank_back < before), index=idx)


def shift_to_next_open(signal):
    """收盤知道的訊號 -> 下一個交易日開盤成交。"""
    return signal.shift(1)


R = {}
tw = tw_prices()
us = us_prices()
usx = pd.read_csv(f"{REPO}/data/market/us_prices.csv", parse_dates=["date"])
sox = usx[usx.stock_id == "^SOX"].set_index("date").close.sort_index()

idx = tw["0050"].index.intersection(tw["00631L"].index)
idx = idx[idx >= "2015-01-05"]
TWS = {k: tw[k] for k in ("0050", "00631L")}


def tw_w(lev_flag):
    """lev_flag（index=成交日）True -> 00631L 100%，否則 0050 100%。"""
    f = lev_flag.reindex(idx).fillna(False).astype(bool)
    return pd.DataFrame({"0050": (~f).astype(float), "00631L": f.astype(float)}, index=idx)


def us_known_before(tw_idx, s):
    """美股某天收盤，在台股下一個交易日開盤前已知：取嚴格早於台股日期的最後一筆。"""
    s = s.sort_index()
    pos = s.index.searchsorted(tw_idx, side="left") - 1
    vals = np.where(pos >= 0, s.values[np.clip(pos, 0, None)], np.nan)
    return pd.Series(vals, index=tw_idx)


START_TW = "2016-01-01"  # 留一年給 200MA 暖機

# 基準
hold0050 = pd.DataFrame({"0050": 1.0, "00631L": 0.0}, index=idx)
R["TW 0050 一直抱"] = run(hold0050, TWS, TW_BUY, TW_SELL)
taiex = tw["TAIEX"].close if "TAIEX" in tw else None
tx = taiex.reindex(idx)
# 網站現行：200MA ±2% 遲滯
state, cur = [], False
m200 = ma(tx, 200)
for v, m in zip(tx, m200):
    if np.isnan(m):
        state.append(False); continue
    if not cur and v > m * 1.02: cur = True
    elif cur and v < m * 0.98: cur = False
    state.append(cur)
site = pd.Series(state, index=idx)
R["TW 現行 加權200MA±2%"] = run(tw_w(shift_to_next_open(site)), TWS, TW_BUY, TW_SELL)

# N1 費半 200MA 濾網（美股收盤後已知，台股當天開盤成交）
for n in (150, 200, 250):
    sx = us_known_before(idx, sox)
    sm = us_known_before(idx, ma(sox, n))
    R[f"N1 費半{n}MA"] = run(tw_w(sx > sm), TWS, TW_BUY, TW_SELL)
# N1b 兩個都站上才拿正二
sx, sm = us_known_before(idx, sox), us_known_before(idx, ma(sox, 200))
R["N1b 費半且加權都站上200MA"] = run(tw_w((sx > sm) & shift_to_next_open(tx > m200).astype(bool)), TWS, TW_BUY, TW_SELL)

# N2 台股月底月初：持 0050，月底最後 1 天到月初前 3 天換 00631L
for b, a in ((1, 3), (1, 4), (2, 3)):
    f = tom_flag(idx, b, a)
    # 想在月底最後一天整天持有 -> 前一天收盤決定、當天開盤進；flag 本身就是成交日
    R[f"N2 月底{b}月初{a}正二"] = run(tw_w(f), TWS, TW_BUY, TW_SELL)
# N2 只看效應本身：月底月初持 0050，其餘現金
f = tom_flag(idx, 1, 3)
R["N2x 只在月底月初抱0050"] = run(pd.DataFrame({"0050": f.astype(float), "00631L": 0.0}, index=idx), TWS, TW_BUY, TW_SELL)

# ---------- 美股 ----------
q = us["QQQ"]
uidx = q.index[q.index >= "1999-03-10"]
qc = q.close.reindex(uidx)
q200 = ma(qc, 200)
US = {k: us[k] for k in ("QQQ", "QLD")}


def us_w(wq, wl=None):
    wl = wl if wl is not None else pd.Series(0.0, index=uidx)
    return pd.DataFrame({"QQQ": wq.reindex(uidx).fillna(0.0), "QLD": wl.reindex(uidx).fillna(0.0)}, index=uidx)


R["US QQQ 一直抱"] = run(us_w(pd.Series(1.0, index=uidx)), US, US_SIDE, US_SIDE)
above = (qc > q200)
R["US 現行 QQQ200MA"] = run(us_w(shift_to_next_open(above).astype(float)), US, US_SIDE, US_SIDE)

# N3 月底月初：200MA 下方時仍在月底1/月初3 天持有 QQQ
for b, a in ((1, 3), (1, 4), (2, 3)):
    f = tom_flag(uidx, b, a)
    R[f"N3 200MA+月底{b}月初{a}"] = run(us_w((shift_to_next_open(above).astype(bool) | f).astype(float)), US, US_SIDE, US_SIDE)
R["N3x 只在月底月初抱QQQ"] = run(us_w(tom_flag(uidx, 1, 3).astype(float)), US, US_SIDE, US_SIDE)

# N4 200MA 上方且 RSI2 < th 時換 QLD，收盤 > 5MA 換回 QQQ（QLD 2006-06 起）
r2 = rsi(qc, 2)
m5 = ma(qc, 5)
for th in (5, 10, 20):
    st, cur = [], False
    for a, rv, c5, cc in zip(above, r2, m5, qc):
        if not a:
            cur = False
        elif not cur and rv < th:
            cur = True
        elif cur and cc > c5:
            cur = False
        st.append(cur)
    boost = pd.Series(st, index=uidx)
    base = shift_to_next_open(above).astype(bool)
    b2 = shift_to_next_open(boost).astype(bool) & base
    wq = (base & ~b2).astype(float)
    wl = b2.astype(float)
    r, n = run(us_w(wq, wl), US, US_SIDE, US_SIDE)
    R[f"N4 RSI2<{th}換QLD"] = (r, n)

# N5 台美輪動（月底比較 6 個月報酬，下個月第一天開盤換；都 < 0 就放現金）。不含匯率。
both = idx.intersection(us["QQQ"].index)
# 用台股交易日做日曆；QQQ 價格用「台股當天之前最後一個美股收盤」對齊（對報酬近似）
qq_tw = pd.DataFrame({"open": us_known_before(idx, us["QQQ"].close), "close": us_known_before(idx, us["QQQ"].close)}, index=idx)
qq_tw["open"] = qq_tw["close"].shift(1)  # 無盤中，報酬全部算隔夜
P = {"0050": tw["0050"], "QQQ": qq_tw}
mom_t = tw["0050"].close.reindex(idx) / tw["0050"].close.reindex(idx).shift(126) - 1
mom_u = qq_tw.close / qq_tw.close.shift(126) - 1
me = tom_flag(idx, 1, 0)  # 月底最後一天
for absf in (True, False):
    wt, wu, ct, cu = [], [], 1.0, 0.0
    for d in idx:
        if me[d] and not np.isnan(mom_t[d]) and not np.isnan(mom_u[d]):
            ct, cu = (1.0, 0.0) if mom_t[d] >= mom_u[d] else (0.0, 1.0)
            if absf and max(mom_t[d], mom_u[d]) < 0:
                ct, cu = 0.0, 0.0
        wt.append(ct); wu.append(cu)
    W = pd.DataFrame({"0050": wt, "QQQ": wu}, index=idx).shift(1).fillna(0.0)
    W.iloc[:127] = [1.0, 0.0]
    R[f"N5 台美6月動能輪動{'＋絕對動能' if absf else ''}"] = run(W, P, TW_BUY, TW_SELL)
R["N5 基準 0050/QQQ 各半每月再平衡"] = run(
    pd.DataFrame({"0050": 0.5, "QQQ": 0.5}, index=idx), P, TW_BUY, TW_SELL)
R["N5 基準 QQQ 一直抱（台股日曆）"] = run(pd.DataFrame({"0050": 0.0, "QQQ": 1.0}, index=idx), P, TW_BUY, TW_SELL)

R["N2x 同上 不計成本（看效應本身）"] = run(pd.DataFrame({"0050": f.astype(float), "00631L": 0.0}, index=idx), TWS, 0.0, 0.0)
R["N3x 同上 不計成本"] = run(us_w(tom_flag(uidx, 1, 3).astype(float)), US, 0.0, 0.0)

# N6 VIX 恐慌回補：QQQ 在 200MA 下（現行規則空手）時，VIX 收盤曾 >= th，之後跌回 5 日均線下 -> 買 QQQ 抱 60 個交易日
vix = us["^VIX"].raw.reindex(uidx)
v5 = ma(vix, 5)
for th in (30, 35, 40):
    hold, left, armed = [], 0, False
    for a, v, vm in zip(above, vix, v5):
        if v >= th:
            armed = True
        if left > 0:
            left -= 1
        elif armed and v < vm and not a:
            left, armed = 60, False
        if a:
            armed = False
        hold.append(left > 0)
    fear = pd.Series(hold, index=uidx)
    w6 = (shift_to_next_open(above).astype(bool) | shift_to_next_open(fear).astype(bool)).astype(float)
    R[f"N6 200MA+VIX>{th}回落抱60天"] = run(us_w(w6), US, US_SIDE, US_SIDE)

# N6-TW 同樣用 VIX 在台股：現行規則拿 0050 時，VIX 回落訊號改拿 00631L 60 天
vt = us_known_before(idx, us["^VIX"].raw)
vt5 = us_known_before(idx, ma(us["^VIX"].raw, 5))
sitew = shift_to_next_open(site).astype(bool)
for th in (30, 35):
    hold, left, armed = [], 0, False
    for s_, v, vm in zip(sitew, vt, vt5):
        if v >= th:
            armed = True
        if left > 0:
            left -= 1
        elif armed and v < vm and not s_:
            left, armed = 60, False
        if s_:
            armed = False
        hold.append(left > 0)
    R[f"N6TW 現行+VIX>{th}回落正二60天"] = run(tw_w(sitew | pd.Series(hold, index=idx)), TWS, TW_BUY, TW_SELL)

# N7 美股大跌隔天，台股開盤買正二、收盤賣（台股反應過度？）
ix = us["^IXIC"].close
ixr = us_known_before(idx, ix / ix.shift(1) - 1)
for th in (-0.02, -0.03):
    ev = (ixr <= th)
    o, c = tw["00631L"].open.reindex(idx), tw["00631L"].close.reindex(idx)
    rr = pd.Series(np.where(ev, c / o - 1 - TW_BUY - TW_SELL, 0.0), index=idx)
    R[f"N7 那指跌{int(-th*100)}%隔天正二當沖"] = (rr, int(ev.sum()))

# N8 美股類股動能（Faber）：9 個 SPDR 類股，月底取 6 個月報酬前 3 名等權；SPY<200MA 時改 IEF
secs = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
sidx = us["SPY"].index[us["SPY"].index >= "1999-01-04"]
SP = {s: us[s] for s in secs + ["SPY", "IEF", "QQQ"]}
spy = us["SPY"].close.reindex(sidx)
spy_up = spy > ma(spy, 200)
cl = pd.DataFrame({s: us[s].close.reindex(sidx) for s in secs})
mom6 = cl / cl.shift(126) - 1
mend = tom_flag(sidx, 1, 0)
for filt in (True, False):
    rows, cur = [], {s: 0.0 for s in secs + ["SPY", "IEF", "QQQ"]}
    for d in sidx:
        if mend[d] and mom6.loc[d].notna().sum() >= 9:
            cur = {s: 0.0 for s in cur}
            if filt and not spy_up[d] and d >= pd.Timestamp("2002-08-01"):
                cur["IEF"] = 1.0
            else:
                for s in mom6.loc[d].nlargest(3).index:
                    cur[s] = 1 / 3
        rows.append(dict(cur))
    W = pd.DataFrame(rows, index=sidx).shift(1).fillna(0.0)
    R[f"N8 類股動能前3{'＋SPY200MA避險' if filt else ''}"] = run(W, SP, US_SIDE, US_SIDE)
R["N8 基準 SPY 一直抱"] = run(pd.DataFrame({"SPY": 1.0}, index=sidx), SP, US_SIDE, US_SIDE)

out = {}
for k, (r, n) in R.items():
    st = START_TW if k.startswith(("TW", "N1", "N2", "N5", "N6TW", "N7")) else (
        "2006-07-01" if k.startswith(("US", "N3", "N4", "N6")) else "2000-01-01")
    out[k] = {"trades": int(n), **split(r, start=st)}
json.dump(out, open(sys.argv[3] if len(sys.argv) > 3 else "/dev/stdout", "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    f = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}" if x else "-"
    print(f"{k:<26} n={v['trades']:>4} ALL {f(v['all'])}  IS {f(v['is'])}  OOS {f(v['oos'])}")
