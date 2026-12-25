"""H1 資料截斷測試：把資料切到第 D 天重算，跟全資料算的比。用 repo 真的 build_panel／on_signal／Context／StockStrategy／Engine。

    python famH_truncation.py r0                 # R0：每 20 個交易日切一次＋網站 600 天視窗逐日比
    python famH_truncation.py us   [起] [迄]     # 整個 Context（美股約 150 檔，注入分割、停牌、下市）
    python famH_truncation.py syn                # 整個 Context（tests/synthetic.py 80 檔，六種型態、營收、法人）
    python famH_truncation.py control            # 對照：故意放偷看未來的寫法，看測試抓不抓得到
只寫彙總到 scratch/famH/*.json，再由 famH_report.py 合併。
"""
from __future__ import annotations

import dataclasses
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stresslib as S  # noqa: E402

import twswing.analysis.etf as etf_mod  # noqa: E402
import twswing.analysis.patterns as pat_mod  # noqa: E402
import twswing.sim.portfolios as pf_mod  # noqa: E402
import twswing.sim.stock_strategy as ss_mod  # noqa: E402
from twswing.analysis.panel import REVENUE_PUBLISH_LAG_DAYS, build_panel  # noqa: E402
from twswing.analysis.patterns import PatternParams  # noqa: E402
from twswing.sim.engine import LEGACY_FIXES, R5_FIXES  # noqa: E402
from twswing.sim.portfolios import Context, StrategyConfig, new_state, run_portfolio  # noqa: E402
from twswing.status import REMOVED_PATTERN_PARAMS  # noqa: E402

OUT = Path("/home/claude/scratch/famH")
STEP = 20
WINDOW_DAYS = 600  # web/daily.py:48


def save(name, d):
    (OUT / f"{name}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1, default=float))
    print(json.dumps(d, ensure_ascii=False, indent=1, default=float)[:6000])


# ---------- 原始資料組（可以切到第 D 天） ----------
@dataclasses.dataclass
class Raw:
    prices: pd.DataFrame
    actions: pd.DataFrame
    inst: pd.DataFrame | None = None
    revenue: pd.DataFrame | None = None
    stocks: pd.DataFrame | None = None

    def upto(self, d: str, since: str | None = None) -> "Raw":
        p = self.prices[self.prices["date"] <= d]
        i = None if self.inst is None else self.inst[self.inst["date"] <= d]
        if since:
            p = p[p["date"] >= since]
            i = None if i is None else i[i["date"] >= since]
        r = self.revenue
        if r is not None:  # 只留「到 D 天為止已經公布」的：公布月 1 日 + 10 天 <= D
            known = (pd.to_datetime(r["date"]) + pd.Timedelta(days=REVENUE_PUBLISH_LAG_DAYS)).dt.strftime("%Y-%m-%d")
            r = r[known <= d]
        s = self.stocks
        if s is not None and "delisted_on" in s:
            s = s.assign(delisted_on=s["delisted_on"].where(s["delisted_on"].fillna("9999") <= d, None))
        return Raw(p, self.actions[self.actions["date"] <= d], i, r, s)

    def panel(self):
        return build_panel(self.prices, self.actions, self.inst, self.revenue, self.stocks)


# ---------- 比較 ----------
def flat(df_full, df_cut):
    a = df_full.reindex(index=df_cut.index, columns=df_cut.columns)
    return a, df_cut


class Tally:
    def __init__(self):
        self.d = {}
        self.eg = {}

    def add(self, k, n_bad, n, example=None):
        x = self.d.setdefault(k, {"checked": 0, "mismatch": 0, "cuts_with_mismatch": 0, "cuts": 0})
        x["checked"] += int(n); x["mismatch"] += int(n_bad); x["cuts"] += 1; x["cuts_with_mismatch"] += int(n_bad > 0)
        if n_bad and example is not None and len(self.eg.setdefault(k, [])) < 3:
            self.eg[k].append(example)

    def out(self):
        return {"fields": self.d, "examples": self.eg}


def signal_tables(ctx: Context, params: list[PatternParams]):
    out = {}
    for p in params:
        s = pat_mod.signals(ctx.features, p)
        out[p.pattern] = (s.entry.astype(bool), (s.stop / ctx.features.c))
    return out


def compare(full: Context, cut: Context, ft, params, T: Tally, last_only: bool, d: str):
    idx = cut.panel.dates[-1:] if last_only else cut.panel.dates
    # 大盤
    for col in ("etf_on", "light"):
        a, b = full.regime[col].loc[idx].to_numpy(), cut.regime[col].loc[idx].to_numpy()
        T.add(f"大盤 {col}", (a != b).sum(), len(idx), d)
    a, b = full.regime["score"].loc[idx].to_numpy(float), cut.regime["score"].loc[idx].to_numpy(float)
    T.add("大盤 score（差 > 1e-6）", (~((np.abs(a - b) <= 1e-6) | (np.isnan(a) & np.isnan(b)))).sum(), len(idx), d)
    a, b = full.etf_targets.loc[idx].to_numpy(), cut.etf_targets.loc[idx].to_numpy()
    T.add("R0 目標標的", (a != b).sum(), len(idx), d)
    # 股票池
    u1, u0 = cut.features.universe.loc[idx], None
    u0 = full.features.universe.reindex(index=idx, columns=u1.columns, fill_value=False)
    T.add("股票池（成交值前 N 名）", (u0.to_numpy() != u1.to_numpy()).sum(), u1.size, d)
    # 出場均線（用還原價比，跟引擎一樣）
    for n in sorted({p.trail_ma for p in params}):
        b1 = (cut.features.c < cut.features.ma(n)).loc[idx]
        b0 = (full.features.c < full.features.ma(n)).reindex(index=idx, columns=b1.columns)
        T.add(f"收盤跌破 {n} 日線", (b0.to_numpy() != b1.to_numpy()).sum(), b1.size, d)
    # 進場與停損
    ct = signal_tables(cut, params)
    for k, (e1, s1) in ct.items():
        e0, s0 = ft[k]
        e1, s1 = e1.loc[idx], s1.loc[idx]
        e0 = e0.reindex(index=idx, columns=e1.columns).fillna(False).astype(bool)
        s0 = s0.reindex(index=idx, columns=s1.columns)
        T.add(f"{k} 進場", (e0.to_numpy() != e1.to_numpy()).sum(), e1.size, d)
        T.d[f"{k} 進場"]["signals"] = T.d[f"{k} 進場"].get("signals", 0) + int(e1.to_numpy().sum())
        m = e1.to_numpy() & e0.to_numpy()
        x, y = s0.to_numpy()[m], s1.to_numpy()[m]
        T.add(f"{k} 停損÷收盤（差 > 1e-9）", (~((np.abs(x - y) <= 1e-9) | (np.isnan(x) & np.isnan(y)))).sum(), m.sum(), d)


def candidates(ctx, params, i):
    return [c["stock_id"] for c in ctx.stock_strategy(params).candidate_details(i)]


def trades_key(tr):
    return [(t.date, t.sid, t.side, t.reason.split("（訊號日")[0]) for t in tr]


def run_context_test(raw: Raw, cfg: StrategyConfig, params, fixes, lo_i=260, engine_every=5, window=True, step=STEP,
                     part=None, full_hist=True):
    t0 = time.time()
    P = raw.panel()
    full = Context(P, cfg, fixes)
    ft = signal_tables(full, params)
    dates = [str(x) for x in P.dates]
    cuts = list(range(lo_i, len(dates), step))
    if part:
        cuts = cuts[part[0]::part[1]]
    T, W = Tally(), Tally()
    eng_n = eng_bad = eng_trades = 0
    eng_eg = []
    fc, ftr = run_portfolio("breakout", full, new_state("breakout", full), None, None)
    strat_full = full.stock_strategy(params)
    for k, i in enumerate(cuts):
        d = dates[i]
        r = raw.upto(d)
        ctx = Context(r.panel(), cfg, fixes)
        compare(full, ctx, ft, params, T, last_only=not full_hist, d=d)
        a = [c["stock_id"] for c in strat_full.candidate_details(i)]
        b = candidates(ctx, params, len(ctx.panel.dates) - 1)
        T.add("當天候選名單（含順序）", int(a != b), 1, d)
        if k % engine_every == 0:
            c1, t1 = run_portfolio("breakout", ctx, new_state("breakout", ctx), None, None)
            x, y = trades_key([t for t in ftr if t.date <= d]), trades_key(t1)
            eng_n += 1; eng_trades += len(y)
            if x != y:
                eng_bad += 1
                j = next((q for q in range(min(len(x), len(y))) if x[q] != y[q]), min(len(x), len(y)))
                if len(eng_eg) < 5:
                    eng_eg.append({"cut": d, "first_diff": str(x[j:j + 1]) + " vs " + str(y[j:j + 1]),
                                   "equity_ratio": float(c1.iloc[-1] / fc.loc[d])})
        if window:  # 網站：只讀 600 個日曆天的價格（web/daily.py load_panel）
            since = (date.fromisoformat(d) - timedelta(days=WINDOW_DAYS)).isoformat()
            w = Context(raw.upto(d, since).panel(), cfg, fixes)
            compare(full, w, ft, params, W, last_only=True, d=d)
            W.add("當天候選名單（含順序）", int(a != candidates(w, params, len(w.panel.dates) - 1)), 1, d)
    return {"days": len(dates), "stocks": len(P.stocks()), "cuts": len(cuts), "first_cut": dates[cuts[0]], "last_cut": dates[cuts[-1]],
            "truncation": T.out(), "engine": {"cuts": eng_n, "cuts_with_different_trades": eng_bad, "trades_compared": eng_trades,
                                              "examples": eng_eg},
            "live_600day_window_last_row": W.out() if window else None, "seconds": round(time.time() - t0)}


# ---------- 資料 ----------
def us_raw(n=150, seed=1225, start="2008-01-01") -> Raw:
    """S&P 500 個股抽 n 檔（每檔 >= 1,000 天），市場＝^GSPC。Yahoo 的 close 已修分割：
    用 adj_close/close 的跳動推出除息事件，再另外注入分割（1/3 檔數）、停牌、下市，讓還原路徑有東西可測。"""
    cache = OUT / f"us_raw_{n}_{seed}_{start[:4]}.pkl"
    if cache.exists():
        return pd.read_pickle(cache)
    rng = np.random.default_rng(seed)
    parts = [pd.read_csv(f, usecols=["date", "ticker", "open", "high", "low", "close", "adj_close", "volume"])
             for f in sorted((S.DATA / "stocks").glob("stocks_*.csv.gz"))]
    d = pd.concat(parts, ignore_index=True)
    d = d[(d["date"] >= start) & (d["close"] > 0) & (d["open"] > 0)]
    cnt = d.groupby("ticker").size()
    pick = sorted(rng.choice(sorted(cnt[cnt >= 1000].index), n, replace=False))
    d = d[d["ticker"].isin(pick)].drop_duplicates(["ticker", "date"]).sort_values(["ticker", "date"])
    acts, out, info = [], [], []
    for k, (t, g) in enumerate(d.groupby("ticker")):
        g = g.reset_index(drop=True)
        f = (g["adj_close"] / g["close"]).to_numpy(); c = g["close"].to_numpy()
        for j in range(1, len(g)):
            q = f[j - 1] / f[j]  # 除息那天之後係數變大：參考價 / 前收 = f[j-1]/f[j]
            if q < 1 - 0.0008:
                acts.append([t, g["date"][j], "dividend", c[j - 1], c[j - 1] * q])
        vol = g["volume"].astype(float).to_numpy(copy=True)
        delisted = None
        if k % 3 == 0:  # 注入分割：1 拆 4 或 5 併 1；成交股數照交易所原始資料的樣子（分割前的股數少）
            j = int(rng.integers(300, len(g) - 50)); r = [4.0, 0.2, 2.0][k // 3 % 3]
            for col in ("open", "high", "low", "close"):
                g.loc[: j - 1, col] = g.loc[: j - 1, col] * r
            vol[:j] = vol[:j] / r
            for a in acts:
                if a[0] == t and a[1] < g["date"][j]:
                    a[3] *= r; a[4] *= r
            hit = [a for a in acts if a[0] == t and a[1] == g["date"][j]]
            for a in hit:  # 分割和除息同一天：兩筆比率相乘
                a[3] *= r; a[4] *= r
            acts.append([t, g["date"][j], "split", float(g["close"][j - 1]), float(g["close"][j - 1]) / r])
        turn = (vol * g["close"].to_numpy()).copy()
        if k % 5 == 1:  # 停牌：成交量 0
            for _ in range(3):
                j = int(rng.integers(250, len(g) - 30)); m = int(rng.integers(3, 15)); vol[j:j + m] = 0; turn[j:j + m] = 0
        if k % 10 == 2:  # 下市
            j = int(rng.integers(500, len(g) - 20)); delisted = g["date"][j]
            g, vol, turn = g.iloc[:j], vol[:j], turn[:j]
            acts = [a for a in acts if not (a[0] == t and a[1] >= delisted)]
        out.append(pd.DataFrame({"stock_id": t, "date": g["date"], "open": g["open"], "high": g["high"], "low": g["low"],
                                 "close": g["close"], "volume": vol, "turnover": turn}))
        info.append((t, t, True, delisted))
    m = S.us_long(); m = m[(m["ticker"] == "^GSPC") & (m["date"] >= start)]
    out.append(pd.DataFrame({"stock_id": "TAIEX", "date": m["date"], "open": m["open"], "high": m["high"], "low": m["low"],
                             "close": m["close"], "volume": 1, "turnover": 1}))
    raw = Raw(pd.concat(out, ignore_index=True), pd.DataFrame(acts, columns=["stock_id", "date", "kind", "before_price", "after_price"]),
              None, None, pd.DataFrame(info, columns=["stock_id", "name", "is_common", "delisted_on"]))
    pd.to_pickle(raw, cache)
    return raw


def syn_raw(n=80) -> Raw:
    """tests/synthetic.py 的假個股（真的加權＋隨機走勢），另外注入除息、分割。"""
    sys.path.insert(0, str(S.ROOT / "tests"))
    import synthetic  # noqa: PLC0415
    synthetic.MARKET_CSV = str(S.DATA / "prices.csv")
    prices, inst, rev, info = synthetic.fake_universe(n)
    rng = np.random.default_rng(7)
    acts = pd.read_csv(S.DATA / "corporate_actions.csv", dtype={"stock_id": str}).values.tolist()
    prices = prices.sort_values(["stock_id", "date"]).reset_index(drop=True)
    fl = ["open", "high", "low", "close", "volume", "turnover"]
    prices[fl] = prices[fl].astype(float)
    for k, sid in enumerate(info["stock_id"]):
        ix = prices.index[prices["stock_id"] == sid]
        for j in sorted(rng.integers(100, len(ix) - 5, 6)):  # 6 次除息（前收 3%）：把除息日起的價格往下乘
            r = 0.97
            before = float(prices.loc[ix[j - 1], "close"])
            prices.loc[ix[j:], ["open", "high", "low", "close"]] *= r
            acts.append([sid, prices.loc[ix[j], "date"], "dividend", before, before * r])
        if k % 4 == 0:
            j = int(rng.integers(300, len(ix) - 50)); before = float(prices.loc[ix[j - 1], "close"])
            prices.loc[ix[j:], ["open", "high", "low", "close"]] /= 4; prices.loc[ix[j:], "volume"] *= 4
            acts.append([sid, prices.loc[ix[j], "date"], "split", before, before / 4])
    A = pd.DataFrame(acts, columns=["stock_id", "date", "kind", "before_price", "after_price"])
    return Raw(prices, A, inst, rev, info.assign(delisted_on=None))


def cfg_for(top_n, params=None) -> StrategyConfig:
    c = StrategyConfig.load()
    c = dataclasses.replace(c, universe_top_n=top_n)
    if params:
        c.patterns = {p.pattern: p for p in params}
    return c


BREAKOUT = PatternParams("breakout", 50, 0.10, (("n", 60), ("vol", 1.5)))
ALL6 = [BREAKOUT] + [PatternParams.from_dict(v) for v in REMOVED_PATTERN_PARAMS.values()]


# ---------- R0 ----------
def tw_raw() -> Raw:
    return Raw(pd.read_csv(S.DATA / "prices.csv", dtype={"stock_id": str}),
               pd.read_csv(S.DATA / "corporate_actions.csv", dtype={"stock_id": str}))


def test_r0():
    raw = tw_raw(); P = raw.panel(); dates = [str(x) for x in P.dates]
    full = etf_mod.target_assets(S.LIVE, P.market); on = etf_mod.on_signal(S.LIVE, P.market)
    curve, tr = S.run_engine(full)
    T, bad_sig, bad_ret, bad_tr, n_sig = Tally(), 0, 0, 0, 0
    eqr = []
    cuts = list(range(0, len(dates), STEP)) + [len(dates) - 1]
    for k, i in enumerate(cuts):
        d = dates[i]; Q = raw.upto(d).panel()
        t = etf_mod.target_assets(S.LIVE, Q.market)
        T.add("R0 目標標的（D 以前每一天）", (t.to_numpy() != full.iloc[: i + 1].to_numpy()).sum(), i + 1, d)
        for s in ("0050", "00631L"):
            a = P.close[s].iloc[: i + 1].ffill().pct_change().fillna(0); b = Q.close[s].ffill().pct_change().fillna(0)
            T.add(f"{s} 還原日報酬（差 > 1e-9）", (np.abs(a.to_numpy() - b.to_numpy()) > 1e-9).sum(), i + 1, d)
        if k % 5 == 0 and i > 1:
            eng = S.Engine(S.Book(Q), S.EtfStrategy(t), S.Costs())
            c1, t1 = eng.run(S.State(cash=500_000))
            x = [(q.date, q.sid, q.side) for q in tr if q.date <= d]; y = [(q.date, q.sid, q.side) for q in t1]
            T.add("引擎成交（日期、標的、買賣）", int(x != y), 1, d)
            eqr.append(c1[-1][1] / curve.loc[d] - 1)
    # 網站視窗：每一天只看前 600 個日曆天
    m = P.market; W = Tally(); eg = []
    for i in range(1, len(dates)):
        d = dates[i]; since = (date.fromisoformat(d) - timedelta(days=WINDOW_DAYS)).isoformat()
        w = etf_mod.on_signal(S.LIVE, m.loc[since:d])
        bad = bool(w.iloc[-1]) != bool(on.iloc[i])
        W.add("網站 600 天視窗的最後一天訊號", int(bad), 1, d)
        if bad:
            eg.append(d)
    # 緩衝帶裡面最久待幾天（視窗暖身後剩幾天可以找到上一次突破）
    ma = m.rolling(200).mean(); inb = ((m <= ma * 1.02) & (m >= ma * 0.98)).to_numpy()
    run = best = 0
    for x in inb:
        run = run + 1 if x else 0; best = max(best, run)
    wl = [len(m.loc[(date.fromisoformat(d) - timedelta(days=WINDOW_DAYS)).isoformat():d]) for d in dates[600:]]
    save("h1_r0", {"cuts": len(cuts), "truncation": T.out(), "equity_ratio_abs_max": float(np.max(np.abs(eqr))),
                   "live_window": W.out(), "live_window_bad_days": [eg[0], eg[-1], len(eg)] if eg else [],
                   "longest_run_inside_band_days": best, "live_window_trading_days_minmax": [min(wl), max(wl)]})


# ---------- 對照：故意放偷看未來 ----------
def test_control():
    raw = tw_raw(); P = raw.panel(); dates = [str(x) for x in P.dates]
    cuts = list(range(260, len(dates), STEP))
    res = {}

    def leak_next(rule, market, score=None):  # 用隔天收盤
        return ORIG(rule, market.shift(-1).fillna(market), score)

    def leak_center(rule, market, score=None):  # 置中均線
        ma = market.rolling(rule.n, min_periods=rule.n // 2, center=True).mean()
        s = pd.Series(np.where(market > ma * 1.02, 1.0, np.where(market < ma * .98, 0.0, np.nan)), index=market.index)
        return s.ffill().fillna(0).astype(bool)

    def leak_bfill(rule, market, score=None):  # 緩衝帶裡用「之後」的狀態補
        ma = market.rolling(rule.n, min_periods=rule.n).mean()
        s = pd.Series(np.where(market > ma * 1.02, 1.0, np.where(market < ma * .98, 0.0, np.nan)), index=market.index)
        return s.bfill().fillna(0).astype(bool)
    ORIG = etf_mod.on_signal
    for name, fn in (("正常版", ORIG), ("R0 用隔天收盤", leak_next), ("R0 置中均線", leak_center), ("R0 緩衝帶往後補", leak_bfill)):
        full = fn(S.LIVE, P.market); T = Tally()
        for i in cuts:
            Q = raw.upto(dates[i]).panel(); t = fn(S.LIVE, Q.market)
            T.add("最後一天", int(bool(t.iloc[-1]) != bool(full.iloc[i])), 1)
            T.add("D 以前每一天", (t.to_numpy() != full.iloc[: i + 1].to_numpy()).sum(), i + 1)
        res[name] = T.out()["fields"]
    # 個股：改 breakout / top_turnover 的複本
    raw = us_raw(); cfg = cfg_for(60)
    o_break, o_top = pat_mod.PATTERNS["breakout"], pat_mod.top_turnover

    def leak_break(f, p):
        s = o_break[0](f, p); s.entry = s.entry & (f.c.shift(-1) > f.c * 0.98).where(f.c.shift(-1).notna(), True).astype(bool); return s

    def leak_px(f, p):  # 用還原價的絕對價位當門檻（未來除權息會改變它）
        s = o_break[0](f, p); s.entry = s.entry & (f.c > 40); return s

    def leak_top(panel, n=250, days=40):  # 用整段期間的平均成交值排名（事後名單）
        t = panel.turnover[panel.stocks()].mean(); top = set(t.nlargest(n).index)
        return pd.DataFrame({c: c in top for c in panel.stocks()}, index=panel.dates)
    for name, br, tp in (("正常版（個股）", None, None), ("進場看隔天收盤", leak_break, None), ("用還原價絕對價位當門檻", leak_px, None),
                         ("股票池用整段期間的名單", None, leak_top)):
        if br:
            pat_mod.PATTERNS["breakout"] = (br, "x")
        if tp:
            pat_mod.top_turnover = tp
        r = run_context_test(raw, cfg, [BREAKOUT], R5_FIXES, window=False, engine_every=10 ** 9, step=STEP * 10, full_hist=True)
        pat_mod.PATTERNS["breakout"] = o_break; pat_mod.top_turnover = o_top
        res[name] = {k: v for k, v in r["truncation"]["fields"].items() if "進場" in k or "股票池" in k or "候選" in k}
    save("h1_control", res)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "r0":
        test_r0()
    elif cmd == "control":
        test_control()
    elif cmd == "us":
        part = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else None
        fx = sys.argv[4] if len(sys.argv) > 4 else "r5"
        save(f"h1_us_{fx}_{part[0] if part else 'all'}",
             run_context_test(us_raw(), cfg_for(60), [BREAKOUT], R5_FIXES if fx == "r5" else LEGACY_FIXES, part=part))
    elif cmd == "syn":
        part = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else None
        save(f"h1_syn_{part[0] if part else 'all'}",
             run_context_test(syn_raw(), cfg_for(40, ALL6), ALL6, R5_FIXES, part=part))
