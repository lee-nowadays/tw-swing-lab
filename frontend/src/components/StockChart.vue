<template><div ref="el" class="chart" /></template>

<script setup>
import { createChart } from "lightweight-charts";
import { onMounted, onUnmounted, ref, watch } from "vue";
import { baseOptions, cssColor } from "./chartTheme.js";

const props = defineProps({ data: { type: Object, required: true } });
const el = ref(null);
let chart;

function draw() {
  if (chart) chart.remove();
  chart = createChart(el.value, baseOptions(340));
  const bars = props.data.bars;
  // 台股習慣：紅漲綠跌
  const candles = chart.addCandlestickSeries({ upColor: cssColor("--up"), downColor: cssColor("--down"), borderVisible: false,
    wickUpColor: cssColor("--up"), wickDownColor: cssColor("--down") });
  candles.setData(bars.map((b) => ({ time: b.date, open: b.open, high: b.high, low: b.low, close: b.close })));
  const ma = (key, color) => {
    const s = chart.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
    s.setData(bars.filter((b) => b[key] != null).map((b) => ({ time: b.date, value: b[key] })));
  };
  ma("ma20", cssColor("--on"));
  ma("ma60", cssColor("--warn"));
  const dates = new Set(bars.map((b) => b.date));
  candles.setMarkers(props.data.signals.filter((s) => dates.has(s.date)).sort((a, b) => (a.date < b.date ? -1 : 1))
    .map((s) => ({ time: s.date, position: "belowBar", color: cssColor("--on"), shape: "arrowUp", text: "買點" })));
  chart.timeScale().fitContent();
}
onMounted(draw);
watch(() => props.data, draw);
onUnmounted(() => chart && chart.remove());
</script>

<style scoped>.chart { width: 100%; }</style>
