<template><div ref="el" class="chart" /></template>

<script setup>
import { createChart } from "lightweight-charts";
import { onMounted, onUnmounted, ref, watch } from "vue";

// series: [{ name, color, data: [{ time: "2024-01-02", value }] }]
const props = defineProps({ series: { type: Array, required: true }, height: { type: Number, default: 260 } });
const el = ref(null);
let chart;

function draw() {
  if (chart) chart.remove();
  const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  chart = createChart(el.value, {
    height: props.height,
    layout: { background: { color: "transparent" }, textColor: dark ? "#9aa0a6" : "#6b7280" },
    grid: { vertLines: { visible: false }, horzLines: { color: dark ? "#2a2f3a" : "#eef0f3" } },
    rightPriceScale: { borderVisible: false },
    timeScale: { borderVisible: false },
    handleScroll: false,
    handleScale: false,
  });
  for (const s of props.series) {
    const line = chart.addLineSeries({ color: s.color, lineWidth: 2, title: s.name, priceLineVisible: false });
    line.setData(s.data);
  }
  chart.timeScale().fitContent();
}
onMounted(draw);
watch(() => props.series, draw);
onUnmounted(() => chart && chart.remove());
</script>

<style scoped>.chart { width: 100%; }</style>
