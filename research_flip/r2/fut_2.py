"""個股期貨隔夜 追加（見 RULES_fut.md 追加段）。先原樣跑 fut_1，再加 8 個設定和拆解。"""
import sys
_out = sys.argv[3]; sys.argv[3] = "/tmp/fut_1_again.json"
exec(compile(open(sys.argv[2] + "/research_flip/r2/fut_1.py").read(), "fut_1", "exec"))
R1 = dict(R); R.clear()
COSTS["k1n"] = (1, 20, ntick)
print("---- 追加 ----")
a20 = a8(20)
ev("A8前20 股價≥500", a20 & (S["close"] >= 500)); ev("A8前20 股價≥1000", a20 & (S["close"] >= 1000)); ev("ALL 股價≥1000", S["close"] >= 1000)
ev("小型 股價≥1000", SM["close"] >= 1000, A=SM, mult=100)
lowc = S["tk2"] <= .0025
ev("A8 2跳≤0.25% 收→0900代理", a8(extra=lowc), ex="p900")
_e = exit_px


def exit_px(A, how, side=1):
    if how != "p900h":
        return _e(A, how, side)
    p = _e(A, "p900", side)
    return np.where(A["has1"] & (A["high1"] < p - EPS), A["close1"], p)


ev("A8 收→0900代理(最高價要到)", A8, ex="p900h")
ev("強勢收高5% 2跳≤0.25%", st_ & (D["r"] >= .05) & lowc); ev("突破60日量2倍 2跳≤0.25%", br & (D["vr"] >= 2) & lowc)
dec = {}
for lab, A, m in (("ALL", S, tr()), ("ALL 量2000", S, tr(S, 2000)), ("A8", S, A8), ("A8 量2000", S, a8(v=2000)), ("強勢收高5%", S, tr() & st_ & (D["r"] >= .05)), ("小型", SM, tr(SM))):
    for q_ in ("dev", "val"):
        a, b = SEG[q_]; k = m & A["has1"] & (D["date"] >= np.datetime64(a)) & (D["date"] < np.datetime64(b)); k = np.where(k & (np.abs(A["open1"] / A["close"] - 1) < .25))[0]
        s0, s1, s2, f0, f1, f2 = C[k], sraw1[k], c1raw[k], A["close"][k], A["open1"][k], A["close1"][k]
        p9 = _e(A, "p900")[k]
        dec[f"{lab} {q_}"] = {"n": len(k), "現股13:30→09:00": _p((s1 / s0 - 1).mean()), "期貨13:45→08:45": _p((f1 / f0 - 1).mean()), "①期貨13:45比現股13:30貴": _p((f0 / s0 - 1).mean()), "②期貨08:45比現股09:00": _p((f1 / s1 - 1).mean()),
            "期貨隔天13:45比現股13:30": _p((f2 / s2 - 1).mean()), "現股收→收": _p((s2 / s0 - 1).mean()), "期貨收→收": _p((f2 / f0 - 1).mean()), "收→收相關": round(float(np.corrcoef(s2 / s0, f2 / f0)[0, 1]), 3), "現股09:00→13:30": _p((s2 / s1 - 1).mean()), "期貨08:45→13:45": _p((f2 / f1 - 1).mean()),
            "期貨當天最高到得了09:00代理價%": round(100 * float((A["high1"][k] >= p9 - EPS).mean()), 1), "期貨08:45開比代理價低 中位": qn(f1 / p9 - 1)[0]}
json.dump({"tag": "fut 追加", "n_trials": len(R), "n_trials_total": len(R) + len(R1), "results": R, "拆解": dec, "fut_1 同樣結果": bool(R1.keys() == json.load(open("/tmp/fut_1_again.json"))["results"].keys())}, open(_out, "w"), ensure_ascii=False, indent=1, default=float)
