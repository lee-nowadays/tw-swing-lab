"""獨立檢查 3：把原程式複製到暫存資料夾，只換成分股區間（或再修其他錯），重跑原本的 run.py，看判定會不會變。原檔不動。"""
import json, os, shutil, subprocess, sys
sys.path.insert(0, "research_us_long_hold/check"); from mine import *
D, OUT = os.path.abspath(sys.argv[1]), sys.argv[2]; res = {}
true_map = W(D, true_mem=True).M
def sub(s, a, b): assert s.count(a) == 1, (s.count(a), a); return s.replace(a, b)
for v in ("1 只換成分股區間", "2 區間＋破產＋錯公司＋P5單位", "3 同2＋買回股票算進推價"):
    T = f"/tmp/re{v[0]}"; shutil.rmtree(T, ignore_errors=True); shutil.copytree(B, f"{T}/{B}"); k = int(v[0])
    if k >= 1: true_map.to_csv(f"{T}/{B}/map.csv", index=False)
    if k >= 2:
        p = f"{T}/{B}/lh.py"; s = open(p).read(); s = sub(s, 'if z: T.at[e, "flt"] = r.ni / v', 'pass'); s = sub(s, 'T["px"], T["ep"] = px, ep', 'T["px"], T["ep"] = px, ep; T.loc[T.flt > 1e13, "flt"] = np.nan')
        s = sub(s, "s._float(); s._match()", "s._float(); s._match(); s._fix()"); s = sub(s, "    # ---- 選股日 d：只看 filed < d ----", '''    def _fix(s):
        for e in ("C30554", "C20171", "C53669"): s.sym.pop(e, None)
        k = s.cal.searchsorted("2016-11-01")
        for M in (s.C, s.R, s.FUT, s.DV): a = M["AA"].to_numpy().copy(); a[k:] = M["HWM"].to_numpy()[k:]; M["AAx"] = a
        s.sym["C4281"] = "AAx"; i = s.cal.get_loc("2016-07-05"); s.R.loc["2016-07-05", "DHR"] = s.C["DHR"].iloc[i] / s.C["DHR"].iloc[i - 1] - 1
''' + "\n    # ---- 選股日 d：只看 filed < d ----"); open(p, "w").write(s)
        p = f"{T}/{B}/run.py"; s = open(p).read(); s = sub(s, "        b = min(cal.searchsorted(end), T_ - 1)\n", f"        BK = {BROKE!r}; bk = next((BK[t] for t in X.eM[e].ticker if t in BK and X.fate[e] == 'B'), None); end = bk or end\n        if bk is not None and fl is not None:\n            fl = fl[(fl['d'] <= bk) & (fl['sd'] <= bk)]; z = list(fl['d']); r = np.where(np.arange(T_) > cal.searchsorted(z[-1] if z else bk), 0.0, r)\n        b = min(cal.searchsorted(end), T_ - 1)\n")
        if k == 3: s = sub(s, "q = g - h if abs(g - h) <= abs(g) else g", "q = g if abs(h) > .3 and abs(g) < abs(g - h) else g - h")
        open(p, "w").write(s)
    r = subprocess.run([sys.executable, f"{B}/run.py", D, f"{B}/out/run.json"], cwd=T, capture_output=True, text=True, env=os.environ | {"PYTHONWARNINGS": "ignore"})
    if r.returncode: res[v] = r.stderr[-1500:]; print(r.stderr[-1500:]); continue
    o = json.load(open(f"{T}/{B}/out/run.json")); bn = o["bench"]; P = pd.read_csv(f"{T}/{B}/out/picks_used.csv"); P0 = pd.read_csv(f"{B}/out/picks_used.csv")
    res[v] = {"random_H1": o["random_H1"], "bench": {a: (b.get("main") or b)["cagr"] for a, b in bn.items()}, "combo": {f"{a[:2]} {h}": {m: c[h][m]["cagr"] for m in "abc"} | {"mdd": c[h]["b"]["mdd"], "front": c[h]["b"]["front"], "back": c[h]["b"]["back"], "p": c[h]["p"], "holm": c[h]["p_holm"], "win5": c[h].get("win5"), "months": c[h].get("months"), "ci": c[h]["ci_vs_spy"], "rand50": c[h].get("random", {}).get("p50"), "checks": c[h]["checks"], "verdict": c[h]["verdict"]} for a, c in o["combo"].items() for h in ("H1", "H2")}, "single5": o["single5"]["rows"],
              "pick_diff": {f"{d} {r[:2]} {h}": [sorted(set(g.ticker) - set(q)), sorted(set(q) - set(g.ticker))] for (d, r, h), g in P.groupby(["day", "rule", "hold"]) for q in [P0[(P0.day == d) & (P0.rule == r) & (P0.hold == h)].ticker.tolist()] if set(g.ticker) != set(q)}}
    print(v, {a: [b["b"], b["p"], b["holm"], b["verdict"]] for a, b in res[v]["combo"].items()}, res[v]["bench"], res[v]["random_H1"])
json.dump(res, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
