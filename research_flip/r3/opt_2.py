"""第二關：舊年段 2009～2014（從沒看過）。只跑 V0 和第一關過的（CAND，寫在 FROZEN3.md）。"""
from opt_lib import *  # noqa: F403
import old_db
qc = old_db.build(os.environ["EXTRA"] + "/old_daily.csv.gz", sys.argv[1], "/tmp/old.sqlite")
print(json.dumps(qc, ensure_ascii=False), flush=True)
only_qc = "qc" in sys.argv[3]
if only_qc or not qc["ok"]:
    json.dump({"what": "old", "qc": qc}, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
    sys.exit()
g = front("/tmp/old.sqlite", "old")
assert g["dt"][-1] < pd.Timestamp("2015-01-01")
bk = Book(g, {"old1": (2009, 2011), "old2": (2012, 2014)})
want = json.load(open(ROOT + "/research_flip/r3/frozen3.json"))
variants(Fit(g), range(2009, 2015), bk, want["groups"])
bk.R = {k: v for k, v in bk.R.items() if k == "V0" or k in want["show"]}
bk.save(sys.argv[3], what="stage2 old", qc=qc, u_per_day=round(float(np.bincount(g["di"][g["U"]], minlength=g["T"]).mean()), 1))
