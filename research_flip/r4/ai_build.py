"""做題目（代號 fetchai…）。輸出檔＝加密的題目（公鑰）；答案存到 $SAVE（流程用另一把鑰匙加密）。"""
import os, sys
os.environ["LOCKBOX"] = "1"
sys.path[:0] = [sys.argv[2] + "/research_flip/" + x for x in ("r2", "r3", "r4")]
import exec_lib as E  # noqa: E402
import opt_lib as O  # noqa: E402
from opt_lib import *  # noqa: E402,F403
from ai_lib import *  # noqa: E402,F403

YEARS = (2024, 2025, 2026)
g = E.front(sys.argv[2], YEARS, 20990101)
D, U, di, dt, YR, T, N, um, ok, raw, Q = (g[k] for k in ("D", "U", "di", "dt", "YR", "T", "N", "um", "ok", "raw", "Q_"))
P, F, M24 = Q.P, Q.F24, Q.M24
LU = D["LU"]
can = U & ~D["ev1"] & Q.has & (P < LU - g["EPS"]) & np.isfinite(D["so1"])
v0 = Q.p["24"].copy()
Z = g["mat"](g["fB"], g["MB"])
G = np.column_stack(list(g["MB"].values())).astype(float)
G[~np.isfinite(G)] = np.nan


class Avg:
    def __init__(s, ms):
        s.ms = ms

    def predict(s, x):
        return np.mean([m(x) for m in s.ms], 0)


for Y in YEARS:                         # 投票版，和 vote_1324.py 同一套
    b = dt.searchsorted(pd.Timestamp(Y, 1, 1)) - 5
    trees, ridges = [], []
    for i in range(1, NBAG + 1):
        keep = np.random.default_rng(1000 * i + Y).random(T) < .8
        tr = ok & (di < b) & keep[di]
        e = raw[tr] - um[di[tr]]
        trees.append(HistGradientBoostingRegressor(**{**g["HP"], "random_state": i}).fit(Z[tr], np.clip(e, *np.quantile(e, [.005, .995]))).predict)
        d = np.where(np.isfinite(um) & (np.arange(T) < b) & (dt >= "2015-07-01") & keep)[0]
        mu, sd = np.nanmean(G[d], 0), np.nanstd(G[d], 0)
        sd[~(sd > 0)] = 1
        f = lambda x, mu=mu, sd=sd: np.nan_to_num(np.clip((x - mu) / sd, -4, 4))  # noqa: E731
        ridges.append(lambda x, r=Ridge(alpha=100.).fit(f(G[d]), np.clip(um[d], *np.quantile(um[d], [.005, .995]))), f=f: r.predict(f(x)))
    Q.predict(Y, Avg(trees), Avg(ridges), None, lambda a, x: (None, x), YR)
    print(Y, f"{time.time()-T0:.0f}s", flush=True)
bag = Q.p["24"].copy()
top = {}
for nm, p in (("v0", v0), ("bag", bag)):
    k = np.where(g["topn"](D, p, 1, can))[0]
    top[nm] = dict(zip(di[k], k))
avg = (v0 + bag) / 2
rows = {}
for d in np.unique(di[can & np.isfinite(avg)]):
    z = np.where(can & np.isfinite(avg) & (di == d))[0]
    if len(z) < 50:                     # 13:24 資料不夠的日子不用
        continue
    must = list(dict.fromkeys([top["v0"][d], top["bag"][d]]))
    rest = [k for k in z[np.lexsort((D["sid"][z], -avg[z]))] if k not in must]
    rows[d] = np.array((must + rest)[:10])
days = np.array(sorted(rows))
hist = days[(dt[days] >= "2024-01-01") & (dt[days] <= "2026-10-30")][::2]
rec = days[dt[days] >= "2026-11-02"]
print("可用日", len(days), "測試一", len(hist), "測試二", len(rec), "資料到", dt[days[-1]].date(), "兩版第一名同一檔", round(np.mean([top["v0"][d] == top["bag"][d] for d in days]), 3), flush=True)

rng = np.random.default_rng(20261227)
o = np.lexsort((di, D["sid"]))
prev = np.full(N, -1)
same = D["sid"][o][1:] == D["sid"][o][:-1]
prev[o[1:][same]] = o[:-1][same]
nm_, X = np.asarray(g["X"]["names"]), g["X"]
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
st = pd.read_sql("SELECT stock_id, name, industry FROM stocks", con).drop_duplicates("stock_id").set_index("stock_id")
adv = D["adv20"]


def market(d):
    m = {k: v[d] for k, v in M24.items()}
    gap = g["M"]["gapdays"][d]
    return (f"大盤：加權今天 {pc(m['tx_r'])}（開盤後 {pc(m['tx_dy'])}）、5 天 {pc(m['tx_ret5'])}、離 20 日線 {pc(m['tx_20'])}、離 60 日線 {pc(m['tx_60'])}；上漲家數 {100*m['advr']:.0f}%、站上 20 日線 {100*m['b20']:.0f}%、漲停 {np.expm1(m['nlu']):.0f} 檔；"
            f"可買的股票平均 {pc(m['u_r'])}\n美股前一晚：標普 {pc(m['us_prev_^GSPC'])}、費半 {pc(m['us_prev_^SOX'])}、台積電 ADR {pc(m['us_prev_TSM'])}\n離下一個交易日：{int(gap) if np.isfinite(gap) else 1} 天")


def packet(d, ks, name=False):
    """ks：依 A～J 的列。"""
    ind = {}
    z = np.where(U & (di == d))[0]
    L = [market(d)]
    for a, k in zip(LET, ks):
        i = ind.setdefault(D["ind"][k], "甲乙丙丁戊己庚辛壬癸"[len(ind)])
        ref = D["ref"][k]
        H = F["upsh"][k] * ref + max(P[k], D["O"][k])                  # 13:24 前的最高
        lo_ = H - F["amp"][k] * ref
        s = nm_[D["sid"][k]]
        head = f"{a}（{s} {st.loc[s, 'name']}，{st.loc[s, 'industry']}）" if name else a
        c = lambda q: pc(F[q][k])  # noqa: E731
        L.append(f"{head} 今 gap{pc(D['on'][k])} now{c('r')} hi{pc(H/ref-1)} lo{pc(lo_/ref-1)} vol{F['vr'][k]:.1f}｜位置 r5{c('ret5')} r20{c('ret20')} r60{c('ret60')} ma20{c('c_ma20')} ma60{c('c_ma60')} h20{c('c_hc20')} h60{c('c_hc60')} h240{c('c_hc240')} sd{100*F['vol20'][k]:.1f} lu20:{np.nan_to_num(D['nlu20'][k]):.0f} on20{pc(D['on20'][k], 2)}"
                 f"｜法人 外{c('pfv')} 投{c('ptv')} 外5{c('pfv5')} 投5{c('ptv5')}｜產業{i} ind{c('ind_r')} n5:{F['ind_n5'][k]:.0f} 大小前{100*float((adv[z] > adv[k]).mean()):.0f}%")
        h, q = [], prev[k]
        while q >= 0 and len(h) < 15:
            h.append(f"{pc(D['on'][q])}/{pc(D['r'][q])}/{D['vr'][q]:.1f}")
            q = prev[q]
        L.append("  前15天 " + " ".join(h[::-1]))
    return "\n".join(L)


# 編號打亂，看編號猜不出先後
out, key = {}, []
hid = rng.permutation(len(hist)) + 1
rid = rng.permutation(len(rec)) + 1
tx = X["index_px"]
e = tx[tx.stock_id == "0050"].set_index("date").sort_index().close.astype(float).reindex(dt).ffill()
ca = pd.read_sql("SELECT date, before_price b, after_price a FROM corporate_actions WHERE stock_id='0050'", con)
adj = pd.Series(1., dt)
for x in ca.itertuples():
    if pd.Timestamp(x.date) in adj.index and x.b > 0 and x.a > 0:
        adj[pd.Timestamp(x.date)] *= x.b / x.a
e1 = (e.shift(-1) * adj.shift(-1).fillna(1) / e - 1).values
for grp, ds, ids in (("H", hist, hid), ("R", rec, rid)):
    for d, i in zip(ds, ids):
        ks = rows[d][rng.permutation(10)]
        q = f"{grp}{i:03d}"
        out[q] = packet(d, ks)
        if grp == "R":
            out["N" + q[1:]] = f"日期：{dt[d].date()}\n" + packet(d, ks, True)
        pick = lambda p, t, c=can: (t[d] if p[t[d]] > .007 else -1)  # noqa: E731
        key.append((q, d, ks, pick(v0, top["v0"]), pick(bag, top["bag"])))
K = np.array([k[2] for k in key])
np.savez_compressed(os.environ["SAVE"] + "/ai_key.npz", id=np.array([k[0] for k in key]), date=np.array([str(dt[k[1]].date()) for k in key]), prevdate=np.array([str(dt[k[1] - 1].date()) for k in key]),
                    sid=nm_[D["sid"][K]], name=np.array([[st.loc[s, "name"] for s in r] for r in nm_[D["sid"][K]]]), raw=raw[K], fill=D["notlu"][K], pred=avg[K],
                    v0=np.array([k[3] for k in key]), bag=np.array([k[4] for k in key]), v0raw=np.array([raw[k[3]] if k[3] >= 0 and D["notlu"][k[3]] else np.nan for k in key]),
                    bagraw=np.array([raw[k[4]] if k[4] >= 0 and D["notlu"][k[4]] else np.nan for k in key]), rows=K, etf=np.array([e1[k[1]] for k in key]))
# 分批：同一批的日子至少隔 60 個交易日
sq = [f"H{i:03d}" for i in hid]                     # 依日期排好的編號
nb = -(-len(sq) // 10)
B = {f"h{b+1:02d}": sq[b::nb] for b in range(nb)}
rep = sq[::max(len(sq) // 40, 1)][:40]
for r in (2, 3):
    w = np.array(rep).reshape(10, 4)                # 同一欄隔 64 個交易日；第三次後半換欄，最近的也隔 32 天
    for j in range(4):
        B[f"x{r}{j+1}"] = [w[i, (j + (2 if r == 3 and i > 4 else 0)) % 4] for i in range(10)]
B.update({f"g{j+1}": rep[j::4] for j in range(4)})
rs = [f"R{i:03d}" for i in rid]
for j in range(4):
    B[f"r{j+1}"], B[f"n{j+1}"] = rs[j::4], ["N" + q[1:] for q in rs[j::4]]
B = {k: [str(v[i]) for i in (range(len(v)) if k[0] in "rn" else rng.permutation(len(v)))] for k, v in B.items()}      # r、n 照時間先後，一題交卷才看下一題
seal({"q": out, "batches": B}, sys.argv[3])
ln = np.array([len(v) for v in out.values()])
print("題數", len(out), "每題字數", int(ln.mean()), int(ln.max()), "批", len(B), "上線版有出手的日子比例", round(float(np.mean([k[3] >= 0 for k in key])), 3), flush=True)
