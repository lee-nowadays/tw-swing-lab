"""event 追加：T1 和除權息的鄰近參數、股利抵減情境、小資金（規則見 RULES_event.md「追加」）。沿用 event_1.py 前半的函式和條件。"""
import sys
src = open(sys.argv[2] + "/research_flip/r2/event_1.py", encoding="utf-8").read()
exec(compile(src.split('print("== 1 除權息")')[0], "event_1_head", "exec"))

with np.errstate(invalid="ignore"):
    C2 = {"5 T1a 200日線上＋今天≤−0.5% ONM": (above(200) & (M["tx_r"] <= -.005), CL), "5 T1b 200日線上＋今天≤−1.0% ONM": (above(200) & (M["tx_r"] <= -.01), CL),
          "5 T1c 200日線上＋前晚費半≤−1% ONM": (above(200) & (sox <= -.01), OK)}
    t1 = above(200) & (M["tx_r"] <= -.007)
for n, (c, inf) in C2.items():
    go(n, G["ONM"][0] & day(c), inf, "ONM", c)
y_ = D["yld1"]
dv = D["ev1"] & (y_ > 0) & (y_ < .5)
rr = D["so1"] / D["AC"] - 1
flow = lambda tax: (1 - y_) * (1 + rr) + y_ * (1 - tax) - 1  # noqa: E731
for th in (.01, .03):
    go(f"1 除權息 殖利率≥{th:.0%} 開盤賣", dv & (y_ >= th), OK, no_event=False, exit_=D["AC"] * (1 + flow(0.0)))
n_new = len(L.R)

# 下面是同一批交易的補充，不算新設定
W = Log(D, M, X)
W.ev("除權息≥2%", dv & (y_ >= .02), no_event=False, exit_=D["AC"] * (1 + flow(0.0)), keep=True)
W.ev("T1", G["ONM"][0] & day(t1), keep=True)
for th in (1, 3):
    W.TR[f"除權息≥{th}%"] = L.TR[f"1 除權息 殖利率≥{th}% 開盤賣"]
CR, ACC, SPLIT = {}, {}, {}
for th in (1, 2, 3):
    kk, _, d = W.TR[f"除權息≥{th}%"]
    for lab, tax in (("0%稅率−8.5%", -.085), ("5%稅率−3.5%", -.035), ("不計稅0%", 0), ("12%稅率+3.5%", .035), ("20%稅率+11.5%", .115)):
        for pos in (1e5, 3e5):
            r_ = flow(tax + np.where(pos * y_ >= 20000, .0211, 0.0))[kk]
            o = {}
            for q, (a, b) in list(SEG.items())[:2] + [("pool", ("2016-01-01", "2025-01-01"))]:
                m = np.asarray((DT[d] >= a) & (DT[d] < b))
                o[q] = {"n": int(m.sum()), "win_c2": round(100 * float((net(r_[m], "c2") > 0).mean()), 1)}
                for c in ("c1", "c2", "c3"):
                    x = net(r_[m], c)
                    dm = pd.Series(x).groupby(d[m]).mean().values
                    o[q][c] = {"mean": _pp(x.mean()), "day": _pp(dm.mean()), "t": nw_t(dm)}
            yr = DT.year.values[d]
            o["by_year_c2"] = {int(v_): _pp(net(r_[yr == v_], "c2").mean()) for v_ in np.unique(yr)}
            CR[f"≥{th}% {lab} 部位{int(pos/1e4)}萬"] = o
kk, g2, d = W.TR["除權息≥2%"]
summer = np.isin(DT.month.values[d], (7, 8, 9))
for lab, m in {"7～9月": summer, "其他月": ~summer, "殖利率2～4%": y_[kk] < .04, "4～6%": (y_[kk] >= .04) & (y_[kk] < .06), "≥6%": y_[kk] >= .06,
               "日均額≥10億": D["adv20"][kk] >= 1e9, "日均額<10億": D["adv20"][kk] < 1e9}.items():
    SPLIT[lab] = {"n": int(m.sum()), "days": int(len(np.unique(d[m]))), "gross": _pp(g2[m].mean()), "c2": _pp(net(g2[m], "c2").mean()), "yield": _pp(y_[kk][m].mean())}
for nm, tr in {"T1": W.TR["T1"], "除權息≥2%_不計稅": W.TR["除權息≥2%"], "除權息≥2%_5%稅率含抵減": (kk, flow(-.035)[kk], d)}.items():
    for cap in (1e5, 3e5, 1e6):
        for lot in ("board", "odd"):
            for mf in (20, 1):
                ACC[f"{nm} {int(cap/1e4)}萬 {'整股' if lot=='board' else '零股'} 低消{mf}"] = account(D, DT, tr, cap, 5, lot, fee=F6, minfee=mf, rank=D["adv20"])
for k_, v_ in ACC.items():
    print(k_, v_)

NT = 60
for n, o in L.R.items():
    t = o["pool"]["c2"]["t"]
    p1 = 1.0 if t is None else .5 * math.erfc(t / math.sqrt(2))
    o["p_bonf60"] = round(min(1.0, p1 * NT), 4)
L.save(OUT, n_total_event=NT, credit=CR, split=SPLIT, account=ACC)
