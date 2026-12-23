"""外匯／利率台策略回測（本機）。規格：SPEC.md（先寫後跑，參數全部事前固定）。
用法：python -I research_desk/fx/local_fx.py <repo_root> <etf.csv.gz> <rates.csv.gz> <out.json>
"""
import json
import sys
import time

import numpy as np
import pandas as pd

REPO, ETF, RATES, OUT = sys.argv[1:5]
sys.path.insert(0, f"{REPO}/research_traders")
sys.path.insert(0, f"{REPO}/research_desk/fx")
import engine  # noqa: E402
import fxlib as F  # noqa: E402

T0 = time.time()
tw = engine.load_tw(REPO)
us, rf = engine.load_us(ETF, RATES)
fxd = pd.read_csv(f"{REPO}/research_new/data/usdtwd.csv")
fxd.columns = ["date", "v"]
fx = pd.Series(pd.to_numeric(fxd.v, errors="coerce").values, index=pd.to_datetime(fxd.date)).dropna().sort_index()
END = "2026-12-16"

mk = F.Market(tw, us, rf, fx, end=END)
mk2 = F.Market(tw, us, rf, fx, end=END, roll=2 * F.ROLL)
idx = mk.idx
N = len(idx)
nxt = idx[1:].append(pd.DatetimeIndex([idx[-1] + pd.Timedelta(days=1)]))
me = engine.month_end(idx).values


def kb(s, timing):
    """訊號在 i 日收盤（台股）可用的值。tw：給隔天台股開盤成交用（日期 < 台股 i+1）；
    us：給當晚美股開盤成交用（日期 < 台股 i）；cheat：故意前視（日期 ≤ 台股 i+1）。"""
    if timing == "tw":
        return F.known_before(nxt, s).values
    if timing == "us":
        return F.known_before(idx, s).values
    if timing == "cheat":
        return F.known_before(nxt + pd.Timedelta(days=1), s).values
    raise ValueError(timing)


def dedupe(targets):
    out, prev = [], None
    for t in targets:
        if t is None or t == prev:
            out.append(None)
        else:
            out.append(t)
            prev = t
    return out


tx = tw["TAIEX"].close.reindex(idx)
site = F.hyst200(tx).values
qc = us["QQQ"].close
qon = kb(qc, "us") > kb(qc.rolling(200).mean(), "us")
usd_us = kb(rf, "us")
twd = mk.twd.values.copy()
TOT = mk.total


def fx_below_ma(n, timing):
    return kb(fx, timing) < kb(fx.rolling(n).mean(), timing)


def lev_or_0050(flag):
    return dedupe([{"00631L": 1.0} if f else {"0050": 1.0} for f in flag])


# ---------------- 策略 ----------------
def s_d01(n=60, timing="tw"):
    return lev_or_0050(fx_below_ma(n, timing))


def s_d02(n=60, timing="tw"):
    return lev_or_0050(site & fx_below_ma(n, timing))


def s_d03(thr=0.02, timing="tw"):
    ch = kb(fx / fx.shift(20) - 1, timing)
    out = []
    for s, c in zip(site, ch):
        if c > thr:
            out.append({"0050": 0.5, "CASH": 0.5})
        else:
            out.append({"00631L": 1.0} if s else {"0050": 1.0})
    return dedupe(out)


def s_d04():
    return [{"QQQ_H": 1.0}] + [None] * (N - 1)


def s_d05(n=60):
    return dedupe([{"QQQ_H": 1.0} if f else {"QQQ_U": 1.0} for f in fx_below_ma(n, "us")])


def s_d06(thr=-0.03):
    ief = us["IEF"].close
    r60 = kb(ief / ief.shift(60) - 1, "tw")
    return lev_or_0050(site & (r60 >= thr))


def carry_up(thr):
    trend = kb(fx, "us") > kb(fx.rolling(120).mean(), "us")
    return ((usd_us - twd) > thr * 100) & trend


def s_d07(thr=0.01):
    cu = carry_up(thr)
    return dedupe([{"00631L": 1.0} if s else ({"BILL_U": 1.0} if c else {"0050": 1.0}) for s, c in zip(site, cu)])


def riskparity(eq, lb=60, corr_thr=None):
    vol = TOT[[eq, "IEF_U"]].rolling(lb).std()
    corr = TOT["0050"].rolling(60).corr(TOT["IEF_U"])
    out = []
    for i in range(N):
        if not me[i] or vol.iloc[i].isna().any():
            out.append(None)
            continue
        iv = 1 / vol.iloc[i]
        w = iv / iv.sum()
        bond = "IEF_U"
        if corr_thr is not None and corr.iloc[i] > corr_thr:
            bond = "BILL_U"
        out.append({eq: float(w[eq]), bond: float(w["IEF_U"])})
    return out


def s_d11(thr=0.01):
    return dedupe([{"BILL_U": 1.0} if c else {"CASH": 1.0} for c in carry_up(thr)])


def s_d12(n=60):
    weak = ~fx_below_ma(n, "us") & ~np.isnan(kb(fx.rolling(n).mean(), "us"))
    return dedupe([{"QQQ_U": 1.0} if (w and q) else ({"00631L": 1.0} if s else {"0050": 1.0})
                   for w, q, s in zip(weak, qon, site)])


# ---------------- 基準 ----------------
B = {
    "B1 0050 抱著": [{"0050": 1.0}] + [None] * (N - 1),
    "B2 網站台股規則": lev_or_0050(site),
    "B3 QQQ 抱著（台幣）": [{"QQQ_U": 1.0}] + [None] * (N - 1),
    "B4 QQQ 200 日線（台幣，跌破抱美元國庫券）": dedupe([{"QQQ_U": 1.0} if q else {"BILL_U": 1.0} for q in qon]),
}

R = {}


def run(name, raw, desc="", cell="主格", trade_stop=None, market=None, market2=None, fx_spot=F.FX_RETAIL,
        cost2x=True, yearly=False):
    market = market or mk
    market2 = market2 or mk2
    res = {"desc": desc, "cell": cell}
    for lab, limited in (("raw", False), ("limited", True)):
        ts = trade_stop if limited else None
        a = F.simulate(market, raw, limited, 1.0, fx_spot, trade_stop=ts)
        b = F.simulate(market2, raw, limited, 2.0, fx_spot, trade_stop=ts) if cost2x else None
        res[lab] = F.metrics(a, b)
        if yearly:
            r = a["r"]
            res[lab]["yearly"] = {int(y): round(float(v) * 100, 1) for y, v in ((1 + r).groupby(r.index.year).prod() - 1).items()}
    R[name] = res
    m, l = res["raw"], res["limited"]
    print(f"{name:<44} raw {m['all']['cagr']:>6}/{m['all']['mdd']:>6} IS {m['is']['cagr']:>6} OOS {m['oos']['cagr']:>6} | "
          f"lim {l['all']['cagr']:>6}/{l['all']['mdd']:>6} IS {l['is']['cagr']:>6} OOS {l['oos']['cagr']:>6} "
          f"fires {l['limit_fires']}", flush=True)


for k, raw in B.items():
    run(k, raw, "基準", yearly=True)

run("D01 台幣強弱濾網", s_d01(60), "USD/TWD<60日線→00631L，否則0050", yearly=True)
for n in (20, 120):
    run(f"D01 台幣強弱濾網 [均線{n}]", s_d01(n), cell=f"均線{n}", cost2x=False)
run("D02 現行規則＋匯率否決", s_d02(60), "網站多頭且USD/TWD<60日線→00631L", yearly=True)
for n in (20, 120):
    run(f"D02 現行規則＋匯率否決 [均線{n}]", s_d02(n), cell=f"均線{n}", cost2x=False)
run("D03 現行規則＋資金外逃減碼", s_d03(0.02), "USD/TWD 20日漲>2%→0050半＋現金半", yearly=True)
for t in (0.015, 0.03):
    run(f"D03 現行規則＋資金外逃減碼 [門檻{t*100:.1f}%]", s_d03(t), cell=f"門檻{t*100:.1f}%", cost2x=False)
run("D04 QQQ 全避險抱著", s_d04(), "QQQ 100% 遠期全避險（交易室）", fx_spot=F.FX_DESK, yearly=True)
run("D05 QQQ 選擇性避險", s_d05(60), "USD/TWD<60日線全避險，否則不避險（交易室）", fx_spot=F.FX_DESK, yearly=True)
for n in (20, 120):
    run(f"D05 QQQ 選擇性避險 [均線{n}]", s_d05(n), cell=f"均線{n}", fx_spot=F.FX_DESK, cost2x=False)
run("D06 現行規則＋美債利率衝擊", s_d06(-0.03), "網站多頭且IEF 60日報酬≥−3%→00631L", yearly=True)
for t in (-0.02, -0.04):
    run(f"D06 現行規則＋美債利率衝擊 [門檻{t*100:.0f}%]", s_d06(t), cell=f"門檻{t*100:.0f}%", cost2x=False)
run("D07 現行規則＋空頭抱美元利差", s_d07(0.01), "空頭時利差>1%且美元趨勢向上→美元國庫券", yearly=True)
for t in (0.005, 0.02):
    run(f"D07 現行規則＋空頭抱美元利差 [利差{t*100:.1f}%]", s_d07(t), cell=f"利差{t*100:.1f}%", cost2x=False)
run("D08 台幣計價股債風險平價", riskparity("0050", 60), "0050＋IEF（台幣）波動度倒數，月再平衡", yearly=True)
for lb in (20, 120):
    run(f"D08 台幣計價股債風險平價 [回看{lb}]", riskparity("0050", lb), cell=f"回看{lb}", cost2x=False)
run("D09 槓桿版風險平價", riskparity("00631L", 60), "00631L＋IEF（台幣）波動度倒數，月再平衡", yearly=True)
for lb in (20, 120):
    run(f"D09 槓桿版風險平價 [回看{lb}]", riskparity("00631L", lb), cell=f"回看{lb}", cost2x=False)
run("D10 股債相關係數切換", riskparity("00631L", 60, 0.0), "D09；相關>0時債券改美元國庫券", yearly=True)
for t in (-0.2, 0.2):
    run(f"D10 股債相關係數切換 [門檻{t:+.1f}]", riskparity("00631L", 60, t), cell=f"門檻{t:+.1f}", cost2x=False)
run("D11 美元利差部位", s_d11(0.01), "利差>1%且美元趨勢向上→美元國庫券，否則台幣現金；停損3%", trade_stop=0.03, yearly=True)
for t in (0.005, 0.02):
    run(f"D11 美元利差部位 [利差{t*100:.1f}%]", s_d11(t), cell=f"利差{t*100:.1f}%", trade_stop=0.03, cost2x=False)
run("D12 匯率決定台美市場", s_d12(60), "台幣弱勢且QQQ>200日線→QQQ，否則網站台股規則", yearly=True)
for n in (20, 120):
    run(f"D12 匯率決定台美市場 [均線{n}]", s_d12(n), cell=f"均線{n}", cost2x=False)

# ---------------- 敏感度 ----------------
SENS = {}
for mode in ("zero", "policy"):
    m_ = F.Market(tw, us, rf, fx, end=END, twd_mode=mode)
    SENS[mode] = m_
m_basis = F.Market(tw, us, rf, fx, end=END, basis=0.01)
for lab, m_ in (("台幣利率=0", SENS["zero"]), ("台幣利率=重貼現率", SENS["policy"]), ("避險基差+1%", m_basis)):
    run(f"S D04 [{lab}]", s_d04(), cell=lab, market=m_, fx_spot=F.FX_DESK, cost2x=False)
    run(f"S D05 [{lab}]", s_d05(60), cell=lab, market=m_, fx_spot=F.FX_DESK, cost2x=False)
for lab, m_ in (("台幣利率=0", SENS["zero"]), ("台幣利率=重貼現率", SENS["policy"])):
    # 利差訊號本身也要用該假設的台幣利率
    twd_save = twd.copy()
    twd[:] = m_.twd.values
    run(f"S D07 [{lab}]", s_d07(0.01), cell=lab, market=m_, cost2x=False)
    run(f"S D11 [{lab}]", s_d11(0.01), cell=lab, market=m_, trade_stop=0.03, cost2x=False)
    twd[:] = twd_save
for k, raw, ts in (("D07", s_d07(0.01), None), ("D11", s_d11(0.01), 0.03), ("D12", s_d12(60), None),
                   ("B4", B["B4 QQQ 200 日線（台幣，跌破抱美元國庫券）"], None)):
    run(f"S {k} [交易室換匯成本0.01%]", raw, cell="交易室換匯成本", fx_spot=F.FX_DESK, trade_stop=ts, cost2x=False)

# ---------------- 前視檢查 ----------------
run("C D01 保守時點（匯率晚一天）", s_d01(60, "us"), cell="保守時點", cost2x=False)
run("C D02 保守時點（匯率晚一天）", s_d02(60, "us"), cell="保守時點", cost2x=False)
run("C D03 保守時點（匯率晚一天）", s_d03(0.02, "us"), cell="保守時點", cost2x=False)
run("C D01 故意前視（用成交日的紐約匯率）", s_d01(60, "cheat"), cell="故意前視", cost2x=False)
run("C D02 故意前視（用成交日的紐約匯率）", s_d02(60, "cheat"), cell="故意前視", cost2x=False)

# ---------------- 事後拆解（跑完主表後才加，不是候選策略，只用來看 D07 的錢從哪來） ----------------
cu = carry_up(0.01)
run("X D07 拆解：同條件但抱台幣現金", dedupe([{"00631L": 1.0} if s_ else ({"CASH": 1.0} if c_ else {"0050": 1.0})
                                     for s_, c_ in zip(site, cu)]), cell="事後拆解", cost2x=False)
run("X D07 拆解：空頭一律抱美元國庫券", dedupe([{"00631L": 1.0} if s_ else {"BILL_U": 1.0} for s_ in site]),
    cell="事後拆解", cost2x=False)
run("X D07 拆解：空頭一律抱台幣現金", dedupe([{"00631L": 1.0} if s_ else {"CASH": 1.0} for s_ in site]),
    cell="事後拆解", cost2x=False)

# ---------------- 描述統計：匯率和台股的關係 ----------------
mon = idx[me]
fx_m = pd.Series(kb(fx, "tw"), index=idx)[me]
tx_m = tx[me]
dfx = np.log(fx_m).diff()
rtx = np.log(tx_m).diff()
d = pd.DataFrame({"dfx": dfx, "rtx": rtx, "rtx_next": rtx.shift(-1)}).dropna()
d = d[d.index >= "2016-01-01"]
link = {
    "months": len(d),
    "corr_same_month": round(float(d.dfx.corr(d.rtx)), 3),
    "corr_fx_then_next_month_taiex": round(float(d.dfx.corr(d.rtx_next)), 3),
    "corr_same_month_is": round(float(d[d.index < F.OOS].dfx.corr(d[d.index < F.OOS].rtx)), 3),
    "corr_same_month_oos": round(float(d[d.index >= F.OOS].dfx.corr(d[d.index >= F.OOS].rtx)), 3),
    "corr_next_is": round(float(d[d.index < F.OOS].dfx.corr(d[d.index < F.OOS].rtx_next)), 3),
    "corr_next_oos": round(float(d[d.index >= F.OOS].dfx.corr(d[d.index >= F.OOS].rtx_next)), 3),
    "usdtwd_cagr_2016_on": round(float((fx_m.iloc[-1] / fx_m[fx_m.index >= "2016-01-01"].iloc[0]) **
                                       (252 / (idx >= "2016-01-01").sum()) - 1) * 100, 2),
}
# 每年平均利差（dtb3 − 台幣利率假設）
cy = pd.Series(usd_us - twd, index=idx)
link["avg_carry_by_year"] = {int(y): round(float(v), 2) for y, v in cy[cy.index >= "2016-01-01"].groupby(cy.index[cy.index >= "2016-01-01"].year).mean().items()}
print(link)

out = {"meta": {"generated": "2026-12-23", "window": [F.START, END], "oos_from": F.OOS,
                "costs": {"tw_buy": F.TW_BUY, "tw_sell": F.TW_SELL, "us_side": F.US_SIDE, "fx_retail": F.FX_RETAIL,
                          "fx_desk": F.FX_DESK, "fwd": F.FWD, "roll_per_year": F.ROLL},
                "limits": F.LIM, "trade_stop_D11": 0.03, "twd_rate": "央行重貼現率−1.2%（下限0.05%），近似",
                "runtime_sec": round(time.time() - T0, 1)},
       "fx_taiex_link": link, "results": R}
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1)
print("done", round(time.time() - T0, 1), "s")
