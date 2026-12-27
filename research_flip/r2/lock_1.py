"""鎖住段（2025-01-01 起）一次算完。規則見 RULES_exec.md 乙。用法：python lock_1.py <db> <root> <out>
沒有 LOCKBOX=1：同一套程式算 2022～2024 當乾跑（job 代號不要用 lock 開頭）。
有 LOCKBOX=1：算 2025 起；2022～2024 只拿來跟舊結果比對，不另外報。"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from exec_lib import *  # noqa: E402,F403
from exec_lib import _pc  # noqa: E402
import contextlib  # noqa: E402
import io  # noqa: E402
import sqlite3  # noqa: E402
import time  # noqa: E402

EXCL = False                          # 主要結論用哪一種：False＝不剔除疑似注意／處置股。兩種都會輸出
EX6, EX30 = .25, 1.0
OPEN = os.environ.get("LOCKBOX") == "1"
VAL = (2022, 2023, 2024)
REPORT = (2025, 2026) if OPEN else VAL
YEARS = tuple(sorted(set(VAL + REPORT)))
R2 = sys.argv[2] + "/research_flip/r2/"
DB = sys.argv[1]

g_ = front(sys.argv[2], YEARS, 20990101 if OPEN else 20250101)
D, M, X, PR, ok, U, di, um, Q, YR = (g_[k] for k in ("D", "M", "X", "PR", "ok", "U", "di", "um", "Q_", "YR"))
assert X["locked"] == (not OPEN)
dt = pd.DatetimeIndex(X["cal"])
if not OPEN:
    assert dt[-1] < pd.Timestamp("2025-01-01")
AC, F, ref, LU, O, H = (D[k] for k in ("AC", "F", "ref", "LU", "O", "H"))
ALL = np.ones(len(di), bool)
P = Q.P

# ---------- 做法（基本條件、排序、每天最多幾檔、買價） ----------
t7 = lib.ceil_tick(np.nan_to_num(ref * 1.07))                                              # stack_1：漲 7% 觸發
e7 = t7 * F
trig = (H >= t7 - EPS) & (O < t7 - EPS) & (t7 < LU + EPS) & (t7 > 0) & (D["v20"] >= 1000 * 1000.0) & (e7 >= D["hc60"] * .97)
trig = trig & (D["rng20"] <= .15) & (D["maxr20"] < .05) & (e7 > D["hc60"])                    # 起漲第 1 根（無量）
top150 = topn(D, D["adv60"], 150, U)                                                       # event_1：ONM
with np.errstate(invalid="ignore"):
    t1 = (lib.lag((M["tx_close"] > M["tx_ma200"]).astype(float)) == 1) & (M["tx_r"] <= -.007)
can24 = U & ~D["ev1"] & Q.has & (P < LU - EPS) & np.isfinite(D["so1"])
p24 = Q.p["24"]
# 名稱：(基本條件, 分數或 None, 每天最多, 額外條件（排名後才套）, 還原買價或 None＝收盤, 原始買價, 小資金檔數, 小資金排序)
C = D["C"]
ST = {
    "候選 B-S >0.7% 最多1": (ok & (PR["B-S"] > .007), PR["B-S"], 1, None, None, C, 1, PR["B-S"]),
    "參考 B-S >1.0% 最多5": (ok & (PR["B-S"] > .010), PR["B-S"], 5, None, None, C, 5, PR["B-S"]),
    "參考 A-S >1.0% 最多5": (ok & (PR["A-S"] > .010), PR["A-S"], 5, None, None, C, 5, PR["A-S"]),
    "參考 stack 漲7%觸發＋起漲第1根": (trig, None, None, None, e7, t7, 5, None),
    "參考 event T1": (top150, D["on20"], 10, t1[di], None, C, 5, D["adv20"]),
    "13:24版 B-S >0.7% 最多1 買13:24": (can24 & (p24 > .007), p24, 1, None, P * F, P, 1, p24),
    "13:24版 B-S >0.7% 最多1 買收盤": (can24 & (p24 > .007), p24, 1, None, None, C, 1, p24),
    "13:24版 B-S >1.0% 最多5 買13:24": (can24 & (p24 > .010), p24, 5, None, P * F, P, 5, p24),
    "13:24版 B-S >1.0% 最多5 買收盤": (can24 & (p24 > .010), p24, 5, None, None, C, 5, p24),
}
CAND = "候選 B-S >0.7% 最多1"
PER = {**{str(y): (y, y) for y in REPORT}, "合計": (REPORT[0], REPORT[-1])}
yrow = YR[di]


# ---------- 對照：U 平均、0050 ----------
def hold0050():
    q = X["index_px"]
    q = q[q.stock_id == "0050"].set_index("date").sort_index().close.astype(float)
    q = q[q > 0]
    if len(q) < 100:
        return {"note": "資料庫沒有 0050"}
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    ca = pd.read_sql("SELECT date, before_price b, after_price a FROM corporate_actions WHERE stock_id='0050' AND date<?", con, params=("2100-01-01" if OPEN else "2025-01-01",))
    con.close()
    rf = q.shift(1)
    for d, b, a in zip(pd.to_datetime(ca.date), ca.b, ca.a):
        if d in rf.index and b > 0 and a > 0:
            rf[d] *= a / b
    r = (q / rf - 1).iloc[1:]
    bad = r[r.abs() > .25]                                                                 # 公司行動表漏掉的分割：用最接近的整數倍補
    for d in bad.index:
        k = rf[d] / q[d]
        n = round(k) if k > 1 else 1 / max(round(1 / k), 1)
        r[d] = q[d] / (rf[d] / n) - 1
    o = {"corp_actions_used": int(ca.date.between(str(REPORT[0]), str(REPORT[-1] + 1)).sum()), "fixed_splits": int(len(bad))}
    for nme, (a, b) in PER.items():
        s = r[(r.index.year >= a) & (r.index.year <= b)]
        if len(s):
            c = (1 + s).cumprod()
            o[nme] = {"days": len(s), "total_pct": _pc(c.iloc[-1] - 1, 1), "cagr_pct": _pc(c.iloc[-1] ** (252 / len(s)) - 1, 1), "mdd_pct": _pc((c / np.maximum(c.cummax(), 1) - 1).min(), 1)}
    return o


def bench():
    o = {}
    for nme, (a, b) in PER.items():
        m = (YR >= a) & (YR <= b) & np.isfinite(um)
        if m.any():
            o[nme] = {"days": int(m.sum()), "first": str(dt[(YR >= a) & (YR <= b)][0].date()), "last": str(dt[(YR >= a) & (YR <= b)][-1].date()), "U平均隔夜毛%": _pc(um[m].mean()), "t": nw_t(um[m]), "c2": _pc(net(um[m], "c2").mean())}
    return o


# ---------- 跑 ----------
def acct(tr, px, slots, rank, a, b):
    k, g, d = tr
    D2 = {"C": px}
    span = dt[(YR >= a) & (YR <= b)]
    yrs = max((span[-1] - span[0]).days / 365.25, .1)
    o = {}
    for fn, fee in (("6折", lib.F6), ("不打折", lib.F1)):
        for cp in (100000, 300000, 1000000):
            for lot in ("board", "odd"):
                for mf in (20, 1):
                    r = account(D2, dt, tr, cp, slots, lot, fee=fee, minfee=mf, rank=rank)
                    o[f"{fn} {cp//10000}萬 {'整股' if lot == 'board' else '零股'} 低消{mf}"] = [round(100 * ((max(r["end"], 1) / cp) ** (1 / yrs) - 1), 1), r["mdd"], r["trades"], r["skipped"], r["win"], r["end"]]
    return o


def sel_of(v, excl):
    b, score, n, post, ent, px, slots, rank = v
    if excl:
        e = AC if ent is None else ent
        with np.errstate(invalid="ignore"):
            b = b & ~((e / D["AC6"] - 1 > EX6) | (e / D["AC30"] - 1 > EX30))
    s = b if score is None else topn(D, score, n, b)
    return s if post is None else s & post


RES, CHK_TR = {}, {}
for excl in (EXCL, not EXCL):
    tag = "剔除疑似注意處置股" if excl else "不剔除"
    RES[tag] = {}
    for nme, v in ST.items():
        L = Log(D, M, X, "lock")
        s = sel_of(v, excl) & (yrow >= YEARS[0]) & (yrow <= YEARS[-1])
        ent, px, slots, rank = v[4], v[5], v[6], v[7]
        with contextlib.redirect_stdout(io.StringIO()):                                     # 不讓比對年份以外的東西洩到紀錄
            L.ev(nme, s, entry=ent, univ=ALL, keep=True)
        tr = L.TR.get(nme)
        o = RES[tag][nme] = {"periods": {}, "account_cols": ["年化%", "最大回檔%", "成交筆數", "買不起跳過", "勝率%", "期末"], "account": {}}
        if tr is None or len(tr[0]) == 0:
            continue
        if not excl:
            CHK_TR[nme] = tr
        yt = YR[tr[2]]
        for pn, (a, b) in PER.items():
            m = (yt >= a) & (yt <= b)
            z = full_stats(L, tr, m)
            if z["n"]:
                d = tr[2][m]
                z["U同日平均毛%"] = _pc(np.nanmean(um[np.unique(d)]))
                z["扣U同日後毛%"] = _pc(np.nanmean(tr[1][m] - um[d]))
                o["account"][pn] = acct(tuple(x[m] for x in tr), px, slots, rank, a, b)
            o["periods"][pn] = z
        z = o["periods"]["合計"]
        if z["n"]:
            o["pass_c2>0且t≥1.65"] = bool(z["c2"]["mean"] > 0 and z["c2"]["day_mean"] > 0 and (z["c2"]["t"] or 0) >= 1.65)
            print(tag, nme, {p: (q["n"], q["days"], q.get("gross"), q["c2"]["mean"] if q["n"] else None, q["c2"]["t"] if q["n"] else None) for p, q in o["periods"].items()}, flush=True)

# ---------- 和舊結果比對（2022～2024，不剔除） ----------
OLD = {CAND: ("select_1", "B-S >0.7% 最多1"), "參考 B-S >1.0% 最多5": ("select_1", "B-S >1.0% 最多5"), "參考 A-S >1.0% 最多5": ("select_1", "A-S >1.0% 最多5"),
       "參考 stack 漲7%觸發＋起漲第1根": ("stack_1", "S1stop b+起漲第1根(無量)"), "參考 event T1": ("event_1", "5 T1 200日線上＋今天≤−0.7% ONM")}
CHK = {}
for nme, (f, key) in OLD.items():
    old = json.load(open(R2 + f"out/{f}.json"))["results"][key]
    tr = CHK_TR.get(nme)
    if tr is None:
        CHK[nme] = {"same": False, "note": "沒有交易"}
        continue
    yt = YR[tr[2]]
    m = np.isin(yt, VAL)
    n_ = Log(D, M, X).seg_stats(tr[1][m], tr[2][m]) if m.any() else {}
    ks = ("n", "days", "gross", "gross_win", "avg_win", "avg_loss", "worst1")
    diff = {k: [old["val"][k], n_.get(k)] for k in ks if old["val"][k] != n_.get(k)}
    for c in ("c1", "c2", "c3", "cf"):
        diff.update({f"{c}.{k}": [old["val"][c][k], n_.get(c, {}).get(k)] for k in ("mean", "win", "day_mean", "t") if old["val"][c][k] != n_.get(c, {}).get(k)})
    by = {str(y): [int((yt == y).sum()), _pc(tr[1][yt == y].mean()), _pc(net(tr[1][yt == y], "c2").mean())] for y in VAL if (yt == y).any()}
    diff.update({f"y{y}": [old["by_year"].get(y), by.get(y)] for y in map(str, VAL) if old["by_year"].get(y) != by.get(y)})
    CHK[nme] = {"same": not diff, "fields": len(ks) + 16 + 3, "diff": diff}
p1 = R2 + "out/exec_1.json"
if os.path.exists(p1):
    old = json.load(open(p1))["results"]
    for nme in ST:
        if nme.startswith("13:24版") and nme in CHK_TR:
            z = nme.split()
            q = old[f"B-S {z[2]} {z[3]}｜13:24資訊 {z[4]}"]
            tr = CHK_TR[nme]
            m = YR[tr[2]] == 2024
            now = Log(D, M, X).seg_stats(tr[1][m], tr[2][m])
            diff = {k: [q[k], now[k]] for k in ("n", "days", "gross", "c2") if q[k] != now[k]}
            CHK[nme + " (2024 對 exec_1)"] = {"same": not diff, "diff": diff}
print("比對", json.dumps(CHK, ensure_ascii=False), flush=True)
OUT = {"tag": "lock_1", "locked": not OPEN, "report_years": list(REPORT), "last_day": str(dt[-1].date()), "EXCL_main": EXCL, "excl_rule": {"6日": EX6, "30日": EX30}, "candidate": CAND,
       "benchmark_U": bench(), "benchmark_0050": hold0050(), "check_2022_2024": CHK, "bars": {"qc": Q.qc if not OPEN else {k: v for k, v in Q.qc.items() if k.endswith("pct")}, "usable_pct_by_year": {str(y): round(100 * float((U & Q.has & (yrow == y)).sum() / max((U & (yrow == y)).sum(), 1)), 1) for y in REPORT}, "tx": Q.tx_diag},
       "results": RES, "seconds": round(time.time() - lib.T0)}
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump(OUT, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
print("存", sys.argv[3], OUT["seconds"], "秒")
