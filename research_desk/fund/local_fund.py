"""投信交易台：本機可測的部分（0050／00631L／加權指數）。
用法：python -I research_desk/fund/local_fund.py <repo_root> <out.json>
F01 現金水位（大盤 200 日線帶寬）、F02 現金水位（波動目標）＋基準（0050、0050 95%、網站台股規則）。
規則與參數見 SPEC.md（跑之前固定）。
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "research_traders"))
from engine import load_tw  # noqa: E402
from fundlib import changes_only, metrics, sim, site_rule_flag  # noqa: E402

REPO, OUT = sys.argv[1:3]
START = "2016-01-01"
TW = load_tw(REPO)
idx = TW["0050"].index.intersection(TW["00631L"].index).intersection(TW["TAIEX"].index)
O = pd.DataFrame({s: TW[s].open.reindex(idx) for s in ("0050", "00631L")})
C = pd.DataFrame({s: TW[s].close.reindex(idx) for s in ("0050", "00631L")})
BUY = pd.Series({"0050": 0.001425 * 0.6 + 0.001, "00631L": 0.001425 * 0.6 + 0.001})
SELL = BUY + 0.001
taiex = TW["TAIEX"].close.reindex(idx)
dec_idx = idx[idx >= pd.Timestamp(START) - pd.Timedelta(days=7)]


def run(wdf, bench=None, extra=None):
    wdf = wdf.loc[dec_idx]
    t = changes_only(wdf)
    r, turn, e = sim(t, O, C, BUY, SELL, START)
    r2, _, _ = sim(t, O, C, BUY, SELL, START, cost_mult=2.0)
    return r, metrics(r, bench if bench is not None else r, turn, e, r2, extra)


res = {}
ones = pd.Series(1.0, index=idx)
r0050, res["基準 0050 抱著"] = run(pd.DataFrame({"0050": ones}))
_, res["基準 0050 抱著"] = run(pd.DataFrame({"0050": ones}), r0050)
_, res["基準 0050 95%＋現金 5%"] = run(pd.DataFrame({"0050": ones * 0.95}), r0050)
site = site_rule_flag(taiex)
_, res["基準 網站台股規則（200MA±2%，00631L/0050）"] = run(
    pd.DataFrame({"0050": (~site).astype(float), "00631L": site.astype(float)}), r0050,
    {"switches": int((site.loc[dec_idx].astype(int).diff().abs() > 0).sum())})

# F01 現金水位：200 日線帶寬
for band in (0.0, 0.02):
    for low in (0.70, 0.80):
        up = site_rule_flag(taiex, band=band)
        w = np.where(up, 0.95, low)
        name = f"F01 現金水位 200MA±{band*100:.0f}% 低水位{low*100:.0f}%" + ("（主）" if (band, low) == (0.02, 0.70) else "")
        st = up.loc[dec_idx]
        _, res[name] = run(pd.DataFrame({"0050": pd.Series(w, index=idx)}), r0050,
                           {"switches": int((st.astype(int).diff().abs() > 0).sum()),
                            "days_low_level_pct": round(float((~st).mean()) * 100, 1)})

# F02 波動目標：權重 clip(目標/20日波動, 0.70, 0.95)，和上次目標差 ≥ 5 點才調
ret = C["0050"].pct_change()
vol20 = ret.rolling(20).std() * np.sqrt(252)
for tgt in (0.15, 0.18, 0.21):
    raw = (tgt / vol20).clip(0.70, 0.95)
    cur, ws, nchg, nfloor = None, [], 0, 0
    for d in idx:
        x = raw.loc[d]
        if np.isnan(x):
            x = 0.95
        if cur is None or abs(x - cur) >= 0.05 - 1e-12:
            if cur is not None and d >= pd.Timestamp(START):
                nchg += 1
            cur = x
        ws.append(cur)
        if d >= pd.Timestamp(START) and cur <= 0.70 + 1e-9:
            nfloor += 1
    name = f"F02 波動目標 {tgt*100:.0f}%" + ("（主）" if tgt == 0.18 else "")
    _, res[name] = run(pd.DataFrame({"0050": pd.Series(ws, index=idx)}), r0050,
                       {"rebalances": nchg, "days_at_70pct_floor": nfloor})

json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1)
for k, v in res.items():
    a, i, o = v["all"], v["is"], v["oos"]
    print(f"{k:<40} ALL {a['cagr']:>6}/{a['mdd']:>6}/{a['sharpe']:>5} TE{a['te']:>5} IR{a['ir']} | IS {i['cagr']:>6} OOS {o['cagr']:>6} "
          f"| 換手{v['turnover_two_sided_per_year']} 曝險{v['avg_equity_exposure_pct']} 2x{v['cagr_cost2x']} VaR{v['var95_1d_pct']} 最差月{v['worst_month_pct']}")
