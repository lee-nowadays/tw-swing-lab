"""壓力測試共用程式（研究分支專用，不接網站）。

資料：環境變數 STRESS_DATA 指到放 prices.csv、corporate_actions.csv、us_prices.csv、etf.csv.gz、rates.csv.gz 的資料夾。
原始行情不得放進 repo。訊號、成本、引擎都用 main 上的套件（src/twswing），這裡只加「快版」模擬，跟引擎對過數字才用。
"""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from twswing.analysis.etf import EtfRule, EtfStrategy, on_signal, target_assets  # noqa: E402
from twswing.analysis.panel import build_panel  # noqa: E402
from twswing.sim.engine import Book, Costs, Engine, State  # noqa: E402

DATA = Path(os.environ.get("STRESS_DATA", "/home/claude/data"))
LIVE = EtfRule("ma", n=200, band=0.02, on="00631L", off="0050")
IS = ("2015-01-01", "2021-12-31")
OOS = ("2022-01-01", None)


@lru_cache(None)
def tw_panel():
    p = pd.read_csv(DATA / "prices.csv", dtype={"stock_id": str})
    a = pd.read_csv(DATA / "corporate_actions.csv", dtype={"stock_id": str})
    return build_panel(p, a)


@lru_cache(None)
def tw_book():
    return Book(tw_panel())


def run_engine(targets: pd.Series, start=None, end=None, costs: Costs | None = None, capital=500_000):
    """正式引擎（跟網站回測同一支）。targets：每天收盤後決定的標的代號（''=現金）。回傳 (每日淨值, 成交)。"""
    eng = Engine(tw_book(), EtfStrategy(targets), costs or Costs())
    curve, trades = eng.run(State(cash=capital), start, end)
    return pd.Series(dict(curve), dtype=float), trades


@lru_cache(None)
def tw_assets():
    """{代號: DataFrame(open, close)}，還原價，index=日期字串。停牌日 open 是 NaN、close 往前補。"""
    P = tw_panel()
    return {s: pd.DataFrame({"open": P.open[s], "close": P.close[s].ffill()}) for s in ("0050", "00631L", "TAIEX")}


def side_costs(discount=0.6, slippage=0.001, tax=0.001, commission=0.001425, extra=0.0):
    """回傳 (買進一邊比例, 賣出一邊比例)。不含最低手續費 20 元。"""
    c = commission * discount
    return slippage + c + extra, slippage + c + tax + extra


def switch_curve(on, A: pd.DataFrame, B: pd.DataFrame | None, buy=None, sell=None, delay=0):
    """快版：收盤後看 on[i]（True 拿 A、False 拿 B；B=None 是現金），第 i+1+delay 天開盤全部換過去。

    回傳 DataFrame：ret（每日報酬）、held（當天收盤拿的是不是 A）、trade（當天有沒有換）。第 0 天沒有部位、報酬 0，
    第 1 天開盤進場（跟引擎一樣）。標的當天沒有開盤價就等到下一個兩邊都有開盤價的日子。
    """
    if buy is None or sell is None:
        b0, s0 = side_costs()
        buy = b0 if buy is None else buy
        sell = s0 if sell is None else sell
    on = np.asarray(on, bool)
    n = len(on)
    ao, ac = A["open"].to_numpy(float), A["close"].to_numpy(float)
    if B is None:
        bo = bc = np.ones(n)
    else:
        bo, bc = B["open"].to_numpy(float), B["close"].to_numpy(float)
    want = np.empty(n, int)
    want[: 1 + delay] = -1
    want[1 + delay:] = on[: n - 1 - delay]
    ok = ~(np.isnan(ao) | np.isnan(bo))
    # 先算「沒有換」的報酬，再逐個換手點修正
    ar = np.ones(n); br = np.ones(n)
    ar[1:] = ac[1:] / ac[:-1]; br[1:] = bc[1:] / bc[:-1]
    held = np.empty(n, int); trade = np.zeros(n, bool)
    cur = -1
    chg = np.flatnonzero(np.r_[True, want[1:] != want[:-1]] | ~ok | np.r_[False, ~ok[:-1]])
    held[:] = -9
    pos = 0
    idx = list(chg) + [n]
    for k, i in enumerate(chg):
        if want[i] != cur and want[i] >= 0 and ok[i]:
            cur = want[i]; trade[i] = True
        held[i: idx[k + 1]] = cur
    prev = np.r_[-1, held[:-1]]
    g = np.where(held == 1, ar, np.where(held == 0, br, 1.0))
    t = np.flatnonzero(trade)
    for i in t:
        g_out = 1.0
        if prev[i] == 1:
            g_out = ao[i] / ac[i - 1] * (1 - sell)
        elif prev[i] == 0:
            g_out = bo[i] / bc[i - 1] * ((1 - sell) if B is not None else 1.0)
        if held[i] == 1:
            g_in = ac[i] / ao[i] / (1 + buy)
        else:
            g_in = bc[i] / bo[i] / ((1 + buy) if B is not None else 1.0)
        g[i] = g_out * g_in
    return pd.DataFrame({"ret": g - 1, "held": held, "trade": trade}, index=A.index)


def mix_curve(w, A: pd.DataFrame, B: pd.DataFrame | None, rebalance="M", buy=None, sell=None):
    """固定比例：w 放 A、1-w 放 B（None=現金），每月（'M'）、每年（'Y'）或每天（'D'）收盤調回，扣換手成本。回傳每日報酬 Series。"""
    if buy is None or sell is None:
        b0, s0 = side_costs(); buy = b0 if buy is None else buy; sell = s0 if sell is None else sell
    idx = pd.Index(A.index.astype(str))
    ra = A["close"].pct_change().fillna(0).to_numpy()
    rb = np.zeros(len(idx)) if B is None else B["close"].pct_change().fillna(0).to_numpy()
    key = {"M": idx.str[:7], "Y": idx.str[:4], "D": idx}[rebalance].to_numpy()
    va, vb = w, 1 - w
    v = 1.0; out = np.zeros(len(idx))
    for i in range(1, len(idx)):
        va *= 1 + ra[i]; vb *= 1 + rb[i]
        tot = va + vb
        if i + 1 < len(idx) and key[i + 1] != key[i]:
            mv = abs(va - w * tot)
            tot2 = tot - mv * ((buy + sell) if B is not None else max(buy, sell))
            va, vb = w * tot2, (1 - w) * tot2
            tot = tot2
        out[i] = tot / v - 1; v = tot
    return pd.Series(out, index=A.index)


def hold_curve(A: pd.DataFrame, buy=None):
    return switch_curve(np.ones(len(A), bool), A, None, buy=buy)["ret"]


def metrics(ret: pd.Series, per_year=250) -> dict:
    """ret：每日報酬（第一筆當作起點那天）。算法跟網站 sim/metrics.py 一樣：年化用日曆天、夏普不扣無風險利率 ×√250。"""
    r = ret.fillna(0.0)
    eq = (1 + r).cumprod()
    eq = eq / eq.iloc[0]
    d0, d1 = pd.Timestamp(eq.index[0]), pd.Timestamp(eq.index[-1])
    yrs = (d1 - d0).days / 365.25
    dd = eq / eq.cummax() - 1
    x = r.iloc[1:]
    under = (dd < 0).astype(int); grp = (under == 0).cumsum()
    return {"start": str(eq.index[0])[:10], "end": str(eq.index[-1])[:10], "total": float(eq.iloc[-1] - 1),
            "cagr": float(eq.iloc[-1] ** (1 / yrs) - 1) if yrs > 0 else np.nan, "mdd": float(dd.min()),
            "sharpe": float(x.mean() / x.std() * np.sqrt(per_year)) if x.std() > 0 else np.nan,
            "vol": float(x.std() * np.sqrt(per_year)),
            "worst_12m": float((eq / eq.shift(per_year) - 1).min()) if len(eq) > per_year else np.nan,
            "longest_underwater_days": int(under.groupby(grp).sum().max())}


def cut(ret: pd.Series, start=None, end=None) -> pd.Series:
    """連續跑、只切出一段（切點前一天收盤當起點）。"""
    idx = ret.index.astype(str)
    i0 = 0 if start is None else max(0, int(np.searchsorted(idx, start)) - 1)
    i1 = len(idx) if end is None else int(np.searchsorted(idx, end, side="right"))
    return ret.iloc[i0:i1]


def fails(m: dict, b: dict, mix: dict | None = None) -> dict:
    """登記檔第 3 節的四條失效標準。m=規則、b=0050（或該市場 1 倍）一直抱、mix=同平均曝險固定比例。"""
    out = {"F1_return": m["cagr"] <= b["cagr"], "F2_sharpe": m["sharpe"] < b["sharpe"],
           "F3_crash": (m["mdd"] < b["mdd"] - 0.10) or (m["mdd"] < -0.50)}
    if mix is not None:
        out["F4_timing"] = m["cagr"] <= mix["cagr"]
    return {k: bool(v) for k, v in out.items()}


def grade(share_failed: float) -> str:
    return "站得住" if share_failed <= 0.10 else ("不穩" if share_failed <= 1 / 3 else "失效")


# ---------- 美股（樣本外市場） ----------
@lru_cache(None)
def us_long():
    return pd.read_csv(DATA / "etf.csv.gz")


@lru_cache(None)
def us_asset(ticker: str) -> pd.DataFrame:
    """含息還原的 open/close（開盤用 adj_close/close 比例還原）。"""
    d = us_long(); d = d[d["ticker"] == ticker].set_index("date").sort_index()
    f = d["adj_close"] / d["close"]
    out = pd.DataFrame({"open": d["open"] * f, "close": d["adj_close"], "raw_close": d["close"]})
    bad = ~(out["open"] > 0)
    out.loc[bad, "open"] = out["close"].shift(1)[bad]
    return out


@lru_cache(None)
def tbill() -> pd.Series:
    r = pd.read_csv(DATA / "rates.csv.gz")
    return r.set_index("date")["dtb3"].astype(float) / 100


def synth_lev(A: pd.DataFrame, lev=2.0, fee=0.01, fin: pd.Series | float | None = None) -> pd.DataFrame:
    """每天調回 lev 倍的合成 ETF。每天扣 fee/252 和 (lev-1)×融資利率/252。fin=None 用美國 3 個月國庫券。"""
    c, o = A["close"], A["open"]
    if fin is None:
        fin = tbill().reindex(A.index).ffill().bfill()
    drag = fee / 252 + (lev - 1) * (fin / 252)
    drag = drag if isinstance(drag, pd.Series) else pd.Series(drag, index=A.index)
    r = lev * (c / c.shift(1) - 1) - drag
    r.iloc[0] = 0.0
    lc = 100 * (1 + r).cumprod()
    lo = lc.shift(1) * (1 + lev * (o / c.shift(1) - 1))
    lo.iloc[0] = 100.0
    return pd.DataFrame({"open": lo, "close": lc})
