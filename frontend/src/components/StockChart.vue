<template><div ref="el" class="chart" /></template>

<script setup>
import { createChart } from "lightweight-charts";
import { onMounted, onUnmounted, ref, watch } from "vue";

const props = defineProps({ data: { type: Object, required: true } });
const el = ref(null);
let chart;

function draw() {
  if (chart) chart.remove();
  const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  chart = createChart(el.value, {
    height: 340,
    layout: { background: { color: "transparent" }, textColor: dark ? "#9aa0a6" : "#6b7280" },
    grid: { vertLines: { visible: false }, horzLines: { color: dark ? "#2a2f3a" : "#eef0f3" } },
    rightPriceScale: { borderVisible: false },
    timeScale: { borderVisible: false },
  });
  const bars = props.data.bars;
  // 台股習慣：紅漲綠跌
  const candles = chart.addCandlestickSeries({ upColor: "#dc2626", downColor: "#16a34a", borderVisible: false,
    wickUpColor: "#dc2626", wickDownColor: "#16a34a" });
  candles.setData(bars.map((b) => ({ time: b.date, open: b.open, high: b.high, low: b.low, close: b.close })));
  const ma = (key, color) => {
    const s = chart.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
    s.setData(bars.filter((b) => b[key] != null).map((b) => ({ time: b.date, value: b[key] })));
  };
  ma("ma20", "#2563eb");
  ma("ma60", "#d97706");
  const dates = new Set(bars.map((b) => b.date));
  candles.setMarkers(props.data.signals.filter((s) => dates.has(s.date)).sort((a, b) => (a.date < b.date ? -1 : 1))
    .map((s) => ({ time: s.date, position: "belowBar", color: "#2563eb", shape: "arrowUp", text: "買點" })));
  chart.timeScale().fitContent();
}
onMounted(draw);
watch(() => props.data, draw);
onUnmounted(() => chart && chart.remove());
</script>

<style scoped>.chart { width: 100%; }</style>
