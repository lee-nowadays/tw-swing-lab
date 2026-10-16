"""把回測結果輸出成單一 HTML 檔（不依賴外部資源，離線可開）。"""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

import pandas as pd


def _clean(obj):
    if isinstance(obj, float):
        return None if math.isnan(obj) or math.isinf(obj) else round(obj, 6)
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if hasattr(obj, "item"):  # numpy 純量
        return _clean(obj.item())
    return obj


def period_returns(equity: pd.Series, chars: int) -> dict[str, float]:
    """依日期字串前 chars 個字分組（4 = 年、7 = 月），回傳各期報酬。"""
    out, prev = {}, equity.iloc[0]
    for period, s in equity.groupby(equity.index.str[:chars]):
        out[period] = s.iloc[-1] / prev - 1
        prev = s.iloc[-1]
    return out


def yearly_returns(equity: pd.Series) -> dict[str, float]:
    return period_returns(equity, 4)


def write_report(path: str | Path, payload: dict) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(_clean(payload), ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.replace("/*__DATA__*/null", data).replace("__TITLE__", payload["meta"]["title"])
    path.write_text(html, encoding="utf-8")
    return path


STRATEGY_COLORS = ("var(--s1)", "var(--s2)", "var(--s3)")
BENCHMARK_COLORS = {"0050": "var(--bench)", "00631L": "var(--s4)"}


def build_payload(
    title: str,
    period: dict,
    params: dict,
    results: dict,          # key -> (name, BacktestResult, metrics, criteria 或 None)
    benchmarks: list,       # [(key, name, equity, metrics)]
    sensitivity: dict | None,
) -> dict:
    from twswing.backtest.metrics import drawdown

    if len(results) > len(STRATEGY_COLORS):
        raise ValueError(f"一份報告最多 {len(STRATEGY_COLORS)} 個策略，顏色才分得清楚")
    series, metrics, criteria, yearly, monthly, trades, open_positions = [], [], {}, {}, {}, [], []
    for color, (key, (name, res, m, crit)) in zip(STRATEGY_COLORS, results.items()):
        series.append({"key": key, "name": f"{key} {name}", "color": color, "dates": list(res.equity.index),
                       "equity": list(res.equity), "drawdown": list(drawdown(res.equity))})
        metrics.append({"key": key, "name": f"{key} {name}", **m,
                        "exit_reasons": res.trades["exit_reason"].value_counts().to_dict()})
        if crit is not None:
            criteria[key] = [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in crit]
        yearly[key] = yearly_returns(res.equity)
        monthly[key] = period_returns(res.equity, 7)
        trades += res.trades.assign(strategy=key).to_dict("records")
        open_positions += res.open_positions.assign(strategy=key).to_dict("records")

    for key, name, b_eq, b_m in benchmarks:
        series.append({"key": key, "name": name, "color": BENCHMARK_COLORS.get(key, "var(--bench)"),
                       "dates": list(b_eq.index), "equity": list(b_eq), "drawdown": list(drawdown(b_eq))})
        metrics.append({"key": key, "name": name, **b_m})
        yearly[key] = yearly_returns(b_eq)
        monthly[key] = period_returns(b_eq, 7)

    return {
        "meta": {"title": title, "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), **period},
        "params": params,
        "series": series,
        "metrics": metrics,
        "criteria": criteria,
        "yearly": yearly,
        "monthly": monthly,
        "sensitivity": sensitivity,
        "trades": trades,
        "open_positions": open_positions,
    }


TEMPLATE = r"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root {
  color-scheme: light;
  --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e; --muted: #898781;
  --grid: #e1e0d9; --axis: #c3c2b7; --border: rgba(11,11,11,0.10);
  --s1: #2a78d6; --s2: #eb6834; --s3: #1baf7a; --s4: #eda100; --bench: #898781;
  --good: #0ca30c; --good-text: #006300; --critical: #d03b3b;
  --div-neg-2: #e34948; --div-neg-1: #f3b5b4; --div-mid: #f0efec; --div-pos-1: #9ec5f4; --div-pos-2: #2a78d6;
}
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) {
    color-scheme: dark;
    --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
    --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);
    --s1: #3987e5; --s2: #d95926; --s3: #199e70; --s4: #c98500; --bench: #898781;
    --good-text: #0ca30c;
    --div-neg-2: #e66767; --div-neg-1: #6b3433; --div-mid: #383835; --div-pos-1: #1c4a80; --div-pos-2: #3987e5;
  }
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
  --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);
  --s1: #3987e5; --s2: #d95926; --s3: #199e70; --s4: #c98500; --bench: #898781;
  --good-text: #0ca30c;
  --div-neg-2: #e66767; --div-neg-1: #6b3433; --div-mid: #383835; --div-pos-1: #1c4a80; --div-pos-2: #3987e5;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 15px/1.55 system-ui, -apple-system, "Segoe UI", "Microsoft JhengHei", "PingFang TC", sans-serif; }
main { max-width: 1120px; margin: 0 auto; padding: 32px 16px 64px; }
h1 { font-size: 26px; margin: 0 0 4px; font-weight: 650; }
h2 { font-size: 18px; margin: 40px 0 4px; font-weight: 600; }
.sub { color: var(--ink-2); margin: 0 0 12px; }
.small { font-size: 13px; color: var(--muted); }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
.grid3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
.params { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 13px; color: var(--ink-2); margin-top: 10px; }
.verdict { font-weight: 600; margin: 0 0 8px; display: flex; align-items: center; gap: 8px; }
.key { display: inline-block; width: 14px; height: 3px; border-radius: 2px; vertical-align: middle; }
.crit { display: flex; gap: 8px; align-items: baseline; font-size: 14px; padding: 3px 0; }
.icon { width: 18px; flex: none; font-weight: 700; text-align: center; }
.pass .icon { color: var(--good); } .fail .icon { color: var(--critical); }
.crit .detail { margin-left: auto; color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }
.chart { position: relative; }
.chart svg { display: block; width: 100%; overflow: visible; }
.legend { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 13px; color: var(--ink-2); margin-bottom: 8px; }
.tooltip { position: absolute; pointer-events: none; background: var(--surface); border: 1px solid var(--border);
  border-radius: 8px; padding: 8px 10px; font-size: 13px; box-shadow: 0 4px 16px rgba(0,0,0,.12); display: none;
  min-width: 170px; z-index: 2; }
.tooltip .date { color: var(--muted); margin-bottom: 4px; }
.tooltip .row { display: flex; align-items: center; gap: 8px; }
.tooltip .val { font-weight: 600; margin-left: auto; font-variant-numeric: tabular-nums; }
.tooltip .lbl { color: var(--ink-2); }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { padding: 7px 10px; text-align: right; border-bottom: 1px solid var(--grid); white-space: nowrap;
  font-variant-numeric: tabular-nums; }
th { color: var(--ink-2); font-weight: 600; font-size: 13px; }
th:first-child, td:first-child { text-align: left; }
td.neg { color: var(--critical); } td.pos { color: var(--good-text); }
th.txt, td.txt { text-align: left; }
.heatmaps { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 12px; }
.heat { border-collapse: separate; border-spacing: 2px; }
.heat td { text-align: center; border: none; border-radius: 4px; padding: 8px 4px; font-size: 13px; }
.heat th { border: none; padding: 4px; text-align: center; }
.heat td.cur { outline: 2px solid var(--ink); outline-offset: -2px; }
.scale { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--ink-2); margin-top: 8px; flex-wrap: wrap; }
.scale span.sw { width: 22px; height: 12px; border-radius: 3px; display: inline-block; }
.trades { max-height: 520px; overflow: auto; }
.trades th { position: sticky; top: 0; background: var(--surface); }
select { font: inherit; padding: 4px 8px; border-radius: 6px; border: 1px solid var(--axis); background: var(--surface); color: var(--ink); }
.toolbar { display: flex; gap: 12px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
.note { font-size: 13px; color: var(--ink-2); margin-top: 8px; }
</style>
</head>
<body>
<main>
  <h1 id="title"></h1>
  <p class="sub" id="subtitle"></p>
  <div class="params" id="params"></div>

  <h2>合格門檻</h2>
  <p class="sub">扣除所有成本後，三項須全部通過才算合格（見 docs/SPEC.md）。</p>
  <div class="grid3" id="criteria"></div>

  <h2>資產曲線</h2>
  <p class="sub">每個策略各自從 50 萬開始，灰線為 0050 買進持有（含息）。</p>
  <div class="card"><div class="legend" id="legend-eq"></div><div class="chart" id="chart-eq"></div></div>

  <h2>回撤</h2>
  <p class="sub">距離前高的跌幅。</p>
  <div class="card"><div class="legend" id="legend-dd"></div><div class="chart" id="chart-dd"></div></div>

  <h2>績效指標</h2>
  <div class="card table-wrap"><table id="metrics"></table></div>

  <h2>年度報酬</h2>
  <div class="card table-wrap"><table id="yearly"></table></div>

  <h2>月度報酬</h2>
  <div class="card">
    <div class="toolbar"><label>對象 <select id="month-filter"></select></label></div>
    <div class="table-wrap"><table id="monthly"></table></div>
  </div>

  <section id="sens-section">
    <h2>參數敏感度</h2>
    <p class="sub" id="sens-sub"></p>
    <div class="heatmaps" id="heatmaps"></div>
    <div class="scale" id="heat-scale"></div>
  </section>

  <h2>期末未平倉</h2>
  <p class="sub">回測結束時仍持有的部位，以最後收盤價評價，未計入交易統計。</p>
  <div class="card table-wrap"><table id="open-positions"></table></div>

  <h2>交易明細</h2>
  <div class="card">
    <div class="toolbar"><label>策略 <select id="trade-filter"></select></label><span class="small" id="trade-count"></span></div>
    <div class="table-wrap trades"><table id="trades"></table></div>
  </div>
</main>

<script>
const DATA = /*__DATA__*/null;
const COLORS = Object.fromEntries(DATA.series.map(s => [s.key, s.color]));
const pct = (v, d = 1) => v == null ? "—" : (v * 100).toFixed(d) + "%";
const num = (v, d = 2) => v == null ? "—" : v.toFixed(d);
const money = v => v == null ? "—" : Math.round(v).toLocaleString("zh-TW");
const el = (tag, attrs = {}, text) => { const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text != null) e.textContent = text; return e; };
const svgEl = (tag, attrs = {}) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };

// ---------- 標題 ----------
const M = DATA.meta;
document.getElementById("title").textContent = M.title;
document.getElementById("subtitle").textContent = `${M.label}：${M.start} – ${M.end}　·　產生於 ${M.generated_at}`;
const params = document.getElementById("params");
for (const [k, v] of Object.entries(DATA.params)) params.append(el("span", {}, `${k}：${v}`));

// ---------- 合格門檻 ----------
const crit = document.getElementById("criteria");
for (const s of DATA.series.filter(s => DATA.criteria[s.key])) {
  const list = DATA.criteria[s.key];
  const ok = list.every(c => c.passed);
  const card = el("div", { class: "card" });
  const head = el("p", { class: "verdict" });
  const key = el("span", { class: "key" }); key.style.background = COLORS[s.key];
  head.append(key, document.createTextNode(`${s.name}：${ok ? "通過" : "未通過"}`));
  card.append(head);
  for (const c of list) {
    const row = el("div", { class: "crit " + (c.passed ? "pass" : "fail") });
    row.append(el("span", { class: "icon", "aria-hidden": "true" }, c.passed ? "✓" : "✗"),
               el("span", {}, (c.passed ? "通過　" : "未通過　") + c.name),
               el("span", { class: "detail" }, c.detail));
    card.append(row);
  }
  crit.append(card);
}

// ---------- 折線圖 ----------
function legend(id, series) {
  const box = document.getElementById(id);
  for (const s of series) {
    const item = el("span");
    const key = el("span", { class: "key" }); key.style.background = COLORS[s.key];
    item.append(key, document.createTextNode(" " + s.name));
    box.append(item);
  }
}

function niceTicks(min, max, count = 5) {
  const span = max - min || 1;
  const step0 = span / count, mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= step0);
  const ticks = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) ticks.push(+v.toFixed(10));
  return ticks;
}

function lineChart(id, series, field, yFmt, tickFmt) {
  const box = document.getElementById(id);
  const tip = el("div", { class: "tooltip" });
  box.append(tip);
  const dates = series[0].dates;
  const draw = () => {
    box.querySelectorAll("svg").forEach(n => n.remove());
    const W = box.clientWidth, H = Math.max(260, Math.min(380, W * 0.45));
    const pad = { l: 56, r: 110, t: 10, b: 28 };
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    let lo = Infinity, hi = -Infinity;
    for (const s of series) for (const v of s[field]) if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    const ticks = niceTicks(lo, hi);
    lo = Math.min(lo, ticks[0]); hi = Math.max(hi, ticks[ticks.length - 1]);
    const x = i => pad.l + (i / (dates.length - 1)) * iw;
    const y = v => pad.t + (1 - (v - lo) / (hi - lo || 1)) * ih;
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img" });
    for (const t of ticks) {
      svg.append(svgEl("line", { x1: pad.l, x2: pad.l + iw, y1: y(t), y2: y(t), stroke: "var(--grid)", "stroke-width": 1 }));
      const lab = svgEl("text", { x: pad.l - 8, y: y(t) + 4, "text-anchor": "end", "font-size": 12, fill: "var(--muted)" });
      lab.textContent = tickFmt(t); svg.append(lab);
    }
    let lastYear = null;
    const yearStep = Math.max(1, Math.ceil((+dates[dates.length - 1].slice(0, 4) - +dates[0].slice(0, 4) + 1) / (iw / 60)));
    dates.forEach((d, i) => {
      const yr = d.slice(0, 4);
      if (yr !== lastYear) {
        lastYear = yr;
        if ((+yr - +dates[0].slice(0, 4)) % yearStep) return;
        const lab = svgEl("text", { x: x(i), y: H - 8, "text-anchor": "middle", "font-size": 12, fill: "var(--muted)" });
        lab.textContent = yr; svg.append(lab);
      }
    });
    svg.append(svgEl("line", { x1: pad.l, x2: pad.l + iw, y1: pad.t + ih, y2: pad.t + ih, stroke: "var(--axis)", "stroke-width": 1 }));
    // 0050 畫在最底層
    const ordered = [...series].sort((a, b) => (a.key === "0050" ? -1 : 0) - (b.key === "0050" ? -1 : 0));
    const ends = [];
    for (const s of ordered) {
      const d = s[field].map((v, i) => (v == null ? null : `${x(i).toFixed(1)},${y(v).toFixed(1)}`)).filter(Boolean);
      svg.append(svgEl("polyline", { points: d.join(" "), fill: "none", stroke: COLORS[s.key], "stroke-width": 2,
        "stroke-linejoin": "round", "stroke-linecap": "round" }));
      const last = s[field][s[field].length - 1];
      ends.push({ s, y: y(last), v: last });
    }
    // 末端標籤：依位置排序後拉開，加上引導線
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) ends[i].ly = Math.max(ends[i].y, (ends[i - 1].ly ?? ends[i - 1].y) + 16);
    ends[0].ly = ends[0].y;
    for (const e of ends) {
      const xe = pad.l + iw;
      svg.append(svgEl("circle", { cx: xe, cy: e.y, r: 4, fill: COLORS[e.s.key], stroke: "var(--surface)", "stroke-width": 2 }));
      if (Math.abs(e.ly - e.y) > 1) svg.append(svgEl("line", { x1: xe + 5, y1: e.y, x2: xe + 12, y2: e.ly, stroke: "var(--axis)" }));
      const lab = svgEl("text", { x: xe + 14, y: e.ly + 4, "font-size": 12, fill: "var(--ink-2)" });
      lab.textContent = `${e.s.key} ${yFmt(e.v)}`; svg.append(lab);
    }
    const cross = svgEl("line", { y1: pad.t, y2: pad.t + ih, stroke: "var(--muted)", "stroke-width": 1, visibility: "hidden" });
    svg.append(cross);
    const hit = svgEl("rect", { x: pad.l, y: pad.t, width: iw, height: ih, fill: "transparent", tabindex: 0 });
    svg.append(hit);
    const show = i => {
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      tip.replaceChildren(el("div", { class: "date" }, dates[i]));
      for (const s of [...series].sort((a, b) => (b[field][i] ?? -1e18) - (a[field][i] ?? -1e18))) {
        const row = el("div", { class: "row" });
        const k = el("span", { class: "key" }); k.style.background = COLORS[s.key];
        row.append(k, el("span", { class: "lbl" }, s.name), el("span", { class: "val" }, yFmt(s[field][i])));
        tip.append(row);
      }
      tip.style.display = "block";
      const left = x(i) + 14 + tip.offsetWidth > W ? x(i) - tip.offsetWidth - 14 : x(i) + 14;
      tip.style.left = left + "px"; tip.style.top = pad.t + "px";
    };
    const hide = () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); };
    hit.addEventListener("pointermove", ev => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * (W / r.width);
      show(Math.max(0, Math.min(dates.length - 1, Math.round((px - pad.l) / iw * (dates.length - 1)))));
    });
    hit.addEventListener("pointerleave", hide);
    let kbd = dates.length - 1;
    hit.addEventListener("focus", () => show(kbd));
    hit.addEventListener("blur", hide);
    hit.addEventListener("keydown", ev => {
      if (ev.key === "ArrowLeft") kbd = Math.max(0, kbd - 5); else if (ev.key === "ArrowRight") kbd = Math.min(dates.length - 1, kbd + 5); else return;
      ev.preventDefault(); show(kbd);
    });
    box.append(svg);
  };
  draw();
  let t; new ResizeObserver(() => { clearTimeout(t); t = setTimeout(draw, 100); }).observe(box);
}

legend("legend-eq", DATA.series); legend("legend-dd", DATA.series);
lineChart("chart-eq", DATA.series, "equity", money, v => v >= 1e6 ? (v / 1e6).toFixed(1) + "M" : Math.round(v / 1e3) + "K");
lineChart("chart-dd", DATA.series, "drawdown", v => pct(v), v => Math.round(v * 100) + "%");

// ---------- 績效表 ----------
const rows = [
  ["總報酬", "total_return", v => pct(v)], ["年化報酬", "cagr", v => pct(v)], ["最大回撤", "max_drawdown", v => pct(v)],
  ["年化報酬 ÷ 最大回撤", "return_over_drawdown", v => num(v)], ["交易次數", "trades", v => v == null ? "—" : v],
  ["勝率", "win_rate", v => pct(v)], ["平均每筆報酬", "avg_return", v => pct(v, 2)], ["平均獲利", "avg_win", v => pct(v, 2)],
  ["平均虧損", "avg_loss", v => pct(v, 2)], ["獲利因子", "profit_factor", v => num(v)], ["平均持有天數", "avg_holding_days", v => num(v, 1)],
];
const mt = document.getElementById("metrics");
const hr = el("tr"); hr.append(el("th", {}, "指標")); DATA.metrics.forEach(m => hr.append(el("th", {}, m.name))); mt.append(hr);
for (const [label, key, f] of rows) {
  const tr = el("tr"); tr.append(el("td", {}, label));
  DATA.metrics.forEach(m => tr.append(el("td", {}, f(m[key])))); mt.append(tr);
}
const reasons = [...new Set(DATA.metrics.flatMap(m => Object.keys(m.exit_reasons || {})))];
for (const r of reasons) {
  const tr = el("tr"); tr.append(el("td", {}, "出場：" + r));
  DATA.metrics.forEach(m => tr.append(el("td", {}, m.exit_reasons ? (m.exit_reasons[r] ?? 0) : "—"))); mt.append(tr);
}

// ---------- 年度報酬 ----------
const yt = document.getElementById("yearly");
const years = Object.keys(DATA.yearly["0050"]);
const yh = el("tr"); yh.append(el("th", {}, "年度")); DATA.series.forEach(s => yh.append(el("th", {}, s.name))); yt.append(yh);
for (const yr of years) {
  const tr = el("tr"); tr.append(el("td", {}, yr));
  DATA.series.forEach(s => { const v = DATA.yearly[s.key][yr]; tr.append(el("td", { class: v < 0 ? "neg" : "pos" }, pct(v))); });
  yt.append(tr);
}

// ---------- 月度報酬 ----------
const mf = document.getElementById("month-filter");
DATA.series.forEach(s => mf.append(el("option", { value: s.key }, s.name)));
function renderMonthly() {
  const mt2 = document.getElementById("monthly"); mt2.replaceChildren();
  const data = DATA.monthly[mf.value];
  const h = el("tr"); h.append(el("th", {}, "年度"));
  for (let m = 1; m <= 12; m++) h.append(el("th", {}, m + " 月"));
  mt2.append(h);
  const yrs = [...new Set(Object.keys(data).map(k => k.slice(0, 4)))];
  for (const yr of yrs) {
    const tr = el("tr"); tr.append(el("td", {}, yr));
    for (let m = 1; m <= 12; m++) {
      const v = data[`${yr}-${String(m).padStart(2, "0")}`];
      tr.append(el("td", { class: v == null ? "" : v < 0 ? "neg" : "pos" }, v == null ? "" : pct(v)));
    }
    mt2.append(tr);
  }
}
mf.addEventListener("change", renderMonthly); renderMonthly();

// ---------- 期末未平倉 ----------
const op = document.getElementById("open-positions");
const opCols = [["策略", "strategy"], ["代號", "stock_id"], ["名稱", "name"], ["進場日", "entry_date"],
  ["進場價", "entry_price", v => num(v)], ["最後收盤", "last_close", v => num(v)], ["股數", "shares", v => v.toLocaleString("zh-TW")],
  ["未實現報酬", "unrealized_return", v => pct(v, 2)], ["持有天數", "holding_days"], ["待出場", "pending_exit", v => v || "—"]];
const OP_TEXT = new Set(["strategy", "stock_id", "name", "entry_date", "pending_exit"]);
const oh = el("tr"); opCols.forEach(([l, k]) => oh.append(el("th", { class: OP_TEXT.has(k) ? "txt" : "" }, l))); op.append(oh);
if (!DATA.open_positions.length) { const tr = el("tr"); tr.append(el("td", { colspan: opCols.length }, "無")); op.append(tr); }
for (const o of DATA.open_positions) {
  const tr = el("tr");
  opCols.forEach(([, k, f]) => {
    const td = el("td", { class: OP_TEXT.has(k) ? "txt" : "" }, f ? f(o[k]) : o[k]);
    if (k === "unrealized_return") td.classList.add(o[k] < 0 ? "neg" : "pos");
    tr.append(td);
  });
  op.append(tr);
}

// ---------- 參數敏感度 ----------
const S = DATA.sensitivity;
if (!S || !Object.keys(S.grids).length) document.getElementById("sens-section").remove();
else {
  document.getElementById("sens-sub").textContent =
    `每格是「年化報酬 ÷ 最大回撤」。藍色比${S.benchmark_label}（${num(S.benchmark)}）好，紅色比較差；粗框為目前參數。只有零星幾格好看，代表結果靠運氣挑參數。`;
  const steps = ["var(--div-neg-2)", "var(--div-neg-1)", "var(--div-mid)", "var(--div-pos-1)", "var(--div-pos-2)"];
  const bucket = v => v == null ? 2 : v < S.benchmark - 0.3 ? 0 : v < S.benchmark - 0.05 ? 1 : v <= S.benchmark + 0.05 ? 2 : v <= S.benchmark + 0.3 ? 3 : 4;
  const inkOn = b => (b === 0 || b === 4) ? "#ffffff" : "var(--ink)";
  for (const [key, G] of Object.entries(S.grids)) {
    const s = DATA.series.find(x => x.key === key);
    const card = el("div", { class: "card" });
    const head = el("p", { class: "verdict" });
    const k = el("span", { class: "key" }); k.style.background = COLORS[key];
    head.append(k, document.createTextNode(s ? s.name : key)); card.append(head);
    const t = el("table", { class: "heat" });
    const h = el("tr"); h.append(el("th", { class: "small" }, `${G.row_title}＼${G.col_title}`));
    G.cols.forEach(c => h.append(el("th", { class: "small" }, c))); t.append(h);
    G.rows.forEach((r, i) => {
      const tr = el("tr"); tr.append(el("th", { class: "small" }, r));
      G.cols.forEach((c, j) => {
        const v = G.cells[i][j], b = bucket(v);
        const td = el("td", { title: `${G.row_title} ${r}、${G.col_title} ${c}：${num(v)}` }, num(v));
        td.style.background = steps[b]; td.style.color = inkOn(b);
        if (i === G.current[0] && j === G.current[1]) td.classList.add("cur");
        tr.append(td);
      });
      t.append(tr);
    });
    card.append(t); document.getElementById("heatmaps").append(card);
  }
  const sc = document.getElementById("heat-scale");
  const labels = [`遠差於${S.benchmark_label}`, "略差", "相當", "略好", `遠優於${S.benchmark_label}`];
  steps.forEach((c, i) => { const sw = el("span", { class: "sw" }); sw.style.background = c; sc.append(sw, el("span", {}, labels[i])); });
}

// ---------- 交易明細 ----------
const sel = document.getElementById("trade-filter");
sel.append(el("option", { value: "" }, "全部"));
DATA.series.filter(s => DATA.criteria[s.key]).forEach(s => sel.append(el("option", { value: s.key }, s.name)));
const cols = [["策略", "strategy"], ["代號", "stock_id"], ["名稱", "name"], ["進場日", "entry_date"], ["出場日", "exit_date"],
  ["進場價", "entry_price", v => num(v)], ["出場價", "exit_price", v => num(v)], ["股數", "shares", v => v.toLocaleString("zh-TW")],
  ["損益", "pnl", money], ["報酬", "return", v => pct(v, 2)], ["持有天數", "holding_days"], ["出場原因", "exit_reason"]];
function renderTrades() {
  const tt = document.getElementById("trades"); tt.replaceChildren();
  const TEXT = new Set(["strategy", "stock_id", "name", "entry_date", "exit_date", "exit_reason"]);
  const h = el("tr"); cols.forEach(([l, k]) => h.append(el("th", { class: TEXT.has(k) ? "txt" : "" }, l))); tt.append(h);
  const list = DATA.trades.filter(t => !sel.value || t.strategy === sel.value);
  document.getElementById("trade-count").textContent = `${list.length} 筆`;
  for (const t of [...list].reverse()) {
    const tr = el("tr");
    cols.forEach(([, k, f]) => {
      const td = el("td", { class: TEXT.has(k) ? "txt" : "" }, f ? f(t[k]) : t[k]);
      if (k === "pnl" || k === "return") td.classList.add(t[k] < 0 ? "neg" : "pos");
      tr.append(td);
    });
    tt.append(tr);
  }
}
sel.addEventListener("change", renderTrades); renderTrades();
</script>
</body>
</html>
"""
