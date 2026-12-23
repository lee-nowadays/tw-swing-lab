"""第十三批：網路上交易員公開分享、很多人用的策略（規則照原作者公開版本，參數不調）。
用法：python -I research_new/bt_traders.py <repo_root> <etf.csv.gz> <out.json>
成交：預設「收盤看訊號、隔天開盤成交」；短線策略原作多用收盤成交，另列「收盤成交」版本（＝訊號當天收盤進出）。
槓桿 ETF 上市前用合成：每天 k 倍標的報酬 − (k−1)×無風險利率 − 年費 0.95%。
"""
import json
import sys

import numpy as np
import pandas as pd

exec(open(__file__.replace("bt_traders.py", "bt.py"), encoding="utf-8").read().split("R = {}")[0])
OUTF = sys.argv[3]
tw, us = tw_prices(), us_prices()
rates = pd.read_csv(ETF.replace("etf.csv.gz", "rates.csv.gz"), parse_dates=["date"]).set_index("date").dtb3
fmt = lambda x: f"{x['cagr']:>5}/{x['mdd']:>6}/{x['sharpe']:>5}" if x else "-"
R = {}


def close_px(s):
    """只有收盤的價格表：open＝前一天收盤，報酬全算在當天、用當天權重。"""
    return pd.DataFrame({"open": s.shift(1), "close": s})


def sim_flag(flag, px, cost, close_exec=False):
    """flag：收盤時的訊號（True＝持有）。"""
    if close_exec:
        w = pd.DataFrame({"X": flag.shift(1).fillna(False).astype(float)})
        return run(w, {"X": close_px(px.close)}, cost, cost)
    w = pd.DataFrame({"X": flag.shift(1).fillna(False).astype(float)})
    return run(w, {"X": px}, cost, cost)


def rsi(s, n=2):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d).clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def state(entry, exit_):
    st, cur = [], False
    for a, b in zip(entry, exit_):
        if not cur and a: cur = True
        elif cur and b: cur = False
        st.append(cur)
    return pd.Series(st, index=entry.index)


def synth_lev(base_close, k, start):
    r = base_close.pct_change()
    rf = rates.reindex(base_close.index).ffill() / 100 / 252
    lr = k * r - (k - 1) * rf - 0.0095 / 252
    s = (1 + lr.fillna(0)).cumprod()
    return s[s.index >= start]


# ---------- 美股短線（QQQ、SPY，1999/2001 起）----------
for sym in ("SPY", "QQQ"):
    raw = us[sym]
    ui = raw.index[raw.index >= "1999-03-10"]
    px = raw.reindex(ui)
    c = px.close
    above = c > ma(c, 200)
    R[f"{sym} 一直抱"] = sim_flag(pd.Series(True, index=ui), px, US_SIDE)
    R[f"{sym} 200MA（對照）"] = sim_flag(above, px, US_SIDE)
    # 1 Connors RSI(2)：200MA 上、RSI2<10 買，收盤 > 5MA 賣（Connors & Alvarez 2008）
    for th in (5, 10, 15):
        f = state(above & (rsi(c) < th), c > ma(c, 5))
        R[f"{sym} Connors RSI2<{th}"] = sim_flag(f, px, US_SIDE)
        R[f"{sym} Connors RSI2<{th} 收盤成交"] = sim_flag(f, px, US_SIDE, True)
    # 2 Connors Double 7s：200MA 上、收盤創 7 日新低買，創 7 日新高賣
    for n in (5, 7, 10):
        f = state(above & (c <= c.rolling(n).min()), c >= c.rolling(n).max())
        R[f"{sym} Double{n}s 收盤成交"] = sim_flag(f, px, US_SIDE, True)
    # 3 IBS（收盤在當日區間的位置）<0.2 買，>0.8 賣（Quantified Strategies 等部落格）
    e = pd.read_csv(ETF, parse_dates=["date"])
    hl = e[e.ticker == sym].set_index("date")[["high", "low", "close"]].reindex(ui)
    ibs = (hl.close - hl.low) / (hl.high - hl.low).replace(0, np.nan)
    for lo in (0.1, 0.2, 0.3):
        f = state(ibs < lo, ibs > 1 - lo)
        R[f"{sym} IBS<{lo} 收盤成交"] = sim_flag(f, px, US_SIDE, True)
    # 4 Turnaround Tuesday：週一下跌，週一收盤買、週二收盤賣
    dow = pd.Series(ui.dayofweek, index=ui)
    ret = c.pct_change()
    f = (dow == 0) & (ret < 0)
    R[f"{sym} 週一跌週二賣 收盤成交"] = sim_flag(f, px, US_SIDE, True)
    # 5 海龜系統二（Donchian 55 進、20 出，只做多）
    for n_in, n_out in ((20, 10), (55, 20), (100, 50)):
        f = state(c >= c.shift(1).rolling(n_in).max(), c <= c.shift(1).rolling(n_out).min())
        R[f"{sym} 海龜{n_in}/{n_out}"] = sim_flag(f, px, US_SIDE)
    # 6 黃金交叉 50/200
    for a, b in ((50, 200), (20, 100), (100, 300)):
        R[f"{sym} 均線交叉{a}/{b}"] = sim_flag(ma(c, a) > ma(c, b), px, US_SIDE)

# ---------- HFEA（Bogleheads 2019）：55% UPRO / 45% TMF 每季再平衡 ----------
spy = us["SPY"].close
tlt = us["TLT"].close
upro = synth_lev(spy, 3, "2002-08-01")
tmf = synth_lev(tlt, 3, "2002-08-01")
hi = upro.index.intersection(tmf.index)
qtr = tom_flag(hi, 0, 1) & pd.Series(hi.month.isin([1, 4, 7, 10]), index=hi)


def rebal(parts, freq_flag, ix, cost=US_SIDE, band=None):
    r = pd.DataFrame({k: v.reindex(ix).pct_change().fillna(0.0) for k, (v, w) in parts.items()})
    w0 = pd.Series({k: w for k, (v, w) in parts.items()})
    val = w0.copy(); out = []
    for d, row in r.iterrows():
        if freq_flag[d]:
            tot = val.sum(); tgt = w0 * tot
            val = tgt * (1 - (tgt - val).abs().sum() / tot * cost)
        p_ = val.sum(); val = val * (1 + row); out.append(val.sum() / p_ - 1)
    return pd.Series(out, index=ix)


R["HFEA 55UPRO/45TMF 季再平衡（合成）"] = (rebal({"U": (upro, .55), "T": (tmf, .45)}, qtr, hi), 0)
R["HFEA 對照 SPY"] = (spy.reindex(hi).pct_change().fillna(0.0), 0)

# ---------- 9-sig（Jason Kelly）：TQQQ 60%/債 40% 起，每季 TQQQ 目標成長 9%，多賣少買；
# 「30 down, stick around」：QQQ 從高點跌超過 30% 時不賣；債部位超過 60%（年底）回到 60/40 ----------
def nine_sig(lev, bond, ix, start_eq=0.6):
    lr = lev.reindex(ix).pct_change().fillna(0.0)
    br = bond.reindex(ix).pct_change().fillna(0.0)
    q = tom_flag(ix, 0, 1) & pd.Series(ix.month.isin([1, 4, 7, 10]), index=ix)
    y = tom_flag(ix, 0, 1) & pd.Series(ix.month == 1, index=ix)
    levx = lev.reindex(ix)
    base_hi = levx.cummax()
    L, B = start_eq, 1 - start_eq
    target = L
    out = []
    first = True
    for d in ix:
        if q[d] and not first:
            target = target * 1.09
            gap = target - L
            dd = levx[d] / base_hi[d] - 1
            if gap > 0:
                amt = min(gap, B)
            else:
                amt = 0.0 if dd < -0.30 * 2 else gap  # 槓桿 ETF 跌 >60%≈指數跌 >30% 時不賣
            L += amt; B -= amt
            cost = abs(amt) * US_SIDE
            B -= cost
            target = L
            if y[d] and B / (L + B) > 0.6:
                tot = L + B; L, B, target = tot * start_eq, tot * (1 - start_eq), tot * start_eq
        first = False
        p_ = L + B
        L *= 1 + lr[d]; B *= 1 + br[d]
        out.append((L + B) / p_ - 1)
    return pd.Series(out, index=ix)


tqqq = synth_lev(us["QQQ"].close, 3, "2002-08-01")
bond = us["IEF"].close
ix9 = tqqq.index.intersection(bond.index)
R["9-sig TQQQ/IEF（合成 TQQQ）"] = (nine_sig(tqqq, bond, ix9), 0)
R["9-sig 對照 QQQ 一直抱"] = (us["QQQ"].close.reindex(ix9).pct_change().fillna(0.0), 0)
R["9-sig 對照 TQQQ 一直抱（合成）"] = (tqqq.reindex(ix9).pct_change().fillna(0.0), 0)

# ---------- 台股 ----------
idx = tw["0050"].index.intersection(tw["00631L"].index)
tx = tw["TAIEX"].close.reindex(idx)
p50, plev = tw["0050"].reindex(idx), tw["00631L"].reindex(idx)
R["TW 0050 一直抱"] = sim_flag(pd.Series(True, index=idx), p50, TW_SELL)
# 現行規則對照
st, cur = [], False
for v, m in zip(tx, ma(tx, 200)):
    if np.isnan(m): st.append(False); continue
    if not cur and v > m * 1.02: cur = True
    elif cur and v < m * 0.98: cur = False
    st.append(cur)
site = pd.Series(st, index=idx)
TWS = {"0050": tw["0050"], "00631L": tw["00631L"]}
tw_w = lambda f: pd.DataFrame({"0050": (~f).astype(float), "00631L": f.astype(float)}, index=idx)
R["TW 現行（對照）"] = run(tw_w(site.shift(1).fillna(False).astype(bool)), TWS, TW_BUY, TW_SELL)
# 7 PTT 常見：00631L 50%＋現金 50%，每月／每季／偏離 10 點再平衡（現金不計息）
cash = pd.Series(1.0, index=idx)
mon = tom_flag(idx, 0, 1)
qt = mon & pd.Series(idx.month.isin([1, 4, 7, 10]), index=idx)
lev_c = tw["00631L"].close
for name, fl in (("每月", mon), ("每季", qt)):
    for wl in (0.5, 0.6):
        R[f"TW 正二{int(wl*100)}%＋現金 {name}再平衡"] = (
            rebal({"L": (lev_c, wl), "C": (cash, 1 - wl)}, fl, idx, TW_BUY + TW_SELL), 0)
# 8 9-sig 套在 00631L＋現金
R["TW 9-sig 00631L/現金"] = (nine_sig(lev_c, cash, idx), 0)
# 9 KD 黃金交叉（9,3,3）：K 在 20 以下上穿 D 買 0050／正二，K 在 80 以上下穿 D 賣
hl = pd.read_csv(f"{REPO}/data/market/prices.csv", parse_dates=["date"])
tH = hl[hl.stock_id == "TAIEX"].set_index("date").reindex(idx)
low9, high9 = tH.low.rolling(9).min(), tH.high.rolling(9).max()
rsv = (tH.close - low9) / (high9 - low9) * 100
K = rsv.ewm(alpha=1 / 3, adjust=False).mean()
D = K.ewm(alpha=1 / 3, adjust=False).mean()
for lo, hi_ in ((20, 80), (30, 70)):
    buy = (K > D) & (K.shift(1) <= D.shift(1)) & (K < lo + 10)
    sell = (K < D) & (K.shift(1) >= D.shift(1)) & (K > hi_ - 10)
    f = state(buy, sell)
    R[f"TW KD{lo}/{hi_} 0050"] = sim_flag(f, p50, TW_SELL)
    R[f"TW KD{lo}/{hi_} 正二"] = sim_flag(f, plev, TW_SELL)
# 10 海龜、均線交叉 套加權 → 正二，否則 0050
for n_in, n_out in ((20, 10), (55, 20), (100, 50)):
    f = state(tx >= tx.shift(1).rolling(n_in).max(), tx <= tx.shift(1).rolling(n_out).min())
    R[f"TW 海龜{n_in}/{n_out} 正二否則0050"] = run(tw_w(f.shift(1).fillna(False).astype(bool)), TWS, TW_BUY, TW_SELL)
for a, b in ((50, 200), (20, 100), (100, 300)):
    f = ma(tx, a) > ma(tx, b)
    R[f"TW 均線交叉{a}/{b} 正二否則0050"] = run(tw_w(f.shift(1).fillna(False).astype(bool)), TWS, TW_BUY, TW_SELL)

out = {}
for k, (r, n) in R.items():
    st_ = "2016-01-01" if k.startswith("TW") else ("2003-01-01" if k.startswith(("HFEA", "9-sig")) else "2001-01-01")
    out[k] = {"trades": int(n), "start": st_, **split(r, start=st_)}
json.dump(out, open(OUTF, "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    print(f"{k:<30} n={v['trades']:>5} ALL {fmt(v['all'])} IS {fmt(v['is'])} OOS {fmt(v['oos'])}")
