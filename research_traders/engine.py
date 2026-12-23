"""交易員公開策略回測：共用引擎（2026-12-23）。

約定（所有策略都一樣，寫在這裡，方便重跑和檢查）：
- 訊號在收盤算出（decide 日），預設「下一個交易日開盤」成交（exec="open"）。
  原作明寫收盤成交的短線策略，另跑 exec="close"（訊號當天收盤成交）。
- 成本：美股每邊 10bp（5bp 手續費/價差＋5bp 滑價）；台股 ETF 買 0.1855%、賣 0.2855%
  （手續費 0.1425%×6 折＋滑價 0.1%，賣再加證交稅 0.1%）。另報成本加倍時的年化。
- 現金：美股空手部位賺 3 個月國庫券（^IRX）；台股空手不計息（保守）。
- 期間：美股 2001-01-01 起（IS 2001–2021、OOS 2022 起），台股 2016-01-01 起（IS 2016–2021、OOS 2022 起）。
- 槓桿 ETF 上市前用合成：每天 k×標的報酬 − (k−1)×國庫券 − 年費 0.95%/252，上市後接真實價格。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

US_SIDE = 0.0010
TW_BUY = 0.001425 * 0.6 + 0.001
TW_SELL = 0.001425 * 0.6 + 0.001 + 0.001
OOS = "2022-01-01"


# ---------------- 資料 ----------------
def load_us(etf_path, rates_path, extra=None):
    """回傳 {ticker: DataFrame(open, high, low, close)}，全部用還原價（adj_close/close 比例套到開高低）。"""
    e = pd.read_csv(etf_path, parse_dates=["date"])
    if extra is not None:
        e = pd.concat([e, extra[~extra.ticker.isin(e.ticker.unique())]], ignore_index=True)
    out = {}
    for t, d in e.groupby("ticker"):
        d = d.set_index("date").sort_index()
        d = d[~d.index.duplicated()]
        k = (d.adj_close / d.close).replace([np.inf, -np.inf], np.nan).fillna(1.0)
        out[t] = pd.DataFrame({"open": d.open * k, "high": d.high * k, "low": d.low * k, "close": d.adj_close})
    r = pd.read_csv(rates_path, parse_dates=["date"]).set_index("date").dtb3
    return out, r


def load_tw(repo):
    p = pd.read_csv(f"{repo}/data/market/prices.csv", parse_dates=["date"])
    ca = pd.read_csv(f"{repo}/data/market/corporate_actions.csv", parse_dates=["date"])
    out = {}
    for sid, d in p.groupby("stock_id"):
        d = d.set_index("date").sort_index()[["open", "high", "low", "close"]].astype(float)
        f = pd.Series(1.0, index=d.index)
        for _, r in ca[ca.stock_id == sid].iterrows():
            f[d.index < r.date] *= r.after_price / r.before_price
        out[sid] = d.mul(f, axis=0)
    return out


def synth_lev(base, k, real=None, rf=None, fee=0.0095):
    """合成 k 倍：real 上市前用合成，之後接真實。回傳 DataFrame(open, close)（open 用合成隔夜近似）。"""
    c = base.close
    r = c.pct_change()
    rfd = (rf.reindex(c.index).ffill().fillna(0) / 100 / 252) if rf is not None else 0.0
    lr = (k * r - (k - 1) * rfd - fee / 252).fillna(0.0)
    if real is not None:
        rr = real.close.pct_change().reindex(c.index)
        first = real.index.min()
        lr = lr.where(c.index <= first, rr.fillna(lr))
    close = (1 + lr).cumprod()
    on = (base.open / c.shift(1) - 1).fillna(0.0) * k
    if real is not None:
        ron = (real.open / real.close.shift(1) - 1).reindex(c.index)
        on = on.where(c.index <= real.index.min(), ron.fillna(on))
    opn = close.shift(1) * (1 + on)
    return pd.DataFrame({"open": opn.fillna(close), "close": close})


# ---------------- 指標 ----------------
def sma(s, n):
    return s.rolling(n).mean()


def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rsi(s, n):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d).clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def atr(df, n):
    pc = df.close.shift(1)
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def latch(entry, exit_):
    """entry 為 True 進場、exit_ 為 True 出場的持有狀態（同一天兩者都成立時：空手→進、持有→出）。"""
    st, cur = np.zeros(len(entry), bool), False
    for i, (a, b) in enumerate(zip(entry.fillna(False).values, exit_.fillna(False).values)):
        if not cur and a:
            cur = True
        elif cur and b:
            cur = False
        st[i] = cur
    return pd.Series(st, index=entry.index)


def month_end(idx):
    """每月最後一個交易日為 True。"""
    s = pd.Series(idx, index=idx)
    return s.groupby(idx.to_period("M")).transform("max") == s


def monthly_hold(flag_at_me, idx):
    """月底決定、維持到下個月底。flag_at_me 只在月底有意義。"""
    me = month_end(idx)
    return flag_at_me.where(me).ffill().fillna(False).astype(bool)


# ---------------- 模擬 ----------------
def simulate(w, px, buy=US_SIDE, sell=US_SIDE, exec_="open", rf=None):
    """w：每個「決定日」收盤後想要的權重（DataFrame，欄＝代號，列＝交易日）。
    exec_="open"：下一日開盤調整；"close"：當天收盤調整。剩下的部位是現金（美股賺國庫券）。
    回傳 (日報酬, 換手次數, 平均曝險)。"""
    idx = w.index
    syms = list(w.columns)
    o = pd.DataFrame({s: px[s].open.reindex(idx) for s in syms})
    c = pd.DataFrame({s: px[s].close.reindex(idx) for s in syms})
    w = w.fillna(0.0)
    rfd = (rf.reindex(idx).ffill().fillna(0) / 100 / 252) if rf is not None else pd.Series(0.0, index=idx)
    if exec_ == "close":
        held = w.shift(1).fillna(0.0)
        cc = (c / c.shift(1) - 1).fillna(0.0)
        r = (held * cc).sum(axis=1) + (1 - held.sum(axis=1)) * rfd
        dw = w - held
    else:
        prev = w.shift(2).fillna(0.0)   # 開盤前的持倉
        new = w.shift(1).fillna(0.0)    # 開盤後的持倉
        on = (o / c.shift(1) - 1).fillna(0.0)
        intra = (c / o - 1).fillna(0.0)
        r_on = (prev * on).sum(axis=1)
        r_in = (new * intra).sum(axis=1)
        r = (1 + r_on) * (1 + r_in) - 1 + (1 - new.sum(axis=1)) * rfd
        dw = new - prev
    cost = (dw.clip(lower=0) * buy).sum(axis=1) + ((-dw).clip(lower=0) * sell).sum(axis=1)
    r = r - cost
    trades = int((dw.abs().sum(axis=1) > 0.02).sum())
    held_now = w.shift(1).fillna(0.0) if exec_ == "open" else w
    return r, trades, cost


def stats(r):
    r = r.dropna()
    if len(r) < 60:
        return None
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    cagr = eq.iloc[-1] ** (1 / yrs) - 1
    mdd = (eq / eq.cummax() - 1).min()
    vol = r.std() * np.sqrt(252)
    sh = r.mean() * 252 / vol if vol > 0 else 0.0
    return {"cagr": round(cagr * 100, 2), "mdd": round(mdd * 100, 1), "sharpe": round(sh, 2)}


def evaluate(w, px, start, buy=US_SIDE, sell=US_SIDE, exec_="open", rf=None):
    """完整評估：全期、IS、OOS、成本加倍、交易次數、在場時間。"""
    w = w[w.index >= pd.Timestamp(start) - pd.Timedelta(days=10)]
    r, n, cost = simulate(w, px, buy, sell, exec_, rf)
    r, cost = r[r.index >= start], cost[cost.index >= start]
    held = (w.shift(1) if exec_ == "open" else w).fillna(0.0).sum(axis=1)
    held = held[held.index >= start]
    r2 = r - cost  # 成本加倍
    yrs = len(r) / 252
    dw = (w.shift(1) - w.shift(2)) if exec_ == "open" else (w - w.shift(1))
    dw = dw[dw.index >= start].fillna(0.0)
    n = int((dw.abs().sum(axis=1) > 0.02).sum())
    return {
        "start": str(pd.Timestamp(start).date()),
        "all": stats(r), "is": stats(r[r.index < OOS]), "oos": stats(r[r.index >= OOS]),
        "cagr_cost2x": stats(r2)["cagr"] if stats(r2) else None,
        "changes": n, "changes_per_year": round(n / yrs, 1) if yrs else None,
        "exposure": round(float(held.clip(upper=5).mean()) * 100, 1),
    }, r


def single(flag, sym):
    return pd.DataFrame({sym: flag.astype(float)})


def run_rebal(targets, px, start, cost=US_SIDE, rf=None, end=None):
    """有漂移的投資組合：targets＝{決定日: Series(代號→權重)}，在決定日的下一個交易日開盤調到目標。
    兩次調整之間各部位隨價格漂移；沒配到的比例是現金（賺國庫券）。回傳 (日報酬, 調整次數, 年換手)。"""
    syms = sorted({s for w in targets.values() for s in w.index})
    idx = None
    for s in syms:
        i = px[s].close.dropna().index
        idx = i if idx is None else idx.union(i)
    idx = idx[(idx >= pd.Timestamp(start) - pd.Timedelta(days=40))]
    if end is not None:
        idx = idx[idx <= end]
    O = pd.DataFrame({s: px[s].open.reindex(idx) for s in syms}).ffill()
    C = pd.DataFrame({s: px[s].close.reindex(idx) for s in syms}).ffill()
    rfd = (rf.reindex(idx).ffill().fillna(0) / 100 / 252).values if rf is not None else np.zeros(len(idx))
    dec = pd.Series(targets).sort_index()
    pending = {}
    pos = list(idx)
    for d, w in dec.items():
        j = idx.searchsorted(d, side="right")
        if j < len(idx):
            pending[idx[j]] = w
    Ov, Cv = O.values, C.values
    val = np.zeros(len(syms))  # 各部位市值
    cash, out, nreb, turn = 1.0, [], 0, 0.0
    started = False
    for k, d in enumerate(idx):
        tot0 = val.sum() + cash
        if k > 0:
            on = np.nan_to_num(Ov[k] / Cv[k - 1], nan=1.0)
            val = val * on
        if d in pending:
            w = pending[d].reindex(syms).fillna(0.0).values
            w = np.where(np.isnan(Ov[k]), 0.0, w)
            tot = val.sum() + cash
            tgt = w * tot
            tv = np.abs(tgt - val).sum()
            val, cash = tgt, tot - tgt.sum() - tv * cost
            if tv / tot > 0.02:
                nreb += 1
            turn += tv / tot
            started = True
        val = val * np.nan_to_num(Cv[k] / Ov[k], nan=1.0)
        cash *= 1 + rfd[k]
        tot1 = val.sum() + cash
        out.append(tot1 / tot0 - 1 if (k > 0 and started) else 0.0)
    r = pd.Series(out, index=idx)
    r = r[r.index >= start]
    yrs = len(r) / 252
    return r, nreb, round(turn / yrs, 2) if yrs else None


def eval_returns(r, nreb=None, turn=None, r_cost2x=None):
    return {"start": str(r.index[0].date()), "all": stats(r), "is": stats(r[r.index < OOS]),
            "oos": stats(r[r.index >= OOS]), "rebalances": nreb, "turnover_per_year": turn,
            "cagr_cost2x": stats(r_cost2x)["cagr"] if r_cost2x is not None else None}


def month_ends(idx):
    me = month_end(idx)
    return list(idx[me.values])
