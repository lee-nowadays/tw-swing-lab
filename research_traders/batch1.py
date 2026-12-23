"""第 1 批：單一指數／ETF 的擇時策略（本機資料，不用 FinMind）。
用法：python -I research_traders/batch1.py <repo_root> <etf.csv.gz> <rates.csv.gz> <out.json>
每個策略的規則說明在 catalog.py（同一個 id）。這裡只把規則寫成程式。
美股：訊號和交易都用 SPY 或 QQQ 本身，空手放國庫券。
台股：訊號用加權指數，兩種下法：(a) 0050 或現金；(b) 00631L（正二）或 0050（網站現行的下法）。
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import (TW_BUY, TW_SELL, US_SIDE, atr, ema, evaluate, latch, load_tw, load_us, month_end,  # noqa: E402
                    monthly_hold, rsi, sma, synth_lev)

REPO, ETF, RATES, OUT = sys.argv[1:5]
US, RF = load_us(ETF, RATES)
TW = load_tw(REPO)
VIX = US["^VIX"].close


# ---------------- 訊號（輸入 OHLC，輸出每天收盤後「想持有」True/False） ----------------
def s_ma(d, n=200, band=0.0):
    m = sma(d.close, n)
    return latch(d.close > m * (1 + band), d.close < m * (1 - band))


def s_faber10(d):
    me = month_end(d.index)
    mc = d.close[me]
    flag = (mc > mc.rolling(10).mean()).reindex(d.index)
    return monthly_hold(flag, d.index)


def s_cross(d, a=50, b=200):
    return sma(d.close, a) > sma(d.close, b)


def s_weinstein(d):
    wk = d.close.groupby(d.index.to_period("W-FRI")).transform("last")
    last = d.index.to_series().groupby(d.index.to_period("W-FRI")).transform("max") == d.index.to_series()
    wc = d.close[last]
    m = wc.rolling(30).mean()
    entry = (wc > m) & (m > m.shift(1))
    ex = wc < m
    st = latch(entry, ex).reindex(d.index)
    return st.where(last).ffill().fillna(False).astype(bool)


def s_tsmom(d, rf=None):
    me = month_end(d.index)
    mc = d.close[me]
    r12 = mc / mc.shift(12) - 1
    if rf is not None:
        y = rf.reindex(d.index).ffill()[me] / 100
        bill = (1 + y / 12).rolling(12).apply(np.prod, raw=True) - 1
    else:
        bill = 0.0
    return monthly_hold((r12 > bill).reindex(d.index), d.index)


def s_macd(d):
    m = ema(d.close, 12) - ema(d.close, 26)
    return m > ema(m, 9)


def s_supertrend(d, n=10, k=3.0):
    a = atr(d, n)
    hl2 = (d.high + d.low) / 2
    ub, lb = (hl2 + k * a).values, (hl2 - k * a).values
    c = d.close.values
    fu, fl = ub.copy(), lb.copy()
    up = np.zeros(len(c), bool)
    for i in range(1, len(c)):
        fu[i] = ub[i] if (ub[i] < fu[i - 1] or c[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lb[i] if (lb[i] > fl[i - 1] or c[i - 1] < fl[i - 1]) else fl[i - 1]
        if up[i - 1]:
            up[i] = c[i] >= fl[i]
        else:
            up[i] = c[i] > fu[i]
    return pd.Series(up, index=d.index)


def s_ichimoku(d):
    tenkan = (d.high.rolling(9).max() + d.low.rolling(9).min()) / 2
    kijun = (d.high.rolling(26).max() + d.low.rolling(26).min()) / 2
    sa = ((tenkan + kijun) / 2).shift(26)
    sb = ((d.high.rolling(52).max() + d.low.rolling(52).min()) / 2).shift(26)
    top, bot = np.maximum(sa, sb), np.minimum(sa, sb)
    return latch(d.close > top, d.close < bot)


def s_psar(d, step=0.02, mx=0.2):
    h, l, c = d.high.values, d.low.values, d.close.values
    up, sar, ep, af = True, l[0], h[0], step
    out = np.zeros(len(c), bool)
    for i in range(1, len(c)):
        sar = sar + af * (ep - sar)
        if up:
            sar = min(sar, l[i - 1], l[i - 2] if i > 1 else l[i - 1])
            if l[i] < sar:
                up, sar, ep, af = False, ep, l[i], step
            elif h[i] > ep:
                ep, af = h[i], min(af + step, mx)
        else:
            sar = max(sar, h[i - 1], h[i - 2] if i > 1 else h[i - 1])
            if h[i] > sar:
                up, sar, ep, af = True, ep, h[i], step
            elif l[i] < ep:
                ep, af = l[i], min(af + step, mx)
        out[i] = up
    return pd.Series(out, index=d.index)


def s_adx(d, n=14, th=25):
    upm = d.high.diff()
    dnm = -d.low.diff()
    pdm = upm.where((upm > dnm) & (upm > 0), 0.0)
    ndm = dnm.where((dnm > upm) & (dnm > 0), 0.0)
    a = atr(d, n)
    pdi = 100 * pdm.ewm(alpha=1 / n, adjust=False).mean() / a
    ndi = 100 * ndm.ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - ndi).abs() / (pdi + ndi)
    adx = dx.ewm(alpha=1 / n, adjust=False).mean()
    return latch((pdi > ndi) & (adx > th), pdi < ndi)


def s_donchian(d, n_in=55, n_out=20):
    return latch(d.close > d.high.shift(1).rolling(n_in).max(), d.close < d.low.shift(1).rolling(n_out).min())


def s_chandelier(d, n=22, k=3.0):
    hh = d.high.rolling(n).max()
    return latch(d.close >= d.close.rolling(n).max(), d.close < hh - k * atr(d, n))


def s_stack(d):  # 多頭排列：收盤 > 20 > 60 > 240 日線
    c = d.close
    m20, m60, m240 = sma(c, 20), sma(c, 60), sma(c, 240)
    return latch((c > m20) & (m20 > m60) & (m60 > m240), (c < m60))


def s_bias(d, n=60, th=0.10):
    m = sma(d.close, n)
    return latch(d.close < m * (1 - th), d.close > m)


def s_rsi2(d):
    return latch((d.close > sma(d.close, 200)) & (rsi(d.close, 2) < 5), d.close > sma(d.close, 5))


def s_double7(d):
    c = d.close
    return latch((c > sma(c, 200)) & (c <= c.rolling(7).min()), c >= c.rolling(7).max())


def s_cumrsi(d):
    r = rsi(d.close, 2)
    return latch((d.close > sma(d.close, 200)) & (r + r.shift(1) < 35), r > 65)


def s_vixstretch(d):
    v = VIX.reindex(d.index).ffill()
    st = v >= sma(v, 10) * 1.05
    three = st & st.shift(1) & st.shift(2)
    return latch((d.close > sma(d.close, 200)) & three.fillna(False), rsi(d.close, 2) > 65)


def s_ibs(d):
    ibs = (d.close - d.low) / (d.high - d.low).replace(0, np.nan)
    return latch(ibs < 0.2, ibs > 0.8)


def s_boll(d):
    m = sma(d.close, 20)
    sd = d.close.rolling(20).std()
    return latch(d.close < m - 2 * sd, d.close > m)


def s_rsi14(d):
    r = rsi(d.close, 14)
    return latch(r < 30, r > 70)


# 日曆類：先標出「要賺哪幾天的報酬」，再往前一天收盤進場（收盤成交）
def ret_days_to_flag(mask):
    return mask.shift(-1).fillna(False).astype(bool)


def s_halloween(d):
    m = pd.Series(d.index.month, index=d.index)
    return ret_days_to_flag(m.isin([11, 12, 1, 2, 3, 4]))


def s_nosept(d):
    return ret_days_to_flag(pd.Series(d.index.month != 9, index=d.index))


def s_santa(d):
    idx = d.index
    s = pd.Series(idx, index=idx)
    ym = idx.to_period("M")
    back = s.groupby(ym).cumcount(ascending=False)
    fwd = s.groupby(ym).cumcount()
    mask = ((idx.month == 12) & (back < 5)) | ((idx.month == 1) & (fwd < 2))
    return ret_days_to_flag(pd.Series(mask, index=idx))


def s_preholiday(d):
    idx = d.index
    nxt = pd.Series(idx, index=idx).shift(-1)
    gap = pd.Series(np.busday_count(idx.values.astype("datetime64[D]"),
                                    nxt.fillna(idx[-1]).values.astype("datetime64[D]")), index=idx)
    return ret_days_to_flag(gap > 1)  # 下一個交易日之間有平日休市＝今天是假日前一天


def s_president(d):
    idx = d.index
    y, m = idx.year, idx.month
    mask = ((y % 4 == 2) & (m >= 10)) | (y % 4 == 3)
    return ret_days_to_flag(pd.Series(mask, index=idx))


def s_tuesday(d):
    dow = pd.Series(d.index.dayofweek, index=d.index)
    return (dow == 0) & (d.close.pct_change() < 0)


def w_voltarget(d, target):
    vol = d.close.pct_change().rolling(20).std() * np.sqrt(252)
    raw = (target / vol).clip(upper=1.0).fillna(0.0)
    out, cur = np.zeros(len(raw)), 0.0
    for i, x in enumerate(raw.values):
        if abs(x - cur) >= 0.10 or (x == 1.0 and cur != 1.0):
            cur = x
        out[i] = cur
    return pd.Series(out, index=d.index)


SIGNALS = {
    # id: (說明, 函數, 成交方式)
    "T01": ("200 日均線", s_ma, "open"),
    "T01b": ("200 日均線 ±2% 帶寬", lambda d: s_ma(d, 200, 0.02), "open"),
    "T02": ("Faber 10 個月均線", s_faber10, "open"),
    "T03": ("黃金交叉 50/200", s_cross, "open"),
    "T04": ("Weinstein 30 週均線", s_weinstein, "open"),
    "T05": ("12 個月時間序列動能", None, "open"),
    "T06": ("MACD 12/26/9", s_macd, "open"),
    "T07": ("Supertrend 10/3", s_supertrend, "open"),
    "T08": ("一目均衡表 雲上/雲下", s_ichimoku, "open"),
    "T09": ("拋物線 SAR", s_psar, "open"),
    "T10": ("ADX/DMI 14, ADX>25", s_adx, "open"),
    "T11a": ("海龜 20/10", lambda d: s_donchian(d, 20, 10), "open"),
    "T11b": ("海龜 55/20", s_donchian, "open"),
    "T12": ("Chandelier 22/3ATR", s_chandelier, "open"),
    "T15": ("均線多頭排列 20>60>240", s_stack, "open"),
    "T16": ("年線 240 日", lambda d: s_ma(d, 240), "open"),
    "T17": ("季線 60 日", lambda d: s_ma(d, 60), "open"),
    "R01": ("Connors RSI2<5", s_rsi2, "close"),
    "R02": ("Connors Double 7s", s_double7, "close"),
    "R03": ("Connors 累積 RSI2<35", s_cumrsi, "close"),
    "R04": ("Connors VIX 拉伸", s_vixstretch, "close"),
    "R05": ("IBS<0.2 / >0.8", s_ibs, "close"),
    "R06": ("布林下軌 20/2 → 中線", s_boll, "open"),
    "R07": ("RSI14 <30 買 >70 賣", s_rsi14, "open"),
    "R09": ("季線負乖離 10% 買、回季線賣", s_bias, "open"),
    "R10": ("週一跌、週二收盤賣", s_tuesday, "close"),
    "S01": ("Halloween 11–4 月", s_halloween, "close"),
    "S03": ("聖誕老人行情", s_santa, "close"),
    "S04": ("假日前一天", s_preholiday, "close"),
    "S05": ("總統週期（期中年 10 月～大選前一年）", s_president, "close"),
    "S08": ("避開 9 月", s_nosept, "close"),
}

TAIEX = TW["TAIEX"]
TWX = {"0050": TW["0050"], "00631L": TW["00631L"]}
res = {}


def put(sid, mk, key, ev):
    res.setdefault(sid, {}).setdefault(mk, {})[key] = ev


# ---------------- 基準 ----------------
for sym in ("SPY", "QQQ"):
    d = US[sym]
    ev, _ = evaluate(pd.DataFrame({sym: 1.0}, index=d.index), US, "2001-01-01", rf=RF)
    put("BASE", sym, "buy_hold", ev)
idx = TW["0050"].index.intersection(TW["00631L"].index).intersection(TAIEX.index)
ev, _ = evaluate(pd.DataFrame({"0050": 1.0}, index=idx), TWX, "2016-01-01", TW_BUY, TW_SELL)
put("BASE", "TW", "0050_hold", ev)
site = s_ma(TAIEX.reindex(idx), 200, 0.02)
w = pd.DataFrame({"00631L": site.astype(float), "0050": (~site).astype(float)})
ev, _ = evaluate(w, TWX, "2016-01-01", TW_BUY, TW_SELL)
put("BASE", "TW", "site_rule", ev)

# ---------------- 單一資產擇時 ----------------
for sid, (name, fn, ex) in SIGNALS.items():
    for sym in ("SPY", "QQQ"):
        d = US[sym].dropna()
        f = s_tsmom(d, RF) if sid == "T05" else fn(d)
        ev, _ = evaluate(pd.DataFrame({sym: f.astype(float)}), US, "2001-01-01", exec_=ex, rf=RF)
        put(sid, sym, "hold_or_cash", ev)
        if ex == "close" and sid.startswith("R"):
            ev, _ = evaluate(pd.DataFrame({sym: f.astype(float)}), US, "2001-01-01", exec_="open", rf=RF)
            put(sid, sym, "next_open", ev)
    if sid in ("R04",):
        continue  # VIX 是美股的
    d = TAIEX.reindex(idx)
    f = (s_tsmom(d) if sid == "T05" else fn(d)).reindex(idx).fillna(False).astype(bool)
    ev, _ = evaluate(pd.DataFrame({"0050": f.astype(float)}), TWX, "2016-01-01", TW_BUY, TW_SELL, exec_=ex)
    put(sid, "TW", "0050_or_cash", ev)
    w = pd.DataFrame({"00631L": f.astype(float), "0050": (~f).astype(float)})
    ev, _ = evaluate(w, TWX, "2016-01-01", TW_BUY, TW_SELL, exec_=ex)
    put(sid, "TW", "lev_or_0050", ev)

# 波動度目標（Moreira & Muir 2017 的散戶版：不加槓桿、上限 100%）
for sym, tgt in (("SPY", 0.15), ("QQQ", 0.20)):
    wv = w_voltarget(US[sym], tgt)
    ev, _ = evaluate(pd.DataFrame({sym: wv}), US, "2001-01-01", rf=RF)
    put("V01", sym, f"target_{int(tgt*100)}", ev)
wv = w_voltarget(TW["0050"].reindex(idx), 0.15)
ev, _ = evaluate(pd.DataFrame({"0050": wv}), TWX, "2016-01-01", TW_BUY, TW_SELL)
put("V01", "TW", "target_15", ev)

# ---------------- 槓桿 ETF 方案 ----------------
LEV = {
    "SSO": synth_lev(US["SPY"], 2, US["SSO"], RF), "UPRO": synth_lev(US["SPY"], 3, US["UPRO"], RF),
    "QLD": synth_lev(US["QQQ"], 2, US["QLD"], RF), "TQQQ": synth_lev(US["QQQ"], 3, US["TQQQ"], RF),
}
for k, v in LEV.items():
    ev, _ = evaluate(pd.DataFrame({k: 1.0}, index=v.index), LEV, "2001-01-01", rf=RF)
    put("BASE", k, "buy_hold_synthetic_before_listing", ev)
# T13 Gayed & Bilello 槓桿輪動：指數在 200 日線上持槓桿，否則國庫券
for base, lev in (("SPY", "SSO"), ("SPY", "UPRO"), ("QQQ", "QLD"), ("QQQ", "TQQQ")):
    f = s_ma(US[base], 200).reindex(LEV[lev].index).fillna(False)
    ev, _ = evaluate(pd.DataFrame({lev: f.astype(float)}), LEV, "2001-01-01", rf=RF)
    put("T13", f"{base}->{lev}", "lev_or_cash", ev)
f = s_ma(TAIEX.reindex(idx), 200)
ev, _ = evaluate(pd.DataFrame({"00631L": f.astype(float)}), TWX, "2016-01-01", TW_BUY, TW_SELL)
put("T13", "TW", "00631L_or_cash", ev)
# T14 TQQQ 200SMA +5% 進 / −3% 出（訊號看 QQQ）；SPY +4%/−3% 版
for base, up, dn in (("QQQ", 0.05, 0.03), ("SPY", 0.04, 0.03)):
    c = US[base].close
    m = sma(c, 200)
    f = latch(c > m * (1 + up), c < m * (1 - dn)).reindex(LEV["TQQQ"].index).fillna(False)
    ev, _ = evaluate(pd.DataFrame({"TQQQ": f.astype(float)}), LEV, "2001-01-01", rf=RF)
    put("T14", f"{base}+{int(up*100)}/-{int(dn*100)}->TQQQ", "lev_or_cash", ev)
    ev, _ = evaluate(pd.DataFrame({"TQQQ": f.astype(float)}), LEV, "2010-03-01", rf=RF)
    put("T14", f"{base}+{int(up*100)}/-{int(dn*100)}->TQQQ", "since_2010_real_tqqq", ev)
c = TAIEX.reindex(idx).close
m = sma(c, 200)
f = latch(c > m * 1.05, c < m * 0.97)
ev, _ = evaluate(pd.DataFrame({"00631L": f.astype(float)}), TWX, "2016-01-01", TW_BUY, TW_SELL)
put("T14", "TW", "00631L_or_cash", ev)

json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1)


def fmt(e):
    a = e["all"]
    o, i = e["oos"] or {}, e["is"] or {}
    return (f"{a['cagr']:>6}/{a['mdd']:>6} IS {i.get('cagr','-'):>6} OOS {o.get('cagr','-'):>6}/{o.get('mdd','-'):>6} "
            f"x2c {e['cagr_cost2x']:>6} chg/y {e['changes_per_year']:>5} exp {e['exposure']:>5}")


for sid, mk in res.items():
    for m, kv in mk.items():
        for k, e in kv.items():
            print(f"{sid:<5} {m:<18} {k:<22} {fmt(e)}")
