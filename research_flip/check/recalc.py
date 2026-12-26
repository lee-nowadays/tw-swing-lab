"""隔日沖獨立重算：只依 research_flip/SPEC.md 寫成，沒有看 flip.py / followup.py / results.json。

用法：python -I research_flip/check/recalc.py <twswing.sqlite> <repo_root> <out.json>
（repo_root 只是固定介面，這支程式用不到。）只輸出彙總數字，不輸出股號和價格。

寫法：逐檔讀出、逐日迴圈；價格一律換成整數（1 萬分之 1 元）比大小，沒有浮點邊界問題。
"""
import bisect
import datetime as dt
import heapq
import json
import math
import sqlite3
import sys
import time
from collections import defaultdict

import numpy as np

START, OOS_START = "2016-01-01", "2022-01-01"
U_TURNOVER, U_CLOSE, U_DAYS = 100_000_000, 10.0, 120
MAX_EXIT_DAYS = 10

FEE, TAX, SLIP, FUT = 0.001425 * 0.6, 0.003, 0.001, 0.00122
C2_BUY, C2_SELL = FEE + SLIP, FEE + SLIP + TAX

P = 10_000        # 價格整數單位：1 元 = 10,000
Q = 10            # 漲跌停價用再細 10 倍的單位（1 元 = 100,000），ref×11/10 才是整數


# ---------- 價格規則 ----------
def tick(v):
    """v 是 1/100,000 元為單位的價格，回傳同單位的升降單位。"""
    yuan = 100_000
    if v < 10 * yuan:
        return 1_000
    if v < 50 * yuan:
        return 5_000
    if v < 100 * yuan:
        return 10_000
    if v < 500 * yuan:
        return 50_000
    if v < 1000 * yuan:
        return 100_000
    return 500_000


def limit_up(ref):
    v = ref * 11
    return v // tick(v) * tick(v)


def limit_down(ref):
    v = ref * 9
    k = tick(v)
    return -(-v // k) * k


def trigger(ref, pct):
    """ref×(1+pct%) 往上取到升降單位，1/100,000 元單位。"""
    num = ref * (100 + pct)              # 1/1,000,000 元
    k = tick(num / 10) * 10
    return -(-num // k) * k // 10


# ---------- 一檔股票 ----------
class Stock:
    def __init__(self, sid, rows, events):
        """rows：(date, open, high, low, close, turnover) 依日期；events：(date, before, after)。"""
        self.sid = sid
        self.d, self.o, self.h, self.l, self.c, self.v = [], [], [], [], [], []
        for date, o, h, l, c, v in rows:
            if not o or not c or o <= 0 or c <= 0:
                continue                 # 沒成交
            o, c = round(o * P), round(c * P)
            h = round(h * P) if h and h > 0 else max(o, c)
            l = round(l * P) if l and l > 0 else min(o, c)
            self.d.append(date); self.o.append(o); self.h.append(h)
            self.l.append(l); self.c.append(c); self.v.append(v or 0)
        n = self.n = len(self.d)

        # 事件歸到「生效日當天或之後第一個有成交日」
        by_day = defaultdict(list)
        for date, before, after in events:
            i = bisect.bisect_left(self.d, date)
            if 0 < i < n and before > 0 and after > 0:
                by_day[i].append((before, after))
        self.event = [False] * n
        self.ref = [None] + self.c[:-1]
        for i, ev in by_day.items():
            self.event[i] = True
            if len(ev) == 1:
                self.ref[i] = round(ev[0][1] * P)
            else:
                f = math.prod(a / b for b, a in ev)
                self.ref[i] = round(self.c[i - 1] * f)
        self.lu = [None] + [limit_up(x) for x in self.ref[1:]]
        self.ld = [None] + [limit_down(x) for x in self.ref[1:]]

    def closes_locked_up(self, i):
        return self.c[i] * Q >= self.lu[i]

    def sell(self, buy_day):
        """回傳 (賣出價, 是否延後, 出場日)；賣出價已換算成買進日的價格基準。沒有下一個成交日 → None。"""
        first = buy_day + 1
        if first >= self.n:
            return None
        last = min(first + MAX_EXIT_DAYS, self.n) - 1
        scale = 1.0
        for j in range(first, last + 1):
            if self.event[j]:            # 延後賣的途中遇到除權息／減資／分割，還原回去
                scale *= self.c[j - 1] / self.ref[j]
            if self.o[j] * Q > self.ld[j]:
                return self.o[j] * scale, j != first, j
            if self.c[j] * Q > self.ld[j]:
                return self.c[j] * scale, True, j
        return self.c[last] * scale, True, last

    def out_of_band(self, j):
        """收盤或開盤超出漲跌停範圍＝參考價可疑（漏掉事件、資料錯）。"""
        return any(x * Q > self.lu[j] or x * Q < self.ld[j] for x in (self.o[j], self.c[j]))


def make_trade(s, buy_day, buy_price):
    """檢查買進日之後有沒有事件、找賣出，回傳一筆交易或 None。buy_price 單位同 s.c。"""
    if buy_day + 1 >= s.n or s.event[buy_day + 1]:
        return None
    if s.d[buy_day] < START:
        return None
    px, delayed, j = s.sell(buy_day)
    g = px / buy_price
    return {
        "date": s.d[buy_day],
        "gross": g - 1,
        "c2": g * (1 - C2_SELL) / (1 + C2_BUY) - 1,
        "cf": g * (1 - FUT) / (1 + FUT) - 1,
        "delayed": delayed,
        "odd": s.out_of_band(buy_day) or s.out_of_band(buy_day + 1),
        "sid": s.sid, "buy_day": buy_day, "exit_day": j, "buy": buy_price, "sell": px,
    }


class TopTen:
    """每天留分數最高的 10 檔（同分取股號小的）；名次先定，之後才看成不成交。"""

    def __init__(self):
        self.days = defaultdict(list)

    def offer(self, date, score, sid, trade):
        item = (score, -int(sid), trade)
        q = self.days[date]
        if len(q) < 10:
            heapq.heappush(q, item)
        elif item[:2] > q[0][:2]:
            heapq.heapreplace(q, item)

    def trades(self):
        return [t for q in self.days.values() for _, _, t in q if t is not None]


SETTINGS = ["A1", "A5", "A7", "B1", "N1", "L1", "A3", "A4"]


def scan_stock(s, out, a7, a7_rank_all, a7_rank_fillable):
    if s.n <= U_DAYS:
        return
    night = [0.0] + [s.o[i] / s.ref[i] - 1 for i in range(1, s.n)]
    vsum = sum(s.v[U_DAYS - 20:U_DAYS])          # 前 20 日成交金額合計（不含當天）
    for i in range(U_DAYS, s.n):
        if i > U_DAYS:
            vsum += s.v[i - 1] - s.v[i - 21]
        if s.d[i] < "2015-12-01":
            continue
        if vsum < U_TURNOVER * 20 or s.c[i - 1] < U_CLOSE * P:
            continue                              # 不在股票池

        o, h, l, c, ref = s.o[i], s.h[i], s.l[i], s.c[i], s.ref[i]
        locked = s.closes_locked_up(i)
        rng = h - l
        heavy = s.v[i] * 20 >= 2 * vsum           # vr ≥ 2
        near_high = rng == 0 or 10 * (c - l) >= 8 * rng
        near_low = rng != 0 and 10 * (c - l) <= 2 * rng

        def put(name, day, price):
            t = make_trade(s, day, price)
            if t:
                out[name].append(t)

        if locked:
            put("L1", i, c)
            if i + 1 < s.n and not s.event[i + 1] and s.o[i + 1] * Q < s.lu[i + 1]:
                put("N1", i + 1, s.o[i + 1])      # i+2 的事件在 make_trade 擋掉
        else:
            if c * 100 >= ref * 105 and near_high and heavy:
                put("A1", i, c)
            if c * 100 <= ref * 95 and near_low:
                put("A5", i, c)
            if h * Q >= s.lu[i]:
                put("A3", i, c)
            if s.closes_locked_up(i - 1) and c > o and c > ref:
                put("A4", i, c)

        if o * Q < s.lu[i]:
            p = trigger(ref, 7)
            if h * Q >= p:
                put("B1", i, max(o, p / Q))

        if s.d[i] >= START:
            score = sum(night[i - 19:i + 1]) / 20
            t = None if locked else make_trade(s, i, c)
            a7_rank_all.offer(s.d[i], score, s.sid, t)
            if not (i + 1 < s.n and s.event[i + 1]):   # 明天有事件事前就知道，先排除再排名
                a7.offer(s.d[i], score, s.sid, t)
            if t is not None:
                a7_rank_fillable.offer(s.d[i], score, s.sid, t)


# ---------- 統計 ----------
def newey_west_t(x, lags=5):
    x = np.asarray(x, float)
    n = len(x)
    if n < 3:
        return None
    e = x - x.mean()
    s = e @ e / n
    for k in range(1, min(lags, n - 1) + 1):
        s += 2 * (1 - k / (lags + 1)) * (e[k:] @ e[:-k]) / n
    return float(x.mean() / math.sqrt(s / n)) if s > 0 else None


def years_between(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days / 365.25


def portfolio(day_returns, years, key):
    """day_returns：{日期: [淨報酬…]}。w＝min(10%, 1/檔數)，每天結清，複利。"""
    eq = peak = 1.0
    mdd = 0.0
    for date in sorted(day_returns):
        r = [t[key] for t in day_returns[date]]
        eq *= 1 + sum(r) * min(0.10, 1 / len(r))
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    return {"cagr_pct": 100 * (eq ** (1 / years) - 1) if eq > 0 else -100.0, "mdd_pct": 100 * mdd}


def summarise(trades, last_date):
    end = (dt.date.fromisoformat(last_date) + dt.timedelta(days=1)).isoformat()
    periods = {"all": (START, end), "IS": (START, min(OOS_START, end)), "OOS": (OOS_START, end)}
    res = {}
    for name, (a, b) in periods.items():
        sub = [t for t in trades if a <= t["date"] < b]
        if not sub or b <= a:
            res[name] = {"n": len(sub)}
            continue
        days = defaultdict(list)
        for t in sub:
            days[t["date"]].append(t)
        order = sorted(days)
        mean = lambda k, ts: math.fsum(t[k] for t in ts) / len(ts)
        yrs = years_between(a, b)
        clean = [t for t in sub if not t["odd"]]
        res[name] = {
            "n": len(sub),
            "days_with_trades": len(days),
            "gross_pct": 100 * mean("gross", sub),
            "c2_pct": 100 * mean("c2", sub),
            "cf_pct": 100 * mean("cf", sub),
            "median_gross_pct": 100 * float(np.median([t["gross"] for t in sub])),
            "t_gross_daily": newey_west_t([mean("gross", days[x]) for x in order]),
            "t_c2_daily": newey_west_t([mean("c2", days[x]) for x in order]),
            "t_cf_daily": newey_west_t([mean("cf", days[x]) for x in order]),
            "portfolio_c2": portfolio(days, yrs, "c2"),
            "portfolio_cf": portfolio(days, yrs, "cf"),
            "delayed_exit_pct": 100 * sum(t["delayed"] for t in sub) / len(sub),
            "n_price_outside_limits": len(sub) - len(clean),
            "gross_pct_without_those": 100 * mean("gross", clean) if clean else None,
        }
    return res


def rounded(x):
    if isinstance(x, dict):
        return {k: rounded(v) for k, v in x.items()}
    return round(x, 4) if isinstance(x, float) else x


def run(db_path):
    """回傳 (各設定的交易, 資料最後一天, 檔數, 事件數)。"""
    con = sqlite3.connect(db_path)
    ids = [r[0] for r in con.execute("SELECT DISTINCT stock_id FROM prices ORDER BY stock_id")]
    ids = [x for x in ids if len(x) == 4 and x.isascii() and x.isdigit() and x[0] != "0"]
    events = defaultdict(list)
    for sid, date, b, a in con.execute(
            "SELECT stock_id, date, before_price, after_price FROM corporate_actions ORDER BY stock_id, date, kind"):
        events[sid].append((date[:10], b, a))

    out = {k: [] for k in SETTINGS}
    a7, a7_all, a7_fill = TopTen(), TopTen(), TopTen()
    last_date = ""
    for sid in ids:
        rows = con.execute("SELECT substr(date,1,10), open, high, low, close, turnover FROM prices "
                           "WHERE stock_id=? ORDER BY date", (sid,)).fetchall()
        s = Stock(sid, rows, events.get(sid, []))
        if s.n:
            last_date = max(last_date, s.d[-1])
        scan_stock(s, out, a7, a7_all, a7_fill)
    con.close()
    out["A7"] = a7.trades()
    out["A7_alt_rank_before_event_filter"] = a7_all.trades()
    out["A7_alt_rank_only_fillable"] = a7_fill.trades()
    return out, last_date, len(ids), sum(map(len, events.values()))


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    t0 = time.time()
    out, last_date, n_ids, n_events = run(sys.argv[1])
    res = {
        "meta": {"last_date": last_date, "n_stocks": n_ids, "n_corporate_actions": n_events,
                 "c2": [C2_BUY, C2_SELL], "cf": [FUT, FUT]},
        "settings": {k: summarise(v, last_date) for k, v in out.items()},
    }
    res["meta"]["seconds"] = round(time.time() - t0, 1)
    with open(sys.argv[3], "w", encoding="utf-8") as f:
        json.dump(rounded(res), f, ensure_ascii=False, indent=1)
    print(f"{'setting':34}{'per':>4}{'n':>8}{'gross%':>9}{'c2%':>9}{'cf%':>9}{'t_g':>8}{'t_c2':>8}{'CAGR%':>9}{'MDD%':>9}")
    for k, v in res["settings"].items():
        for per, m in v.items():
            if m["n"]:
                f = lambda x: float("nan") if x is None else x
                print(f"{k:34}{per:>4}{m['n']:>8}{m['gross_pct']:9.3f}{m['c2_pct']:9.3f}{m['cf_pct']:9.3f}"
                      f"{f(m['t_gross_daily']):8.3f}{f(m['t_c2_daily']):8.3f}"
                      f"{m['portfolio_c2']['cagr_pct']:9.3f}{m['portfolio_c2']['mdd_pct']:9.3f}")
    print(f"{res['meta']['seconds']} s")


if __name__ == "__main__":
    main()
