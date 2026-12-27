<template>
  <div ref="box" class="hm">
    <table>
      <colgroup><col class="n"><col v-for="(d, i) in dates" :key="i"><col class="v"></colgroup>
      <tbody>
        <tr v-for="name in names" :key="name">
          <td class="n">{{ name }}</td>
          <td v-for="(v, i) in rows[name]" :key="i" class="c" :style="{ background: fill(v) }"
            @pointermove="(e) => isTouch(e) || show(e, name, i, v)" @click="show($event, name, i, v)" @pointerleave="(e) => isTouch(e) || (tip = null)" />
          <!-- 最新一天的比例寫成數字：分不清紅綠的人也看得懂（獨立審查 c-14） -->
          <td class="v num">{{ lastOf(name) }}</td>
        </tr>
      </tbody>
    </table>
    <p class="ends muted small num"><span>{{ md(dates[0]) }}</span><span>{{ md(dates[dates.length - 1]) }}</span></p>
    <div v-if="tip" class="tip" :style="tip.style"><b>{{ tip.name }}</b> {{ tip.date }}<br>站上 50 日線：<b>{{ tip.v }}</b></div>
  </div>
</template>

<script setup>
// 類股 × 日期的熱圖：每格是類股裡站上 50 日線的比例。紅綠兩色加中間灰（50%）。
import { computed, ref } from "vue";
import { N, md } from "./fmt.js";
import { isTouch, useTapAway } from "./tap.js";

const props = defineProps({
  dates: { type: Array, required: true },
  rows: { type: Object, required: true }, // { 類股: [每天的 %] }
  order: { type: Array, default: () => [] }, // 排列順序（例如依成交比重）
  limit: { type: Number, default: 0 },
});
const names = computed(() => {
  const all = Object.keys(props.rows);
  const rank = new Map(props.order.map((n, i) => [n, i]));
  all.sort((a, b) => (rank.get(a) ?? 999) - (rank.get(b) ?? 999));
  return props.limit ? all.slice(0, props.limit) : all;
});
function fill(v) {
  if (v == null) return "var(--card-2)";
  const t = Math.max(-1, Math.min(1, (v - 50) / 50));
  const c = t >= 0 ? "var(--up)" : "var(--down)";
  return `color-mix(in srgb, ${c} ${Math.round(10 + 75 * Math.abs(t))}%, var(--card-2))`;
}
const box = ref(null);
const tip = ref(null);
useTapAway(box, () => (tip.value = null));
const lastOf = (name) => {
  const v = [...(props.rows[name] || [])].reverse().find((x) => x != null);
  return v == null ? "—" : `${Math.round(v)}%`;
};
function show(e, name, i, v) {
  const box = e.currentTarget.closest(".hm").getBoundingClientRect();
  const left = e.clientX - box.left;
  tip.value = { name, date: props.dates[i], v: v == null ? "—" : `${N(v, 0)}%`,
    style: left > box.width / 2 ? { right: `${box.width - left + 12}px`, top: `${e.clientY - box.top + 12}px` }
      : { left: `${left + 12}px`, top: `${e.clientY - box.top + 12}px` } };
}
</script>

<style scoped>
.v { padding-left: 8px; font-size: var(--fs-small); color: var(--text); white-space: nowrap; text-align: right; }
/* 表格撐滿卡片寬度、不出現橫向捲軸（使用者 12/22：白色捲軸壓到說明字） */
.hm { position: relative; }
table { border-collapse: separate; border-spacing: 2px; width: 100%; table-layout: fixed; }
col.n { width: 7.5em; }
col.v { width: 3.2em; }
td { padding: 0; border: 0; }
td.n { padding-right: 8px; font-size: var(--fs-small); white-space: nowrap; text-align: left; overflow: hidden; text-overflow: ellipsis; }
td.c { height: 18px; border-radius: 2px; }
.small { font-size: var(--fs-micro); margin: 8px 0 0; line-height: 1.5; }
.tip { position: absolute; z-index: 5; pointer-events: none; background: var(--card); border: 1px solid var(--line);
  border-radius: 8px; padding: 6px 9px; font-size: var(--fs-small); box-shadow: 0 4px 14px rgb(0 0 0 / 0.12); white-space: nowrap; }
.ends { display: flex; justify-content: space-between; margin: 4px 0 0; }
</style>
