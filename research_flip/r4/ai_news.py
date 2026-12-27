"""測試二的新聞（代號 fetchainews）：FinMind 免費的 TaiwanStockNews（只有標題）。時間欄位是 UTC（11/10 台積電營收新聞集中在 05～06 點＝台灣 13～14 點）；
就算其實是台灣時間，這樣切也只會更早，不會看到之後的。要先把 fetchai1 的答案檔加進 extra_runs。輸出＝加密的標題；log 只有統計。"""
import os, sys, time, collections, re
sys.path.insert(0, sys.argv[2] + "/research_flip/r4")
import requests
from ai_lib import *  # noqa: E402,F403
z = np.load(os.environ["EXTRA"] + "/ai_key.npz")
S, cache, bad = requests.Session(), {}, collections.Counter()
S.headers["Authorization"] = "Bearer " + os.environ["FINMIND_TOKEN"]


def get(s, d):
    if (s, d) not in cache:
        for a in range(4):
            try:
                r = S.get("https://api.finmindtrade.com/api/v4/data", params={"dataset": "TaiwanStockNews", "data_id": s, "start_date": d}, timeout=60)
                j = r.json()
            except Exception as e:  # noqa: BLE001
                bad[type(e).__name__] += 1
                time.sleep(20)
                continue
            if r.status_code == 200:
                cache[s, d] = j.get("data") or []
                break
            bad[str(r.status_code)] += 1
            time.sleep(600 if r.status_code == 402 else 30)
        time.sleep(8)                      # 約 400 次／小時，不擠到網站每天的額度
    return cache.get((s, d))


O, cnt, lost = {}, [], 0
for q, d, p, ss, nn in zip(z["id"], z["date"], z["prevdate"], z["sid"], z["name"]):
    if q[0] != "R":
        continue
    lo, hi = pd.Timestamp(p + " 05:20"), pd.Timestamp(d + " 05:20")
    o = {}
    for a, s, n in zip(LET, ss, nn):
        L = []
        for x in pd.date_range(p, d):
            y = get(str(s), str(x.date()))
            if y is None:
                lost += 1
            for i in y or []:
                t = pd.Timestamp(i["date"])
                if lo <= t < hi:
                    L.append((t, re.sub(r"\s+", " ", str(i["title"]))[:90]))
        L.sort()
        seen, keep = set(), []
        for t, h in L[::-1]:                    # 新的優先，一樣的標題只留一則，每檔最多 8 則；標題有寫到公司名的先放
            k = h[:18]
            if k not in seen:
                seen.add(k)
                keep.append((t, h))
        keep = sorted(keep, key=lambda v: (str(n).split("-")[0] not in v[1]), )[:8]
        o[a] = [f"{(t + pd.Timedelta(hours=8)).strftime('%m/%d %H:%M')} {h}" for t, h in sorted(keep)]
        cnt.append(len(o[a]))
    O["N" + q[1:]] = o
seal(O, sys.argv[3])
print("題", len(O), "請求", len(cache), "沒抓到", lost, "錯誤", dict(bad), "每檔則數 平均", round(float(np.mean(cnt)), 2), "沒有新聞的比例", round(float(np.mean(np.array(cnt) == 0)), 3))
