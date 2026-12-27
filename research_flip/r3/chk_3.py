"""獨立檢查：舊年段資料的漲跌停判斷（規則見 RULES_chk.md）。只輸出彙總。"""
from opt_lib import *  # noqa: F403
import old_db
assert os.environ.get("LOCKBOX", "0") != "1"
csv = os.environ["EXTRA"] + "/old_daily.csv.gz"
R = {}
mean = lambda x: round(100 * float(np.mean(x)), 3) if len(x) else None  # noqa: E731
# (1) 重疊段：兩邊都用 10% 規則、同一套特徵程式
qc = old_db.build(csv, sys.argv[1], "/tmp/chk_ov.sqlite", end="2017-01-01")
R["qc"] = qc


def frame(db):
    g = front(db, "new"); D = g["D"]
    d = pd.DataFrame({"sid": g["X"]["names"][D["sid"]], "date": D["date"], "locked": ~D["notlu"], "raw": g["raw"], "U": g["U"], "ev1": D["ev1"], "r": D["r"], "stuck1": D["stuck1"]})
    return d[(d.date >= "2015-07-01") & (d.date < "2016-12-20")]


a, b = frame(sys.argv[1]), frame("/tmp/chk_ov.sqlite")
m = a.merge(b, on=["sid", "date"], suffixes=("", "_y"))
m = m[m.U & m.U_y & ~m.ev1 & np.isfinite(m.raw)]
lk = m[m.locked]; miss = lk[~lk.locked_y]; fake = m[~m.locked & m.locked_y]
R["overlap"] = {"rows_db_U": int(a.U.sum()), "rows_both": len(m), "db_locked": len(lk), "yahoo_missed": len(miss), "missed_pct": round(100 * len(miss) / max(len(lk), 1), 1), "raw_missed": mean(miss.raw), "raw_all_locked": mean(lk.raw), "raw_not_locked": mean(m[~m.locked].raw),
                "yahoo_false_locked": len(fake), "raw_false_locked": mean(fake.raw), "db_stuck1": int(m.stuck1.sum()), "yahoo_stuck1_of_those": int((m.stuck1 & m.stuck1_y).sum()), "r_diff_gt_0.1pct": mean((m.r - m.r_y).abs() > .001)}
# (2) 舊年段
old_db.build(csv, sys.argv[1], "/tmp/chk_old.sqlite")
g = front("/tmp/chk_old.sqlite", "old")
D, raw, U, YR, di = g["D"], g["raw"], g["U"], g["YR"], g["di"]
z = U & (YR[di] >= 2009) & D["notlu"] & ~D["ev1"] & np.isfinite(raw)
big = np.abs(raw) >= .075
st = D["stuck1"]
tk = g["tick"](D["C"])
near = z & (D["C"] >= D["LU"] - tk + 1e-6)
off = np.abs(D["C"] / tk - np.round(D["C"] / tk)) > .02
k = z & ~big
R["old"] = {"rows": int(z.sum()), "all_rows": int(len(raw)), "min_leaf": g["HP"]["min_samples_leaf"], "stuck1": int((z & st).sum()), "stuck1_dropped_by_7.5": int((z & st & big).sum()), "raw_stuck1_dropped": mean(raw[z & st & big]), "raw_stuck1_kept": mean(raw[z & st & ~big]),
            "not_stuck_dropped": int((z & ~st & big).sum()), "raw_not_stuck_dropped": mean(raw[z & ~st & big]), "close_off_tick_pct": mean(off[z]), "within_1tick_not_locked": int((near & k).sum()), "raw_those": mean(raw[near & k]), "off_tick_among_those": mean(off[near & k]),
            "locked": int((U & (YR[di] >= 2009) & ~D["notlu"]).sum()), "raw_kept_all": mean(raw[k]), "r_over_7.2": int((k & (np.abs(D["r"]) > .072)).sum()), "raw_r_over_7.2": mean(raw[k & (D["r"] > .072)]),
            "inst_finite": mean(np.isfinite(D["pfv"].astype(float)))}
os.makedirs(os.path.dirname(sys.argv[3]), exist_ok=True)
json.dump({"what": "chk old data", **R}, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
print(json.dumps(R, ensure_ascii=False, indent=1))
