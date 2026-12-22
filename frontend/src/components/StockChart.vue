<template><div ref="el" class="chart" /></template>

<script setup>
import { createChart } from "lightweight-charts";
import { onMounted, onUnmounted, ref, watch } from "vue";
import { isDark } from "../theme.js";
import { baseOptions, cssColor } from "./chartTheme.js";
import { chartMarkers } from "../site.js";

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
  // 照規則每天算的型態畫「訊號」、模擬實驗畫「模擬」（琥珀色）、0050／00631L 的 ETF 換檔規則狀態畫灰色圓點「規則」
  // （不是買點）；移除的型態後端不給（site.js chartMarkers 再擋一次）
  candles.setMarkers(chartMarkers(props.data.signals, dates)
    .map((m) => ({ time: m.time, position: "belowBar", color: cssColor(m.color), shape: m.shape, text: m.text })));
  chart.timeScale().fitContent();
}
onMounted(draw);
watch(() => props.data, draw);
// 切換深色／淺色時重畫（格線、刻度字的顏色從 CSS 變數讀）
watch(isDark, draw, { flush: "post" });
onUnmounted(() => chart && chart.remove());
</script>

<style scoped>.chart { width: 100%; }</style>
