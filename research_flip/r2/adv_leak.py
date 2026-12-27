"""adv 檢查 1：截斷和竄改測試。"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from adv_common import *  # noqa: E402,F403
import gc  # noqa: E402
import sqlite3  # noqa: E402
np.seterr(all="ignore")
R = {}
_rs = pd.read_sql


def build(cut=None, mess=None):
    """cut：只留 date<=cut 的所有資料。mess='bar' 改最後一天的高低收量；'inst' 改最後一天法人。"""
    def rs(q, con, params=None):
        d = _rs(q, con, params=params)
        if cut and "date" in d.columns:
            d = d[d.date.astype(str) <= cut].reset_index(drop=True)
            last = d.date.astype(str) == cut
            if mess == "bar" and "turnover" in d.columns:
                f = np.where(np.arange(len(d)) % 2 == 0, 1.03, .97)
                nc = (d.close * f).where(last, d.close).astype(float)
                d["close"] = nc
                d["high"], d["low"] = np.maximum(d.high * np.where(last, 1.01, 1), nc), np.minimum(d.low * np.where(last, .99, 1), nc)
                for c in ("volume", "turnover"):
                    d[c] = (d[c] * np.where(last, 3, 1)).astype(float)
            if mess == "inst" and "foreign_net" in d.columns:
                for c in ("foreign_net", "trust_net", "dealer_net"):
                    d[c] = (d[c].astype(float) * np.where(last, -7, 1)) + last * 12345678
        return d
    pd.read_sql = rs
    g = {"__name__": "x"}
    try:
        front(g, CUT_FEAT)
    finally:
        pd.read_sql = _rs
    return g


def grab(g, days):
    D = g["D"]
    k = np.where((D["adv20"] >= 1e8) & np.isin(D["date"], days))[0]
    ix = pd.MultiIndex.from_arrays([g["X"]["names"][D["sid"][k]], D["date"][k]])
    o = {}
    for nm, f, m in (("A", g["fA"], g["MA"]), ("B", g["fB"], g["MB"])):
        o[nm] = pd.DataFrame({**{a: np.asarray(v, float)[k] for a, v in f.items()}, **{"m_" + a: np.asarray(v, float)[D["di"][k]] for a, v in m.items()}}, index=ix)
    return o


def diff(a, b):
    """逐欄比較：不同的列數比例（容差 1e-6 相對）和缺值不一致。"""
    j = a.index.intersection(b.index)
    x, y = a.loc[j], b.loc[j]
    o = {"列數": [len(a), len(b), len(j)], "有變的欄位": {}}
    for c in x.columns:
        u, v = x[c].values, y[c].values
        bad = (np.isfinite(u) != np.isfinite(v)) | (np.abs(u - v) > 1e-6 * (1 + np.abs(u)))
        if bad.any():
            z = np.abs(u - v)[bad]
            o["有變的欄位"][c] = [round(100 * float(bad.mean()), 3), float(np.nanmax(z)) if np.isfinite(z).any() else None]
    return o


G0 = build()
cal = G0["X"]["cal"]
cuts = [c for c in ("2019-07-01", "2021-10-01", "2023-08-15")]
cuts = [str(cal[np.searchsorted(cal, np.datetime64(c), side="right") - 1])[:10] for c in cuts]
ref = {}
for c in cuts:
    i = np.searchsorted(cal, np.datetime64(c))
    ref[c] = (cal[i - 19:i + 1], grab(G0, cal[i - 19:i + 1]))
D = G0["D"]
# 欄位缺漏：下市股對現存股
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
st = _rs("SELECT stock_id, market, industry, delisted_on FROM stocks", con).set_index("stock_id")
inst_n = _rs("SELECT substr(date,1,4) y, count(*) n FROM institutional GROUP BY 1", con)
con.close()
nm = pd.Series(G0["X"]["names"])
dl = nm.map(st.delisted_on).notna().values[D["sid"]]
noind = nm.map(st.industry).isna().values[D["sid"]]
nomk = nm.map(st.market).isna().values[D["sid"]]
U = D["adv20"] >= 1e8
w = U & (D["date"] >= np.datetime64("2016-01-01"))
yr = pd.DatetimeIndex(D["date"]).year.values
R["缺漏"] = {"U列數": int(w.sum()), "下市股占U列%": r3(100 * dl[w].mean()), "U裡下市檔數": int(len(np.unique(D["sid"][w & dl]))), "產業空白占%": {"下市": r3(100 * noind[w & dl].mean()), "現存": r3(100 * noind[w & ~dl].mean())},
           "市場別空白占%": {"下市": r3(100 * nomk[w & dl].mean()), "現存": r3(100 * nomk[w & ~dl].mean())},
           "前一日外資缺值%": {"下市": r3(100 * (~np.isfinite(D["pfv"][w & dl])).mean()), "現存": r3(100 * (~np.isfinite(D["pfv"][w & ~dl])).mean())},
           "前一日外資缺值%分年": {int(y): r3(100 * (~np.isfinite(D["pfv"][w & (yr == y)])).mean()) for y in np.unique(yr[w])}, "法人列數分年": {a: int(b) for a, b in inst_n.values if a < "2025"}}
f2 = {k: np.isfinite(v)[w].mean() for k, v in G0["fB"].items()}
R["缺值最多的特徵%"] = {k: r3(100 * (1 - v)) for k, v in sorted(f2.items(), key=lambda t: t[1])[:8]}
# 颱風等臨時休市：gapdays 用到「明天有沒有開」；列出非週末、只多停 1 天的次數
gd = G0["M"]["gapdays"]
R["非週五而下個交易日>1天的次數"] = int(((gd > 1) & (pd.DatetimeIndex(cal).dayofweek.values < 4)).sum())
del G0, D
gc.collect()
for c in cuts:
    g = build(c)
    x = grab(g, ref[c][0])
    R["截斷 " + c] = {n: diff(ref[c][1][n], x[n]) for n in "AB"}
    del g
    gc.collect()
    last = np.array([np.datetime64(c)])
    base = {n: x[n][x[n].index.get_level_values(1) == last[0]] for n in "AB"}
    g = build(c, "bar")
    y = grab(g, last)
    R["竄改當天K棒 " + c] = {"A": diff(base["A"], y["A"]), "B有變的欄位數（應該很多）": len(diff(base["B"], y["B"])["有變的欄位"])}
    del g
    gc.collect()
    g = build(c, "inst")
    y = grab(g, last)
    R["竄改當天法人 " + c] = {n: diff(base[n], y[n]) for n in "AB"}
    del g
    gc.collect()
    print(c, "ok", flush=True)
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump(R, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
print(json.dumps(R, ensure_ascii=False)[:6000])
