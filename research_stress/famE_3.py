"""登記外：E4 的邊緣偏差（頭尾被蓋到的機率較低）檢查，和修正版（擺好後再隨機旋轉）；次數固定的另一種寫法核對。"""
from famE_core import *
import importlib.util
src = (Path(__file__).parent / "famE_2.py").read_text().split("res = {}")[0]; exec(src)
D = day_arrays(L, Z); g, _, _ = sim(ON, D); r0 = {k: v[0] for k, v in fast_metrics(g, IDX).items()}
onl = [l for s, l in runs(ON) if s]; rng = np.random.default_rng(99); yr = pd.Series(IDX.str[:4])
x = place(onl, N, 10000, rng); assert (x.sum(1) == ON.sum()).all()
cov = pd.Series(x.mean(0)).groupby(yr).mean().round(3).to_dict(); real = pd.Series(ON.astype(float)).groupby(yr).mean().round(3).to_dict()
def rot(s, k):
    y = place(onl, N, k, rng); q = rng.integers(N, size=k); return np.stack([np.roll(a, b) for a, b in zip(y, q)])
m, tr = batched(rot, D, IDX, 10000); z = S.metrics(S.hold_curve(Z)); mx = S.metrics(S.mix_curve(0.7291, L, Z))["cagr"]
o = summarise(m, r0, {"z": z, "mix": mx})
yret = {y: [round(float((1 + S.cut(S.hold_curve(X), f"{y}-01-01", f"{y}-12-31").iloc[1:]).prod() - 1), 3) for X in (Z, L)] for y in sorted(set(yr))}
dump("p3", dict(cover_random=cov, cover_real=real, E4_rotated=o, trades=[int(tr.min()), int(np.median(tr)), int(tr.max())], year_ret_0050_631L=yret))
print(cov, real, yret); print({k: (round(o[k]["pct"], 3), round(o[k]["p"], 3), o[k]["q"]) for k in MET}, o["fail_share"], tr.min(), np.median(tr))
