"""投票版（BAG，種子 1～8）凍結成純 numpy 檔，給紙上記錄並排用。只訓練、不評估，不印任何報酬。
資料、特徵、參數和 r2/freeze_1.py（上線版）完全一樣，只差每個模型抽 80% 的日子（種子 1000×i＋2027）、random_state＝i。
用法：python freeze_vote.py <db> <root> <out.npz>；LOCKBOX=1（代號 lock 開頭）。"""
import sys
sys.path.insert(0, sys.argv[2] + "/research_flip/r2")
from freeze_lib import *  # noqa: E402,F403
from sklearn.ensemble import HistGradientBoostingRegressor  # noqa: E402
from sklearn.linear_model import Ridge  # noqa: E402

g = prepare(sys.argv[2])
ok, raw, um, di, dt, T = (g[k] for k in ("ok", "raw", "um", "di", "dt", "T"))
Z = g["mat"](g["fB"], g["MB"])
G = np.column_stack(list(g["MB"].values())).astype(float)
G[~np.isfinite(G)] = np.nan
out, ms = {}, []
for i in range(1, 9):
    keep = np.random.default_rng(1000 * i + 2027).random(T) < .8
    tr = ok & keep[di]
    e = raw[tr] - um[di[tr]]
    tree = HistGradientBoostingRegressor(**{**g["HP"], "random_state": i}).fit(Z[tr], np.clip(e, *np.quantile(e, [.005, .995])))
    d = np.where(np.isfinite(um) & (dt >= "2015-07-01") & keep)[0]
    mu, sd = np.nanmean(G[d], 0), np.nanstd(G[d], 0)
    sd[~(sd > 0)] = 1
    a = np.nan_to_num(np.clip((G[d] - mu) / sd, -4, 4))
    ridge = Ridge(alpha=100.).fit(a, np.clip(um[d], *np.quantile(um[d], [.005, .995])))
    m = {"tree": tree, "ridge": ridge, "mu": mu, "sd": sd, "Z": Z, "G": G, "days": d}
    x = export({**g, "ok": tr}, m)
    meta = {**json.loads(str(x["meta"])), "what": f"隔日沖投票版 第 {i} 個（共 8 個）：抽 80% 的日子", "source": "research_flip/r3/freeze_vote.py", "seed": i, "tree_params": {**g["HP"], "random_state": i}}
    x["meta"] = np.array(json.dumps(meta, ensure_ascii=False))
    out.update({f"{i}/{k}": v for k, v in x.items()})
    ms.append(m)
    print(i, "列", int(tr.sum()), "天", len(d), "節點", len(x["value"]), flush=True)
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
np.savez_compressed(sys.argv[3], **out)
# 匯出檔用網站的 model.py 算，和 sklearn 差多少
site()
from twswing.overnight.model import Model  # noqa: E402


class Part:
    def __init__(s, z, p):
        s.z, s.p = z, p
        s.files = [k[len(p):] for k in z.files if k.startswith(p)]

    def __getitem__(s, k):
        return s.z[s.p + k]


with np.load(sys.argv[3]) as z:
    Ms = [Model(Part(z, f"{i}/")) for i in range(1, 9)]
k = slice(-200000, None)
t = max(float(np.abs(M.tree(Z[k]) - m["tree"].predict(Z[k])).max()) for M, m in zip(Ms, ms))
r = max(float(np.abs(np.array([M.market(q) for q in G[-1500:]]) - m["ridge"].predict(np.nan_to_num(np.clip((G[-1500:] - m["mu"]) / m["sd"], -4, 4)))).max()) for M, m in zip(Ms, ms))
print("和 sklearn 差：樹", t, "大盤", r, "大小", os.path.getsize(sys.argv[3]), flush=True)
