"""照 PREREG.md 第 4 節逐關判定 → gates.json、GATES.md（72 個設定全列）。"""
import json
from pathlib import Path

H = Path(__file__).parent
J = lambda n: json.load(open(H / n))  # noqa: E731
TW, US, OLD = J("results_tw.json"), J("results_us.json"), J("results_old.json")["drag"]["0.025"]
R0, B = TW["ref"]["R0"], TW["ref"]["0050"]
avg = lambda x: sum(x) / len(x)  # noqa: E731
E = 1e-9


def judge(k):
    v = TW["versions"][k][0]; nb = TW["versions"][k][1:]; g, why = {}, {}
    f, r = v["full"], R0["full"]
    shal = f["mdd"] - r["mdd"]; d = [a - b for a, b in zip(v["falls"], R0["falls"])]
    g["1跌得淺"] = shal >= .10 - E and avg(d) >= .05 - E and min(d) >= -.01 - E
    why["1跌得淺"] = [shal, avg(d), min(d)]
    g["2不少賺太多"] = f["cagr"] >= r["cagr"] - .06 - E and all(v[p]["cagr"] > B[p]["cagr"] for p in ("full", "sel", "val"))
    why["2不少賺太多"] = [f["cagr"] - r["cagr"]] + [v[p]["cagr"] - B[p]["cagr"] for p in ("full", "sel", "val")]
    o = OLD["versions"].get(k, [None])[0]
    g["3不是少放錢"] = f["edge"] >= .01 - E and v["val"]["edge"] >= -E and (o is not None and o["edge"] >= -E)
    why["3不是少放錢"] = [f["edge"], v["val"]["edge"], o and o["edge"]]
    us = {}
    for t, x in US.items():
        if k in x["versions"]:
            m = x["versions"][k][0]; us[t] = [m["mdd"] - x["R0"]["mdd"], m["cagr"] - x["R0"]["cagr"]]
    n_us = sum(a >= .10 - E and b >= -.03 - E for a, b in us.values())
    old = o and [o["mdd"] - OLD["R0"]["mdd"], o["cagr"] - OLD["R0"]["cagr"]]
    g["4換年代市場"] = bool(old and old[0] >= .10 - E and old[1] >= -.03 - E and n_us >= 4)
    why["4換年代市場"] = [old, n_us, us]
    ok = [x["full"]["mdd"] - r["mdd"] >= .07 - E and x["full"]["cagr"] >= r["cagr"] - .07 - E for x in nb]
    s = list(zip(v["starts"], TW["starts"]["R0"], TW["starts"]["0050"]))
    deep = sum(a["mdd"] < b["mdd"] - E for a, b, _ in s); win = sum(a["cagr"] > c["cagr"] for a, _, c in s)
    g["5不是剛好"] = sum(ok) / len(ok) >= .75 - E and deep == 0 and win >= 7
    why["5不是剛好"] = [sum(ok), len(ok), deep, win]
    g["6拿得住"] = f["underwater_days"] <= r["underwater_days"] and v["trades_per_year"] <= 12
    why["6拿得住"] = [f["underwater_days"], r["underwater_days"], v["trades_per_year"]]
    return {"pass": g, "n": sum(g.values()), "why": why}


G = {k: judge(k) for k in TW["versions"]}
rank = sorted(G, key=lambda k: (-G[k]["n"], -TW["versions"][k][0]["full"]["edge"]))
s0, b0 = R0["sel"], B["sel"]
cand = [k for k, L in TW["versions"].items() if L[0]["sel"]["mdd"] - s0["mdd"] >= .07 - E and L[0]["sel"]["cagr"] >= s0["cagr"] - .06 - E
        and L[0]["sel"]["cagr"] > b0["cagr"]]
pick = max(cand, key=lambda k: TW["versions"][k][0]["sel"]["edge"]) if cand else None
json.dump({"gates": G, "rank": rank, "sel_candidates": cand, "sel_pick": pick}, open(H / "gates.json", "w"), ensure_ascii=False, indent=1)
if __name__ == "__main__":
    for k in rank:
        print(k, G[k]["n"], "".join("○" if x else "×" for x in G[k]["pass"].values()),
              {a: [round(y * 100, 1) if isinstance(y, float) and abs(y) < 5 else y for y in b] if a[0] != "4" else (b[0] and [round(y * 100, 1) for y in b[0]], b[1])
               for a, b in G[k]["why"].items()})
    print("只看挑選期：", cand, "→", pick)
