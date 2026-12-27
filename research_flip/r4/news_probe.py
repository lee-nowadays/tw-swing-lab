"""看 FinMind 免費新聞有沒有發布時間、是哪個時區（代號 fetchnewsprobe）。只印統計，不印內容。"""
import collections, json, os, sys, requests
R = {}
for sid in ("2330", "2317", "2603"):
    for d in ("2026-11-10", "2026-12-21", "2026-12-22"):
        r = requests.get("https://api.finmindtrade.com/api/v4/data", params={"dataset": "TaiwanStockNews", "data_id": sid, "start_date": d}, headers={"Authorization": "Bearer " + os.environ["FINMIND_TOKEN"]}, timeout=60)
        try:
            j = r.json()
        except ValueError:
            j = {}
        x = j.get("data") or []
        R[f"{sid} {d}"] = {"http": r.status_code, "msg": str(j.get("msg"))[:80], "n": len(x), "cols": sorted(x[0]) if x else None, "hours": dict(sorted(collections.Counter(str(i.get("date"))[11:13] for i in x).items())),
                           "first": min((str(i.get("date")) for i in x), default=None), "last": max((str(i.get("date")) for i in x), default=None), "sources": collections.Counter(str(i.get("source"))[:20] for i in x).most_common(5)}
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump(R, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
