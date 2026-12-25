<!-- 找股票的輸入框：打代號或名稱，下面列出「代號 名稱 最近收盤」，點一個就選好（使用者 12/22：輸入框沒有方便好看的工具） -->
<template>
  <NAutoComplete :value="modelValue" :options="options" :render-label="renderLabel" :placeholder="placeholder"
    :input-props="{ 'aria-label': label, autocomplete: 'off', spellcheck: false, required }" clearable blur-after-select :clear-after-select="clearAfter"
    :get-show="(v) => !!v" class="picker" @update:value="onInput" @select="onSelect" @keyup.enter="enter" />
</template>

<script setup>
import { computed, h, ref } from "vue";
import { NAutoComplete } from "naive-ui";
import { api } from "../api.js";
import { keepMatching } from "../stocks.js";

const props = defineProps({
  modelValue: { type: String, default: "" },
  placeholder: { type: String, default: "代號或名稱，例如 2330、台積電、QQQ" },
  label: { type: String, default: "股票代號" },
  required: { type: Boolean, default: false },
  market: { type: String, default: "" }, // "tw"／"us" 只找那一邊
  clearAfter: { type: Boolean, default: false }, // 選完清空（個股頁：下一檔可以直接打）
});
const emit = defineEmits(["update:modelValue", "pick", "enter"]);
const items = ref([]);
const fmt = (x) => Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 });
const options = computed(() => items.value.map((s) => ({ label: s.stock_id, value: s.stock_id, s })));
const renderLabel = (o) => h("div", { class: "pk-row" }, [
  h("b", { class: "pk-id" }, o.s.stock_id), h("span", { class: "pk-nm" }, o.s.name || ""),
  o.s.close != null ? h("span", { class: "pk-px num" }, fmt(o.s.close)) : null,
]);
let timer;
let seq = 0;
function onInput(v) {
  const t = (v || "").trim();
  emit("update:modelValue", t);
  clearTimeout(timer);
  if (!t) { items.value = []; return; }
  items.value = keepMatching(items.value, t);
  const my = ++seq;
  timer = setTimeout(async () => {
    try {
      const r = await api.get(`/stocks?q=${encodeURIComponent(t.normalize("NFKC"))}${props.market ? `&market=${props.market}` : ""}`);
      if (my === seq) items.value = r.slice(0, 8);
    } catch { /* 略過 */ }
  }, 200);
}
function onSelect(v) {
  const s = items.value.find((x) => x.stock_id === v);
  emit("update:modelValue", v);
  if (s) emit("pick", s);
}
function enter() {
  const q = (props.modelValue || "").trim();
  const exact = items.value.find((s) => s.stock_id.toUpperCase() === q.toUpperCase() || s.name === q);
  if (exact) emit("pick", exact);
  emit("enter", exact || items.value[0] || null);
}
</script>

<style>
.pk-row { display: flex; align-items: baseline; gap: 10px; min-width: 240px; }
.pk-id { min-width: 4.5em; }
.pk-nm { flex: 1; opacity: 0.75; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pk-px { font-variant-numeric: tabular-nums; }
</style>
