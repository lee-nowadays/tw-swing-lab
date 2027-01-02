<template>
  <div ref="box" class="sc">
    <svg :viewBox="`0 0 ${W} ${H}`" :height="H" @click="tip = null">
      <line :x1="x(0)" :x2="x(0)" :y1="m.t" :y2="H - m.b" class="ax" />
      <line :x1="m.l" :x2="W - m.r" :y1="y(0)" :y2="y(0)" class="ax" />
      <text v-for="t in [-xr, 0, xr]" :key="'x' + t" :x="x(t)" :y="H - 12" text-anchor="middle">{{ t }}%</text>
      <text v-for="t in [-yr, 0, yr]" :key="'y' + t" :x="m.l - 6" :y="y(t) + 4" text-anchor="end">{{ t }}%</text>
      <text :x="W - m.r" :y="H - 1" text-anchor="end">QQQ 前一晚 →</text>
      <text :x="m.l + 4" :y="m.t + 10">↑ 台股隔天</text>
      <line :x1="x(-xr)" :y1="y(-xr * beta)" :x2="x(xr)" :y2="y(xr * beta)" class="fit" />
      <circle v-for="(p, i) in pts" :key="i" :cx="x(p[0])" :cy="y(p[1])" :r="i === pts.length - 1 ? 6 : 3.5"
        :class="{ lastpt: i === pts.length - 1 }" class="pt"
        @pointerenter="(e) => isTouch(e) || show(p, i)" @click.stop="show(p, i)" @pointerleave="(e) => isTouch(e) || (tip = null)" />
    </svg>
    <div v-if="tip" class="tip" :style="tip.style">QQQ 前一晚 <b>{{ S(tip.p[0], 2) }}%</b><br>台股隔天 <b>{{ S(tip.p[1], 2) }}%</b><template v-if="tip.last"><br>（最近一個交易日）</template></div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";
import { S } from "./fmt.js";
import { isTouch, useTapAway } from "./tap.js";

const props = defineProps({ points: { type: Array, required: true }, beta: { type: Number, default: 0 } });
const box = ref(null);
const W = ref(500);
const H = 260;
const m = { l: 40, r: 10, t: 8, b: 28 };
let ro;
onMounted(() => { ro = new ResizeObserver(([e]) => (W.value = Math.max(260, Math.round(e.contentRect.width)))); ro.observe(box.value); });
onUnmounted(() => ro && ro.disconnect());
const pts = computed(() => props.points.filter((p) => p[0] != null && p[1] != null));
const ext = (a) => Math.max(1, Math.ceil(Math.max(...a.map(Math.abs))));
const xr = computed(() => ext(pts.value.map((p) => p[0])));
const yr = computed(() => ext(pts.value.map((p) => p[1])));
const x = (v) => m.l + ((v + xr.value) / (2 * xr.value)) * (W.value - m.l - m.r);
const y = (v) => m.t + (1 - (v + yr.value) / (2 * yr.value)) * (H - m.t - m.b);
const tip = ref(null);
const pos = (p) => (x(p[0]) > W.value / 2 ? { right: `${W.value - x(p[0]) + 12}px`, top: `${y(p[1])}px` } : { left: `${x(p[0]) + 12}px`, top: `${y(p[1])}px` });
const show = (p, i) => (tip.value = { p, last: i === pts.value.length - 1, style: pos(p) });
useTapAway(box, () => (tip.value = null));
</script>

<style scoped>
.sc { position: relative; }
svg { display: block; width: 100%; overflow: visible; }
text { fill: var(--muted); font-size: 11px; }
.ax { stroke: var(--line); }
.fit { stroke: var(--c2, #f47230); stroke-width: 2; }
.pt { fill: var(--c1, #257de0); fill-opacity: 0.45; }
.pt.lastpt { fill: #ffd400; fill-opacity: 1; stroke: var(--text); stroke-width: 1.5; }
.tip { position: absolute; z-index: 5; pointer-events: none; background: var(--card); border: 1px solid var(--line);
  border-radius: 8px; padding: 6px 9px; font-size: var(--fs-small); box-shadow: 0 4px 14px rgb(0 0 0 / 0.12); white-space: nowrap; }
</style>
