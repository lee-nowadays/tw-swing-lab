"""市場監控儀表板（網站首頁）的數字：每天收盤後由 daily 算好，整包存在 kv 的 "dashboard"。

全部從資料庫裡已有的資料算：全市場日K（寬度、類股、異常個股）、三大法人、月營收、類股指數、美股。
compute(...) 只吃 DataFrame，方便用假資料測；build_and_store 讀資料庫、算、存。

手動重算（例如剛上線還沒等到收盤）：python -m twswing.web.dashboard [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.analysis.panel import build_panel
from twswing.analysis.regime import compute_regime
from twswing.data.adjust import adjustment_factors

SERIES_DAYS = 250
LIQUID_TURNOVER = 50_000_000
# 「加權指數 vs 一般股票」：基期前 20 日平均成交值 2,000 萬以上的普通股才算（排除幾乎沒成交的股票），固定值不調
EQ_MIN_TURNOVER = 20_000_000
EQ_PERIODS = (60, 120, 250)
# 52 週新高：首頁家數和選股表「距 52 週高」同一個口徑：上市滿 250 個交易日，收盤（還原）≥ 近 250 天最高收盤
H52_DAYS = 250
LIMIT = 0.095  # 漲跌停：跳動單位的關係，實際落在 9.5%～10%
REVENUE_COMPLETE = 0.95  # 最新月份家數不到上個月的 95% 算還沒收齊（和每日更新的 freshness 一樣）
INDUSTRY_CSV = Path(__file__).resolve().parents[3] / "data" / "industry.csv"


def r(x, n=4):
    if x is None:
        return None
    try:
        if pd.isna(x):
            return None
    except (TypeError, ValueError):
        pass
    return round(float(x), n)


def series(s: pd.Series, n=4, days=SERIES_DAYS):
    s = s.iloc[-days:]
    return [r(v, n) for v in s.to_numpy()]


def usual_turnover(TO: pd.DataFrame, C: pd.DataFrame) -> pd.Series:
    """今天以前 20 日的平均成交值，用來看今天是平常的幾倍。只算上市（第一次有收盤）以後的日子，不到 15 天的留空：
    TO 沒資料的日子是 0，剛上市的會被還沒上市的那幾天拉低、變成假的爆量。停牌的日子照舊算 0。"""
    before = TO.where(C.notna().cumsum() > 0).iloc[-21:-1]
    return before.mean().where(before.notna().sum() >= 15)


def no_dividend_close(raw: pd.DataFrame, actions: pd.DataFrame | None) -> pd.DataFrame:
    """只還原分割、減資，不還原除息的收盤價：要跟加權指數（價格指數，不含股息）比的時候用，和個股頁的相對大盤同一個做法。"""
    out = raw.copy()
    if actions is None or actions.empty:
        return out
    acts = actions[actions["kind"] != "dividend"] if "kind" in actions else actions
    for sid, a in acts.groupby(acts["stock_id"].astype(str)):
        if sid in out:
            out[sid] = out[sid] * adjustment_factors(pd.Series(out.index), a)
    return out


def top_moves(ret: pd.Series, turnover: pd.Series, up: bool, free: pd.Series | None = None, k: int = 10) -> pd.Index:
    """漲（跌）最多的前 k 檔。漲停、跌停的一律當同名次，照成交值排：9.96% 和 9.65% 都是漲停，差別只是跳動單位。
    free：沒有漲跌幅限制的（剛上市頭 5 天），照真的漲跌排。"""
    move = ret if up else -ret
    capped = move.clip(upper=LIMIT)
    if free is not None:
        capped = capped.where(~free.reindex(ret.index, fill_value=False), move)
    return pd.DataFrame({"move": capped, "to": turnover.reindex(ret.index)}).sort_values(
        ["move", "to"], ascending=False, kind="stable").index[:k]


def compute(prices, actions, inst, revenue, stocks, us, indices=None, credit=None, chips=None) -> dict:
    stocks = stocks.copy()
    stocks["stock_id"] = stocks["stock_id"].astype(str)
    panel = build_panel(prices, actions, inst if inst is not None and not inst.empty else None,
                        revenue if revenue is not None and not revenue.empty else None, stocks)
    dates = [str(d) for d in panel.dates]
    out: dict = {"date": dates[-1], "dates": dates[-SERIES_DAYS:]}
    ind = dict(zip(stocks["stock_id"], display_industry(stocks)))
    common = panel.stocks()
    C = panel.close[common]
    H = panel.high[common]
    L = panel.low[common]
    raw = panel.raw_close[common]
    TO = panel.turnover[common]
    ret = C / C.shift(1) - 1
    nobs = C.notna().cumsum()
    fresh = nobs <= 5  # 上市頭 5 天沒有漲跌幅限制
    liquid = TO.rolling(20, min_periods=15).mean() >= LIQUID_TURNOVER

    # ---------- 大盤 ----------
    m = panel.market
    out["taiex"] = {
        "close": series(m, 2), "ma50": series(m.rolling(50).mean(), 2), "ma200": series(m.rolling(200).mean(), 2),
        "open": series(panel.open["TAIEX"], 2), "high": series(panel.high["TAIEX"], 2),
        "low": series(panel.low["TAIEX"], 2),
    }
    tw_ret = m / m.shift(1) - 1
    out["taiex_index"] = series((1 + tw_ret.fillna(0).iloc[-SERIES_DAYS:]).cumprod() * 100, 2)
    # 加權指數不含股息，一般股票也要用不含股息的，不然一般股票每年白贏一個殖利率
    C_px = no_dividend_close(raw, actions)
    out["eq_vs_index"] = {"min_turnover": EQ_MIN_TURNOVER,
                          "periods": {str(k): equal_vs_index(C_px, TO, m, k) for k in EQ_PERIODS if len(C) > k}}

    # ---------- 寬度 ----------
    br = {}
    for n in (20, 50, 200):
        ma = C.rolling(n, min_periods=n).mean()
        valid = ma.notna() & C.notna()
        br[f"above{n}"] = series(((C > ma) & valid).sum(axis=1) / valid.sum(axis=1).replace(0, np.nan) * 100, 1)
    traded = ret.notna()
    adv = (ret > 0.0001).sum(axis=1)
    dec = (ret < -0.0001).sum(axis=1)
    br["adv"] = series(adv, 0)
    br["dec"] = series(dec, 0)
    br["unch"] = series(traded.sum(axis=1) - adv - dec, 0)
    net = (adv - dec)
    br["ad_line"] = series(net.iloc[-SERIES_DAYS:].cumsum(), 0)
    ratio = net / traded.sum(axis=1).replace(0, np.nan) * 1000
    br["mcclellan"] = series(ratio.ewm(span=19, adjust=False).mean() - ratio.ewm(span=39, adjust=False).mean(), 1)
    hi250 = high_52w(C)
    lo250 = high_52w(-C).mul(-1)
    nh = ((C >= hi250) & hi250.notna()).sum(axis=1)
    nl = ((C <= lo250) & lo250.notna()).sum(axis=1)
    br["new_high"] = series(nh, 0)
    br["new_low"] = series(nl, 0)
    br["hl_universe"] = series(hi250.notna().sum(axis=1), 0)
    up_to = TO.where(ret > 0.0001).sum(axis=1)
    br["up_volume_pct"] = series(up_to / TO.where(traded).sum(axis=1).replace(0, np.nan) * 100, 1)
    lim_up = ((ret >= LIMIT) & ~fresh).sum(axis=1)
    lim_dn = ((ret <= -LIMIT) & ~fresh).sum(axis=1)
    br["limit_up"] = series(lim_up, 0)
    br["limit_down"] = series(lim_dn, 0)
    out["breadth"] = br

    # 燈號的分項（重算，和每日更新同一套）
    reg = compute_regime(panel)
    out["regime"] = {k: series(reg[k], 1) for k in ("score", "trend", "breadth", "uptrend", "breadth_momentum")
                     if k in reg.columns}
    out["regime"]["light"] = list(reg["light"].iloc[-SERIES_DAYS:])

    # ---------- 成交值、波動 ----------
    tot = TO.sum(axis=1)
    out["turnover"] = {
        "total": series(tot / 1e8, 1),  # 億
        "vs20": series(tot / tot.rolling(20).mean(), 2),
        "top10_share": series(TO.apply(lambda row: row.nlargest(10).sum(), axis=1) / tot.replace(0, np.nan) * 100, 1),
        "tsmc_share": series(TO["2330"] / tot * 100, 1) if "2330" in TO else None,
    }
    lr = np.log(m / m.shift(1))
    stock_lr = np.log(C / C.shift(1))
    r20 = C / C.shift(20) - 1
    out["vol"] = {
        "taiex_20d": series(lr.rolling(20).std() * np.sqrt(252) * 100, 1),
        "taiex_60d": series(lr.rolling(60).std() * np.sqrt(252) * 100, 1),
        "median_stock_20d": series((stock_lr.rolling(20).std() * np.sqrt(252) * 100).where(liquid).median(axis=1), 1),
        "dispersion_20d": series(r20.where(liquid).std(axis=1) * 100, 1),
    }

    # ---------- 法人（金額 = 股數 × 收盤） ----------
    if panel.foreign_net is not None:
        px = panel.raw_close.reindex(columns=panel.foreign_net.columns)
        fn = panel.foreign_net * px
        tn = panel.trust_net * px
        dealer = _wide_inst(inst, "dealer_net", panel.dates).reindex(columns=panel.foreign_net.columns) * px
        cover = panel.foreign_net.notna().sum(axis=1)
        gap = inst_gap(panel.foreign_net)  # 沒收齊的日子：當天的數字空白，排行和連買天數只算收齊的日子
        fnf, tnf = fn[~gap], tn[~gap]
        out["flows"] = {
            "coverage": series(cover, 0),
            "foreign": series((fn.sum(axis=1) / 1e8).mask(gap), 2),
            "trust": series((tn.sum(axis=1) / 1e8).mask(gap), 2),
            "dealer": series((dealer.sum(axis=1) / 1e8).mask(gap), 2),
        }
        full = cover >= 0.8 * full_count(cover)
        full_days = [str(d) for d in cover.index[full]]
        out["flows"]["full_since"] = full_days[0] if full_days else None
        last = panel.dates[-1]
        f1, t1 = fn.loc[last], tn.loc[last]
        if gap.iloc[-1]:
            f1, t1 = f1 * np.nan, t1 * np.nan
        f5 = fnf.iloc[-5:].sum()
        t5 = tnf.iloc[-5:].sum()
        ts = _streak(panel.trust_net[~gap]).iloc[-1]
        fs = _streak(panel.foreign_net[~gap]).iloc[-1]

        def top(s, k=10, asc=False):
            s = s.dropna()
            s = s[s.index.isin(common) | s.index.str.startswith("00")]
            s = s.sort_values(ascending=asc).head(k)
            return [{"id": i, "name": panel.names.get(i, ""), "ind": ind.get(i, ""), "v": r(v / 1e8, 2),
                     "ret": r(ret[i].iloc[-1] * 100, 2) if i in ret else None} for i, v in s.items()]
        out["flows"]["top_foreign_buy_1d"] = top(f1)
        out["flows"]["top_foreign_sell_1d"] = top(f1, asc=True)
        out["flows"]["top_foreign_buy_5d"] = top(f5)
        out["flows"]["top_foreign_sell_5d"] = top(f5, asc=True)
        out["flows"]["top_trust_buy_5d"] = top(t5)
        out["flows"]["top_trust_sell_5d"] = top(t5, asc=True)
        cand = ts[(ts >= 3)].index
        streaks = sorted(((i, int(ts[i]), t5.get(i, np.nan)) for i in cand if i in common),
                         key=lambda x: (-x[1], -(x[2] if pd.notna(x[2]) else 0)))[:12]
        out["flows"]["trust_streaks"] = [{"id": i, "name": panel.names.get(i, ""), "ind": ind.get(i, ""), "days": d,
                                          "v5": r(v / 1e8, 2)} for i, d, v in streaks]
        out["flows"]["foreign_streak_count"] = {"buy3": int((fs >= 3).sum()),
                                                "sell3": int((fs <= -3).sum())}
        by_ind = pd.DataFrame({"f1": f1, "t1": t1, "f5": f5, "t5": t5})
        by_ind = by_ind[by_ind.index.isin(common)]
        by_ind["ind"] = [ind.get(i, "未分類") for i in by_ind.index]
        out["flows_by_ind"] = {k: {c: r(v / 1e8, 2) for c, v in row.items()}
                               for k, row in by_ind.groupby("ind")[["f1", "t1", "f5", "t5"]].sum().iterrows()}
        if gap.iloc[-1]:
            for row in out["flows_by_ind"].values():
                row["f1"] = row["t1"] = None
        out["flows"]["foreign_pct_turnover"] = series(
            # 加權指數那列有時帶著全市場成交值（備援來源），不能再加一次
            (fn.sum(axis=1) / panel.turnover.drop(columns="TAIEX", errors="ignore").sum(axis=1) * 100).mask(gap), 2)

    # ---------- 類股 ----------
    last_i = -1
    ma50 = C.rolling(50, min_periods=50).mean()
    ma200 = C.rolling(200, min_periods=200).mean()
    share = TO.div(tot, axis=0)
    rows = []
    heat = {}
    groups: dict[str, list[str]] = {}
    for s in common:
        groups.setdefault(ind.get(s, "未分類"), []).append(s)
    hdays = 40
    for g, ids in sorted(groups.items()):
        ids = [i for i in ids if i in C.columns]
        if len(ids) < 5:
            continue
        def gret(k):
            rr = (C[ids].iloc[-1] / C[ids].iloc[-1 - k] - 1)
            # 權重用這段期間開始前 20 天的成交值：用最近 20 天的話，剛爆量大漲的會自己把權重撐大
            w = TO[ids].iloc[:-k].iloc[-20:].mean()
            ok = rr.notna() & (w > 0)
            return (r(rr.median() * 100, 2), r((rr[ok] * w[ok]).sum() / w[ok].sum() * 100, 2) if ok.any() else None)
        v50 = ma50[ids].iloc[-1].notna()
        v200 = ma200[ids].iloc[-1].notna()
        sh = share[ids].sum(axis=1)
        a50 = ((C[ids] > ma50[ids]) & ma50[ids].notna()).sum(axis=1) / ma50[ids].notna().sum(axis=1).replace(0, np.nan) * 100
        heat[g] = [r(v, 0) for v in a50.iloc[-hdays:]]
        rows.append({
            "ind": g, "n": len(ids),
            "r1": gret(1), "r5": gret(5), "r20": gret(20), "r60": gret(60),
            "above50": r(((C[ids].iloc[-1] > ma50[ids].iloc[-1]) & v50).sum() / max(v50.sum(), 1) * 100, 0),
            "above200": r(((C[ids].iloc[-1] > ma200[ids].iloc[-1]) & v200).sum() / max(v200.sum(), 1) * 100, 0),
            "nh": int(((C[ids].iloc[-1] >= hi250[ids].iloc[-1]) & hi250[ids].iloc[-1].notna()).sum()),
            "nl": int(((C[ids].iloc[-1] <= lo250[ids].iloc[-1]) & lo250[ids].iloc[-1].notna()).sum()),
            "share": r(sh.iloc[-1] * 100, 2), "share_vs20": r(sh.iloc[-1] / sh.iloc[-21:-1].mean(), 2),
            "share_vs60": r(sh.iloc[-1] / sh.iloc[-61:-1].mean(), 2),
        })
    out["sectors"] = rows
    out["sector_heat"] = {"dates": dates[-hdays:], "rows": heat}

    # ---------- 個股異常、領頭羊 ----------
    lastret = ret.iloc[-1]
    to20 = usual_turnover(TO, C)
    spike = TO.iloc[-1] / to20
    # 成交值排行也列 ETF，所以每一列直接從全部的股票拿，不是只有普通股
    etfs = [c for c in panel.close.columns if c.startswith("00") and c not in C]
    etf_to = panel.turnover[etfs]
    times = pd.concat([spike, etf_to.iloc[-1] / usual_turnover(etf_to, panel.close[etfs])])
    def info(i):
        c, was = panel.close[i].iloc[-1], panel.close[i].iloc[[-2, -6]].to_numpy()
        return {"id": i, "name": panel.names.get(i, ""), "ind": "ETF" if i in etfs else ind.get(i, ""),
                "close": r(panel.raw_close[i].iloc[-1], 2), "ret": r((c / was[0] - 1) * 100, 2),
                "to": r(panel.turnover[i].iloc[-1] / 1e8, 2), "spike": r(times.get(i), 1), "ret5": r((c / was[1] - 1) * 100, 2)}
    liq_last = liquid.iloc[-1]
    lr_, to1 = lastret[liq_last & lastret.notna()], TO.iloc[-1]
    out["movers"] = {
        "up": [info(i) for i in top_moves(lr_, to1, up=True, free=fresh.iloc[-1])],
        "down": [info(i) for i in top_moves(lr_, to1, up=False, free=fresh.iloc[-1])],
        "spikes": [info(i) for i in spike[(spike >= 3) & (lastret.abs() >= 0.05) & (TO.iloc[-1] >= 1e8)]
                   .sort_values(ascending=False).head(15).index],
        "turnover_top": [info(i) for i in pd.concat([to1, etf_to.iloc[-1]]).nlargest(15).index],
        "limit_up": [info(i) for i in lastret[(lastret >= LIMIT) & ~fresh.iloc[-1]].sort_values(ascending=False).index[:30]],
    }
    mom = (C.shift(5) / C.shift(126) - 1).iloc[-1][liq_last].dropna()
    leaders = mom[mom >= mom.quantile(0.9)]
    mix = pd.Series([ind.get(i, "未分類") for i in leaders.index]).value_counts()
    out["leaders"] = {
        "n": int(len(leaders)),
        "mix": {k: int(v) for k, v in mix.items()},
        "hhi": r(((mix / mix.sum()) ** 2).sum(), 3) if len(mix) else None,
        "above50": r(((C[leaders.index].iloc[-1] > ma50[leaders.index].iloc[-1])).mean() * 100, 0) if len(leaders) else None,
        "top": [dict(info(i), mom=r(mom[i] * 100, 1)) for i in leaders.sort_values(ascending=False).index[:15]],
    }

    # ---------- 月營收 ----------
    if revenue is not None and not revenue.empty:
        try:
            out["revenue"] = revenue_shown(revenue, stocks, ind, panel, C)
        except Exception as ex:  # noqa: BLE001
            out["revenue_error"] = repr(ex)

    # ---------- 證交所類股指數 ----------
    if indices is not None and not indices.empty:
        try:
            out["indices"] = indices_view(indices, out["date"])
        except Exception as ex:  # noqa: BLE001
            out["indices_error"] = repr(ex)

    # ---------- 美股 ----------
    if us is not None and not us.empty:
        try:
            out["us"] = us_view(us, m, panel)
        except Exception as ex:  # noqa: BLE001
            out["us_error"] = repr(ex)

    # ---------- 籌碼：期貨選擇權法人、買賣權比、融資、借券 ----------
    if chips or (credit is not None and not credit.empty):
        try:
            from twswing.web.chips import market_view
            out["chips"] = market_view(credit, chips or {}, panel, panel.names, ind)
        except Exception as ex:  # noqa: BLE001
            out["chips_error"] = repr(ex)

    # ---------- 選股表（另外存，不放進首頁那包） ----------
    try:
        from twswing.web.stockpage import screener_view
        out["_screener"] = screener_view(panel, stocks, inst, revenue, credit)
    except Exception as ex:  # noqa: BLE001
        out["screener_error"] = repr(ex)
    return out


def indices_view(indices: pd.DataFrame, day: str) -> list[dict]:
    """證交所的類股指數（名稱以「類指數」結尾）：今天、5 日、20 日漲跌。歷史不夠的欄位是 None。"""
    w = indices.pivot_table(index="date", columns="name", values="close", aggfunc="last").sort_index()
    w = w[w.index <= day]
    if w.empty or w.index[-1] != day:
        return []
    today = indices[(indices["date"] == day)].set_index("name")
    rows = []
    for name in w.columns:
        if not name.endswith("類指數") or "報酬" in name or "日報酬" in name:
            continue
        col = w[name].dropna()
        if col.empty or col.index[-1] != day:
            continue
        def chg(k):
            return r((col.iloc[-1] / col.iloc[-1 - k] - 1) * 100, 2) if len(col) > k else None
        rows.append({"name": name.removesuffix("類指數"), "close": r(col.iloc[-1], 2),
                     "r1": r(today.loc[name, "change_pct"], 2) if name in today.index else chg(1),
                     "r5": chg(5), "r20": chg(20), "days": int(len(col))})
    return sorted(rows, key=lambda x: -(x["r1"] if x["r1"] is not None else -999))


def norm_industry(col: pd.Series) -> pd.Series:
    """上市、上櫃的產業名稱寫法不同（電子通路業／電子通路類），合成一個；空白當未分類。"""
    raw = col.fillna("").astype(str).str.strip()
    names = set(raw)
    def one(x):
        if not x:
            return "未分類"
        if x.endswith("類"):
            x = x[:-1]
        if not x.endswith("業") and x + "業" in names:
            x = x + "業"
        return x
    return raw.map(one)


@lru_cache(maxsize=1)
def industry_table(path: str | None = None) -> dict[str, str]:
    """data/industry.csv（證交所、櫃買中心公開的上市櫃公司基本資料）：代號 → 產業別。讀不到就是空的。"""
    try:
        df = pd.read_csv(path or INDUSTRY_CSV, dtype=str).dropna(subset=["stock_id", "industry"])
    except (OSError, ValueError, KeyError):
        return {}
    df["industry"] = df["industry"].str.strip()
    df = df[df["industry"] != ""]
    return dict(zip(df["stock_id"].str.strip(), df["industry"]))


def display_industry(stocks: pd.DataFrame, table: dict[str, str] | None = None) -> pd.Series:
    """顯示用的產業別（類股、法人依類股、同業、營收依產業、選股表）：data/industry.csv 優先，
    沒有的才用資料庫的產業別。只給人看和同產業比較，普通股的判斷不看這個。"""
    base = norm_industry(stocks["industry"])
    t = industry_table() if table is None else table
    fromcsv = stocks["stock_id"].astype(str).str.strip().map(t)
    return fromcsv.where(fromcsv.notna(), base)


def high_52w(C: pd.DataFrame) -> pd.Series:
    """每天的近 250 個交易日最高收盤；上市不滿 250 個交易日的是 NaN（首頁新高家數、選股表距 52 週高共用）。"""
    age = C.notna().cumsum().gt(0).cumsum()  # 第一次有收盤起算的交易日數
    return C.rolling(H52_DAYS, min_periods=1).max().where(age >= H52_DAYS)


def equal_vs_index(C: pd.DataFrame, TO: pd.DataFrame, market: pd.Series, days: int,
                   min_turnover: float = EQ_MIN_TURNOVER) -> dict:
    """「加權指數 vs 一般股票」：基期（days 個交易日前）那天有收盤、基期前 20 日平均成交值夠的普通股，
    每檔各自從基期抱到每一天的累積報酬，取中位數；另算等權平均（每檔放一樣多的錢，每天調回一樣多）。
    基期後才上市的不算；中途下市、停牌的停在最後一個收盤，不會突然把線拉上拉下。基期＝100。"""
    b = len(C) - 1 - days
    liquid = TO.iloc[max(0, b - 19):b + 1].mean() >= min_turnover
    ids = C.columns[C.iloc[b].notna() & liquid.reindex(C.columns, fill_value=False)]
    P = C[ids].iloc[b:]
    cum = P.ffill() / P.iloc[0]
    alive = P.notna().iloc[::-1].cummax().iloc[::-1]  # 之後還有收盤＝還沒下市
    Pf = P.ffill().where(alive)  # 停牌那幾天當沒漲跌，復牌那天的漲跌照算；下市後不算
    daily = (Pf / Pf.shift(1) - 1).iloc[1:]
    ew = pd.concat([pd.Series([1.0], index=P.index[:1]), (1 + daily.mean(axis=1).fillna(0)).cumprod()])
    mk = market.iloc[b:]
    return {"start": str(P.index[0]), "n": int(len(ids)), "dates": [str(d) for d in P.index],
            "taiex": series(mk / mk.iloc[0] * 100, 2, days + 1),
            "median": series(cum.median(axis=1) * 100, 2, days + 1),
            "mean": series(ew * 100, 2, days + 1)}


def _wide_inst(inst, col, dates):
    i = inst.copy()
    i["stock_id"] = i["stock_id"].astype(str)
    return i.pivot(index="date", columns="stock_id", values=col).reindex(dates).astype(float)


def full_count(n: pd.Series) -> float:
    """每天的家數裡，「收齊的一天」大約幾家：至少三天到過的家數。只看最多的那天的話，
    哪天來源多給了一批，之後正常的日子全部會被當成沒收齊。"""
    return n.nlargest(3).iloc[-1]


def inst_gap(net: pd.DataFrame) -> pd.Series:
    """每天三大法人是不是沒收齊（整天沒有，或少一個市場）：True 的日子不能當成買賣 0。

    跟前 5 天比，也跟「開始有全市場資料」之後的正常家數比（連續好幾天都少也看得出來）。
    再早以前本來就只有一部分股票，照常顯示（網頁用灰底標出來），所以不能只跟歷史最多的家數比。"""
    n = net.notna().sum(axis=1)
    if not n.any():
        return n > 0
    usual = full_count(n)
    since_full = (n >= 0.8 * usual).cummax()
    before = n.shift(1).rolling(5, min_periods=1).max().clip(upper=usual)
    return (n == 0) | (n < 0.8 * before) | (since_full & (n < 0.8 * usual))


def _streak(net: pd.DataFrame) -> pd.DataFrame:
    """連續買超天數（正）／賣超天數（負）。"""
    sign = np.sign(net.fillna(0))
    out = np.zeros(sign.shape)
    arr = sign.to_numpy()
    for t in range(arr.shape[0]):
        if t == 0:
            out[t] = arr[t]
        else:
            same = (arr[t] == np.sign(out[t - 1])) & (arr[t] != 0)
            out[t] = np.where(same, out[t - 1] + arr[t], arr[t])
    return pd.DataFrame(out, index=net.index, columns=net.columns)


def revenue_metrics(revenue: pd.DataFrame) -> tuple[int, int | None, pd.DataFrame, pd.DataFrame]:
    """每檔最新一個月的營收、年增、月增、近 3 月年增、加速度、是否 12 個月新高、去年同月。
    回傳（最新月份、上個月份、每檔一列的表、月份×股票的營收寬表）。"""
    rev = revenue.copy()
    rev["stock_id"] = rev["stock_id"].astype(str)
    rev["ym"] = rev["revenue_year"] * 100 + rev["revenue_month"]
    latest = int(rev["ym"].max())
    prev = int(rev.loc[rev["ym"] < latest, "ym"].max()) if (rev["ym"] < latest).any() else None
    w = rev.pivot_table(index="ym", columns="stock_id", values="revenue", aggfunc="last").sort_index()
    def ym_shift(ym, k):
        y, mth = divmod(ym, 100)
        t = y * 12 + (mth - 1) - k
        return (t // 12) * 100 + t % 12 + 1
    def get(ym):
        return w.loc[ym] if ym in w.index else pd.Series(dtype=float)
    cur = get(latest).dropna()
    ly = get(ym_shift(latest, 12))
    if "revenue_last_year" in rev.columns:  # 交易所公布的去年同月優先，沒有才用自己存的
        # 欄位剛加上時整欄是空的，讀出來是 object，要先轉成數字
        rev["revenue_last_year"] = pd.to_numeric(rev["revenue_last_year"], errors="coerce")
        rep = rev[rev["ym"] == latest].dropna(subset=["revenue_last_year"]).drop_duplicates("stock_id", keep="last")
        ly = rep.set_index("stock_id")["revenue_last_year"].combine_first(ly)
    ly = pd.to_numeric(ly, errors="coerce")
    ly = ly.where(ly > 0)  # 去年同月是 0 的不算年增
    pm = get(ym_shift(latest, 1))
    s3 = sum(get(ym_shift(latest, k)) for k in range(3))
    s3ly = sum(get(ym_shift(latest, 12 + k)) for k in range(3))
    yoy = cur / ly - 1
    mom = cur / pm - 1
    yoy3 = s3 / s3ly - 1
    prior_yoy = pd.concat([get(ym_shift(latest, k)) / get(ym_shift(latest, 12 + k)) - 1 for k in (1, 2, 3)], axis=1).mean(axis=1)
    accel = yoy - prior_yoy
    hist12 = w.loc[[y for y in (ym_shift(latest, k) for k in range(12)) if y in w.index]]
    # 不滿 12 個月的不知道是不是新高：留空，不能寫成「不是」
    full = hist12.notna().sum().reindex(cur.index) >= 12
    high12 = (cur >= hist12.max().reindex(cur.index)).astype("boolean").where(full)
    df = pd.DataFrame({"rev": cur, "yoy": yoy, "mom": mom, "yoy3": yoy3, "accel": accel, "high12": high12})
    df["ly"] = ly.reindex(df.index)
    return latest, prev, df[df["rev"].notna()], w


def _rev_cov(latest, reported_common: int, prev_n, expected: int, today: str) -> dict:
    """月營收收齊沒：跟當天有成交的普通股家數比，次月 10 日前算公布中（同 sources.revenue_coverage）。"""
    from twswing.web.sources import revenue_coverage
    try:
        y, m = int(str(latest)[:4]), int(str(latest)[-2:])
    except (TypeError, ValueError):
        return {"complete": prev_n is None or reported_common >= prev_n * REVENUE_COMPLETE}
    c = revenue_coverage({(y, m): reported_common}, expected or None, today)
    return {"complete": c["complete"], "status": c["status"], "expected": c["expected"], "deadline": c["deadline"]}


def revenue_view(revenue, stocks, ind, panel, C) -> dict:
    latest, prev, df, w = revenue_metrics(revenue)
    cur = df["rev"]
    common = set(panel.stocks())
    df = df[df.index.isin(common)].copy()
    df["ind"] = [ind.get(i, "未分類") for i in df.index]
    df["name"] = [panel.names.get(i, "") for i in df.index]
    df["ret20"] = [(C[i].iloc[-1] / C[i].iloc[-21] - 1) if i in C.columns else np.nan for i in df.index]
    has_yoy = df["yoy"].notna()

    def rows(sub):
        return [{"id": i, "name": x["name"], "ind": x["ind"], "rev": r(x["rev"] / 1e8, 2), "yoy": r(x["yoy"] * 100, 1),
                 "mom": r(x["mom"] * 100, 1), "yoy3": r(x["yoy3"] * 100, 1), "accel": r(x["accel"] * 100, 1),
                 "high12": bool(x["high12"]) if pd.notna(x["high12"]) else None, "ret20": r(x["ret20"] * 100, 1)}
                for i, x in sub.iterrows()]
    # 去年同月太小的（基期低，年增動輒幾千 %）不放進加速、創高名單
    big = df[(df["rev"] >= 1e8) & has_yoy & (df["ly"] >= 5e7)]
    by_ind = []
    for g, sub in df[has_yoy].groupby("ind"):
        if len(sub) < 3:
            continue
        sub_all = df[df["ind"] == g]
        both = sub[sub["rev"].notna()]
        tot_yoy = both["rev"].sum() / (both["rev"] / (1 + both["yoy"])).sum() - 1
        by_ind.append({"ind": g, "n_yoy": int(len(sub)), "n_all": int(len(sub_all)),
                       "pos_pct": r((sub["yoy"] > 0).mean() * 100, 0), "median_yoy": r(sub["yoy"].median() * 100, 1),
                       "total_yoy": r(tot_yoy * 100, 1), "high12": int(sub["high12"].sum())})
    semi = df[(df["ind"] == "半導體業") & has_yoy]
    ex_tsmc = semi.drop(index="2330", errors="ignore")
    prev_n = int(w.loc[prev].notna().sum()) if prev is not None and prev in w.index else None
    return {
        "latest_month": latest, "prev_month": prev,
        "reported": int(len(cur)), "reported_common": int(len(df)), "with_yoy": int(has_yoy.sum()),
        "prev_reported": prev_n, **_rev_cov(latest, len(df), prev_n, int(C.iloc[-1].notna().sum()), str(panel.dates[-1])),
        "pos_yoy_pct": r((df.loc[has_yoy, "yoy"] > 0).mean() * 100, 1),
        "median_yoy": r(df.loc[has_yoy, "yoy"].median() * 100, 1),
        "high12_count": int(df["high12"].fillna(False).sum()),
        "accel_top": rows(big.sort_values("accel", ascending=False).head(15)),
        "decel_top": rows(big.sort_values("accel").head(10)),
        "highs": rows(df[df["high12"].fillna(False) & (df["rev"] >= 1e8) & ~(df["ly"] < 5e7)]
                      .sort_values("yoy", ascending=False).head(20)),
        "by_ind": sorted(by_ind, key=lambda x: -(x["median_yoy"] or -999)),
        "semi_ex_tsmc_yoy": r((ex_tsmc["rev"].sum() / (ex_tsmc["rev"] / (1 + ex_tsmc["yoy"])).sum() - 1) * 100, 1)
        if len(ex_tsmc) else None,
        "tsmc": rows(df.loc[["2330"]]) if "2330" in df.index else [],
    }


def before_month(revenue: pd.DataFrame, ym: int) -> pd.DataFrame:
    """比 ym（年月）早的營收：公布期間，還沒公布的公司先看這裡面最新的一個月。"""
    return revenue[revenue["revenue_year"] * 100 + revenue["revenue_month"] < ym]


def revenue_shown(revenue, stocks, ind, panel, C) -> dict:
    """市場頁的月營收。公布期間（次月 10 日前還沒收齊）比例、中位數、排行、創高名單整份留在上個月：早公布的那幾家
    不能代表全部，也不能兩個月混在一起。新的月份收了幾家放 pending；台積電是單一公司，公布了就用新的，標出月份。"""
    new = revenue_view(revenue, stocks, ind, panel, C)
    old = before_month(revenue, new["latest_month"])
    if new.get("status") != "publishing" or old.empty:
        return new
    out = revenue_view(old, stocks, ind, panel, C)
    out["pending"] = {k: new[k] for k in ("latest_month", "reported", "reported_common", "prev_reported", "expected",
                                          "deadline", "status", "complete")}
    out["tsmc_month"] = new["latest_month"] if new["tsmc"] else out["latest_month"]
    out["tsmc"] = new["tsmc"] or out["tsmc"]
    return out


def us_view(us, taiex, panel) -> dict:
    us = us.copy()
    px = us.pivot(index="date", columns="stock_id", values="adj_close").sort_index()
    out = {"date": str(px.index[-1]), "dates": [str(d) for d in px.index[-SERIES_DAYS:]]}
    for t in ("QQQ", "SPY"):
        if t not in px:
            continue
        p = px[t].dropna()
        # 200 日線和今天頁的規則同一個算法：收盤價，不還原股息；報酬、波動、回落用還原價
        pc = us[us["stock_id"] == t].set_index("date")["close"].sort_index().reindex(p.index)
        ma = pc.rolling(200).mean()
        lr = np.log(p / p.shift(1))
        out[t] = {
            "close": series(pc, 2), "ma200": series(ma, 2),
            "dist200": r((pc.iloc[-1] / ma.iloc[-1] - 1) * 100, 2),
            "slope200": r((ma.iloc[-1] / ma.iloc[-21] - 1) * 100, 2),
            "dd": series((p / p.rolling(252, min_periods=1).max() - 1) * 100, 1),
            "vol20": r(lr.iloc[-20:].std() * np.sqrt(252) * 100, 1),
            "vol60": r(lr.iloc[-60:].std() * np.sqrt(252) * 100, 1),
            "ret1": r((p.iloc[-1] / p.iloc[-2] - 1) * 100, 2),
            "ret5": r((p.iloc[-1] / p.iloc[-6] - 1) * 100, 2),
        }
    if "QQQ" in px and "SPY" in px:
        rs = px["QQQ"] / px["SPY"]
        out["qqq_spy"] = series(rs / rs.iloc[-SERIES_DAYS] * 100, 2)
        out["qqq_spy_50d"] = r((rs.iloc[-1] / rs.iloc[-51] - 1) * 100, 2)
    # 美股 d 日 → 下一個台股交易日
    if "QQQ" in px:
        q = px["QQQ"].pct_change()
        tw_dates = pd.Index([str(d) for d in panel.dates])
        o = panel.open["TAIEX"]
        c = panel.market
        gap = (o / c.shift(1) - 1)
        cc = (c / c.shift(1) - 1)
        pairs = []
        for d, v in q.dropna().items():
            k = tw_dates.searchsorted(str(d), side="right")
            if k < len(tw_dates):
                pairs.append((str(d), tw_dates[k], v, gap.iloc[k], cc.iloc[k]))
        pr = pd.DataFrame(pairs, columns=["us", "tw", "q", "gap", "cc"]).drop_duplicates("tw", keep="last").dropna()
        last = pr.iloc[-250:]
        beta = np.polyfit(last["q"], last["cc"], 1)[0] if len(last) > 30 else None
        out["overnight"] = {
            "n": int(len(last)),
            "corr_cc": r(last["q"].corr(last["cc"]), 2), "corr_gap": r(last["q"].corr(last["gap"]), 2),
            "beta_cc": r(beta, 2),
            "beta_gap": r(np.polyfit(last["q"], last["gap"], 1)[0], 2) if len(last) > 30 else None,
            "scatter": [[r(a * 100, 2), r(b * 100, 2)] for a, b in zip(last["q"], last["cc"])],
            "last_q": r(q.iloc[-1] * 100, 2),
        }
        roll = pr.set_index("tw")
        out["overnight"]["corr60"] = [r(v, 2) for v in roll["q"].rolling(60).corr(roll["cc"]).iloc[-SERIES_DAYS:]]
        out["overnight"]["corr60_dates"] = list(roll.index[-SERIES_DAYS:])
    return out


def load(engine, day: str | None = None, store=None):
    """從資料庫讀算儀表板要的資料。有設 MIRROR_DB 就從本機鏡像讀日K，省 Neon 傳輸量。"""
    from sqlalchemy import func, select

    from twswing.web import chips, daily, db
    if day is None:
        day = db.read_df(engine, select(func.max(db.prices.c.date).label("d"))
                         .where(db.prices.c.stock_id == "TAIEX"))["d"].iloc[0]
    src = daily.panel_engine(engine, day)
    since = (date.fromisoformat(day) - timedelta(days=daily.KEEP_DAYS)).isoformat()
    q = lambda t: db.read_df(src, select(t).where(t.c.date >= since).where(t.c.date <= day))  # noqa: E731
    return dict(
        prices=q(db.prices),
        actions=db.read_df(src, select(db.corporate_actions).where(db.corporate_actions.c.date <= day)),
        inst=q(db.institutional),
        revenue=db.read_df(src, select(db.month_revenue).where(
            db.month_revenue.c.date >= (date.fromisoformat(day) - timedelta(days=800)).isoformat())),
        stocks=db.read_df(engine, select(db.stocks)),
        us=db.read_df(engine, select(db.us_prices).where(db.us_prices.c.date >= since)),
        indices=_indices(engine, day),
        **dict(zip(("credit", "chips"), chips.load(store or engine, day))),
    )


def _indices(engine, day: str) -> pd.DataFrame:
    from sqlalchemy import select

    from twswing.web import db
    try:  # 類股指數是新加的表，讀不到就這一塊不顯示
        return db.read_df(engine, select(db.index_daily).where(
            db.index_daily.c.date >= (date.fromisoformat(day) - timedelta(days=60)).isoformat()))
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def clean(x):
    """存進 Postgres 的 JSON 不能有 NaN、numpy 型別。"""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, np.generic):
        x = x.item()
    if isinstance(x, float) and not np.isfinite(x):
        return None
    return x


PART_NAMES = {"screener": "選股資料", "revenue": "月營收", "indices": "類股指數", "us": "美股", "chips": "籌碼"}


def part_errors(out: dict) -> list[str]:
    """哪幾塊沒算出來（其他部分照存）。要寫進更新結果，不然網站會默默留著舊的那一塊。"""
    return [f"市場資料的{PART_NAMES.get(k[:-6], k[:-6])}更新失敗：{v}" for k, v in out.items() if k.endswith("_error")]


def build_and_store(engine, day: str | None = None) -> dict:
    from twswing.web import db
    out = clean(compute(**load(engine, day)))
    out["computed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    scr = out.pop("_screener", None)
    db.set_kv(engine, "dashboard", out)
    if scr:
        scr["computed_at"] = out["computed_at"]
        db.set_kv(engine, "screener", scr)
        print(f"選股表：{len(scr['data'])} 檔，{len(json.dumps(scr, ensure_ascii=False)) // 1024} KB", flush=True)
    for e in part_errors(out):
        print(e, flush=True)
    print(f"市場儀表板：{out['date']}，{len(json.dumps(out, ensure_ascii=False)) // 1024} KB", flush=True)
    return out


def main(argv: list[str] | None = None) -> int:
    from twswing.web import db
    ap = argparse.ArgumentParser(description="重算市場儀表板並存進資料庫")
    ap.add_argument("--date", help="YYYY-MM-DD，空白＝資料庫最新一天")
    args = ap.parse_args(argv)
    engine = db.get_engine()
    db.init_db(engine)
    return 1 if part_errors(build_and_store(engine, args.date)) else 0


if __name__ == "__main__":
    sys.exit(main())
