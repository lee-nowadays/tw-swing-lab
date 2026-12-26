<!-- 資產頁：淨資產的變化。每次打開網站記一筆當天的總數，不是每天都有 -->
<template>
  <section class="card" aria-label="淨資產的變化">
    <div class="rowhead"><h3>淨資產的變化</h3><button v-if="days.length" type="button" class="link" :aria-expanded="open" @click="open = !open">{{ open ? "收起來" : "每一筆" }}</button></div>
    <template v-if="diff">
      <p><b class="num">{{ diff.head }}</b></p>
      <p v-if="diff.parts" class="muted num">{{ diff.parts }}</p>
      <LineBars :dates="s.dates" :series="line" :height="180" join :lo="box[0]" :hi="box[1]" :yfmt="tick" :tfmt="(v) => signless(v)" :extra="ratio" aria-hidden="true" />
      <p class="muted small">存錢進來、補登一筆也會讓它變多，不等於投資賺的。</p>
    </template>
    <p v-else-if="!err && !why" class="muted">{{ days.length ? `從 ${shortDay(days[0].day)} 開始記，再有一天就會畫成線。` : "打開網站的那天記一筆，兩天以上就會畫成線。" }}</p>
    <p v-if="why" class="muted small">{{ why }}。</p>
    <p v-if="err" class="error" role="alert">{{ err }}</p>
    <ul v-if="open" class="log">
      <li v-for="x in shown" :key="x.day"><span>{{ shortDay(x.day) }}</span><span class="num">{{ signless(netOf(x)) }}</span>
        <button v-if="x.day !== today" type="button" class="link" :aria-label="`刪掉 ${shortDay(x.day)} 的紀錄`" @click="$emit('drop', x.day)">刪掉</button><span v-else class="muted small">今天</span></li>
      <li v-if="days.length > shown.length"><button type="button" class="link" @click="more += 30">再看 30 筆</button></li>
    </ul>
  </section>
</template>

<script setup>
import { computed, ref } from "vue";
import LineBars from "./market/LineBars.vue";
import { shortDay } from "../dates.js";
import { moneyIn } from "../holdings.js";
import { pctText } from "../wealth.js";
import { changeText, netOf, series } from "../wealthlog.js";

const props = defineProps({ days: { type: Array, required: true }, today: { type: String, required: true }, why: { type: String, default: "" }, err: { type: String, default: "" } });
defineEmits(["drop"]);
const open = ref(false), more = ref(10), shown = computed(() => [...props.days].reverse().slice(0, more.value));
const s = computed(() => series(props.days)), diff = computed(() => changeText(props.days, props.today));
const line = computed(() => [{ n: "淨資產", c: "var(--accent)", v: s.value.v }]);
// 幾乎沒變時不要把小小的起伏放大成大跌：上下至少留淨資產的 5%
const box = computed(() => {
  const v = s.value.v.filter((x) => x != null), lo = Math.min(...v), hi = Math.max(...v), mid = (lo + hi) / 2;
  const half = Math.max((hi - lo) * 0.55, Math.abs(mid) * 0.025, 5000);
  return [mid - half, mid + half];
});
const tick = (v) => (v === 0 ? "0" : `${(v / 1e4).toLocaleString("zh-TW", { maximumFractionDigits: 2 })} 萬`.replace("-", "−"));
const signless = (v) => (v < 0 ? `−${moneyIn(-v)}` : moneyIn(v));
const ratio = (i) => { const x = s.value.rows[i], net = x && netOf(x); return net > 0 ? `實際曝險 ${pctText(x.exposure / net, 0)}` : ""; };
</script>

<style scoped>
p { margin: 0; }
.rowhead { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.small { font-size: var(--fs-small); line-height: 18px; }
.link { border: 0; background: none; color: var(--accent); min-height: 44px; padding: 0 4px; font-size: var(--fs-small); }
.log { list-style: none; margin: 0; padding: 0; }
.log li { display: grid; grid-template-columns: 6em 1fr 4em; align-items: center; gap: 12px; min-height: 44px; border-top: 1px solid var(--line); }
.log li > :nth-child(2) { text-align: right; }
.log li > :nth-child(3) { text-align: right; }
.log li:last-child:has(> .link:only-child) { display: block; }
</style>
