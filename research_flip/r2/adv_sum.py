"""adv：彙總重訓結果（只讀 out/adv_*.json）。用法：python adv_sum.py <repo_root> <out>"""
import glob, json, sys
import numpy as np
R = sys.argv[1] + "/research_flip/r2/out/adv_"
def rd(p):
    o = {}
    for f in sorted(glob.glob(R + p + "_*.json")):
        o.update(json.load(open(f)))
    return o
C2 = lambda s, q: s[q][3] if len(s[q]) > 3 else None
def q5(v):
    v = [x for x in v if x is not None]
    return [round(float(x), 3) for x in (min(v), np.median(v), max(v))] if v else None
def dist(L):
    """L：stat 清單 → 兩段都>0 的個數、各段 c2 的[最小,中位,最大]、全期日t"""
    ok = [s for s in L if C2(s, "dev") is not None and C2(s, "val") is not None]
    return {"個數": len(L), "有單可評": len(ok), "兩段都>0": sum(C2(s, "dev") > 0 and C2(s, "val") > 0 for s in ok), "dev": q5([C2(s, "dev") for s in ok]), "val": q5([C2(s, "val") for s in ok]), "all": q5([C2(s, "all") for s in ok]),
            "all毛": q5([s["all"][2] for s in ok]), "日t": q5([s["all"][5] for s in ok]), "筆數": q5([s["all"][0] for s in L])}
base = json.load(open(R + "base.json"))["結果"]
O = {}
sub, hyp = rd("sub"), rd("hyp")
O["抽樣80%"] = {t: {k: dist([v[t][k] for v in sub.values() if t in v]) for k in ("照門檻", "同筆數", "照門檻剔除處置寬")} for t in ("B1", "B5", "A5")}
O["超參數"] = {t: {"分佈（不含原版和拿掉特徵）": dist([v[t]["照門檻"] for k, v in hyp.items() if t in v and "原版" not in k and "拿掉" not in k]), "逐個[dev,val,日t,筆數]": {k: [C2(v[t]["照門檻"], "dev"), C2(v[t]["照門檻"], "val"), v[t]["照門檻"]["all"][5], v[t]["照門檻"]["all"][0]] for k, v in hyp.items() if t in v}} for t in ("B1", "B5", "A5")}
O["格子"] = {}
for nm in "BA":
    g0 = hyp[nm + " 原版"]["格子"]
    pos = {k: [int(C2(s, "dev") > 0 and C2(s, "val") > 0) if len(s["dev"]) > 3 and len(s["val"]) > 3 else None for s in [x["格子"][k] for a, x in sub.items() if a.startswith(nm)]] for k in g0}
    O["格子"][nm] = {"原版兩段都>0": sum((C2(s, "dev") or -1) > 0 and (C2(s, "val") or -1) > 0 for s in g0.values()), "格數": len(g0), "原版[dev,val,日t,筆數]": {k: [C2(s, "dev"), C2(s, "val"), s["all"][5], s["all"][0]] for k, s in g0.items()}, "抽樣10次裡兩段都>0的次數": {k: sum(x or 0 for x in v) for k, v in pos.items()}}
for p in "abc":
    d = rd("pl_" + p)
    O["安慰劑" + p] = {}
    for t in ("B1", "B5", "A5"):
        L = [v[t] for v in d.values() if t in v]
        if not L:
            continue
        real = base[t]["原版"]["all"][3]
        O["安慰劑" + p][t] = {k: {**dist([s[k] for s in L]), "合併c2不輸真模型": sum((C2(s[k], "all") if C2(s[k], "all") is not None else -9) >= real for s in L)} for k in ("照門檻", "同筆數")}
json.dump(O, open(sys.argv[2], "w"), ensure_ascii=False, indent=1)
for a, b in O.items():
    print("==", a)
    for c, e in b.items():
        for f, h in (e.items() if isinstance(e, dict) else [("", e)]):
            print("  ", c, f, json.dumps(h, ensure_ascii=False))
