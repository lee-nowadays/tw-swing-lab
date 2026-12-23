"""從 results_local.json 產生 REPORT.md 的表格區塊和 CELLS.md（所有格子）。用法：python make_report.py <資料夾>"""
import json
import sys
from pathlib import Path

D = Path(sys.argv[1])
R = json.loads((D / "results_local.json").read_text())
S, B = R["strategies"], R["baselines"]


def g(m, k, f="cagr"):
    return m[k][f] if m.get(k) else None


def row(name, m, note=""):
    fr = m.get("risk_fires") or {}
    tb = m.get("tbill") or {}
    return (f"| {name} | {g(m,'all')} / {g(m,'all','mdd')} / {g(m,'all','sharpe')} | {g(m,'is')} | {g(m,'oos')} | "
            f"{m.get('cagr_cost2x','')} | {m.get('trades_per_year', m.get('changes_per_year',''))} | {m.get('time_in_market','100' if 'changes_per_year' in m else '')} | "
            f"{m['var95_1d']} / {m.get('var95_1d_in_market','') or ''} | {m['worst_month']} | {m.get('avg_gross_when_in','')} | {m.get('ret_on_gross','')} | "
            f"{tb.get('all','—')} | {fr.get('day','')}/{fr.get('month','')}/{fr.get('gross','')}/{fr.get('hedge','')} | {note} |")


H = ("| 策略 | 全期 年化/最大跌幅/Sharpe | IS 年化 | OOS 年化 | 成本×2 年化 | 交易/年 | 在場% | VaR95 單日（全部日/在場日）| 最差月 | 平均總曝險% | 報酬/總曝險% | 同期國庫券 | 風控觸發 日/月/曝險/避險帶 | 備註 |\n"
     "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
out = ["### 基準（同一套資料重算）", "", H]
for k, m in B.items():
    out.append(row(k, m))
out += ["", "### 各策略主要版（參數在 SPEC.md 事先固定）", "", H]
P = [("MM01 正二再平衡流量反轉（0050，收盤進→隔天開盤出）散戶成本", S["MM01"]["primary"]["散戶ETF"], "同一根K線"),
     ("MM01 同上，交易台期貨成本", S["MM01"]["primary"]["交易台期貨"], "同一根K線"),
     ("MM01 引擎約定版（隔天開盤進→收盤出）期貨成本", S["MM01"]["engine_convention"]["交易台期貨"], ""),
     ("MM01 散戶版（只做跌後買）散戶成本", S["MM01"]["retail_long_only"]["散戶ETF"], "同一根K線"),
     ("MM02 QQQ（NDX ±2%）美股成本", S["MM02_QQQ"]["primary"]["美股ETF"], "同一根K線；2010-03 起"),
     ("MM02 QQQ 期貨成本", S["MM02_QQQ"]["primary"]["交易台期貨"], "同一根K線"),
     ("MM02 SOXX（±3%）美股成本", S["MM02_SOXX"]["primary"]["美股ETF"], "同一根K線；2010-04 起"),
     ("MM02 SOXX 期貨成本", S["MM02_SOXX"]["primary"]["交易台期貨"], "同一根K線")]
for k, m in S["MM03"]["primary"].items():
    P.append((f"MM03 {k}（帶寬 5%）", m, "市場中立"))
P += [("MM04 正二折溢價代理（z>2，隔天開盤→收盤）", S["MM04_TW"]["primary"], "市場中立"),
      ("MM04 TQQQ 對 3×QQQ", S["MM04_US"]["primary"], "市場中立；2010-06 起"),
      ("MM05 0050 只抱隔夜（期貨成本）", S["MM05"]["primary"]["0050"], "同一根K線；ETF 價配期貨成本"),
      ("MM05 QQQ 只抱隔夜（期貨成本，空手不計息）", S["MM05"]["primary"]["QQQ"], "同一根K線"),
      ("MM06 0050 除息：多 0050／空 00631L，D-1 開盤→D 收盤", S["MM06"]["primary"], "21 次事件；總曝險上限把 100/50 縮成 67/33"),
      ("MM07 月底股債再平衡（最後 5 天，SPY/TLT）", S["MM07"]["primary"], "市場中立；2002-09 起"),
      ("MM08 近似替代品配對（5 對，60 日、z 2）", S["MM08"]["primary"], "市場中立；2003-06 起"),
      ("MM09 類股籃子 vs SPY（z 2、持有 5 天）", S["MM09"]["primary"], "市場中立；2001 起"),
      ("MM10 TSM ADR ±3% → 0050 開盤反向、收盤出（散戶成本）", S["MM10"]["primary"]["散戶ETF"], ""),
      ("MM10 同上，期貨成本", S["MM10"]["primary"]["交易台期貨"], "")]
for n, m, note in P:
    out.append(row(n, m, note))
(D / "_tables.md").write_text("\n".join(out) + "\n")  # 貼進 REPORT.md 的結果表

# ---------- CELLS.md ----------
c = ["# 所有格子的結果（本機，自動產生自 results_local.json）", "",
     "欄位：年化%／最大跌幅%／Sharpe｜IS 年化｜OOS 年化｜成本×2 年化｜交易/年｜在場%｜風控觸發（日/月）。美股格子的年化含空手時的國庫券利息，最後一欄列同期國庫券。", ""]


def cells(title, lst, keys):
    c.append(f"## {title}\n")
    c.append("| " + " | ".join(keys) + " | 年化/跌幅/Sharpe | IS | OOS | 成本×2 | 交易/年 | 在場% | 風控 日/月 | 國庫券 |")
    c.append("|" + "---|" * (len(keys) + 8))
    for x in lst:
        f = x.get("fires") or {}
        c.append("| " + " | ".join(str(x.get(k, "")) for k in keys) +
                 f" | {x['cagr']}/{x['mdd']}/{x['sharpe']} | {x['is']} | {x['oos']} | {x['cost2x']} | {x['tpy']} | {x['tim']} | {f.get('day','')}/{f.get('month','')} | {x.get('tbill','—')} |")
    c.append("")


cells("MM01 正二再平衡流量（0050）", S["MM01"]["cells"], ["th", "side", "variant", "cost"])
cells("MM02 QQQ", S["MM02_QQQ"]["cells"], ["th", "side", "variant", "cost"])
cells("MM02 SOXX", S["MM02_SOXX"]["cells"], ["th", "side", "variant", "cost"])
cells("MM03 波動耗損收割（含 MM03b）", S["MM03"]["cells"], ["pair", "band", "gross", "rog"])
cells("MM04 台股：00631L 對 2×加權", S["MM04_TW"]["cells"], ["z", "hold", "entry", "n_sig", "rog"])
cells("MM04 台股：訊號多延一天（偷看檢查）", S["MM04_TW"]["lag1_cells"], ["z", "hold", "entry", "n_sig", "rog"])
cells("MM04 美股：TQQQ 對 3×QQQ", S["MM04_US"]["cells"], ["z", "hold", "entry", "n_sig", "rog"])
cells("MM05 隔夜／盤中（空手不計息）", S["MM05"]["cells"], ["sym", "seg", "cost"])
cells("MM06 0050 除息", S["MM06"]["cells"], ["entry", "exit", "hedged", "n", "每次均%", "勝率%", "t"])
cells("MM07 月底股債再平衡", S["MM07"]["cells"], ["th", "window", "quarter_only", "legs", "n_trades", "rog"])
cells("MM08 配對（5 對合併）", S["MM08"]["cells"], ["L", "z", "gross", "rog", "z_stops"])
cells("MM08 各配對單獨（60 日、z 2，各 50%）", [{"pair": k, **v} for k, v in S["MM08"]["per_pair"].items()], ["pair", "rog", "z_stops"])
cells("MM09 類股籃子 vs SPY", S["MM09"]["cells"], ["z", "hold", "rog"])
cells("MM10 ADR 隔夜訊號 → 0050 盤中", S["MM10"]["cells"], ["src", "th", "mode", "cost"])
c.append("## MM06 每次除息事件（原始價）\n")
c.append("| 除息日 | 殖利率% | 開盤對參考價% | 收盤對參考價% | 加權當日% | 幾天填息 |\n|---|---|---|---|---|---|")
for e in S["MM06"]["events"]:
    c.append(f"| {e['date']} | {e['yield%']} | {e['open_vs_ref%']} | {e['close_vs_ref%']} | {e['taiex_day%']} | {e['fill_days']} |")
(D / "CELLS.md").write_text("\n".join(c) + "\n")
print("ok")
