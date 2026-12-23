"""把 results_local.json（和 results_actions.json，如果有）印成 REPORT.md 用的 Markdown 表。
用法：python -I research_desk/prop/report_tables.py research_desk/prop
"""
import json
import sys
from pathlib import Path

D = Path(sys.argv[1])


def f(x, nd=1):
    return "—" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def row(k, v):
    a, i, o = v["all"], v["is"] or {}, v["oos"] or {}
    rf = v.get("risk_fired", {})
    rk = "/".join(str(rf.get(x, 0)) for x in ("R4_stop", "R5_maxhold", "R6_daily", "R7_month", "R8_drawdown"))
    return (f"| {k} | {a['cagr']} | {a['mdd']} | {a['sharpe']} | {i.get('cagr')} / {i.get('sharpe')} | "
            f"{o.get('cagr')} / {o.get('sharpe')} | {f(v.get('cagr_cost2x'))} | {f(v.get('cagr_desk_cost'))} | "
            f"{f(v.get('cagr_no_risk_limits'))} | {v['entries_per_year']} | {v['time_in_market_pct']} | "
            f"{f(v.get('var95_1d_pct'), 2)} | {v['worst_month_pct']} | {rk} |")


HEAD = ("| 策略 | 年化% | 最大跌幅% | Sharpe | IS 年化/Sharpe | OOS 年化/Sharpe | 成本×2 | 自營商成本 | 不套風控 | "
        "進場/年 | 在場% | VaR95% | 最差月% | 風控 R4/R5/R6/R7/R8 |\n|" + "---|" * 14)

for fn in ("results_local.json", "results_actions.json"):
    p = D / fn
    if not p.exists():
        print(f"\n（{fn} 還沒有）")
        continue
    d = json.loads(p.read_text())
    print(f"\n### {fn}\n")
    print(HEAD)
    for k, v in d["results"].items():
        if "all" in v and v["all"]:
            print(row(k, v))
    if d.get("neighbours"):
        print("\n鄰近參數（只跑主成本、套風控）：\n")
        print("| 格子 | 年化% | 最大跌幅% | Sharpe | IS 年化 | OOS 年化 | 進場/年 | 在場% |\n|---|---|---|---|---|---|---|---|")
        for k, v in d["neighbours"].items():
            print(f"| {k} | {v['all']['cagr']} | {v['all']['mdd']} | {v['all']['sharpe']} | {v['is']['cagr']} | "
                  f"{v['oos']['cagr']} | {v['entries_per_year']} | {v['time_in_market_pct']} |")
    if d.get("diagnostics"):
        print("\n診斷：\n")
        for k, v in d["diagnostics"].items():
            print(f"- {k}：{json.dumps(v, ensure_ascii=False)}")
    if d.get("info"):
        print("\n事件數：", json.dumps(d["info"], ensure_ascii=False))
