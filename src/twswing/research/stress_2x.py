"""壓力測試：用模擬的正二（2× 0050 每日報酬）回推 2003–2014，看網站 ETF 規則遇到 2008 會跌多深。

00631L 2014-10-31 才上市，之前沒有真的正二可以回測。這裡用 0050 的含息報酬每天乘 2、再扣每天的
費用／融資成本，做出一條「如果那時候有正二」的價格，然後拿網站現在用的規則
（config/strategy.json 的 etf_rule：加權站上 200 日均線 2% 拿正二、跌破 2% 換 0050、中間維持）
和「一直拿 0050」「一直拿正二」比。

訊號（on_signal）和成本（Costs）直接用套件裡的，跟網站一樣：收盤後決定、隔天開盤換、
手續費 0.1425% × 6 折（最低 20 元）、賣出 ETF 證交稅 0.1%、每邊滑價 0.1%。

FinMind 的原始資料只在記憶體裡用，不存檔也不印出來（授權）；只寫摘要數字到
results/stress_2x.json 和 results/stress_2x.md。

用法（要 FINMIND_TOKEN）：python -m twswing.research.stress_2x
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from twswing.analysis.etf import EtfRule, on_signal
from twswing.data.adjust import adjustment_factors
from twswing.data.finmind import FinMindClient
from twswing.sim.engine import Costs

ROOT = Path(__file__).resolve().parents[3]
FETCH_START, FETCH_END = "2002-01-01", "2015-12-31"
SIM_END = "2014-12-31"  # 00631L 2014-10-31 上市；之後有真的正二
CAPITAL = 1_000_000.0
DRAG = 0.025  # 每年：正二的管理費等約 1% ＋ 多借的那一倍的融資成本約 1.5%
DRAG_SENS = (0.0, 0.015, 0.025, 0.04)
L2 = "2x"


def fetch(client: FinMindClient, dataset: str, sid: str, start=FETCH_START, end=FETCH_END) -> pd.DataFrame:
    df = client.fetch(dataset, data_id=sid, start_date=start, end_date=end)
    if not df.empty and "date" in df:
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date").reset_index(drop=True)
    return df


def prices(df: pd.DataFrame) -> pd.DataFrame:
    out = df[["date", "open", "close"]].copy()
    out = out[(out["close"] > 0) & (out["open"] > 0)]
    return out.drop_duplicates("date").set_index("date").astype(float)


def adjusted_0050(px: pd.DataFrame, div: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """含息還原（除息當天把配息加回去）：之後的報酬就是總報酬。"""
    info = {"dividend_events": 0, "dividend_years": []}
    if div is not None and not div.empty and {"before_price", "after_price"} <= set(div.columns):
        acts = div[["date", "before_price", "after_price"]].copy()
        acts = acts[(acts["before_price"] > 0) & (acts["after_price"] > 0)]
        acts = acts[acts["date"] >= px.index[0]]
        info = {"dividend_events": int(len(acts)),
                "dividend_years": sorted({int(d.year) for d in acts["date"]})}
    else:
        acts = pd.DataFrame(columns=["date", "before_price", "after_price"])
    f = adjustment_factors(pd.Series(px.index), acts)
    return px.mul(f, axis=0), info


def synth_2x(adj: pd.DataFrame, drag: float) -> pd.DataFrame:
    """每天收盤重新調成 2 倍：收盤 = 昨收 ×(1 + 2×0050 含息日報酬 − 每天的成本)；
    開盤 = 昨收 ×(1 + 2×0050 開盤跳空)（盤中曝險是昨收決定的）。"""
    c, o = adj["close"].to_numpy(), adj["open"].to_numpy()
    lc, lo = np.empty(len(c)), np.empty(len(c))
    lc[0] = lo[0] = 100.0
    d = drag / 252
    for i in range(1, len(c)):
        lo[i] = lc[i - 1] * (1 + 2 * (o[i] / c[i - 1] - 1))
        lc[i] = lc[i - 1] * (1 + 2 * (c[i] / c[i - 1] - 1) - d)
    return pd.DataFrame({"open": lo, "close": lc}, index=adj.index)


def simulate(targets: list[str], assets: dict[str, pd.DataFrame], costs: Costs) -> tuple[pd.Series, int]:
    """收盤後看 targets[i]，隔天開盤全部換過去。回傳每天收盤的資產和換手次數（不含第一次買進）。"""
    dates = next(iter(assets.values())).index
    cash, held, shares, switches = CAPITAL, "", 0.0, 0
    eq = np.empty(len(dates))
    eq[0] = cash
    rate = costs.commission_rate * costs.commission_discount
    for i in range(1, len(dates)):
        want = targets[i - 1]
        if want != held:
            if held:
                v = shares * assets[held]["open"].iat[i] * (1 - costs.slippage)
                cash += v - max(costs.min_commission, v * rate) - v * costs.etf_tax
                switches += 1
            price = assets[want]["open"].iat[i] * (1 + costs.slippage)
            value = cash / (1 + rate) if cash * rate / (1 + rate) >= costs.min_commission else cash - costs.min_commission
            shares, cash, held = value / price, 0.0, want
        eq[i] = cash + (shares * assets[held]["close"].iat[i] if held else 0.0)
    return pd.Series(eq, index=dates), switches


def drawdown(eq: pd.Series) -> dict:
    dd = eq / eq.cummax() - 1
    trough = dd.idxmin()
    peak = eq.loc[:trough].idxmax()
    rec = eq.loc[trough:][eq.loc[trough:] >= eq.loc[peak]]
    return {"pct": round(float(dd.min()) * 100, 1), "peak": peak.date().isoformat(),
            "trough": trough.date().isoformat(),
            "recovered": rec.index[0].date().isoformat() if len(rec) else None}


def metrics(eq: pd.Series, switches: int | None = None, on_days: float | None = None) -> dict:
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    out = {"cagr_pct": round(((eq.iat[-1] / eq.iat[0]) ** (1 / years) - 1) * 100, 1),
           "final_multiple": round(float(eq.iat[-1] / eq.iat[0]), 2),
           "max_drawdown": drawdown(eq)}
    for label, n in (("3m", 63), ("6m", 126), ("12m", 252)):
        r = eq / eq.shift(n) - 1
        end = r.idxmin()
        out[f"worst_{label}"] = {"pct": round(float(r.min()) * 100, 1), "end": end.date().isoformat()}
    crisis = eq.loc["2007-01-01":"2009-12-31"]
    out["crash_2008"] = drawdown(crisis)
    rec = eq.loc[crisis.index[0]:][eq.loc[crisis.index[0]:] >= eq.loc[out["crash_2008"]["peak"]]]
    out["crash_2008"]["recovered"] = rec.loc[out["crash_2008"]["trough"]:].index[0].date().isoformat() \
        if len(rec.loc[out["crash_2008"]["trough"]:]) else None
    if switches is not None:
        out["switches"] = switches
    if on_days is not None:
        out["days_in_2x_pct"] = round(on_days * 100, 1)
    return out


def main() -> int:
    token = os.environ.get("FINMIND_TOKEN")
    if not token:
        print("沒有 FINMIND_TOKEN", file=sys.stderr)
        return 1
    client = FinMindClient(token, backoff_402=(10, 30, 60, 120))
    raw_taiex = fetch(client, "TaiwanStockPrice", "TAIEX")
    raw_0050 = fetch(client, "TaiwanStockPrice", "0050")
    raw_div = fetch(client, "TaiwanStockDividendResult", "0050")
    raw_l2 = fetch(client, "TaiwanStockPrice", "00631L", start="2014-10-01")
    if raw_taiex.empty or raw_0050.empty:
        print(f"FinMind 沒給資料：TAIEX {len(raw_taiex)} 筆、0050 {len(raw_0050)} 筆", file=sys.stderr)
        return 1

    cfg = json.loads((ROOT / "config/strategy.json").read_text())["etf_rule"]
    rule = EtfRule(**cfg)
    costs = Costs()
    t = raw_taiex[raw_taiex["close"] > 0].drop_duplicates("date")
    taiex = t.set_index("date")["close"].astype(float)
    px0050 = prices(raw_0050)
    data_info = {"taiex_rows": len(taiex), "taiex_first": taiex.index[0].date().isoformat(),
                 "taiex_last": taiex.index[-1].date().isoformat(),
                 "p0050_rows": len(px0050), "p0050_first": px0050.index[0].date().isoformat(),
                 "p0050_last": px0050.index[-1].date().isoformat()}
    if px0050.index[0] > pd.Timestamp("2004-01-01") or taiex.index[0] > pd.Timestamp("2003-01-01"):
        print(f"FinMind 早期資料不足：{data_info}", file=sys.stderr)
        return 1

    adj_all, div_info = adjusted_0050(px0050, raw_div)
    data_info.update(div_info)
    sig_all = on_signal(rule, taiex)

    adj = adj_all.loc[:SIM_END]
    dates = adj.index.intersection(taiex.index)
    adj = adj.loc[dates]
    sig = sig_all.reindex(dates).fillna(False).astype(bool)
    on_targets = [L2 if s else "0050" for s in sig]
    # 規則第一個收盤訊號就決定進場標的；「拿正二的天數」從第二天（開始持有）算到最後
    on_frac = float(np.mean([t == L2 for t in on_targets[:-1]]))

    results: dict = {}
    for drag in DRAG_SENS:
        assets = {"0050": adj, L2: synth_2x(adj, drag)}
        rule_eq, rule_sw = simulate(on_targets, assets, costs)
        hold_eq, _ = simulate(["0050"] * len(dates), assets, costs)
        lev_eq, _ = simulate([L2] * len(dates), assets, costs)
        results[f"{drag:.3f}"] = {
            "rule": metrics(rule_eq, rule_sw, on_frac),
            "always_0050": metrics(hold_eq),
            "always_2x": metrics(lev_eq),
        }
        if drag == DRAG:
            sw = pd.Series(on_targets, index=dates)
            change = sw[sw != sw.shift()].iloc[1:]
            crisis_switches = [{"signal_close": d.date().isoformat(), "to": t}
                               for d, t in change.loc["2007-06-01":"2009-12-31"].items()]
            per_year = change.groupby(change.index.year).size()
    taiex_ref = metrics(taiex.loc[dates[0]:SIM_END])

    # 校準：00631L 上市後（2015 全年），模擬的正二和真的 00631L 收盤報酬比一比
    calib = None
    if not raw_l2.empty:
        real = prices(raw_l2)["close"].loc["2015-01-01":"2015-12-31"]
        syn = synth_2x(adj_all.loc["2014-12-31":"2015-12-31"], DRAG)["close"].reindex(real.index)
        rr, rs = real.pct_change().dropna(), syn.pct_change().dropna()
        both = pd.concat([rr, rs], axis=1).dropna()
        if len(both) > 100:
            calib = {"period": "2015", "days": len(both),
                     "real_00631L_return_pct": round(float((1 + both.iloc[:, 0]).prod() - 1) * 100, 1),
                     "synthetic_return_pct": round(float((1 + both.iloc[:, 1]).prod() - 1) * 100, 1),
                     "daily_corr": round(float(both.corr().iloc[0, 1]), 3),
                     "tracking_error_ann_pct": round(float((both.iloc[:, 0] - both.iloc[:, 1]).std()
                                                           * np.sqrt(252) * 100), 1)}

    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "period": {"start": dates[0].date().isoformat(), "end": dates[-1].date().isoformat()},
        "rule": cfg, "rule_text": rule.describe(),
        "assumptions": {
            "synthetic_2x": "每天 2×(0050 含息日報酬) − 每年 drag/252；開盤 = 昨收×(1+2×0050 開盤跳空)",
            "base_drag_per_year": DRAG,
            "drag_note": "1% 費用 + 1.5% 融資成本（基準）；另列 0%、1.5%、4% 敏感度",
            "dividends": "0050 用 TaiwanStockDividendResult 的除息前後參考價還原（配息再投入）",
            "execution": "收盤看訊號、隔天開盤全數換；手續費 0.1425%×6折(最低20)、賣出證交稅 0.1%、滑價每邊 0.1%",
            "not_modeled": "ETF 折溢價、正二的期貨轉倉／追蹤誤差、零股、漲跌停",
        },
        "data": data_info,
        "results": results[f"{DRAG:.3f}"],
        "sensitivity": {k: {s: {"cagr_pct": v[s]["cagr_pct"], "max_dd_pct": v[s]["max_drawdown"]["pct"],
                                "crash_2008_pct": v[s]["crash_2008"]["pct"]} for s in v}
                        for k, v in results.items()},
        "rule_switches_2007_2009": crisis_switches,
        "rule_switches_per_year": {int(k): int(v) for k, v in per_year.items()},
        "taiex_price_index": {"max_drawdown": taiex_ref["max_drawdown"], "crash_2008": taiex_ref["crash_2008"]},
        "calibration_vs_real_00631L": calib,
    }
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results/stress_2x.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    (ROOT / "results/stress_2x.md").write_text(render_md(out))
    print(render_md(out))
    return 0


def render_md(o: dict) -> str:
    r = o["results"]
    names = {"rule": "規則（正二/0050 切換）", "always_0050": "一直拿 0050", "always_2x": "一直拿模擬正二"}
    lines = [f"# 模擬正二壓力測試（{o['period']['start']} ~ {o['period']['end']}）", "",
             f"規則：{o['rule_text']}。模擬正二 = 每天 2×0050 含息報酬，每年扣 {o['assumptions']['base_drag_per_year']:.1%}"
             "（1% 費用 + 1.5% 融資）。收盤看訊號、隔天開盤換，成本同網站。", "",
             "| | 年化 | 最大跌幅 | 2008 高點→低點 | 最差 3 個月 | 最差 6 個月 | 最差 12 個月 | 換手 |",
             "|---|---|---|---|---|---|---|---|"]
    for k, label in names.items():
        m = r[k]
        c = m["crash_2008"]
        lines.append(f"| {label} | {m['cagr_pct']}% | {m['max_drawdown']['pct']}% | {c['pct']}%（{c['peak']}→{c['trough']}）"
                     f" | {m['worst_3m']['pct']}% | {m['worst_6m']['pct']}% | {m['worst_12m']['pct']}% | {m.get('switches', '-')} |")
    lines += ["", f"規則拿正二的天數：{r['rule']['days_in_2x_pct']}%。加權指數（不含息）2008：{o['taiex_price_index']['crash_2008']['pct']}%。",
              "", "## 費用假設敏感度（年化 / 最大跌幅 / 2008）", "",
              "| 每年 drag | 規則 | 一直 0050 | 一直正二 |", "|---|---|---|---|"]
    for k, v in o["sensitivity"].items():
        cell = lambda s: f"{v[s]['cagr_pct']}% / {v[s]['max_dd_pct']}% / {v[s]['crash_2008_pct']}%"  # noqa: E731
        lines.append(f"| {float(k):.1%} | {cell('rule')} | {cell('always_0050')} | {cell('always_2x')} |")
    lines += ["", "## 2007–2009 規則換手（訊號日收盤 → 隔天開盤換）", ""]
    lines += [f"- {s['signal_close']} → {'正二' if s['to'] == L2 else s['to']}" for s in o["rule_switches_2007_2009"]] or ["- 無"]
    cal = o["calibration_vs_real_00631L"]
    if cal:
        lines += ["", f"## 校準（{cal['period']}，真的 00631L vs 模擬）", "",
                  f"真的 {cal['real_00631L_return_pct']}%、模擬 {cal['synthetic_return_pct']}%；"
                  f"日報酬相關 {cal['daily_corr']}，年化追蹤誤差 {cal['tracking_error_ann_pct']}%。"]
    d = o["data"]
    lines += ["", f"資料：FinMind（只存摘要）。0050 從 {d['p0050_first']}；配息事件 {d['dividend_events']} 筆"
              f"（{', '.join(map(str, d['dividend_years']))}）。沒模擬：{o['assumptions']['not_modeled']}。", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
