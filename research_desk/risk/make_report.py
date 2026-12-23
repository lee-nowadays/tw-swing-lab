"""由 results_local.json 產生 REPORT.md 的表格（數字不手抄）。用法：python -I make_report.py results_local.json REPORT.md"""
import json, sys
o = json.load(open(sys.argv[1]))
B = o["bases"]; names = list(B)
L = []
A = L.append
def row(tag, r, flag=""):
    a, i, s, v = r["all"], r["is"], r["oos"], r["var_backtest"]
    return (f"| {tag} | {a['cagr']:.1f} | {a['mdd']:.1f} | {a['sharpe']:.2f} | {a['calmar']:.2f} | "
            f"{i['cagr']:.1f} / {i['mdd']:.0f} / {i['sharpe']:.2f} / {i['calmar']:.2f} | {s['cagr']:.1f} / {s['mdd']:.0f} / {s['sharpe']:.2f} / {s['calmar']:.2f} | "
            f"{r['cagr_cost2x']:.1f} | {r['trades_per_year']:.1f} | {r['avg_exposure_pct']:.0f} | {r['var95_1d_expost_pct']:.2f} | "
            f"{v['rate_pct']:.1f}% (p={v['p_value']:.3f}) | {r['worst_month_pct']:.1f} | {r.get('fires', 0)} / {r.get('days_limited_pct', 0):.0f}% | {flag} |")
HDR = ("| {} | 年化% | 最大跌幅% | Sharpe | Calmar | IS 年化/跌幅/Sharpe/Calmar | OOS 年化/跌幅/Sharpe/Calmar | 成本×2 年化% | 交易/年 | 平均曝險% | 事後95%單日VaR% | 事前VaR被跌破比例（Kupiec p） | 最差月% | 觸發次數/受限天數 | 有幫助 |\n"
       "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
A("## 表 1　基礎部位（沒有任何風控規則，本模擬器重算）\n")
A(HDR.format("基礎部位"))
for b in names:
    A(row(f"{b}（{B[b]['start']}～{B[b]['end']}）", B[b], "—"))
A("\n和共用引擎 `engine.evaluate` 對照（年化% / 最大跌幅% / Sharpe）：\n")
A("| 基礎部位 | 共用引擎 | 本模擬器 |\n|---|---|---|")
for b, v in o["engine_check"].items():
    A(f"| {b} | {v['engine']['cagr']} / {v['engine']['mdd']} / {v['engine']['sharpe']} | {v['this']['cagr']} / {v['this']['mdd']} / {v['this']['sharpe']} |")
A("\n## 表 2　判定彙總（主參數；鄰近參數只看穩不穩）\n")
A("| 規則 | 主參數 | 有幫助的部位（主參數） | 台/美 | 整體判定（≥4 個且台美各 ≥1） | 三個參數都過的部位 |\n|---|---|---|---|---|---|")
for r, s in o["summary"].items():
    A(f"| {r} | {s['main_cell']} | {'、'.join(s['helps_on']) or '無'} | {s['tw']} / {s['us']} | {'**過**' if s['overall_helps'] else '不過'} | {'、'.join(s['robust_on']) or '無'} |")
A("\n## 表 3　每條規則 × 每個部位（主參數）\n")
for r, cells in o["overlays"].items():
    mc = o["summary"][r]["main_cell"]
    A(f"\n### {r}（{mc}）\n")
    A(HDR.format("部位"))
    for b in names:
        x = cells[mc]["bases"][b]
        A(row(b, x, "是" if x["helps"] else "否"))
A("\n## 表 4　鄰近參數全部格子（全期 年化% / 最大跌幅% / Sharpe / Calmar；★＝照判定標準有幫助）\n")
A("| 規則 | 參數 | " + " | ".join(names) + " |\n|---|---|" + "---|" * len(names))
for r, cells in o["overlays"].items():
    for c, v in cells.items():
        A(f"| {r} | {c}{'（主）' if v['main'] else ''} | " + " | ".join(
            f"{x['all']['cagr']:.1f} / {x['all']['mdd']:.0f} / {x['all']['sharpe']:.2f} / {x['all']['calmar']:.2f}{' ★' if x['helps'] else ''}"
            for x in (v["bases"][b] for b in names)) + " |")
A("\n## 表 5　EWMA（λ=0.94）常態 VaR 模型本身的回測（單一標的，收盤對收盤，期望被跌破 5%）\n")
A("| 標的 | 天數 | 跌破次數 | 比例 | Kupiec LR | p 值 |\n|---|---|---|---|---|---|")
for a, v in o["asset_var_model"].items():
    A(f"| {a} | {v['n']} | {v['breaches']} | {v['rate_pct']}% | {v['LR']} | {v['p_value']} |")
A("\n## 表 6　事後加的檢查（不在事前規格、不算進判定）：R04 的年度重設改在別的月底\n")
A("全期 年化% / 最大跌幅%；★＝照同一判定標準有幫助。主規格是 12 月。\n")
A("| 重設月份 | " + " | ".join(names) + " | 過的部位數 |\n|---|" + "---|" * (len(names) + 1))
for m, rw in o["posthoc_R04_reset_month"].items():
    A(f"| {m} 月{'（主）' if m == '12' else ''} | " + " | ".join(f"{rw[b]['cagr']:.1f} / {rw[b]['mdd']:.0f}{' ★' if rw[b]['helps'] else ''}" for b in names)
      + f" | {sum(rw[b]['helps'] for b in names)} |")
lk = o["lookahead"]
A("\n## 前視檢查結果\n")
for mk, v in lk.items():
    A(f"- {mk}：資料砍到 {v['truncate_at']} 重算，比對 {v['runs_compared']} 組「規則×參數×部位」，截斷日之前每天的 m 和日報酬最大差異＝{v['max_abs_diff_m_or_ret']}。")
head = open("REPORT.md").read().split("\n## 表 1")[0]
open(sys.argv[2], "w").write(head + "\n" + "\n".join(L) + "\n")
