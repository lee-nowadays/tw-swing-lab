<template><div ref="el" class="chart" /></template>

<script setup>
import { createChart, LineStyle, PriceScaleMode } from "lightweight-charts";
import { onMounted, onUnmounted, ref, watch } from "vue";
import { baseOptions, cssColor, wan } from "./chartTheme.js";

// series: [{ name, color, dashed, data: [{ time: "2024-01-02", value }] }]；color 可以是 CSS 變數名，例如 "--on"
const props = defineProps({
  series: { type: Array, required: true },
  height: { type: Number, default: 260 },
  log: { type: Boolean, default: false },   // 複利曲線用對數刻度，早年的起伏才看得到
  money: { type: Boolean, default: false }, // 刻度寫成「萬」
  percent: { type: Boolean, default: false }, // value 是 %；名稱和最新的數字已經寫在圖的上面，線尾不再寫一次。日期寫 12/24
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
  if (props.percent) {
    const md = (t) => (typeof t === "string" ? t.slice(5).split("-").map(Number).join("/") : `${t.month}/${t.day}`);
    opts.localization = { priceFormatter: (v) => `${v > 0.004 ? "+" : ""}${v.toFixed(1).replace("-", "−").replace("−0.0", "0.0")}%`, timeFormatter: md };
    opts.timeScale = { ...opts.timeScale, tickMarkFormatter: md };
    opts.rightPriceScale = { ...opts.rightPriceScale, scaleMargins: { top: 0.12, bottom: 0.12 } };
  }
  chart = createChart(el.value, opts);
  for (const s of props.series) {
    const line = chart.addLineSeries({ color: cssColor(s.color), lineWidth: 2, title: props.percent || window.innerWidth < 600 ? "" : s.name, priceLineVisible: false, lastValueVisible: !props.percent,
      lineStyle: s.dashed ? LineStyle.Dashed : LineStyle.Solid, pointMarkersVisible: props.percent && s.data.length <= 5 });
    line.setData(s.data);
  }
  chart.timeScale().fitContent();
}
onMounted(draw);
watch(() => props.series, draw);
onUnmounted(() => chart && chart.remove());
</script>

<style scoped>.chart { width: 100%; }</style>
