<template>
  <svg class="bar" viewBox="0 0 96 12" role="img" :aria-label="`200 日線乖離率 ${pct(dist)}`">
    <rect x="0" y="4" width="96" height="4" rx="2" class="track" />
    <rect :x="x(-band)" y="2" :width="x(band) - x(-band)" height="8" rx="1" class="band" />
    <line x1="48" x2="48" y1="0" y2="12" class="mid" />
    <circle :cx="x(dist)" cy="6" r="4" :class="['mark', state]" />
  </svg>
</template>

<script setup>
import { pct } from "../api.js";

// 收盤離 200 日線多遠：中間是 200 日線，淡色區是緩衝帶，超過 ±20% 貼在兩端
const props = defineProps({ dist: { type: Number, required: true }, band: { type: Number, default: 0.02 },
  state: { type: String, default: "off" } });
const x = (v) => 48 + Math.max(-1, Math.min(1, v / 0.2)) * 44;
</script>

<style scoped>
.bar { width: 96px; height: 12px; flex: none; }
.track { fill: var(--card-2); }
.band { fill: color-mix(in srgb, var(--muted) 30%, transparent); }
.mid { stroke: var(--muted); stroke-width: 1; }
.mark { stroke: var(--card); stroke-width: 1.5; }
.mark.on { fill: var(--on); } .mark.off { fill: var(--off); } .mark.warn { fill: var(--warn); }
</style>
