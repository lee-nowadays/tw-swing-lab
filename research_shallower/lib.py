"""跌得比較淺的 ETF 規則：共用程式（研究分支專用，不接網站）。規則定義照 PREREG.md 第 1、2 節。

訊號用 main 的 on_signal，還原價用 main 的 build_panel；main 的正式引擎只拿來對帳（check_engine.py）。
原始行情不放進 repo：環境變數 SHALLOW_DATA 指到放行情檔的資料夾。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from twswing.analysis.etf import EtfRule, on_signal  # noqa: E402

DATA = Path(os.environ.get("SHALLOW_DATA", "/home/claude/data"))
TW_COST = {"comm": 0.001425 * 0.6, "min_comm": 20.0, "tax": 0.001, "slip": 0.001}
US_COST = {"comm": 0.0, "min_comm": 0.0, "tax": 0.0, "slip": 0.001}
CAPITAL = 500_000.0
DRIFT = 0.05


# ---------- 資料 ----------
def tw_data():
    from twswing.analysis.panel import build_panel
    p = pd.read_csv(DATA / "prices.csv", dtype={"stock_id": str})
    a = pd.read_csv(DATA / "corporate_actions.csv", dtype={"stock_id": str})
    P = build_panel(p, a)
    f = lambda s: pd.DataFrame({"open": P.open[s].to_numpy(float), "close": P.close[s].ffill().to_numpy(float)},  # noqa: E731
                               index=P.close.index.astype(str))
    return f("TAIEX")["close"], f("00631L"), f("0050")


def synth_2x(A: pd.DataFrame, drag) -> pd.DataFrame:
    """每天調回 2 倍；drag＝每年扣多少（數字或跟日期對齊的 Series），除以 252 每天扣。跟 research/stress-2x 同一個算法。"""
    c, o = A["close"].to_numpy(float), A["open"].to_numpy(float)
    d = np.broadcast_to(np.asarray(drag, float) / 252, len(c))
    r = np.zeros(len(c)); r[1:] = 2 * (c[1:] / c[:-1] - 1) - d[1:]
    lc = 100 * np.cumprod(1 + r)
    lo = np.full(len(c), 100.0); lo[1:] = lc[:-1] * (1 + 2 * (o[1:] / c[:-1] - 1))
    return pd.DataFrame({"open": lo, "close": lc}, index=A.index)


def us_data(ticker):
    d = pd.read_csv(DATA / "etf.csv.gz"); d = d[d["ticker"] == ticker].set_index("date").sort_index()
    f = d["adj_close"] / d["close"]
    A = pd.DataFrame({"open": d["open"] * f, "close": d["adj_close"]})
    A["open"] = A["open"].where(A["open"] > 0, A["close"].shift(1))
    r = pd.read_csv(DATA / "rates.csv.gz").set_index("date")["dtb3"].astype(float) / 100
    drag = 0.01 + r.reindex(A.index).ffill().bfill()
    return d["close"], synth_2x(A, drag), A


# ---------- 規則：每天收盤後的目標（正二比例, 0050 比例） ----------
def S(T, n, b):
    return on_signal(EtfRule("ma", n=n, band=b), T).to_numpy(bool)


def ma(T, n):
    return T.rolling(n, min_periods=n).mean().to_numpy(float)


def vol(T, d):
    return (np.log(T).diff().rolling(d, min_periods=d).std() * np.sqrt(250)).to_numpy(float)


def pack(w2, w1, ready):
    w2 = np.where(ready, w2, 0.0); w1 = np.where(ready, w1, 1.0)
    return np.column_stack([w2, w1]).round(6)


def r0(T, n=200, b=0.02):
    s = S(T, n, b)
    return pack(np.where(s, 1.0, 0.0), np.where(s, 0.0, 1.0), ~np.isnan(ma(T, n)))


def p_switch(T, on, off):
    s = S(T, 200, 0.02)
    return pack(np.where(s, on[0], off[0]), np.where(s, on[1], off[1]), ~np.isnan(ma(T, 200)))


def p_two(T, short=100, long=200, b=0.02, off=(0.0, 0.0)):
    k = S(T, short, b).astype(int) + S(T, long, b).astype(int)
    return pack(np.choose(k, [off[0], 0.0, 1.0]), np.choose(k, [off[1], 1.0, 0.0]), ~np.isnan(ma(T, max(short, long))))


def p_ens(T, ns=(50, 100, 150, 200, 250), b=0.02, off_cash=False):
    x = np.mean([S(T, n, b) for n in ns], axis=0)
    return pack(x, 0 * x if off_cash else 1 - x, ~np.isnan(ma(T, max(ns))))


def p_stretch(T, trig=0.15, w=0.5):
    s, d = S(T, 200, 0.02), T.to_numpy(float) / ma(T, 200) - 1
    over = np.zeros(len(T), bool); st = False
    for i, x in enumerate(d):
        if x > trig: st = True
        elif x < trig - 0.05: st = False
        over[i] = st
    w2 = np.where(s, np.where(over, w, 1.0), 0.0)
    return pack(w2, 1 - w2, ~np.isnan(ma(T, 200)))


def p_peak(T, trig=0.08, back=0.04):
    s = S(T, 200, 0.02)
    dd = (T / T.rolling(250, min_periods=1).max() - 1).to_numpy(float)
    w2 = np.zeros(len(T)); cut = False
    for i in range(len(T)):
        if not s[i] or (i and not s[i - 1]): cut = False
        elif dd[i] <= -trig and dd[i - 1] > -trig: cut = True
        elif dd[i] >= -back: cut = False
        w2[i] = float(s[i] and not cut)
    return pack(w2, 1 - w2, ~np.isnan(ma(T, 200)))


def p_vol(T, target, days, gate=False):
    v = vol(T, days); cap = np.where(S(T, 200, 0.02), 2.0, 1.0) if gate else np.full(len(T), 2.0)
    ready = ~np.isnan(v) & (~np.isnan(ma(T, 200)) if gate else True)
    e, E = 1.0, np.ones(len(T))
    for i in range(len(T)):
        if ready[i]:
            raw = min(target / v[i], cap[i]); q = np.floor(raw * 4 + 0.5) / 4
            if abs(q - e) >= 0.25 - 1e-9 and abs(raw - e) > 0.2: e = q
        E[i] = e
    return pack(np.maximum(E - 1, 0), np.where(E > 1, 2 - E, E), ready)


def p_ramp(T, width=0.10, daily=False, off_cash=False):
    d = T.to_numpy(float) / ma(T, 200) - 1
    wk = pd.to_datetime(pd.Index(T.index.astype(str))).to_period("W-SUN")
    look = np.ones(len(T), bool) if daily else np.r_[wk[1:] != wk[:-1], False]
    w2, w1 = np.zeros(len(T)), np.ones(len(T)); a, b = 0.0, 1.0
    for i in range(len(T)):
        if look[i] and not np.isnan(d[i]):
            a = np.floor(np.clip((d[i] + 0.02) / width, 0, 1) * 4 + 0.5) / 4
            b = 0.0 if off_cash and d[i] < -0.02 else 1 - a
        w2[i], w1[i] = a, b
    return pack(w2, w1, ~np.isnan(ma(T, 200)))


def versions():
    """{編號: [(名稱, 函式 T→目標)…]}，第一個是主版本，其他是鄰近設定。P13 另外算。"""
    V = {}
    on = lambda a: (a, 1 - a)  # noqa: E731
    sw = lambda o, f: (lambda T: p_switch(T, o, f))  # noqa: E731
    V["P1"] = [("主", sw(on(.5), (0, 1)))] + [(f"正二{int(a*100)}%", sw(on(a), (0, 1))) for a in (.4, .6)]
    V["P2"] = [("主", sw(on(.5), (0, .5)))] + [(f"正二{int(a*100)}%", sw(on(a), (0, .5))) for a in (.4, .6)] \
        + [(f"跌破後0050留{int(k*100)}%", sw(on(.5), (0, k))) for k in (0, .25, .75)]
    V["P3"] = [("主", sw((1, 0), (0, 0))), ("跌破後0050留50%", sw((1, 0), (0, .5)))]
    for k, off in (("P4", (0, 0)), ("P5", (0, .5))):
        two = lambda off=off, **kw: (lambda T: p_two(T, off=off, **kw))  # noqa: E731
        V[k] = [("主", two())] + [(f"短{n}日", two(short=n)) for n in (50, 75, 125)] \
            + [(f"長{n}日", two(long=n)) for n in (175, 225, 250)] + [(f"緩衝{int(b*100)}%", two(b=b)) for b in (.01, .03)]
    for k, c in (("P6", False), ("P7", True)):
        ens = lambda c=c, **kw: (lambda T: p_ens(T, off_cash=c, **kw))  # noqa: E731
        V[k] = [("主", ens())] + [(f"緩衝{int(b*100)}%", ens(b=b)) for b in (.01, .03)] \
            + [("均線" + "/".join(map(str, ns)), ens(ns=ns)) for ns in ((100, 150, 200), (100, 200, 300), (60, 120, 240))]
    st = lambda **kw: (lambda T: p_stretch(T, **kw))  # noqa: E731
    V["P8"] = [("主", st())] + [(f"門檻{int(t*100)}%", st(trig=t)) for t in (.10, .20, .25)] \
        + [(f"減碼後正二{int(w*100)}%", st(w=w)) for w in (0, .25, .75)]
    pk = lambda **kw: (lambda T: p_peak(T, **kw))  # noqa: E731
    V["P9"] = [("主", pk())] + [(f"跌{int(t*100)}%減碼", pk(trig=t)) for t in (.06, .10, .12)] \
        + [(f"回到{int(b*100)}%恢復", pk(back=b)) for b in (.02, .06)]
    vv = lambda t, d, g: (lambda T: p_vol(T, t, d, g))  # noqa: E731
    V["P10"] = [("主", vv(.20, 60, False))] + [(f"目標{int(t*100)}%", vv(t, 60, False)) for t in (.15, .25)] \
        + [(f"波動{d}日", vv(.20, d, False)) for d in (20, 120)]
    V["P11"] = [("主", vv(.25, 20, True))] + [(f"目標{int(t*100)}%", vv(t, 20, True)) for t in (.20, .30)] \
        + [(f"波動{d}日", vv(.25, d, True)) for d in (10, 60)]
    rp = lambda **kw: (lambda T: p_ramp(T, **kw))  # noqa: E731
    V["P12"] = [("主", rp())] + [(f"寬度{int(w*100)}%", rp(width=w)) for w in (.06, .14)] \
        + [("每天看", rp(daily=True)), ("線下改抱現金", rp(off_cash=True))]
    return V


# ---------- 模擬 ----------
def simulate(W, A2, A1, cost=TW_COST, start=0, delay=0, capital=CAPITAL):
    """W[i]＝第 i 天收盤後的目標（正二, 0050）；第 i+1+delay 天開盤調整。從第 start 天收盤開始（那天全是現金）。
    回傳 (每日報酬 Series 從 start 那天起、每天有沒有交易 bool 陣列)。"""
    O = np.column_stack([A2["open"], A1["open"]]).astype(float); C = np.column_stack([A2["close"], A1["close"]]).astype(float)
    n = len(O); month = np.array([str(d)[:7] for d in A1.index])
    pos, cash = np.zeros(2), capital
    done = np.zeros(2); eq = np.empty(n - start); eq[0] = capital; traded = np.zeros(n - start, bool); waiting = False
    slip, comm, tax, mn = cost["slip"], cost["comm"], cost["tax"], cost["min_comm"]
    for i in range(start + 1, n):
        op = pos * np.where(np.isnan(O[i]), 1.0, O[i] / C[i - 1])  # 開盤時的市值（沒開盤價就先當不變）
        j = i - 1 - delay
        tgt = W[j] if j >= start else done
        need = waiting or not np.array_equal(tgt, done)
        if not need and month[i] != month[i - 1]:
            tot = pos.sum() + cash
            need = tot > 0 and np.abs(pos / tot - done).max() > DRIFT  # 前一天收盤看偏離多少
        if need:
            tot = op.sum() + cash; diff = tgt * tot - op
            legs = np.abs(diff) > 1.0
            if np.isnan(O[i][legs]).any():
                waiting = True
            else:
                waiting = False
                for k in np.flatnonzero(legs & (diff < 0)):
                    x = -diff[k] if tgt[k] > 0 else op[k]
                    g = x * (1 - slip); cash += g - max(mn, g * comm) - g * tax; op[k] -= x
                buys = np.flatnonzero(legs & (diff > 0)); want = diff[buys].sum()
                for k in buys:  # 花出去的錢含滑價和手續費；錢不夠就照比例縮小
                    spend = min(diff[k], cash * diff[k] / want) if want > 0 else 0.0
                    want -= diff[k]
                    f = spend * comm / (1 + comm); f = max(mn, f)
                    if spend <= f: continue
                    op[k] += (spend - f) / (1 + slip); cash -= spend
                traded[i - start] = legs.any(); done = tgt.copy()
        pos = op * np.where(np.isnan(O[i]), C[i] / C[i - 1], C[i] / O[i])
        eq[i - start] = pos.sum() + cash
    r = np.zeros(n - start); r[1:] = eq[1:] / eq[:-1] - 1
    return pd.Series(r, index=A1.index[start:].astype(str)), traded


def mix(ra, rb, w, c=0.0):
    """兩條報酬線固定比例，每月第一個交易日調回，搬動的金額扣 c。"""
    idx = ra.index; a, b = ra.to_numpy(), (np.zeros(len(ra)) if rb is None else rb.to_numpy())
    va, vb, prev = w, 1 - w, 1.0; out = np.zeros(len(a))
    for i in range(1, len(a)):
        if i > 1 and idx[i][:7] != idx[i - 1][:7]:
            t = va + vb; mv = abs(va - w * t); t -= mv * c; va, vb = w * t, (1 - w) * t
        va *= 1 + a[i]; vb *= 1 + b[i]; out[i] = (va + vb) / prev - 1; prev = va + vb
    return pd.Series(out, index=idx)


# ---------- 績效 ----------
def cut(r, start=None, end=None):
    idx = r.index
    i0 = 0 if start is None else max(0, int(np.searchsorted(idx, start)) - 1)
    i1 = len(idx) if end is None else int(np.searchsorted(idx, end, side="right"))
    x = r.iloc[i0:i1].copy(); x.iloc[0] = 0.0
    return x


def metrics(r):
    eq = (1 + r).cumprod(); d = pd.to_datetime(eq.index); yrs = (d[-1] - d[0]).days / 365.25
    dd = eq / eq.cummax() - 1; x = r.iloc[1:]
    peak = d[0]; longest = 0; top = -1.0
    for t, v in zip(d, eq.to_numpy()):
        if v >= top: longest = max(longest, (t - peak).days if top > 0 else 0); peak, top = t, v
    open_ = (d[-1] - peak).days; longest = max(longest, open_)
    return {"cagr": float(eq.iloc[-1] ** (1 / yrs) - 1), "mdd": float(dd.min()), "mdd_date": str(dd.idxmin()),
            "sharpe": float(x.mean() / x.std() * np.sqrt(250)) if x.std() > 0 else None, "underwater_days": int(longest), "underwater_now_days": int(open_)}


def window_ret(r, a, b):
    """a 收盤到 b 收盤。"""
    x = r[(r.index > a) & (r.index <= b)]
    return float((1 + x).prod() - 1)


def falls(T, th=0.20):
    """加權從高點跌 ≥th 的每一段（高點日, 谷底日, 跌幅）；谷底回升 ≥th 才算結束。"""
    out = []; v = T.to_numpy(float); ix = T.index.astype(str); hi = lo = 0; down = False
    for i in range(1, len(v)):
        if not down:
            if v[i] > v[hi]: hi = i
            elif v[i] <= v[hi] * (1 - th): down, lo = True, i
        else:
            if v[i] < v[lo]: lo = i
            elif v[i] >= v[lo] * (1 + th): out.append((ix[hi], ix[lo], v[lo] / v[hi] - 1)); down, hi = False, i
    if down: out.append((ix[hi], ix[lo], v[lo] / v[hi] - 1))
    return out


def frontier(r_rule, r_1x, cost=TW_COST):
    """兩條固定比例線：R0＋0050、R0＋現金。"""
    side = cost["slip"] + cost["comm"]; both = 2 * side + cost["tax"]
    ws = [k / 20 for k in range(21)]
    return {"R0+0050": [(w, mix(r_rule, r_1x, w, both)) for w in ws], "R0+現金": [(w, mix(r_rule, None, w, side + cost["tax"] / 2)) for w in ws]}


def at_same_mdd(fr, mdd, start=None, end=None):
    """同樣最大跌幅下，固定比例線的年化（兩條取高）。"""
    best = -9.0
    for line in fr.values():
        p = sorted((m["mdd"], m["cagr"]) for m in (metrics(cut(r, start, end)) for _, r in line))
        best = max(best, float(np.interp(mdd, [x for x, _ in p], [y for _, y in p])))
    return best
