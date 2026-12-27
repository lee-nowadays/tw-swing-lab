"""對帳：網站的 overnight 程式 對 研究程式。只比特徵、預測、挑不挑同一檔；紀錄和輸出都沒有報酬、代號、價格。
(a) 重訓一次（和 freeze_1 同一段程式），匯出後用網站的 model.py 算，對 sklearn；也看重訓的和 config/overnight_model.npz 差多少。
(b) 2026-12-01～12-22 每天只餵最近 760 個日曆天給網站的 features.compute，對研究程式全歷史算的（13:24 版＝exec_lib.At1324，收盤版＝select_1 B 組）。
用法：python recon_1.py <db> <root> <out>（工作代號 lock_ 開頭）。"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from freeze_lib import *  # noqa: E402,F403
import sqlite3  # noqa: E402
import time  # noqa: E402
from exec_lib import At1324  # noqa: E402

t0 = time.time()
LO, HI = os.environ.get("RECON_LO", "2026-12-01"), "2026-12-22"
g = prepare(sys.argv[2])
S = site()
from twswing.overnight import book, features  # noqa: E402
from twswing.overnight.model import MODEL_PATH, Model  # noqa: E402

OUT = {"tag": "recon_1"}
m = train(g)
tmp = tempfile.mkdtemp() + "/m.npz"
np.savez_compressed(tmp, **export(g, m))
OUT["a_model"] = check(tmp, g, m)
FZ = Model.load(MODEL_PATH if MODEL_PATH.exists() else tmp)
RT = Model.load(tmp)
z = m["Z"][-200000:]
OUT["a_retrain_vs_frozen"] = {"same_file_arrays": all(np.array_equal(FZ.a[k], RT.a[k]) for k in FZ.a if k != "meta"), "tree_max_diff": float(np.abs(FZ.tree(z) - RT.tree(z)).max())}
print(OUT, f"{time.time()-t0:.0f}s", flush=True)

# ---------- 研究程式：全歷史 ----------
D, M, U, di, dt, ok, fB, MB = (g[k] for k in ("D", "M", "U", "di", "dt", "ok", "fB", "MB"))
names = g["X"]["names"]
Q = At1324(g, sys.argv[1], 20990101)
LU, EPS = D["LU"], features.EPS

con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
rd = lambda q, *a: pd.read_sql(q, con, params=a)  # noqa: E731
stocks = rd("SELECT stock_id, name, market, industry FROM stocks")
ACT = rd("SELECT stock_id, date, before_price, after_price FROM corporate_actions")
UQ = rd("SELECT stock_id, date, adj_close FROM us_prices WHERE date >= '2026-08-01'")
z = np.load(os.path.join(os.environ["EXTRA"], "yf_60m.npz"))
BARS = pd.DataFrame({k: z[k] for k in z.files})
BARS = BARS[BARS.ymd >= 20260801]

rows, worst, agree = [], {}, {"main": [], "close_info": []}
for d in np.where((dt >= LO) & (dt <= HI))[0]:
    day = str(dt[d].date())
    since = str((dt[d] - pd.Timedelta(days=760)).date())
    p = rd("SELECT * FROM prices WHERE date >= ? AND date <= ?", since, day)
    it = rd("SELECT * FROM institutional WHERE date >= ? AND date <= ?", since, day)
    ca = ACT[(ACT.date >= since) & (ACT.date <= day)]
    nx = str(dt[d + 1].date()) if d + 1 < len(dt) else None
    first, more = features.pool_ids(day, p)
    ids = set(map(int, first + more))
    lo = int((dt[d] - pd.DateOffset(months=3)).strftime("%Y%m%d"))                      # 網站只抓 3 個月
    b = BARS[(BARS.ymd >= lo) & (BARS.ymd <= int(day.replace("-", ""))) & BARS.sid.isin(ids)]
    F = features.compute(day, nx or str((dt[d] + pd.Timedelta(days=1)).date()), p, ca, it, stocks, UQ, b)
    k = np.where(di == d)[0]
    same = np.array_equal(names[D["sid"][k]], F.stock_id)
    r = {"day": day[5:], "stocks": len(k), "same_stocks": bool(same), "pool_same": bool(same and np.array_equal(U[k], F.pool)), "usable_pct": round(100 * F.usable, 2), "same_as_close_pct": round(100 * F.same_as_close, 1), "yahoo_asked": len(ids), "must": len(first)}
    if not same:
        a, i1, i2 = np.intersect1d(names[D["sid"][k]], F.stock_id, return_indices=True)
        r["only_old"], r["only_new"] = len(k) - len(a), len(F.stock_id) - len(a)
    else:
        i1 = i2 = np.arange(len(k))
    ex = D["ev1"][k]
    ev = dict(zip(names[D["sid"][k]], ex))
    for v, side, f, mk, can in (("main", F.cut, Q.F24, Q.M24, (U & Q.has & (Q.P < LU - EPS))[k]), ("close_info", F.close, fB, MB, (U & D["notlu"])[k])):
        X = np.column_stack([np.asarray(x, float)[k] for x in f.values()] + [np.full(len(k), np.asarray(x, float)[d]) for x in mk.values()]).astype(np.float32)
        X[~np.isfinite(X)] = np.nan
        G = np.array([np.asarray(x, float)[d] for x in mk.values()])
        G[~np.isfinite(G)] = np.nan
        assert [*f, *mk] == side.x_names
        if nx is None:                                                                  # 最後一天研究程式不知道下一個交易日，gap 是空的
            j = side.g_names.index("gap")
            G[j], X[:, side.x_names.index("gap")] = side.g[j], side.g[j]
        q = can[i1] & side.can[i2]
        A, B = X[i1][q].astype(float), side.X[i2][q].astype(float)
        nan = int((np.isnan(A) != np.isnan(B)).sum())
        rel = np.nan_to_num(np.abs(A - B) / np.maximum(np.maximum(np.abs(A), np.abs(B)), 1e-3))
        for j in np.argsort(-rel.max(0))[:8]:
            if rel[:, j].max() > 1e-6:
                key = f"{v}:{side.x_names[j]}"
                worst[key] = max(worst.get(key, 0), round(float(rel[:, j].max()), 8))
        old, new = FZ.tree(X) + FZ.market(G), FZ.predict(side)
        dp = np.abs(old[i1][q] - new[i2][q])
        so, sn = names[D["sid"][k]], F.stock_id
        eo = book.rank(old, can & ~ex, .007)
        en = book.rank(new, side.can & ~np.array([bool(ev.get(s, False)) for s in sn]), .007)
        po, pn = (so[eo[0]] if len(eo) else None), (sn[en[0]] if len(en) else None)
        top = lambda pr, c: (lambda w: so[w[0]] if len(w) else None)(book.rank(pr, c, -9))  # noqa: E731
        t2 = book.rank(new, side.can & ~np.array([bool(ev.get(s, False)) for s in sn]), -9)
        r[v] = {"can_old": int(can.sum()), "can_new": int(side.can.sum()), "x_max_abs": float(np.nan_to_num(np.abs(A - B)).max()), "x_max_rel": float(rel.max()), "nan_mismatch": nan,
                "pred_max_diff": float(dp.max()), "market_diff": float(abs(FZ.market(G) - FZ.market(side.g))), "over_old": len(eo), "over_new": len(en), "same_pick": bool(po == pn), "same_first_without_threshold": bool(top(old, can & ~ex) == (sn[t2[0]] if len(t2) else None))}
        agree[v].append((po == pn, r[v]["same_first_without_threshold"], len(eo) > 0))
    rows.append(r)
    print(json.dumps(r, ensure_ascii=False), f"{time.time()-t0:.0f}s", flush=True)
OUT["b_days"] = rows
OUT["b_worst_rel_diff"] = dict(sorted(worst.items(), key=lambda x: -x[1])[:40])
OUT["b_summary"] = {v: {"days": len(a), "same_pick": sum(x[0] for x in a), "same_first_without_threshold": sum(x[1] for x in a), "days_with_pick": sum(x[2] for x in a),
                        "pred_max_diff": max(r[v]["pred_max_diff"] for r in rows), "x_max_rel": max(r[v]["x_max_rel"] for r in rows)} for v, a in agree.items()}
OUT["seconds"] = round(time.time() - t0)
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump(OUT, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
print(OUT["b_summary"], OUT["b_worst_rel_diff"])
