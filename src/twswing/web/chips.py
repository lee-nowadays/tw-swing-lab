"""籌碼：個股的融資融券、借券賣出，大盤的期貨選擇權法人部位和買賣權比。

資料都是證交所、櫃買中心、期交所每天收盤後免費公布的：
- 融資融券：證交所 MI_MARGN、櫃買 margin/balance（晚上才公布，所以 22:30 再抓一次）
- 借券賣出：證交所 TWT93U、櫃買 margin/sbl
- 台指期、台指選擇權三大法人：期交所 OpenAPI（只有最新一天）；補歷史用 FinMind
- 買賣權比：期交所 OpenAPI（給最近一個多月）

存兩張表：credit（每檔每天一列，單位都是張）、market_chips（每天一列，JSON）。
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd

from twswing.web.sources import Http, field_index, num, tables_of

ID_RE = r"[0-9A-Z]{4,6}"
KEEP_DAYS = 300  # credit 表留多少日曆天（約 200 個交易日）
ROLE = (("外資", "f"), ("投信", "t"), ("自營", "d"))


def _role(name) -> str | None:
    for k, v in ROLE:
        if k in str(name):
            return v
    return None


def _ids(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["stock_id"].str.fullmatch(ID_RE)].drop_duplicates("stock_id") if not df.empty else df


# ---------- 融資融券 ----------

def parse_twse_margin(payload: dict, day: str) -> tuple[pd.DataFrame, dict]:
    """回傳（每檔的融資、融資限額、融券餘額，單位張；上市合計）。
    彙總表欄名重複（融資、融券各一組買進/賣出/餘額），依位置取：6 融資今日餘額、7 融資限額、12 融券今日餘額。"""
    rows, total = [], {}
    for t in tables_of(payload):
        f = t["fields"]
        if "信用交易統計" in t.get("title", "") or (field_index(f, "項目") == 0):
            for r in t["data"]:
                name, bal = str(r[0]), num(r[5]) if len(r) > 5 else None
                if bal is None:
                    continue
                if name.startswith("融資金額"):
                    total["amt"] = round(bal / 1e5, 1)  # 仟元 → 億
                elif name.startswith("融資"):
                    total["lots"] = bal
                elif name.startswith("融券"):
                    total["short"] = bal
            continue
        if field_index(f, "代號") != 0 or len(f) < 13:
            continue
        for r in t["data"]:
            rows.append({"stock_id": str(r[0]).strip(), "date": day,
                         "margin": num(r[6]), "margin_limit": num(r[7]), "short": num(r[12])})
    return _ids(pd.DataFrame(rows, columns=["stock_id", "date", "margin", "margin_limit", "short"])), total


def parse_tpex_margin(payload: dict, day: str) -> pd.DataFrame:
    rows = []
    for t in tables_of(payload):
        f = t["fields"]
        sid, mb, ml, sb = field_index(f, "代號"), field_index(f, "資餘額"), field_index(f, "資限額"), field_index(f, "券餘額")
        if sid is None or mb is None or sb is None:
            continue
        for r in t["data"]:
            rows.append({"stock_id": str(r[sid]).strip(), "date": day, "margin": num(r[mb]),
                         "margin_limit": num(r[ml]) if ml is not None else None, "short": num(r[sb])})
    return _ids(pd.DataFrame(rows, columns=["stock_id", "date", "margin", "margin_limit", "short"]))


# ---------- 借券賣出 ----------

def parse_sbl(payload: dict, day: str) -> pd.DataFrame:
    """證交所 TWT93U、櫃買 sbl 同一種表：前半是融券、後半是借券賣出，借券賣出當日餘額在第 12 欄（股）。"""
    rows = []
    for t in tables_of(payload):
        f = t["fields"]
        if field_index(f, "代號", "股票代號") != 0 or len(f) < 13:
            continue
        for r in t["data"]:
            v = num(r[12])
            rows.append({"stock_id": str(r[0]).strip(), "date": day, "sbl": None if v is None else round(v / 1000, 3)})
    return _ids(pd.DataFrame(rows, columns=["stock_id", "date", "sbl"]))


def fetch_credit(day: str, http: Http) -> tuple[pd.DataFrame, pd.DataFrame, dict, list[str]]:
    y, m, d = day.split("-")
    ymd, slash = f"{y}{m}{d}", f"{y}/{m}/{d}"
    notes, margin, sbl, total = [], [], [], {}
    try:
        tw, total = parse_twse_margin(http.json(
            f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={ymd}&selectType=ALL&response=json"), day)
        margin.append(tw)
    except RuntimeError as exc:
        notes.append(f"上市融資融券：{exc}")
    for url, parse in (
        (f"https://www.tpex.org.tw/www/zh-tw/margin/balance?date={slash}&response=json",
         lambda p: margin.append(parse_tpex_margin(p, day))),
        (f"https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U?date={ymd}&response=json",
         lambda p: sbl.append(parse_sbl(p, day))),
        (f"https://www.tpex.org.tw/www/zh-tw/margin/sbl?date={slash}&response=json",
         lambda p: sbl.append(parse_sbl(p, day))),
    ):
        try:
            parse(http.json(url))
        except RuntimeError as exc:
            notes.append(str(exc))
    def cat(xs):
        xs = [x for x in xs if not x.empty]
        # 同一檔偶爾在上市、上櫃兩邊都列（例如新掛牌的主動式 ETF），只留第一筆，寫資料庫才不會撞主鍵
        return pd.concat(xs, ignore_index=True).drop_duplicates(["stock_id", "date"]) if xs else pd.DataFrame()

    return cat(margin), cat(sbl), total, notes


# ---------- 期貨、選擇權 ----------

def parse_taifex_futures(rows: list[dict], day: str) -> dict:
    """期交所 OpenAPI 三大法人期貨：只取臺股期貨。口數；金額換成億。"""
    ymd = day.replace("-", "")
    out = {}
    for r in rows:
        if str(r.get("Date")) != ymd or str(r.get("ContractCode", "")).strip() != "臺股期貨":
            continue
        k = _role(r.get("Item"))
        if k:
            out[k] = {"oi": num(r.get("OpenInterest(Net)")), "trade": num(r.get("TradingVolume(Net)")),
                      "oi_amt": _yi(num(r.get("ContractValueofOpenInterest(Net)(Thousands)")))}
    return out


def parse_taifex_options(rows: list[dict], day: str) -> dict:
    """臺指選擇權三大法人：買權、賣權各自的淨未平倉口數和金額（億）。"""
    ymd = day.replace("-", "")
    out: dict = {}
    for r in rows:
        if str(r.get("Date")) != ymd or "臺指選擇權" not in str(r.get("ContractCode", "")):
            continue
        k, cp = _role(r.get("Item")), str(r.get("CallPut", "")).upper()
        side = "call" if "CALL" in cp or "買" in cp else "put" if "PUT" in cp or "賣" in cp else None
        if k and side:
            out.setdefault(k, {})[f"{side}_oi"] = num(r.get("OpenInterest(Net)"))
            out[k][f"{side}_amt"] = _yi(num(r.get("ContractValueofOpenInterest(Net)(Thousands)")))
    return out


def parse_pcr(rows: list[dict]) -> dict[str, dict]:
    out = {}
    for r in rows:
        d = str(r.get("Date", ""))
        if not re.fullmatch(r"\d{8}", d):
            continue
        out[f"{d[:4]}-{d[4:6]}-{d[6:]}"] = {"oi": num(r.get("PutCallOIRatio%")), "vol": num(r.get("PutCallVolumeRatio%"))}
    return out


def _yi(thousands):
    return None if thousands is None else round(thousands / 1e5, 2)


def finmind_futures(df: pd.DataFrame) -> dict[str, dict]:
    """FinMind TaiwanFuturesInstitutionalInvestors（TX）→ {date: {f/t/d: {oi, trade, oi_amt}}}。"""
    out: dict = {}
    for r in df.itertuples(index=False):
        k = _role(r.institutional_investors)
        if not k:
            continue
        out.setdefault(str(r.date), {})[k] = {
            "oi": float(r.long_open_interest_balance_volume - r.short_open_interest_balance_volume),
            "trade": float(r.long_deal_volume - r.short_deal_volume),
            "oi_amt": _yi(float(r.long_open_interest_balance_amount - r.short_open_interest_balance_amount)),
        }
    return out


def finmind_options(df: pd.DataFrame) -> dict[str, dict]:
    out: dict = {}
    for r in df.itertuples(index=False):
        k = _role(r.institutional_investors)
        side = "call" if "買" in str(r.call_put) else "put" if "賣" in str(r.call_put) else None
        if not k or not side:
            continue
        x = out.setdefault(str(r.date), {}).setdefault(k, {})
        x[f"{side}_oi"] = float(r.long_open_interest_balance_volume - r.short_open_interest_balance_volume)
        x[f"{side}_amt"] = _yi(float(r.long_open_interest_balance_amount - r.short_open_interest_balance_amount))
    return out


# ---------- 存取 ----------

def trading_days(engine, n: int, until: str | None = None) -> list[str]:
    from sqlalchemy import select

    from twswing.web import db
    p = db.prices
    stmt = select(p.c.date).where(p.c.stock_id == "TAIEX")
    if until:
        stmt = stmt.where(p.c.date <= until)
    stmt = stmt.order_by(p.c.date.desc()).limit(n)
    return sorted(db.read_df(engine, stmt)["date"].astype(str))


def _have_credit(store, days: list[str]) -> tuple[set[str], set[str]]:
    from sqlalchemy import func, select

    from twswing.web import db
    c = db.credit
    df = db.read_df(store, select(c.c.date, func.count(c.c.margin).label("m"), func.count(c.c.sbl).label("s"))
                    .group_by(c.c.date))

    def done(k):
        # 要有平常的八成才算收齊：只收到上市（上櫃沒抓到）也超過 500 檔，那天要再抓
        return set(df.loc[(df[k] > 500) & (df[k] >= df[k].max() * 0.8) & (df["date"] >= days[0]), "date"])
    return done("m"), done("s")


def _chips(store, since: str) -> dict[str, dict]:
    from sqlalchemy import select

    from twswing.web import db
    df = db.read_df(store, select(db.market_chips).where(db.market_chips.c.date >= since))
    return {str(r.date): (r.detail if isinstance(r.detail, dict) else __import__("json").loads(r.detail or "{}"))
            for r in df.itertuples(index=False)}


def _save_chips(store, updates: dict[str, dict]) -> None:
    """market_chips 是 JSON，同一天的不同部分分開抓到，要合併後再存。"""
    from twswing.web import db
    if not updates:
        return
    old = _chips(store, min(updates))
    rows = []
    for d, part in updates.items():
        merged = dict(old.get(d, {}))
        merged.update({k: v for k, v in part.items() if v})
        rows.append({"date": d, "detail": merged})
    db.upsert(store, db.market_chips, rows)


def update(store, days: list[str], http: Http | None = None, verbose: bool = True) -> list[str]:
    """補齊 days 裡還沒有的融資融券、借券；期貨選擇權用期交所 OpenAPI（只有最新一天）和買賣權比。"""
    from twswing.web import db
    http = http or Http()
    notes: list[str] = []
    if not days:
        return notes
    have_m, have_s = _have_credit(store, days)
    chips = _chips(store, days[0])
    updates: dict[str, dict] = {}
    for d in days:
        if d in have_m and d in have_s and "margin" in chips.get(d, {}):
            continue
        margin, sbl, total, n = fetch_credit(d, http)
        if not margin.empty:
            db.upsert(store, db.credit, margin)
        if not sbl.empty:
            db.upsert(store, db.credit, sbl)
        if total:
            _save_chips(store, {d: {"margin": total}})  # 每天存一次，中途停掉也不用從頭補
            chips.setdefault(d, {})["margin"] = total
        notes += [f"{d} {x}" for x in n]
        if verbose:
            print(f"籌碼 {d}：融資券 {len(margin)} 檔、借券 {len(sbl)} 檔", flush=True)
    try:
        fut = http.json("https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate")
        opt = http.json("https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfCallsAndPutsBytheDate")
        latest = max((str(r.get("Date")) for r in fut), default="")
        if latest:
            d = f"{latest[:4]}-{latest[4:6]}-{latest[6:]}"
            updates.setdefault(d, {}).update({"fut": parse_taifex_futures(fut, d), "opt": parse_taifex_options(opt, d)})
        for d, v in parse_pcr(http.json("https://openapi.taifex.com.tw/v1/PutCallRatio")).items():
            if d >= days[0]:
                updates.setdefault(d, {})["pcr"] = v
    except RuntimeError as exc:
        notes.append(f"期交所：{exc}")
    _save_chips(store, updates)
    return notes


def backfill_derivatives(store, start: str, end: str, token: str | None) -> None:
    """台指期、台指選擇權法人部位的歷史（期交所 OpenAPI 只給最新一天），用 FinMind 兩次請求補完。"""
    from twswing.data.finmind import FinMindClient
    client = FinMindClient(token)
    fut = finmind_futures(client.fetch("TaiwanFuturesInstitutionalInvestors", "TX", start, end))
    opt = finmind_options(client.fetch("TaiwanOptionInstitutionalInvestors", "TXO", start, end))
    updates: dict = {}
    for d, v in fut.items():
        updates.setdefault(d, {})["fut"] = v
    for d, v in opt.items():
        updates.setdefault(d, {})["opt"] = v
    _save_chips(store, updates)
    print(f"期貨選擇權法人：{len(fut)} 天", flush=True)


def prune(store, before: str) -> None:
    from sqlalchemy import delete

    from twswing.web import db
    with store.begin() as conn:
        conn.execute(delete(db.credit).where(db.credit.c.date < before))
        conn.execute(delete(db.market_chips).where(db.market_chips.c.date < before))


def load(store, day: str, n: int = 130) -> tuple[pd.DataFrame, dict]:
    """讀最近 n 個日曆天×1.5 的籌碼，給儀表板、選股表用。表還沒建好或讀不到就回空的。"""
    from sqlalchemy import select

    from twswing.web import db
    since = (date.fromisoformat(day) - timedelta(days=int(n * 1.5))).isoformat()
    try:
        credit = db.read_df(store, select(db.credit).where(db.credit.c.date >= since).where(db.credit.c.date <= day))
        return credit, {d: v for d, v in _chips(store, since).items() if d <= day}
    except Exception:  # noqa: BLE001
        return pd.DataFrame(), {}


# ---------- 算給網頁看的 ----------

def _wide(credit: pd.DataFrame, col: str) -> pd.DataFrame:
    return credit.pivot_table(index="date", columns="stock_id", values=col, aggfunc="last").sort_index()


def _on_calendar(W: pd.DataFrame, panel) -> pd.DataFrame:
    """把融資券表排到交易日上（照加權指數有資料的日子）：中間整段沒抓到的日子是空的，不會把前後接起來。"""
    if panel is None or not len(W):
        return W
    cal = [str(d) for d in panel.dates if str(d) >= str(W.index[0])]
    days = sorted(set(cal) | {str(d) for d in W.index})
    days = [d for d in days if d <= str(W.index[-1])]
    return W.reindex(days)


def credit_run(credit: pd.DataFrame, panel) -> int:
    """融資券資料從最新一天往回連續有幾個交易日（中間斷掉就停）。5 日變化要連續 6 天才算得出來。"""
    if credit is None or credit.empty:
        return 0
    have = set(str(d) for d in credit["date"].unique())
    days = sorted(have | ({str(d) for d in panel.dates} if panel is not None else set()))
    days = [d for d in days if d <= max(have)]
    n = 0
    for d in reversed(days):
        if d not in have:
            break
        n += 1
    return n


def stock_metrics(credit: pd.DataFrame, panel) -> pd.DataFrame:
    """每檔最新一天：融資餘額、5 日增減、使用率、券資比、借券賣出餘額和 5 日增減、借券回補天數。
    5 日、20 日變化照交易日曆找「5 個交易日前那一天」，那天沒資料就是空的（不往回多數幾筆湊）。"""
    if credit is None or credit.empty:
        return pd.DataFrame()
    M, S, L = (_on_calendar(_wide(credit, c), panel) for c in ("margin", "short", "sbl"))
    lim = _on_calendar(_wide(credit, "margin_limit"), panel)
    out = pd.DataFrame(index=M.columns.union(L.columns))

    def filled(W):
        # 個股某天沒列出來，用前幾天的補（最多 3 天）；整天沒抓到的日子維持空的
        F = W.ffill(limit=3)
        F.loc[~W.notna().any(axis=1)] = np.nan
        return F

    def last(W):
        return filled(W).iloc[-1] if len(W) else pd.Series(dtype=float)

    def ago(W, k):
        return filled(W).iloc[-1 - k] if len(W) > k else pd.Series(dtype=float)

    def chg(W, k):
        return last(W) - ago(W, k) if len(W) > k else pd.Series(dtype=float)

    out["mb"] = last(M)
    out["md5"] = chg(M, 5)
    prev5 = ago(M, 5)
    out["mp5"] = out["md5"] / prev5.where(prev5 >= 100) * 100  # 融資 100 張以下的不算百分比
    out["mu"] = last(M) / last(lim).where(last(lim) > 0) * 100
    out["sb"] = last(S)
    out["ssr"] = out["sb"] / out["mb"].where(out["mb"] >= 100) * 100
    out["lb"] = last(L)
    out["ld5"] = chg(L, 5)
    out["ld20"] = chg(L, 20)
    if panel is not None:
        vol = panel.volume if hasattr(panel, "volume") else None
        if vol is not None:
            avg = (vol.iloc[-20:].mean() / 1000).reindex(out.index)  # 股 → 張
            out["lcov"] = (out["lb"] + out["sb"].fillna(0)) / avg.where(avg > 0)
        px = panel.raw_close.ffill().iloc[-1].reindex(out.index)
        out["lv5"] = out["ld5"] * 1000 * px / 1e8  # 借券賣出 5 日增減換成金額（億）
        out["mv5"] = out["md5"] * 1000 * px / 1e8
    return out.replace([np.inf, -np.inf], np.nan)


def market_view(credit: pd.DataFrame, chips: dict[str, dict], panel, names: dict, ind: dict, days: int = 120) -> dict:
    """首頁「籌碼」區：期貨、選擇權、買賣權比、融資餘額的走勢，加上借券和融資變化最大的個股。"""
    from twswing.web.dashboard import r

    dates = sorted(chips)
    if panel is not None and dates:
        # 排到交易日上：中間沒抓到的日子是空的，圖會斷開、「5 天前」也照日期找
        cal = {str(d) for d in panel.dates if dates[0] <= str(d) <= dates[-1]}
        dates = sorted(cal | set(dates))
    dates = dates[-days:]
    pick = lambda f: [f(chips[d]) if d in chips else None for d in dates]  # noqa: E731

    def g(*path):
        def f(x):
            for p in path:
                x = x.get(p) if isinstance(x, dict) else None
            return x
        return f

    out: dict = {"dates": dates}
    for k in ("f", "t", "d"):
        out[f"fut_{k}"] = pick(g("fut", k, "oi"))
    out["fut_f_amt"] = pick(g("fut", "f", "oi_amt"))
    out["opt_f_call"] = pick(g("opt", "f", "call_amt"))
    out["opt_f_put"] = pick(g("opt", "f", "put_amt"))
    out["pcr_oi"] = pick(g("pcr", "oi"))
    out["pcr_vol"] = pick(g("pcr", "vol"))
    out["margin_amt"] = pick(g("margin", "amt"))
    out["short_lots"] = pick(g("margin", "short"))
    if panel is not None:
        tx = panel.market
        out["taiex"] = [r(tx.get(d), 2) for d in dates]

    m = stock_metrics(credit, panel)
    if not m.empty:
        if credit is not None and not credit.empty:
            out["credit_date"] = str(credit["date"].max())
            out["credit_run"] = credit_run(credit, panel)
            L0 = _on_calendar(_wide(credit, "sbl"), panel)
            L = L0.ffill(limit=3)
            L.loc[~L0.notna().any(axis=1)] = np.nan  # 整天沒抓到的日子維持空的，圖會斷開
            cnt = L0.notna().sum(axis=1)  # 用補之前的家數，不然少一個市場也看不出來
            tot = L.sum(axis=1).where(cnt >= cnt.max() * 0.8)  # 少一個市場（上櫃沒抓到）的日子不畫
            has = tot.dropna()
            # date：最後有數字的那天，可能比 credit_date 早（當天少一個市場就不畫）
            out["sbl_total"] = {"date": str(has.index[-1]) if len(has) else None,
                                "dates": [str(i) for i in tot.index[-days:]],
                                "v": [r(v / 1e4, 1) if pd.notna(v) else None for v in tot.iloc[-days:]]}  # 張 → 萬張
        common = set(panel.stocks()) if panel is not None else set(m.index)

        def top(col, asc, n=10, extra=()):
            s = m.loc[m.index.isin(common), col].dropna()
            s = s.sort_values(ascending=asc).head(n)
            return [{"id": i, "name": names.get(i, ""), "ind": ind.get(i, ""), "v": r(s[i], 2),
                     **{k: r(m.at[i, k], 1) for k in extra}} for i in s.index if (s[i] < 0 if asc else s[i] > 0)]

        out["sbl_up"] = top("lv5", False, extra=("ld5", "lb"))
        out["sbl_down"] = top("lv5", True, extra=("ld5", "lb"))
        out["margin_up"] = top("mv5", False, extra=("md5", "mp5"))
        out["margin_down"] = top("mv5", True, extra=("md5", "mp5"))
    return out


def stock_series(store, sid: str, since: str) -> list[dict]:
    from sqlalchemy import select

    from twswing.web import db
    from twswing.web.dashboard import r
    c = db.credit
    try:
        df = db.read_df(store, select(c).where(c.c.stock_id == sid).where(c.c.date >= since).order_by(c.c.date))
    except Exception:  # noqa: BLE001
        return []
    return [{"d": str(x.date), "m": r(x.margin, 0), "s": r(x.short, 0), "l": r(x.sbl, 0),
             "mu": r(x.margin / x.margin_limit * 100, 2) if x.margin_limit and pd.notna(x.margin) else None}
            for x in df.itertuples(index=False)]


# ---------- 指令 ----------

def note_freshness(engine) -> None:
    """籌碼晚上才公布，22:40 抓到時每日更新早就記好「資料到哪天」了（12/28：籌碼進來了，還寫停在 12/24）。
    只改融資券、籌碼這兩格，其他照每日更新記的；從來沒記過就不寫。"""
    from twswing.web import daily, db
    f = db.get_kv(engine, "freshness", None)
    if not f:
        return
    f["datasets"] = {**(f.get("datasets") or {}), "credit": daily._latest_days(engine, db.credit),
                     "chips": daily._latest_days(engine, db.market_chips)}
    db.set_kv(engine, "freshness", f)


def main(argv: list[str] | None = None) -> int:
    import os

    from twswing.web import db
    ap = argparse.ArgumentParser(description="抓融資融券、借券賣出、期貨選擇權法人部位")
    ap.add_argument("cmd", choices=["update", "backfill"])
    ap.add_argument("--days", type=int, default=5, help="往回補幾個交易日")
    ap.add_argument("--store", help="另外存到這個資料庫（例如 sqlite:///data/chips.sqlite）；空白＝DATABASE_URL")
    args = ap.parse_args(argv)
    engine = db.get_engine()
    store = db.get_engine(args.store) if args.store else engine
    db.init_db(store)
    days = trading_days(engine, args.days)
    if args.cmd == "backfill":
        backfill_derivatives(store, days[0], days[-1], os.environ.get("FINMIND_TOKEN"))
    for n in update(store, days, Http(pause=2.0)):
        print(n, flush=True)
    prune(store, (date.fromisoformat(days[-1]) - timedelta(days=KEEP_DAYS)).isoformat())
    if store is engine:
        note_freshness(engine)
    return 0


if __name__ == "__main__":
    sys.exit(main())
