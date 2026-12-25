"""每天收盤後抓當天的資料。

先試交易所的公開資料（上市、上櫃各一次請求就有全部股票），失敗再用 FinMind 逐檔抓
（只抓加權、ETF 和資料庫裡成交值較大的股票）。

回傳 DayData：prices、institutional、actions、revenue 都是和資料庫同欄位的 DataFrame。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd
import requests

from twswing.data.download import to_actions, to_institutional, to_prices
from twswing.data.finmind import FinMindClient

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; tw-swing-lab daily)"}
MARKET_IDS = ("TAIEX", "0050", "00631L")
MIN_ROWS_RATIO = 0.9  # 家數少於上一個交易日的 90% 算不完整
MIN_ROWS_RATIO_PREV = 0.9  # 資料庫的上一個交易日至少有今天 9 成的家數，才算完整的一天（停牌判斷用）
JUMP_LIMIT = 0.105  # 漲跌幅限制 10%，多 0.5% 容忍四捨五入
REVENUE_COVERAGE = 0.95  # 最新月營收家數不到普通股家數的 95% 算還沒收齊
REVENUE_DEADLINE_DAY = 10
# 參考價推出的除權息一天超過行情檔數的 20%（而且超過 50 筆）就當資料異常：
# 除權息旺季一天約一兩百檔（5～8%），漏一天造成的假事件會是幾乎每一檔
REF_EVENT_MAX_SHARE = 0.20
REF_EVENT_MIN = 50  # 公司要在次月 10 日前公布上個月營收
# 月營收公開資料（上市、上櫃各一個，只有最新一個月）
REVENUE_URLS = ("https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
                "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O")


@dataclass
class DayData:
    day: str
    prices: pd.DataFrame
    institutional: pd.DataFrame = field(default_factory=pd.DataFrame)
    actions: pd.DataFrame = field(default_factory=pd.DataFrame)
    revenue: pd.DataFrame = field(default_factory=pd.DataFrame)
    stocks: pd.DataFrame = field(default_factory=pd.DataFrame)
    indices: pd.DataFrame = field(default_factory=pd.DataFrame)  # 證交所的類股指數等（index_daily）
    source: str = ""
    notes: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # 沒抓到的來源（上櫃行情、法人等），有的話這天算不完整

    @property
    def empty(self) -> bool:
        return self.prices.empty or "TAIEX" not in set(self.prices["stock_id"])


# ---------- 數字格式 ----------

def num(x) -> float | None:
    """'1,234.5' → 1234.5；'--'、'---'、'' → None。"""
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = re.sub(r"<[^>]+>", "", str(x)).replace(",", "").strip()
    if s in {"", "-", "--", "---", "----", "X", "除權息", "除息", "除權"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def sign(x) -> float:
    s = re.sub(r"<[^>]+>", "", str(x or "")).strip()
    return -1.0 if s.startswith("-") else 1.0


def no_compare(x) -> bool:
    """漲跌欄是 X＝不比價（前一天沒成交、恢復交易、除權息）：旁邊的 0.00 不是平盤，反推不出參考價。"""
    return re.sub(r"<[^>]+>", "", str(x or "")).strip().upper() == "X"


def field_index(fields: list[str], *names: str) -> int | None:
    clean = [re.sub(r"<[^>]+>|\s", "", str(f)) for f in fields]
    for n in names:
        for i, f in enumerate(clean):
            if f == n:
                return i
    for n in names:
        for i, f in enumerate(clean):
            if n in f:
                return i
    return None


def tables_of(payload: dict) -> list[dict]:
    """交易所新舊格式：tables=[{fields, data}]，或 fields9/data9、aaData 等。"""
    out = []
    for t in payload.get("tables") or []:
        if isinstance(t, dict) and t.get("fields") and t.get("data") is not None:
            out.append({"title": t.get("title", ""), "fields": t["fields"], "data": t["data"]})
    for k, v in payload.items():
        m = re.fullmatch(r"fields(\d*)", k)
        if m and isinstance(v, list):
            data = payload.get(f"data{m.group(1)}")
            if isinstance(data, list):
                out.append({"title": payload.get(f"subtitle{m.group(1)}", ""), "fields": v, "data": data})
    if payload.get("aaData") is not None:
        out.append({"title": "", "fields": payload.get("fields", []), "data": payload["aaData"]})
    return out


# ---------- 上市 ----------

def parse_twse_quotes(payload: dict, day: str) -> pd.DataFrame:
    rows = []
    for t in tables_of(payload):
        f = t["fields"]
        sid_i = field_index(f, "證券代號")
        close_i = field_index(f, "收盤價")
        if sid_i is not None and close_i is not None:
            o, h, l = field_index(f, "開盤價"), field_index(f, "最高價"), field_index(f, "最低價")
            v, tv = field_index(f, "成交股數"), field_index(f, "成交金額")
            sg, ch = field_index(f, "漲跌(+/-)"), field_index(f, "漲跌價差")
            for r in t["data"]:
                close = num(r[close_i])
                if close is None:
                    continue
                change = num(r[ch]) if ch is not None else None
                skip = sg is not None and no_compare(r[sg])
                rows.append({
                    "stock_id": str(r[sid_i]).strip(), "name": str(r[sid_i + 1]).strip() if sid_i + 1 < len(r) else "",
                    "date": day, "open": num(r[o]), "high": num(r[h]), "low": num(r[l]), "close": close,
                    "volume": num(r[v]) or 0, "turnover": num(r[tv]) or 0,
                    "ref_price": None if change is None or sg is None or skip
                    else round(close - sign(r[sg]) * change, 4),
                    "market": "twse", "no_compare": skip,
                })
        # 加權指數在「價格指數」表
        idx_name = field_index(f, "指數")
        idx_close = field_index(f, "收盤指數")
        if idx_name is not None and idx_close is not None:
            for r in t["data"]:
                if "發行量加權股價指數" == str(r[idx_name]).strip():
                    c = num(r[idx_close])
                    if c:
                        rows.append({"stock_id": "TAIEX", "name": "加權指數", "date": day, "open": c, "high": c,
                                     "low": c, "close": c, "volume": 0, "turnover": 0, "ref_price": None,
                                     "market": "index", "no_compare": False})
    return pd.DataFrame(rows)


def parse_twse_indices(payload: dict, day: str) -> pd.DataFrame:
    """MI_INDEX 裡「價格指數」各表的每一個指數（類股指數、台灣50…），不含報酬指數。"""
    rows = []
    for t in tables_of(payload):
        f = t["fields"]
        clean = [re.sub(r"<[^>]+>|\s", "", str(x)) for x in f]
        if "指數" not in clean or "收盤指數" not in clean:  # 報酬指數的表欄名是「報酬指數」，不要
            continue
        name_i, close_i = clean.index("指數"), clean.index("收盤指數")
        pct_i = field_index(f, "漲跌百分比(%)")
        sg_i = field_index(f, "漲跌(+/-)")
        for r in t["data"]:
            name, close = str(r[name_i]).strip(), num(r[close_i])
            if not name or close is None:
                continue
            pct = num(r[pct_i]) if pct_i is not None else None
            if pct is not None and sg_i is not None:
                pct = abs(pct) * sign(r[sg_i])  # 有些表的百分比不帶正負號，看漲跌欄
            rows.append({"date": day, "name": name, "close": close, "change_pct": pct})
    return pd.DataFrame(rows).drop_duplicates("name") if rows else pd.DataFrame(rows)


def parse_twse_ohlc_index(payload: dict, day: str) -> dict | None:
    """MI_5MINS_HIST：加權指數每月的開高低收。"""
    for t in tables_of(payload):
        f = t["fields"]
        d_i, o_i, h_i, l_i, c_i = (field_index(f, n) for n in ("日期", "開盤指數", "最高指數", "最低指數", "收盤指數"))
        if None in (d_i, c_i):
            continue
        for r in t["data"]:
            if roc_to_iso(str(r[d_i])) == day:
                return {"open": num(r[o_i]), "high": num(r[h_i]), "low": num(r[l_i]), "close": num(r[c_i])}
    return None


def parse_twse_institutional(payload: dict, day: str) -> pd.DataFrame:
    rows = []
    for t in tables_of(payload):
        f = t["fields"]
        sid = field_index(f, "證券代號")
        foreign = field_index(f, "外陸資買賣超股數(不含外資自營商)", "外資買賣超股數")
        foreign_self = field_index(f, "外資自營商買賣超股數")
        trust = field_index(f, "投信買賣超股數")
        dealer = field_index(f, "自營商買賣超股數")
        if sid is None or trust is None:
            continue
        for r in t["data"]:
            rows.append({
                "stock_id": str(r[sid]).strip(), "date": day,
                "foreign_net": (num(r[foreign]) or 0) + ((num(r[foreign_self]) or 0) if foreign_self is not None else 0),
                "trust_net": num(r[trust]) or 0,
                "dealer_net": num(r[dealer]) or 0 if dealer is not None else 0,
            })
    return pd.DataFrame(rows)


# ---------- 上櫃 ----------

def parse_tpex_quotes(payload: dict, day: str) -> pd.DataFrame:
    rows = []
    for t in tables_of(payload):
        f = t["fields"]
        sid = field_index(f, "代號", "股票代號")
        close_i = field_index(f, "收盤")
        if sid is None or close_i is None:
            continue
        o, h, l = field_index(f, "開盤"), field_index(f, "最高"), field_index(f, "最低")
        v, tv = field_index(f, "成交股數"), field_index(f, "成交金額(元)", "成交金額")
        ch = field_index(f, "漲跌")
        for r in t["data"]:
            close = num(r[close_i])
            if close is None:
                continue
            change_raw = str(r[ch]).strip() if ch is not None else ""
            change = num(change_raw.replace("+", ""))
            rows.append({
                "stock_id": str(r[sid]).strip(), "name": str(r[sid + 1]).strip(), "date": day,
                "open": num(r[o]), "high": num(r[h]), "low": num(r[l]), "close": close,
                "volume": num(r[v]) or 0, "turnover": num(r[tv]) or 0,
                "ref_price": None if change is None else round(close - change, 4),
                "market": "tpex",
            })
    return pd.DataFrame(rows)


def parse_tpex_institutional(payload: dict, day: str) -> pd.DataFrame:
    """上櫃法人表的欄位名稱重複（每個法人都是買進、賣出、買賣超），依位置取：
    2-4 外資及陸資（不含外資自營商）、5-7 外資自營商、8-10 外資合計、11-13 投信、
    14-16 自營商自行買賣、17-19 自營商避險、20-22 自營商合計、23 三大法人合計。"""
    rows = []
    for t in tables_of(payload):
        f = t["fields"]
        if field_index(f, "代號") != 0 or len(f) < 24:
            continue
        for r in t["data"]:
            rows.append({"stock_id": str(r[0]).strip(), "date": day,
                         "foreign_net": num(r[10]) or 0, "trust_net": num(r[13]) or 0, "dealer_net": num(r[22]) or 0})
    return pd.DataFrame(rows)


def parse_exright(payload: dict, day: str) -> pd.DataFrame:
    """上市 TWT49U、上櫃 exDailyQ：除權息前收盤價與參考價。"""
    rows = []
    for t in tables_of(payload):
        f = t["fields"]
        d_i = field_index(f, "資料日期", "除權息日期")
        sid = field_index(f, "股票代號", "代號")
        before = field_index(f, "除權息前收盤價")
        after = field_index(f, "除權息參考價")
        if None in (d_i, sid, before, after):
            continue
        for r in t["data"]:
            iso = roc_to_iso(str(r[d_i]).replace("年", "/").replace("月", "/").replace("日", ""))
            b, a = num(r[before]), num(r[after])
            if iso == day and b and a:
                rows.append({"stock_id": str(r[sid]).strip(), "date": day, "kind": "dividend",
                             "before_price": b, "after_price": a})
    return pd.DataFrame(rows, columns=["stock_id", "date", "kind", "before_price", "after_price"])


# ---------- 月營收（上市、上櫃公開資料，只有最新一個月） ----------

def parse_revenue(items: list[dict]) -> pd.DataFrame:
    rows = []
    for it in items or []:
        sid = str(it.get("公司代號", "")).strip()
        ym = str(it.get("資料年月", "")).strip()  # 民國年月，例如 11511
        rev = num(it.get("營業收入-當月營收"))
        if not sid or len(ym) < 4 or rev is None:
            continue
        y, m = int(ym[:-2]) + 1911, int(ym[-2:])
        pub = date(y + (m == 12), m % 12 + 1, 1).isoformat()
        last = num(it.get("營業收入-去年當月營收"))
        rows.append({"stock_id": sid, "date": pub, "revenue_year": y, "revenue_month": m, "revenue": rev * 1000,
                     "revenue_last_year": None if last is None else last * 1000})
    return pd.DataFrame(rows)


def revenue_coverage(counts: dict[tuple[int, int], int], expected: int | None = None,
                     today: str | None = None) -> dict | None:
    """counts：{(年, 月): 家數}。expected：上市櫃普通股家數（應該要公布的大約家數）。

    公司要在次月 10 日前公布上個月營收，所以：
    - 還沒過次月 10 日：status "publishing"（公布中），complete 是 None
    - 過了：已收家數 ≥ expected 的 95% 才算收齊（只跟上個月比的話，長期少一半也看不出來）
    沒有 expected 時退回跟上個月比。"""
    if not counts:
        return None
    y, m = max(counts)
    prev = counts.get((y - (m == 1), 12 if m == 1 else m - 1))
    n = counts[(y, m)]
    deadline = date(y + (m == 12), m % 12 + 1, REVENUE_DEADLINE_DAY).isoformat()
    base = expected if expected else prev
    out = {"month": f"{y:04d}-{m:02d}", "reported": n, "prev_reported": prev, "expected": expected,
           "deadline": deadline}
    if today is not None and today <= deadline and (base is None or n < base * REVENUE_COVERAGE):
        return {**out, "status": "publishing", "complete": None}
    ok = base is None or n >= base * REVENUE_COVERAGE
    return {**out, "status": "complete" if ok else "incomplete", "complete": ok}


def roc_to_iso(s: str) -> str | None:
    m = re.match(r"(\d{2,3})/(\d{1,2})/(\d{1,2})", s.strip())
    if not m:
        return None
    return f"{int(m.group(1)) + 1911:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


# ---------- 抓取 ----------

class Http:
    def __init__(self, session: requests.Session | None = None, pause: float = 3.0):
        self.session = session or requests.Session()
        self.pause = pause

    def json(self, url: str):
        for attempt in range(3):
            try:
                r = self.session.get(url, headers=HEADERS, timeout=40)
                if r.status_code == 200:
                    time.sleep(self.pause)
                    return r.json()
            except (requests.RequestException, ValueError):
                pass
            time.sleep(5 * (attempt + 1))
        raise RuntimeError(f"抓不到 {url}")


def actions_from_ref(prices: pd.DataFrame, prev_close: dict, prev_day: str | None = None) -> pd.DataFrame:
    """參考價（收盤 − 漲跌）和前一天收盤不同，代表除權息、減資或分割：記成還原事件。

    prev_close 的值可以是收盤價，或（日期, 收盤價）。給了 prev_day（上一個交易日）時：
    - 資料庫的 prev_day 是完整的一天（家數 ≥ 今天的 9 成）：前一筆收盤比 prev_day 舊的股票，是那幾天沒成交（停牌、
      處置停止交易），參考價就是用那筆舊收盤算的，照樣比（12/23：停牌期間減資、分割，恢復交易那天以前會漏記）。
      但只記差超過漲跌幅限制的：前一天沒成交時，交易所拿最後的買賣報價當參考價，和舊收盤本來就會差一點，不是除權息
      （12/25 查到冷門股一天好幾筆）。停牌期間幅度很小的減資會跟著漏掉，和一般漲跌分不出來。
    - prev_day 不完整或整天都漏了：只用日期剛好是 prev_day 的收盤；拿兩天前的收盤比會把正常漲跌誤記成除權息。

    不比價（no_compare）的列沒有參考價：和前一筆收盤差在漲跌幅限制內就是一般漲跌，不記；差更多多半是減資、分割，
    完全不記的話還原股價會多一段暴漲暴跌，先拿收盤當參考價近似（fetch_exchange 會寫一行備註）。"""
    dated = [v for v in prev_close.values() if isinstance(v, (tuple, list))]
    full_prev = (prev_day is not None and len(prices) > 0
                 and sum(1 for d, _ in dated if str(d) == prev_day) >= MIN_ROWS_RATIO_PREV * len(prices))
    rows = []
    for r in prices.itertuples(index=False):
        ref, prev = getattr(r, "ref_price", None), prev_close.get(r.stock_id)
        idle = False  # 上一個交易日沒成交
        if isinstance(prev, (tuple, list)):
            prev_date, prev = prev
            if prev_day is not None and str(prev_date) != prev_day and not (full_prev and str(prev_date) < prev_day):
                continue
            idle = prev_day is not None and str(prev_date) != prev_day
        if getattr(r, "no_compare", False) is True and prev and abs(r.close / prev - 1) > JUMP_LIMIT:
            ref = r.close
        if ref is None or pd.isna(ref) or not prev or ref <= 0:
            continue
        if idle and abs(ref / prev - 1) <= JUMP_LIMIT:
            continue
        if abs(ref - prev) / prev > 0.0005 and abs(ref - prev) > 0.011:
            rows.append({"stock_id": r.stock_id, "date": r.date, "kind": "reference",
                         "before_price": prev, "after_price": ref})
    return pd.DataFrame(rows, columns=["stock_id", "date", "kind", "before_price", "after_price"])


def price_jumps(prices: pd.DataFrame, prev_close: dict, actions: pd.DataFrame | None = None,
                limit: float = JUMP_LIMIT) -> list[dict]:
    """收盤比前一筆收盤（有還原事件就比事件後的參考價）漲跌超過 limit 的股票。
    台股一天漲跌限 10%，超過多半是漏記減資、分割，或資料錯；網站在資料狀態列出來給人看（12/23）。"""
    after = {} if actions is None or actions.empty else dict(zip(actions["stock_id"], actions["after_price"]))
    out = []
    for r in prices.itertuples(index=False):
        if r.stock_id == "TAIEX":
            continue
        prev = prev_close.get(r.stock_id)
        prev = prev[1] if isinstance(prev, (tuple, list)) else prev
        base = after.get(r.stock_id, prev)
        if not base or pd.isna(r.close) or base <= 0:
            continue
        chg = r.close / base - 1
        if abs(chg) > limit:
            out.append({"stock_id": r.stock_id, "change": round(float(chg), 4), "close": float(r.close),
                        "base": float(base)})
    return sorted(out, key=lambda x: -abs(x["change"]))


def same_day(payload: dict, ymd: str) -> dict:
    """回應自己寫的日期（8 位數）和要的那天不同就當作沒抓到：不然別天的資料會存成這天的。沒寫日期的不管。"""
    got = str(payload.get("date") or "")
    if re.fullmatch(r"\d{8}", got) and got != ymd:
        raise RuntimeError(f"要 {ymd} 的資料，回的是 {got}")
    return payload


def tpex_quotes(day: str, http: Http) -> pd.DataFrame:
    url = f"https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?date={day.replace('-', '/')}&type=EW&id=&response=json"
    payload = same_day(http.json(url), day.replace("-", ""))
    out = parse_tpex_quotes(payload, day)
    tables = payload.get("tables")
    if out.empty and (not payload.get("date") or not isinstance(tables, list)
                      or any(isinstance(t, dict) and t.get("data") for t in tables)):
        # 沒有行情要是「回了那天的表、裡面是空的」；錯誤訊息或換了格式讀不出來不算，不然會被當成那天休市
        raise RuntimeError("櫃買中心的行情讀不出來")
    return out


def fetch_exchange(day: str, prev_close: dict, http: Http | None = None, prev_day: str | None = None) -> DayData:
    """prev_close、prev_day 見 actions_from_ref。上櫃行情或法人沒抓到時記在 missing（那天算不完整）。"""
    http = http or Http()
    y, m, d = day.split("-")
    ymd, slash = f"{y}{m}{d}", f"{y}/{m}/{d}"
    mi_index = http.json(f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&date={ymd}&type=ALLBUT0999")
    twse = parse_twse_quotes(mi_index, day)
    if twse.empty or "TAIEX" not in set(twse["stock_id"]):
        return DayData(day, pd.DataFrame(), source="exchange", notes=["上市行情沒有資料（休市或還沒公布）"])
    same_day(mi_index, ymd)
    # 下面每個來源各自抓、各自解析；格式變了（不只是連不上）也只少那一份，不能讓整天的好資料改用 FinMind
    notes, missing = [], []
    try:
        indices = parse_twse_indices(mi_index, day)
    except Exception as exc:  # noqa: BLE001 類股指數只給儀表板看，壞了不影響其他
        indices = pd.DataFrame()
        notes.append(f"類股指數解析失敗：{exc}")
    try:
        ohlc = parse_twse_ohlc_index(http.json(
            f"https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST?response=json&date={ymd}"), day)
        if ohlc and ohlc["close"]:
            twse.loc[twse["stock_id"] == "TAIEX", ["open", "high", "low", "close"]] = [
                ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]]
    except Exception as exc:  # noqa: BLE001
        notes.append(f"加權指數開高低沒抓到：{exc}")
    try:
        tpex = tpex_quotes(day, http)
    except Exception as exc:  # noqa: BLE001
        tpex = pd.DataFrame()
        notes.append(f"上櫃行情失敗：{exc}")
    if tpex.empty:
        missing.append("上櫃行情")
    quotes = pd.concat([twse, tpex], ignore_index=True).drop_duplicates("stock_id")
    quotes = quotes[quotes["stock_id"].str.fullmatch(r"[0-9A-Z]{4,6}|TAIEX")]

    inst = []
    for label, url, parser in (
        ("上市法人", f"https://www.twse.com.tw/rwd/zh/fund/T86?response=json&date={ymd}&selectType=ALLBUT0999",
         parse_twse_institutional),
        ("上櫃法人", f"https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date={slash}&id=&response=json",
         parse_tpex_institutional),
    ):
        try:
            part = parser(same_day(http.json(url), ymd), day)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"法人資料失敗：{exc}")
            part = pd.DataFrame()
        if part.empty:
            missing.append(label)
        else:
            inst.append(part)
    # 月營收：公開資料只有最新一個月，各公司陸續公布（有的拖到月中以後），所以每天都抓一次
    rev = []
    for url in REVENUE_URLS:
        try:
            rev.append(parse_revenue(http.json(url)))
        except Exception as exc:  # noqa: BLE001
            notes.append(f"月營收失敗：{exc}")
    rev = [r for r in rev if not r.empty]
    revenue = pd.concat(rev, ignore_index=True) if rev else pd.DataFrame()

    exright = []
    for label, url in (
        ("上市除權息", f"https://www.twse.com.tw/rwd/zh/exRight/TWT49U?response=json&startDate={ymd}&endDate={ymd}"),
        ("上櫃除權息",
         f"https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate={slash}&endDate={slash}&id=&response=json"),
    ):
        try:
            exright.append(parse_exright(http.json(url), day))
        except Exception as exc:  # noqa: BLE001
            notes.append(f"除權息資料失敗：{exc}")
            missing.append(label)  # 參考價推的代替不了這張表（除息當天常常不比價），標成不完整、之後重抓
    actions = pd.concat(exright, ignore_index=True) if exright else pd.DataFrame()
    # 除權息表沒列到的（減資、分割等），用參考價和前一天收盤的差判斷
    listed = set(actions["stock_id"]) if not actions.empty else set()
    other = actions_from_ref(quotes[~quotes["stock_id"].isin(listed)], prev_close, prev_day)
    if len(other) > max(REF_EVENT_MIN, REF_EVENT_MAX_SHARE * len(quotes)):
        # 安全檢查：一天推出這麼多除權息，多半是「上一個交易日」算錯（例如漏了一天），不是真的除權息
        notes.append(f"參考價推出 {len(other)} 筆除權息，異常多，這天先不記、標成不完整")
        missing.append("除權息（參考價比對異常）")
        other = other.iloc[0:0]
    guessed = other[other["stock_id"].isin(quotes.loc[quotes["no_compare"].eq(True), "stock_id"])]
    if len(guessed):
        notes.append("恢復交易、參考價未知，先用收盤近似：" + "、".join(
            f"{r.stock_id} {r.before_price:g}→{r.after_price:g}" for r in guessed.itertuples(index=False)))
    actions = pd.concat([a for a in (actions, other) if not a.empty], ignore_index=True) if (
        not actions.empty or not other.empty) else other

    jumps = price_jumps(quotes, prev_close, actions)
    if jumps:
        listed_new = [j for j in jumps if prev_close.get(j["stock_id"]) is None]
        odd = [j for j in jumps if j not in listed_new]
        if odd:
            notes.append("單日漲跌超過 10%（可能漏記減資、分割或資料有錯，先人工看一下）："
                         + "、".join(f"{j['stock_id']} {j['change'] * 100:+.0f}%" for j in odd[:10])
                         + (f" 等 {len(odd)} 檔" if len(odd) > 10 else ""))
    stocks = quotes[quotes["stock_id"] != "TAIEX"][["stock_id", "name", "market"]].copy()
    return DayData(
        day=day,
        prices=quotes[["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]].copy(),
        institutional=pd.concat(inst, ignore_index=True) if inst else pd.DataFrame(),
        actions=actions,
        revenue=revenue,
        stocks=stocks,
        indices=indices,
        source="exchange",
        notes=notes,
        missing=missing,
    )


def incomplete_reasons(data: DayData, prev_rows: int | None) -> list[str]:
    """這天資料不完整的原因；空的就是完整。prev_rows：上一個交易日資料庫裡的家數。"""
    reasons = []
    if data.source != "exchange":
        reasons.append("交易所資料抓不到，改用 FinMind 備援（只有部分股票）")
    reasons += [f"{m}沒抓到" for m in data.missing]
    n = len(data.prices)
    if prev_rows and n < prev_rows * MIN_ROWS_RATIO:
        reasons.append(f"只有 {n} 檔，上一個交易日有 {prev_rows} 檔")
    return reasons


def fetch_finmind(day: str, stock_ids: list[str], client: FinMindClient, inst_ids: list[str] | None = None) -> DayData:
    """備援：FinMind 逐檔抓（加權、ETF 與 stock_ids）。"""
    notes = []
    frames = []
    try:  # 付費會員可以一次抓全部；免費會員通常會失敗或只回空資料
        allday = client.fetch("TaiwanStockPrice", start_date=day, end_date=day)
        if len(allday) > 500:
            frames.append(to_prices(allday))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"FinMind 一次抓全部失敗：{exc}")
    have = set(frames[0]["stock_id"]) if frames else set()
    for sid in [*MARKET_IDS, *stock_ids]:
        if sid in have:
            continue
        frames.append(to_prices(client.fetch("TaiwanStockPrice", data_id=sid, start_date=day, end_date=day)))
    frames = [f for f in frames if not f.empty]
    prices = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if prices.empty or "TAIEX" not in set(prices["stock_id"]):
        return DayData(day, pd.DataFrame(), source="finmind", notes=notes + ["FinMind 還沒有當天資料"])
    inst = [to_institutional(client.fetch("TaiwanStockInstitutionalInvestorsBuySell", data_id=sid,
                                          start_date=day, end_date=day)) for sid in (inst_ids or [])]
    inst = [x for x in inst if not x.empty]
    acts = []
    for sid in ("0050", "00631L"):
        acts.append(to_actions(client.fetch("TaiwanStockDividendResult", data_id=sid, start_date=day, end_date=day),
                               "dividend", "before_price", "after_price"))
    acts.append(to_actions(client.fetch("TaiwanStockSplitPrice", start_date=day, end_date=day),
                           "split", "before_price", "after_price"))
    acts = [a for a in acts if not a.empty]
    return DayData(
        day=day, prices=prices,
        institutional=pd.concat(inst, ignore_index=True) if inst else pd.DataFrame(),
        actions=pd.concat(acts, ignore_index=True) if acts else pd.DataFrame(),
        source="finmind", notes=notes,
    )


def traded_elsewhere(day: str, client: FinMindClient, http: Http | None = None) -> bool | None:
    """證交所隔天還是說 day 沒有行情時，再問別的來源（FinMind 的加權指數、櫃買中心的行情，各一次請求）。
    有一個有行情＝那天有開市；有回應、都沒有行情才算休市；一個都問不到回 None，不能下結論。"""
    def finmind():
        df = client.fetch("TaiwanStockPrice", data_id="TAIEX", start_date=day, end_date=day)
        return not df.empty and (df["date"].astype(str).str[:10] == day).any()

    said_no = False
    for ask in (finmind, lambda: not tpex_quotes(day, http or Http()).empty):
        try:
            if ask():
                return True
            said_no = True
        except Exception as exc:  # noqa: BLE001
            print(f"再確認 {day} 有沒有開市時有一個來源問不到：{exc}", flush=True)
    return False if said_no else None


def previous_weekdays(day: str, n: int = 7) -> list[str]:
    d = date.fromisoformat(day)
    return [(d - timedelta(days=k)).isoformat() for k in range(1, n + 1)]
