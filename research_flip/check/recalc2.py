"""隔日沖獨立重算（二）：A8★、M1、M2 和洩漏檢查。只依 SPEC.md 寫成，沒有看 flip.py / followup.py / results*.json。

用法：python -I research_flip/check/recalc2.py <twswing.sqlite> <repo_root> <out.json>
（repo_root 只是固定介面，用不到。）只輸出彙總數字，不輸出股號和價格。

寫法：全部股票接成長陣列（先股票、再日期），一列＝一檔一個有成交日；價格比大小一律用整數。
"""
import datetime as dt
import json
import math
import sqlite3
import sys
import time

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

START, OOS_START, TRAIN_START, FIRST_PRED_YEAR = 20160101, 20220101, 20150701, 2018
U_TURNOVER, U_CLOSE, U_DAYS = 100_000_000, 10.0, 120
MAX_EXIT_DAYS, TOP, LARGE = 10, 10, 150
CLIP = 0.10
MAX_SHUFFLES, SHUFFLE_DEADLINE = 5, 330      # 打散目標最多做幾次；預估會超過這個秒數就不再多做

FEE, TAX, SLIP, FUT = 0.001425 * 0.6, 0.003, 0.001, 0.00122
COSTS = {"c1": (FEE, FEE + TAX), "c2": (FEE + SLIP, FEE + SLIP + TAX), "cf": (FUT, FUT)}

P = 10_000       # 1 元 = 10,000
Q = 10           # 漲跌停價再細 10 倍（1 元 = 100,000）

T0 = time.time()


def log(msg):
    print(f"[{time.time() - T0:6.1f}s] {msg}", flush=True)


# ---------- 讀資料 ----------
def tick(v):
    y = 100_000
    return np.select([v < 10 * y, v < 50 * y, v < 100 * y, v < 500 * y, v < 1000 * y],
                     [1_000, 5_000, 10_000, 50_000, 100_000], 500_000)


def load(path):
    con = sqlite3.connect(path)
    ids = [r[0] for r in con.execute("SELECT DISTINCT stock_id FROM prices ORDER BY stock_id")]
    ids = [x for x in ids if len(x) == 4 and x.isascii() and x.isdigit() and x[0] != "0"]
    ymd = "CAST(replace(substr(date,1,10),'-','') AS INTEGER)"
    events = {}
    for sid, d, b, a in con.execute(f"SELECT stock_id, {ymd}, before_price, after_price FROM corporate_actions"):
        events.setdefault(sid, []).append((d, b, a))

    parts = {k: [] for k in ("date", "o", "h", "l", "c", "v", "ref", "event", "fi", "tr", "stock", "pos")}
    for k, sid in enumerate(ids):
        rows = con.execute(f"SELECT {ymd}, open, high, low, close, turnover FROM prices "
                           "WHERE stock_id=? ORDER BY date", (sid,)).fetchall()
        a = np.nan_to_num(np.array(rows, dtype=float))
        a = a[(a[:, 1] > 0) & (a[:, 4] > 0)]          # 沒有開盤或收盤＝沒成交
        n = len(a)
        if n == 0:
            continue
        d = a[:, 0].astype(np.int64)
        o, h, l, c = (np.rint(a[:, j] * P).astype(np.int64) for j in (1, 2, 3, 4))
        h = np.where(h > 0, h, np.maximum(o, c))
        l = np.where(l > 0, l, np.minimum(o, c))
        ref = np.empty(n, np.int64)
        ref[0], ref[1:] = c[0], c[:-1]
        event = np.zeros(n, bool)
        by_day = {}
        for ed, b, af in events.get(sid, ()):         # 事件歸到生效日當天或之後第一個有成交日
            i = int(np.searchsorted(d, ed))
            if 0 < i < n and b > 0 and af > 0:
                by_day.setdefault(i, []).append((b, af))
        for i, ev in by_day.items():
            event[i] = True
            ref[i] = round(ev[0][1] * P) if len(ev) == 1 else round(c[i - 1] * math.prod(y / x for x, y in ev))
        inst = con.execute(f"SELECT {ymd}, foreign_net, trust_net FROM institutional "
                           "WHERE stock_id=? ORDER BY date", (sid,)).fetchall()
        net = np.full((n, 2), np.nan)
        if inst:
            b = np.array(inst, dtype=float)
            j = np.searchsorted(b[:, 0], d)
            ok = j < len(b)
            ok[ok] = b[j[ok], 0] == d[ok]
            net[ok] = b[j[ok], 1:]
        for name, x in zip(parts, (d, o, h, l, c, a[:, 5].astype(np.int64), ref, event,
                                   net[:, 0], net[:, 1], np.full(n, k, np.int32), np.arange(n, dtype=np.int32))):
            parts[name].append(x)
    con.close()
    return {k: np.concatenate(v) for k, v in parts.items()}, len(ids)


# ---------- 沿著同一檔往回看 ----------
class Lookback:
    def __init__(self, pos):
        self.pos, self.n = pos, len(pos)

    def lag(self, x, k=1):
        out = np.full(self.n, np.nan)
        out[k:] = x[:-k]
        out[self.pos < k] = np.nan
        return out

    def total(self, x, w, first=0):
        """最近 w 天（含當天）合計；first＝這個數列在一檔裡從第幾列開始有值。"""
        x = np.where(self.pos >= first, x, 0)
        cs = np.concatenate([[0], np.cumsum(x, dtype=np.int64 if x.dtype.kind in "ib" else np.float64)])
        out = np.full(self.n, np.nan)
        out[w - 1:] = cs[w:] - cs[:-w]
        out[self.pos < w - 1 + first] = np.nan
        return out

    def highest(self, x, w):
        """最近 w 天（含當天）最大值，倍增法；不滿 w 天為 NaN。"""
        cur, span = x.astype(float).copy(), 1
        while span < w:
            s = min(span, w - span)
            nxt = cur.copy()
            nxt[s:] = np.maximum(cur[s:], cur[:-s])
            cur, span = nxt, span + s
        cur[self.pos < w - 1] = np.nan
        return cur


def day_mean(day, x, mask, n_days):
    ok = mask & np.isfinite(x)
    cnt = np.bincount(day[ok], minlength=n_days)
    s = np.bincount(day[ok], weights=x[ok], minlength=n_days)
    return np.where(cnt > 0, s / np.maximum(cnt, 1), np.nan)


def exits(D, last_row, ld):
    """每一列都假設收盤買，算賣價（換回買進日基準）、出場列、是否延後。"""
    n = len(last_row)
    px, ex, delayed = np.full(n, np.nan), np.full(n, -1, np.int64), np.zeros(n, bool)
    act = np.flatnonzero(np.arange(n) < last_row)
    scale = np.ones(len(act))
    for k in range(1, MAX_EXIT_DAYS + 1):
        j = act + k
        scale = np.where(D["event"][j], scale * D["c"][j - 1] / D["ref"][j], scale)
        ex[act], delayed[act] = j, k > 1
        at_open = D["o"][j] * Q > ld[j]
        at_close = ~at_open & (D["c"][j] * Q > ld[j])
        px[act] = np.where(at_open, D["o"][j], D["c"][j]) * scale     # 都賣不掉先記最後收盤，之後會被蓋掉
        delayed[act] |= ~at_open
        stay = ~at_open & ~at_close & (j < last_row[act])
        act, scale = act[stay], scale[stay]
        if not len(act):
            break
    return px, ex, delayed


# ---------- 統計 ----------
def newey_west_t(x, lags=5):
    n = len(x)
    if n < 3:
        return None
    e = x - x.mean()
    s = e @ e / n
    for k in range(1, min(lags, n - 1) + 1):
        s += 2 * (1 - k / (lags + 1)) * (e[k:] @ e[:-k]) / n
    return float(x.mean() / math.sqrt(s / n)) if s > 0 else None


def as_date(i):
    return dt.date(i // 10000, i // 100 % 100, i % 100)


def by_day(day, x):
    u, inv, cnt = np.unique(day, return_inverse=True, return_counts=True)
    return u, np.bincount(inv, weights=x) / cnt, cnt


def portfolio(daily, cnt, years):
    eq = np.concatenate([[1.0], np.cumprod(1 + daily * np.minimum(1.0, cnt * 0.10))])
    return {"cagr_pct": 100 * (eq[-1] ** (1 / years) - 1) if eq[-1] > 0 else -100.0,
            "mdd_pct": 100 * float((eq / np.maximum.accumulate(eq) - 1).min())}


def summarise(rows, S, first_date=START):
    """rows＝買進那一列。first_date＝年化起點。"""
    end = as_date(S.last_date) + dt.timedelta(days=1)
    end_i = end.year * 10000 + end.month * 100 + end.day
    res = {}
    for name, a, b in (("all", first_date, end_i), ("IS", first_date, min(OOS_START, end_i)), ("OOS", OOS_START, end_i)):
        r = rows[(S.date[rows] >= a) & (S.date[rows] < b)]
        if not len(r):
            res[name] = {"n": 0}
            continue
        g, day = S.gross[r], S.day[r]
        years = (as_date(b) - as_date(a)).days / 365.25 if b != end_i else (end - as_date(a)).days / 365.25
        m = {"n": len(r), "gross_pct": 100 * float(g.mean())}
        for c, (buy, sell) in COSTS.items():
            net = (1 + g) * (1 - sell) / (1 + buy) - 1
            m[f"{c}_pct"] = 100 * float(net.mean())
            _, dm, cnt = by_day(day, net)
            if c == "c1":
                m["t_c1_daily"] = newey_west_t(dm)
            if c != "cf":
                m[f"portfolio_{c}"] = portfolio(dm, cnt, years)
        _, ex, _ = by_day(day, g - S.u_gross[day])     # 減同一天股票池平均，先平均成一天一個數
        m["excess_over_U_pct"], m["t_excess_daily"] = 100 * float(ex.mean()), newey_west_t(ex)
        _, ex, _ = by_day(day, S.gross_clip[r] - S.u_gross_clip[day])
        m["excess_over_U_clipped_pct"] = 100 * float(ex.mean())
        clean = ~S.odd[r]
        m["median_gross_pct"] = 100 * float(np.median(g))
        m["days_with_trades"] = len(ex)
        m["delayed_exit_pct"] = 100 * float(S.delayed[r].mean())
        m["n_price_outside_limits"] = int((~clean).sum())
        m["gross_pct_without_those"] = 100 * float(g[clean].mean()) if clean.any() else None
        res[name] = m
    return res


def top_n(rows, score, day, tie, n):
    """每天分數最高 n 檔。"""
    k = np.lexsort((tie, -score, day))
    d = day[k]
    start = np.flatnonzero(np.r_[True, d[1:] != d[:-1]])
    rank = np.arange(len(k)) - np.repeat(start, np.diff(np.r_[start, len(k)]))
    return rows[k[rank < n]]


# ---------- 特徵 ----------
class Setup:
    pass


def build(path):
    D, n_ids = load(path)
    N = len(D["date"])
    log(f"loaded {N:,} rows")
    S = Setup()
    S.date, S.stock, pos = D["date"], D["stock"], D["pos"]
    S.n_ids, S.last_date = n_ids, int(S.date.max())
    dates, S.day = np.unique(S.date, return_inverse=True)
    nd = len(dates)
    weekday = np.array([as_date(int(x)).weekday() for x in dates])
    o, h, l, c, v, ref = (D[k] for k in ("o", "h", "l", "c", "v", "ref"))
    size = np.bincount(S.stock, minlength=n_ids)
    last_row = (np.cumsum(size) - 1)[S.stock]
    has_next = np.arange(N) < last_row

    up, dn = ref * 11, ref * 9
    lu, ld = up // tick(up) * tick(up), -(-dn // tick(dn)) * tick(dn)
    locked = (c * Q >= lu) & (pos > 0)
    out = (np.maximum(o, c) * Q > lu) | (np.minimum(o, c) * Q < ld)
    event_next = np.zeros(N, bool)
    event_next[:-1] = D["event"][1:] & has_next[:-1]

    px, S.exit_row, S.delayed = exits(D, last_row, ld)
    S.gross = px / c - 1
    S.gross_clip = np.clip(S.gross, -CLIP, CLIP)
    S.odd = out.copy()
    S.odd[:-1] |= out[1:] & has_next[:-1]

    B = Lookback(pos)
    sum20, sum60 = (B.lag(B.total(v, w)) for w in (20, 60))
    adv20 = sum20 / 20
    with np.errstate(invalid="ignore"):
        S.U = (sum20 >= 20 * U_TURNOVER) & (B.lag(c) >= U_CLOSE * P) & (pos >= U_DAYS)
    # 「事前就能篩」和「事後才知道買不買得到」分開記
    S.known_ok = S.U & ~event_next
    S.cand = S.known_ok & ~locked & np.isfinite(S.gross)
    S.u_gross = day_mean(S.day, S.gross, S.cand, nd)
    S.u_gross_clip = day_mean(S.day, S.gross_clip, S.cand, nd)
    S.n_no_exit = int((S.known_ok & ~locked & ~np.isfinite(S.gross) & (S.date >= START) & (S.date < S.last_date)).sum())

    r, night, intra = c / ref - 1, o / ref - 1, c / o - 1
    S.night20 = B.total(night, 20, 1) / 20
    S.sum60 = sum60

    lr = np.log1p(r)
    adj_log = np.cumsum(np.where(pos > 0, lr, 0.0))           # 每檔差一個常數，只在同一檔裡相減
    rng = h - l
    f = {"r": r, "gap": night, "intraday": intra,
         "pos": np.where(rng > 0, (c - l) / np.maximum(rng, 1), 1.0)}
    with np.errstate(divide="ignore", invalid="ignore"):
        f["vr"] = v / adv20
    for w in (5, 20, 60):
        f[f"night{w}"] = B.total(night, w, 1) / w
        f[f"intra{w}"] = B.total(intra, w, 1) / w
        f[f"ret{w}"] = np.expm1(B.total(lr, w, 1))
    m20, q20 = B.total(r, 20, 1) / 20, B.total(r * r, 20, 1) / 20
    f["vol20"] = np.sqrt(np.maximum(q20 - m20 ** 2, 0) * 20 / 19)
    f["from_high60"] = np.expm1(adj_log - B.highest(adj_log + np.log(h / c), 60))   # 收盤離含當天的 60 日最高價
    f["lock5"] = B.total(locked, 5)

    log_adv = np.log(np.maximum(adv20, 1))
    inst = {}
    for name in ("fi", "tr"):                                 # t−1 買超金額 / 前 20 日均額（同 A11 的比法）
        with np.errstate(divide="ignore", invalid="ignore"):
            inst[name] = B.lag(D[name] * (c / P)) / adv20
    mkt = day_mean(S.day, r, S.U, nd)
    mkt_prev = np.r_[np.nan, mkt[:-1]]
    gap_today = day_mean(S.day, night, S.U, nd)

    f32 = lambda x: np.where(np.isfinite(x), x, np.nan).astype(np.float32)
    # 只留會用到的列（股票池、2015-07 起），再由先股票改成先日期
    keep = np.flatnonzero(S.known_ok & (S.date >= TRAIN_START))
    S.rows = keep[np.argsort(S.day[keep], kind="stable")]
    k = S.rows
    S.X1 = np.column_stack([f32(x[k]) for x in f.values()]
                           + [f32(x[k]) for x in (log_adv, inst["fi"], inst["tr"], mkt[S.day], weekday[S.day])])
    # M2：r…lock5 全部退一個有成交日；法人本來就是 t−1；加今天跳空
    S.X2 = np.column_stack([f32(B.lag(x)[k]) for x in f.values()]
                           + [f32(x[k]) for x in (log_adv, inst["fi"], inst["tr"], mkt_prev[S.day], weekday[S.day],
                                                  night, gap_today[S.day])])
    S.names1 = list(f) + ["log_adv20", "foreign_t-1", "trust_t-1", "mkt_ew", "weekday"]
    S.names2 = [x + "_lag1" for x in f] + ["log_adv20", "foreign_t-1", "trust_t-1", "mkt_ew_lag1", "weekday",
                                          "gap_today", "mkt_gap_today"]
    S.n_days = nd
    S.has_next, S.event_next, S.locked = has_next, event_next, locked
    log(f"features done, {len(k):,} universe rows since {TRAIN_START}")
    return S


# ---------- 機器學習 ----------
def predict(S, X, shuffle_seed=None, info=None):
    """每年用之前的資料重訓。回傳跟 S.rows 對齊的預測（沒預測的是 NaN）。"""
    k = S.rows
    date, day, cand = S.date[k], S.day[k], S.cand[k]
    y_raw = S.gross_clip[k]
    exit_date = np.where(cand, S.date[S.exit_row[k]], 0)
    pred = np.full(len(k), np.nan)
    for year in range(FIRST_PRED_YEAR, S.last_date // 10000 + 1):
        cut = year * 10000 + 101
        te = cand & (date >= cut) & (date < cut + 10000)
        # 買進日和賣出日都要在預測年之前；當天平均也只用這些列算，延後賣到隔年的不會混進來
        tr = np.flatnonzero(cand & (date < cut) & (exit_date < cut))
        if not te.any() or len(tr) < 1000:
            continue
        y = y_raw[tr] - day_mean(day[tr], y_raw[tr], np.ones(len(tr), bool), S.n_days)[day[tr]]
        if shuffle_seed is not None:                    # tr 已依日期排好：同一天內隨機換位
            order = np.lexsort((np.random.default_rng([shuffle_seed, year]).random(len(tr)), day[tr]))
            y = y[order]
        model = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
                                              min_samples_leaf=500, l2_regularization=1, random_state=0)
        model.fit(X[tr], y)
        pred[te] = model.predict(X[te])
        if info is not None:
            info.append({"year": year, "train_rows": len(tr), "trees": int(model.n_iter_),
                         "last_exit_in_train": int(exit_date[tr].max())})
    return pred


def ml_picks(S, pred):
    ok = np.isfinite(pred)
    tie = np.random.default_rng(12345).random(len(pred))     # 樹少時同分很多，用亂數，不偏向小股號
    return top_n(S.rows[ok], pred[ok], S.day[S.rows[ok]], tie[ok], TOP)


def rounded(x):
    if isinstance(x, dict):
        return {k: rounded(v) for k, v in x.items()}
    if isinstance(x, list):
        return [rounded(v) for v in x]
    return round(x, 4) if isinstance(x, float) else x


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    S = build(sys.argv[1])
    out, audit = {}, {}

    # A8★：股票池裡前 60 日均額前 150 名，再取 20 日平均隔夜報酬最高 10 檔
    base = np.flatnonzero(S.U & (S.date >= START))
    big = top_n(base, S.sum60[base], S.day[base], S.stock[base], LARGE)
    a = big[S.cand[big]]
    out["A8"] = summarise(top_n(a, S.night20[a], S.day[a], S.stock[a], TOP), S)
    b = big[S.known_ok[big]]
    b = top_n(b, S.night20[b], S.day[b], S.stock[b], TOP)
    out["A8_alt_rank_before_fill_check"] = summarise(b[S.cand[b]], S)
    log("A8 done")

    trees = {}
    models = {"M1": S.X1, "M2": S.X2}
    picks = {}
    first = START
    for name, X in models.items():
        trees[name] = []
        picks[name] = p = ml_picks(S, predict(S, X, info=trees[name]))
        if len(p):
            first = int(S.date[p].min())
        out[name] = summarise(p, S, first)
        log(f"{name} done")
    # 對照：同期間股票池全部等權買
    c = np.flatnonzero(S.cand & (S.date >= first))
    out["U_all_candidates_same_period"] = summarise(c, S, first)

    # (b) 直接整理：贏同一天股票池平均多少
    for name in models:
        audit[f"b_{name}_excess_over_U"] = {
            per: {k: m.get(k) for k in ("excess_over_U_pct", "t_excess_daily", "excess_over_U_clipped_pct")}
            for per, m in out[name].items()}

    # (c) 第 t 天選股，晚一天做：t+1 收盤買、t+2 開盤賣。名單不變，做不到的（漲停、隔天有事件、沒賣出日）扣掉
    late = picks["M1"][S.has_next[picks["M1"]]] + 1
    ok = ~S.event_next[late] & np.isfinite(S.gross[late]) & ~S.locked[late]
    audit["c_M1_one_day_late"] = summarise(late[ok], S, first)
    audit["c_M1_one_day_late"]["n_dropped_unfillable"] = int(len(picks["M1"]) - ok.sum())

    # (a) 訓練前把目標在同一天內打散
    runs = {name: [] for name in models}
    one_round = 0
    for seed in range(MAX_SHUFFLES):
        if seed and time.time() - T0 + 1.2 * one_round > SHUFFLE_DEADLINE:
            break
        t = time.time()
        for name, X in models.items():
            info = []
            m = summarise(ml_picks(S, predict(S, X, shuffle_seed=seed, info=info)), S, first)
            runs[name].append({per: {k: v.get(k) for k in ("n", "gross_pct", "excess_over_U_pct", "t_excess_daily")}
                               for per, v in m.items()} | {"trees": [x["trees"] for x in info]})
        one_round = time.time() - t
        log(f"shuffle {seed} done")
    for name, rs in runs.items():
        e = [x["all"]["excess_over_U_pct"] for x in rs if x["all"]["n"]]
        audit[f"a_{name}_shuffled_target"] = {
            "mean_excess_over_U_pct": float(np.mean(e)) if e else None, "runs": rs}

    res = {"meta": {"last_date": S.last_date, "n_stocks": S.n_ids, "costs": COSTS, "first_prediction_day": first,
                    "n_skipped_no_later_trade": S.n_no_exit, "features_M1": S.names1, "features_M2": S.names2,
                    "fits": trees, "seconds": round(time.time() - T0, 1)},
           "settings": out, "leak_audit": audit}
    with open(sys.argv[3], "w", encoding="utf-8") as fh:
        json.dump(rounded(res), fh, ensure_ascii=False, indent=1)

    head = ("gross_pct", "c1_pct", "c2_pct", "cf_pct", "t_c1_daily", "excess_over_U_pct", "t_excess_daily")
    print(f"{'setting':34}{'per':>4}{'n':>9}" + "".join(f"{x[:10]:>11}" for x in head)
          + f"{'CAGRc1':>9}{'MDDc1':>9}{'CAGRc2':>9}{'MDDc2':>9}")
    for k, v in {**out, "c_M1_one_day_late": audit["c_M1_one_day_late"]}.items():
        for per in ("all", "IS", "OOS"):
            m = v[per]
            if m["n"]:
                print(f"{k:34}{per:>4}{m['n']:>9}" + "".join(f"{float('nan') if m[x] is None else m[x]:11.3f}" for x in head)
                      + "".join(f"{m[p][q]:9.2f}" for p in ("portfolio_c1", "portfolio_c2") for q in ("cagr_pct", "mdd_pct")))
    for name in models:
        for i, x in enumerate(audit[f"a_{name}_shuffled_target"]["runs"]):
            print(f"a_{name}_shuffled seed {i}: " + "  ".join(
                f"{per} {x[per]['excess_over_U_pct']:.3f}% (t {x[per]['t_excess_daily'] or 0:.2f})"
                for per in ("all", "IS", "OOS") if x[per]["n"]) + f"  trees {x['trees']}")
    log("finished")


if __name__ == "__main__":
    main()
