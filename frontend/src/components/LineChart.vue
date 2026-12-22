<template><div ref="el" class="chart" /></template>

<script setup>
import { createChart, PriceScaleMode } from "lightweight-charts";
import { onMounted, onUnmounted, ref, watch } from "vue";
import { isDark } from "../theme.js";
import { baseOptions, cssColor, wan } from "./chartTheme.js";

// series: [{ name, color, data: [{ time: "2024-01-02", value }] }]；color 可以是 CSS 變數名，例如 "--on"
const props = defineProps({
  series: { type: Array, required: true },
  height: { type: Number, default: 260 },
  log: { type: Boolean, default: false },   // 複利曲線用對數刻度，早年的起伏才看得到
  money: { type: Boolean, default: false }, // 刻度寫成「萬」
});
const el = ref(null);
let chart;

function draw() {
  if (chart) chart.remove();
  const opts = baseOptions(props.height);
  opts.handleScroll = false;
  opts.handleScale = false;
  if (props.log) opts.rightPriceScale.mode = PriceScaleMode.Logarithmic;
  if (props.money) opts.localization = { priceFormatter: wan };
  chart = createChart(el.value, opts);
  for (const s of props.series) {
    const line = chart.addLineSeries({ color: cssColor(s.color), lineWidth: 2, title: window.innerWidth < 600 ? "" : s.name, priceLineVisible: false });
    line.setData(s.data);
  }
  chart.timeScale().fitContent();
}
onMounted(draw);
watch(() => props.series, draw);
// 切換深色／淺色時重畫（格線、刻度字的顏色從 CSS 變數讀）
watch(isDark, draw, { flush: "post" });
onUnmounted(() => chart && chart.remove());
</script>

<style scoped>.chart { width: 100%; }</style>
