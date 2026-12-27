"""adv 檢查 3、4：重訓。輸出檔名決定跑什麼：adv_sub_<i>（訓練日抽 80%，每檔 2 個種子）、adv_hyp_<i>、adv_pl_<a|b|c>_<i>（安慰劑）。"""
import re
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from adv_common import *  # noqa: E402,F403
np.seterr(all="ignore")
setup(globals())
if N < 400000:                                                # 假資料預測值很小，門檻放低才有單
    CFG = {a: (b, .0005, n, 300) for a, (b, t, n, K) in CFG.items()}
mode, idx = re.search(r"adv_(sub|hyp|pl_a|pl_b|pl_c)_(\d+)\.json", sys.argv[3]).groups()
idx = int(idx)
FLAG, _ = disposition(D, M)
GRID = [(t, n) for t in (.006, .007, .008, .009, .010, .011, .012) for n in (1, 2, 3, 5)]
OUT = {}
SAVE = lambda: (os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True), json.dump(OUT, open(sys.argv[3], "w"), ensure_ascii=False, indent=None))  # noqa: E731


def ev(k):
    return stat(D, k, raw[k], di[k], yday[k], um)


def report(name, nm, p, grid=False):
    r = {}
    for tag, (a, th, n, K) in CFG.items():
        if a != nm:
            continue
        r[tag] = {"照門檻": ev(np.where(topn(D, p, n, ok & (p > th)))[0]), "同筆數": ev(matched(D, p, n, K, ok)), "照門檻剔除處置寬": ev(np.where(topn(D, p, n, ok & (p > th) & ~FLAG["處置寬"]))[0])}
    if grid:
        r["格子"] = {f"{100*t:.1f}|{n}": ev(np.where(topn(D, p, n, ok & (p > t)))[0]) for t, n in GRID}
    OUT[f"{nm} {name}"] = r
    print(name, nm, json.dumps({t: r[t]["照門檻"] for t in r if t != "格子"}, ensure_ascii=False), flush=True)
    SAVE()


if mode == "sub":
    for nm in "BA":
        for s in (2 * idx, 2 * idx + 1):
            report(f"抽樣{s}", nm, train(nm, frac=.8, seed=s), grid=True)
elif mode == "hyp":
    INST = ("pfv", "ptv", "pdv", "pfv5", "ptv5")
    INDS = ("ind_on", "ind_n5", "ind_r", "r_ind", "p_ind_n5", "p_ind_r", "p_r_ind")
    V = [("原版", {}), ("學習率.02", dict(hp=dict(learning_rate=.02))), ("學習率.05", dict(hp=dict(learning_rate=.05))), ("棵數150", dict(hp=dict(max_iter=150))), ("棵數600", dict(hp=dict(max_iter=600))),
         ("葉數7", dict(hp=dict(max_leaf_nodes=7))), ("葉數31", dict(hp=dict(max_leaf_nodes=31))), ("葉下限1000", dict(hp=dict(min_samples_leaf=1000))), ("葉下限4000", dict(hp=dict(min_samples_leaf=4000))),
         ("l2=0", dict(hp=dict(l2_regularization=0.))), ("l2=100", dict(hp=dict(l2_regularization=100.))), ("截尾1%", dict(clip=.01)), ("只用近3年", dict(window=3)), ("淨空20日", dict(embargo=20)),
         ("拿掉法人", dict(drop=INST)), ("拿掉產業", dict(drop=INDS)), ("拿掉法人產業和休市天數", dict(drop=INST + INDS + ("gap",)))]
    for i, (a, kw) in enumerate(V):
        if i % 4 == idx:
            for nm in "BA":
                report(a, nm, train(nm, **kw), grid=a == "原版")
else:
    E = np.full((int(D["sid"].max()) + 1, T), np.nan)
    E[D["sid"][ok], di[ok]] = raw[ok] - um[di[ok]]
    z = lambda v: pd.Series(np.where(ok, v, np.nan)).groupby(di).rank(pct=True).values  # noqa: E731
    cell = np.nan_to_num(np.floor(z(P1(D["ret20"])) * 3.999), nan=4) * 5 + np.nan_to_num(np.floor(z(P1(D["vol20"])) * 3.999), nan=4)

    def target(tr, b, rng):
        if mode == "pl_b":                                    # 以整天為單位：第 d 天換成另一天同一檔的結果，大盤也一起換
            days = np.unique(di[tr])
            pi = np.arange(T)
            pi[days] = rng.permutation(days)
            return E[D["sid"][tr], pi[di[tr]]], um[pi]
        e = raw[tr] - um[di[tr]]
        g_ = di[tr].astype(np.int64) * 100 + (cell[tr].astype(np.int64) if mode == "pl_c" else 0)
        a = np.lexsort((np.arange(len(tr)), g_))               # 組內打亂
        b_ = np.lexsort((rng.random(len(tr)), g_))
        q = np.empty(len(tr))
        q[a] = e[b_]
        return q, um
    per = 8 if N >= 400000 else 1
    for s in range(per * idx, per * idx + per):
        for nm in ("B", "A") if s % 2 == 0 else ("B",):
            report(f"安慰劑{s}", nm, train(nm, seed=s, target=target))
print("done", f"{time.time()-T0:.0f}s")
