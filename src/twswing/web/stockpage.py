"""選股表和個股頁。

- screener_view：每天收盤後和儀表板一起算，每檔一列（報酬、均線、相對強弱、法人、月營收），存成 kv「screener」。
- stock_detail：打開個股頁時才算，從資料庫讀這一檔近兩年的日K、法人、融資券和借券、月營收。
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from twswing.web.dashboard import (
    _rev_cov, _streak, before_month, display_industry, high_52w, inst_gap, r, revenue_metrics, usual_turnover,
)

LIQUID = 50_000_000  # 近 20 日平均成交值 5,000 萬以上才算有流動性
BETA_DAYS = 120
MIN_OBS = 15  # 日均成交、波動至少要有幾天（美股 us_board 同一條）


def _is_etf(sid: str) -> bool:
    return sid.startswith("00")


def _rs(mom: pd.Series, liquid: pd.Series) -> pd.Series:
    """相對強弱：近半年（扣掉最近一週）報酬在有流動性股票裡的百分位，0～99。"""
    base = np.sort(mom[liquid & mom.notna()].to_numpy())
    if len(base) == 0:
        return pd.Series(np.nan, index=mom.index)
    pos = np.searchsorted(base, mom.to_numpy(), side="right") / len(base)
    return pd.Series(np.where(mom.notna(), np.minimum(np.floor(pos * 100), 99), np.nan), index=mom.index)


def _beta(R: pd.DataFrame, M: pd.Series, min_obs: int = 60) -> pd.Series:
    """每檔對加權指數的 beta（日報酬，最近 BETA_DAYS 天，缺的日子不算）。"""
    R = R.iloc[-BETA_DAYS:]
    M = M.reindex(R.index)
    ok = R.notna() & M.notna().to_numpy()[:, None]
    Mm = pd.DataFrame(np.where(ok, M.to_numpy()[:, None], np.nan), index=R.index, columns=R.columns)
    Rm = R.where(ok)
    rc = Rm - Rm.mean()
    mc = Mm - Mm.mean()
    beta = (rc * mc).sum() / (mc ** 2).sum()
    return beta.where(ok.sum() >= min_obs)


def _corr(R: pd.DataFrame, M: pd.Series, min_obs: int = 60) -> pd.Series:
    """每檔和加權指數日報酬的相關係數，和 beta 同一段期間、同樣的日子。相關低時 beta 沒什麼意義。"""
    R = R.iloc[-BETA_DAYS:]
    M = M.reindex(R.index)
    ok = R.notna() & M.notna().to_numpy()[:, None]
    Mm = pd.DataFrame(np.where(ok, M.to_numpy()[:, None], np.nan), index=R.index, columns=R.columns)
    Rm = R.where(ok)
    rc = Rm - Rm.mean()
    mc = Mm - Mm.mean()
    corr = (rc * mc).sum() / np.sqrt((rc ** 2).sum() * (mc ** 2).sum())
    return corr.where(ok.sum() >= min_obs)


def screener_view(panel, stocks: pd.DataFrame, inst: pd.DataFrame | None, revenue: pd.DataFrame | None,
                  credit: pd.DataFrame | None = None) -> dict:
    stocks = stocks.copy()
    stocks["stock_id"] = stocks["stock_id"].astype(str)
    ind = dict(zip(stocks["stock_id"], display_industry(stocks)))
    mkt = dict(zip(stocks["stock_id"], stocks["market"].fillna("")))
    common = set(panel.stocks())
    cols = [c for c in panel.close.columns if c != "TAIEX" and (c in common or _is_etf(c))]
    C = panel.close[cols]
    recent = C.iloc[-5:].notna().any()
    cols = list(recent[recent].index)
    C = C[cols]
    Cf = C.ffill()
    raw = panel.raw_close[cols].ffill()
    TO = panel.turnover[cols]
    last = Cf.iloc[-1]

    def ret(k):
        return last / Cf.iloc[-1 - k] - 1 if len(Cf) > k else pd.Series(np.nan, index=cols)

    # 剛上市的只平均上市之後的日子，不滿 15 天留空；停牌的日子照舊算 0
    to20 = TO.where(C.notna().cumsum() > 0).iloc[-20:]
    to20 = to20.mean().where(to20.count() >= MIN_OBS)
    liquid = to20 >= LIQUID
    hi = high_52w(C).iloc[-1]  # 和首頁 52 週新高同一個口徑：上市不滿 250 個交易日的是空的
    # 均線只算有成交的日子（和個股頁同一個算法）：停牌、分割停止交易那幾天跳過，不會讓之後 200 天都算不出來
    closes = {i: C[i].dropna().to_numpy() for i in cols}
    ma = {n: pd.Series({i: v[-n:].mean() if len(v) >= n else np.nan for i, v in closes.items()}, dtype=float)
          for n in (20, 50, 200)}
    dret = C / C.shift(1) - 1
    lr = np.log(C / C.shift(1))
    vol20 = (lr.iloc[-20:].std() * np.sqrt(252)).where(lr.iloc[-20:].count() >= MIN_OBS)
    m = panel.market
    beta = _beta(dret, m / m.shift(1) - 1)
    corr = _corr(dret, m / m.shift(1) - 1)
    mom = Cf.iloc[-6] / Cf.iloc[-127] - 1 if len(Cf) > 127 else pd.Series(np.nan, index=cols)
    isc = pd.Series([c in common for c in cols], index=cols)
    rs = _rs(mom, liquid & isc)
    vr = TO.iloc[-1] / usual_turnover(TO, C)

    flows = {}
    if panel.foreign_net is not None:
        ok = ~inst_gap(panel.foreign_net)  # 法人沒收齊的日子跳過，連買天數才不會歸零
        px = panel.raw_close.reindex(columns=cols)[ok]
        fsh = panel.foreign_net.reindex(columns=cols)[ok]
        tsh = panel.trust_net.reindex(columns=cols)[ok]
        fv, tv = fsh * px, tsh * px
        flows = {"f5": fv.iloc[-5:].sum(min_count=1), "f20": fv.iloc[-20:].sum(min_count=1),
                 "t5": tv.iloc[-5:].sum(min_count=1), "t20": tv.iloc[-20:].sum(min_count=1),
                 "fs": _streak(fsh.iloc[-60:]).iloc[-1], "ts": _streak(tsh.iloc[-60:]).iloc[-1]}

    rev = pd.DataFrame()
    prior, prior_month = pd.DataFrame(), None  # 公布期間，還沒公布的公司先列上個月的（rvm＝那一列是哪個月）
    rev_month = None
    rev_cov = None
    if revenue is not None and not revenue.empty:
        rev_month, prev_m, rev, w = revenue_metrics(revenue)
        prev_n = int(w.loc[prev_m].notna().sum()) if prev_m is not None and prev_m in w.index else None
        common = panel.stocks()
        n_rep = int(rev.index.isin(common).sum())
        rev_cov = {"reported": n_rep, "prev_reported": prev_n,
                   **_rev_cov(rev_month, n_rep, prev_n, int(panel.close[common].iloc[-1].notna().sum()),
                              str(panel.dates[-1]))}
        old = before_month(revenue, rev_month)
        if rev_cov.get("status") == "publishing" and not old.empty:
            prior_month, _, prior, _ = revenue_metrics(old)
            rev_cov["prior_month"] = prior_month

    cm = pd.DataFrame()
    run = 0
    if credit is not None and not credit.empty:
        from twswing.web.chips import credit_run, stock_metrics
        cm = stock_metrics(credit, panel)
        run = credit_run(credit, panel)

    def g(s, i, k=1, scale=1.0):
        v = s.get(i) if s is not None else None
        return r(v * scale, k) if v is not None and pd.notna(v) and np.isfinite(v) else None

    rows = []
    for i in cols:
        row = {
            "id": i, "n": panel.names.get(i, ""), "ind": "ETF" if _is_etf(i) else ind.get(i, "未分類"),
            "mk": mkt.get(i, ""), "etf": _is_etf(i), "c": g(raw.iloc[-1], i, 2),
            "r1": g(ret(1), i, 2, 100), "r5": g(ret(5), i, 1, 100), "r20": g(ret(20), i, 1, 100),
            "r60": g(ret(60), i, 1, 100), "r120": g(ret(120), i, 1, 100),
            "h52": g(last / hi - 1, i, 1, 100),
            "d20": g(last / ma[20] - 1, i, 1, 100), "d50": g(last / ma[50] - 1, i, 1, 100),
            "d200": g(last / ma[200] - 1, i, 1, 100),
            "rs": g(rs, i, 0), "to": g(to20, i, 2, 1e-8), "vr": g(vr, i, 1),
            "vol": g(vol20, i, 0, 100), "beta": g(beta, i, 2), "corr": g(corr, i, 2),
        }
        if flows:
            for k in ("f5", "f20", "t5", "t20"):
                row[k] = g(flows[k], i, 2, 1e-8)
            row["fs"] = g(flows["fs"], i, 0)
            row["ts"] = g(flows["ts"], i, 0)
        mine = rev if i in rev.index else prior
        if i in mine.index:
            x = mine.loc[i]
            low_base = pd.notna(x["ly"]) and x["ly"] < 5e7
            row.update({"rv": r(x["rev"] / 1e8, 2), "ry": None if low_base else g(x, "yoy", 1, 100),
                        "rm": g(x, "mom", 1, 100), "ry3": None if low_base else g(x, "yoy3", 1, 100),
                        "rh": bool(x["high12"]) if pd.notna(x["high12"]) else None})
            if mine is prior:
                row["rvm"] = prior_month
        if i in cm.index:
            x = cm.loc[i]
            for k, n in (("mb", 0), ("md5", 0), ("mp5", 1), ("mu", 1), ("ssr", 1), ("lb", 0), ("ld5", 0),
                         ("ld20", 0), ("lcov", 1), ("lv5", 2), ("mv5", 2)):
                if k in x.index:
                    row[k] = g(x, k, n)
        rows.append(row)
    keys = list(dict.fromkeys(k for row in rows for k in row))
    # 欄名只寫一次，兩千多檔省掉一半大小
    return {"date": str(panel.dates[-1]), "rev_month": rev_month, "rev_coverage": rev_cov, "cols": keys,
            "credit_date": str(credit["date"].max()) if credit is not None and not credit.empty else None,
            "credit_run": run,  # 融資券連續累積了幾個交易日：5 日變化要 6 天、20 日要 21 天
            "data": [[row.get(k) for k in keys] for row in rows]}


def screener_rows(scr: dict | None) -> list[dict]:
    if not scr:
        return []
    keys = scr["cols"]
    return [dict(zip(keys, v)) for v in scr["data"]]


# ---------- 個股頁 ----------

CREDIT_KEYS = ("m", "s", "l")


def credit_view(rows: list[dict], days: list[str], keep: int = 120) -> dict:
    """個股的融資、融券、借券：排到交易日上（沒資料的日子值是空的，圖在那裡斷開，不會把前後連起來），
    5 日變化照日期找「5 個交易日前那一天」，那天沒資料就是空的（網頁顯示「—」），不往回多數幾筆湊。
    run：從最新一天往回連續有資料的交易日數。"""
    by = {str(x["d"]): x for x in rows}
    if not by:
        return {"series": [], "chg5": None, "run": 0}
    last = max(by)
    cal = sorted({d for d in days if min(by) <= d <= last} | set(by))
    i = cal.index(last)
    run = 0
    for d in reversed(cal[:i + 1]):
        if d not in by:
            break
        run += 1
    chg = None
    if i >= 5 and cal[i - 5] in by:
        a, b = by[last], by[cal[i - 5]]
        chg = {"from": cal[i - 5], **{k: (a[k] - b[k] if a.get(k) is not None and b.get(k) is not None else None)
                                      for k in CREDIT_KEYS}}
    empty = dict.fromkeys((*CREDIT_KEYS, "mu"))
    series = [by.get(d) or {"d": d, **empty} for d in cal][-keep:]
    return {"series": series, "chg5": chg, "run": run}


def stock_detail(engine, sid: str, screener: dict | None, store=None) -> dict | None:
    from sqlalchemy import select

    from twswing.data.adjust import adjust_prices
    from twswing.web import db

    since = (date.today() - timedelta(days=760)).isoformat()
    p = db.read_df(engine, select(db.prices).where(db.prices.c.stock_id.in_([sid, "TAIEX"]))
                   .where(db.prices.c.date >= since).order_by(db.prices.c.date))
    mine = p[p["stock_id"] == sid]
    if mine.empty:
        return None
    acts = db.read_df(engine, select(db.corporate_actions).where(db.corporate_actions.c.stock_id == sid))
    adj = adjust_prices(mine[mine["volume"] > 0], acts).set_index("date")
    tx = p[p["stock_id"] == "TAIEX"].set_index("date")["close"]
    c = adj["adj_close"]
    bars = pd.DataFrame({
        "o": adj["adj_open"], "h": adj["adj_high"], "l": adj["adj_low"], "c": c, "raw": adj["close"],
        "v": adj["volume"] / 1000, "to": adj["turnover"] / 1e8,
        "ma20": c.rolling(20).mean(), "ma50": c.rolling(50).mean(), "ma200": c.rolling(200).mean(),
    })
    # 相對大盤：加權指數是價格指數（不含股息），所以股價也只調整分割、減資這類（不含除息），兩邊才比得起來
    # （獨立審查 a-12：以前用含股息的還原價去除，每年大約多算一個殖利率）
    no_div = acts[acts["kind"] != "dividend"] if not acts.empty and "kind" in acts else acts
    px_only = adjust_prices(mine[mine["volume"] > 0], no_div).set_index("date")["adj_close"]
    bars["rel"] = px_only / tx.reindex(c.index)
    bars = bars.iloc[-250:]
    base = bars["rel"].dropna()
    bars["rel"] = bars["rel"] / base.iloc[0] * 100 if len(base) else np.nan

    inst = db.read_df(engine, select(db.institutional).where(db.institutional.c.stock_id == sid)
                      .where(db.institutional.c.date >= since).order_by(db.institutional.c.date))
    flows = []
    if not inst.empty:
        inst = inst.set_index("date").join(adj["close"].rename("px"), how="left")
        for d, x in inst.iloc[-120:].iterrows():
            px = x["px"]
            flows.append({"d": d, "f": r(x["foreign_net"] * px / 1e8, 3) if pd.notna(px) else None,
                          "t": r(x["trust_net"] * px / 1e8, 3) if pd.notna(px) else None,
                          "dl": r(x["dealer_net"] * px / 1e8, 3) if pd.notna(px) and pd.notna(x["dealer_net"]) else None,
                          "fsh": r(x["foreign_net"] / 1000, 0), "tsh": r(x["trust_net"] / 1000, 0)})

    rv = db.read_df(engine, select(db.month_revenue).where(db.month_revenue.c.stock_id == sid))
    revenue = []
    if not rv.empty:
        rv["ym"] = rv["revenue_year"] * 100 + rv["revenue_month"]
        rv = rv.sort_values(["ym", "date"]).drop_duplicates("ym", keep="last").set_index("ym")
        for ym, x in rv.iterrows():
            y, mth = divmod(int(ym), 100)
            ly = rv["revenue"].get((y - 1) * 100 + mth)
            if "revenue_last_year" in rv.columns and pd.notna(x.get("revenue_last_year")):
                ly = x["revenue_last_year"]
            pm = rv["revenue"].get(ym - 1 if mth > 1 else (y - 1) * 100 + 12)
            revenue.append({"ym": f"{y}-{mth:02d}", "rev": r(x["revenue"] / 1e8, 2),
                            "yoy": r((x["revenue"] / ly - 1) * 100, 1) if ly else None,
                            "mom": r((x["revenue"] / pm - 1) * 100, 1) if pm else None})
        revenue = revenue[-36:]

    info = db.read_df(engine, select(db.stocks).where(db.stocks.c.stock_id == sid))
    name = info["name"].iloc[0] if not info.empty else ""
    industry = display_industry(info).iloc[0] if not info.empty else ""
    picks = db.read_df(engine, select(db.picks.c.date, db.picks.c.reason, db.picks.c.close, db.picks.c.stop)
                       .where(db.picks.c.stock_id == sid)
                       .where(db.picks.c.kind == "stock")  # ETF 換檔規則那列不是選股，不寫「策略選過」
                       .order_by(db.picks.c.date.desc()).limit(20))

    rows = screener_rows(screener)
    me = next((x for x in rows if x["id"] == sid), None)
    group = me["ind"] if me else ("ETF" if _is_etf(sid) else industry)
    peers = sorted((x for x in rows if x["ind"] == group), key=lambda x: -(x.get("to") or 0))[:30]
    if me and me not in peers:
        peers.append(me)

    def cell(v):
        return r(float(v), 4) if isinstance(v, (float, np.floating)) else v

    bar_rows = [{k: cell(v) for k, v in row.items()}
                for row in bars.rename_axis("d").reset_index().to_dict("records")]
    from twswing.web.chips import stock_series
    cr = credit_view(stock_series(store or engine, sid, str(bars.index[0])), [str(d) for d in tx.index])
    return {
        "id": sid, "name": name, "ind": group, "date": str(bars.index[-1]),
        "screener_date": (screener or {}).get("date"),
        "bars": bar_rows,
        "flows": flows, "credit": cr["series"], "credit_chg5": cr["chg5"], "credit_run": cr["run"],
        "revenue": revenue, "metrics": me, "peers": peers,
        "picks": picks.astype(object).where(picks.notna(), None).to_dict("records"),
    }
