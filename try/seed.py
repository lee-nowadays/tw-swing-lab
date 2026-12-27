"""隔日沖畫面檢查用的假資料：股票名稱、代號、價格全部是假的，只放在暫存的 SQLite。
用法：python seed.py 輸出資料夾
挑哪一檔是亂數決定；賣出、扣成本、過關判斷都走後端真的那幾支（overnight.settle、verdict）。
最後用另外寫的一份算法（不 import book／overnight 的計算）從股價重算一次，和 view() 比。"""
import json, math, os, shutil, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np, pandas as pd
from sqlalchemy import create_engine, text
from twswing.analysis.panel import build_panel
from twswing.sim.portfolios import Context, StrategyConfig
from twswing.web import dashboard, db, overnight as ov, paper

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
END = "2026-12-24"; HOL = {"2026-12-25", "2027-01-01"}
days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-06-03", END) if d.strftime("%m-%d") not in ("12-25", "01-01")]
T = len(days); rng = np.random.default_rng(11)
NM = ["範例電子", "測試材料", "假想科技", "示範半導體", "虛構光電", "練習-KY", "假日航運", "樣本生技", "試寫精密", "空白鋼鐵"]
ids = [str(9801 + i) for i in range(40)]
def tick(p):
    t = 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1.0 if p < 1000 else 5.0
    return round(round(p / t) * t, 2)
rows = []
mk = rng.normal(0.0005, 0.009, T)
def etf(sid, last, beta, turn):
    c = np.exp(np.cumsum(mk * beta + rng.normal(0, .001, T))); c = c / c[-1] * last
    o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, .003, T))
    for i, d in enumerate(days): rows.append((sid, d, round(o[i], 2), round(max(o[i], c[i]) * 1.003, 2), round(min(o[i], c[i]) * .997, 2), round(c[i], 2), 9_000_000, turn))
etf("TAIEX", 28000, 1, 4e11); etf("0050", 62, 1, 5e9); etf("00631L", 28, 2, 5e9)
for k, s in enumerate(ids):
    c = [20.0 * 1.09 ** (k % 34)]; o = [c[0]]
    for i in range(1, T):
        op = tick(c[-1] * math.exp(np.clip(rng.normal(.0005, .013), -.085, .085)))
        cl = tick(np.clip(op * math.exp(rng.normal(-.0002, .018)), c[-1] * .91, c[-1] * 1.09))
        o.append(op); c.append(cl)
    for i, d in enumerate(days): rows.append((s, d, o[i], max(o[i], c[i]), min(o[i], c[i]), c[i], 4_000_000, int(4e6 * c[i])))
px = pd.DataFrame(rows, columns=["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"])
def floor_dn(ref):  # 跌停價：往上靠一檔
    x = ref * .9; t = 0.01 if x < 10 else 0.05 if x < 50 else 0.1 if x < 100 else 0.5 if x < 500 else 1.0 if x < 1000 else 5.0
    return round(math.ceil(x / t - 1e-9) * t, 2)
# 9805 在 12/2 開盤跌停、收盤也跌停，12/3 開盤跌停、收盤打開：連著賣不掉
X = "9805"; at = {d: i for i, d in enumerate(days)}
def setp(s, d, o, c):
    q = (px.stock_id == s) & (px.date == d)
    px.loc[q, ["open", "high", "low", "close"]] = [o, max(o, c), min(o, c), c]
C0 = float(px[(px.stock_id == X) & (px.date == "2026-12-01")].close.iloc[0])
L1 = floor_dn(C0); L2 = floor_dn(L1); setp(X, "2026-12-02", L1, L1); setp(X, "2026-12-03", L2, tick(L2 * 1.04))
k = float(px[(px.stock_id == X) & (px.date == "2026-12-03")].close.iloc[0]) / float(px[(px.stock_id == X) & (px.date == "2026-12-04")].open.iloc[0])
q = (px.stock_id == X) & (px.date > "2026-12-03"); px.loc[q, ["open", "high", "low", "close"]] = (px.loc[q, ["open", "high", "low", "close"]] * k).map(tick)
# 9807 在 12/10 除息 3%：只在價格上往下平移，還原後等於沒掉
Y = "9807"; ca = []
prev = float(px[(px.stock_id == Y) & (px.date == "2026-12-09")].close.iloc[0]); aft = tick(prev * .97)
q = (px.stock_id == Y) & (px.date >= "2026-12-10"); px.loc[q, ["open", "high", "low", "close"]] = (px.loc[q, ["open", "high", "low", "close"]] * aft / prev).map(tick)
ca.append({"stock_id": Y, "date": "2026-12-10", "kind": "dividend", "before_price": prev, "after_price": aft})
P = {(r.stock_id, r.date): r for r in px.itertuples()}
st = pd.DataFrame([{"stock_id": s, "name": NM[i % 10] + ("" if i < 10 else "二三四"[i // 10 - 1]), "market": "twse", "industry": ["半導體業", "電子零組件業", "航運業", "鋼鐵工業"][i % 4], "is_common": True} for i, s in enumerate(ids)]
                  + [{"stock_id": s, "name": n, "market": "twse", "industry": "ETF", "is_common": False} for s, n in (("0050", "元大台灣50"), ("00631L", "元大台灣50正2"))])
sp = px[px.stock_id.isin(ids)]
inst = sp[["stock_id", "date"]].copy()
for c in ("foreign_net", "trust_net", "dealer_net"): inst[c] = rng.normal(0, 1e5, len(inst)).astype(int)
rev = pd.DataFrame([(s, m.strftime("%Y-%m-%d"), (m - pd.DateOffset(months=1)).year, (m - pd.DateOffset(months=1)).month, float(1e9 * math.exp(rng.normal(.1, .1)))) for s in ids for m in pd.date_range("2023-06-01", "2026-12-01", freq="MS")], columns=["stock_id", "date", "revenue_year", "revenue_month", "revenue"])
NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
ctx = Context(build_panel(px, None, inst, rev, st), StrategyConfig.load())

def base(name, start):
    f = OUT / f"{name}.sqlite"; f.unlink(missing_ok=True)
    e = db.get_engine(f"sqlite:///{f}"); db.init_db(e)
    for t, df in ((db.prices, px), (db.stocks, st), (db.institutional, inst), (db.month_revenue, rev), (db.corporate_actions, pd.DataFrame(ca))): db.upsert(e, t, df.to_dict("records"), chunk=500)
    db.set_kv(e, "tw_holidays", {"days": sorted(HOL)}); db.set_kv(e, "last_run", {"date": END, "complete": True})
    for d in days:
        if d >= start: paper.step(e, ctx, d)
    dashboard.build_and_store(e)
    tx = px[px.stock_id == "TAIEX"].close; ma = float(tx.tail(200).mean()); on = bool(tx.iloc[-1] > ma)
    db.upsert(e, db.market_daily, [{"date": END, "light": "green", "score": 70.0, "exposure": 1.0, "stock_exposure": .5, "etf_on": on, "detail": {"summary": "假資料", "taiex": float(tx.iloc[-1]), "ma_long": ma, "etf_target": "00631L" if on else "0050"}}])
    os.environ["DATABASE_URL"] = f"sqlite:///{f}"
    db.upsert(e, db.holdings, [{"id": 1, "stock_id": "0050", "shares": 2000, "cost": 55.0, "bought_on": "2026-03-02"}, {"id": 2, "stock_id": "9803", "shares": 1000, "cost": 24.0, "bought_on": "2026-06-22"}])
    e.dispose(); return f

def play(src, name, start, bias=0.0, p_none=.2, extra=()):
    """從 start 一天一天記到 END：先結算，再挑；bias＞0 偷看隔天開盤挑會漲的、＜0 挑會跌的（只為了做出過關／停止的畫面）"""
    f = OUT / f"{name}.sqlite"; shutil.copy(src, f); e = db.get_engine(f"sqlite:///{f}"); r2 = np.random.default_rng(5)
    reg = ov.registration(); db.set_kv(e, ov.KV, {"start": start, "set_at": "x", "model_sha": "x"})
    if start > END: e.dispose(); return f
    data = {"prices": px[px.date >= "2025-01-01"], "actions": pd.DataFrame(ca)}
    special = dict(extra); stopped = False
    for d in [x for x in days if x >= start]:
        ov.settle(e, reg, data, d, NOW)
        v = ov.verdict(e, reg, start, d)
        if v["state"] == "stopped": break
        df = ov.rows_of(e); held = {x: ov.still_held(df, x, d) for x in ov.VARIANTS}; out = []
        i = at[d]; sp_ = special.get(d); u = r2.random()
        def pick():
            c = [s for s in ids if s not in (X, Y)]
            if bias and i + 1 < T and r2.random() < abs(bias):
                c = sorted(c, key=lambda s: -np.sign(bias) * (P[s, days[i + 1]].open / P[s, d].close))[:12]
            return str(r2.choice(c))
        kind = sp_[0] if sp_ else ("none" if u < p_none else "bought"); sid = sp_[1] if sp_ and len(sp_) > 1 else pick()
        c_ = float(P[sid, d].close); p_ = tick(c_ * (1 + r2.normal(-.001, .003)))
        m = {"variant": "main", "date": d}
        if held["main"]: m.update(status="held", reason="前一檔還沒賣掉")
        elif kind in ("none", "missed"): m.update(status=kind)
        elif kind == "not_filled": m.update(status=kind, stock_id=sid, pred=.012, price_1324=p_, reason="收盤鎖漲停")
        else: m.update(status="bought", stock_id=sid, pred=.012, price_1324=p_, buy=c_, flag=(sp_[2] if sp_ and len(sp_) > 2 else None))
        a = {**m, "variant": "at1324"}
        if held["at1324"] and not held["main"]: a = {"variant": "at1324", "date": d, "status": "held"}
        elif a["status"] in ("bought", "not_filled"): a.update(status="bought", buy=p_, reason=None)
        s2 = pick(); cl = {"variant": "close_info", "date": d}
        cl.update(status="held" if held["close_info"] else kind if kind == "missed" else "bought")
        if cl["status"] == "bought": cl.update(stock_id=s2, pred=.013, buy=float(P[s2, d].close))
        ov.save_rows(e, ov.stamp([m, a, cl], NOW, "x"))
    e.dispose(); return f

def play_vote(name, start, same=.74):
    """投票版：大約七成跟隔日沖挑同一檔，其他的亂數挑；賣出和扣成本走後端真的那支"""
    e = db.get_engine(f"sqlite:///{OUT / f'{name}.sqlite'}"); r3 = np.random.default_rng(21); reg = ov.registration(ov.VOTE)
    db.set_kv(e, ov.VOTE.kv, {"start": start, "set_at": "x", "rules": [{"sha": "x"}]})
    if start > END: e.dispose(); return
    data = {"prices": px[px.date >= "2025-01-01"], "actions": pd.DataFrame(ca)}
    mine = {r["date"]: r for r in ov.rows_of(e, "main").to_dict("records")}
    for d in [x for x in days if x >= start]:
        ov.settle(e, reg, data, d, NOW, ov.VOTE); i = at[d]
        held = ov.still_held(ov.rows_of(e, tr=ov.VOTE), "main", d); m = {"variant": "main", "date": d}; r = mine.get(d)
        if r is not None and r["status"] == "missed": m.update(status="missed")
        elif held: m.update(status="held", reason="前一檔還沒賣掉")
        elif r is not None and r3.random() < same and r["status"] in ("bought", "not_filled", "none"): m.update({k: r[k] for k in ("status", "stock_id", "pred", "price_1324", "buy", "flag", "reason")})
        elif r3.random() < .15: m.update(status="none")
        else:
            c = [s for s in ids if s not in (X, Y)]
            if i + 1 < T and r3.random() < .6: c = sorted(c, key=lambda s: -(P[s, days[i + 1]].open / P[s, d].close))[:12]
            sid = str(r3.choice(c)); m.update(status="bought", stock_id=sid, pred=.011, price_1324=float(P[sid, d].close), buy=float(P[sid, d].close))
        ov.save_rows(e, ov.stamp([m, {**m, "variant": "at1324"}, {**m, "variant": "close_info"}], NOW, "v"), ov.VOTE)
    ov.compare(e, reg, END); v = ov.view(e, ov.VOTE)
    # 兩版的比較另外算一次
    with e.connect() as c: raw = {t: {r[0]: r for r in c.execute(text(f"select date,status,net,sell_date,stock_id from {t} where variant='main' and date>=:s"), {"s": start}).all()} for t in ("overnight_days", "overnight_vote_days")}
    a, b = raw["overnight_vote_days"], raw["overnight_days"]; ds = sorted(set(a) & set(b)); cut = min([d for d in ds for z in (a, b) if z[d][1] == "bought" and z[d][3] is None], default="9")
    ds = [d for d in ds if d < cut and "missed" not in (a[d][1], b[d][1])]; ra, rb = ([z[d][2] if z[d][1] == "bought" else 0.0 for d in ds] for z in (a, b))
    two = [d for d in ds if a[d][1] == b[d][1] == "bought"]; w = v["versus"]; pr = lambda x: math.prod(1 + y for y in x) - 1
    ok = w is None and not ds or (w["days"], w["both"], w["same"]) == (len(ds), len(two), sum(a[d][4] == b[d][4] for d in two)) and max(abs(w["vote"]["return"] - pr(ra)), abs(w["main"]["return"] - pr(rb)), abs(w["vote"]["avg_day"] - sum(ra) / len(ra))) < 1e-9
    print("投票版", name, v["state"], v["start_on"], w and {k: w[k] for k in w if k != "main_curve"}, "比較一致" if ok else "比較不一致", flush=True)
    json.dump({"view": v}, open(OUT / f"{name}-vote.json", "w"), ensure_ascii=False, indent=1); e.dispose()

from twswing.overnight import ai as A_
from twswing.web import overnight_ai as oa
WHY = ["今天量比平常大很多，收在今天最高附近，同產業也一起漲", "投信連買好幾天，股價剛站上這兩個月的高點", "昨晚美股半導體大漲，這檔今天還沒怎麼反應", "公司說下個月訂單比預期多，今天買的人變多", "跌了一週以後今天止跌，賣的人變少", "同產業有兩檔漲停，這檔還有空間", "大盤很穩，這檔最近隔天開盤常常往上"]
NO = ["大盤一路往下，候選的都漲太多，明天容易開低", "今天沒有特別好的，扣掉成本大概不會賺", "明天之後放假，抱著過夜風險比較大", "消息都是舊的，股價已經先漲過了"]
BAD = ["已經連漲三天，明天可能有人賣", "成交量突然放大，也可能是有人在出貨", "大盤要是開低，這檔會跌得比較多"]
TT = ["範例標題：公司公布上個月營收", "範例標題：法人看好下一季訂單", "範例標題：產業報價連三週上漲", "範例標題：大盤量縮整理"]
def play_ai(name, start, today=None):
    """AI 版：決定和理由是編的，存檔、檢查碼、記帳、賣出、扣成本、比較都走後端真的那幾支"""
    e = db.get_engine(f"sqlite:///{OUT / f'{name}.sqlite'}"); r = np.random.default_rng(33)
    db.set_kv(e, oa.AI.kv, {"start": start, "set_at": "x", "rules": [{"sha": "x", "since": start}]}) if start <= END or today else None
    miss = {"2026-11-12": "AI 沒有回應", "2026-12-17": "AI 沒有回應", "2026-11-26": "新聞都沒抓到"}; prev = None; names = dict(zip(st["stock_id"], st["name"]))
    ds = [d for d in days if d >= start] + ([today] if today else [])
    for n, d in enumerate(ds):
        if d in miss: continue
        i = at.get(d); c = [s for s in ids if s not in (X, Y)]
        if i is not None and i + 1 < T and r.random() < .5: c = sorted(c, key=lambda s: -(P[s, days[i + 1]].open / P[s, d].close))[:14]
        ten = [str(x) for x in r.choice(c, 10, replace=False)]; L = dict(zip(A_.LETTERS, ten)); u = r.random()
        k = "split" if d == "2026-12-14" else "none" if d in ("2026-12-22",) or u < .22 and d not in ("2026-12-23", "2026-12-24", "2026-12-21") else "pick"
        if d == today: k = "pick"
        a, b, c3 = r.choice(list(A_.LETTERS), 3, replace=False); p = a if k == "pick" else "none"
        mk_ = lambda q, w: A_.valid({"top3": [{"c": z, "good": str(r.choice(WHY)), "bad": str(r.choice(BAD)), "est": 1.1} for z in (a, b, c3)], "against": str(r.choice(BAD)), "pick": str(q), "why": w, "news": [1, 2]})
        w = WHY[n % len(WHY)] if k == "pick" else NO[n % len(NO)]
        got = [mk_(a, w), mk_(b, w), mk_(c3, w)] if k == "split" else [mk_(p, w), mk_(p if r.random() < .75 else b, w), mk_(p, w)]
        D = A_.decide(got); f = D["from"] or {}; sid = L.get(D["pick"]); px_ = float(P[sid, d if d in at else END].close) if sid else None
        nws = [{"title": TT[(n + j) % 4], "source": ("Yahoo 股市", "中央社")[j], "at": f"{d}T10:0{j}", "url": "https://tw.stock.yahoo.com/" if j == 0 else None} for j in range(2)] if n % 3 else []
        row = {"date": d, "status": D["status"], "stock_id": sid, "price": px_, "why": D["why"], "detail": {"at": "12:35", "cands": L, "votes": [str(v) for v in D["votes"]], "answers": got,
               "top3": [{**x, "stock_id": L[x["c"]], "name": names[L[x["c"]]]} for x in f.get("top3", [])], "against": f.get("against"), "news": nws if f else [], "news_seen": 20, "news_failed": 0, "model": "x", "packet_sha": "x", "rule_sha": "x", "code_sha": "x"},
               "recorded_at": f"{d}T04:{53 + n % 5}:10+00:00"}
        row = json.loads(json.dumps(row)); row["prev_sha"] = prev; row["sha"] = prev = A_.chain(prev, oa.record_of(row))
        with e.begin() as c_: c_.execute(db.overnight_ai_picks.insert().values(**row))
    real = oa.entry; oa.entry = lambda p, day, data, held, reason: real(p, day, data, held, miss.get(day, reason))
    try: rc = oa.run(e, now=lambda: NOW) if start <= END else 0
    finally: oa.entry = real
    v = oa.view(e); t = v["three"]
    # 三版的比較另外算一次
    with e.connect() as c: raw = [{q[0]: q for q in c.execute(text(f"select date,status,net,sell_date,stock_id from {z} where variant='main' and date>=:s"), {"s": start}).all()} for z in ("overnight_ai_days", "overnight_vote_days", "overnight_days")]
    dd = sorted(set(raw[0]) & set(raw[1]) & set(raw[2])); cut = min([d for d in dd for z in raw if z[d][1] == "bought" and z[d][3] is None], default="9")
    dd = [d for d in dd if d < cut and "missed" not in [z[d][1] for z in raw]]; tot = [math.prod(1 + (z[d][2] if z[d][1] == "bought" else 0) for d in dd) - 1 for z in raw]
    ok = t is None and not dd or t["days"] == len(dd) and max(abs(t[k]["return"] - y) for k, y in zip(("ai", "vote", "main"), tot)) < 1e-9
    print("AI 版", name, rc, v["state"], v["start_on"], {k: v["main"][k] for k in ("days", "bought", "closed", "missed", "not_filled")}, t and {k: t[k] for k in t if "curve" not in k}, "三版比較一致" if ok and not rc else "三版比較不一致", flush=True)
    json.dump({"view": v}, open(OUT / f"{name}-ai.json", "w"), ensure_ascii=False, indent=1); e.dispose()

# ---------- 另外算一次：只用股價和登記的手續費數字 ----------
def by_hand(name):
    e = db.get_engine(f"sqlite:///{OUT / f'{name}.sqlite'}")
    start = (db.get_kv(e, ov.KV) or {}).get("start")
    with e.connect() as c: raw = c.execute(text("select variant,date,status,stock_id,buy,flag from overnight_days order by date")).all()
    def trades(var):
        out = []
        for v, d, stt, s, buy, _ in raw:
            if v != var or stt != "bought": continue
            i = at[d]; mult = 1.0; p = float(P[s, d].close)
            for j in range(i + 1, T):
                r = P[s, days[j]]; ref = p
                for x in ca:
                    if x["stock_id"] == s and x["date"] == days[j]: mult *= x["before_price"] / x["after_price"]; ref = x["after_price"]
                lo = floor_dn(ref)
                if r.open > lo + 1e-6: out.append((d, days[j], r.open * mult / buy, r.open)); break
                if r.close > lo + 1e-6: out.append((d, days[j], r.close * mult / buy, r.close)); break
                p = float(r.close)
        return out
    fee = .001425
    def net(g, disc, slip): return g * (1 - fee * disc - .003 - slip) / (1 + fee * disc + slip) - 1
    def summ(x):
        eq = 1; pk = 1; dd = 0
        for y in x: eq *= 1 + y; pk = max(pk, eq); dd = min(dd, eq / pk - 1)
        w = [y for y in x if y > 0]; l = [y for y in x if y <= 0]; a = lambda z: sum(z) / len(z) if z else None
        return {"n": len(x), "win": len(w) / len(x) if x else None, "aw": a(w), "al": a(l), "avg": a(x), "ret": eq - 1 if x else None, "dd": dd if x else None}
    m = trades("main"); H = {"main": summ([net(g, .6, .001) for *_, g, _ in m]), "slip2": summ([net(g, .6, .002) for *_, g, _ in m]), "full_fee": summ([net(g, 1, .001) for *_, g, _ in m]),
         "at1324": summ([net(g, .6, .001) for *_, g, _ in trades("at1324")]), "close_info": summ([net(g, .6, .001) for *_, g, _ in trades("close_info")])}
    H["hold"] = P["0050", END].close / P["0050", start].close - 1 if start and start <= END else None
    v = ov.view(e); M = v["main"]; cmp_ = {c["id"]: c for c in v["compare"]}
    pairs = [("n", H["main"]["n"], M["closed"]), ("win", H["main"]["win"], M["win_rate"]), ("aw", H["main"]["aw"], M["avg_win"]), ("al", H["main"]["al"], M["avg_loss"]), ("avg", H["main"]["avg"], M["avg_net"]), ("ret", H["main"]["ret"], M["return"]), ("dd", H["main"]["dd"], M["max_drawdown"]), ("hold", H["hold"], v["hold0050"]["return"])]
    pairs += [(f"{k}.{a}", H[k][a], cmp_[k][b]) for k in cmp_ for a, b in (("avg", "avg_net"), ("ret", "return"))]
    bad = [p for p in pairs if (p[1] is None) != (p[2] is None) or (p[1] is not None and abs(p[1] - p[2]) > 1e-9)]
    print(name, v["state"], v["start_on"], v["judge_on"], v["data_date"], {k: M[k] for k in ("days", "bought", "closed", "missed", "not_filled", "held")}, "全部一致" if not bad else f"不一致 {bad}", flush=True)
    json.dump({"hand": H, "view": v}, open(OUT / f"{name}.json", "w"), ensure_ascii=False, indent=1); e.dispose()

A = base("a", "2026-08-03"); B = base("b", "2025-10-01")
e = db.get_engine(f"sqlite:///{A}"); e.dispose()
S = {}
S["wait0"] = shutil.copy(A, OUT / "wait0.sqlite")  # 剛上線、每天那支還沒跑過
S["wait"] = play(A, "wait", "2026-12-28")
S["d3"] = play(A, "d3", "2026-12-22", p_none=0)
mid = [("2026-10-13", ("missed",)), ("2026-11-05", ("not_filled",)), ("2026-12-01", ("bought", X)), ("2026-12-09", ("bought", Y)), ("2026-12-15", ("not_filled",)), ("2026-12-16", ("missed",)), ("2026-12-21", ("bought", "9804", "處置股")), ("2026-12-18", ("none",)), ("2026-12-24", ("bought", "9806", "注意股"))]
S["d60"] = play(A, "d60", "2026-09-30", bias=.5, extra=mid)
S["passed"] = play(B, "passed", "2025-12-22", bias=.72, p_none=.05)
S["failed"] = play(B, "failed", "2025-12-22", bias=.5, p_none=.05)
S["stopped"] = play(A, "stopped", "2026-08-10", bias=-.6, p_none=.05)
S["unclear"] = play(A, "unclear", "2025-06-20", bias=.4, p_none=.6)
shutil.copy(OUT / "d60.sqlite", OUT / "late.sqlite"); shutil.copy(OUT / "d60.sqlite", OUT / "vwait.sqlite")
play_vote("wait", "2026-12-28"); play_vote("vwait", "2026-12-28"); play_vote("d3", "2026-12-22"); play_vote("d60", "2026-09-30"); play_vote("late", "2026-11-02"); play_vote("passed", "2025-12-22")
play_ai("wait", "2026-12-28"); play_ai("d3", "2026-12-24"); play_ai("d60", "2026-10-05", today="2026-12-28"); play_ai("late", "2026-12-28", today="2026-12-28"); play_ai("passed", "2025-12-22")
np_ = shutil.copy(OUT / "d60.sqlite", OUT / "np.sqlite")  # 使用者剛按「重新開始」：其他帳戶還沒開始，隔日沖照跑
e = db.get_engine(f"sqlite:///{np_}"); paper.set_config(e, capital=1_000_000, today=END); e.dispose()
for n in ("wait0", "wait", "d3", "d60", "passed", "failed", "stopped", "unclear"): by_hand(n)
