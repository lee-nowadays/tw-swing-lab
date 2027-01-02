<template>
  <div ref="box" class="lb">
    <svg :viewBox="`0 0 ${W} ${height}`" :height="height" @pointermove="move" @click="move"
      @pointerleave="(e) => isTouch(e) || leave()" @pointercancel="leave">
      <rect v-if="shadeX" :x="m.l" :y="m.t" :width="shadeX - m.l" :height="ih" class="shade" />
      <g v-for="t in axis.ticks" :key="'y' + t">
        <line :x1="m.l" :x2="W - m.r" :y1="y(t)" :y2="y(t)" class="grid" :class="{ zero: t === 0 }" />
        <text :x="m.l - 6" :y="y(t) + 4" text-anchor="end">{{ yfmt ? yfmt(t) : N(t, axis.digits) }}</text>
      </g>
      <line v-for="r in refs" :key="'r' + r" :x1="m.l" :x2="W - m.r" :y1="y(r)" :y2="y(r)" class="ref" />
      <text v-for="(i, k) in xTicks" :key="'x' + i" :x="x(i)" :y="height - 6"
        :text-anchor="k === 0 ? 'start' : k === xTicks.length - 1 ? 'end' : 'middle'">{{ xfmt ? xfmt(dates[i]) : tickText(k) }}</text>
      <template v-for="(s, si) in series" :key="si">
        <g v-if="s.type === 'bar'">
          <template v-for="(v, i) in s.v" :key="i">
            <rect v-if="v != null" :x="x(i) - bw / 2" :y="Math.min(y(0), y(v))" :width="bw"
              :height="Math.max(1, Math.abs(y(v) - y(0)))" :style="{ fill: color(s, v) }" />
          </template>
        </g>
        <template v-else>
          <path :d="path(s.v)" fill="none" :style="{ stroke: s.c }" :opacity="faint(s, si)" :stroke-width="s.sw || 2"
            stroke-linejoin="round" :stroke-dasharray="s.dash || ''" />
          <!-- 前後都沒資料的單獨一天畫不出線，畫一個小點 -->
          <circle v-for="i in isolated(s.v)" :key="'p' + i" :cx="x(i)" :cy="y(s.v[i])" r="2.5" :style="{ fill: s.c }" />
        </template>
      </template>
      <template v-if="hover != null">
        <line :x1="x(hover)" :x2="x(hover)" :y1="m.t" :y2="m.t + ih" class="cross" />
        <template v-for="(s, si) in series" :key="'d' + si">
          <circle v-if="s.type !== 'bar' && s.v[hover] != null && (near == null || near === si || s.base)" :cx="x(hover)" :cy="y(s.v[hover])" r="4"
            :style="{ fill: s.c }" class="dot" />
        </template>
      </template>
    </svg>
    <div v-if="hover != null" class="tip" :style="tipStyle">
      <b>{{ dates[hover] }}</b>
      <div v-for="(s, si) in told" :key="si"><i v-if="pick" :style="{ background: s.c }" />{{ s.n }}：<b>{{ tfmt ? tfmt(s.v[hover], s) : N(s.v[hover], 1) }}</b></div>
      <div v-if="extra">{{ extra(hover) }}</div>
    </div>
  </div>
</template>

<script setup>
// 一條座標軸的折線或長條圖，滑過去看每一天的數字。不用雙座標軸。
import { computed, onMounted, onUnmounted, ref } from "vue";
import { N, md } from "./fmt.js";
import { isTouch, useTapAway } from "./tap.js";
import { axisTicks, closest, growth, growthTicks } from "./ticks.js";

const props = defineProps({
  dates: { type: Array, required: true },
  series: { type: Array, required: true }, // [{ n, c, v, type: 'line'|'bar', sw, dash }]；長條 c 可以是函式
  height: { type: Number, default: 220 },
  lo: Number, hi: Number,
  zero: Boolean, // 一定要包含 0
  refs: { type: Array, default: () => [] },
  join: Boolean, // 中間沒資料的日子直接連過去（不是每天都有的紀錄），滑過去只停在有資料的那幾天
  shadeTo: Number, // 這一天以前塗灰（資料不完整）
  log: Boolean, // v 是賺賠 %，用倍數刻度：一樣的距離是一樣的倍數，很久以前的大跌才看得到
  pick: Boolean, // 線太多時：點到哪裡只亮最近的那一條，數字只寫它和 base 那條（series 的 base: true）
  yfmt: Function, tfmt: Function, extra: Function, xfmt: Function,
});
const box = ref(null);
const W = ref(600);
const m = { l: 46, r: 10, t: 8, b: 22 };
const hover = ref(null);
const near = ref(null);
const faint = (s, i) => (near.value == null ? (s.dim ? 0.3 : null) : i === near.value ? null : s.base ? 0.7 : 0.15); // dim: true 的平常就淡一點
const told = computed(() => (near.value == null ? props.series : props.series.filter((s, i) => i === near.value || s.base)));
const tipStyle = ref({});
let ro;
onMounted(() => {
  ro = new ResizeObserver(([e]) => (W.value = Math.max(280, Math.round(e.contentRect.width))));
  ro.observe(box.value);
});
onUnmounted(() => ro && ro.disconnect());

const n = computed(() => props.dates.length);
const iw = computed(() => W.value - m.l - m.r);
const ih = computed(() => props.height - m.t - m.b);
const scale = (v) => (props.log ? growth(v) : v);
const range = computed(() => {
  let lo = Infinity, hi = -Infinity;
  for (const s of props.series) for (const x of s.v) if (x != null) { const v = scale(x); lo = Math.min(lo, v); hi = Math.max(hi, v); }
  if (!Number.isFinite(lo)) { lo = 0; hi = 1; }
  if (props.zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  const pad = (hi - lo || 1) * 0.05;
  return [props.lo ?? lo - pad, props.hi ?? hi + pad];
});
const span = computed(() => range.value[1] - range.value[0]);
const x = (i) => m.l + (n.value <= 1 ? iw.value / 2 : (i * iw.value) / (n.value - 1));
const y = (v) => m.t + ih.value - ((scale(v) - range.value[0]) / (span.value || 1)) * ih.value;
const bw = computed(() => Math.max(1, iw.value / Math.max(1, n.value) - 1.5));
const shadeX = computed(() => (props.shadeTo > 0 ? x(props.shadeTo) : 0));
const axis = computed(() => (props.log ? growthTicks : axisTicks)(...range.value));
// 日期刻度：第一個和跨年的那一個加上年份（使用者 12/23：一年的圖頭尾都是 12/x，分不出哪一年）
const tickText = (k) => {
  const d = String(props.dates[xTicks.value[k]] || "");
  if (d.length < 10) return md(d);
  const prev = k > 0 ? String(props.dates[xTicks.value[k - 1]] || "") : "";
  return k === 0 || prev.slice(0, 4) !== d.slice(0, 4) ? `${d.slice(2, 4)}/${md(d)}` : md(d);
};
const xTicks = computed(() => {
  const k = Math.min(W.value < 440 ? 4 : 6, n.value), out = []; // 手機放 6 個日期會疊在一起
  for (let j = 0; j < k; j++) out.push(Math.round((j * (n.value - 1)) / Math.max(1, k - 1)));
  return out;
});
const path = (vals) => {
  let d = "", pen = false;
  vals.forEach((v, i) => {
    if (v == null) { if (!props.join) pen = false; return; }
    d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
    pen = true;
  });
  return d;
};
const isolated = (vals) => vals.map((v, i) => (v != null && (props.join && vals.filter((x) => x != null).length <= 40 || vals[i - 1] == null && vals[i + 1] == null) ? i : -1)).filter((i) => i >= 0);
const color = (s, v) => (typeof s.c === "function" ? s.c(v) : s.c);
function move(e) {
  const r = e.currentTarget.getBoundingClientRect();
  const px = ((e.clientX - r.left) * W.value) / r.width;
  hover.value = Math.max(0, Math.min(n.value - 1, Math.round(((px - m.l) / iw.value) * (n.value - 1))));
  if (props.join) hover.value = nearest(props.series[0].v, hover.value);
  const left = e.clientX - r.left, right = left > r.width / 2;
  if (props.pick) {
    near.value = closest(props.series.map((s) => (s.v[hover.value] == null ? null : y(s.v[hover.value]))), ((e.clientY - r.top) * props.height) / r.height);
    tipStyle.value = right ? { left: `${m.l}px`, top: 0 } : { right: 0, bottom: `${m.b + 4}px` }; // 放在手指的另一邊，窄螢幕也不會切掉
    return;
  }
  tipStyle.value = right ? { right: `${r.width - left + 12}px`, top: "8px" } : { left: `${left + 12}px`, top: "8px" };
}
const nearest = (v, i) => { for (let k = 0; k < v.length; k++) { if (v[i - k] != null) return i - k; if (v[i + k] != null) return i + k; } return null; };
const leave = () => { hover.value = near.value = null; };
useTapAway(box, leave);
</script>

<style scoped>
.lb { position: relative; }
svg { display: block; width: 100%; overflow: visible; touch-action: pan-y; }
text { fill: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }
.grid { stroke: var(--line); stroke-dasharray: 2 3; }
.grid.zero { stroke-dasharray: none; }
.ref { stroke: var(--muted); stroke-width: 1; }
.tip i { display: inline-block; width: 12px; height: 3px; border-radius: 2px; margin-right: 6px; vertical-align: middle; }
.cross { stroke: var(--muted); }
.dot { stroke: var(--card); stroke-width: 2; }
.shade { fill: var(--card-2); }
.tip { position: absolute; z-index: 5; pointer-events: none; background: var(--card); border: 1px solid var(--line);
  border-radius: 8px; padding: 6px 9px; font-size: var(--fs-small); box-shadow: 0 4px 14px rgb(0 0 0 / 0.12);
  font-variant-numeric: tabular-nums; white-space: nowrap; }
</style>
