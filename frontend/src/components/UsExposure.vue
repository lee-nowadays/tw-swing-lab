<!-- 部位分析的美股那一邊：美元算，類股、集中度、和標普 500 的連動 -->
<template>
  <UsStale v-if="scr" :date="scr.date" :fresh="scr.fresh" />
  <p v-else class="stale-line">美股選股資料載入失敗，類股、Beta、波動率先不顯示。</p>
  <div v-if="full.on" class="tiles">
    <div class="tile"><div class="k">美股市值</div><div class="v">{{ total ? `US$${N(total, 0)}` : "—" }}</div>
      <div class="d">{{ rows.length }} 檔<template v-if="total">・最大一檔占 {{ N(rows[0].w, 0) }}%</template></div></div>
    <div class="tile"><div class="k">未實現損益</div><div class="v" :class="cls(t?.pnl)">{{ t?.ret == null ? "—" : signedMoney(t.pnl, "US$") }}</div>
      <div class="d"><span v-if="t?.ret != null" :class="cls(t.ret)">{{ S(t.ret * 100, 1) }}%</span><template v-if="gaps">（{{ gaps.replace(/；$/, "") }}）</template></div></div>
    <div class="tile"><div class="k">標普 500 跌 10% 預估減少</div><div class="v">{{ beta.v == null ? "—" : `${beta.v < 0 ? "增加 " : ""}US$${N(Math.abs(beta.v * covered * 0.1), 0)}` }}</div>
      <div class="d">Beta {{ N(beta.v, 2) }}{{ lacking(beta) }}</div></div>
    <div class="tile more"><div class="k">年化波動率</div><div class="v">{{ vol.v == null ? "—" : `${N(vol.v, 0)}%` }}</div>
      <div class="d">沒有算進分散效果，數值偏高{{ lacking(vol) }}</div></div>
    <div v-if="rows.length > 3" class="tile more"><div class="k">前三大持股占比</div><div class="v">{{ total ? `${N(top3, 0)}%` : "—" }}</div>
      <div class="d">{{ !total ? "" : top3 >= 60 ? "高度集中" : top3 >= 40 ? "偏集中" : "分散" }}</div></div>
  </div>
  <div class="grid2">
    <!-- 美股 ETF 沒有成分資料，拆不開：一檔一條寫它的代號，不合成一條「ETF」。全部是 ETF 時就是每一檔占多少，不寫標題，數字前面寫「占比」 -->
    <div v-if="sectors.length" class="card"><h3 v-if="mixed">類股比重</h3>
      <div v-for="g in sectors" :key="g.ind" class="bar" :class="{ go: g.etf, alone: !mixed }"><RouterLink v-if="g.etf" :to="stockLink(g.ind)" class="lbl">{{ g.ind }}</RouterLink><span v-else class="lbl">{{ g.ind }}</span><span class="track"><i :style="{ width: `${g.w}%` }" /></span><span class="val num">{{ mixed ? "" : "占比 " }}{{ N(g.w, 0) }}%</span></div></div>
    <div v-if="flags.length" class="card"><h3>持股提醒</h3>
      <ul class="list"><li v-for="f in flags" :key="f">{{ f }}</li></ul></div>
    <p v-else-if="!sectors.length" class="card">尚無收盤價</p>
  </div>
  <div v-if="full.on" class="card"><h3>持股明細（美元）</h3><SortTable :cols="cols" :rows="rows" :sort="1" :compact="compact" :row-key="(r) => r.id" /></div>
  <Terms :keys="['Beta', '年化波動', '年化', '曝險', '集中度', 'RS']" v-if="full.on" />
</template>

<script setup>
import { computed } from "vue";
import Terms from "./Terms.vue";
import SortTable from "./market/SortTable.vue";
import UsStale from "./market/UsStale.vue";
import { N, S, cls } from "./market/fmt.js";
import { weighted } from "../exposure.js";
import { full } from "../full.js";
import { gapsText, ofStock, signedMoney, totals } from "../holdings.js";
import { stockLink } from "../market.js";
import { leverOf } from "../us.js";

const props = defineProps({ list: { type: Array, required: true }, scr: { type: Object, default: null }, compact: Boolean });
const t = computed(() => totals(props.list).us);
const rows = computed(() => {
  const m = new Map();
  for (const h of props.list) m.set(h.stock_id, [...(m.get(h.stock_id) || []), h]);
  const out = [...m].map(([id, hs]) => ({ ...(props.scr?.byId.get(id) || {}), id, n: hs[0].name || props.scr?.byId.get(id)?.n || "", close: hs[0].close, ...ofStock(hs, hs[0].close) }));
  const sum = out.reduce((s, x) => s + (x.value || 0), 0);
  return out.map((x) => ({ ...x, w: x.value != null && sum ? (x.value / sum) * 100 : null })).sort((a, b) => (b.value ?? -1) - (a.value ?? -1));
});
const total = computed(() => rows.value.reduce((s, x) => s + (x.value || 0), 0));
const gaps = computed(() => { const x = t.value ? gapsText(t.value).replace(/^（|）$/g, "") : ""; return x ? `${x}；` : ""; });
const beta = computed(() => weighted(rows.value, (x) => x.beta)), vol = computed(() => weighted(rows.value, (x) => x.vol));
// 有 Beta 的那幾檔的市值：沒有 Beta 的不能當成也會跟著跌一樣多
const covered = computed(() => rows.value.reduce((s, x) => s + (x.beta != null ? x.value || 0 : 0), 0));
const lacking = (x) => (x.missing.length ? `（${x.missing.join("、")} 資料不足，沒有算進去）` : "");
const top3 = computed(() => rows.value.slice(0, 3).reduce((s, x) => s + (x.w || 0), 0));
const sectors = computed(() => {
  const m = new Map();
  for (const x of rows.value) if (x.w) {
    const k = x.etf ? x.id : x.ind || "未分類", g = m.get(k) || { ind: k, etf: !!x.etf, w: 0 };
    g.w += x.w;
    m.set(k, g);
  }
  return [...m.values()].sort((a, b) => b.w - a.w);
});
const mixed = computed(() => sectors.value.some((g) => !g.etf)); // 有個股：列的是類股
const flags = computed(() => {
  const out = [];
  for (const x of rows.value) {
    // 一檔一條，全部寫在一起
    const say = [];
    if (leverOf(x.lev)) say.push(x.lev < 0 ? `${leverOf(x.lev)} ETF，與指數反向，長期持有會耗損` : `${leverOf(x.lev)} ETF，漲跌幅放大，盤整時會耗損`);
    if (x.w >= 30 && !x.etf) say.push(`占美股持股 ${N(x.w, 0)}%，單一個股比重偏高`);
    if (x.d50 != null && x.d50 < 0 && x.d200 != null && x.d200 < 0) say.push("跌破 50 日線和 200 日線");
    if (x.h52 != null && x.h52 <= -30) say.push(`距 52 週高點 ${N(x.h52, 0)}%`);
    if (say.length) out.push(`${x.id}：${say.join("；")}。`);
  }
  const top = sectors.value.find((s) => !s.etf && s.ind !== "未分類");
  if (top && top.w >= 50) out.push(`${top.ind}占 ${N(top.w, 0)}%，類股集中度偏高。`);
  return out;
});
const allCols = [
  { h: "股票", l: true, s: true, td: "stack", g: (r) => r.id, f: (v, r) => (r.n ? [[r.n, "nm"], [r.id, "sid"]] : [[r.id, "nm"]]), to: (r) => stockLink(r.id) },
  { h: "市值", g: (r) => r.value, f: (v) => N(v, 0) }, { h: "占比%", g: (r) => r.w, f: (v) => N(v, 1) },
  { h: "報酬率%", g: (r) => (r.ret == null ? null : r.ret * 100), f: (v) => S(v, 1), c: cls },
  { h: "類股", l: true, s: true, more: true, g: (r) => r.ind, f: (v) => v || "—" }, { h: "收盤", more: true, g: (r) => r.close, f: (v) => N(v, 2) },
  { h: "Beta", more: true, g: (r) => r.beta, f: (v) => N(v, 2) }, { h: "年化\n波動率%", more: true, g: (r) => r.vol, f: (v) => N(v, 0) },
  { h: "20日\n漲跌%", more: true, g: (r) => r.r20, f: (v) => S(v, 1), c: cls }, { h: "50日線\n乖離率%", more: true, g: (r) => r.d50, f: (v) => S(v, 1), c: cls },
  { h: "距52週\n高點", more: true, g: (r) => r.h52, f: (v) => (v == null ? "—" : `${N(v, 1)}%`) }, { h: "RS", more: true, g: (r) => r.rs, f: (v) => N(v, 0) },
];
const cols = computed(() => allCols.filter((c, i) => i < 3 || rows.value.some((r) => c.g(r) != null)));
</script>

<style scoped>
.bar { display: grid; grid-template-columns: 7.5em 1fr 3em; gap: 8px; align-items: center; font-size: var(--fs-small); margin: 6px 0; }
.bar { max-width: 760px; }
.bar.alone { grid-template-columns: 7.5em 1fr 5.5em; }
/* ETF 那一列整列都能點，手機至少 44px 高 */
.go { position: relative; }
.go .lbl { color: var(--text); }
.go .lbl::after { content: ""; position: absolute; inset: -3px 0; }
@media (pointer: coarse) { .go { min-height: 44px; margin: 0; } .go .lbl::after { inset: 0; } }
.lbl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.track { height: 10px; background: var(--card-2); border-radius: 5px; overflow: hidden; }
.track i { display: block; height: 100%; background: var(--accent); border-radius: 0 5px 5px 0; }
.val { text-align: right; }
.small { font-size: var(--fs-small); }
:deep(td.stack > span) { display: block; }
:deep(td.stack > .sep) { display: none; }
</style>
