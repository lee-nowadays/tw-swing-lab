"""把 Yahoo 舊日 K（$EXTRA/old_daily.csv.gz）變成和研究資料庫同樣格式的 sqlite，並核對品質。
Yahoo 的 OHLC 已經除掉後來的分割、配股；這裡乘回去變成當時的價格，除息和配股都放進 corporate_actions。"""
import os, sqlite3
import numpy as np, pandas as pd


def build(csv, db, out, end="2015-01-01"):
    x = pd.read_csv(csv, dtype={"sid": str}).sort_values(["sid", "date"], kind="stable").reset_index(drop=True)
    x["stocksplits"] = x.stocksplits.where(x.stocksplits > 0, 1.0)
    # F：這天之後（不含當天）所有分割的倍數；當時價格＝Yahoo 價 × F
    F = x[::-1].groupby("sid").stocksplits.cumprod()[::-1] / x.stocksplits
    k = x.date < "2017-01-01"
    x, F = x[k].reset_index(drop=True), F[k].reset_index(drop=True)
    idx = x.sid.str.startswith("^") | (x.sid == "TSM") | (x.sid == "0050.TW")
    tw = x[~idx].copy()
    f = F[~idx]
    for c in ("open", "high", "low", "close"):
        tw[c] = (tw[c] * f).round(2)
    tw["dividends"] = tw.dividends * f * tw.stocksplits            # 除息當天的股利，換回除權前每股
    tw["volume"] = tw.volume / f
    tw["prev"] = tw.groupby("sid").close.shift(1)
    ca = tw[((tw.dividends > 0) | (tw.stocksplits != 1)) & tw.prev.notna()]
    af = (ca.prev - ca.dividends) / ca.stocksplits
    ca = pd.DataFrame({"stock_id": ca.sid, "date": ca.date, "kind": np.where(ca.stocksplits != 1, "split", "dividend"), "before_price": ca.prev, "after_price": af})
    ca = ca[(ca.after_price > 0)]
    tw["turnover"] = tw.volume * tw.close
    pr = tw[(tw.volume > 0)][["sid", "date", "open", "high", "low", "close", "volume", "turnover"]].rename(columns={"sid": "stock_id"})
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    st = pd.read_sql("SELECT stock_id, name, market, industry, delisted_on FROM stocks", con)
    q = pd.read_sql("SELECT stock_id, date, open, close, volume FROM prices WHERE date < '2017-01-01' AND open > 0 AND close > 0", con)
    con.close()
    # 核對：2015～2016 重疊的部分
    m = pr[pr.date >= "2015-01-01"].merge(q, on=["stock_id", "date"], suffixes=("", "_d"))
    m = m.sort_values(["stock_id", "date"])
    for a in ("", "_d"):
        m["on" + a] = m.groupby("stock_id")["open" + a].shift(-1) / m["close" + a] - 1
    m = m.dropna(subset=["on", "on_d"])
    ex = set(zip(ca.stock_id, ca.date))
    m["next"] = m.groupby("stock_id").date.shift(-1)
    m["ev"] = [a in ex for a in zip(m.stock_id, m.next)]
    big = m[(m.close_d * m.volume_d >= 1e8)]
    qc = {}
    for nme, z in (("全部", m), ("成交金額一億以上", big), ("一億以上、不跨除權息", big[~big.ev])):
        d = (z.on - z.on_d).abs()
        qc[nme] = {"rows": len(z), "隔夜差<0.1%": round(100 * float((d < .001).mean()), 2), "差>1%": round(100 * float((d > .01).mean()), 3), "收盤一致": round(100 * float(((z.close / z.close_d - 1).abs() < .0005).mean()), 2),
                   "開盤一致": round(100 * float(((z.open / z.open_d - 1).abs() < .0005).mean()), 2), "平均隔夜差": round(100 * float((z.on - z.on_d).mean()), 4), "量比中位": round(float((z.volume / z.volume_d).median()), 3)}
    pr = pr[pr.date < end]
    ix = x[(x.sid == "^TWII") | (x.sid == "0050.TW")].copy()
    ix["stock_id"] = ix.sid.map({"^TWII": "TAIEX", "0050.TW": "0050"})
    ix = ix[(ix.date < end) & (ix.close > 0)].assign(turnover=1)[["stock_id", "date", "open", "high", "low", "close", "volume", "turnover"]]
    us = x[idx & ~x.sid.isin(["^TWII", "0050.TW"])].assign(stock_id=lambda z: z.sid)[["stock_id", "date", "open", "high", "low", "close", "adjclose"]].rename(columns={"adjclose": "adj_close"})
    inst = pr.head(1)[["stock_id", "date"]].assign(foreign_net=0.0, trust_net=0.0, dealer_net=0.0)
    if os.path.exists(out):
        os.remove(out)
    con = sqlite3.connect(out)
    for n, d in (("prices", pd.concat([pr, ix])), ("corporate_actions", ca[ca.date < end]), ("stocks", st), ("us_prices", us), ("institutional", inst)):
        d.to_sql(n, con, index=False)
    con.close()
    qc["rows"], qc["stocks"], qc["events"] = len(pr), int(pr.stock_id.nunique()), int((ca.date < end).sum())
    qc["ok"] = qc["成交金額一億以上"]["隔夜差<0.1%"] >= 97
    return qc
