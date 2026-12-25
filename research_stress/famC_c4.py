"""C4 人造路徑：用 famC_paths.py 事先寫定的產生方式跑。結果寫 scratch，最後由 famC.py 合併。"""
import json
import famC_paths as G
import famC_sim as F
import numpy as np
import stresslib as S

BUY, SELL = S.side_costs()
q = lambda x: [round(float(v), 4) for v in np.quantile(x, [.05, .5, .95])]


def one(x, meta):
    X = G.to_inputs(x, meta.get("jump"))
    H = len(x) - F.PRE
    o = F.simulate(*X, BUY, SELL, H / 250, curves=True)
    fl = F.fail_flags(o)
    r = {"fail": {k: round(float(v.mean()), 4) for k, v in fl.items()}, "w": round(float(o["w"].mean()), 3),
         "trades": float(np.median(o["trades"]))}
    for k in ("rule", "h0", "h2", "mix"):
        r[k] = {"cagr": q(o[k]["cagr"]), "total": q(o[k]["total"]), "mdd": q(o[k]["mdd"])}
    r["rule_minus_0050_cagr"] = q(o["rule"]["cagr"] - o["h0"]["cagr"])
    if "peak" in meta:  # x[0] 是第 0 天＝起點；多頭 500 天後高點在 x[500]
        a, b = meta["peak"] - (F.PRE - 1), meta["trough"] - (F.PRE - 1)
        c = o["curves"]
        r["peak_to_trough"] = {k: q(c[k][b] / c[k][a] - 1) for k in c}
        r["p_rule_worse_in_decline"] = float((c["rule"][b] / c["rule"][a] <= c["h0"][b] / c["h0"][a]).mean())
        r["on_2x_at_peak"] = float((o["held"][a - 1] == 1).mean())
        r["days_2x_in_decline"] = round(float((o["held"][a:b] == 1).mean()), 3)
        r["switches_in_decline"] = float(np.median((np.diff(o["held"][a - 1:b], axis=0) != 0).sum(0)))
    return r


def main():
    out = {}
    for T in (40, 80, 120, 200):
        for A in (.05, .10, .15):
            rng = np.random.default_rng([G.SEED, T, int(A * 100)])
            out[f"盤整 T={T} ±{A:.0%}"] = {"骨架": one(G.range_path(T, A, rng, 1, False), {}), "雜訊": one(G.range_path(T, A, rng, G.NP, True), {})}
    for i, (k, m) in enumerate(G.scenarios().items()):
        rng = np.random.default_rng([G.SEED, 999, i])
        out[k] = {"骨架": one(G.legs_to_log(m["legs"], rng, 1, False), m), "雜訊": one(G.legs_to_log(m["legs"], rng, G.NP, True), m)}
    json.dump(out, open("/home/claude/scratch/famC/c4.json", "w"), ensure_ascii=False, indent=1)
    for k, v in out.items():
        for t in ("骨架", "雜訊"):
            r = v[t]
            print(k, t, r["fail"], "w", r["w"], "tr", r["trades"], "| CAGR R", r["rule"]["cagr"][1], "0050", r["h0"]["cagr"][1], "2x", r["h2"]["cagr"][1], "mix", r["mix"]["cagr"][1], "| MDD", r["rule"]["mdd"][1], r["h0"]["mdd"][1], r["h2"]["mdd"][1],
                  "| 跌段", {a: b[1] for a, b in r["peak_to_trough"].items()} if "peak_to_trough" in r else "", r.get("p_rule_worse_in_decline", ""), r.get("on_2x_at_peak", ""), r.get("switches_in_decline", ""))


if __name__ == "__main__":
    main()
