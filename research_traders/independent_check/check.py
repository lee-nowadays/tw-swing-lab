"""Independent re-implementation of 9 strategies from rule text only.
Engine: holdings in currency per asset, drift between trades.
 - 'open' execution: target decided on signal day close t, executed at open of t+1.
 - 'close' execution: executed at close of t.
Cash (US) accrues dtb3/100/252 on each trading day (on cash held from prior close).
"""
import json
import numpy as np
import pandas as pd

import sys  # noqa: E402
D = (sys.argv[1].rstrip('/') + '/') if len(sys.argv) > 1 else '/home/claude/indep/data/'
US_COST = 0.001
TW_BUY, TW_SELL = 0.001855, 0.002855
SPLIT = pd.Timestamp('2022-01-01')

# ---------------------------------------------------------------- data
e = pd.read_csv(D + 'etf.csv.gz', parse_dates=['date'])
CAL = pd.DatetimeIndex(sorted(e.loc[e.ticker == 'SPY', 'date']))
AC = e.pivot(index='date', columns='ticker', values='adj_close').reindex(CAL)
CL = e.pivot(index='date', columns='ticker', values='close').reindex(CAL)
OP = e.pivot(index='date', columns='ticker', values='open').reindex(CAL)
AO = OP * AC / CL  # adjusted open
rates = pd.read_csv(D + 'rates.csv.gz', parse_dates=['date']).set_index('date')['dtb3']
RF = rates.reindex(rates.index.union(CAL)).ffill().reindex(CAL) / 100 / 252

p = pd.read_csv(D + 'prices.csv', parse_dates=['date'], dtype={'stock_id': str})
ca = pd.read_csv(D + 'corporate_actions.csv', parse_dates=['date'], dtype={'stock_id': str})
TCAL = pd.DatetimeIndex(sorted(p.loc[p.stock_id == 'TAIEX', 'date']))
TO, TC, TSUSP = {}, {}, {}
for s in ['0050', '00631L', 'TAIEX']:
    q = p[p.stock_id == s].set_index('date').reindex(TCAL)
    susp = q['close'].isna()
    f = pd.Series(1.0, index=TCAL)
    for _, a in ca[ca.stock_id == s].iterrows():
        f[TCAL < a.date] *= a.after_price / a.before_price
    c = (q['close'] * f).ffill()
    o = (q['open'] * f)
    o[susp] = c[susp]  # no trading: flat
    TO[s], TC[s], TSUSP[s] = o, c, susp
TO, TC, TSUSP = pd.DataFrame(TO), pd.DataFrame(TC), pd.DataFrame(TSUSP)


def synth_lev(under, lev, real=None, listing=None):
    """Synthetic leveraged (adj open, adj close) series; switch to real after listing day."""
    c, o = AC[under], AO[under]
    r = c / c.shift(1) - 1
    on = o / c.shift(1) - 1
    rc = lev * r - (lev - 1) * RF - 0.0095 / 252
    ro = lev * on
    if real is not None:
        rr = AC[real] / AC[real].shift(1) - 1
        rro = AO[real] / AC[real].shift(1) - 1
        m = CAL > pd.Timestamp(listing)
        rc[m], ro[m] = rr[m], rro[m]
    rc = rc.fillna(0)
    C = (1 + rc).cumprod()
    O = C.shift(1) * (1 + ro.fillna(0))
    O.iloc[0] = C.iloc[0]
    valid = c.notna()
    return O.where(valid), C.where(valid)


# ---------------------------------------------------------------- engine
def run(O, C, targets, start, exec_='open', rf=None, tw=False, susp=None):
    """O,C: DataFrames of adj open/close (same index). targets: dict signal_date -> weight Series
    (weights sum<=1, rest cash). Returns equity Series (index from the trading day before start)."""
    idx = O.index
    i0 = idx.searchsorted(pd.Timestamp(start))  # first trading day in period
    assets = list(O.columns)
    Ov, Cv = O.values, C.values
    rfv = rf.values if rf is not None else np.zeros(len(idx))
    tgt = {idx.get_loc(d): w.reindex(assets).fillna(0).values for d, w in targets.items()}
    h = np.zeros(len(assets)); cash = 1.0
    eq = [1.0]; dates = [idx[i0 - 1]]
    pending = None; prev_tgt = None
    nchg = []  # dates of executed position changes (target differs from prior target)
    ntrades = []

    def rebalance(w, prices_idx_dates):
        nonlocal h, cash
        V = h.sum() + cash
        new = w * V
        d = new - h
        if tw:
            cost = TW_BUY * d[d > 0].sum() + TW_SELL * -d[d < 0].sum()
        else:
            cost = US_COST * np.abs(d).sum()
        Vn = V - cost
        h = w * Vn
        cash = Vn - h.sum()

    # state at start: latest target decided on or before day i0-1
    before = [k for k in tgt if k <= i0 - 1]
    if before:
        w0 = tgt[max(before)]
        if exec_ == 'open':
            pending = w0          # executes at open of first day
        elif w0.sum() > 0:        # close exec: enter at close of day i0-1
            nchg.append(idx[i0 - 1]); ntrades.append(idx[i0 - 1])
            rebalance(w0, i0 - 1); prev_tgt = w0
            eq[0] = h.sum() + cash
    for i in range(i0, len(idx)):
        # overnight
        g = np.where(h != 0, Ov[i] / Cv[i - 1], 1.0)
        h = h * g
        cash *= 1 + rfv[i]
        if exec_ == 'open' and pending is not None:
            blocked = susp is not None and np.any(susp.values[i] & ((pending > 0) | (h != 0)))
            if not blocked:
                if prev_tgt is None or np.abs(pending - prev_tgt).max() > 1e-12:
                    nchg.append(idx[i])
                ntrades.append(idx[i])
                rebalance(pending, i); prev_tgt = pending; pending = None
        # intraday
        g = np.where(h != 0, Cv[i] / Ov[i], 1.0)
        h = h * g
        if i in tgt:
            if exec_ == 'close':
                w = tgt[i]
                if prev_tgt is None or np.abs(w - prev_tgt).max() > 1e-12:
                    nchg.append(idx[i])
                ntrades.append(idx[i])
                rebalance(w, i); prev_tgt = w
            else:
                pending = tgt[i]
        eq.append(h.sum() + cash); dates.append(idx[i])
    return pd.Series(eq, index=dates), pd.DatetimeIndex(nchg), pd.DatetimeIndex(ntrades)


def stats(eq, chg, a=None, b=None):
    s = eq
    if a is not None:
        prev = s[s.index < a]
        s = pd.concat([prev.iloc[-1:], s[s.index >= a]])
    if b is not None:
        s = s[s.index < b]
    n = len(s) - 1
    cagr = (s.iloc[-1] / s.iloc[0]) ** (252 / n) - 1
    mdd = (s / s.cummax() - 1).min()
    lo, hi = s.index[0], s.index[-1]
    c = ((chg >= lo) & (chg <= hi)).sum() if a is None else ((chg > lo) & (chg <= hi)).sum()
    return dict(cagr=round(100 * cagr, 2), mdd=round(100 * mdd, 2), changes=int(c),
                start=str(s.index[0].date()), end=str(s.index[-1].date()))


def report(eq, chg, trades=None):
    out = dict(full=stats(eq, chg), IS=stats(eq, chg, b=SPLIT), OOS=stats(eq, chg, a=SPLIT))
    if trades is not None:
        out['rebalance_trades_full'] = int(len(trades))
    return out


def daily_targets(sig, asset_on, asset_off=None, idx=None):
    """sig: boolean Series. Emit target only when state changes (plus first day)."""
    t = {}
    prev = None
    for d, v in sig.items():
        if pd.isna(v):
            continue
        v = bool(v)
        if v != prev:
            if v:
                t[d] = pd.Series({asset_on: 1.0})
            else:
                t[d] = pd.Series({asset_off: 1.0}) if asset_off else pd.Series(dtype=float)
            prev = v
    return t


def month_ends(index):
    s = pd.Series(index, index=index)
    me = s.groupby([index.year, index.month]).max()
    me = pd.DatetimeIndex(me.values)
    return me[me < pd.Timestamp('2026-12-01')]  # Dec 2026 incomplete


R = {}
US0 = '2001-01-01'
ME = month_ends(CAL)

# 0. anchors
for t in ['SPY', 'QQQ']:
    eq, chg, _ = run(AO[[t]], AC[[t]], {CAL[CAL < US0][-1]: pd.Series({t: 1.0})}, US0, rf=RF)
    R[f'BH_{t}'] = report(eq, chg)

# 1. Faber 10m SMA on SPY
spy_me = AC['SPY'].reindex(ME)
sma10 = spy_me.rolling(10).mean()
sig = (spy_me > sma10).where(sma10.notna())
eq, chg, _ = run(AO[['SPY']], AC[['SPY']], daily_targets(sig, 'SPY'), US0, rf=RF)
R['1_faber_spy'] = report(eq, chg)

# 2. Golden cross QQQ
q = AC['QQQ']
s50, s200 = q.rolling(50).mean(), q.rolling(200).mean()
sig = (s50 > s200).where(s200.notna())
eq, chg, _ = run(AO[['QQQ']], AC[['QQQ']], daily_targets(sig, 'QQQ'), US0, rf=RF)
R['2_golden_cross_qqq'] = report(eq, chg)

# 3. Gayed leverage rotation QLD
qo, qc = synth_lev('QQQ', 2, 'QLD', '2006-06-21')
sig = (q > s200).where(s200.notna())
eq, chg, _ = run(pd.DataFrame({'QLD': qo}), pd.DataFrame({'QLD': qc}), daily_targets(sig, 'QLD'), US0, rf=RF)
R['3_gayed_qld'] = report(eq, chg)
# sanity: synthetic vs real QLD overlap not possible; check synth on QQQ correlation later

# 4. Vol target QQQ
r = q.pct_change()
vol = r.rolling(20).std() * np.sqrt(252)
tw = np.minimum(1.0, 0.20 / vol)
t4 = {}
cur = 0.0
for d, v in tw.items():
    if pd.isna(v):
        continue
    if abs(v - cur) >= 0.10 or (v == 1.0 and cur != 1.0):
        t4[d] = pd.Series({'QQQ': float(v)}); cur = float(v)
eq, chg, tr = run(AO[['QQQ']], AC[['QQQ']], t4, US0, rf=RF)
R['4_voltarget_qqq'] = report(eq, chg, tr)
# variant: constant weight (daily rebalanced, cost only on target changes)
w = pd.Series(np.nan, index=CAL)
for d, v in t4.items():
    w[d] = v['QQQ']
w = w.ffill().fillna(0)
# next-open approx: weight from signal at t applies to t+1 close-to-close (approx)
ret = w.shift(1) * r + (1 - w.shift(1)) * RF - US_COST * w.diff().abs().shift(1).fillna(0)
ret = ret[CAL >= US0]
eqv = pd.concat([pd.Series([1.0], index=[CAL[CAL < US0][-1]]), (1 + ret).cumprod()])
R['4b_voltarget_constw_variant'] = report(eqv, pd.DatetimeIndex([d for d in t4 if d >= pd.Timestamp(US0)]))

# 5. Connors RSI(2) SPY close exec
c = AC['SPY']
dlt = c.diff()
ag = dlt.clip(lower=0).ewm(alpha=0.5, adjust=False).mean()
al = (-dlt.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
rsi = 100 - 100 / (1 + ag / al)
rsi[al == 0] = 100
sma200, sma5 = c.rolling(200).mean(), c.rolling(5).mean()
t5 = {}
inpos = False
first = True
for d in CAL:
    if pd.isna(sma200[d]):
        continue
    if inpos:
        if c[d] > sma5[d]:
            inpos = False; t5[d] = pd.Series(dtype=float)
    else:
        if c[d] > sma200[d] and rsi[d] < 5:
            inpos = True; t5[d] = pd.Series({'SPY': 1.0})
eq, chg, _ = run(AO[['SPY']], AC[['SPY']], t5, US0, exec_='close', rf=RF)
R['5_connors_rsi2_spy'] = report(eq, chg)

# 6. Avoid September, close exec
t6 = {CAL[CAL < US0][-1]: pd.Series({'SPY': 1.0})}
for d in ME:
    if d.month == 8:
        t6[d] = pd.Series(dtype=float)
    elif d.month == 9:
        t6[d] = pd.Series({'SPY': 1.0})
eq, chg, _ = run(AO[['SPY']], AC[['SPY']], t6, US0, exec_='close', rf=RF)
R['6_avoid_sept_spy'] = report(eq, chg)
# 6b: same but next-open  (not required)

# 7. Taiwan TAIEX band
tx = TC['TAIEX']
sm = tx.rolling(200).mean()
state = []
st = False
for d in TCAL:
    if pd.isna(sm[d]):
        state.append(np.nan); continue
    if tx[d] > 1.02 * sm[d]:
        st = True
    elif tx[d] < 0.98 * sm[d]:
        st = False
    state.append(st)
sig = pd.Series(state, index=TCAL)
t7 = daily_targets(sig, '00631L', '0050')
# ensure a target exists on the day before start
TW0 = '2016-01-01'
dprev = TCAL[TCAL < TW0][-1]
if dprev not in t7:
    t7[dprev] = pd.Series({('00631L' if sig[dprev] else '0050'): 1.0})
t7 = {d: v for d, v in t7.items() if d >= dprev}
eq, chg, tr = run(TO[['0050', '00631L']], TC[['0050', '00631L']], t7, TW0, tw=True,
                  susp=TSUSP[['0050', '00631L']])
R['7_tw_taiex_band'] = report(eq, chg)
R['7_tw_taiex_band']['state_on_frac_2016+'] = round(float(sig[sig.index >= TW0].mean()), 3)
eq, chg, _ = run(TO[['0050']], TC[['0050']], {dprev: pd.Series({'0050': 1.0})}, TW0, tw=True,
                 susp=TSUSP[['0050']])
R['BH_0050'] = report(eq, chg)
eq, chg, _ = run(TO[['00631L']], TC[['00631L']], {dprev: pd.Series({'00631L': 1.0})}, TW0, tw=True,
                 susp=TSUSP[['00631L']])
R['BH_00631L'] = report(eq, chg)

# 8. Faber sector rotation
SECT = ['XLB', 'XLE', 'XLF', 'XLI', 'XLK', 'XLP', 'XLU', 'XLV', 'XLY']
sme = AC[SECT].reindex(ME)
mom = sme / sme.shift(3) - 1
g = CL['^GSPC'].reindex(ME)
gsma = g.rolling(10).mean()
t8 = {}
for d in ME:
    if pd.isna(gsma[d]) or mom.loc[d].isna().any():
        continue
    if g[d] < gsma[d]:
        t8[d] = pd.Series(dtype=float)
    else:
        top = mom.loc[d].sort_values(ascending=False).index[:3]
        t8[d] = pd.Series(1 / 3, index=top)
eq, chg, tr = run(AO[SECT], AC[SECT], t8, US0, rf=RF)
R['8_faber_sector'] = report(eq, chg, tr)
R['8_faber_sector']['note'] = 'changes = rebalances where target set/cash state changed; rebalance_trades_full counts every monthly rebalance'

# 9. HFEA
uo, uc = synth_lev('SPY', 3, 'UPRO', '2009-06-25')
to_, tc_ = synth_lev('TLT', 3)
O9 = pd.DataFrame({'UPRO': uo, 'TMF': to_}); C9 = pd.DataFrame({'UPRO': uc, 'TMF': tc_})
H0 = '2003-01-01'
qe = [d for d in ME if d.month in (3, 6, 9, 12) and d >= CAL[CAL < H0][-1]]
t9 = {d: pd.Series({'UPRO': 0.55, 'TMF': 0.45}) for d in qe}
eq, chg, tr = run(O9, C9, t9, H0, rf=RF)
R['9_hfea'] = report(eq, chg, tr)
R['9_hfea']['note'] = 'changes counts only the initial allocation (target constant); rebalance_trades_full = quarterly rebalances'

json.dump(R, open((sys.argv[2] if len(sys.argv) > 2 else '/home/claude/indep/results.json'), 'w'), indent=1)
for k, v in R.items():
    f, i, o = v['full'], v['IS'], v['OOS']
    print(f"{k:28s} full {f['cagr']:6.2f}/{f['mdd']:7.2f}  IS {i['cagr']:6.2f}/{i['mdd']:7.2f}  "
          f"OOS {o['cagr']:6.2f}/{o['mdd']:7.2f}  chg {f['changes']:4d} (IS {i['changes']}, OOS {o['changes']})"
          + (f"  trades {v['rebalance_trades_full']}" if 'rebalance_trades_full' in v else ''))
