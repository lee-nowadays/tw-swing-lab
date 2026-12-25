"""美股的市場頁、選股表、個股頁要用的數字。只吃 DataFrame，不連網路、不連資料庫，方便用假資料測。

和台股頁同一套算法（週高點、相對強弱、Beta、爆量），差在：
- 價格、均線、一年高點用收盤價（分割還原、不還原股息），和 QQQ 200 日線規則、券商看到的圖同一個口徑
- 最近一天的漲跌也用收盤價（除息日才會和旁邊的價格、券商一樣）；5 日以上的報酬、相對強弱、Beta、波動用含股息的還原價
- 市場寬度只算標普 500「現在」的成分股：以前的日子也用現在這份名單，被剔除的公司不在裡面，過去會偏樂觀一點
這些都是資訊，不是買賣訊號：美股個股的進場型態回測都輸給直接買 SPY（docs 的美股研究）。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from twswing.data.us_universe import ADRS, ETFS, SECTOR_ETF
from twswing.web.dashboard import SERIES_DAYS, high_52w, r, series, usual_turnover
from twswing.web.stockpage import _beta, _corr, _rs

HEAT_DAYS = 40
KEEP_BARS = 460       # 個股頁：畫 250 天，前面要多 200 天才算得出 200 日線
PERIODS = (60, 120, 250)
JUMP = (0.6, 1.7)     # 一天跌超過四成、漲超過七成：多半是分割但以前的價格沒跟著改（和 us_daily 同一條線）
JUMP_DAYS = 5         # 幾個交易日內跳過的先不列；連續幾天都是新價格就當真
INDEX_LINES = ("SPY", "RSP", "QQQ", "IWM")
GAP = (0.15, 0.4)     # 收盤價和還原價同一天的漲跌差太多：最近幾天差 15%、更早差 40% 以上（特別股息很少到這麼大）
MIN_OBS = 15          # 日均成交、波動至少要有幾天
SPIKE = 2.0           # 今天成交值是平常幾倍以上算爆量


def wide(bars: pd.DataFrame, col: str, days: pd.Index) -> pd.DataFrame:
    return bars.pivot(index="date", columns="stock_id", values=col).reindex(days)


def trading_days(bars: pd.DataFrame, session: str) -> pd.Index:
    """交易日照 SPY：指數、匯率有些假日也有資料，不能混進來。"""
    d = bars.loc[(bars["stock_id"] == "SPY") & (bars["date"] <= session), "date"]
    return pd.Index(sorted(d.unique()), name="date")


def suspicious(C: pd.DataFrame, A: pd.DataFrame | None = None, split: pd.DataFrame | None = None) -> list[str]:
    """分割還沒還原好的，先不列進任何數字。三種看法：最近幾天跳了一大段（分不出是分割還是真的大跌大漲）；
    收盤價和還原價同一天的漲跌差很多（只改了一半）；Yahoo 說那天分割、股價也真的照那個比例跳（以前的價格沒改）。"""
    m = C / C.ffill().shift(1)
    late = m.iloc[-JUMP_DAYS:]
    bad = ((late < JUMP[0]) | (late > JUMP[1])).any()
    if A is not None:
        diff = (m - A / A.ffill().shift(1)).abs()
        bad |= (diff.iloc[-JUMP_DAYS:] > GAP[0]).any() | (diff > GAP[1]).any()
    if split is not None:
        k = split.reindex(index=C.index, columns=C.columns)
        real = (k > 0) & ((k - 1).abs() > 0.2)
        bad |= (real & ((m * k - 1).abs() < 0.12)).any()
    return sorted(bad.index[bad])


def _pct(s, i, k=1):
    v = s.get(i)
    return r(v * 100, k) if v is not None and pd.notna(v) and np.isfinite(v) else None


def compute(bars: pd.DataFrame, universe: list[dict], session: str, names: dict[str, str]) -> dict:
    """bars：stock_id, date, close, adj_close, volume（長表）。universe：us_universe 的名單。
    回傳 { dashboard, screener, used, missing, suspect }。只算 session 當天有收盤的；沒有的列在 missing，不拿舊價頂。"""
    days = trading_days(bars, session)
    if not len(days) or days[-1] != session:
        raise ValueError(f"SPY 沒有 {session} 的收盤")
    info = {x["id"]: x for x in universe}
    want = [*info, *ETFS, *ADRS]
    bars = bars[bars["stock_id"].isin(want)]
    C_all = wide(bars, "close", days)
    fresh = C_all.iloc[-1].notna()
    odd = [i for i in suspicious(C_all, wide(bars, "adj_close", days), wide(bars, "split", days) if "split" in bars else None) if fresh.get(i)]
    if "SPY" in odd:
        raise ValueError("SPY 的價格一天跳了一大段，先不更新")
    used = [i for i in dict.fromkeys(want) if fresh.get(i, False) and i not in odd]
    missing = [i for i in dict.fromkeys(want) if not fresh.get(i, False)]
    C, A, V = C_all[used], wide(bars, "adj_close", days)[used], wide(bars, "volume", days)[used]
    TO = (C * V).fillna(0.0)

    stocks = [i for i in used if i in info]
    sp = [i for i in stocks if info[i]["sp"]]
    ind = {i: info[i]["ind"] for i in stocks}
    Af, Cf = A.ffill(), C.ffill()
    ret1 = A / A.shift(1) - 1

    def ret(k):
        return Af.iloc[-1] / Af.iloc[-1 - k] - 1 if len(Af) > k else pd.Series(np.nan, index=used)

    R = {k: ret(k) for k in (5, 20, 60, 120, 250)}
    R[1] = Cf.iloc[-1] / Cf.iloc[-2] - 1 if len(Cf) > 1 else pd.Series(np.nan, index=used)
    closes = {i: C[i].dropna().to_numpy() for i in used}
    ma_last = {n: pd.Series({i: v[-n:].mean() if len(v) >= n else np.nan for i, v in closes.items()}, dtype=float)
               for n in (20, 50, 200)}
    dist = {n: Cf.iloc[-1] / ma_last[n] - 1 for n in ma_last}
    hi, lo = high_52w(C), -high_52w(-C)
    to20 = (C * V).iloc[-20:]  # 剛上市的只平均上市之後的日子，不滿 15 天不算
    to20 = to20.mean().where(to20.count() >= MIN_OBS)
    spike = TO.iloc[-1] / usual_turnover(TO, C)
    lr = np.log(A / A.shift(1))
    vol20 = (lr.iloc[-20:].std() * np.sqrt(252)).where(lr.iloc[-20:].count() >= MIN_OBS)
    spy_ret = ret1["SPY"]
    beta, corr = _beta(ret1, spy_ret), _corr(ret1, spy_ret)
    mom = Af.iloc[-6] / Af.iloc[-127] - 1 if len(Af) > 127 else pd.Series(np.nan, index=used)
    rs = _rs(mom, pd.Series([i in info for i in used], index=used))

    dash = {"date": session, "dates": list(days[-SERIES_DAYS:]), "n_sp": len(sp), "n_stocks": len(stocks)}
    dash["lines"] = {t: _line(C[t], A[t]) for t in ("SPY", "QQQ", "DIA", "IWM", "RSP") if t in used}
    dash["perf"] = {str(k): _perf(Af, k) for k in PERIODS if len(Af) > k}
    dash["breadth"] = _breadth(C[sp], TO[sp], hi[sp], lo[sp])
    dash["sectors"], dash["sector_heat"] = _sectors(C[sp], TO[sp], hi[sp], lo[sp], R, ma_last, ind, used)

    def row(i):
        return {"id": i, "name": names.get(i, ""), "ind": ind.get(i, ""), "close": r(Cf[i].iloc[-1], 2),
                "ret": _pct(R[1], i, 2), "ret5": _pct(R[5], i, 1), "to": r(TO[i].iloc[-1] / 1e8, 1),
                "spike": r(spike.get(i), 1)}

    day = R[1][stocks].dropna()
    hot = spike[stocks][(spike[stocks] >= SPIKE) & (R[1][stocks].abs() >= 0.03)]
    dash["movers"] = {"up": [row(i) for i in day.nlargest(10).index], "down": [row(i) for i in day.nsmallest(10).index],
                      "spikes": [row(i) for i in hot.sort_values(ascending=False).head(15).index],
                      "turnover_top": [row(i) for i in TO[stocks].iloc[-1].nlargest(15).index]}
    dash["volume_x"] = r(spike[sp].median(), 2)  # 今天大家的成交值是平常幾倍：提早收盤的日子會很低
    m = mom[stocks].dropna()
    top = m[m >= m.quantile(0.9)].sort_values(ascending=False) if len(m) else m
    dash["leaders"] = {"n": len(top), "mix": {k: int(v) for k, v in pd.Series([ind[i] for i in top.index], dtype=object).value_counts().items()},
                       "above50": r((dist[50][top.index] > 0).mean() * 100, 0) if len(top) else None,
                       "top": [{**row(i), "mom": _pct(m, i, 0)} for i in top.index[:15]]}

    rows = []
    for i in used:
        x = info.get(i) or {}
        etf = i in ETFS
        rows.append({
            "id": i, "n": names.get(i, ""), "en": x.get("en") or "", "etf": etf,
            "ind": ind.get(i) or (f"ETF・{ETFS[i][1]}" if etf else "台灣 ADR"), "lev": ETFS[i][2] if etf else None,
            "sp": bool(x.get("sp")), "nd": bool(x.get("nd")), "c": r(Cf[i].iloc[-1], 2),
            "r1": _pct(R[1], i, 2), **{f"r{k}": _pct(R[k], i) for k in (5, 20, 60, 120, 250)},
            "h52": _pct(Cf.iloc[-1] / hi.iloc[-1] - 1, i), "d20": _pct(dist[20], i), "d50": _pct(dist[50], i),
            "d200": _pct(dist[200], i), "rs": r(rs.get(i), 0) if i in info else None, "to": r(to20.get(i) / 1e8, 2),
            "vr": r(spike.get(i), 1), "vol": _pct(vol20, i, 0), "beta": r(beta.get(i), 2), "corr": r(corr.get(i), 2),
        })
    keys = list(rows[0]) if rows else []
    screener = {"date": session, "cols": keys, "data": [[x[k] for k in keys] for x in rows]}
    return {"dashboard": dash, "screener": screener, "used": used, "missing": missing, "suspect": odd}


def _line(c: pd.Series, a: pd.Series) -> dict:
    ma = c.rolling(200).mean()
    lr = np.log(a / a.shift(1))
    return {"close": series(c, 2), "ma50": series(c.rolling(50).mean(), 2), "ma200": series(ma, 2),
            "dist200": r((c.iloc[-1] / ma.iloc[-1] - 1) * 100, 2), "dist50": r((c.iloc[-1] / c.iloc[-50:].mean() - 1) * 100, 2),
            "dd": series((c / c.rolling(252, min_periods=1).max() - 1) * 100, 1),
            "vol20": r(lr.iloc[-20:].std() * np.sqrt(252) * 100, 1),
            "ret1": r((c.iloc[-1] / c.iloc[-2] - 1) * 100, 2) if len(c) > 1 else None,
            **{f"ret{k}": r((a.iloc[-1] / a.iloc[-1 - k] - 1) * 100, 2) if len(a) > k else None for k in (5, 20, 60, 250)}}


def _perf(Af: pd.DataFrame, k: int) -> dict:
    p = Af[[t for t in INDEX_LINES if t in Af]].iloc[-1 - k:]
    return {"dates": list(p.index), **{t: [r(v, 1) for v in p[t] / p[t].iloc[0] * 100] for t in p}}


def _breadth(C, TO, hi, lo) -> dict:
    out = {}
    for n in (20, 50, 200):
        ma = C.rolling(n, min_periods=n).mean()
        ok = ma.notna() & C.notna()
        out[f"above{n}"] = series(((C > ma) & ok).sum(axis=1) / ok.sum(axis=1).replace(0, np.nan) * 100, 1)
    chg = C / C.shift(1) - 1
    traded = chg.notna().sum(axis=1).replace(0, np.nan)
    adv, dec = (chg > 0.0001).sum(axis=1), (chg < -0.0001).sum(axis=1)
    net = adv - dec
    out["adv"], out["dec"] = series(adv, 0), series(dec, 0)
    out["ad_line"] = series(net.iloc[-SERIES_DAYS:].cumsum(), 0)
    ratio = net / traded * 1000
    out["mcclellan"] = series(ratio.ewm(span=19, adjust=False).mean() - ratio.ewm(span=39, adjust=False).mean(), 1)
    # 前 249 天還沒有一年高點可以比：那幾天留空，不是 0 家
    nh, nl = ((C >= hi) & hi.notna()).sum(axis=1), ((C <= lo) & lo.notna()).sum(axis=1)
    known = hi.notna().any(axis=1)
    out["new_high"], out["new_low"] = series(nh.where(known), 0), series(nl.where(known), 0)
    up = TO.where(chg > 0.0001).sum(axis=1)
    out["up_volume_pct"] = series(up / TO.where(chg.notna()).sum(axis=1).replace(0, np.nan) * 100, 1)
    return out


def _sectors(C, TO, hi, lo, R, ma_last, ind, used) -> tuple[list[dict], dict]:
    ma50 = C.rolling(50, min_periods=50).mean()
    tot = TO.sum(axis=1)
    rows, heat = [], {}
    groups: dict[str, list[str]] = {}
    for i in C.columns:
        groups.setdefault(ind[i], []).append(i)
    last = C.iloc[-1]
    for g, ids in groups.items():
        etf = SECTOR_ETF.get(g)
        if not etf:
            continue
        ok = ma50[ids].notna() & C[ids].notna()
        heat[g] = series(((C[ids] > ma50[ids]) & ok).sum(axis=1) / ok.sum(axis=1).replace(0, np.nan) * 100, 0, HEAT_DAYS)
        share = TO[ids].sum(axis=1) / tot.replace(0, np.nan)
        m200 = ma_last[200][ids].dropna()
        rows.append({
            "ind": g, "etf": etf, "n": len(ids),
            # 左邊類股 ETF（照市值加權），右邊成分股的中位數：差很多代表是少數大公司在動
            **{f"r{k}": [_pct(R[k], etf, 2 if k == 1 else 1) if etf in used else None, r(R[k][ids].median() * 100, 2 if k == 1 else 1)]
               for k in (1, 5, 20, 60, 250)},
            "above50": heat[g][-1], "above200": r((last[m200.index] > m200).mean() * 100, 0) if len(m200) else None,
            "nh": int((last[ids] >= hi[ids].iloc[-1]).sum()), "nl": int((last[ids] <= lo[ids].iloc[-1]).sum()),
            "share": r(share.iloc[-1] * 100, 1), "share_vs20": r(share.iloc[-1] / share.iloc[-21:-1].mean(), 2),
        })
    return rows, {"dates": list(C.index[-HEAT_DAYS:]), "rows": heat}


def adr_view(C: pd.Series, fx: float | None, tw: dict[str, tuple[str, float]]) -> list[dict]:
    """ADR 換算成台幣一股多少、比台股貴幾 %。C：ADR 當天收盤；fx：1 美元換幾台幣；tw：台股代號 → (收盤日, 收盤價)。"""
    out = []
    for sid, (name, code, ratio) in ADRS.items():
        c = C.get(sid)
        if c is None or pd.isna(c):
            continue
        day, px = tw.get(code) or (None, None)
        twd = c * fx / ratio if fx else None
        out.append({"id": sid, "name": name, "close": r(c, 2), "ratio": ratio, "tw_id": code, "tw_close": r(px, 2), "tw_date": day,
                    "twd": r(twd, 1), "premium": r((twd / px - 1) * 100, 1) if twd and px else None})
    return out


def detail_bars(row: dict, spy: dict | None, keep: int = SERIES_DAYS) -> list[dict]:
    """個股頁的圖：存起來的整段 → 最近 keep 天的收盤、均線、成交值、相對標普 500。"""
    df = pd.DataFrame({"d": row["d"], "c": row["c"], "v": row["v"]}).set_index("d").astype(float)
    c = df["c"]
    out = pd.DataFrame({"c": c, "raw": c, "to": c * df["v"] / 1e8, **{f"ma{n}": c.rolling(n).mean() for n in (20, 50, 200)}})
    s = pd.Series(dict(zip(spy["d"], spy["c"])), dtype=float) if spy else pd.Series(dtype=float)
    out["rel"] = c / s.reindex(c.index)
    out = out.iloc[-keep:].copy()
    base = out["rel"].dropna()
    out["rel"] = out["rel"] / base.iloc[0] * 100 if len(base) else np.nan
    return [{"d": d, **{k: r(v, 4) for k, v in x.items()}} for d, x in zip(out.index, out.to_dict("records"))]
