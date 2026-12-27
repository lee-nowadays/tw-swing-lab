"""adv 檢查 8：Deflated Sharpe。只讀 out/*.json 的彙總數字（本機跑）。用法：python adv_dsr.py <repo_root> <out>"""
import glob, json, sys
import numpy as np
from scipy.stats import norm
R = sys.argv[1] + "/research_flip/r2/out/"
sr, src, n = [], {}, 0
for a in ("event_1", "event_2", "fut_1", "fut_2", "minute_1", "select_1", "select_2", "stack_1", "stack_2"):
    d = json.load(open(R + a + ".json"))
    n += 2 if a == "select_2" else (d.get("n_trials") or 0)
    k = 0
    for name, v in (d.get("results") or {}).items():
        if a == "select_2" and "雜訊" not in name or not isinstance(v, dict):
            continue
        z = [(v[q]["c2"]["t"], v[q]["days"]) for q in ("dev", "val") if isinstance(v.get(q), dict) and isinstance(v[q].get("c2"), dict) and v[q]["c2"].get("t") is not None]
        if z:                                   # 每日夏普 ≈ t/√天數；兩段合併
            N = sum(b for _, b in z)
            sr.append(sum(t * np.sqrt(b) for t, b in z) / N)
            k += 1
    src[a] = k
sr = np.array(sr)
base = json.load(open(R + "adv_base.json"))["結果"]
g = 0.5772156649
out = {"設定總數": n, "有日t可用": int(len(sr)), "各檔可用": src, "各設定每日夏普標準差": round(float(sr.std()), 4), "結果": {}}
for tag, r in base.items():
    s = r["8_日序列"]
    T, SR = s["n"], s["SR每日"]
    se = np.sqrt((1 - s["偏態"] * SR + (s["峰度"] - 1) / 4 * SR ** 2) / (T - 1))
    o = {"天數": T, "每日SR": SR}
    for nm, sd in (("跨設定實際離散", sr.std()), ("純運氣離散(1/√天數)", 1 / np.sqrt(T))):
        for N in (n, 2 * n):
            sr0 = sd * ((1 - g) * norm.ppf(1 - 1 / N) + g * norm.ppf(1 - 1 / (N * np.e)))
            o[f"{nm} N={N}"] = {"運氣最好的SR": round(float(sr0), 3), "DSR": round(float(norm.cdf((SR - sr0) / se)), 3)}
    p = r["8_週區塊重抽"]["p單尾(常態近似)"]
    o["週區塊p×N（每筆,日）"] = [round(min(1, x * n), 4) for x in p]
    out["結果"][tag] = o
json.dump(out, open(sys.argv[2], "w"), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False, indent=1))
