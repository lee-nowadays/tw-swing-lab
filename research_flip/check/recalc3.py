"""勝率補算（SPEC.md 第 9 節）的獨立抽查：只依 SPEC.md 和 recalc.py 寫成，沒有看 flip.py / winrate.py / followup.py / 任何 results。

用法：python -I research_flip/check/recalc3.py <twswing.sqlite> <repo_root> <out.json>
（repo_root 只是固定介面，這支程式用不到。）只輸出彙總數字，不輸出股號和價格。

讀檔、漲跌停價、賣出規則沿用同資料夾的 recalc.py；訊號、停利、勝率統計在這裡重寫。
規格沒寫死的地方在 out.json 的 meta.choices，有影響的另外出一組 *_alt。
"""
import importlib.util
import json
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

sys.dont_write_bytecode = True              # 不在 repo 留 __pycache__
_spec = importlib.util.spec_from_file_location("recalc", Path(__file__).resolve().with_name("recalc.py"))
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

Q, P = rc.Q, rc.P
C1 = (rc.FEE, rc.FEE + rc.TAX)
C2 = (rc.C2_BUY, rc.C2_SELL)
EVER = (1 + C2[0]) / (1 - C2[1])       # 隔天最高價要到買價的幾倍，c2 後才算賺
EPS = 1e-9                             # 還原價是浮點數，門檻比較留一點點容差

CHOICES = {
    "A5": "收盤 ≤ LD 且 r ≤ −5% 一律算（含高＝低）；其他高＝低的日子 pos＝1，不算",
    "A6": "3 日報酬＝還原收盤[t]/還原收盤[t−3]−1；200 日均線含第 t 天，不滿 200 天不做",
    "A2": "前 60 日最高收盤＝t−60～t−1 的還原收盤",
    "TP3": "最高 ≥ 買價×1.03 就成交在 max(開盤, 買價×1.03)，不取升降單位；沒到就收盤賣，收盤 ≤ LD 賣不掉則照第 2 節往後等",
    "TP3_alt": "同 TP3，但沒到就一律用隔天收盤價賣，收盤跌停也當作賣得掉",
    "worst1": "np.quantile 線性內插；L3_q50 是加權分位（累積權重第一次 ≥ 1% 的那筆）",
    "win": "淨報酬 > 0；賠＝淨報酬 ≤ 0",
}


def take_profit(s, i, buy, mult, defer):
    """隔天掛停利，回傳 (賣價, 是否延後)。隔天沒有事件（事前已排除）。"""
    j = i + 1
    target = buy * mult
    if s.h[j] >= target * (1 - 1e-12):
        return max(s.o[j], target), False
    if s.c[j] * Q > s.ld[j] or not defer:
        return s.c[j], False
    if j + 1 >= s.n:
        return s.c[j], True
    # 隔天收盤跌停：從再下一天照「開盤→收盤→再等」賣，總天數上限不變
    last = min(j + rc.MAX_EXIT_DAYS, s.n) - 1
    scale = 1.0
    for k in range(j + 1, last + 1):
        if s.event[k]:
            scale *= s.c[k - 1] / s.ref[k]
        for px in (s.o[k], s.c[k]):
            if px * Q > s.ld[k]:
                return px * scale, True
    return s.c[last] * scale, True


def scan(s, add):
    n = s.n
    if n <= rc.U_DAYS + 1:
        return
    d = np.array(s.d)
    o, h, l, c = (np.array(x, dtype=np.int64) for x in (s.o, s.h, s.l, s.c))
    v = np.array(s.v, dtype=np.int64)
    ref, lu, ld = (np.array([0] + x[1:], dtype=np.int64) for x in (s.ref, s.lu, s.ld))
    ev = np.array(s.event)

    # 還原收盤：事件日之後的價格乘回去
    step = np.ones(n)
    for k in np.flatnonzero(ev):
        step[k] = s.c[k - 1] / s.ref[k]
    adj = pd.Series(c * np.cumprod(step))

    csum = np.concatenate([[0], np.cumsum(v)])
    idx = np.arange(n)
    vsum = np.zeros(n, dtype=np.int64)
    vsum[20:] = csum[20:n] - csum[0:n - 20]            # t−20 … t−1
    prev_c = np.concatenate([[0], c[:-1]])
    nxt_ok = np.zeros(n, dtype=bool)
    nxt_ok[:-1] = ~ev[1:]                              # 有下一個成交日，而且沒有事件
    base = (idx >= rc.U_DAYS) & (vsum >= 20 * rc.U_TURNOVER) & (prev_c >= rc.U_CLOSE * P) & nxt_ok & (d >= rc.START)
    if not base.any():
        return

    locked = c * Q >= lu
    hi60 = adj.shift(1).rolling(60).max().to_numpy()
    ma200 = adj.rolling(200).mean().to_numpy()
    r3 = (adj / adj.shift(3)).to_numpy()
    a = adj.to_numpy()
    vr2 = v * 20 >= 2 * vsum
    with np.errstate(invalid="ignore"):
        a2 = base & ~locked & (a > hi60 * (1 + EPS)) & vr2 & (c > ref)
        a6 = base & ~locked & (r3 <= 0.9 + EPS) & (a > ma200 * (1 + EPS))
    near_low = (h > l) & (10 * (c - l) <= 2 * (h - l))
    lim_down = c * Q <= ld
    a5 = base & ~locked & (c * 100 <= ref * 95) & (near_low | lim_down)
    open_ok = base & (o * Q < lu)

    def flip(name, i, buy):
        px, delayed, _ = s.sell(i)
        add(name, s, i, buy, px, delayed)

    for i in np.flatnonzero(a2):
        flip("A2", i, s.c[i])
    for i in np.flatnonzero(a5):
        flip("A5", i, s.c[i])
        if h[i] == l[i]:
            add.count["A5_flat_limit_down"] += 1
    for i in np.flatnonzero(a6):
        flip("A6", i, s.c[i])
        for name, defer in (("A6_TP3", True), ("A6_TP3_alt", False)):
            px, delayed = take_profit(s, i, s.c[i], 1.03, defer)
            add(name, s, i, s.c[i], px, delayed)
    for i in np.flatnonzero(open_ok & (h * 100 >= ref * 107)):
        p = rc.trigger(s.ref[i], 7)
        if s.h[i] * Q >= p:
            flip("B1", i, max(s.o[i], p / Q))
    for i in np.flatnonzero(open_ok & (h * Q >= lu)):
        flip("L3_locked" if locked[i] else "L3_unlocked", i, s.lu[i] / Q)


class Book:
    def __init__(self):
        self.rows = defaultdict(list)
        self.count = defaultdict(int)

    def __call__(self, name, s, i, buy, px, delayed):
        g = px / buy
        self.rows[name].append((s.d[i], g, s.h[i + 1] >= buy * EVER, delayed,
                                s.out_of_band(i) or s.out_of_band(i + 1), s.sid, i, buy, px))

    def frame(self, name):
        return pd.DataFrame(self.rows[name], columns=["date", "g", "ever", "delayed", "odd", "sid", "i", "buy", "px"])


def stats(df):
    """df 有 w（權重）。全部 % 為單位。"""
    if not len(df):
        return {"n": 0}
    w = df["w"].to_numpy(float)
    g = df["g"].to_numpy(float)
    W = w.sum()
    avg = lambda x, m=None: float((x * w).sum() / W) if m is None else (float((x[m] * w[m]).sum() / w[m].sum()) if m.any() else None)
    net1 = g * (1 - C1[1]) / (1 + C1[0]) - 1
    net2 = g * (1 - C2[1]) / (1 + C2[0]) - 1
    if (w == 1).all():
        q01 = float(np.quantile(net2, 0.01))
    else:
        k = np.argsort(net2, kind="stable")
        q01 = float(net2[k][np.searchsorted(np.cumsum(w[k]), 0.01 * W - 1e-9)])
    win, loss = avg(net2, net2 > 0), avg(net2, net2 <= 0)
    out = {
        "n": int(len(df)), "n_weighted": float(W),
        "win_gross_pct": 100 * avg((g > 1).astype(float)),
        "win_c1_pct": 100 * avg((net1 > 0).astype(float)),
        "win_c2_pct": 100 * avg((net2 > 0).astype(float)),
        "avg_win_c2_pct": None if win is None else 100 * win,
        "avg_loss_c2_pct": None if loss is None else 100 * loss,
        "mean_gross_pct": 100 * avg(g - 1), "mean_c1_pct": 100 * avg(net1), "mean_c2_pct": 100 * avg(net2),
        "breakeven_win_c2_pct": None if win is None or loss is None else 100 * -loss / (win - loss),
        "worst1_quantile_c2_pct": 100 * q01, "worst1_mean_c2_pct": 100 * avg(net2, net2 <= q01),
        "ever_ahead_next_day_pct": 100 * avg(df["ever"].to_numpy(float)),
        "delayed_exit_pct": 100 * avg(df["delayed"].to_numpy(float)),
        "n_price_outside_limits": int(df["odd"].sum()),
    }
    out["win_over_half_but_loses_c1"] = out["win_c1_pct"] > 50 and out["mean_c1_pct"] < 0
    out["win_over_half_but_loses_c2"] = out["win_c2_pct"] > 50 and out["mean_c2_pct"] < 0
    return {k: round(x, 4) if type(x) is float else x for k, x in out.items()}


def run(db):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    ids = [r[0] for r in con.execute("SELECT DISTINCT stock_id FROM prices ORDER BY stock_id")]
    ids = [x for x in ids if len(x) == 4 and x.isascii() and x.isdigit() and x[0] != "0"]
    events = defaultdict(list)
    for sid, date, b, a in con.execute("SELECT stock_id, substr(date,1,10), before_price, after_price "
                                       "FROM corporate_actions ORDER BY stock_id, date, kind"):
        events[sid].append((date, b, a))
    book, last = Book(), ""
    for sid in ids:
        rows = con.execute("SELECT substr(date,1,10), open, high, low, close, turnover FROM prices "
                           "WHERE stock_id=? ORDER BY date", (sid,)).fetchall()
        s = rc.Stock(sid, rows, events.get(sid, []))
        if s.n:
            last = max(last, s.d[-1])
        scan(s, book)
    con.close()
    return book, last, len(ids)


def frames(book):
    out = {k: book.frame(k).assign(w=1.0) for k in
           ("A2", "A5", "A6", "B1", "L3_unlocked", "L3_locked", "A6_TP3", "A6_TP3_alt")}
    out["L3_q50"] = pd.concat([out["L3_unlocked"], out["L3_locked"].assign(w=0.5)], ignore_index=True)
    return out


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    t0 = time.time()
    book, last, n_ids = run(sys.argv[1])
    res = {"meta": {"last_date": last, "n_stocks": n_ids, "c1": C1, "c2": C2, "choices": CHOICES,
                    "n_A5_flat_limit_down": book.count["A5_flat_limit_down"]}, "settings": {}}
    for name, df in frames(book).items():
        res["settings"][name] = {"all": stats(df), "IS": stats(df[df["date"] < rc.OOS_START]),
                                 "OOS": stats(df[df["date"] >= rc.OOS_START])}
    res["meta"]["seconds"] = round(time.time() - t0, 1)
    with open(sys.argv[3], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    cols = ["n", "win_gross_pct", "win_c1_pct", "win_c2_pct", "avg_win_c2_pct", "avg_loss_c2_pct", "mean_c2_pct",
            "worst1_quantile_c2_pct", "worst1_mean_c2_pct", "ever_ahead_next_day_pct"]
    print(f"{'setting':13}{'per':>4}" + "".join(f"{c.replace('_pct', '')[:12]:>13}" for c in cols))
    for name, per in res["settings"].items():
        for k, m in per.items():
            print(f"{name:13}{k:>4}" + "".join(f"{m[c]:13.3f}" if isinstance(m.get(c), float) else f"{str(m.get(c)):>13}" for c in cols))
    print(res["meta"]["seconds"], "s")


if __name__ == "__main__":
    main()
