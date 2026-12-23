"""第 2 批：多資產輪動和固定配置（M01–M06、A01–A05、V03）。
用法：python -I research_traders/batch2.py <etf.csv.gz> <rates.csv.gz> <extra.csv.gz 或 none> <out.json>
extra 是 Actions 上用 yfinance 抓的額外 ETF（不 commit）。缺哪個代號，需要它的策略就跳過並記錄。
月底收盤決定，下一個交易日開盤換；部位在兩次調整之間隨價格漂移；每邊成本 10bp；現金賺國庫券。
比較基準：同一段期間的 SPY 一直抱、60/40（A04）。
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import eval_returns, load_us, month_ends, run_rebal, synth_lev  # noqa: E402

ETF, RATES, EXTRA, OUT = sys.argv[1:5]
extra = pd.read_csv(EXTRA, parse_dates=["date"]) if EXTRA != "none" and Path(EXTRA).exists() else None
PX, RF = load_us(ETF, RATES, extra)
res, skipped = {}, {}


def have(*ts):
    miss = [t for t in ts if t not in PX]
    return miss


def mc(t):
    """月底收盤（還原）。"""
    c = PX[t].close.dropna()
    return c[pd.Series(c.index, index=c.index).groupby(c.index.to_period("M")).transform("max") == c.index]


def run(key, targets, start, bench=True):
    r, n, t = run_rebal(targets, PX, start, rf=RF)
    r2, _, _ = run_rebal(targets, PX, start, cost=0.002, rf=RF)
    res[key] = eval_returns(r, n, t, r2)
    if bench:
        b, _, _ = run_rebal({pd.Timestamp(start) - pd.Timedelta(days=5): pd.Series({"SPY": 1.0})}, PX, start, rf=RF)
        res[key]["spy_same_period"] = eval_returns(b)["all"]
    a = res[key]["all"]
    print(f"{key:<40} {a['cagr']:>6}/{a['mdd']:>6} IS {res[key]['is']['cagr'] if res[key]['is'] else '-':>6} "
          f"OOS {res[key]['oos']['cagr']:>6}/{res[key]['oos']['mdd']:>6} 換{res[key]['rebalances']} "
          f"SPY同期 {res[key].get('spy_same_period', {}).get('cagr', '-')}/{res[key].get('spy_same_period', {}).get('mdd', '-')}")


def bill_12m(dates):
    y = RF.reindex(pd.DatetimeIndex(dates), method="ffill") / 100
    # 近 12 個月國庫券報酬，用每月利率連乘近似
    m = RF.resample("ME").last().reindex(pd.DatetimeIndex(dates).to_period("M").to_timestamp("M"), method="ffill") / 100
    s = (1 + m / 12).rolling(12).apply(np.prod, raw=True) - 1
    return pd.Series(s.values, index=dates)


def mom(t, months, dates):
    c = mc(t)
    c.index = c.index.to_period("M")
    p = pd.DatetimeIndex(dates).to_period("M")
    return pd.Series((c / c.shift(months)).reindex(p).values - 1, index=dates)


def sma10(t, dates):
    c = mc(t)
    c.index = c.index.to_period("M")
    p = pd.DatetimeIndex(dates).to_period("M")
    return pd.Series((c > c.rolling(10).mean()).reindex(p).fillna(False).astype(bool).values, index=dates)


SPY_ME = month_ends(PX["SPY"].close.dropna().index)

# ---------- M01 GEM（Antonacci）：AGG 上市前用 IEF ----------
if not have("EFA", "AGG"):
    agg_or_ief = lambda d: "AGG" if d >= pd.Timestamp("2003-10-31") else "IEF"  # noqa: E731
    dates = [d for d in SPY_ME if d >= pd.Timestamp("2003-06-30")]
    r12s, r12e, bill = mom("SPY", 12, dates), mom("EFA", 12, dates), bill_12m(dates)
    tg = {}
    for d in dates:
        if np.isnan(r12s[d]) or np.isnan(r12e[d]):
            continue
        if r12s[d] > bill[d]:
            tg[d] = pd.Series({"SPY" if r12s[d] >= r12e[d] else "EFA": 1.0})
        else:
            tg[d] = pd.Series({agg_or_ief(d): 1.0})
    run("M01 GEM（SPY/EFA/AGG）", tg, "2004-01-01")
else:
    skipped["M01"] = have("EFA", "AGG")

# ---------- M02 加速雙動能：SPY vs SCZ，分數 1+3+6 月，都負→TLT ----------
if not have("SCZ"):
    dates = [d for d in SPY_ME if d >= pd.Timestamp("2008-06-30")]
    sc = {t: mom(t, 1, dates) + mom(t, 3, dates) + mom(t, 6, dates) for t in ("SPY", "SCZ")}
    tg = {}
    for d in dates:
        a, b = sc["SPY"][d], sc["SCZ"][d]
        if np.isnan(a) or np.isnan(b):
            continue
        best = "SPY" if a >= b else "SCZ"
        tg[d] = pd.Series({best if max(a, b) > 0 else "TLT": 1.0})
    run("M02 加速雙動能（SPY/SCZ/TLT）", tg, "2009-01-01")
else:
    skipped["M02"] = have("SCZ")

# ---------- M03 VAA-G4 ----------
OFF, DEF = ["SPY", "EFA", "EEM", "AGG"], ["LQD", "IEF", "SHY"]
if not have(*OFF, *DEF):
    dates = [d for d in SPY_ME if d >= pd.Timestamp("2004-03-31")]
    sc = {t: 12 * mom(t, 1, dates) + 4 * mom(t, 3, dates) + 2 * mom(t, 6, dates) + mom(t, 12, dates)
          for t in OFF + DEF}
    tg = {}
    for d in dates:
        o = pd.Series({t: sc[t][d] for t in OFF})
        df = pd.Series({t: sc[t][d] for t in DEF})
        if o.isna().any() or df.isna().any():
            continue
        tg[d] = pd.Series({o.idxmax(): 1.0}) if (o > 0).all() else pd.Series({df.idxmax(): 1.0})
    run("M03 VAA-G4", tg, "2005-01-01")
else:
    skipped["M03"] = have(*OFF, *DEF)

# ---------- M04 GTAA5、M05 Ivy 前 3 ----------
G5 = ["SPY", "EFA", "IEF", "VNQ", "DBC"]
if not have(*G5):
    dates = [d for d in SPY_ME if d >= pd.Timestamp("2006-12-29")]
    filt = {t: sma10(t, dates) for t in G5}
    m3 = {t: (mom(t, 3, dates) + mom(t, 6, dates) + mom(t, 12, dates)) / 3 for t in G5}
    tg4, tg5, tgs = {}, {}, {}
    for d in dates:
        tg4[d] = pd.Series({t: 0.2 for t in G5 if filt[t][d] is True or filt[t][d] == 1})
        sc = pd.Series({t: m3[t][d] for t in G5}).dropna()
        top = sc.sort_values(ascending=False).index[:3]
        tg5[d] = pd.Series({t: 1 / 3 for t in top if filt[t][d]})
        tgs[d] = pd.Series({t: 0.2 for t in G5})
    run("M04 GTAA5 各自 10 月均線", tg4, "2007-06-01")
    run("M05 Ivy 動能前 3＋10 月均線", tg5, "2007-06-01")
    run("M04 對照 GTAA5 固定各 20%", tgs, "2007-06-01")
else:
    skipped["M04/M05"] = have(*G5)

# ---------- M06 Faber 類股輪動（ChartSchool 版：3 月漲幅前 3、S&P 跌破 10 月均線全出） ----------
SECT = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
dates = [d for d in SPY_ME if d >= pd.Timestamp("2000-06-30")]
m3 = {t: mom(t, 3, dates) for t in SECT}
f_spy = sma10("^GSPC", dates)
tg, tg_nf, tg_eq = {}, {}, {}
for d in dates:
    sc = pd.Series({t: m3[t][d] for t in SECT}).dropna()
    top = sc.sort_values(ascending=False).index[:3]
    tg_nf[d] = pd.Series({t: 1 / 3 for t in top})
    tg[d] = tg_nf[d] if f_spy[d] else pd.Series(dtype=float)
    tg_eq[d] = pd.Series({t: 1 / 9 for t in SECT})
run("M06 類股輪動前 3＋大盤 10 月均線", tg, "2001-01-01")
run("M06 類股輪動前 3（不加濾網）", tg_nf, "2001-01-01")
run("M06 對照 9 類股等權月再平衡", tg_eq, "2001-01-01")


# ---------- 固定配置（每年／每季再平衡） ----------
def static(weights, start, freq="Y"):
    ix = PX["SPY"].close.dropna().index
    me = pd.Series(ix, index=ix)
    if freq == "Y":
        ds = list(me.groupby(ix.year).max())
    else:
        ds = [d for d in month_ends(ix) if d.month in (3, 6, 9, 12)]
    st = pd.Timestamp(start) - pd.Timedelta(days=5)
    tg = {st: pd.Series(weights)}
    for d in ds:
        if d > st:
            tg[d] = pd.Series(weights)
    return tg


A04 = {"SPY": 0.6, "IEF": 0.4}
run("A04 股債 60/40 季再平衡", static(A04, "2003-01-01", "Q"), "2003-01-01")
if not have("GLD", "BIL"):
    # BIL 2007-05 才上市，之前那 25% 放現金（賺國庫券）
    tg = static({"SPY": .25, "TLT": .25, "GLD": .25}, "2005-01-01")
    tg = {d: (w if d < pd.Timestamp("2007-06-30") else pd.concat([w, pd.Series({"BIL": .25})])) for d, w in tg.items()}
    run("A01 永久組合", tg, "2005-01-01")
else:
    skipped["A01"] = have("GLD", "BIL")
if not have("DBC"):
    run("A02 全天候（簡化版）", static({"SPY": .30, "TLT": .40, "IEF": .15, "GLD": .075, "DBC": .075}, "2007-01-01"),
        "2007-01-01")
else:
    skipped["A02"] = have("DBC")
if not have("VTI", "IJS"):
    run("A03 黃金蝴蝶", static({"VTI": .2, "IJS": .2, "TLT": .2, "SHY": .2, "GLD": .2}, "2005-01-01"), "2005-01-01")
else:
    skipped["A03"] = have("VTI", "IJS")

# ---------- A05 HFEA：55% UPRO / 45% TMF 季再平衡（上市前合成） ----------
PX["UPRO*"] = synth_lev(PX["SPY"], 3, PX.get("UPRO"), RF)
PX["TMF*"] = synth_lev(PX["TLT"], 3, PX.get("TMF"), RF)
run("A05 HFEA 55/45 季再平衡", static({"UPRO*": .55, "TMF*": .45}, "2003-01-01", "Q"), "2003-01-01")
run("A05 對照 UPRO 一直抱", {pd.Timestamp("2002-12-20"): pd.Series({"UPRO*": 1.0})}, "2003-01-01")
if "TMF" in PX:
    run("A05 HFEA 真 ETF 2010 起", static({"UPRO*": .55, "TMF*": .45}, "2010-01-01", "Q"), "2010-01-01")

# ---------- V03 VIX 期限結構：VIX < VIX3M 持有，否則現金（收盤看、隔天開盤） ----------
if not have("^VIX3M"):
    v, v3 = PX["^VIX"].close, PX["^VIX3M"].close
    for sym in ("SPY", "QQQ"):
        ix = PX[sym].close.dropna().index
        f = (v.reindex(ix).ffill() < v3.reindex(ix).ffill()) & v3.reindex(ix).notna()
        f = f[f.index >= pd.Timestamp("2007-06-01")]
        ch = f[(f != f.shift(1)) | (f.index == f.index[0])]
        tg = {d: pd.Series({sym: 1.0}) if x else pd.Series(dtype=float) for d, x in ch.items()}
        run(f"V03 VIX<VIX3M 持 {sym}", tg, "2008-01-01")
else:
    skipped["V03"] = have("^VIX3M")

res["_skipped"] = skipped
json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1, default=float)
print("skipped", skipped)
