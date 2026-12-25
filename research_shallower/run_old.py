"""2003-07～2014：加權、0050 真實日 K＋模擬正二，跑同一批版本。只在 GitHub Actions 跑（要 FINMIND_TOKEN），只存摘要。
抓資料、還原、模擬正二的做法跟 research/stress-2x 的 stress_2x.py 一樣。"""
import json

from lib import *  # noqa: F403
from twswing.data.adjust import adjustment_factors
from twswing.data.finmind import FinMindClient

END = "2014-12-31"


def main():
    c = FinMindClient(os.environ["FINMIND_TOKEN"], backoff_402=(10, 30, 60, 120))
    get = lambda ds, sid: c.fetch(ds, data_id=sid, start_date="2002-01-01", end_date=END).sort_values("date")  # noqa: E731
    t, p, dv = get("TaiwanStockPrice", "TAIEX"), get("TaiwanStockPrice", "0050"), get("TaiwanStockDividendResult", "0050")
    t = t[t["close"] > 0].drop_duplicates("date"); Tall = pd.Series(t["close"].to_numpy(float), index=t["date"].astype(str))
    p = p[(p["close"] > 0) & (p["open"] > 0)].drop_duplicates("date")
    px = p.assign(date=pd.to_datetime(p["date"])).set_index("date")[["open", "close"]].astype(float)
    a = dv[["date", "before_price", "after_price"]].copy(); a["date"] = pd.to_datetime(a["date"])
    a = a[(a["before_price"] > 0) & (a["after_price"] > 0) & (a["date"] >= px.index[0])]
    A1 = px.mul(adjustment_factors(pd.Series(px.index), a), axis=0); A1.index = A1.index.strftime("%Y-%m-%d")
    days = A1.index.intersection(Tall.index); A1 = A1.loc[days]
    at = Tall.index.get_indexer(days)  # 均線用 2002 起的加權算，再對到 0050 的交易日
    fl = falls(Tall.loc[days]); n = len(days); z = np.zeros(n); one = np.ones(n, bool)
    res = {"data": [days[0], days[-1]], "rows": n, "dividends": int(len(a)), "falls": fl, "drag": {}}
    p13_us = us_sleeve(A1.index)
    for drag in (0.025, 0.04):
        A2 = synth_2x(A1, drag); R = {}
        def g(W):
            r, tr = simulate(W, A2, A1); m = metrics(r); m["falls"] = [window_ret(r, x, y) for x, y, _ in fl]; m["trade_days"] = int(tr.sum()) - 1
            return r, m
        r_rule, R["R0"] = g(r0(Tall)[at]); r_1x, R["0050"] = g(pack(z, z + 1, one)); _, R["2x"] = g(pack(z + 1, z, one))
        fr = frontier(r_rule, r_1x); R["versions"] = {}
        def add(m): m["edge"] = m["cagr"] - at_same_mdd(fr, m["mdd"]); return m
        for k, L in versions().items():
            R["versions"][k] = [dict(name=nm, **add(g(fn(Tall)[at])[1])) for nm, fn in L]
        if p13_us is not None:
            R["versions"]["P13"] = []
            for nm, sh in (("主", .5), ("美股30%", .3), ("美股70%", .7)):
                r = mix(r_rule, p13_us, 1 - sh, 0.004); m = metrics(r); m["falls"] = [window_ret(r, x, y) for x, y, _ in fl]
                R["versions"]["P13"].append(dict(name=nm, **add(m)))
        res["drag"][str(drag)] = R
    json.dump(res, open(Path(__file__).parent / "results_old.json", "w"), ensure_ascii=False, indent=1)
    b = res["drag"]["0.025"]; print({k: (round(b[k]["cagr"], 3), round(b[k]["mdd"], 3)) for k in ("R0", "0050", "2x")})


def us_sleeve(tw_days):
    """QQQ 200 日線 ±1% 換成台幣（P13 的美股那一半）；抓不到就跳過，P13 記成沒測。"""
    try:
        import io

        import requests
        import yfinance as yf
        d = yf.Ticker("QQQ").history(start="2001-06-01", end="2015-01-10", auto_adjust=False)
        d.index = d.index.strftime("%Y-%m-%d"); f = d["Adj Close"] / d["Close"]
        Q = pd.DataFrame({"open": d["Open"] * f, "close": d["Adj Close"]}); s = S(d["Close"], 200, 0.01)
        us, _ = simulate(np.column_stack([np.zeros(len(s)), s.astype(float)]), Q, Q, US_COST)
        x = pd.read_csv(io.StringIO(requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXTAUS", timeout=60).text), na_values=".").dropna()
        fx = pd.Series(x.iloc[:, 1].to_numpy(float), index=x.iloc[:, 0].astype(str))
        eq = (1 + us).cumprod() * fx.reindex(us.index.union(fx.index)).ffill().reindex(us.index)
        pos = np.searchsorted(eq.index, tw_days, side="left") - 1
        return pd.Series(eq.to_numpy()[pos], index=tw_days).pct_change().fillna(0.0)
    except Exception as e:  # noqa: BLE001
        print("美股那一半抓不到：", type(e).__name__)
        return None


main()
